# ==========================================================
# REQUISIÇÕES SIOR - EXTINÇÃO DE COBRANÇA
# ==========================================================
from __future__ import annotations

import json
import time
import uuid
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd
import requests


# ==========================================================
# URLS / CONSTANTES
# ==========================================================
BASE_HOST = "https://servicos.dnit.gov.br"
BASE_SIOR = f"{BASE_HOST}/sior"

URL_TELA_EXTINCAO = f"{BASE_SIOR}/Cobranca/ExtincaoCobranca/Create"
URL_LIST_CONSULTA = f"{BASE_SIOR}/Cobranca/ExtincaoCobranca/ListInfracoesConsulta"
URL_ADD_ALL = f"{BASE_SIOR}/Cobranca/ExtincaoCobranca/AddAllInfracoes"
URL_LIST_INSERIDAS = f"{BASE_SIOR}/Cobranca/ExtincaoCobranca/ListInfracoes"
URL_CREATE = f"{BASE_SIOR}/Cobranca/ExtincaoCobranca/Create"

LIMITE_AUTOS_POR_LOTE = 100
TIMEOUT_PADRAO = 90
MAX_TENTATIVAS = 3

MOTIVO_CODIGO = {
    "INSUBSISTENTE": 8,
    "OUTRO": 10,
}

MOTIVO_ROTULO = {
    8: "Insubsistente",
    10: "Outro",
}

COLUNAS_LOG = [
    "DataHora",
    "Lote",
    "Ordem",
    "Auto",
    "Motivo",
    "CodigoMotivo",
    "Descricao",
    "Status",
    "Etapa",
    "Mensagem",
    "InfracaoCodigoProcesso",
    "NUPSapiensSei",
    "Devedor",
    "TipoRecuperacaoCredito",
    "DataConstituicaoDefinitiva",
    "ValorOriginal",
    "Enquadramento",
    "Id",
    "RespostaStatus",
    "RespostaMensagem",
]

COLUNAS_LOTE = [
    "DataHora",
    "Lote",
    "Motivo",
    "CodigoMotivo",
    "Descricao",
    "AutosInformados",
    "AutosLocalizados",
    "AutosNaoLocalizados",
    "AutosConfirmadosTemporarios",
    "Status",
    "Mensagem",
    "DuracaoSegundos",
]

LogFn = Optional[Callable[[str], None]]
ProgressFn = Optional[Callable[[Dict[str, Any]], None]]


# ==========================================================
# HELPERS
# ==========================================================
def _log(log: LogFn, mensagem: str) -> None:
    if log:
        try:
            log(mensagem)
        except Exception:
            pass


def _emitir_progresso(progresso: ProgressFn, dados: Dict[str, Any]) -> None:
    if progresso:
        try:
            progresso(dados)
        except Exception:
            pass


def _guid(session: requests.Session) -> str:
    guid = getattr(session, "_sior_lt_guid_extincao_cobranca", None)
    if not guid:
        guid = str(uuid.uuid4())
        setattr(session, "_sior_lt_guid_extincao_cobranca", guid)
    return guid


def renovar_lt_guid(session: requests.Session) -> str:
    guid = str(uuid.uuid4())
    setattr(session, "_sior_lt_guid_extincao_cobranca", guid)
    return guid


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


def _texto_resposta(resp: requests.Response, limite: int = 1200) -> str:
    try:
        return json.dumps(resp.json(), ensure_ascii=False)[:limite]
    except Exception:
        return str(resp.text or "")[:limite]


def _numero_auto(item: Dict[str, Any]) -> str:
    return str(item.get("NumeroAuto") or item.get("Auto") or "").strip().upper()


def _data_constituicao(item: Dict[str, Any]) -> str:
    valor = item.get("DataConstituicaoDefinitiva")
    if isinstance(valor, dict):
        return str(valor.get("DateString") or valor.get("DateStringWeekDay") or "")
    return str(valor or "")


def _resposta_mensagem(content: Any) -> str:
    if not isinstance(content, dict):
        return str(content or "")[:800]

    mensagens: List[str] = []
    for chave in ("message", "Message", "mensagem", "Mensagem"):
        if content.get(chave):
            mensagens.append(str(content.get(chave)))

    for acao in content.get("actions") or []:
        if not isinstance(acao, dict):
            continue
        options = acao.get("options") or {}
        if isinstance(options, dict) and options.get("message"):
            mensagens.append(str(options.get("message")))

    return " | ".join(dict.fromkeys(mensagens))[:800]


def _headers_ajax(
    session: requests.Session,
    *,
    content_type: Optional[str] = None,
    referer: str = URL_TELA_EXTINCAO,
) -> Dict[str, str]:
    headers = {
        "Accept": "*/*",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Origin": BASE_HOST,
        "Referer": referer,
        "Host": "servicos.dnit.gov.br",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "X-Lt-Session-Guid": _guid(session),
        "X-Requested-With": "XMLHttpRequest",
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def _headers_html(session: requests.Session) -> Dict[str, str]:
    return {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": f"{BASE_SIOR}/",
        "Host": "servicos.dnit.gov.br",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "X-Lt-Session-Guid": _guid(session),
    }


def preparar_headers_extincao(session: requests.Session) -> None:
    session.headers.update(
        {
            "Accept": "*/*",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
            "Origin": BASE_HOST,
            "Referer": URL_TELA_EXTINCAO,
            "Host": "servicos.dnit.gov.br",
            "X-Lt-Session-Guid": _guid(session),
            "X-Requested-With": "XMLHttpRequest",
        }
    )


def _request_com_retentativa(
    session: requests.Session,
    method: str,
    url: str,
    *,
    descricao: str,
    timeout: int = TIMEOUT_PADRAO,
    max_tentativas: int = MAX_TENTATIVAS,
    **kwargs,
) -> requests.Response:
    ultimo_erro: Optional[Exception] = None
    max_tentativas = max(1, int(max_tentativas))

    for tentativa in range(1, max_tentativas + 1):
        try:
            resp = session.request(method, url, timeout=timeout, **kwargs)
        except requests.RequestException as ex:
            ultimo_erro = ex
            if tentativa >= max_tentativas:
                break
            time.sleep(min(2 * tentativa, 5))
            continue

        if resp.status_code in (408, 425, 429, 500, 502, 503, 504) and tentativa < max_tentativas:
            time.sleep(min(2 * tentativa, 5))
            continue

        return resp

    raise RuntimeError(f"Falha de conexão em {descricao}: {ultimo_erro}")


def _validar_resposta_autenticada(
    resp: requests.Response,
    descricao: str,
    status_aceitos: Sequence[int] = (200,),
) -> None:
    if resp.status_code not in status_aceitos:
        raise RuntimeError(
            f"{descricao} falhou. HTTP {resp.status_code}: {_texto_resposta(resp)}"
        )

    if _sessao_expirada_texto(resp.text or ""):
        raise RuntimeError(f"Sessão SIOR expirada durante {descricao}.")


def _autos_texto(autos: Iterable[str]) -> str:
    valores = [str(auto or "").strip().upper() for auto in autos if str(auto or "").strip()]
    return "\r\n".join(valores) + ("\r\n" if valores else "")


def _chunks(lista: Sequence[Any], tamanho: int) -> Iterable[Sequence[Any]]:
    for inicio in range(0, len(lista), tamanho):
        yield lista[inicio:inicio + tamanho]


# ==========================================================
# REQUESTS DA TELA
# ==========================================================
def inicializar_tela_extincao(
    session: requests.Session,
    log: LogFn = None,
    renovar_guid: bool = True,
) -> None:
    if renovar_guid:
        renovar_lt_guid(session)

    preparar_headers_extincao(session)
    _log(log, "🌐 Inicializando tela de Extinção de Cobrança via requests.Session...")

    resp = _request_com_retentativa(
        session,
        "GET",
        URL_TELA_EXTINCAO,
        descricao="inicialização da tela de Extinção de Cobrança",
        headers=_headers_html(session),
        allow_redirects=True,
    )
    _validar_resposta_autenticada(
        resp,
        "Acesso à tela de Extinção de Cobrança",
        status_aceitos=(200, 201, 204),
    )
    _log(log, "✅ Tela de Extinção de Cobrança inicializada.")


def criar_sessao_isolada_lote(
    session_base: requests.Session,
    lote: int,
    log: LogFn = None,
) -> requests.Session:
    """
    Cria uma sessão HTTP exclusiva para um único lote.

    O SIOR mantém a lista temporária de autos no ASP.NET_SessionId. Se a
    mesma sessão for reutilizada, os autos confirmados em um lote podem
    permanecer no estado temporário e se somar ao lote seguinte. O endpoint
    Create então recebe mais de 100 autos, mesmo que o código Python tenha
    enviado somente 100.

    Para evitar o acúmulo, copiamos os cookies de autenticação, mas não o
    ASP.NET_SessionId. Ao abrir a tela, o servidor cria uma sessão ASP.NET
    nova e vazia para aquele lote. A sessão é fechada ao final do lote.
    """
    sessao_lote = requests.Session()
    sessao_lote.headers.update(dict(session_base.headers))

    for cookie in session_base.cookies:
        if str(cookie.name or "").casefold() == "asp.net_sessionid".casefold():
            continue

        kwargs: Dict[str, Any] = {
            "path": cookie.path or "/",
        }
        if cookie.domain:
            kwargs["domain"] = cookie.domain
        if cookie.expires is not None:
            kwargs["expires"] = cookie.expires
        if cookie.secure is not None:
            kwargs["secure"] = cookie.secure

        try:
            sessao_lote.cookies.set(cookie.name, cookie.value, **kwargs)
        except Exception:
            sessao_lote.cookies.set(cookie.name, cookie.value)

    inicializar_tela_extincao(
        sessao_lote,
        log=None,
        renovar_guid=True,
    )

    _log(
        log,
        f"🔄 Lote {lote}: sessão temporária exclusiva iniciada; "
        "a lista de autos começa vazia.",
    )
    return sessao_lote


def consultar_infracoes_para_extincao(
    session: requests.Session,
    autos: Sequence[str],
) -> Dict[str, Any]:
    payload = {
        "sort": "",
        "page": 1,
        "pageSize": LIMITE_AUTOS_POR_LOTE,
        "group": "",
        "filter": "",
        "NumeroAuto": _autos_texto(autos),
        "NUPSapiensSei": "",
        "Devedor": "",
    }

    resp = _request_com_retentativa(
        session,
        "POST",
        URL_LIST_CONSULTA,
        descricao="consulta dos autos para extinção",
        headers=_headers_ajax(
            session,
            content_type="application/x-www-form-urlencoded; charset=UTF-8",
        ),
        data=payload,
    )
    _validar_resposta_autenticada(resp, "Consulta dos autos para extinção")

    try:
        content = resp.json()
    except Exception as ex:
        raise RuntimeError(
            f"Resposta inválida em ListInfracoesConsulta: {_texto_resposta(resp)}"
        ) from ex

    dados = content.get("Data") or []
    if not isinstance(dados, list):
        raise RuntimeError(f"Formato inesperado em ListInfracoesConsulta: {content}")

    return {
        "dados": dados,
        "total": int(content.get("Total") or len(dados)),
        "json": content,
    }


def adicionar_todas_infracoes(
    session: requests.Session,
    autos: Sequence[str],
    *,
    return_total: bool,
) -> Dict[str, Any]:
    payload = {
        "NumeroAuto": _autos_texto(autos),
        "returnTotal": bool(return_total),
    }

    resp = _request_com_retentativa(
        session,
        "POST",
        URL_ADD_ALL,
        descricao="inclusão temporária dos autos",
        max_tentativas=1,
        headers=_headers_ajax(session, content_type="application/json; charset=UTF-8"),
        json=payload,
    )
    _validar_resposta_autenticada(resp, "Inclusão temporária dos autos")

    texto = str(resp.text or "").strip()
    if not texto:
        return {"Total": None, "raw": ""}

    try:
        return resp.json()
    except Exception:
        return {"Total": None, "raw": texto}


def listar_infracoes_temporarias(
    session: requests.Session,
    page_size: int = LIMITE_AUTOS_POR_LOTE,
) -> Dict[str, Any]:
    """Lista todos os registros da grade temporária, percorrendo as páginas.

    O SIOR limita ``Data`` ao ``pageSize`` mesmo quando ``Total`` é maior.
    A paginação evita interpretar essa diferença como falha do lote.
    """
    page_size = max(1, int(page_size))
    pagina = 1
    todos_dados: List[Dict[str, Any]] = []
    total_api: Optional[int] = None
    ultimo_content: Dict[str, Any] = {}

    while True:
        params = {
            "sort": "",
            "page": pagina,
            "pageSize": page_size,
            "group": "",
            "filter": "",
            "_": int(time.time() * 1000),
        }

        resp = _request_com_retentativa(
            session,
            "GET",
            URL_LIST_INSERIDAS,
            descricao=f"listagem dos autos temporários - página {pagina}",
            headers=_headers_ajax(session),
            params=params,
        )
        _validar_resposta_autenticada(resp, "Listagem dos autos temporários")

        try:
            content = resp.json()
        except Exception as ex:
            raise RuntimeError(
                f"Resposta inválida em ListInfracoes: {_texto_resposta(resp)}"
            ) from ex

        ultimo_content = content if isinstance(content, dict) else {}
        dados_pagina = ultimo_content.get("Data") or []
        if not isinstance(dados_pagina, list):
            raise RuntimeError(
                f"Formato inesperado em ListInfracoes: {ultimo_content}"
            )

        if total_api is None:
            try:
                total_api = int(ultimo_content.get("Total") or len(dados_pagina))
            except (TypeError, ValueError):
                total_api = len(dados_pagina)

        todos_dados.extend(dados_pagina)

        if not dados_pagina:
            break
        if len(todos_dados) >= int(total_api or 0):
            break
        if len(dados_pagina) < page_size:
            break

        pagina += 1
        # Proteção apenas contra paginação anômala; não interfere nos lotes.
        if pagina > 1000:
            break

    return {
        "dados": todos_dados,
        "total": int(total_api if total_api is not None else len(todos_dados)),
        "json": ultimo_content,
        "paginas": pagina,
    }


def registrar_extincao(
    session: requests.Session,
    codigo_motivo: int,
    descricao: str,
) -> Dict[str, Any]:
    # O uso de ``files`` com tuplas (None, valor) faz o requests gerar
    # multipart/form-data com boundary correto e UTF-8, sem montar o corpo à mão.
    files = {
        "CodigoMotivo": (None, str(int(codigo_motivo))),
        "Descricao": (None, str(descricao or "")),
        "submitOrigin": (None, "undefined"),
    }

    headers = _headers_ajax(session)
    headers.pop("Content-Type", None)

    resp = _request_com_retentativa(
        session,
        "POST",
        URL_CREATE,
        descricao="registro da extinção",
        max_tentativas=1,
        headers=headers,
        files=files,
    )
    _validar_resposta_autenticada(resp, "Registro da extinção")

    try:
        content = resp.json()
    except Exception as ex:
        raise RuntimeError(
            f"Resposta inválida no registro da extinção: {_texto_resposta(resp)}"
        ) from ex

    if str(content.get("status") or "").lower() != "ok":
        raise RuntimeError(f"SIOR retornou status inesperado ao registrar extinção: {content}")

    return content


def _erro_limite_maximo_100(ex: Exception) -> bool:
    texto = str(ex or "").casefold()
    return (
        "limite máximo de 100 autos".casefold() in texto
        or "limite maximo de 100 autos" in texto
    )


def executar_bloco_create_max_100(
    session_base: requests.Session,
    sessao_inicial: requests.Session,
    autos: Sequence[str],
    codigo_motivo: int,
    descricao: str,
    lote: int,
    log: LogFn = None,
    max_tentativas_contexto: int = 3,
) -> Tuple[requests.Session, Dict[str, Any], Dict[str, Any]]:
    """
    Executa AddAllInfracoes + ListInfracoes + Create em contexto isolado.

    Cada tentativa usa no máximo 100 autos. Se o SIOR indicar que a lista
    temporária acumulou mais de 100 itens, a sessão daquele lote é descartada
    e uma nova sessão ASP.NET é criada antes de repetir o mesmo bloco.
    """
    autos_normalizados = [
        str(auto or "").strip().upper()
        for auto in autos
        if str(auto or "").strip()
    ]

    if not autos_normalizados:
        raise ValueError("Nenhum auto válido foi informado para o Create.")

    if len(autos_normalizados) > LIMITE_AUTOS_POR_LOTE:
        raise ValueError(
            f"O bloco recebeu {len(autos_normalizados)} autos. "
            f"O limite do SIOR é {LIMITE_AUTOS_POR_LOTE}."
        )

    sessao_atual = sessao_inicial
    ultima_excecao: Optional[Exception] = None

    for tentativa in range(1, max(1, int(max_tentativas_contexto)) + 1):
        if tentativa > 1:
            try:
                sessao_atual.close()
            except Exception:
                pass
            sessao_atual = criar_sessao_isolada_lote(
                session_base,
                lote=lote,
                log=log,
            )

        _log(
            log,
            f"📦 Lote {lote}: preparando bloco {tentativa}/"
            f"{max_tentativas_contexto} com {len(autos_normalizados)} auto(s).",
        )

        try:
            total_resp = adicionar_todas_infracoes(
                sessao_atual,
                autos_normalizados,
                return_total=True,
            )
            total_informado = total_resp.get("Total")
            if total_informado is not None:
                try:
                    total_informado = int(total_informado)
                except (TypeError, ValueError):
                    total_informado = None

            adicionar_todas_infracoes(
                sessao_atual,
                autos_normalizados,
                return_total=False,
            )

            temporarios = listar_infracoes_temporarias(
                sessao_atual,
                page_size=LIMITE_AUTOS_POR_LOTE,
            )
            total_temporarios = int(temporarios.get("total") or 0)

            if total_temporarios > LIMITE_AUTOS_POR_LOTE:
                ultima_excecao = RuntimeError(
                    f"A sessão temporária acumulou {total_temporarios} autos."
                )
                _log(
                    log,
                    f"⚠️ Lote {lote}: a sessão temporária acumulou "
                    f"{total_temporarios} autos. O Create não será chamado nessa "
                    "sessão; criando um novo contexto e repetindo o mesmo bloco.",
                )
                continue

            if total_informado is not None and total_informado != len(autos_normalizados):
                _log(
                    log,
                    f"⚠️ Lote {lote}: AddAllInfracoes informou Total="
                    f"{total_informado}; foram enviados {len(autos_normalizados)} autos.",
                )

            _log(
                log,
                f"📤 Lote {lote}: chamando Create com bloco de "
                f"{len(autos_normalizados)} auto(s).",
            )

            resposta_create = registrar_extincao(
                sessao_atual,
                codigo_motivo=codigo_motivo,
                descricao=descricao,
            )
            return sessao_atual, resposta_create, temporarios

        except Exception as ex:
            ultima_excecao = ex
            if _erro_limite_maximo_100(ex):
                _log(
                    log,
                    f"⚠️ Lote {lote}: o SIOR detectou acúmulo acima de 100 autos. "
                    "A sessão será descartada e o mesmo bloco será repetido em "
                    "um contexto novo.",
                )
                continue
            raise

    raise RuntimeError(
        f"Não foi possível criar um contexto temporário limpo para o lote {lote} "
        f"após {max_tentativas_contexto} tentativa(s): {ultima_excecao}"
    )


# ==========================================================
# LOGS
# ==========================================================
def _registro_auto(
    *,
    lote: int,
    ordem: int,
    auto: str,
    motivo: str,
    codigo_motivo: int,
    descricao: str,
    status: str,
    etapa: str,
    mensagem: str,
    detalhe: Optional[Dict[str, Any]] = None,
    resposta: Any = None,
) -> Dict[str, Any]:
    detalhe = detalhe or {}
    return {
        "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "Lote": lote,
        "Ordem": ordem,
        "Auto": auto,
        "Motivo": motivo,
        "CodigoMotivo": codigo_motivo,
        "Descricao": descricao,
        "Status": status,
        "Etapa": etapa,
        "Mensagem": mensagem,
        "InfracaoCodigoProcesso": detalhe.get("InfracaoCodigoProcesso", ""),
        "NUPSapiensSei": detalhe.get("NUPSapiensSei", ""),
        "Devedor": detalhe.get("Devedor", ""),
        "TipoRecuperacaoCredito": detalhe.get("TipoRecuperacaoCredito", ""),
        "DataConstituicaoDefinitiva": _data_constituicao(detalhe),
        "ValorOriginal": detalhe.get("ValorOriginal", ""),
        "Enquadramento": detalhe.get("Enquadramento", ""),
        "Id": detalhe.get("Id", ""),
        "RespostaStatus": resposta.get("status", "") if isinstance(resposta, dict) else "",
        "RespostaMensagem": _resposta_mensagem(resposta),
    }


def _garantir_colunas(df: pd.DataFrame, colunas: Sequence[str]) -> pd.DataFrame:
    for coluna in colunas:
        if coluna not in df.columns:
            df[coluna] = ""
    return df[list(colunas)]


# ==========================================================
# PIPELINE COMPLETO
# ==========================================================
def executar_extincoes_cobranca(
    session: requests.Session,
    df_molde: pd.DataFrame,
    log: LogFn = None,
    progresso: ProgressFn = None,
    limite_lote: int = LIMITE_AUTOS_POR_LOTE,
    pausa_entre_lotes: float = 0.5,
    abortar_em_lista_temporaria_preexistente: bool = False,
) -> Dict[str, pd.DataFrame]:
    """
    Executa a extinção agrupando por CódigoMotivo + Descrição e dividindo
    cada grupo em lotes de até 100 autos.

    O agrupamento é obrigatório porque o endpoint ``Create`` aplica um único
    motivo e uma única descrição a todos os autos que estiverem na lista
    temporária da sessão.
    """
    if df_molde is None or df_molde.empty:
        return {
            "logs": pd.DataFrame(columns=COLUNAS_LOG),
            "lotes": pd.DataFrame(columns=COLUNAS_LOTE),
        }

    limite_lote = max(1, min(int(limite_lote), LIMITE_AUTOS_POR_LOTE))
    df = df_molde.reset_index(drop=True).copy()
    total_autos = len(df)

    # Preserva a ordem original dentro de cada combinação Motivo/Descrição.
    grupos: List[Tuple[Tuple[Any, ...], pd.DataFrame]] = list(
        df.groupby(
            ["CodigoMotivo", "Motivo", "Descricao"],
            sort=False,
            dropna=False,
        )
    )

    lotes_planejados: List[Tuple[int, int, str, str, pd.DataFrame]] = []
    numero_lote = 0
    for (codigo_motivo, motivo, descricao), grupo in grupos:
        indices = list(range(len(grupo)))
        for bloco_indices in _chunks(indices, limite_lote):
            numero_lote += 1
            bloco = grupo.iloc[list(bloco_indices)].copy()
            lotes_planejados.append(
                (
                    numero_lote,
                    int(codigo_motivo),
                    str(motivo),
                    str(descricao),
                    bloco,
                )
            )

    registros_logs: List[Dict[str, Any]] = []
    registros_lotes: List[Dict[str, Any]] = []
    processados = 0
    sucessos = 0
    erros = 0
    autos_extintos = 0
    inicio_execucao = time.monotonic()
    duracoes_por_auto = deque(maxlen=300)

    def emitir(fase: str, mensagem: str) -> None:
        decorrido = max(0.0, time.monotonic() - inicio_execucao)
        restantes = max(0, total_autos - processados)
        percentual = processados / total_autos * 100.0 if total_autos else 100.0

        media_segundos = None
        velocidade = None
        eta = None
        previsao = None
        if duracoes_por_auto:
            media_segundos = sum(duracoes_por_auto) / len(duracoes_por_auto)
            if media_segundos > 0:
                velocidade = 60.0 / media_segundos
                eta = media_segundos * restantes
                previsao = (
                    datetime.now() + timedelta(seconds=eta)
                ).strftime("%d/%m/%Y %H:%M:%S")

        if fase == "concluido":
            eta = 0.0
            previsao = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
            percentual = 100.0

        _emitir_progresso(
            progresso,
            {
                "fase": fase,
                "mensagem": mensagem,
                "processados": processados,
                "total": total_autos,
                "restantes": restantes,
                "percentual": percentual,
                "tempo_decorrido_segundos": decorrido,
                "media_segundos_auto": media_segundos,
                "velocidade_autos_min": velocidade,
                "eta_segundos": eta,
                "previsao_termino": previsao,
                "sucessos": sucessos,
                "erros": erros,
                "autos_extintos": autos_extintos,
                "lotes_processados": len(registros_lotes),
                "lotes_total": len(lotes_planejados),
            },
        )

    emitir(
        "iniciando",
        f"Preparando {total_autos} auto(s) em {len(lotes_planejados)} lote(s).",
    )

    # A grade temporária pode conservar itens/snapshots de lotes anteriores.
    # Ela é usada somente como diagnóstico e nunca interrompe o processamento.
    try:
        lista_inicial = listar_infracoes_temporarias(
            session,
            page_size=LIMITE_AUTOS_POR_LOTE,
        )
        autos_iniciais = {
            _numero_auto(item)
            for item in lista_inicial.get("dados", [])
            if _numero_auto(item)
        }
        if autos_iniciais:
            _log(
                log,
                "⚠️ A lista temporária já contém "
                f"{len(autos_iniciais)} auto(s). A informação será mantida apenas "
                "como diagnóstico; os lotes da planilha continuarão sendo processados.",
            )
    except Exception as ex:
        _log(
            log,
            f"⚠️ Não foi possível consultar a lista temporária inicial: {ex}. "
            "A execução continuará normalmente.",
        )

    for lote, codigo_motivo, motivo, descricao, bloco in lotes_planejados:
        inicio_lote = time.monotonic()
        autos_lote = [str(v).strip().upper() for v in bloco["Auto"].tolist()]
        ordem_por_auto = {
            str(row.get("Auto", "")).strip().upper(): int(row.get("OrdemOriginal") or idx + 1)
            for idx, row in bloco.iterrows()
        }
        status_lote = "ERRO"
        mensagem_lote = "Lote não processado."
        localizados: Dict[str, Dict[str, Any]] = {}
        nao_localizados: List[str] = []
        temporarios_confirmados: List[str] = []
        quantidade_finalizada_lote = 0
        staging_iniciado = False
        sessao_lote: Optional[requests.Session] = None

        try:
            if len(autos_lote) > LIMITE_AUTOS_POR_LOTE:
                raise RuntimeError(
                    f"Erro interno de loteamento: o lote {lote} possui "
                    f"{len(autos_lote)} autos. O máximo permitido é "
                    f"{LIMITE_AUTOS_POR_LOTE}."
                )

            sessao_lote = criar_sessao_isolada_lote(
                session,
                lote=lote,
                log=log,
            )

            _log(
                log,
                f"🚀 Lote {lote}/{len(lotes_planejados)}: {len(autos_lote)} auto(s), "
                f"motivo {motivo} (código {codigo_motivo}).",
            )
            emitir(
                "processando",
                f"Consultando lote {lote}/{len(lotes_planejados)} com {len(autos_lote)} auto(s).",
            )

            consulta = consultar_infracoes_para_extincao(sessao_lote, autos_lote)
            for item in consulta.get("dados", []):
                numero = _numero_auto(item)
                if numero:
                    localizados[numero] = item

            nao_localizados = [auto for auto in autos_lote if auto not in localizados]
            for auto in nao_localizados:
                registros_logs.append(
                    _registro_auto(
                        lote=lote,
                        ordem=ordem_por_auto.get(auto, 0),
                        auto=auto,
                        motivo=motivo,
                        codigo_motivo=codigo_motivo,
                        descricao=descricao,
                        status="ERRO",
                        etapa="CONSULTA",
                        mensagem="Auto não localizado pelo SIOR para extinção.",
                    )
                )
                erros += 1
                processados += 1
                quantidade_finalizada_lote += 1

            autos_validos = [auto for auto in autos_lote if auto in localizados]
            if not autos_validos:
                mensagem_lote = "Nenhum auto do lote foi localizado; registro não enviado."
                _log(log, f"⚠ Lote {lote}: {mensagem_lote}")
                continue

            if len(autos_validos) > LIMITE_AUTOS_POR_LOTE:
                raise RuntimeError(
                    f"O lote {lote} possui {len(autos_validos)} autos válidos, "
                    f"acima do limite de {LIMITE_AUTOS_POR_LOTE}."
                )

            # O bloco abaixo é executado em uma sessão ASP.NET exclusiva.
            # Se o SIOR acumular itens e ultrapassar 100, o contexto é descartado
            # e o mesmo lote é repetido automaticamente em uma nova sessão.
            staging_iniciado = True
            sessao_lote, resposta_create, temporarios = executar_bloco_create_max_100(
                session_base=session,
                sessao_inicial=sessao_lote,
                autos=autos_validos,
                codigo_motivo=codigo_motivo,
                descricao=descricao,
                lote=lote,
                log=log,
            )

            dados_temporarios = temporarios.get("dados", []) or []
            mapa_temporarios = {
                _numero_auto(item): item
                for item in dados_temporarios
                if _numero_auto(item)
            }
            temporarios_confirmados = [
                auto for auto in autos_validos if auto in mapa_temporarios
            ]

            mensagem_create = _resposta_mensagem(resposta_create) or "Cadastro realizado com sucesso."
            for auto in autos_validos:
                detalhe = mapa_temporarios.get(auto) or localizados.get(auto) or {}
                registros_logs.append(
                    _registro_auto(
                        lote=lote,
                        ordem=ordem_por_auto.get(auto, 0),
                        auto=auto,
                        motivo=motivo,
                        codigo_motivo=codigo_motivo,
                        descricao=descricao,
                        status="SUCESSO",
                        etapa="CREATE",
                        mensagem=mensagem_create,
                        detalhe=detalhe,
                        resposta=resposta_create,
                    )
                )
                sucessos += 1
                autos_extintos += 1
                processados += 1
                quantidade_finalizada_lote += 1

            status_lote = "SUCESSO" if not nao_localizados else "PARCIAL"
            mensagem_lote = (
                f"{len(autos_validos)} auto(s) extinto(s) com sucesso"
                + (f"; {len(nao_localizados)} não localizado(s)." if nao_localizados else ".")
            )
            _log(log, f"✅ Lote {lote}: {mensagem_lote}")

            # O endpoint ListInfracoes pode conservar snapshots ou itens de
            # lotes anteriores. O resultado global do Create é a confirmação
            # usada para registrar sucesso dos autos enviados no lote atual.
            _log(
                log,
                f"➡️ Lote {lote} concluído. Preparando o próximo lote, se houver.",
            )

        except Exception as ex:
            status_lote = "ERRO"
            mensagem_lote = str(ex)
            _log(log, f"❌ Lote {lote}: {mensagem_lote}")

            # Registra como erro apenas os autos do lote que ainda não receberam
            # resultado individual (ex.: falha no AddAll ou Create).
            autos_ja_registrados = {
                str(item.get("Auto") or "").strip().upper()
                for item in registros_logs
                if int(item.get("Lote") or 0) == lote
            }
            pendentes = [auto for auto in autos_lote if auto not in autos_ja_registrados]
            for auto in pendentes:
                detalhe = localizados.get(auto, {})
                registros_logs.append(
                    _registro_auto(
                        lote=lote,
                        ordem=ordem_por_auto.get(auto, 0),
                        auto=auto,
                        motivo=motivo,
                        codigo_motivo=codigo_motivo,
                        descricao=descricao,
                        status="ERRO",
                        etapa="LOTE",
                        mensagem=mensagem_lote,
                        detalhe=detalhe,
                    )
                )
                erros += 1
                processados += 1
                quantidade_finalizada_lote += 1

        finally:
            if sessao_lote is not None:
                try:
                    sessao_lote.close()
                except Exception:
                    pass

            duracao_lote = max(0.001, time.monotonic() - inicio_lote)
            divisor = max(1, quantidade_finalizada_lote or len(autos_lote))
            duracao_media_auto = duracao_lote / divisor
            for _ in range(divisor):
                duracoes_por_auto.append(duracao_media_auto)

            registros_lotes.append(
                {
                    "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                    "Lote": lote,
                    "Motivo": motivo,
                    "CodigoMotivo": codigo_motivo,
                    "Descricao": descricao,
                    "AutosInformados": len(autos_lote),
                    "AutosLocalizados": len(localizados),
                    "AutosNaoLocalizados": len(nao_localizados),
                    "AutosConfirmadosTemporarios": len(temporarios_confirmados),
                    "Status": status_lote,
                    "Mensagem": mensagem_lote,
                    "DuracaoSegundos": round(duracao_lote, 3),
                }
            )

            fase = "concluido" if processados >= total_autos else "processando"
            emitir(
                fase,
                (
                    f"Execução concluída: {sucessos} sucesso(s), {erros} erro(s)."
                    if fase == "concluido"
                    else f"Lote {lote}/{len(lotes_planejados)} finalizado."
                ),
            )

            if pausa_entre_lotes and lote < len(lotes_planejados):
                time.sleep(max(0.0, float(pausa_entre_lotes)))

        # Falhas são restritas ao lote atual. O fluxo sempre tenta o próximo
        # lote para concluir toda a planilha e registrar sucessos/erros individuais.
        if status_lote == "ERRO":
            _log(
                log,
                f"➡️ Lote {lote} terminou com erro. Prosseguindo para o próximo lote.",
            )

    df_logs = _garantir_colunas(pd.DataFrame(registros_logs), COLUNAS_LOG)
    df_lotes = _garantir_colunas(pd.DataFrame(registros_lotes), COLUNAS_LOTE)

    # Fallback: registra qualquer linha que, por falha inesperada, não tenha
    # recebido resultado individual durante a passagem por todos os lotes.
    autos_com_log = set(df_logs["Auto"].astype(str).str.upper()) if not df_logs.empty else set()
    faltantes_finais = df[~df["Auto"].astype(str).str.upper().isin(autos_com_log)]
    for _, row in faltantes_finais.iterrows():
        df_logs.loc[len(df_logs)] = _registro_auto(
            lote=0,
            ordem=int(row.get("OrdemOriginal") or 0),
            auto=str(row.get("Auto") or "").strip().upper(),
            motivo=str(row.get("Motivo") or ""),
            codigo_motivo=int(row.get("CodigoMotivo") or 0),
            descricao=str(row.get("Descricao") or ""),
            status="ERRO",
            etapa="FALHA_INESPERADA",
            mensagem="A linha não recebeu resultado individual durante o processamento.",
        )

    df_logs = _garantir_colunas(df_logs, COLUNAS_LOG)
    df_logs = df_logs.sort_values(["Ordem", "Lote"], kind="stable").reset_index(drop=True)

    return {
        "logs": df_logs,
        "lotes": df_lotes,
    }
