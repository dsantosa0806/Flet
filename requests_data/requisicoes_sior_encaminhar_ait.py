# ==========================================================
# REQUISIÇÕES SIOR - ENCAMINHAMENTO POR AIT
# ==========================================================
from __future__ import annotations

import time
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import pandas as pd
import requests

from requests_data.requisicoes_sior_encaminhar_devedores import (
    BASE_HOST,
    URL_ENCAMINHAR_SELECIONADOS,
    URL_TELA_ENCAMINHAMENTO,
    descricao_equipe_por_codigo,
    encaminhar_selecionados_devedor,
    inicializar_tela_encaminhar_devedores,
    listar_detalhe_auto_infracao_devedor,
    nome_equipe_por_codigo,
    normalizar_devedor_numero,
    preparar_headers_encaminhar_devedores,
    url_tela_encaminhamento_devedor,
)


# ==========================================================
# URLS
# ==========================================================
URL_LIST_ENCAMINHAMENTO = f"{URL_TELA_ENCAMINHAMENTO}/List"
URL_CONFIRMAR_ENCAMINHAMENTO = URL_ENCAMINHAR_SELECIONADOS


# ==========================================================
# COLUNAS DE SAÍDA
# ==========================================================
COLUNAS_LOG_AIT = [
    "DataHora",
    "Ordem",
    "LinhaExcel",
    "Devedor",
    "DevedorNumero",
    "AIT",
    "EquipeCod",
    "EquipeNome",
    "EquipeDestino",
    "DevedorIdentificacaoSIOR",
    "EquipeRetornadaSIOR",
    "QtdeAutosEquipeSIOR",
    "Status",
    "Mensagem",
    "CodigoProcessoCobranca",
    "CobrancaRowVersion",
    "NUPFormatado",
    "DataConstituicaoDefinitiva",
    "ValorOriginal",
    "TecnicoAnalise",
    "TecnicoConferencia",
    "RespostaStatus",
    "RespostaResumo",
]

COLUNAS_DETALHE_AIT = [
    "DataHora",
    "Devedor",
    "DevedorNumero",
    "EquipeCod",
    "EquipeNome",
    "EquipeDestino",
    "NumeroAuto",
    "SolicitadoNaPlanilha",
    "StatusAcao",
    "CodigoProcessoCobranca",
    "CobrancaRowVersion",
    "CodigoProcessoEquipe",
    "CodigoProcessoInfracao",
    "NUPFormatado",
    "DataConstituicaoDefinitiva",
    "DataCadastroSapiensDivida",
    "ValorOriginal",
    "TecnicoAnalise",
    "TecnicoConferencia",
]

LogFn = Optional[Callable[[str], None]]
ProgressFn = Optional[Callable[[Dict[str, Any]], None]]


# ==========================================================
# HELPERS
# ==========================================================
def _log(log: LogFn, mensagem: str) -> None:
    if log:
        log(mensagem)


def _emitir_progresso(progresso: ProgressFn, dados: Dict[str, Any]) -> None:
    if not progresso:
        return
    try:
        progresso(dados)
    except Exception:
        pass


def _sessao_expirada_texto(texto: str) -> bool:
    texto = str(texto or "").lower()
    return any(
        marcador in texto
        for marcador in (
            "a sua sessão expirou",
            "account/login",
            "/account/login",
            "entrar com gov.br",
            "acesso.gov.br",
        )
    )


def normalizar_ait(valor: Any) -> str:
    texto = str(valor or "").strip().upper()
    if texto.endswith(".0") and texto[:-2].isalnum():
        texto = texto[:-2]
    return texto


def _valor_data(valor: Any) -> str:
    if isinstance(valor, dict):
        return str(
            valor.get("DateString")
            or valor.get("DateStringWeekDay")
            or ""
        )
    return str(valor or "")


def _resumo_resposta(content: Any) -> str:
    if isinstance(content, dict):
        partes = []
        for chave in ("status", "message", "Message", "mensagem", "Mensagem"):
            if chave in content:
                partes.append(f"{chave}={content.get(chave)}")
        return " | ".join(partes) if partes else str(content)[:500]
    return str(content or "")[:500]


def _headers_ajax(session: requests.Session, devedor: Any) -> Dict[str, str]:
    preparar_headers_encaminhar_devedores(session, devedor=devedor)
    return {
        "Accept": "*/*",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": url_tela_encaminhamento_devedor(devedor),
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "X-Lt-Session-Guid": session.headers.get("X-Lt-Session-Guid", ""),
        "X-Requested-With": "XMLHttpRequest",
    }


def _headers_confirmacao(session: requests.Session, devedor: Any) -> Dict[str, str]:
    headers = _headers_ajax(session, devedor)
    headers["Accept"] = "text/html, */*; q=0.01"
    return headers


# ==========================================================
# REQUEST 1 - LISTAGEM RESUMIDA DO DEVEDOR
# ==========================================================
def listar_equipes_devedor_encaminhamento(
    session: requests.Session,
    devedor: Any,
    log: LogFn = None,
    timeout: int = 60,
) -> Dict[str, Any]:
    """Consulta a grid principal e retorna as equipes vinculadas ao devedor."""
    devedor_original = str(devedor or "").strip()
    registros: List[Dict[str, Any]] = []
    pagina = 1
    page_size = 100
    total_api: Optional[int] = None

    while True:
        params = {
            "sort": "",
            "page": pagina,
            "pageSize": page_size,
            "group": "",
            "filter": "",
            "devedor": devedor_original,
            "bind": "true",
            "calledfromapi": "true",
            "calledFromApi": "true",
            "_": int(time.time() * 1000),
        }

        resp = session.get(
            URL_LIST_ENCAMINHAMENTO,
            headers=_headers_ajax(session, devedor_original),
            params=params,
            timeout=timeout,
        )

        if resp.status_code != 200:
            raise RuntimeError(
                "Falha no GET da lista principal de Encaminhamento. "
                f"HTTP {resp.status_code}: {resp.text[:1000]}"
            )

        texto = resp.text or ""
        if _sessao_expirada_texto(texto):
            raise RuntimeError(
                "Sessão expirada no GET da lista principal de Encaminhamento."
            )

        try:
            content = resp.json()
        except Exception as ex:
            raise RuntimeError(
                "Resposta inválida no GET da lista principal de Encaminhamento: "
                f"{texto[:1000]}"
            ) from ex

        dados = content.get("Data", [])
        if not isinstance(dados, list):
            raise RuntimeError(
                f"Resposta inesperada na lista principal de Encaminhamento: {content}"
            )

        registros.extend(dados)
        total_api = content.get("Total", total_api)

        if not dados:
            break
        if total_api is not None and len(registros) >= int(total_api):
            break
        if len(dados) < page_size:
            break
        pagina += 1

    _log(
        log,
        f"📋 Devedor {devedor_original}: {len(registros)} equipe(s) retornada(s) na tela de Encaminhamento.",
    )

    return {
        "dados": registros,
        "total": len(registros),
        "total_api": total_api,
    }


def localizar_equipe_devedor(
    dados_lista: List[Dict[str, Any]],
    equipe_codigo: Any,
) -> Dict[str, Any]:
    codigo = str(equipe_codigo or "").strip().replace(".0", "")

    for item in dados_lista or []:
        codigo_item = str(item.get("EquipeCodigoProcesso", "")).strip().replace(".0", "")
        if codigo_item == codigo:
            return item

    equipes_retornadas = sorted(
        {
            str(item.get("EquipeCodigoProcesso", "")).strip()
            for item in dados_lista or []
            if item.get("EquipeCodigoProcesso") is not None
        }
    )
    detalhe = ", ".join(equipes_retornadas) if equipes_retornadas else "nenhuma"
    raise RuntimeError(
        f"A equipe de código {codigo} não foi localizada para o devedor. "
        f"Equipes retornadas pelo SIOR: {detalhe}."
    )


# ==========================================================
# REQUEST 3 - ABERTURA DA CONFIRMAÇÃO DO SIOR
# ==========================================================
def abrir_confirmacao_encaminhamento_ait(
    session: requests.Session,
    equipe_nome: str,
    devedor_identificacao: str,
    devedor_referer: Any,
    log: LogFn = None,
    timeout: int = 60,
) -> str:
    """Abre a confirmação HTML que precede o POST do SIOR para um único AIT."""
    params = {
        "equipe": str(equipe_nome or "").strip(),
        "devedor": str(devedor_identificacao or "").strip(),
        "qtdeAutos": 1,
        "_": int(time.time() * 1000),
    }

    resp = session.get(
        URL_CONFIRMAR_ENCAMINHAMENTO,
        headers=_headers_confirmacao(session, devedor_referer),
        params=params,
        timeout=timeout,
    )

    if resp.status_code != 200:
        raise RuntimeError(
            "Falha ao abrir a confirmação de Encaminhamento por AIT. "
            f"HTTP {resp.status_code}: {resp.text[:1000]}"
        )

    texto = resp.text or ""
    if _sessao_expirada_texto(texto):
        raise RuntimeError(
            "Sessão expirada ao abrir a confirmação de Encaminhamento por AIT."
        )

    if "btnConfirmar" not in texto or "formEncaminharSelecionados" not in texto:
        raise RuntimeError(
            "O SIOR não retornou o formulário esperado de confirmação do encaminhamento."
        )

    _log(log, "✅ Confirmação de 1 AIT validada no SIOR.")
    return texto


# ==========================================================
# REQUEST 4 - POST DE UM ÚNICO AIT
# ==========================================================
def encaminhar_ait_individual(
    session: requests.Session,
    devedor: Any,
    equipe_nome: str,
    devedor_identificacao: str,
    codigo_processo_cobranca: Any,
    cobranca_row_version: Any,
    log: LogFn = None,
    timeout: int = 120,
) -> Dict[str, Any]:
    if codigo_processo_cobranca is None or cobranca_row_version is None:
        raise RuntimeError(
            "O AIT não possui CodigoProcessoCobranca ou CobrancaRowVersion para o POST."
        )

    abrir_confirmacao_encaminhamento_ait(
        session=session,
        equipe_nome=equipe_nome,
        devedor_identificacao=devedor_identificacao,
        devedor_referer=devedor,
        log=log,
        timeout=min(timeout, 60),
    )

    payload = urlencode(
        [
            ("Selecionados[0][Key]", str(codigo_processo_cobranca)),
            ("Selecionados[0][Value]", str(cobranca_row_version)),
        ]
    )

    return encaminhar_selecionados_devedor(
        session=session,
        payload_selecionados=payload,
        devedor=devedor,
        log=log,
        timeout=timeout,
    )


# ==========================================================
# PIPELINE
# ==========================================================
def _registro_log_base(
    row: pd.Series,
    status: str,
    mensagem: str,
    resumo_equipe: Optional[Dict[str, Any]] = None,
    detalhe_auto: Optional[Dict[str, Any]] = None,
    resposta: Any = None,
) -> Dict[str, Any]:
    resumo_equipe = resumo_equipe or {}
    detalhe_auto = detalhe_auto or {}
    equipe_codigo = row.get("EquipeCod", "")

    return {
        "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "Ordem": int(row.get("OrdemOriginal", 0) or 0),
        "LinhaExcel": int(row.get("LinhaExcel", 0) or 0),
        "Devedor": str(row.get("Devedor", "") or "").strip(),
        "DevedorNumero": str(row.get("DevedorNumero", "") or "").strip(),
        "AIT": normalizar_ait(row.get("AIT", "")),
        "EquipeCod": str(equipe_codigo).replace(".0", ""),
        "EquipeNome": nome_equipe_por_codigo(equipe_codigo),
        "EquipeDestino": descricao_equipe_por_codigo(equipe_codigo),
        "DevedorIdentificacaoSIOR": resumo_equipe.get("DevedorIdentificacao", ""),
        "EquipeRetornadaSIOR": resumo_equipe.get("EquipeNome", ""),
        "QtdeAutosEquipeSIOR": resumo_equipe.get("QtdeAutos", ""),
        "Status": status,
        "Mensagem": mensagem,
        "CodigoProcessoCobranca": detalhe_auto.get("CodigoProcessoCobranca", ""),
        "CobrancaRowVersion": detalhe_auto.get("CobrancaRowVersion", ""),
        "NUPFormatado": detalhe_auto.get("NUPFormatado", ""),
        "DataConstituicaoDefinitiva": _valor_data(
            detalhe_auto.get("DataConstituicaoDefinitiva")
        ),
        "ValorOriginal": detalhe_auto.get("ValorOriginal", ""),
        "TecnicoAnalise": detalhe_auto.get("TecnicoAnalise", ""),
        "TecnicoConferencia": detalhe_auto.get("TecnicoConferencia", ""),
        "RespostaStatus": resposta.get("status", "") if isinstance(resposta, dict) else "",
        "RespostaResumo": _resumo_resposta(resposta),
    }


def _detalhes_dataframe_grupo(
    dados: List[Dict[str, Any]],
    devedor: str,
    equipe_codigo: Any,
    aits_solicitados: set[str],
) -> List[Dict[str, Any]]:
    registros: List[Dict[str, Any]] = []
    devedor_numero = normalizar_devedor_numero(devedor)

    for item in dados or []:
        numero_auto = normalizar_ait(item.get("NumeroAuto") or item.get("Auto"))
        registros.append(
            {
                "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                "Devedor": devedor,
                "DevedorNumero": devedor_numero,
                "EquipeCod": str(equipe_codigo).replace(".0", ""),
                "EquipeNome": nome_equipe_por_codigo(equipe_codigo),
                "EquipeDestino": descricao_equipe_por_codigo(equipe_codigo),
                "NumeroAuto": numero_auto,
                "SolicitadoNaPlanilha": "SIM" if numero_auto in aits_solicitados else "NÃO",
                "StatusAcao": "AGUARDANDO" if numero_auto in aits_solicitados else "APENAS_RETORNADO",
                "CodigoProcessoCobranca": item.get("CodigoProcessoCobranca", ""),
                "CobrancaRowVersion": item.get("CobrancaRowVersion", ""),
                "CodigoProcessoEquipe": item.get("CodigoProcessoEquipe", ""),
                "CodigoProcessoInfracao": item.get("CodigoProcessoInfracao", ""),
                "NUPFormatado": item.get("NUPFormatado", ""),
                "DataConstituicaoDefinitiva": _valor_data(
                    item.get("DataConstituicaoDefinitiva")
                ),
                "DataCadastroSapiensDivida": _valor_data(
                    item.get("DataCadastroSapiensDivida")
                ),
                "ValorOriginal": item.get("ValorOriginal", ""),
                "TecnicoAnalise": item.get("TecnicoAnalise", ""),
                "TecnicoConferencia": item.get("TecnicoConferencia", ""),
            }
        )

    return registros


def executar_encaminhamento_por_ait(
    session: requests.Session,
    df_molde: pd.DataFrame,
    log: LogFn = None,
    progresso: ProgressFn = None,
    pausa_entre_aits: float = 0.35,
    janela_media_duracao: int = 30,
) -> Dict[str, pd.DataFrame]:
    """
    Encaminha somente os AITs presentes na planilha.

    A consulta das grids é reutilizada por combinação Devedor + EquipeCod, mas
    a confirmação e o POST são executados individualmente para cada AIT.
    """
    if df_molde is None or df_molde.empty:
        return {
            "logs": pd.DataFrame(columns=COLUNAS_LOG_AIT),
            "detalhes": pd.DataFrame(columns=COLUNAS_DETALHE_AIT),
        }

    df_execucao = df_molde.reset_index(drop=True).copy()
    total_aits = len(df_execucao)
    inicio_execucao = time.monotonic()
    duracoes_recentes = deque(maxlen=max(3, int(janela_media_duracao or 30)))

    registros_logs: List[Dict[str, Any]] = []
    registros_detalhes: List[Dict[str, Any]] = []
    caches_grupo: Dict[Tuple[str, str], Dict[str, Any]] = {}

    sucessos = 0
    erros = 0

    grupos_solicitados: Dict[Tuple[str, str], set[str]] = {}
    for _, row in df_execucao.iterrows():
        chave = (
            str(row.get("DevedorNumero", "")),
            str(row.get("EquipeCod", "")).replace(".0", ""),
        )
        grupos_solicitados.setdefault(chave, set()).add(normalizar_ait(row.get("AIT")))

    def emitir(processados: int, fase: str, mensagem: str, row: Optional[pd.Series] = None):
        restantes = max(0, total_aits - processados)
        decorrido = max(0.0, time.monotonic() - inicio_execucao)
        percentual = (processados / total_aits * 100.0) if total_aits else 100.0
        media = None
        velocidade = None
        eta = None
        previsao = None

        if len(duracoes_recentes) >= 3:
            media = sum(duracoes_recentes) / len(duracoes_recentes)
            if media > 0:
                velocidade = 60.0 / media
                eta = media * restantes
                previsao = (
                    datetime.now() + timedelta(seconds=eta)
                ).strftime("%d/%m/%Y %H:%M:%S")

        if fase == "concluido":
            eta = 0.0
            previsao = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

        _emitir_progresso(
            progresso,
            {
                "fase": fase,
                "mensagem": mensagem,
                "processados": processados,
                "total": total_aits,
                "restantes": restantes,
                "percentual": percentual,
                "tempo_decorrido_segundos": decorrido,
                "media_segundos_item": media,
                "velocidade_itens_min": velocidade,
                "eta_segundos": eta,
                "previsao_termino": previsao,
                "sucessos": sucessos,
                "erros": erros,
                "autos_encaminhados": sucessos,
                "ait_atual": normalizar_ait(row.get("AIT")) if row is not None else "",
                "devedor_atual": str(row.get("Devedor", "")) if row is not None else "",
                "equipe_destino": (
                    descricao_equipe_por_codigo(row.get("EquipeCod"))
                    if row is not None
                    else ""
                ),
            },
        )

    emitir(0, "iniciando", f"Preparando o encaminhamento individual de {total_aits} AIT(s).")

    for idx, row in df_execucao.iterrows():
        processados = idx + 1
        inicio_item = time.monotonic()
        devedor = str(row.get("Devedor", "")).strip()
        devedor_numero = str(row.get("DevedorNumero", "")).strip()
        equipe_codigo = str(row.get("EquipeCod", "")).replace(".0", "")
        ait = normalizar_ait(row.get("AIT"))
        chave_grupo = (devedor_numero, equipe_codigo)
        status_sucesso = False
        erro_contabilizado = False
        mensagem_item = ""

        try:
            _log(
                log,
                f"🚀 {processados}/{total_aits} | AIT {ait} | Devedor {devedor} | "
                f"{descricao_equipe_por_codigo(equipe_codigo)}.",
            )

            if chave_grupo not in caches_grupo:
                try:
                    lista = listar_equipes_devedor_encaminhamento(
                        session=session,
                        devedor=devedor,
                        log=log,
                    )
                    resumo_equipe = localizar_equipe_devedor(
                        lista.get("dados", []),
                        equipe_codigo,
                    )

                    detalhes = listar_detalhe_auto_infracao_devedor(
                        session=session,
                        devedor=devedor,
                        equipe_codigo=equipe_codigo,
                        log=log,
                    )
                    dados_detalhes = detalhes.get("dados", []) or []

                    mapa_aits: Dict[str, Dict[str, Any]] = {}
                    duplicados_api: set[str] = set()
                    for item in dados_detalhes:
                        numero_auto = normalizar_ait(
                            item.get("NumeroAuto") or item.get("Auto")
                        )
                        if not numero_auto:
                            continue
                        if numero_auto in mapa_aits:
                            duplicados_api.add(numero_auto)
                            continue
                        mapa_aits[numero_auto] = item

                    if duplicados_api:
                        _log(
                            log,
                            "⚠ O SIOR retornou AIT duplicado na mesma combinação Devedor/Equipe: "
                            + ", ".join(sorted(duplicados_api)[:20]),
                        )

                    registros_detalhes.extend(
                        _detalhes_dataframe_grupo(
                            dados=dados_detalhes,
                            devedor=devedor,
                            equipe_codigo=equipe_codigo,
                            aits_solicitados=grupos_solicitados.get(chave_grupo, set()),
                        )
                    )

                    caches_grupo[chave_grupo] = {
                        "erro": "",
                        "resumo_equipe": resumo_equipe,
                        "mapa_aits": mapa_aits,
                    }

                except Exception as ex_grupo:
                    caches_grupo[chave_grupo] = {
                        "erro": str(ex_grupo),
                        "resumo_equipe": {},
                        "mapa_aits": {},
                    }

            cache = caches_grupo[chave_grupo]
            if cache.get("erro"):
                raise RuntimeError(cache["erro"])

            resumo_equipe = cache.get("resumo_equipe", {})
            detalhe_auto = cache.get("mapa_aits", {}).get(ait)

            if not detalhe_auto:
                mensagem_item = (
                    f"AIT {ait} não localizado entre os autos retornados para o devedor "
                    f"e a equipe informados. Nenhum POST foi enviado."
                )
                registros_logs.append(
                    _registro_log_base(
                        row=row,
                        status="NAO_LOCALIZADO",
                        mensagem=mensagem_item,
                        resumo_equipe=resumo_equipe,
                    )
                )
                erros += 1
                erro_contabilizado = True
                _log(log, f"⚠ {mensagem_item}")

            else:
                codigo_processo = detalhe_auto.get("CodigoProcessoCobranca")
                row_version = detalhe_auto.get("CobrancaRowVersion")
                equipe_nome_confirmacao = str(
                    resumo_equipe.get("EquipeNome")
                    or nome_equipe_por_codigo(equipe_codigo)
                )
                devedor_identificacao = str(
                    resumo_equipe.get("DevedorIdentificacao")
                    or devedor
                )

                resposta = encaminhar_ait_individual(
                    session=session,
                    devedor=devedor,
                    equipe_nome=equipe_nome_confirmacao,
                    devedor_identificacao=devedor_identificacao,
                    codigo_processo_cobranca=codigo_processo,
                    cobranca_row_version=row_version,
                    log=log,
                )

                mensagem_item = f"AIT {ait} encaminhado com sucesso para CCOBE."
                registros_logs.append(
                    _registro_log_base(
                        row=row,
                        status="SUCESSO",
                        mensagem=mensagem_item,
                        resumo_equipe=resumo_equipe,
                        detalhe_auto=detalhe_auto,
                        resposta=resposta,
                    )
                )

                for registro in registros_detalhes:
                    if (
                        registro.get("DevedorNumero") == devedor_numero
                        and str(registro.get("EquipeCod")) == equipe_codigo
                        and registro.get("NumeroAuto") == ait
                    ):
                        registro["StatusAcao"] = "ENCAMINHADO"

                status_sucesso = True
                sucessos += 1
                _log(log, f"✅ {mensagem_item}")

        except Exception as ex:
            if not erro_contabilizado:
                erros += 1
                erro_contabilizado = True
            mensagem_item = str(ex)
            registros_logs.append(
                _registro_log_base(
                    row=row,
                    status="ERRO",
                    mensagem=mensagem_item,
                    resumo_equipe=(caches_grupo.get(chave_grupo) or {}).get(
                        "resumo_equipe", {}
                    ),
                    detalhe_auto=(caches_grupo.get(chave_grupo) or {}).get(
                        "mapa_aits", {}
                    ).get(ait, {}),
                )
            )
            _log(log, f"❌ Falha no AIT {ait}: {mensagem_item}")

        finally:
            pausa = (
                max(0.0, float(pausa_entre_aits))
                if processados < total_aits and pausa_entre_aits
                else 0.0
            )
            duracoes_recentes.append(
                max(0.001, time.monotonic() - inicio_item) + pausa
            )

            fase = "concluido" if processados == total_aits else "processando"
            mensagem_progresso = (
                f"Encaminhamento concluído: {sucessos} sucesso(s) e {erros} erro(s)."
                if fase == "concluido"
                else mensagem_item
            )
            emitir(processados, fase, mensagem_progresso, row=row)

            if pausa:
                time.sleep(pausa)

    df_logs = pd.DataFrame(registros_logs)
    df_detalhes = pd.DataFrame(registros_detalhes)

    for coluna in COLUNAS_LOG_AIT:
        if coluna not in df_logs.columns:
            df_logs[coluna] = ""
    for coluna in COLUNAS_DETALHE_AIT:
        if coluna not in df_detalhes.columns:
            df_detalhes[coluna] = ""

    return {
        "logs": df_logs[COLUNAS_LOG_AIT],
        "detalhes": df_detalhes[COLUNAS_DETALHE_AIT],
    }


__all__ = [
    "COLUNAS_LOG_AIT",
    "COLUNAS_DETALHE_AIT",
    "URL_TELA_ENCAMINHAMENTO",
    "preparar_headers_encaminhar_devedores",
    "inicializar_tela_encaminhar_devedores",
    "normalizar_devedor_numero",
    "nome_equipe_por_codigo",
    "descricao_equipe_por_codigo",
    "normalizar_ait",
    "listar_equipes_devedor_encaminhamento",
    "localizar_equipe_devedor",
    "abrir_confirmacao_encaminhamento_ait",
    "encaminhar_ait_individual",
    "executar_encaminhamento_por_ait",
]
