# ==========================================================
# REQUISIÇÕES - SUPER SAPIENS DÍVIDA
# LANÇAMENTO DE TAREFAS / CRIAÇÃO DA FASE 40
# ==========================================================
from __future__ import annotations

import json
import math
import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional

import pandas as pd
import requests

from navegador.login_super_sapiens import (
    carregar_token_de_arquivo,
    obter_token_para_request,
    renovar_token_agora,
)


BACKEND = "https://supersapiensbackend.agu.gov.br"
URL_FASE = f"{BACKEND}/v1/divida/fase"
ESPECIE_STATUS_LANCAMENTO = 40

TIMEOUT_REQUEST = 60
MAX_TENTATIVAS = 5
PAUSA_ENTRE_REQUESTS = 0.25
PAUSA_BLOQUEIO_PADRAO = 8
JANELA_MEDIA_DURACAO = 40

DIAS_LIVRES_LANCAMENTO = {1, 2, 3}  # terça, quarta e quinta
PALAVRA_CONFIRMACAO = "continuar"

COLUNAS_MOLDE_LANCAMENTO = ["ID"]
COLUNAS_LOG_LANCAMENTO = [
    "DataHora",
    "LinhaExcel",
    "Ordem",
    "CreditoID",
    "OrigemExecucao",
    "Status",
    "Etapa",
    "Mensagem",
    "HTTPStatus",
    "FaseID",
    "FaseUUID",
    "FaseCriadoEm",
    "FaseAtualizadoEm",
    "FaseDataInicioFase",
    "RespostaResumo",
    "DuracaoSegundos",
]

STATUS_SUCESSO = "SUCESSO"
STATUS_VALIDACAO = "ERRO_VALIDACAO"
STATUS_ERRO = "ERRO"
STATUS_NAO_PROCESSADO = "NAO_PROCESSADO"

LogFn = Optional[Callable[[str], None]]
ProgressFn = Optional[Callable[[Dict[str, Any]], None]]


class ErroLancamentoSapiens(RuntimeError):
    def __init__(
        self,
        mensagem: str,
        status_code: Optional[int] = None,
        resposta: str = "",
    ) -> None:
        super().__init__(mensagem)
        self.status_code = status_code
        self.resposta = resposta


class LancamentoInterrompido(RuntimeError):
    pass


def dia_livre_para_lancamento(data_hora: Optional[datetime] = None) -> bool:
    data_hora = data_hora or datetime.now()
    return data_hora.weekday() in DIAS_LIVRES_LANCAMENTO


def nome_dia_semana(data_hora: Optional[datetime] = None) -> str:
    data_hora = data_hora or datetime.now()
    nomes = [
        "segunda-feira",
        "terça-feira",
        "quarta-feira",
        "quinta-feira",
        "sexta-feira",
        "sábado",
        "domingo",
    ]
    return nomes[data_hora.weekday()]


def confirmacao_dia_atipico_valida(valor: Any) -> bool:
    return str(valor or "").strip().casefold() == PALAVRA_CONFIRMACAO


def _log(log: LogFn, mensagem: str) -> None:
    if log:
        try:
            log(mensagem)
            return
        except Exception:
            pass
    print(mensagem)


def _emitir_progresso(progresso: ProgressFn, dados: Dict[str, Any]) -> None:
    if not progresso:
        return
    try:
        progresso(dados)
    except Exception:
        pass


def _valor_vazio(valor: Any) -> bool:
    if valor is None:
        return True
    try:
        if pd.isna(valor):
            return True
    except Exception:
        pass
    return str(valor).strip() == ""


def _normalizar_nome_coluna(valor: Any) -> str:
    texto = str(valor or "").strip().upper()
    texto = re.sub(r"[^A-Z0-9]+", "_", texto).strip("_")
    return texto


def _normalizar_credito_id(valor: Any) -> int:
    if _valor_vazio(valor):
        raise ValueError("ID do crédito vazio.")

    if isinstance(valor, bool):
        raise ValueError(f"ID do crédito inválido: {valor}.")

    if isinstance(valor, int):
        numero = valor
    elif isinstance(valor, float):
        if not math.isfinite(valor) or not float(valor).is_integer():
            raise ValueError(f"ID do crédito deve ser inteiro: {valor}.")
        numero = int(valor)
    else:
        texto = str(valor).strip()
        if re.fullmatch(r"\d+\.0", texto):
            texto = texto[:-2]
        if not re.fullmatch(r"\d+", texto):
            raise ValueError(f"ID do crédito deve conter somente números: {valor}.")
        numero = int(texto)

    if numero <= 0:
        raise ValueError("ID do crédito deve ser maior que zero.")
    return numero


def ler_e_validar_planilha_lancamento(caminho_arquivo: str) -> Dict[str, pd.DataFrame]:
    if not caminho_arquivo or not pd.io.common.file_exists(caminho_arquivo):
        raise FileNotFoundError("Selecione uma planilha válida para o lançamento de tarefas.")

    df_original = pd.read_excel(caminho_arquivo, dtype=object)
    if df_original.empty:
        raise ValueError("A planilha de lançamento está vazia.")

    mapa = {_normalizar_nome_coluna(c): c for c in df_original.columns}
    aliases = ["ID", "CREDITOID", "CREDITO_ID", "ID_CREDITO"]
    coluna_origem = next((mapa[a] for a in aliases if a in mapa), None)
    if coluna_origem is None:
        raise ValueError("A planilha deve conter a coluna obrigatória ID.")

    originais = df_original.copy()
    validos: List[Dict[str, Any]] = []
    invalidos: List[Dict[str, Any]] = []
    ids_vistos = set()

    for indice, row in df_original.iterrows():
        linha_excel = indice + 2
        valor = row.get(coluna_origem)
        if _valor_vazio(valor):
            continue

        registro_base = {
            "LinhaExcel": linha_excel,
            "Ordem": len(validos) + len(invalidos) + 1,
            "IDOriginal": valor,
        }
        try:
            credito_id = _normalizar_credito_id(valor)
            if credito_id in ids_vistos:
                raise ValueError(f"ID duplicado na planilha: {credito_id}.")
            ids_vistos.add(credito_id)
            validos.append(dict(registro_base, ID=credito_id, CreditoID=credito_id))
        except Exception as ex:
            invalidos.append(dict(registro_base, ID=valor, CreditoID=valor, ErrosValidacao=str(ex)))

    df_validos = pd.DataFrame(validos)
    df_invalidos = pd.DataFrame(invalidos)
    if df_validos.empty and df_invalidos.empty:
        raise ValueError("Nenhum ID preenchido foi encontrado na planilha.")

    return {
        "originais": originais,
        "validos": df_validos,
        "invalidos": df_invalidos,
    }


def _texto_resposta(resp: requests.Response, limite: int = 1500) -> str:
    try:
        texto = json.dumps(resp.json(), ensure_ascii=False)
    except Exception:
        texto = (resp.text or "").strip()
    return texto[:limite]


def _parece_bloqueio_temporario(resp: requests.Response) -> bool:
    if resp.status_code in (423, 429, 502, 503, 504):
        return True
    if resp.status_code != 400:
        return False
    texto = _texto_resposta(resp).lower().strip()
    indicadores = (
        "bloque",
        "tempor",
        "muitas requisi",
        "too many",
        "rate limit",
        "aguarde",
        "limite de requisi",
        "thrott",
    )
    return bool(texto) and any(item in texto for item in indicadores)


def _formatar_tempo(segundos: Optional[float]) -> str:
    if segundos is None:
        return "Calculando..."
    segundos = max(int(segundos), 0)
    horas, resto = divmod(segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    return f"{horas:02d}:{minutos:02d}:{segundos:02d}"


def _esperar_com_parada(stop_event: Optional[threading.Event], segundos: float) -> None:
    if segundos <= 0:
        return
    if stop_event and stop_event.wait(segundos):
        raise LancamentoInterrompido("Execução interrompida pelo usuário.")
    if not stop_event:
        time.sleep(segundos)


class ClienteLancamentoSapiens:
    def __init__(
        self,
        token: str,
        stop_event: Optional[threading.Event] = None,
        log: LogFn = None,
    ) -> None:
        if not token:
            raise ValueError("Token do Super Sapiens não informado.")
        self.token = token
        self.stop_event = stop_event or threading.Event()
        self.log = log
        self.session = requests.Session()
        self._ultima_request = 0.0

    def fechar(self) -> None:
        self.session.close()

    def _headers(self) -> Dict[str, str]:
        return {
            "Accept": "application/json, text/plain, */*",
            "Authorization": f"Bearer {self.token}",
            "Origin": "https://supersapiens.agu.gov.br",
            "Referer": "https://supersapiens.agu.gov.br/",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/150.0.0.0 Safari/537.36"
            ),
        }

    def _sincronizar_token(self) -> None:
        token_arquivo = carregar_token_de_arquivo()
        if token_arquivo and token_arquivo != self.token:
            self.token = token_arquivo

    def _renovar_token(self) -> bool:
        novo = renovar_token_agora(
            token_atual=self.token,
            log=self.log,
            fallback_login=False,
        )
        if not novo:
            novo = obter_token_para_request(
                token_atual=self.token,
                log=self.log,
                fallback_login=False,
            )
        if novo:
            self.token = novo
            return True
        return False

    def _respeitar_intervalo(self) -> None:
        restante = PAUSA_ENTRE_REQUESTS - (time.monotonic() - self._ultima_request)
        if restante > 0:
            _esperar_com_parada(self.stop_event, restante)

    def criar_fase(self, credito_id: int) -> Dict[str, Any]:
        payload = {
            "especieStatus": ESPECIE_STATUS_LANCAMENTO,
            "dataFinalFase": None,
            "dataInicioFase": None,
            "justificativa": None,
            "credito": int(credito_id),
            "parcelamento": None,
            "protesto": None,
        }

        ultimo_erro: Optional[Exception] = None
        for tentativa in range(1, MAX_TENTATIVAS + 1):
            if self.stop_event.is_set():
                raise LancamentoInterrompido("Execução interrompida pelo usuário.")

            self._sincronizar_token()
            self._respeitar_intervalo()
            try:
                resp = self.session.post(
                    URL_FASE,
                    params={"populate": "[]", "context": "{}"},
                    headers=self._headers(),
                    json=payload,
                    timeout=TIMEOUT_REQUEST,
                )
                self._ultima_request = time.monotonic()

                if resp.status_code in (200, 201):
                    dados = resp.json() if resp.content else {}
                    return {
                        "id": dados.get("id"),
                        "uuid": dados.get("uuid"),
                        "criadoEm": dados.get("criadoEm"),
                        "atualizadoEm": dados.get("atualizadoEm"),
                        "dataInicioFase": dados.get("dataInicioFase"),
                        "http_status": resp.status_code,
                        "resposta": dados,
                    }

                if resp.status_code in (401, 403) and tentativa < MAX_TENTATIVAS:
                    _log(self.log, f"🔐 HTTP {resp.status_code} no crédito {credito_id}. Renovando token...")
                    if self._renovar_token():
                        continue

                if _parece_bloqueio_temporario(resp) and tentativa < MAX_TENTATIVAS:
                    retry_after = resp.headers.get("Retry-After")
                    try:
                        espera = float(retry_after) if retry_after else min(
                            PAUSA_BLOQUEIO_PADRAO * tentativa,
                            60,
                        )
                    except Exception:
                        espera = min(PAUSA_BLOQUEIO_PADRAO * tentativa, 60)
                    _log(
                        self.log,
                        f"🚧 Bloqueio temporário HTTP {resp.status_code} no crédito {credito_id}. "
                        f"Nova tentativa em {int(espera)}s ({tentativa}/{MAX_TENTATIVAS}).",
                    )
                    self._renovar_token()
                    _esperar_com_parada(self.stop_event, espera)
                    continue

                raise ErroLancamentoSapiens(
                    f"Falha ao lançar tarefa para o crédito {credito_id}. HTTP {resp.status_code}.",
                    status_code=resp.status_code,
                    resposta=_texto_resposta(resp),
                )

            except LancamentoInterrompido:
                raise
            except requests.RequestException as ex:
                ultimo_erro = ex
                if tentativa >= MAX_TENTATIVAS:
                    break
                espera = min(3 * tentativa, 15)
                _log(
                    self.log,
                    f"⚠️ Falha de conexão no crédito {credito_id}: {ex}. "
                    f"Nova tentativa em {espera}s.",
                )
                _esperar_com_parada(self.stop_event, espera)

        raise ErroLancamentoSapiens(
            f"Não foi possível lançar a tarefa do crédito {credito_id} após {MAX_TENTATIVAS} tentativas: {ultimo_erro}",
        )


def _registro_log_base(registro: Dict[str, Any], origem_execucao: str) -> Dict[str, Any]:
    return {
        "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "LinhaExcel": registro.get("LinhaExcel", ""),
        "Ordem": registro.get("Ordem", ""),
        "CreditoID": registro.get("CreditoID", registro.get("ID", "")),
        "OrigemExecucao": origem_execucao,
        "Status": "",
        "Etapa": "",
        "Mensagem": "",
        "HTTPStatus": "",
        "FaseID": "",
        "FaseUUID": "",
        "FaseCriadoEm": "",
        "FaseAtualizadoEm": "",
        "FaseDataInicioFase": "",
        "RespostaResumo": "",
        "DuracaoSegundos": "",
    }


def executar_lancamento_tarefas(
    creditos: Iterable[Dict[str, Any]] | pd.DataFrame,
    token: str,
    df_invalidos: Optional[pd.DataFrame] = None,
    stop_event: Optional[threading.Event] = None,
    log: LogFn = None,
    progresso: ProgressFn = None,
    origem_execucao: str = "SOLO",
    confirmacao_dia_atipico: bool = False,
) -> Dict[str, Any]:
    if not dia_livre_para_lancamento() and not confirmacao_dia_atipico:
        raise ValueError(
            f"Hoje é {nome_dia_semana()}. Fora de terça, quarta e quinta, "
            f"o lançamento exige a confirmação digitada '{PALAVRA_CONFIRMACAO}'."
        )

    stop_event = stop_event or threading.Event()
    inicio_execucao = time.monotonic()
    duracoes = deque(maxlen=JANELA_MEDIA_DURACAO)

    if isinstance(creditos, pd.DataFrame):
        df_validos = creditos.copy()
    else:
        df_validos = pd.DataFrame(list(creditos or []))
    invalidos = df_invalidos.copy() if isinstance(df_invalidos, pd.DataFrame) else pd.DataFrame()

    total_validos = len(df_validos)
    total_invalidos = len(invalidos)
    total = total_validos + total_invalidos

    logs: List[Dict[str, Any]] = []
    sucessos: List[Dict[str, Any]] = []
    erros: List[Dict[str, Any]] = []
    nao_processados: List[Dict[str, Any]] = []

    for _, serie in invalidos.iterrows():
        registro = serie.to_dict()
        item = _registro_log_base(registro, origem_execucao)
        item.update(
            {
                "Status": STATUS_VALIDACAO,
                "Etapa": "VALIDACAO_PLANILHA",
                "Mensagem": registro.get("ErrosValidacao", "Registro inválido."),
            }
        )
        logs.append(item)
        erros.append(dict(registro, Status=STATUS_VALIDACAO, Mensagem=item["Mensagem"]))

    processados_validos = 0
    sucessos_total = 0
    erros_total = total_invalidos
    cliente = ClienteLancamentoSapiens(token=token, stop_event=stop_event, log=log)

    def emitir(status_atual: str) -> None:
        processados = total_invalidos + processados_validos
        restantes = max(total - processados, 0)
        decorrido = time.monotonic() - inicio_execucao
        media = sum(duracoes) / len(duracoes) if duracoes else None
        eta = media * restantes if media is not None else None
        previsao = (
            (datetime.now() + timedelta(seconds=eta)).strftime("%d/%m/%Y %H:%M:%S")
            if eta is not None
            else "Calculando..."
        )
        _emitir_progresso(
            progresso,
            {
                "total": total,
                "validos": total_validos,
                "invalidos": total_invalidos,
                "processados": processados,
                "restantes": restantes,
                "sucessos": sucessos_total,
                "erros": erros_total,
                "percentual": (processados / total * 100) if total else 100.0,
                "tempo_decorrido": _formatar_tempo(decorrido),
                "tempo_restante": _formatar_tempo(eta),
                "previsao_termino": previsao,
                "velocidade_media": (
                    f"{60 / media:.2f} lançamento(s)/min" if media and media > 0 else "Calculando..."
                ),
                "status": status_atual,
                "interrompido": stop_event.is_set(),
            },
        )

    emitir("Preparando lançamento de tarefas...")
    try:
        for indice, (_, serie) in enumerate(df_validos.iterrows()):
            if stop_event.is_set():
                break
            registro = serie.to_dict()
            inicio_item = time.monotonic()
            try:
                credito_id = _normalizar_credito_id(
                    registro.get("CreditoID", registro.get("ID"))
                )
                registro["CreditoID"] = credito_id
                emitir(f"Lançando tarefa para o crédito {credito_id}...")
                dados = cliente.criar_fase(credito_id)
                duracao = time.monotonic() - inicio_item
                duracoes.append(duracao)

                item = _registro_log_base(registro, origem_execucao)
                item.update(
                    {
                        "Status": STATUS_SUCESSO,
                        "Etapa": "CRIACAO_FASE_40",
                        "Mensagem": "Tarefa lançada com sucesso.",
                        "HTTPStatus": dados.get("http_status", 201),
                        "FaseID": dados.get("id", ""),
                        "FaseUUID": dados.get("uuid", ""),
                        "FaseCriadoEm": dados.get("criadoEm", ""),
                        "FaseAtualizadoEm": dados.get("atualizadoEm", ""),
                        "FaseDataInicioFase": dados.get("dataInicioFase", ""),
                        "RespostaResumo": json.dumps(dados.get("resposta", {}), ensure_ascii=False)[:1500],
                        "DuracaoSegundos": round(duracao, 3),
                    }
                )
                logs.append(item)
                sucessos.append(
                    dict(
                        registro,
                        Status=STATUS_SUCESSO,
                        Mensagem=item["Mensagem"],
                        FaseID=item["FaseID"],
                        FaseUUID=item["FaseUUID"],
                        FaseCriadoEm=item["FaseCriadoEm"],
                        FaseAtualizadoEm=item["FaseAtualizadoEm"],
                        FaseDataInicioFase=item["FaseDataInicioFase"],
                    )
                )
                sucessos_total += 1
                _log(log, f"✅ Crédito {credito_id}: tarefa lançada. Fase {item['FaseID'] or 'criada'}.")

            except LancamentoInterrompido:
                stop_event.set()
                break
            except Exception as ex:
                duracao = time.monotonic() - inicio_item
                duracoes.append(duracao)
                item = _registro_log_base(registro, origem_execucao)
                item.update(
                    {
                        "Status": STATUS_ERRO,
                        "Etapa": "CRIACAO_FASE_40",
                        "Mensagem": str(ex),
                        "HTTPStatus": getattr(ex, "status_code", "") or "",
                        "RespostaResumo": getattr(ex, "resposta", "") or "",
                        "DuracaoSegundos": round(duracao, 3),
                    }
                )
                logs.append(item)
                erros.append(
                    dict(
                        registro,
                        Status=STATUS_ERRO,
                        Mensagem=str(ex),
                        HTTPStatus=item["HTTPStatus"],
                        RespostaResumo=item["RespostaResumo"],
                    )
                )
                erros_total += 1
                _log(log, f"❌ Crédito {registro.get('CreditoID', registro.get('ID', ''))}: {ex}")

            processados_validos += 1
            emitir(f"Processados {processados_validos}/{total_validos} créditos.")

        if stop_event.is_set():
            for _, serie in df_validos.iloc[processados_validos:].iterrows():
                registro = serie.to_dict()
                item = _registro_log_base(registro, origem_execucao)
                item.update(
                    {
                        "Status": STATUS_NAO_PROCESSADO,
                        "Etapa": "INTERRUPCAO_USUARIO",
                        "Mensagem": "ID não processado porque a execução foi interrompida pelo usuário.",
                    }
                )
                logs.append(item)
                nao_processados.append(dict(registro, Status=STATUS_NAO_PROCESSADO, Mensagem=item["Mensagem"]))
            emitir("Lançamento de tarefas interrompido pelo usuário.")
        else:
            emitir("Lançamento de tarefas finalizado.")
    finally:
        cliente.fechar()

    duracao_total = time.monotonic() - inicio_execucao
    return {
        "logs": pd.DataFrame(logs, columns=COLUNAS_LOG_LANCAMENTO),
        "sucessos": pd.DataFrame(sucessos),
        "erros": pd.DataFrame(erros),
        "nao_processados": pd.DataFrame(nao_processados),
        "interrompido": stop_event.is_set(),
        "total": total,
        "total_validos": total_validos,
        "total_invalidos": total_invalidos,
        "total_sucessos": sucessos_total,
        "total_erros": erros_total,
        "total_nao_processados": len(nao_processados),
        "duracao_segundos": duracao_total,
        "duracao": _formatar_tempo(duracao_total),
        "token_final": cliente.token,
    }
