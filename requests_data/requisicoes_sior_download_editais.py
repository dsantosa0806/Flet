# ==========================================================
# REQUISIÇÕES SIOR - DOWNLOAD DE EDITAIS NA / NP E DOU
# ==========================================================
from __future__ import annotations

import html
import json
import os
import re
import time
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlparse

import pandas as pd
import requests
from bs4 import BeautifulSoup


# ==========================================================
# URLS / CONSTANTES
# ==========================================================
BASE_HOST = "https://servicos.dnit.gov.br"
BASE_SIOR = f"{BASE_HOST}/sior"

CONFIG_TIPOS_EDITAL: Dict[str, Dict[str, str]] = {
    "NA": {
        "rotulo": "Notificação da Autuação (NA)",
        "rota": "NotificacaoEditalNA",
    },
    "NP": {
        "rotulo": "Notificação de Penalidade (NP)",
        "rota": "NotificacaoEditalNPMulta",
    },
}

ROTULO_EDITAL_COMPLETO = "Edital Completo"
ROTULO_DOU = "Publicação do Edital no DOU (Extrato Resumido)"

TIPOS_DOCUMENTO_VALIDOS = {
    "EDITAL_NA",
    "DOU_NA",
    "EDITAL_NP",
    "DOU_NP",
}

PASTAS_TIPO_DOCUMENTO = {
    "EDITAL_NA": "Edital NA",
    "DOU_NA": "DOU NA",
    "EDITAL_NP": "Edital NP",
    "DOU_NP": "DOU NP",
}

TIMEOUT_LISTAGEM = 90
TIMEOUT_DETALHES = 90
TIMEOUT_DOWNLOAD = 600
MAX_TENTATIVAS_HTTP = 3
TENTATIVAS_LISTAGEM_VAZIA = 4
PAUSA_LISTAGEM_VAZIA = 2.0
PAUSA_ENTRE_REQUESTS = 0.20

COLUNAS_LOG = [
    "DataHora",
    "Ordem",
    "NumeroEdital",
    "Categoria",
    "TipoDocumento",
    "IdEdital",
    "Status",
    "Mensagem",
    "NomeArquivo",
    "CaminhoArquivo",
    "URLDownload",
    "HTTPStatus",
    "TamanhoBytes",
]

LogFn = Optional[Callable[[str], None]]
ProgressFn = Optional[Callable[[Dict[str, Any]], None]]


# ==========================================================
# HELPERS GERAIS
# ==========================================================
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


def _normalizar_texto(valor: Any) -> str:
    texto = html.unescape(str(valor or ""))
    return re.sub(r"\s+", " ", texto).strip().casefold()


def normalizar_numero_edital(valor: Any) -> str:
    """Normaliza 7/2022, 007/2022 ou 007-2022 para 007/2022."""
    texto = str(valor or "").strip()
    texto = texto.replace("\\", "/").replace("-", "/")
    texto = re.sub(r"\s+", "", texto)

    match = re.fullmatch(r"(\d{1,4})/(\d{4})", texto)
    if not match:
        raise ValueError(
            f"Edital inválido: {valor}. Use o formato 007/2022, separado por TAB ou quebra de linha."
        )

    numero = int(match.group(1))
    ano = int(match.group(2))
    if numero <= 0:
        raise ValueError(f"Edital inválido: {valor}. O número deve ser maior que zero.")
    if ano < 1900 or ano > 2200:
        raise ValueError(f"Edital inválido: {valor}. Ano fora do intervalo esperado.")

    return f"{numero:03d}/{ano:04d}"


def normalizar_lista_editais(valores: Iterable[Any]) -> List[str]:
    editais: List[str] = []
    vistos = set()

    for valor in valores:
        if not str(valor or "").strip():
            continue
        edital = normalizar_numero_edital(valor)
        if edital in vistos:
            continue
        vistos.add(edital)
        editais.append(edital)

    if not editais:
        raise ValueError("Informe ao menos um número de edital.")
    return editais


def validar_tipos_documento(tipos_documento: Sequence[str]) -> List[str]:
    tipos: List[str] = []
    vistos = set()

    for valor in tipos_documento or []:
        tipo = str(valor or "").strip().upper()
        if not tipo:
            continue
        if tipo not in TIPOS_DOCUMENTO_VALIDOS:
            raise ValueError(f"Tipo de documento inválido: {valor}.")
        if tipo in vistos:
            continue
        vistos.add(tipo)
        tipos.append(tipo)

    if not tipos:
        raise ValueError(
            "Selecione ao menos uma opção: Edital NA, DOU NA, Edital NP ou DOU NP."
        )
    return tipos


def _categoria_documento(tipo_documento: str) -> str:
    return "NA" if str(tipo_documento).upper().endswith("_NA") else "NP"


def _nome_amigavel_documento(tipo_documento: str) -> str:
    mapa = {
        "EDITAL_NA": "Edital NA",
        "DOU_NA": "DOU NA",
        "EDITAL_NP": "Edital NP",
        "DOU_NP": "DOU NP",
    }
    return mapa.get(str(tipo_documento).upper(), str(tipo_documento))


def _pasta_tipo_documento(tipo_documento: str) -> str:
    tipo = str(tipo_documento or "").strip().upper()
    if tipo not in PASTAS_TIPO_DOCUMENTO:
        raise ValueError(f"Tipo de documento inválido: {tipo_documento}.")
    return PASTAS_TIPO_DOCUMENTO[tipo]


def _nome_final_por_edital(numero_edital: str) -> str:
    return normalizar_numero_edital(numero_edital).replace("/", "-") + ".pdf"


# ==========================================================
# CONTEXTO LT / CABEÇALHOS
# ==========================================================
def _guid(session: requests.Session) -> str:
    """Retorna o GUID que o SIOR informou; começa vazio como nas capturas."""
    return str(getattr(session, "_sior_lt_guid_download_editais", "") or "")


def renovar_lt_guid(session: requests.Session) -> str:
    """Limpa o GUID sem criar UUID aleatório local."""
    setattr(session, "_sior_lt_guid_download_editais", "")
    return ""


def _capturar_lt_guid_da_resposta(session: requests.Session, texto_html: str) -> str:
    """Extrai o X-Lt-Session-Guid do script $.ajaxSetup retornado pelo SIOR."""
    texto = str(texto_html or "")
    padroes = (
        r"X-Lt-Session-Guid'\]\s*\|\|\s*'([^']*)'",
        r'X-Lt-Session-Guid"\]\s*\|\|\s*"([^"]*)"',
    )
    for padrao in padroes:
        match = re.search(padrao, texto, flags=re.IGNORECASE)
        if not match:
            continue
        guid = str(match.group(1) or "").strip()
        if guid:
            setattr(session, "_sior_lt_guid_download_editais", guid)
            return guid
    return _guid(session)


def preparar_headers_download_editais(session: requests.Session) -> None:
    """Prepara somente cabeçalhos globais que não interferem no GET do PDF."""
    session.headers.update(
        {
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/150.0.0.0 Safari/537.36"
            ),
        }
    )
    session.headers.pop("X-Lt-Session-Guid", None)
    session.headers.pop("X-Requested-With", None)


def _headers_ajax(
    session: requests.Session,
    referer: str,
    accept: str = "*/*",
) -> Dict[str, str]:
    return {
        "Accept": accept,
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": referer,
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "X-Lt-Session-Guid": _guid(session),
        "X-Requested-With": "XMLHttpRequest",
    }


def _headers_navegacao(referer: Optional[str] = None) -> Dict[str, str]:
    headers = {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "same-origin",
        "Upgrade-Insecure-Requests": "1",
    }
    if referer:
        headers["Referer"] = referer
    return headers




def _url_filtro_exata(categoria: str, numero_edital: str) -> str:
    """Monta a URL da tela exatamente no formato capturado no navegador."""
    tela = url_tela_categoria(categoria)
    query = urlencode(
        [
            ("NumeroEdital", normalizar_numero_edital(numero_edital)),
            ("SituacaoEdital", "2"),
            ("Bind", "true"),
            ("Page", "1"),
            ("PageSize", "20"),
        ],
        quote_via=quote,
        safe="",
    )
    return f"{tela}?{query}"


def _url_list_exata(
    categoria: str,
    numero_edital: str,
    timestamp_ms: Optional[int] = None,
    situacao_edital: Optional[str] = "2",
) -> str:
    """Monta a URL /List sem depender da serialização do requests."""
    pares = [
        ("sort", ""),
        ("page", "1"),
        ("pageSize", "20"),
        ("group", ""),
        ("filter", ""),
        ("numeroedital", normalizar_numero_edital(numero_edital)),
    ]
    if situacao_edital is not None:
        pares.append(("situacaoedital", str(situacao_edital)))
    pares.extend(
        [
            ("bind", "true"),
            ("calledfromapi", "true"),
            ("calledFromApi", "true"),
            ("_", str(timestamp_ms or int(time.time() * 1000))),
        ]
    )
    return f"{url_lista_categoria(categoria)}?{urlencode(pares, quote_via=quote, safe='')}"



def _navegar_e_aguardar(
    navegador: Any,
    url: str,
    *,
    timeout: int = 20,
) -> None:
    """Navega e aguarda o Chrome realmente assumir a URL/DOM esperados."""
    navegador.get(url)
    limite = time.monotonic() + max(3, int(timeout))
    caminho_esperado = urlparse(url).path.casefold()
    ultimo_url = ""
    while time.monotonic() < limite:
        try:
            ultimo_url = str(navegador.current_url or "")
            caminho_atual = urlparse(ultimo_url).path.casefold()
            pronto = navegador.execute_script(
                "return !!document.body && ['interactive','complete'].includes(document.readyState);"
            )
            if pronto and caminho_esperado in caminho_atual:
                return
        except Exception:
            pass
        time.sleep(0.25)
    raise RuntimeError(
        f"O navegador não estabilizou na URL esperada. Esperada: {url} | Atual: {ultimo_url}"
    )


def _guid_do_navegador(navegador: Any) -> str:
    if navegador is None:
        return ""
    try:
        valor = navegador.execute_script(
            """
            try {
                if (window.jQuery && $.ajaxSettings && $.ajaxSettings.headers) {
                    return $.ajaxSettings.headers['X-Lt-Session-Guid'] || '';
                }
            } catch (e) {}
            return '';
            """
        )
        return str(valor or "").strip()
    except Exception:
        return ""


def _sincronizar_session_com_navegador(
    session: requests.Session,
    navegador: Any,
) -> int:
    """Substitui os cookies SIOR da Session pelos cookies atuais do Chrome."""
    if session is None or navegador is None:
        return 0
    try:
        cookies = navegador.get_cookies()
    except Exception:
        return 0

    # Remove cookies antigos do mesmo domínio para evitar duplicidade entre
    # cookies persistidos e cookies vigentes do navegador.
    try:
        for cookie in list(session.cookies):
            dominio = str(getattr(cookie, "domain", "") or "").lstrip(".").lower()
            if dominio == "servicos.dnit.gov.br":
                try:
                    session.cookies.clear(domain=cookie.domain, path=cookie.path, name=cookie.name)
                except Exception:
                    pass
    except Exception:
        pass

    total = 0
    for cookie in cookies:
        nome = cookie.get("name")
        valor = cookie.get("value")
        if not nome or valor is None:
            continue
        dominio = str(cookie.get("domain") or "servicos.dnit.gov.br").lstrip(".")
        caminho = cookie.get("path") or "/"
        try:
            session.cookies.set(nome, valor, domain=dominio, path=caminho)
            total += 1
        except Exception:
            try:
                session.cookies.set(nome, valor)
                total += 1
            except Exception:
                pass
    return total


def _xhr_get_no_navegador(
    navegador: Any,
    url: str,
    *,
    accept: str,
    referer: Optional[str] = None,
    timeout: int = 90,
    log: LogFn = None,
    descricao: str = "requisição AJAX",
) -> Dict[str, Any]:
    """
    Executa o GET dentro do Chrome autenticado, no mesmo contexto do SIOR.

    Isso replica o XMLHttpRequest original e evita respostas vazias causadas
    por cookies duplicados ou por estado de sessão diferente entre Selenium e
    requests.Session.
    """
    if navegador is None:
        raise ValueError("Navegador não informado para o XMLHttpRequest do SIOR.")

    guid = _guid_do_navegador(navegador)
    try:
        navegador.set_script_timeout(max(30, int(timeout) + 15))
    except Exception:
        pass

    script = r"""
        const url = arguments[0];
        const accept = arguments[1];
        const guid = arguments[2] || '';
        const done = arguments[arguments.length - 1];
        try {
            const xhr = new XMLHttpRequest();
            xhr.open('GET', url, true);
            xhr.withCredentials = true;
            xhr.timeout = arguments[3] * 1000;
            xhr.setRequestHeader('Accept', accept);
            xhr.setRequestHeader('X-Requested-With', 'XMLHttpRequest');
            xhr.setRequestHeader('X-Lt-Session-Guid', guid);
            xhr.onreadystatechange = function() {
                if (xhr.readyState === 4) {
                    done({
                        status: xhr.status,
                        text: xhr.responseText || '',
                        responseURL: xhr.responseURL || url,
                        contentType: xhr.getResponseHeader('Content-Type') || '',
                        guid: guid
                    });
                }
            };
            xhr.onerror = function() {
                done({status: 0, text: '', responseURL: url, error: 'Erro de rede no XHR'});
            };
            xhr.ontimeout = function() {
                done({status: 0, text: '', responseURL: url, error: 'Timeout no XHR'});
            };
            xhr.send();
        } catch (e) {
            done({status: 0, text: '', responseURL: url, error: String(e)});
        }
    """

    _log(log, f"🌐 XHR navegador — {descricao}: {url}")
    resultado = navegador.execute_async_script(
        script,
        url,
        accept,
        guid,
        int(timeout),
    )
    if not isinstance(resultado, dict):
        raise RuntimeError(f"Resposta inválida do navegador em {descricao}: {resultado}")

    status = int(resultado.get("status") or 0)
    if status != 200:
        erro = resultado.get("error") or ""
        trecho = str(resultado.get("text") or "")[:500]
        raise RuntimeError(
            f"{descricao} falhou no navegador. HTTP {status}. {erro} {trecho}".strip()
        )
    return resultado

def _sessao_expirada(response: requests.Response) -> bool:
    if response.status_code in (401, 403):
        return True

    url_final = str(getattr(response, "url", "") or "").casefold()
    if "account/login" in url_final or "acesso.gov.br" in url_final:
        return True

    content_type = str(response.headers.get("Content-Type", "")).casefold()
    if "text/html" not in content_type:
        return False

    texto = (response.text or "")[:15000].casefold()
    indicadores = (
        "a sua sessão expirou",
        "/sior/account/login",
        "entrar com gov.br",
        "acesso.gov.br",
        "401 - unauthorized",
    )
    return any(indicador in texto for indicador in indicadores)


def _request_com_retentativa(
    session: requests.Session,
    method: str,
    url: str,
    *,
    descricao: str,
    timeout: int,
    log: LogFn = None,
    **kwargs,
) -> requests.Response:
    ultimo_erro: Optional[Exception] = None

    for tentativa in range(1, MAX_TENTATIVAS_HTTP + 1):
        try:
            response = session.request(method, url, timeout=timeout, **kwargs)

            if _sessao_expirada(response):
                raise RuntimeError(
                    "Sessão do SIOR expirada ou não autorizada. "
                    "Atualize o login do SIOR e tente novamente."
                )

            if response.status_code in (408, 425, 429, 500, 502, 503, 504):
                if tentativa < MAX_TENTATIVAS_HTTP:
                    espera = min(2 * tentativa, 8)
                    _log(
                        log,
                        f"⚠️ {descricao}: HTTP {response.status_code}. "
                        f"Nova tentativa em {espera}s.",
                    )
                    time.sleep(espera)
                    continue
            return response

        except RuntimeError:
            raise
        except requests.RequestException as ex:
            ultimo_erro = ex
            if tentativa >= MAX_TENTATIVAS_HTTP:
                break
            espera = min(2 * tentativa, 8)
            _log(
                log,
                f"⚠️ {descricao}: falha de conexão. Nova tentativa em {espera}s.",
            )
            time.sleep(espera)

    raise RuntimeError(f"Falha em {descricao}: {ultimo_erro}")


# ==========================================================
# ENDPOINTS
# ==========================================================
def url_tela_categoria(categoria: str) -> str:
    categoria = str(categoria).upper()
    if categoria not in CONFIG_TIPOS_EDITAL:
        raise ValueError(f"Categoria de edital inválida: {categoria}.")
    rota = CONFIG_TIPOS_EDITAL[categoria]["rota"]
    return f"{BASE_SIOR}/Infracao/{rota}"


def url_lista_categoria(categoria: str) -> str:
    return f"{url_tela_categoria(categoria)}/List"


def url_detalhes_categoria(categoria: str, edital_id: int) -> str:
    return f"{url_tela_categoria(categoria)}/Details/{int(edital_id)}"


def inicializar_tela_download_editais(
    session: requests.Session,
    categorias: Sequence[str],
    log: LogFn = None,
    renovar_guid: bool = True,
) -> None:
    if renovar_guid:
        renovar_lt_guid(session)
    preparar_headers_download_editais(session)

    for categoria in categorias:
        categoria = str(categoria).upper()
        tela = url_tela_categoria(categoria)
        url_abertura = f"{tela}?Bind=True"
        _log(log, f"🌐 GET inicial {categoria}: {url_abertura}")

        response = _request_com_retentativa(
            session,
            "GET",
            url_abertura,
            descricao=f"acesso à tela de editais {categoria}",
            timeout=TIMEOUT_LISTAGEM,
            log=log,
            headers=_headers_navegacao(f"{BASE_SIOR}/"),
            allow_redirects=True,
        )
        if response.status_code != 200:
            raise RuntimeError(
                f"Acesso à tela de Editais {categoria} falhou. "
                f"HTTP {response.status_code}: {(response.text or '')[:500]}"
            )

        guid = _capturar_lt_guid_da_resposta(session, response.text)
        _log(
            log,
            f"✅ Tela {categoria} inicializada; X-Lt-Session-Guid: "
            f"{guid or '(vazio, conforme resposta do SIOR)'}."
        )


# ==========================================================
# 1) GET /LIST -> EXTRAÇÃO DO ID
# ==========================================================
def consultar_id_edital(
    session: requests.Session,
    numero_edital: str,
    categoria: str,
    log: LogFn = None,
    tentativas_nao_localizado: int = TENTATIVAS_LISTAGEM_VAZIA,
    pausa_nao_localizado: float = PAUSA_LISTAGEM_VAZIA,
    navegador: Any = None,
) -> Dict[str, Any]:
    """
    Localiza o ID do edital pelo endpoint /List.

    Quando o navegador é informado, o GET é executado como XMLHttpRequest
    dentro do próprio Chrome autenticado. A URL é montada exatamente como a
    captura fornecida, incluindo numeroedital codificado com %2F.
    """
    numero_edital = normalizar_numero_edital(numero_edital)
    categoria = str(categoria).upper()
    tela = url_tela_categoria(categoria)
    referer = _url_filtro_exata(categoria, numero_edital)

    # Abre no Chrome a mesma tela que origina o XHR /List.
    if navegador is not None:
        _log(log, f"🌐 Navegando para filtro {categoria} {numero_edital}: {referer}")
        try:
            _navegar_e_aguardar(navegador, referer, timeout=25)
        except Exception as ex:
            raise RuntimeError(
                f"Não foi possível abrir a tela filtrada do edital {categoria} "
                f"{numero_edital}: {ex}"
            ) from ex
        guid_browser = _guid_do_navegador(navegador)
        setattr(session, "_sior_lt_guid_download_editais", guid_browser)
        total_cookies = _sincronizar_session_com_navegador(session, navegador)
        _log(
            log,
            f"🍪 Sessão sincronizada após abrir o filtro: {total_cookies} cookie(s); "
            f"X-Lt-Session-Guid={guid_browser or '(vazio)' }.",
        )
    else:
        _log(log, f"🌐 GET filtro {categoria} {numero_edital}: {referer}")
        pagina = _request_com_retentativa(
            session,
            "GET",
            referer,
            descricao=f"abertura do filtro {categoria} {numero_edital}",
            timeout=TIMEOUT_LISTAGEM,
            log=log,
            headers=_headers_navegacao(tela),
            allow_redirects=True,
        )
        if pagina.status_code != 200:
            raise RuntimeError(
                f"Abertura do filtro {categoria} {numero_edital} falhou. "
                f"HTTP {pagina.status_code}: {(pagina.text or '')[:500]}"
            )
        _capturar_lt_guid_da_resposta(session, pagina.text)

    total_tentativas = max(1, int(tentativas_nao_localizado))
    ultimo_resumo = "sem resposta"
    ultimo_texto = ""

    # Primeiro usa exatamente situacaoedital=2. A última tentativa adicional
    # sem situação serve apenas para diagnosticar editais existentes em outra
    # situação, sem alterar o fluxo principal informado pelo usuário.
    planos = [("2", total_tentativas), (None, 1)]
    numero_chamada = 0

    for situacao, quantidade in planos:
        for tentativa in range(1, quantidade + 1):
            numero_chamada += 1
            url_lista = _url_list_exata(
                categoria,
                numero_edital,
                timestamp_ms=int(time.time() * 1000),
                situacao_edital=situacao,
            )
            sufixo = "publicado" if situacao == "2" else "sem filtro de situação"
            _log(
                log,
                f"🌐 GET List {categoria} {numero_edital} — {sufixo} "
                f"({tentativa}/{quantidade}): {url_lista}",
            )

            if navegador is not None:
                resultado = _xhr_get_no_navegador(
                    navegador,
                    url_lista,
                    accept="*/*",
                    referer=referer,
                    timeout=TIMEOUT_LISTAGEM,
                    log=log,
                    descricao=f"List {categoria} {numero_edital}",
                )
                status = int(resultado.get("status") or 0)
                texto_resposta = str(resultado.get("text") or "")
                url_efetiva = str(resultado.get("responseURL") or url_lista)
            else:
                response = _request_com_retentativa(
                    session,
                    "GET",
                    url_lista,
                    descricao=f"consulta do edital {categoria} {numero_edital}",
                    timeout=TIMEOUT_LISTAGEM,
                    log=log,
                    headers=_headers_ajax(session, referer),
                    allow_redirects=True,
                )
                status = response.status_code
                texto_resposta = response.text or ""
                url_efetiva = str(getattr(response.request, "url", url_lista))

            _log(log, f"🔗 Request List efetiva: {url_efetiva}")
            ultimo_texto = texto_resposta
            if status != 200:
                raise RuntimeError(
                    f"Consulta do edital {categoria} {numero_edital} falhou. "
                    f"HTTP {status}: {texto_resposta[:500]}"
                )

            try:
                dados = json.loads(texto_resposta)
            except Exception as ex:
                raise RuntimeError(
                    f"Resposta JSON inválida em {categoria} {numero_edital}: {ex}. "
                    f"Conteúdo: {texto_resposta[:500]}"
                ) from ex

            registros = dados.get("Data", []) if isinstance(dados, dict) else []
            if not isinstance(registros, list):
                registros = []
            ultimo_resumo = (
                f"Data={len(registros)}; "
                f"Total={dados.get('Total') if isinstance(dados, dict) else ''}"
            )
            _log(log, f"📦 Resposta List: {ultimo_resumo}")

            for item in registros:
                try:
                    numero_retorno = normalizar_numero_edital(item.get("NumeroEdital"))
                except Exception:
                    continue
                if numero_retorno != numero_edital:
                    continue

                edital_id = item.get("Id")
                if not edital_id:
                    raise RuntimeError(
                        f"Edital {categoria} {numero_edital} retornado sem Id: {item}"
                    )

                _log(
                    log,
                    f"✅ ID localizado: Edital {categoria} {numero_edital} -> {edital_id}.",
                )
                return {
                    "id": int(edital_id),
                    "numero_edital": numero_edital,
                    "categoria": categoria,
                    "situacao": item.get("SituacaoEdital"),
                    "publicado": bool(item.get("IndicadorEditalPublicado")),
                    "data_publicacao": (item.get("DataPublicacao") or {}).get("DateString")
                    if isinstance(item.get("DataPublicacao"), dict)
                    else None,
                    "quantidade_notificacoes": item.get("QuantidadeNotificacoes"),
                    "registro": item,
                }

            if tentativa < quantidade:
                espera = max(0.2, float(pausa_nao_localizado))
                _log(
                    log,
                    f"⏳ Listagem sem o edital {categoria} {numero_edital} "
                    f"({ultimo_resumo}). Nova chamada em {espera:.1f}s.",
                )
                time.sleep(espera)

    trecho = re.sub(r"\s+", " ", ultimo_texto)[:250]
    raise LookupError(
        f"Edital {categoria} {numero_edital} não localizado no SIOR "
        f"após {numero_chamada} GET(s) reais ao endpoint /List ({ultimo_resumo}). "
        f"Trecho da última resposta: {trecho}"
    )


# ==========================================================
# 2) GET /DETAILS/{ID} -> EXTRAÇÃO DO HREF
# ==========================================================
def _extrair_link_por_rotulo(
    soup: BeautifulSoup,
    rotulo: str,
) -> Optional[Dict[str, str]]:
    alvo = _normalizar_texto(rotulo)

    for label in soup.find_all("label"):
        if _normalizar_texto(label.get_text(" ", strip=True)) != alvo:
            continue

        # Estrutura fornecida: label e a[data-xx-safe-link] no mesmo lt-col-5.
        container = label.find_parent(
            "div",
            class_=lambda valor: valor and "lt-col-5" in str(valor),
        )
        if container is None:
            container = label.parent

        link = (
            container.find("a", attrs={"data-xx-safe-link": True})
            if container is not None
            else None
        )
        if link is None:
            link = label.find_next("a", attrs={"data-xx-safe-link": True})

        if link is None:
            continue

        href = html.unescape(str(link.get("href") or "")).strip()
        texto_link = html.unescape(link.get_text(" ", strip=True)).strip()
        if not href:
            continue

        return {
            "rotulo": rotulo,
            "href": href,
            "texto_link": texto_link,
            "nome_exibido": texto_link,
        }

    return None


def extrair_documentos_html(
    html_detalhes: str,
) -> Dict[str, Optional[Dict[str, str]]]:
    soup = BeautifulSoup(html_detalhes or "", "html.parser")
    edital = _extrair_link_por_rotulo(soup, ROTULO_EDITAL_COMPLETO)
    dou = _extrair_link_por_rotulo(soup, ROTULO_DOU)

    # Fallback: classifica diretamente todos os links seguros pelo texto/href.
    if edital is None or dou is None:
        for link in soup.select("a[data-xx-safe-link]"):
            href = html.unescape(str(link.get("href") or "")).strip()
            texto_link = html.unescape(link.get_text(" ", strip=True)).strip()
            if not href:
                continue

            registro = {
                "rotulo": "",
                "href": href,
                "texto_link": texto_link,
                "nome_exibido": texto_link,
            }
            identificador = _normalizar_texto(f"{texto_link} {href}")

            if edital is None and (
                "edital n" in identificador
                or re.search(r"_(na|np)\.pdf", identificador)
            ):
                registro["rotulo"] = ROTULO_EDITAL_COMPLETO
                edital = registro
                continue

            if dou is None and (
                "dou" in identificador
                or re.search(r"(?:^|[=/])ee[-_ ]", identificador)
            ):
                registro["rotulo"] = ROTULO_DOU
                dou = registro

    return {"edital": edital, "dou": dou}


def consultar_documentos_edital(
    session: requests.Session,
    categoria: str,
    edital_id: int,
    log: LogFn = None,
    navegador: Any = None,
) -> Dict[str, Optional[Dict[str, str]]]:
    categoria = str(categoria).upper()
    referer = url_detalhes_categoria(categoria, edital_id)
    url_detalhes = f"{referer}?_={int(time.time() * 1000)}"

    _log(log, f"🌐 GET Details {categoria} ID {edital_id}: {url_detalhes}")

    if navegador is not None:
        # Abre primeiro a rota Details no Chrome para reproduzir o Referer
        # observado na captura original.
        try:
            _navegar_e_aguardar(navegador, referer, timeout=25)
        except Exception as ex:
            raise RuntimeError(
                f"Não foi possível abrir Details/{edital_id} no navegador: {ex}"
            ) from ex
        guid_browser = _guid_do_navegador(navegador)
        if guid_browser:
            setattr(session, "_sior_lt_guid_download_editais", guid_browser)

        resultado = _xhr_get_no_navegador(
            navegador,
            url_detalhes,
            accept="text/html, */*; q=0.01",
            referer=referer,
            timeout=TIMEOUT_DETALHES,
            log=log,
            descricao=f"Details {categoria} ID {edital_id}",
        )
        status = int(resultado.get("status") or 0)
        texto_html = str(resultado.get("text") or "")
        url_efetiva = str(resultado.get("responseURL") or url_detalhes)
        _sincronizar_session_com_navegador(session, navegador)
    else:
        response = _request_com_retentativa(
            session,
            "GET",
            url_detalhes,
            descricao=f"detalhes do edital {categoria} ID {edital_id}",
            timeout=TIMEOUT_DETALHES,
            log=log,
            headers=_headers_ajax(session, referer, "text/html, */*; q=0.01"),
            allow_redirects=True,
        )
        status = response.status_code
        texto_html = response.text or ""
        url_efetiva = str(getattr(response.request, "url", url_detalhes))

    _log(log, f"🔗 Request Details efetiva: {url_efetiva}")
    if status != 200:
        raise RuntimeError(
            f"Detalhes do edital {categoria} ID {edital_id} falharam. "
            f"HTTP {status}: {texto_html[:500]}"
        )

    _capturar_lt_guid_da_resposta(session, texto_html)
    documentos = extrair_documentos_html(texto_html)

    for chave, dados in documentos.items():
        if not dados or not dados.get("href"):
            continue
        href = html.unescape(str(dados["href"])).strip()
        dados["href"] = href
        # O href será usado para localizar e clicar o mesmo elemento no Chrome.
        dados["url"] = urljoin(BASE_HOST, href)
        _log(log, f"🔗 Href extraído ({chave.upper()}): {href}")
        _log(
            log,
            f"🔗 URL absoluta do GET ({chave.upper()}): {dados['url']}",
        )

    if not documentos.get("edital") and not documentos.get("dou"):
        raise LookupError(
            f"A tela Details/{edital_id} não contém nenhum "
            "elemento a[data-xx-safe-link]."
        )

    return documentos


# ==========================================================
# 3) GET NO HREF EXTRAÍDO -> DOWNLOAD
# ==========================================================
def _sanitizar_nome_arquivo(nome: str) -> str:
    nome = unquote(html.unescape(str(nome or "").strip()))
    nome = os.path.basename(nome.replace("\\", "/"))
    nome = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", nome)
    nome = re.sub(r"\s+", " ", nome).strip(" .")
    return nome or "documento_edital.pdf"


def _nome_arquivo_link(dados_link: Dict[str, str], fallback: str) -> str:
    href = str(dados_link.get("href") or dados_link.get("url") or "")
    query = parse_qs(urlparse(href).query)
    nome_query = (query.get("nome") or [""])[0]
    nome_exibido = dados_link.get("nome_exibido") or ""
    return _sanitizar_nome_arquivo(nome_query or nome_exibido or fallback)


def _configurar_pasta_download_navegador(
    navegador: Any,
    pasta_destino: str,
    log: LogFn = None,
) -> str:
    """Direciona os próximos downloads do Chrome para a pasta informada."""
    if navegador is None:
        raise ValueError("Navegador não informado para configurar o download.")

    pasta_absoluta = os.path.abspath(pasta_destino)
    os.makedirs(pasta_absoluta, exist_ok=True)
    payload = {
        "behavior": "allow",
        "downloadPath": pasta_absoluta,
    }

    erros = []
    for comando in ("Browser.setDownloadBehavior", "Page.setDownloadBehavior"):
        try:
            navegador.execute_cdp_cmd(comando, payload)
            _log(
                log,
                f"📁 Chrome configurado para baixar em: {pasta_absoluta}",
            )
            return pasta_absoluta
        except Exception as ex:
            erros.append(f"{comando}: {ex}")

    raise RuntimeError(
        "Não foi possível configurar a pasta de download do Chrome. "
        + " | ".join(erros)
    )


def _mapear_arquivos_download(pasta_destino: str) -> Dict[str, tuple]:
    arquivos: Dict[str, tuple] = {}
    try:
        for entrada in os.scandir(pasta_destino):
            if not entrada.is_file():
                continue
            try:
                stat = entrada.stat()
                arquivos[entrada.path] = (stat.st_mtime_ns, stat.st_size)
            except OSError:
                continue
    except FileNotFoundError:
        pass
    return arquivos


def _arquivo_temporario_download(caminho: str) -> bool:
    nome = os.path.basename(caminho).casefold()
    return nome.endswith((".crdownload", ".tmp", ".part"))


def _aguardar_download_do_clique(
    pasta_destino: str,
    arquivos_antes: Dict[str, tuple],
    iniciado_em: float,
    timeout: int,
) -> str:
    """
    Aguarda um arquivo novo ou alterado após o clique e confirma que o tamanho
    permaneceu estável antes de liberá-lo para renomeação.
    """
    limite = time.monotonic() + max(15, int(timeout))
    tamanhos_anteriores: Dict[str, int] = {}
    estabilidade: Dict[str, int] = {}

    while time.monotonic() < limite:
        atuais = _mapear_arquivos_download(pasta_destino)
        candidatos = []
        temporarios_recentes = False

        for caminho, info in atuais.items():
            mtime_ns, tamanho = info
            anterior = arquivos_antes.get(caminho)
            alterado = anterior is None or anterior != info
            recente = (mtime_ns / 1_000_000_000) >= (iniciado_em - 2.0)

            if not alterado or not recente:
                continue

            if _arquivo_temporario_download(caminho):
                temporarios_recentes = True
                continue

            if tamanho > 0:
                candidatos.append((mtime_ns, caminho, tamanho))

        candidatos.sort(reverse=True)
        for _, caminho, tamanho in candidatos:
            if tamanhos_anteriores.get(caminho) == tamanho:
                estabilidade[caminho] = estabilidade.get(caminho, 0) + 1
            else:
                estabilidade[caminho] = 0
            tamanhos_anteriores[caminho] = tamanho

            # Duas leituras estáveis, com intervalo de 0,5s, reduzem o risco de
            # renomear um PDF enquanto o Chrome ainda o está gravando.
            if estabilidade[caminho] >= 2 and not temporarios_recentes:
                return caminho

        time.sleep(0.5)

    ativos = [
        os.path.basename(caminho)
        for caminho in _mapear_arquivos_download(pasta_destino)
        if _arquivo_temporario_download(caminho)
    ]
    detalhe = f" Downloads ainda ativos: {', '.join(ativos)}." if ativos else ""
    raise TimeoutError(
        f"O Chrome não concluiu o arquivo após {timeout}s.{detalhe}"
    )


def _localizar_elemento_download(
    navegador: Any,
    dados_link: Dict[str, str],
    timeout: int = 30,
) -> Any:
    href_bruto = html.unescape(str(dados_link.get("href") or "")).strip()
    url_absoluta = str(
        dados_link.get("url") or urljoin(BASE_HOST, href_bruto)
    ).strip()
    texto_alvo = _normalizar_texto(
        dados_link.get("texto_link") or dados_link.get("nome_exibido") or ""
    )

    limite = time.monotonic() + max(5, int(timeout))
    while time.monotonic() < limite:
        try:
            elementos = navegador.find_elements(
                "css selector",
                "a[data-xx-safe-link]",
            )
        except Exception:
            elementos = []

        for elemento in elementos:
            try:
                try:
                    href_dom = str(elemento.get_dom_attribute("href") or "").strip()
                except Exception:
                    href_dom = ""
                href_resolvido = str(elemento.get_attribute("href") or "").strip()
                texto_elemento = _normalizar_texto(elemento.text)

                corresponde = (
                    (href_bruto and href_dom == href_bruto)
                    or (url_absoluta and href_resolvido == url_absoluta)
                    or (
                        texto_alvo
                        and texto_elemento
                        and texto_elemento == texto_alvo
                    )
                )
                if corresponde:
                    return elemento
            except Exception:
                continue

        time.sleep(0.35)

    # Fallback: recria o próprio elemento de link dentro da tela atual. Isso
    # ainda executa um clique real no contexto do Chrome autenticado, sem usar
    # requests.get() para o arquivo. O atributo data-xx-safe-link é mantido
    # para que eventuais handlers delegados do SIOR continuem atuando.
    try:
        elemento = navegador.execute_script(
            """
            const href = arguments[0];
            const texto = arguments[1] || 'Baixar documento';
            const a = document.createElement('a');
            a.href = href;
            a.setAttribute('data-xx-safe-link', 'true');
            a.textContent = texto;
            a.style.position = 'fixed';
            a.style.left = '-10000px';
            a.style.top = '0';
            document.body.appendChild(a);
            return a;
            """,
            url_absoluta or href_bruto,
            dados_link.get("texto_link") or dados_link.get("nome_exibido") or "",
        )
        if elemento is not None:
            return elemento
    except Exception:
        pass

    raise LookupError(
        "O elemento de download a[data-xx-safe-link] não foi localizado "
        f"na tela. Href esperado: {href_bruto or url_absoluta}"
    )


def _clicar_elemento_download(
    navegador: Any,
    elemento: Any,
) -> None:
    try:
        navegador.execute_script(
            "arguments[0].scrollIntoView({block: 'center', inline: 'center'});",
            elemento,
        )
        time.sleep(0.2)
    except Exception:
        pass

    try:
        elemento.click()
        return
    except Exception as erro_click:
        try:
            navegador.execute_script("arguments[0].click();", elemento)
            return
        except Exception as erro_js:
            raise RuntimeError(
                "Não foi possível clicar no elemento de download. "
                f"Clique Selenium: {erro_click} | Clique JavaScript: {erro_js}"
            ) from erro_js


def baixar_documento_edital(
    session: requests.Session,
    dados_link: Dict[str, str],
    pasta_destino: str,
    nome_fallback: str,
    referer: str,
    log: LogFn = None,
    nome_arquivo_forcado: Optional[str] = None,
    sobrescrever: bool = True,
    navegador: Any = None,
) -> Dict[str, Any]:
    """
    Baixa o documento reproduzindo a ação real do usuário no SIOR.

    O href não é chamado por requests.get(), porque o SIOR somente dispara o
    arquivo quando o elemento da tela é clicado no contexto do navegador.
    """
    if navegador is None:
        raise RuntimeError(
            "O download de editais exige o navegador Selenium para clicar "
            "no elemento da tela; o GET direto não é utilizado."
        )

    href_bruto = html.unescape(str(dados_link.get("href") or "")).strip()
    url = str(dados_link.get("url") or urljoin(BASE_HOST, href_bruto)).strip()
    if not href_bruto and not url:
        raise ValueError("O href do elemento data-xx-safe-link está vazio.")

    nome_original = _nome_arquivo_link(dados_link, nome_fallback)
    nome_arquivo = _sanitizar_nome_arquivo(nome_arquivo_forcado or nome_original)
    pasta_destino = _configurar_pasta_download_navegador(
        navegador,
        pasta_destino,
        log=log,
    )
    caminho_final = os.path.join(pasta_destino, nome_arquivo)

    if sobrescrever and os.path.exists(caminho_final):
        os.remove(caminho_final)

    ultimo_erro: Optional[Exception] = None

    for tentativa in range(1, MAX_TENTATIVAS_HTTP + 1):
        janelas_antes = []
        janela_original = None
        try:
            _log(
                log,
                f"🖱️ Clique no elemento de download "
                f"({tentativa}/{MAX_TENTATIVAS_HTTP}): {url}",
            )

            # Reabre a tela Details antes de cada tentativa e antes de cada
            # documento, pois um clique anterior pode ter alterado a página.
            _navegar_e_aguardar(navegador, referer, timeout=30)
            _sincronizar_session_com_navegador(session, navegador)

            try:
                janela_original = navegador.current_window_handle
                janelas_antes = list(navegador.window_handles)
            except Exception:
                janela_original = None
                janelas_antes = []

            elemento = _localizar_elemento_download(
                navegador,
                dados_link,
                timeout=30,
            )
            arquivos_antes = _mapear_arquivos_download(pasta_destino)
            iniciado_em = time.time()
            _clicar_elemento_download(navegador, elemento)

            caminho_baixado = _aguardar_download_do_clique(
                pasta_destino=pasta_destino,
                arquivos_antes=arquivos_antes,
                iniciado_em=iniciado_em,
                timeout=TIMEOUT_DOWNLOAD,
            )

            if os.path.abspath(caminho_baixado) != os.path.abspath(caminho_final):
                if sobrescrever and os.path.exists(caminho_final):
                    os.remove(caminho_final)
                os.replace(caminho_baixado, caminho_final)

            tamanho = os.path.getsize(caminho_final)
            if tamanho <= 0:
                raise RuntimeError(f"O arquivo {nome_arquivo} foi baixado vazio.")

            _log(
                log,
                f"✅ Arquivo baixado por clique e gravado: "
                f"{caminho_final} ({tamanho} bytes).",
            )
            return {
                "nome_arquivo": os.path.basename(caminho_final),
                "nome_arquivo_original": os.path.basename(caminho_baixado),
                "caminho": caminho_final,
                "url": url,
                "http_status": "",
                "tamanho_bytes": tamanho,
                "content_type": "application/pdf",
                "metodo": "clique_selenium",
            }

        except Exception as ex:
            ultimo_erro = ex
            if tentativa < MAX_TENTATIVAS_HTTP:
                espera = min(3 * tentativa, 10)
                _log(
                    log,
                    f"⏳ Falha no clique/download de {nome_arquivo}: {ex}. "
                    f"Nova tentativa em {espera}s.",
                )
                time.sleep(espera)

        finally:
            # Fecha apenas abas extras eventualmente abertas pelo link e volta
            # para a janela original, sem encerrar o Chrome da execução.
            try:
                janelas_depois = list(navegador.window_handles)
                extras = [h for h in janelas_depois if h not in janelas_antes]
                for handle in extras:
                    try:
                        navegador.switch_to.window(handle)
                        navegador.close()
                    except Exception:
                        pass
                if janela_original and janela_original in navegador.window_handles:
                    navegador.switch_to.window(janela_original)
            except Exception:
                pass

    raise RuntimeError(
        f"Falha ao baixar {nome_arquivo} pelo clique do elemento: {ultimo_erro}"
    )


# ==========================================================
# FLUXO COMPLETO
# ==========================================================
def _registro_log(
    *,
    ordem: int,
    numero_edital: str,
    categoria: str,
    tipo_documento: str,
    edital_id: Optional[int] = None,
    status: str,
    mensagem: str,
    nome_arquivo: str = "",
    caminho_arquivo: str = "",
    url_download: str = "",
    http_status: Any = "",
    tamanho_bytes: Any = "",
) -> Dict[str, Any]:
    return {
        "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "Ordem": ordem,
        "NumeroEdital": numero_edital,
        "Categoria": categoria,
        "TipoDocumento": _nome_amigavel_documento(tipo_documento),
        "IdEdital": edital_id or "",
        "Status": status,
        "Mensagem": mensagem,
        "NomeArquivo": nome_arquivo,
        "CaminhoArquivo": caminho_arquivo,
        "URLDownload": url_download,
        "HTTPStatus": http_status,
        "TamanhoBytes": tamanho_bytes,
    }


def executar_download_editais(
    session: requests.Session,
    editais: Sequence[str],
    tipos_documento: Sequence[str],
    pasta_destino: str,
    log: LogFn = None,
    progresso: ProgressFn = None,
    pausa_entre_requests: float = PAUSA_ENTRE_REQUESTS,
    navegador: Any = None,
) -> Dict[str, Any]:
    editais_normalizados = normalizar_lista_editais(editais)
    tipos = validar_tipos_documento(tipos_documento)
    os.makedirs(pasta_destino, exist_ok=True)

    # Uma pasta independente para cada tipo solicitado.
    for tipo in tipos:
        os.makedirs(
            os.path.join(pasta_destino, _pasta_tipo_documento(tipo)),
            exist_ok=True,
        )

    categorias = [
        categoria
        for categoria in ("NA", "NP")
        if any(_categoria_documento(tipo) == categoria for tipo in tipos)
    ]

    total = len(editais_normalizados) * len(tipos)
    inicio = time.monotonic()
    duracoes = deque(maxlen=30)
    logs: List[Dict[str, Any]] = []
    arquivos: List[str] = []
    processados = 0
    sucessos = 0
    erros = 0
    ordem = 0

    def emitir(mensagem: str, fase: str = "processando") -> None:
        decorrido = max(0.0, time.monotonic() - inicio)
        velocidade = (
            processados / decorrido * 60.0
            if processados and decorrido > 0
            else None
        )

        if duracoes:
            eta = (sum(duracoes) / len(duracoes)) * max(0, total - processados)
        elif velocidade and velocidade > 0:
            eta = max(0, total - processados) / velocidade * 60.0
        else:
            eta = None

        previsao = (
            (datetime.now() + timedelta(seconds=eta)).strftime("%d/%m/%Y %H:%M:%S")
            if eta is not None
            else None
        )

        _emitir_progresso(
            progresso,
            {
                "fase": fase,
                "mensagem": mensagem,
                "total": total,
                "processados": processados,
                "restantes": max(0, total - processados),
                "percentual": (processados / total * 100.0) if total else 0.0,
                "velocidade_documentos_min": velocidade,
                "eta_segundos": eta,
                "previsao_termino": previsao,
                "tempo_decorrido_segundos": decorrido,
                "sucessos": sucessos,
                "erros": erros,
                "arquivos_baixados": len(arquivos),
            },
        )

    emitir("Preparando as consultas dos editais.", "preparando")

    for numero_edital in editais_normalizados:
        for categoria in categorias:
            tipos_categoria = [
                tipo for tipo in tipos if _categoria_documento(tipo) == categoria
            ]

            try:
                _log(log, f"🔎 Consultando Edital {categoria} {numero_edital}...")
                emitir(f"Consultando Edital {categoria} {numero_edital}.")

                dados_edital = consultar_id_edital(
                    session=session,
                    numero_edital=numero_edital,
                    categoria=categoria,
                    log=log,
                    navegador=navegador,
                )
                documentos = consultar_documentos_edital(
                    session=session,
                    categoria=categoria,
                    edital_id=dados_edital["id"],
                    log=log,
                    navegador=navegador,
                )

            except Exception as ex:
                mensagem = str(ex)
                _log(log, f"⚠️ Edital {categoria} {numero_edital}: {mensagem}")

                for tipo in tipos_categoria:
                    ordem += 1
                    inicio_item = time.monotonic()
                    logs.append(
                        _registro_log(
                            ordem=ordem,
                            numero_edital=numero_edital,
                            categoria=categoria,
                            tipo_documento=tipo,
                            status="ERRO",
                            mensagem=mensagem,
                        )
                    )
                    processados += 1
                    erros += 1
                    duracoes.append(max(0.001, time.monotonic() - inicio_item))
                    emitir(f"Falha em {_nome_amigavel_documento(tipo)} {numero_edital}.")
                continue

            for tipo in tipos_categoria:
                ordem += 1
                inicio_item = time.monotonic()
                chave_documento = "edital" if tipo.startswith("EDITAL_") else "dou"
                dados_link = documentos.get(chave_documento)

                try:
                    if not dados_link:
                        raise LookupError(
                            f"{_nome_amigavel_documento(tipo)} não está disponível "
                            f"na tela do edital {categoria} {numero_edital}."
                        )

                    pasta_tipo = os.path.join(
                        pasta_destino,
                        _pasta_tipo_documento(tipo),
                    )
                    nome_final = _nome_final_por_edital(numero_edital)
                    referer = url_detalhes_categoria(categoria, dados_edital["id"])

                    emitir(
                        f"Baixando {_nome_amigavel_documento(tipo)} "
                        f"do edital {numero_edital}."
                    )
                    resultado = baixar_documento_edital(
                        session=session,
                        dados_link=dados_link,
                        pasta_destino=pasta_tipo,
                        nome_fallback=nome_final,
                        nome_arquivo_forcado=nome_final,
                        sobrescrever=True,
                        referer=referer,
                        log=log,
                        navegador=navegador,
                    )

                    arquivos.append(resultado["caminho"])
                    sucessos += 1
                    _log(
                        log,
                        f"✅ {_nome_amigavel_documento(tipo)} {numero_edital}: "
                        f"{resultado['nome_arquivo']}",
                    )
                    logs.append(
                        _registro_log(
                            ordem=ordem,
                            numero_edital=numero_edital,
                            categoria=categoria,
                            tipo_documento=tipo,
                            edital_id=dados_edital["id"],
                            status="SUCESSO",
                            mensagem="Arquivo baixado com sucesso pelo clique no elemento da tela.",
                            nome_arquivo=resultado["nome_arquivo"],
                            caminho_arquivo=resultado["caminho"],
                            url_download=resultado["url"],
                            http_status=resultado["http_status"],
                            tamanho_bytes=resultado["tamanho_bytes"],
                        )
                    )

                except Exception as ex:
                    erros += 1
                    mensagem = str(ex)
                    _log(
                        log,
                        f"⚠️ {_nome_amigavel_documento(tipo)} {numero_edital}: "
                        f"{mensagem}",
                    )
                    logs.append(
                        _registro_log(
                            ordem=ordem,
                            numero_edital=numero_edital,
                            categoria=categoria,
                            tipo_documento=tipo,
                            edital_id=dados_edital.get("id"),
                            status="ERRO",
                            mensagem=mensagem,
                            url_download=(dados_link or {}).get("url", ""),
                        )
                    )

                finally:
                    processados += 1
                    duracoes.append(max(0.001, time.monotonic() - inicio_item))
                    emitir(
                        f"Processado {_nome_amigavel_documento(tipo)} "
                        f"do edital {numero_edital}."
                    )
                    if pausa_entre_requests > 0:
                        time.sleep(pausa_entre_requests)

    fase_final = "concluido" if erros == 0 else "concluido_com_erros"
    mensagem_final = (
        f"Download finalizado: {sucessos} arquivo(s) baixado(s) e {erros} erro(s)."
    )
    emitir(mensagem_final, fase_final)
    _log(log, f"🎉 {mensagem_final}")

    return {
        "logs": pd.DataFrame(logs, columns=COLUNAS_LOG),
        "arquivos": arquivos,
        "pasta_destino": pasta_destino,
        "total": total,
        "sucessos": sucessos,
        "erros": erros,
    }


# ==========================================================
# EXPORTAÇÃO DOS LOGS
# ==========================================================
def exportar_logs_download_editais(
    caminho_saida: str,
    df_logs: pd.DataFrame,
    editais: Sequence[str],
    tipos_documento: Sequence[str],
) -> None:
    df_logs = (
        df_logs
        if df_logs is not None
        else pd.DataFrame(columns=COLUNAS_LOG)
    )

    resumo = pd.DataFrame(
        [
            {
                "TotalEditaisInformados": len(normalizar_lista_editais(editais)),
                "TiposSelecionados": ", ".join(
                    _nome_amigavel_documento(tipo)
                    for tipo in validar_tipos_documento(tipos_documento)
                ),
                "TotalItens": len(df_logs),
                "Sucessos": int((df_logs["Status"] == "SUCESSO").sum())
                if not df_logs.empty
                else 0,
                "Erros": int((df_logs["Status"] != "SUCESSO").sum())
                if not df_logs.empty
                else 0,
                "GeradoEm": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            }
        ]
    )

    por_tipo = (
        df_logs.groupby(
            ["Categoria", "TipoDocumento", "Status"],
            dropna=False,
        )
        .size()
        .reset_index(name="Quantidade")
        if not df_logs.empty
        else pd.DataFrame(
            columns=["Categoria", "TipoDocumento", "Status", "Quantidade"]
        )
    )

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        df_logs.to_excel(writer, sheet_name="Logs", index=False)
        resumo.to_excel(writer, sheet_name="Resumo", index=False)
        por_tipo.to_excel(writer, sheet_name="Resumo por Tipo", index=False)

        for sheet in writer.sheets.values():
            sheet.freeze_panes = "A2"
            for column_cells in sheet.columns:
                letra = column_cells[0].column_letter
                maior = 0
                for cell in column_cells:
                    try:
                        maior = max(maior, len(str(cell.value or "")))
                    except Exception:
                        pass
                sheet.column_dimensions[letra].width = min(max(maior + 2, 10), 90)
