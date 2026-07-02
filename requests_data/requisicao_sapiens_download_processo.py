# ==========================================================
# REQUISIÇÕES - SUPER SAPIENS
# DOWNLOAD DE PROCESSO POR NUP
#
# Versão ajustada:
# - usa endpoint do VISUALIZADOR;
# - ordena SEMPRE por CriadoEmJuntada (campo juntada.criadoEm);
# - baixa componentes PDF e HTML;
# - converte HTML para PDF com Chrome headless, preservando layout, imagens e estilos;
# - mescla tudo em um único PDF nomeado pelo NUP sem máscara.
# ==========================================================
import base64
import html
import json
import mimetypes
import os
import re
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse, unquote
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd
import requests
from openpyxl import load_workbook


# ==========================================================
# DEPENDÊNCIAS OPCIONAIS/OBRIGATÓRIAS PARA MESCLAGEM
# ==========================================================
def _carregar_pypdf():
    try:
        from pypdf import PdfReader, PdfWriter
        return PdfReader, PdfWriter
    except Exception as ex:
        raise RuntimeError(
            "Biblioteca pypdf não encontrada ou indisponível no ambiente atual. "
            "Instale no mesmo Python usado pela aplicação com: python -m pip install pypdf. "
            "Se estiver gerando .exe, inclua pypdf no empacotamento. "
            f"Detalhe técnico: {ex}"
        )


def _carregar_reportlab():
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import cm
        from reportlab.lib.utils import simpleSplit
        from reportlab.pdfgen import canvas
        return A4, cm, simpleSplit, canvas
    except Exception as ex:
        raise RuntimeError(
            "Biblioteca reportlab não encontrada ou indisponível no ambiente atual. "
            "Ela é necessária para converter documentos HTML em PDF antes da mesclagem. "
            "Instale no mesmo Python usado pela aplicação com: python -m pip install reportlab. "
            "Se estiver gerando .exe, inclua reportlab no empacotamento. "
            f"Detalhe técnico: {ex}"
        )


# ==========================================================
# CONFIGURAÇÕES
# ==========================================================
BACKEND = "https://supersapiensbackend.agu.gov.br"
FRONTEND = "https://supersapiens.agu.gov.br"

URL_PROCESSO = f"{BACKEND}/v1/administrativo/processo"
URL_VISUALIZADOR_VOLUMES = f"{BACKEND}/v1/administrativo/visualizador/volumes"
URL_VISUALIZADOR_JUNTADAS = f"{BACKEND}/v1/administrativo/visualizador/juntadas"
URL_COMPONENTE_DIGITAL = f"{BACKEND}/v1/administrativo/componente_digital"

TIMEOUT_CONNECT = 15
TIMEOUT_READ_CURTO = 60
TIMEOUT_READ_PROCESSO = 60
TIMEOUT_READ_DOWNLOAD = 180

TIMEOUT_CURTO = (TIMEOUT_CONNECT, TIMEOUT_READ_CURTO)
TIMEOUT_PROCESSO = (TIMEOUT_CONNECT, TIMEOUT_READ_PROCESSO)
TIMEOUT_DOWNLOAD = (TIMEOUT_CONNECT, TIMEOUT_READ_DOWNLOAD)

LIMITE_NUPS = 100
MANTER_ARQUIVOS_INDIVIDUAIS = False

# Mantidas para compatibilidade com chamadas antigas da aba.
TENTATIVAS_COMPONENTE = 1
PAUSA_COMPONENTE_SEGUNDOS = 0

LogFn = Optional[Callable[[str], None]]


# ==========================================================
# POPULATES / CONTEXTOS
# ==========================================================
POPULATE_PROCESSO = [
    "especieProcesso",
    "especieProcesso.generoProcesso",
    "setorAtual",
    "setorAtual.unidade",
]

CONTEXT_VISUALIZADOR = {}


# ==========================================================
# HELPERS GERAIS
# ==========================================================
def _log(log: LogFn, mensagem: str) -> None:
    if log:
        log(mensagem)
    else:
        print(mensagem)


def _headers(token: str, content_type: Optional[str] = None) -> Dict[str, str]:
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Authorization": f"Bearer {token}",
        "Origin": FRONTEND,
        "Referer": f"{FRONTEND}/",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-site",
        "sec-ch-ua": '"Google Chrome";v="149", "Chromium";v="149", "Not)A;Brand";v="24"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/149.0.0.0 Safari/537.36"
        ),
    }

    if content_type:
        headers["Content-Type"] = content_type

    return headers


def _json_compacto(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _somente_digitos(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def normalizar_nup(valor: Any) -> str:
    nup = _somente_digitos(valor)

    if len(nup) != 17:
        raise ValueError(
            f"NUP inválido: {valor}. Informe 17 dígitos ou o formato 00000.000000/0000-00."
        )

    return nup


def formatar_nup(nup: Any) -> str:
    nup = normalizar_nup(nup)
    return f"{nup[:5]}.{nup[5:11]}/{nup[11:15]}-{nup[15:]}"


def validar_lista_nups(texto: str) -> List[str]:
    bruto = str(texto or "").strip()

    if not bruto:
        raise ValueError("Informe ao menos um NUP para execução.")

    partes = [p.strip() for p in re.split(r"[\n\r;,\t ]+", bruto) if p.strip()]

    normalizados: List[str] = []
    erros: List[str] = []
    vistos = set()

    for parte in partes:
        try:
            nup = normalizar_nup(parte)
        except Exception as ex:
            erros.append(str(ex))
            continue

        if nup not in vistos:
            vistos.add(nup)
            normalizados.append(nup)

    if erros:
        raise ValueError("\n".join(erros[:20]))

    if not normalizados:
        raise ValueError("Nenhum NUP válido foi informado.")

    if len(normalizados) > LIMITE_NUPS:
        raise ValueError(f"Limite máximo de {LIMITE_NUPS} NUPs por tentativa.")

    return normalizados


def _sanitizar_nome_arquivo(nome: str) -> str:
    nome = str(nome or "").strip() or "documento"
    nome = re.sub(r'[\\/:*?"<>|]+', "_", nome)
    nome = re.sub(r"\s+", " ", nome).strip()
    return nome or "documento"


def _nome_unico(caminho: str) -> str:
    if not os.path.exists(caminho):
        return caminho

    pasta = os.path.dirname(caminho)
    nome = os.path.basename(caminho)
    base, ext = os.path.splitext(nome)

    for indice in range(2, 10000):
        novo = os.path.join(pasta, f"{base}_{indice}{ext}")
        if not os.path.exists(novo):
            return novo

    return os.path.join(pasta, f"{base}_{datetime.now().strftime('%H%M%S')}{ext}")


def _parse_data_sapiens(valor: Any) -> Tuple[int, datetime]:
    """
    Retorna tupla para ordenação estável por data.
    Datas inválidas vão para o final.
    """
    texto = str(valor or "").strip()
    if not texto:
        return 1, datetime.max.replace(tzinfo=timezone.utc)

    # Ex.: 2026-06-22T09:35:08 ou 2026-06-22T09:35:08.123Z
    tentativa = texto.replace("Z", "+00:00")

    try:
        dt = datetime.fromisoformat(tentativa)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return 0, dt
    except Exception:
        pass

    formatos = [
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y",
    ]

    for fmt in formatos:
        try:
            dt = datetime.strptime(texto, fmt).replace(tzinfo=timezone.utc)
            return 0, dt
        except Exception:
            continue

    return 1, datetime.max.replace(tzinfo=timezone.utc)


# ==========================================================
# REQUESTS - PROCESSO / VISUALIZADOR
# ==========================================================
def buscar_processo_por_nup(
    token: str,
    nup: str,
    log: LogFn = None,
    timeout=TIMEOUT_PROCESSO,
) -> Optional[Dict[str, Any]]:
    nup = normalizar_nup(nup)

    params = {
        "where": _json_compacto({"andX": [{"NUP": f"eq:{nup}"}]}),
        "limit": "30",
        "offset": "0",
        "order": _json_compacto({}),
        "populate": _json_compacto(POPULATE_PROCESSO),
        "context": _json_compacto({"modulo": "administrativo"}),
    }

    resp = requests.get(URL_PROCESSO, headers=_headers(token), params=params, timeout=timeout)

    if resp.status_code in (401, 403):
        raise RuntimeError(
            "Token do Super Sapiens expirado ou sem autorização. Faça novo login e tente novamente."
        )

    if resp.status_code != 200:
        raise RuntimeError(
            f"Falha ao consultar processo por NUP {formatar_nup(nup)}. "
            f"HTTP {resp.status_code}: {resp.text[:1000]}"
        )

    dados = resp.json()
    entidades = dados.get("entities") or []

    if not entidades:
        _log(log, f"⚠️ Processo não localizado para NUP {formatar_nup(nup)}.")
        return None

    processo = entidades[0]
    _log(
        log,
        (
            f"✅ Processo localizado: {processo.get('NUPFormatado') or formatar_nup(nup)} "
            f"| ID {processo.get('id')}"
        ),
    )

    return processo


def listar_volumes_processo(
    token: str,
    processo_id: int,
    log: LogFn = None,
) -> List[Dict[str, Any]]:
    url = f"{URL_VISUALIZADOR_VOLUMES}/{int(processo_id)}"
    _log(log, f"📚 Buscando volumes do visualizador: {url}")

    resp = requests.get(url, headers=_headers(token), timeout=TIMEOUT_CURTO)

    if resp.status_code in (401, 403):
        raise RuntimeError("Token expirado ou sem autorização ao consultar volumes do processo.")

    if resp.status_code != 200:
        raise RuntimeError(
            f"Erro ao consultar volumes do processo {processo_id}. "
            f"HTTP {resp.status_code}: {resp.text[:1000]}"
        )

    dados = resp.json()

    if not isinstance(dados, list):
        raise RuntimeError(f"Resposta inesperada ao consultar volumes: {str(dados)[:1000]}")

    _log(log, f"📦 Total de volume(s) localizado(s): {len(dados)}.")
    return dados


def listar_juntadas_processo(
    token: str,
    processo_id: int,
    log: LogFn = None,
) -> List[Dict[str, Any]]:
    if not processo_id:
        raise ValueError("ID do processo não informado para listar juntadas.")

    url = f"{URL_VISUALIZADOR_JUNTADAS}/{int(processo_id)}"
    params = {"context": _json_compacto(CONTEXT_VISUALIZADOR)}

    _log(log, f"📚 [ROTA NOVA] Buscando juntadas no visualizador: {url}")

    inicio = time.time()
    resp = requests.get(url, headers=_headers(token), params=params, timeout=TIMEOUT_CURTO)
    tempo = round(time.time() - inicio, 2)

    _log(log, f"📡 Retorno visualizador/juntadas HTTP {resp.status_code} em {tempo}s.")

    if resp.status_code in (401, 403):
        raise RuntimeError("Token do Super Sapiens expirado ou sem autorização ao listar juntadas.")

    if resp.status_code != 200:
        raise RuntimeError(
            f"Erro ao listar juntadas pelo visualizador. HTTP {resp.status_code}: {resp.text[:1000]}"
        )

    try:
        dados = resp.json()
    except Exception:
        raise RuntimeError(
            f"Resposta inválida ao listar juntadas pelo visualizador: {resp.text[:1000]}"
        )

    if not isinstance(dados, list):
        raise RuntimeError(
            f"Resposta inesperada ao listar juntadas pelo visualizador: {str(dados)[:1000]}"
        )

    juntadas = [item for item in dados if isinstance(item, dict) and item.get("id")]

    _log(log, f"📎 Total de juntadas localizadas no visualizador: {len(juntadas)}.")
    return juntadas


# ==========================================================
# ORDENAÇÃO / EXTRAÇÃO DE COMPONENTES
# ==========================================================
def _numero_ou_none(valor: Any) -> Optional[int]:
    try:
        if valor is None or valor == "":
            return None
        return int(valor)
    except Exception:
        return None


def _ordenar_juntadas_para_mesclagem(
    juntadas: List[Dict[str, Any]],
    log: LogFn = None,
) -> List[Dict[str, Any]]:
    """
    Ordena sempre pelo campo criadoEm da juntada.

    Este campo é exportado no XLSX como CriadoEmJuntada. A ordenação não usa
    nome do arquivo, quantidade fixa ou ordem do Windows.
    """
    itens: List[Dict[str, Any]] = []

    for ordem_resposta, item in enumerate(juntadas or [], start=1):
        if not isinstance(item, dict):
            continue

        copia = dict(item)
        copia["_ordem_resposta_visualizador"] = ordem_resposta
        copia["_data_criado_em_juntada_invalida"], copia["_data_criado_em_juntada"] = _parse_data_sapiens(
            copia.get("criadoEm")
        )
        itens.append(copia)

    ordenadas = sorted(
        itens,
        key=lambda item: (
            item.get("_data_criado_em_juntada_invalida", 1),
            item.get("_data_criado_em_juntada"),
            _numero_ou_none(item.get("numeracaoSequencial")) is None,
            _numero_ou_none(item.get("numeracaoSequencial")) or 10**18,
            item.get("_ordem_resposta_visualizador") or 10**18,
        ),
    )

    for ordem_mesclagem, item in enumerate(ordenadas, start=1):
        item["_ordem_mesclagem_pdf"] = ordem_mesclagem

    ordem_log = [
        f"{idx}º seq={item.get('numeracaoSequencial') or '?'} criadoEm={item.get('criadoEm') or '?'}"
        for idx, item in enumerate(ordenadas, start=1)
    ]

    _log(log, "🔢 Ordem oficial de mesclagem por CriadoEmJuntada ASC:")
    _log(log, "    " + " | ".join(ordem_log))

    return ordenadas


def _tipo_componente_mesclavel(comp: Dict[str, Any]) -> Optional[str]:
    mimetype = str(comp.get("mimetype") or "").lower()
    extensao = str(comp.get("extensao") or "").lower().replace(".", "")
    file_name = str(comp.get("fileName") or "").lower()

    if "pdf" in mimetype or extensao == "pdf" or file_name.endswith(".pdf"):
        return "pdf"

    if (
        "html" in mimetype
        or extensao in {"html", "htm"}
        or file_name.endswith(".html")
        or file_name.endswith(".htm")
    ):
        return "html"

    return None


def extrair_componentes_mesclaveis_juntadas(
    juntadas: List[Dict[str, Any]],
    incluir_html: bool = True,
) -> List[Dict[str, Any]]:
    """
    Extrai componentes mescláveis das juntadas já ordenadas por CriadoEmJuntada.

    - incluir_html=True: inclui PDF + HTML. HTML será convertido antes da mesclagem.
    - incluir_html=False: inclui somente PDF, sem baixar/converter HTML.
    """
    componentes: List[Dict[str, Any]] = []

    for ordem_juntada, juntada in enumerate(juntadas or [], start=1):
        if not isinstance(juntada, dict):
            continue

        documento = juntada.get("documento") or {}
        tipo_documento = documento.get("tipoDocumento") or {}
        comps = documento.get("componentesDigitais") or []

        if not isinstance(comps, list):
            continue

        comps_ordenados = sorted(
            [c for c in comps if isinstance(c, dict)],
            key=lambda c: (
                _numero_ou_none(c.get("numeracaoSequencial")) is None,
                _numero_ou_none(c.get("numeracaoSequencial")) or 10**18,
                c.get("id") or 10**18,
            ),
        )

        for ordem_componente, comp in enumerate(comps_ordenados, start=1):
            comp_id = comp.get("id")
            tipo_arquivo = _tipo_componente_mesclavel(comp)

            if not comp_id or not tipo_arquivo:
                continue

            if tipo_arquivo == "html" and not incluir_html:
                continue

            componentes.append(
                {
                    "ordem_mesclagem": len(componentes) + 1,
                    "ordem_juntada": ordem_juntada,
                    "ordem_componente_na_juntada": ordem_componente,
                    "ordem_resposta_visualizador": juntada.get("_ordem_resposta_visualizador"),
                    "juntada_id": juntada.get("id"),
                    "numeracao_sequencial": juntada.get("numeracaoSequencial"),
                    "criado_em_juntada": juntada.get("criadoEm"),
                    "documento_id": documento.get("id") or juntada.get("documentoId"),
                    "tipo_documento": tipo_documento.get("nome"),
                    "sigla_tipo_documento": tipo_documento.get("sigla"),
                    "componente_id": comp_id,
                    "file_name": comp.get("fileName") or f"componente_{comp_id}",
                    "mimetype": comp.get("mimetype"),
                    "extensao": comp.get("extensao"),
                    "tamanho": comp.get("tamanho"),
                    "tipo_arquivo": tipo_arquivo,
                    "criado_em_componente": comp.get("criadoEm"),
                    "atualizado_em_componente": comp.get("atualizadoEm"),
                }
            )

    return componentes


# Nome antigo mantido por compatibilidade. Agora inclui PDF + HTML.
def extrair_componentes_pdf_juntadas(juntadas: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return extrair_componentes_mesclaveis_juntadas(juntadas, incluir_html=True)


def extrair_ids_juntadas(juntadas: List[Dict[str, Any]]) -> List[int]:
    ids: List[int] = []
    vistos = set()

    for item in juntadas or []:
        if not isinstance(item, dict):
            continue

        try:
            juntada_id_int = int(item.get("id"))
        except Exception:
            continue

        if juntada_id_int not in vistos:
            vistos.add(juntada_id_int)
            ids.append(juntada_id_int)

    return ids


def montar_linhas_juntadas(
    nup_formatado: str,
    processo_id: int,
    juntadas: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    linhas: List[Dict[str, Any]] = []
    nup_sem_mascara = normalizar_nup(nup_formatado)

    for ordem_juntada, item in enumerate(juntadas or [], start=1):
        if not isinstance(item, dict):
            continue

        doc = item.get("documento") or {}
        tipo = doc.get("tipoDocumento") or {}
        componentes = doc.get("componentesDigitais") or []

        if isinstance(componentes, list) and componentes:
            for comp in componentes:
                comp = comp or {}
                linhas.append(
                    {
                        "NUP": nup_formatado,
                        "NUPSemMascara": nup_sem_mascara,
                        "ProcessoId": processo_id,
                        "OrdemMesclagemJuntada": item.get("_ordem_mesclagem_pdf") or ordem_juntada,
                        "JuntadaId": item.get("id"),
                        "NumeracaoSequencialJuntada": item.get("numeracaoSequencial"),
                        "CriadoEmJuntada": item.get("criadoEm"),
                        "AtualizadoEmJuntada": item.get("atualizadoEm"),
                        "DescricaoJuntada": item.get("descricao"),
                        "DocumentoId": item.get("documentoId") or doc.get("id"),
                        "TipoDocumento": tipo.get("nome"),
                        "SiglaTipoDocumento": tipo.get("sigla"),
                        "ComponenteDigitalId": comp.get("id"),
                        "NomeArquivoOriginal": comp.get("fileName"),
                        "TipoArquivoMesclagem": _tipo_componente_mesclavel(comp) or "ignorado",
                        "TamanhoComponenteOriginal": comp.get("tamanho"),
                        "MimetypeOriginal": comp.get("mimetype"),
                        "ExtensaoOriginal": comp.get("extensao"),
                    }
                )
        else:
            linhas.append(
                {
                    "NUP": nup_formatado,
                    "NUPSemMascara": nup_sem_mascara,
                    "ProcessoId": processo_id,
                    "OrdemMesclagemJuntada": item.get("_ordem_mesclagem_pdf") or ordem_juntada,
                    "JuntadaId": item.get("id"),
                    "NumeracaoSequencialJuntada": item.get("numeracaoSequencial"),
                    "CriadoEmJuntada": item.get("criadoEm"),
                    "AtualizadoEmJuntada": item.get("atualizadoEm"),
                    "DescricaoJuntada": item.get("descricao"),
                    "DocumentoId": item.get("documentoId") or doc.get("id"),
                    "TipoDocumento": tipo.get("nome"),
                    "SiglaTipoDocumento": tipo.get("sigla"),
                    "ComponenteDigitalId": "",
                    "NomeArquivoOriginal": "",
                    "TipoArquivoMesclagem": "sem_componente",
                    "TamanhoComponenteOriginal": "",
                    "MimetypeOriginal": "",
                    "ExtensaoOriginal": "",
                }
            )

    return linhas


# ==========================================================
# DOWNLOAD / CONVERSÃO HTML / MERGE LOCAL
# ==========================================================
def _extrair_bytes_download_componente(resp: requests.Response) -> bytes:
    content_type = str(resp.headers.get("Content-Type", "")).lower()
    content = resp.content or b""
    parece_json = content.lstrip().startswith(b"{")

    if "json" in content_type or parece_json:
        dados = resp.json()
        conteudo = str(dados.get("conteudo") or "")

        if not conteudo:
            raise RuntimeError("Download retornou JSON sem campo 'conteudo'.")

        if conteudo.startswith("data:"):
            if "," not in conteudo:
                raise RuntimeError("Conteúdo data URL inválido retornado pelo Super Sapiens.")
            conteudo = conteudo.split(",", 1)[1]

        return base64.b64decode(conteudo)

    return content


class _HTMLParaTexto(HTMLParser):
    def __init__(self):
        super().__init__()
        self.partes: List[str] = []
        self._ignorar = False

    def handle_starttag(self, tag, attrs):
        tag = str(tag or "").lower()
        if tag in {"script", "style"}:
            self._ignorar = True
        if tag in {"p", "br", "div", "section", "article", "tr", "li", "h1", "h2", "h3", "h4"}:
            self.partes.append("\n")
        if tag == "li":
            self.partes.append("• ")

    def handle_endtag(self, tag):
        tag = str(tag or "").lower()
        if tag in {"script", "style"}:
            self._ignorar = False
        if tag in {"p", "div", "section", "article", "tr", "li", "h1", "h2", "h3", "h4"}:
            self.partes.append("\n")

    def handle_data(self, data):
        if self._ignorar:
            return
        texto = str(data or "")
        if texto.strip():
            self.partes.append(texto)

    def texto(self) -> str:
        bruto = html.unescape(" ".join(self.partes))
        bruto = re.sub(r"[ \t\r\f\v]+", " ", bruto)
        bruto = re.sub(r"\n\s+", "\n", bruto)
        bruto = re.sub(r"\n{3,}", "\n\n", bruto)
        return bruto.strip()


def _bytes_para_texto_html(conteudo: bytes) -> str:
    if not conteudo:
        return ""

    for enc in ("utf-8", "latin-1", "cp1252"):
        try:
            return conteudo.decode(enc)
        except Exception:
            continue

    return conteudo.decode("utf-8", errors="replace")


def _mime_por_nome_ou_content_type(nome: str, content_type: str = "") -> str:
    """Identifica mimetype para montar data URL de imagens do HTML."""

    content_type = str(content_type or "").split(";", 1)[0].strip().lower()

    if content_type.startswith("image/"):
        return content_type

    mime, _ = mimetypes.guess_type(str(nome or ""))

    if mime and mime.startswith("image/"):
        return mime

    return "image/png"


def _resolver_recurso_html(src: str, caminho_html_original: str) -> tuple[str, str] | tuple[None, None]:
    """
    Resolve src/url de imagens dentro do HTML.

    Retorna:
        ("local", caminho_arquivo) ou ("url", url_absoluta)
    """

    src = html.unescape(str(src or "").strip())

    if not src:
        return None, None

    src_lower = src.lower()

    if (
        src_lower.startswith("data:")
        or src_lower.startswith("javascript:")
        or src_lower.startswith("about:")
        or src_lower.startswith("blob:")
        or src_lower.startswith("cid:")
        or src_lower.startswith("#")
    ):
        return None, None

    # file:///C:/... ou file:///tmp/...
    if src_lower.startswith("file:"):
        try:
            parsed = urlparse(src)
            caminho = unquote(parsed.path or "")
            if os.name == "nt" and re.match(r"^/[A-Za-z]:/", caminho):
                caminho = caminho[1:]
            if caminho and os.path.exists(caminho):
                return "local", caminho
        except Exception:
            return None, None

    # Caminho relativo ao HTML salvo temporariamente.
    try:
        pasta_html = os.path.dirname(os.path.abspath(caminho_html_original))
        caminho_local = os.path.abspath(os.path.join(pasta_html, src))
        if os.path.exists(caminho_local):
            return "local", caminho_local
    except Exception:
        pass

    if src_lower.startswith("http://") or src_lower.startswith("https://"):
        return "url", src

    if src.startswith("//"):
        return "url", "https:" + src

    # Recursos da API/backend do Super Sapiens.
    if src.startswith("/v1/") or src.startswith("/api/"):
        return "url", urljoin(BACKEND + "/", src.lstrip("/"))

    # Recursos estáticos do frontend ou paths absolutos da aplicação.
    if src.startswith("/"):
        return "url", urljoin(FRONTEND + "/", src.lstrip("/"))

    # Relativos sem arquivo local: usa frontend como base, como o navegador faz.
    return "url", urljoin(FRONTEND + "/", src)


def _baixar_recurso_imagem_com_token(
    src: str,
    token: str,
    caminho_html_original: str,
    log: LogFn = None,
) -> Optional[str]:
    """
    Converte uma imagem referenciada no HTML para data URL.

    Isso resolve o principal problema do Chrome headless em arquivo local:
    imagens protegidas do Super Sapiens não carregam porque o Chrome não envia
    o Bearer token nas subrequisições. Aqui baixamos a imagem com requests e
    embutimos em base64 antes da renderização.
    """

    origem, alvo = _resolver_recurso_html(src, caminho_html_original)

    if not origem or not alvo:
        return None

    try:
        if origem == "local":
            with open(alvo, "rb") as f:
                conteudo = f.read()
            mime = _mime_por_nome_ou_content_type(alvo)

        else:
            headers = _headers(token)
            headers.update(
                {
                    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
                    "Referer": f"{FRONTEND}/",
                }
            )

            resp = requests.get(
                alvo,
                headers=headers,
                timeout=(10, 45),
                allow_redirects=True,
            )

            if resp.status_code != 200 or not resp.content:
                return None

            conteudo = resp.content
            mime = _mime_por_nome_ou_content_type(alvo, resp.headers.get("Content-Type", ""))

        if not conteudo:
            return None

        return "data:" + mime + ";base64," + base64.b64encode(conteudo).decode("ascii")

    except Exception:
        return None


def _inline_recursos_visuais_html(
    html_bruto: str,
    token: Optional[str],
    caminho_html_original: str,
    log: LogFn = None,
) -> str:
    """
    Embute imagens de <img src="..."> e CSS url(...) como data URL.

    Sem isso, alguns brasões/assinaturas/imagens aparecem como ícone quebrado
    na conversão porque são recursos protegidos por autenticação no backend.
    """

    if not token or not html_bruto:
        return html_bruto

    cache: Dict[str, Optional[str]] = {}
    total_encontrados = 0
    total_embutidos = 0
    total_falhas = 0

    def obter_data_url(src: str) -> Optional[str]:
        nonlocal total_encontrados, total_embutidos, total_falhas

        src = html.unescape(str(src or "").strip())

        if not src or src.lower().startswith("data:"):
            return None

        total_encontrados += 1

        if src not in cache:
            cache[src] = _baixar_recurso_imagem_com_token(
                src=src,
                token=token,
                caminho_html_original=caminho_html_original,
                log=log,
            )

        data_url = cache[src]

        if data_url:
            total_embutidos += 1
        else:
            total_falhas += 1

        return data_url

    # <img ... src="...">
    padrao_img_src = re.compile(
        r'(?P<prefix><img\b[^>]*?\bsrc\s*=\s*)(?P<quote>["\']?)(?P<src>[^"\'>\s]*)(?P=quote)',
        flags=re.I | re.S,
    )

    def repl_img(match):
        src = match.group("src") or ""
        data_url = obter_data_url(src)
        if not data_url:
            return match.group(0)
        quote = match.group("quote") or '"'
        return f'{match.group("prefix")}{quote}{data_url}{quote}'

    html_bruto = padrao_img_src.sub(repl_img, html_bruto)

    # CSS background-image: url(...)
    padrao_css_url = re.compile(
        r'url\(\s*(?P<quote>["\']?)(?P<src>[^)"\']+)(?P=quote)\s*\)',
        flags=re.I,
    )

    def repl_css(match):
        src = (match.group("src") or "").strip()
        data_url = obter_data_url(src)
        if not data_url:
            return match.group(0)
        return f'url("{data_url}")'

    html_bruto = padrao_css_url.sub(repl_css, html_bruto)

    if total_encontrados:
        _log(
            log,
            (
                f"🖼️ Recursos visuais do HTML encontrados: {total_encontrados} | "
                f"embutidos: {total_embutidos} | não incorporados: {total_falhas}."
            ),
        )

    return html_bruto


def _preparar_html_para_renderizacao(
    caminho_html_original: str,
    pasta_trabalho: str,
    token: Optional[str] = None,
    log: LogFn = None,
) -> str:
    """
    Cria uma cópia HTML preparada para renderização no Chrome.

    Antes de abrir no Chrome, tenta embutir imagens protegidas como data URL.
    Isso preserva brasões, assinaturas e demais imagens que exigem Bearer token.
    """

    with open(caminho_html_original, "rb") as f:
        html_bruto = _bytes_para_texto_html(f.read())

    html_bruto = html_bruto or ""

    html_bruto = _inline_recursos_visuais_html(
        html_bruto=html_bruto,
        token=token,
        caminho_html_original=caminho_html_original,
        log=log,
    )

    ajustes_head = """
<meta charset="utf-8">
<base href="https://supersapiens.agu.gov.br/">
<style>
  @page {
    size: A4;
    margin: 9mm;
  }
  @media print {
    html, body {
      -webkit-print-color-adjust: exact !important;
      print-color-adjust: exact !important;
    }
    img {
      max-width: 100%;
    }
  }
</style>
"""

    if re.search(r"<head[^>]*>", html_bruto, flags=re.I):
        html_bruto = re.sub(
            r"(<head[^>]*>)",
            lambda m: m.group(1) + ajustes_head,
            html_bruto,
            count=1,
            flags=re.I,
        )
    elif re.search(r"<html[^>]*>", html_bruto, flags=re.I):
        html_bruto = re.sub(
            r"(<html[^>]*>)",
            lambda m: m.group(1) + "<head>" + ajustes_head + "</head>",
            html_bruto,
            count=1,
            flags=re.I,
        )
    else:
        html_bruto = (
            "<!doctype html><html><head>"
            + ajustes_head
            + "</head><body>"
            + html_bruto
            + "</body></html>"
        )

    caminho_preparado = os.path.join(
        pasta_trabalho,
        "html_renderizacao_" + os.path.basename(caminho_html_original),
    )

    with open(caminho_preparado, "w", encoding="utf-8") as f:
        f.write(html_bruto)

    return caminho_preparado


def converter_html_para_pdf(
    caminho_html: str,
    caminho_pdf: str,
    titulo: str,
    log: LogFn = None,
    token: Optional[str] = None,
) -> str:
    """
    Converte HTML para PDF usando o motor real do Chrome em modo headless.

    Esta abordagem preserva o documento visualmente, diferente da conversão
    antiga via reportlab, que extraía apenas texto e perdia brasão, assinatura,
    centralização, sublinhados e formatação original.
    """

    try:
        from selenium import webdriver
        from selenium.webdriver.support.ui import WebDriverWait
    except Exception as ex:
        raise RuntimeError(
            "Não foi possível importar Selenium para converter HTML preservando o layout. "
            "Instale no mesmo Python usado pela aplicação com: python -m pip install selenium. "
            f"Detalhe técnico: {ex}"
        )

    os.makedirs(os.path.dirname(caminho_pdf), exist_ok=True)

    navegador = None

    with tempfile.TemporaryDirectory(prefix="ss_html_pdf_") as pasta_tmp:
        caminho_render = _preparar_html_para_renderizacao(
            caminho_html_original=caminho_html,
            pasta_trabalho=pasta_tmp,
            token=token,
            log=log,
        )

        perfil_tmp = os.path.join(pasta_tmp, "chrome-profile")
        os.makedirs(perfil_tmp, exist_ok=True)

        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")
        options.add_argument("--disable-gpu")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-extensions")
        options.add_argument("--disable-popup-blocking")
        options.add_argument("--disable-background-networking")
        options.add_argument("--no-first-run")
        options.add_argument("--no-default-browser-check")
        options.add_argument("--allow-file-access-from-files")
        options.add_argument("--disable-web-security")
        options.add_argument(f"--user-data-dir={perfil_tmp}")
        options.add_argument("--log-level=3")

        try:
            options.add_experimental_option("excludeSwitches", ["enable-logging", "enable-automation"])
        except Exception:
            pass

        try:
            navegador = webdriver.Chrome(options=options)
            navegador.set_page_load_timeout(90)

            arquivo_url = Path(caminho_render).resolve().as_uri()

            _log(log, f"🖨️ Renderizando HTML com Chrome para preservar layout: {os.path.basename(caminho_html)}")

            navegador.get(arquivo_url)

            try:
                WebDriverWait(navegador, 30).until(
                    lambda d: d.execute_script("return document.readyState") == "complete"
                )
            except Exception:
                pass

            # Aguarda fontes e imagens carregarem para evitar perda de brasão/assinatura.
            try:
                WebDriverWait(navegador, 30).until(
                    lambda d: d.execute_script(
                        """
                        const imgs = Array.from(document.images || []);
                        const imagensOk = imgs.every(img => img.complete && img.naturalWidth !== 0);
                        const fontesOk = !document.fonts || document.fonts.status === 'loaded';
                        return imagensOk && fontesOk;
                        """
                    )
                )
            except Exception:
                # Mesmo se alguma imagem externa não sinalizar carregamento, continua com o que o Chrome renderizou.
                pass

            try:
                navegador.execute_script(
                    """
                    const style = document.createElement('style');
                    style.textContent = `
                      @media print {
                        html, body {
                          -webkit-print-color-adjust: exact !important;
                          print-color-adjust: exact !important;
                        }
                      }
                    `;
                    document.head.appendChild(style);
                    """
                )
            except Exception:
                pass

            pdf = navegador.execute_cdp_cmd(
                "Page.printToPDF",
                {
                    "landscape": False,
                    "displayHeaderFooter": False,
                    "printBackground": True,
                    "preferCSSPageSize": True,
                    "paperWidth": 8.27,
                    "paperHeight": 11.69,
                    "marginTop": 0.35,
                    "marginBottom": 0.35,
                    "marginLeft": 0.35,
                    "marginRight": 0.35,
                    "scale": 1.0,
                },
            )

            conteudo_pdf = base64.b64decode(pdf.get("data") or "")

            if not conteudo_pdf:
                raise RuntimeError("Chrome retornou PDF vazio ao converter HTML.")

            with open(caminho_pdf, "wb") as f:
                f.write(conteudo_pdf)

            _log(log, f"🧾 HTML convertido para PDF com layout preservado: {os.path.basename(caminho_pdf)}")
            return caminho_pdf

        except Exception as ex:
            raise RuntimeError(
                "Falha ao converter HTML para PDF com preservação visual usando Chrome. "
                "Verifique se o Google Chrome/Chromedriver está disponível no ambiente da aplicação. "
                f"Arquivo: {os.path.basename(caminho_html)} | Detalhe: {ex}"
            )

        finally:
            if navegador is not None:
                try:
                    navegador.quit()
                except Exception:
                    pass

def baixar_componente_digital_mesclavel(
    token: str,
    componente: Dict[str, Any],
    pasta_saida: str,
    log: LogFn = None,
) -> Dict[str, str]:
    comp_id = componente.get("componente_id")

    if not comp_id:
        raise ValueError("Componente digital sem ID.")

    tipo_arquivo = componente.get("tipo_arquivo") or "pdf"
    nome_original = componente.get("file_name") or f"componente_{comp_id}.{tipo_arquivo}"
    nome_limpo = _sanitizar_nome_arquivo(nome_original)

    ordem_mesclagem = componente.get("ordem_mesclagem")
    seq = componente.get("numeracao_sequencial")

    try:
        ordem_int = int(ordem_mesclagem)
    except Exception:
        ordem_int = None

    try:
        seq_int = int(seq)
    except Exception:
        seq_int = None

    if ordem_int is not None:
        if seq_int is not None:
            nome_limpo = f"{ordem_int:03d}_seq_{seq_int:03d}_{nome_limpo}"
        else:
            nome_limpo = f"{ordem_int:03d}_{nome_limpo}"

    _, ext_atual = os.path.splitext(nome_limpo)
    if not ext_atual:
        nome_limpo += f".{tipo_arquivo}"

    os.makedirs(pasta_saida, exist_ok=True)

    caminho_original = _nome_unico(os.path.join(pasta_saida, nome_limpo))
    caminho_pdf_mesclagem = caminho_original

    url = f"{URL_COMPONENTE_DIGITAL}/{int(comp_id)}/download"
    params = {"context": _json_compacto({}), "populate": _json_compacto([])}

    _log(log, f"📥 Baixando componente {comp_id}: {nome_original}")

    resp = requests.get(url, headers=_headers(token), params=params, timeout=TIMEOUT_DOWNLOAD)

    if resp.status_code in (401, 403):
        raise RuntimeError(f"Token expirado ou sem autorização ao baixar componente {comp_id}.")

    if resp.status_code != 200:
        raise RuntimeError(
            f"Erro ao baixar componente {comp_id}. HTTP {resp.status_code}: {resp.text[:1000]}"
        )

    conteudo = _extrair_bytes_download_componente(resp)

    if not conteudo:
        raise RuntimeError(f"Componente {comp_id} retornou conteúdo vazio.")

    with open(caminho_original, "wb") as f:
        f.write(conteudo)

    if tipo_arquivo == "html":
        base_sem_ext, _ = os.path.splitext(caminho_original)
        caminho_pdf_mesclagem = _nome_unico(base_sem_ext + "_convertido.pdf")
        converter_html_para_pdf(
            caminho_html=caminho_original,
            caminho_pdf=caminho_pdf_mesclagem,
            titulo=nome_original,
            log=log,
            token=token,
        )

    return {
        "arquivo_original": caminho_original,
        "arquivo_pdf_mesclagem": caminho_pdf_mesclagem,
        "tipo_arquivo": tipo_arquivo,
    }


# Nome antigo mantido por compatibilidade. Baixa somente se o componente for PDF.
def baixar_componente_digital_pdf(
    token: str,
    componente: Dict[str, Any],
    pasta_saida: str,
    log: LogFn = None,
) -> str:
    resultado = baixar_componente_digital_mesclavel(token, componente, pasta_saida, log)
    return resultado["arquivo_pdf_mesclagem"]


def mesclar_pdfs_locais(
    arquivos_pdf: List[str],
    caminho_saida: str,
    log: LogFn = None,
) -> str:
    arquivos_validos = [
        a for a in arquivos_pdf or [] if a and os.path.exists(a) and os.path.getsize(a) > 0
    ]

    if not arquivos_validos:
        raise RuntimeError("Nenhum PDF individual válido foi localizado para consolidação.")

    PdfReader, PdfWriter = _carregar_pypdf()

    _log(log, f"🧩 Unificando {len(arquivos_validos)} documento(s) PDF em arquivo único...")

    writer = PdfWriter()
    total_paginas = 0
    arquivos_com_falha = []

    for arquivo in arquivos_validos:
        try:
            reader = PdfReader(arquivo, strict=False)

            total_arquivo = len(reader.pages)
            if total_arquivo == 0:
                arquivos_com_falha.append(f"{arquivo} | sem páginas")
                continue

            for page in reader.pages:
                writer.add_page(page)
                total_paginas += 1

        except Exception as ex:
            arquivos_com_falha.append(f"{arquivo} | {ex}")

    if total_paginas == 0:
        detalhes = "\n".join(arquivos_com_falha[:10])
        raise RuntimeError(
            "Nenhuma página válida foi encontrada para gerar o PDF único. "
            f"Detalhes: {detalhes}"
        )

    os.makedirs(os.path.dirname(caminho_saida), exist_ok=True)

    if os.path.exists(caminho_saida):
        try:
            os.remove(caminho_saida)
        except Exception:
            caminho_saida = _nome_unico(caminho_saida)

    with open(caminho_saida, "wb") as f:
        writer.write(f)

    try:
        writer.close()
    except Exception:
        pass

    if arquivos_com_falha:
        _log(
            log,
            (
                f"⚠️ PDF único gerado com {total_paginas} página(s), "
                f"mas {len(arquivos_com_falha)} arquivo(s) foram ignorados por falha."
            ),
        )
    else:
        _log(log, f"✅ PDF único gerado com {total_paginas} página(s).")

    return caminho_saida


def baixar_processo_por_componentes_visualizador(
    token: str,
    processo_id: int,
    nup_formatado: str,
    pasta_saida: str,
    log: LogFn = None,
    apenas_processo_administrativo: bool = False,
) -> Dict[str, Any]:
    try:
        listar_volumes_processo(token=token, processo_id=processo_id, log=log)
    except Exception as ex:
        _log(log, f"⚠️ Não foi possível consultar volumes, seguindo com juntadas: {ex}")

    juntadas = listar_juntadas_processo(token=token, processo_id=processo_id, log=log)

    juntadas_ordenadas = _ordenar_juntadas_para_mesclagem(juntadas, log=log)
    componentes = extrair_componentes_mesclaveis_juntadas(
        juntadas_ordenadas,
        incluir_html=not apenas_processo_administrativo,
    )

    if apenas_processo_administrativo:
        _log(
            log,
            "🔘 Modo selecionado: Apenas processo administrativo. HTML/HTM será ignorado; somente PDFs serão baixados e mesclados.",
        )
    else:
        _log(
            log,
            "🔘 Modo selecionado: Todos os arquivos. HTML/HTM será renderizado e convertido para PDF antes da mesclagem.",
        )

    if not componentes:
        raise RuntimeError(
            "Nenhum componente digital PDF foi localizado nas juntadas do processo."
            if apenas_processo_administrativo
            else "Nenhum componente digital PDF ou HTML foi localizado nas juntadas do processo."
        )

    total_pdf = sum(1 for c in componentes if c.get("tipo_arquivo") == "pdf")
    total_html = sum(1 for c in componentes if c.get("tipo_arquivo") == "html")

    if apenas_processo_administrativo:
        _log(log, f"📄 Total de PDFs do processo administrativo localizados: {total_pdf}.")
    else:
        _log(
            log,
            f"📄 Total de componentes mescláveis localizados: {len(componentes)} | PDF: {total_pdf} | HTML: {total_html}.",
        )
    _log(
        log,
        "🧾 Componentes na ordem final: "
        + " | ".join(
            f"{c.get('ordem_mesclagem')}º={c.get('file_name')} | criadoEm={c.get('criado_em_juntada')}"
            for c in componentes
        ),
    )

    nup_sem_mascara = normalizar_nup(nup_formatado)
    pasta_temporarios = os.path.join(pasta_saida, "arquivos_temporarios", nup_sem_mascara)
    os.makedirs(pasta_temporarios, exist_ok=True)

    arquivos_pdf_mesclagem: List[str] = []
    arquivos_originais: List[str] = []
    resultados_download: List[Dict[str, str]] = []

    for idx, componente in enumerate(componentes, start=1):
        _log(
            log,
            (
                f"📥 [{idx}/{len(componentes)}] Baixando {str(componente.get('tipo_arquivo')).upper()} "
                f"da juntada criada em {componente.get('criado_em_juntada')}..."
            ),
        )

        resultado = baixar_componente_digital_mesclavel(
            token=token,
            componente=componente,
            pasta_saida=pasta_temporarios,
            log=log,
        )

        resultados_download.append(resultado)
        arquivos_originais.append(resultado["arquivo_original"])
        arquivos_pdf_mesclagem.append(resultado["arquivo_pdf_mesclagem"])

    caminho_pdf_final = os.path.join(pasta_saida, f"{nup_sem_mascara}.pdf")

    caminho_mesclado = mesclar_pdfs_locais(
        arquivos_pdf=arquivos_pdf_mesclagem,
        caminho_saida=caminho_pdf_final,
        log=log,
    )

    _log(log, f"✅ PDF final consolidado localmente: {caminho_mesclado}")

    if not MANTER_ARQUIVOS_INDIVIDUAIS:
        try:
            shutil.rmtree(pasta_temporarios, ignore_errors=True)
            pasta_pai = os.path.dirname(pasta_temporarios)
            if os.path.isdir(pasta_pai) and not os.listdir(pasta_pai):
                os.rmdir(pasta_pai)
            _log(log, "🧹 Arquivos temporários removidos após a consolidação.")
        except Exception as ex:
            _log(log, f"⚠️ Não foi possível remover arquivos temporários: {ex}")

    return {
        "juntadas": juntadas_ordenadas,
        "componentes": componentes,
        "arquivos_baixados": arquivos_originais,
        "arquivos_pdf_mesclagem": arquivos_pdf_mesclagem,
        "pdf_final": caminho_mesclado,
        "pasta_individuais": pasta_temporarios,
        "total_pdf": total_pdf,
        "total_html": total_html,
        "resultados_download": resultados_download,
    }


# ==========================================================
# COMPATIBILIDADE COM FLUXO ANTIGO
# ==========================================================
def solicitar_pdf_todas_juntadas(
    token: str,
    processo_id: int,
    juntada_ids: List[int],
    log: LogFn = None,
) -> Dict[str, Any]:
    raise RuntimeError(
        "Fluxo antigo de geração consolidada no backend desativado. "
        "Use baixar_processo_por_componentes_visualizador(), que baixa PDF/HTML e consolida localmente."
    )


def aguardar_componente_pdf_processo(*args, **kwargs):
    raise RuntimeError("Fluxo antigo de polling de componente consolidado desativado.")


def listar_componentes_pdf_por_nup(*args, **kwargs):
    return []


def baixar_componente_pdf(*args, **kwargs):
    raise RuntimeError("Use baixar_componente_digital_mesclavel no fluxo novo.")


# ==========================================================
# EXCEL / LOGS
# ==========================================================
def _ajustar_excel(caminho_xlsx: str) -> None:
    try:
        wb = load_workbook(caminho_xlsx)

        for ws in wb.worksheets:
            ws.freeze_panes = "A2"
            try:
                ws.auto_filter.ref = ws.dimensions
            except Exception:
                pass

            for colunas in ws.columns:
                letra = colunas[0].column_letter
                maior = 0
                for celula in colunas:
                    try:
                        maior = max(maior, len(str(celula.value or "")))
                    except Exception:
                        pass
                ws.column_dimensions[letra].width = min(max(maior + 2, 12), 80)

        wb.save(caminho_xlsx)
    except Exception:
        pass


def exportar_logs_download_processos(
    caminho_xlsx: str,
    df_logs: pd.DataFrame,
    df_juntadas: pd.DataFrame,
) -> None:
    os.makedirs(os.path.dirname(caminho_xlsx), exist_ok=True)

    with pd.ExcelWriter(caminho_xlsx, engine="openpyxl") as writer:
        df_logs.to_excel(writer, sheet_name="Logs", index=False)

        if not df_juntadas.empty:
            df_juntadas.to_excel(writer, sheet_name="Juntadas", index=False)
        else:
            pd.DataFrame().to_excel(writer, sheet_name="Juntadas", index=False)

        if not df_logs.empty and "Status" in df_logs.columns:
            resumo = (
                df_logs.groupby("Status")
                .size()
                .reset_index(name="Quantidade")
                .sort_values("Status")
            )
        else:
            resumo = pd.DataFrame(columns=["Status", "Quantidade"])

        resumo.to_excel(writer, sheet_name="Resumo", index=False)

    _ajustar_excel(caminho_xlsx)


# ==========================================================
# FLUXO COMPLETO
# ==========================================================
def executar_download_processos_por_nup(
    token: str,
    nups: List[str],
    diretorio_saida: str,
    log: LogFn = None,
    tentativas_componente: int = TENTATIVAS_COMPONENTE,
    espera_segundos: int = PAUSA_COMPONENTE_SEGUNDOS,
    apenas_processo_administrativo: bool = False,
) -> Dict[str, Any]:
    os.makedirs(diretorio_saida, exist_ok=True)

    logs: List[Dict[str, Any]] = []
    linhas_juntadas: List[Dict[str, Any]] = []
    arquivos: List[str] = []

    nups_normalizados: List[str] = []
    for n in nups:
        nup = normalizar_nup(n)
        if nup not in nups_normalizados:
            nups_normalizados.append(nup)

    total_nups = len(nups_normalizados)

    for indice, nup in enumerate(nups_normalizados, start=1):
        nup_formatado = formatar_nup(nup)
        registro_base = {
            "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "Indice": indice,
            "TotalNups": total_nups,
            "NUP": nup_formatado,
            "NUPSemMascara": nup,
            "ProcessoId": "",
            "QuantidadeJuntadas": 0,
            "TotalComponentesMesclados": 0,
            "TotalComponentesPDF": 0,
            "TotalComponentesHTML": 0,
            "ArquivoPDF": "",
            "PastaTemporarios": "",
            "ModoDownload": (
                "Apenas processo administrativo"
                if apenas_processo_administrativo
                else "Todos os arquivos"
            ),
            "Status": "",
            "Mensagem": "",
        }

        try:
            _log(log, f"\n🔎 [{indice}/{total_nups}] Consultando NUP {nup_formatado}...")

            processo = buscar_processo_por_nup(token=token, nup=nup, log=log)

            if not processo:
                logs.append(
                    {
                        **registro_base,
                        "Status": "NAO_LOCALIZADO",
                        "Mensagem": "Processo não localizado para o NUP informado.",
                    }
                )
                continue

            processo_id = processo.get("id")
            if not processo_id:
                raise RuntimeError(f"Processo localizado sem ID: {processo}")

            resultado_download = baixar_processo_por_componentes_visualizador(
                token=token,
                processo_id=int(processo_id),
                nup_formatado=nup_formatado,
                pasta_saida=diretorio_saida,
                log=log,
                apenas_processo_administrativo=apenas_processo_administrativo,
            )

            juntadas = resultado_download.get("juntadas", [])
            componentes = resultado_download.get("componentes", [])
            pdf_final = resultado_download.get("pdf_final")

            linhas_juntadas.extend(
                montar_linhas_juntadas(
                    nup_formatado=nup_formatado,
                    processo_id=int(processo_id),
                    juntadas=juntadas,
                )
            )

            if pdf_final:
                arquivos.append(pdf_final)

            logs.append(
                {
                    **registro_base,
                    "ProcessoId": processo_id,
                    "QuantidadeJuntadas": len(juntadas),
                    "TotalComponentesMesclados": len(componentes),
                    "TotalComponentesPDF": resultado_download.get("total_pdf", 0),
                    "TotalComponentesHTML": resultado_download.get("total_html", 0),
                    "ArquivoPDF": pdf_final or "",
                    "PastaTemporarios": resultado_download.get("pasta_individuais", ""),
                    "Status": "SUCESSO",
                    "Mensagem": f"PDF único gerado: {pdf_final}",
                }
            )

        except Exception as ex:
            mensagem = f"Erro ao processar {nup_formatado}: {ex}"
            _log(log, f"❌ {mensagem}")
            logs.append({**registro_base, "Status": "ERRO", "Mensagem": mensagem})

    df_logs = pd.DataFrame(logs)
    df_juntadas = pd.DataFrame(linhas_juntadas)

    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    caminho_xlsx = os.path.join(diretorio_saida, f"logs_download_processos_nup_{ts}.xlsx")

    exportar_logs_download_processos(
        caminho_xlsx=caminho_xlsx,
        df_logs=df_logs,
        df_juntadas=df_juntadas,
    )

    total_sucesso = int((df_logs["Status"] == "SUCESSO").sum()) if not df_logs.empty else 0
    total_erros = len(df_logs) - total_sucesso if not df_logs.empty else 0

    _log(log, f"✅ Execução concluída. Sucesso: {total_sucesso} | Pendências/erros: {total_erros}.")

    return {
        "arquivos": arquivos,
        "logs": logs,
        "juntadas": linhas_juntadas,
        "df_logs": df_logs,
        "df_juntadas": df_juntadas,
        "caminho_xlsx": caminho_xlsx,
        "diretorio_saida": diretorio_saida,
        "apenas_processo_administrativo": apenas_processo_administrativo,
    }
