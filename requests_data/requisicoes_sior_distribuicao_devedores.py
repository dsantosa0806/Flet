# ==========================================================
# REQUISIÇÕES SIOR - DISTRIBUIÇÃO DE DEVEDORES POR EQUIPE
# ==========================================================
from __future__ import annotations

import json
import re
import time
import unicodedata
import uuid
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional
from urllib.parse import quote

import pandas as pd
import requests


# ==========================================================
# URLS / CONSTANTES
# ==========================================================
BASE_HOST = "https://servicos.dnit.gov.br"
BASE_SIOR = f"{BASE_HOST}/sior"

URL_TELA_DISTRIBUICAO_DEVEDORES = f"{BASE_SIOR}/Cobranca/EquipeDistribuicao"
URL_DISTRIBUIR_QUANTIDADE = (
    f"{BASE_SIOR}/Cobranca/EquipeDistribuicao/DistribuirQuantidade"
)
URL_GERENCIAMENTO_ACOMPANHAMENTO = (
    f"{BASE_SIOR}/Cobranca/GerenciamentoAcompanhamento/List"
)

FASE_QUANTITATIVO_EQUIPE = "Equipe Cadastro Sapiens"
TIMEOUT_PADRAO = 90
MAX_TENTATIVAS = 3
PAUSA_ENTRE_REQUISICOES = 0.35

# Correlação já utilizada pelo projeto/SIOR.
EQUIPE_COD_NOME: Dict[str, str] = {
    "2": "Equipe Cobrança 1",
    "1": "Equipe Cobrança 2",
    "3": "Equipe Cobrança 3",
    "4": "Equipe Cobrança 4",
    "5": "Equipe Cobrança 5",
    "6": "Equipe Cobrança 6",
}


COLUNAS_LOG = [
    "DataHora",
    "RegistroDistribuicao",
    "OrdemExecucao",
    "LinhaExcel",
    "Devedor",
    "DevedorNumero",
    "QtdePlanilha",
    "Equipe",
    "EquipeCod",
    "LimiteFinalEquipe",
    "QuantidadeInicialEquipe",
    "SaldoAntes",
    "QtdeSolicitada",
    "QtdeDistribuida",
    "QuantidadeCalculadaApos",
    "Status",
    "Mensagem",
    "HTTPStatus",
    "RespostaStatus",
    "RespostaResumo",
]

COLUNAS_RESUMO_EQUIPE = [
    "EquipeCod",
    "Equipe",
    "Selecionada",
    "LimiteFinal",
    "QuantidadeInicial",
    "QuantidadeDistribuidaExecucao",
    "QuantidadeFinalCalculada",
    "QuantidadeFinalConfirmada",
    "SaldoFinal",
    "DevedoresComSucesso",
    "DevedoresComErro",
    "LinhasIgnoradas",
    "LimiteAtingido",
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


def _normalizar_texto(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or "").strip())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    return " ".join(texto.upper().split())


def _somente_digitos(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _inteiro(valor: Any, padrao: int = 0) -> int:
    if valor is None:
        return padrao

    try:
        if isinstance(valor, str):
            texto = valor.strip()
            if texto == "":
                return padrao
            if re.fullmatch(r"-?\d+", texto):
                return int(texto)
            if re.fullmatch(r"-?\d+\.0+", texto):
                return int(float(texto))
            if re.fullmatch(r"-?\d{1,3}(?:\.\d{3})+", texto):
                return int(texto.replace(".", ""))
            if re.fullmatch(r"-?\d+(?:,\d+)?", texto):
                return int(float(texto.replace(",", ".")))
            return int(float(texto))
        return int(float(valor))
    except (TypeError, ValueError):
        return padrao


def _resumo_resposta(valor: Any, limite: int = 1000) -> str:
    try:
        if isinstance(valor, (dict, list)):
            texto = json.dumps(valor, ensure_ascii=False, default=str)
        else:
            texto = str(valor or "")
    except Exception:
        texto = str(valor or "")

    texto = re.sub(r"\s+", " ", texto).strip()
    return texto[:limite]


def _sessao_expirada_texto(texto: str) -> bool:
    normalizado = str(texto or "").casefold()
    marcadores = (
        "a sua sessão expirou",
        "account/login",
        "/account/login",
        "entrar com gov.br",
        "acesso.gov.br",
    )
    return any(marcador in normalizado for marcador in marcadores)


def _guid(session: requests.Session) -> str:
    guid = getattr(session, "_sior_lt_guid_distribuicao_devedores", None)
    if not guid:
        guid = str(uuid.uuid4())
        setattr(session, "_sior_lt_guid_distribuicao_devedores", guid)
    return guid


def renovar_lt_guid(session: requests.Session) -> str:
    guid = str(uuid.uuid4())
    setattr(session, "_sior_lt_guid_distribuicao_devedores", guid)
    return guid


def normalizar_devedor_numero(valor: Any) -> str:
    return _somente_digitos(valor)


def formatar_cpf_cnpj(valor: Any) -> str:
    """Formata CPF/CNPJ para exibição nos registros consolidados do XLSX."""
    numero = normalizar_devedor_numero(valor)

    if len(numero) == 11:
        return f"{numero[:3]}.{numero[3:6]}.{numero[6:9]}-{numero[9:]}"

    if len(numero) == 14:
        return (
            f"{numero[:2]}.{numero[2:5]}.{numero[5:8]}/"
            f"{numero[8:12]}-{numero[12:]}"
        )

    return str(valor or "").strip()


def montar_registro_distribuicao(
    equipe: Any,
    quantidade: Any,
    devedor: Any,
    data_hora: Any,
    distribuido: bool,
) -> str:
    """
    Monta o campo textual consolidado usado no XLSX de auditoria.

    Exemplo de sucesso:
        Equipe Cobrança 5 Distribuído | 7 - 064.454.554-25 - 15/07/2026 16:25:10
    """
    acao = "Distribuído" if distribuido else "Não distribuído"
    documento = formatar_cpf_cnpj(devedor)
    quantidade_int = _inteiro(quantidade, 0)
    horario = str(data_hora or datetime.now().strftime("%d/%m/%Y %H:%M:%S"))

    return f"{str(equipe or '').strip()} {acao} | {quantidade_int} - {documento} - {horario}"


def nome_equipe_por_codigo(codigo: Any) -> str:
    chave = str(codigo or "").strip().replace(".0", "")
    return EQUIPE_COD_NOME.get(chave, f"Equipe não mapeada ({chave})")


EQUIPE_NOME_COD = {
    _normalizar_texto(nome): codigo
    for codigo, nome in EQUIPE_COD_NOME.items()
}


def codigo_equipe_por_valor(valor: Any) -> str:
    """
    Aceita código numérico ou nome da equipe.

    Exemplos:
    - 2 -> Equipe Cobrança 1
    - Equipe Cobrança 1 -> 2
    """
    texto = str(valor or "").strip()
    if not texto:
        return ""

    texto_numero = texto.replace(".0", "")
    if texto_numero.isdigit():
        return texto_numero if texto_numero in EQUIPE_COD_NOME else ""

    return EQUIPE_NOME_COD.get(_normalizar_texto(texto), "")


def descricao_equipe(codigo: Any) -> str:
    chave = str(codigo or "").strip().replace(".0", "")
    return f"{nome_equipe_por_codigo(chave)} (código {chave})"


def url_tela_distribuicao_devedor(devedor: Any = None) -> str:
    if devedor is None or not str(devedor).strip():
        return f"{URL_TELA_DISTRIBUICAO_DEVEDORES}?Bind=true"

    devedor_qs = quote(str(devedor).strip(), safe="")
    return (
        f"{URL_TELA_DISTRIBUICAO_DEVEDORES}?"
        f"Devedor={devedor_qs}&Bind=true&Page=1&PageSize=10"
    )


def preparar_headers_distribuicao_devedores(
    session: requests.Session,
    devedor: Any = None,
) -> None:
    session.headers.update(
        {
            "Accept": "*/*",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
            "Origin": BASE_HOST,
            "Referer": url_tela_distribuicao_devedor(devedor),
            "Host": "servicos.dnit.gov.br",
            "X-Lt-Session-Guid": _guid(session),
            "X-Requested-With": "XMLHttpRequest",
        }
    )


def _headers_html(session: requests.Session) -> Dict[str, str]:
    preparar_headers_distribuicao_devedores(session)
    return {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": f"{BASE_SIOR}/",
        "Host": "servicos.dnit.gov.br",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "X-Lt-Session-Guid": _guid(session),
    }


def _headers_ajax(
    session: requests.Session,
    referer: Optional[str] = None,
    content_type: Optional[str] = None,
) -> Dict[str, str]:
    preparar_headers_distribuicao_devedores(session)
    headers = {
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        "Origin": BASE_HOST,
        "Referer": referer or url_tela_distribuicao_devedor(),
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "X-Lt-Session-Guid": _guid(session),
        "X-Requested-With": "XMLHttpRequest",
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


# ==========================================================
# INICIALIZAÇÃO / QUANTITATIVOS
# ==========================================================
def inicializar_tela_distribuicao_devedores(
    session: requests.Session,
    log: LogFn = None,
    timeout: int = TIMEOUT_PADRAO,
    renovar_guid: bool = True,
) -> None:
    if renovar_guid:
        renovar_lt_guid(session)

    _log(log, "🌐 Inicializando tela de Distribuição de Devedores via requests.Session...")

    resp = session.get(
        url_tela_distribuicao_devedor(),
        headers=_headers_html(session),
        timeout=timeout,
        allow_redirects=True,
    )

    if resp.status_code not in (200, 201, 204):
        raise RuntimeError(
            "Falha ao acessar a tela de Distribuição de Devedores. "
            f"HTTP {resp.status_code}: {(resp.text or '')[:500]}"
        )

    if _sessao_expirada_texto(resp.text or ""):
        raise RuntimeError(
            "Sessão expirada ao acessar a tela de Distribuição de Devedores."
        )

    _log(log, "✅ Tela de Distribuição de Devedores inicializada.")


def _extrair_lista_json(payload: Any) -> List[dict]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]

    if not isinstance(payload, dict):
        return []

    for chave in ("Data", "Equipes", "Results", "Items", "entities"):
        valor = payload.get(chave)
        if isinstance(valor, list):
            return [item for item in valor if isinstance(item, dict)]

    return []


def _codigo_equipe_do_registro(item: dict) -> str:
    for chave in (
        "EquipeCodigoProcesso",
        "Equipe_CodigoProcesso",
        "EquipeCodigo",
        "Equipe_Codigo",
        "EquipeCod",
        "CodigoEquipe",
    ):
        valor = item.get(chave)
        codigo = codigo_equipe_por_valor(valor)
        if codigo:
            return codigo

    nome = (
        item.get("Equipe_Nome")
        or item.get("EquipeNome")
        or item.get("Equipe")
        or item.get("NomeEquipe")
    )
    return codigo_equipe_por_valor(nome)


def consultar_quantidades_atuais_equipes(
    session: requests.Session,
    log: LogFn = None,
    timeout: int = TIMEOUT_PADRAO,
) -> pd.DataFrame:
    """
    Consulta o quantitativo atual da fase "Equipe Cadastro Sapiens".

    Retorna uma linha por código de equipe conhecido. Equipes não retornadas pelo
    endpoint permanecem com QuantidadeAtual=0 e EncontradaNoSIOR=False.
    """
    params = {
        "sort": "",
        "page": 1,
        "pageSize": 100,
        "group": "",
        "filter": "",
        "bind": "true",
    }

    referer = (
        f"{BASE_SIOR}/Cobranca/GerenciamentoAcompanhamento/"
        "?Bind=true&PageSize=All"
    )

    _log(log, "📊 Consultando quantitativos atuais das equipes...")

    resp = session.get(
        URL_GERENCIAMENTO_ACOMPANHAMENTO,
        params=params,
        headers=_headers_ajax(session, referer=referer),
        timeout=timeout,
        allow_redirects=True,
    )

    if resp.status_code != 200:
        raise RuntimeError(
            "Falha ao consultar quantitativos atuais das equipes. "
            f"HTTP {resp.status_code}: {(resp.text or '')[:800]}"
        )

    if _sessao_expirada_texto(resp.text or ""):
        raise RuntimeError(
            "Sessão expirada ao consultar quantitativos das equipes."
        )

    try:
        payload = resp.json()
    except ValueError as ex:
        raise RuntimeError(
            "O SIOR retornou conteúdo não JSON ao consultar os quantitativos."
        ) from ex

    registros = _extrair_lista_json(payload)
    quantidades: Dict[str, int] = {codigo: 0 for codigo in EQUIPE_COD_NOME}
    encontradas: Dict[str, bool] = {codigo: False for codigo in EQUIPE_COD_NOME}

    fase_normalizada = _normalizar_texto(FASE_QUANTITATIVO_EQUIPE)

    for item in registros:
        fase = (
            item.get("Cobranca_Fase")
            or item.get("CobrancaFase")
            or item.get("Fase")
            or ""
        )

        if fase and _normalizar_texto(fase) != fase_normalizada:
            continue

        codigo = _codigo_equipe_do_registro(item)
        if not codigo or codigo not in quantidades:
            continue

        quantidade = _inteiro(
            item.get("Cobranca_Qtde")
            if item.get("Cobranca_Qtde") is not None
            else item.get("CobrancaQtde")
            if item.get("CobrancaQtde") is not None
            else item.get("Quantidade")
            if item.get("Quantidade") is not None
            else item.get("Qtde"),
            0,
        )

        quantidades[codigo] += max(0, quantidade)
        encontradas[codigo] = True

    linhas = []
    for codigo, nome in EQUIPE_COD_NOME.items():
        linhas.append(
            {
                "EquipeCod": codigo,
                "Equipe": nome,
                "QuantidadeAtual": quantidades[codigo],
                "EncontradaNoSIOR": encontradas[codigo],
                "Fase": FASE_QUANTITATIVO_EQUIPE,
            }
        )

    df = pd.DataFrame(linhas)
    _log(
        log,
        "✅ Quantitativos atuais carregados: "
        + "; ".join(
            f"{row.Equipe}={int(row.QuantidadeAtual)}"
            for row in df.itertuples(index=False)
        ),
    )
    return df


# ==========================================================
# POST DE DISTRIBUIÇÃO
# ==========================================================
def build_payload_distribuicao(
    devedor_numero_inscricao: str,
    equipe_codigo_processo: Any,
    equipe_nome: str,
    equipe_qtde_distribuir: int,
    equipe_qtde_distribuida: int = 0,
) -> Dict[str, Any]:
    return {
        "sort": "",
        "group": "",
        "filter": "",
        "models[0].DevedorNumeroInscricao": str(devedor_numero_inscricao),
        "models[0].EquipeCodigoProcesso": str(equipe_codigo_processo),
        "models[0].EquipeNome": str(equipe_nome),
        "models[0].EquipeQtdeDistribuida": int(equipe_qtde_distribuida),
        "models[0].EquipeQtdeDistribuir": int(equipe_qtde_distribuir),
    }


def distribuir_quantidade_devedor(
    session: requests.Session,
    devedor: Any,
    equipe_codigo: Any,
    quantidade: int,
    log: LogFn = None,
    timeout: int = TIMEOUT_PADRAO,
    tentativas: int = MAX_TENTATIVAS,
) -> Dict[str, Any]:
    devedor_numero = normalizar_devedor_numero(devedor)
    equipe_codigo = str(equipe_codigo or "").strip().replace(".0", "")
    equipe_nome = nome_equipe_por_codigo(equipe_codigo)
    quantidade = int(quantidade)

    if len(devedor_numero) not in (11, 14):
        raise ValueError(
            f"Devedor inválido: {devedor}. Informe CPF/CNPJ com 11 ou 14 dígitos."
        )

    if equipe_codigo not in EQUIPE_COD_NOME:
        raise ValueError(f"Código de equipe inválido: {equipe_codigo}.")

    if quantidade <= 0:
        raise ValueError("A quantidade a distribuir deve ser maior que zero.")

    payload = build_payload_distribuicao(
        devedor_numero_inscricao=devedor_numero,
        equipe_codigo_processo=equipe_codigo,
        equipe_nome=equipe_nome,
        equipe_qtde_distribuir=quantidade,
        equipe_qtde_distribuida=0,
    )

    referer = url_tela_distribuicao_devedor(devedor_numero)
    ultimo_erro: Optional[str] = None

    for tentativa in range(1, max(1, int(tentativas)) + 1):
        try:
            resp = session.post(
                URL_DISTRIBUIR_QUANTIDADE,
                data=payload,
                headers=_headers_ajax(
                    session,
                    referer=referer,
                    content_type="application/x-www-form-urlencoded; charset=UTF-8",
                ),
                timeout=timeout,
                allow_redirects=True,
            )

            texto = resp.text or ""
            if _sessao_expirada_texto(texto):
                return {
                    "sucesso": False,
                    "sessao_expirada": True,
                    "http_status": resp.status_code,
                    "status": "SESSAO_EXPIRADA",
                    "mensagem": "Sessão SIOR expirada durante a distribuição.",
                    "resposta": _resumo_resposta(texto),
                }

            if resp.status_code in (429, 500, 502, 503, 504):
                ultimo_erro = f"HTTP {resp.status_code}: {_resumo_resposta(texto)}"
                if tentativa < tentativas:
                    espera = min(2 * tentativa, 6)
                    _log(
                        log,
                        f"⚠️ Falha transitória ao distribuir {devedor_numero}. "
                        f"Nova tentativa em {espera}s ({tentativa}/{tentativas}).",
                    )
                    time.sleep(espera)
                    continue

            if resp.status_code != 200:
                return {
                    "sucesso": False,
                    "sessao_expirada": False,
                    "http_status": resp.status_code,
                    "status": "ERRO_HTTP",
                    "mensagem": f"Falha HTTP {resp.status_code} no POST de distribuição.",
                    "resposta": _resumo_resposta(texto),
                }

            try:
                conteudo = resp.json()
            except ValueError:
                return {
                    "sucesso": False,
                    "sessao_expirada": False,
                    "http_status": resp.status_code,
                    "status": "JSON_INVALIDO",
                    "mensagem": "Resposta do SIOR não está em formato JSON.",
                    "resposta": _resumo_resposta(texto),
                }

            status = str(
                conteudo.get("status")
                or conteudo.get("Status")
                or conteudo.get("resultado")
                or conteudo.get("Resultado")
                or ""
            ).strip()
            status_normalizado = _normalizar_texto(status)

            sucesso = (
                status_normalizado in {"OK", "SUCCESS", "SUCESSO"}
                or conteudo.get("success") is True
                or conteudo.get("sucesso") is True
            )

            mensagem = str(
                conteudo.get("message")
                or conteudo.get("Message")
                or conteudo.get("mensagem")
                or conteudo.get("Mensagem")
                or ("Distribuição realizada." if sucesso else "Status inesperado retornado pelo SIOR.")
            ).strip()

            return {
                "sucesso": sucesso,
                "sessao_expirada": False,
                "http_status": resp.status_code,
                "status": status or ("OK" if sucesso else "STATUS_INESPERADO"),
                "mensagem": mensagem,
                "resposta": _resumo_resposta(conteudo),
            }

        except requests.RequestException as ex:
            ultimo_erro = str(ex)
            if tentativa < tentativas:
                espera = min(2 * tentativa, 6)
                _log(
                    log,
                    f"⚠️ Falha de conexão ao distribuir {devedor_numero}. "
                    f"Nova tentativa em {espera}s ({tentativa}/{tentativas}).",
                )
                time.sleep(espera)
                continue

    return {
        "sucesso": False,
        "sessao_expirada": False,
        "http_status": None,
        "status": "ERRO_CONEXAO",
        "mensagem": f"Falha após {tentativas} tentativa(s): {ultimo_erro}",
        "resposta": _resumo_resposta(ultimo_erro),
    }


# ==========================================================
# EXECUÇÃO COMPLETA POR LIMITES
# ==========================================================
def _normalizar_limites(limites_equipes: Dict[Any, Any]) -> Dict[str, int]:
    limites: Dict[str, int] = {}

    for codigo_original, limite_original in (limites_equipes or {}).items():
        codigo = codigo_equipe_por_valor(codigo_original)
        if not codigo:
            raise ValueError(f"Equipe inválida nos limites: {codigo_original}.")

        limite = _inteiro(limite_original, -1)
        if limite < 0:
            raise ValueError(
                f"Limite inválido para {descricao_equipe(codigo)}: {limite_original}."
            )

        limites[codigo] = limite

    if not limites:
        raise ValueError("Selecione ao menos uma equipe e informe seu limite final.")

    return limites


def _ordenar_df_por_equipes_selecionadas(
    df: pd.DataFrame,
    codigos_selecionados: Iterable[str],
) -> pd.DataFrame:
    blocos = []
    for codigo in codigos_selecionados:
        bloco = df[df["EquipeCod"].astype(str) == str(codigo)].copy()
        if not bloco.empty:
            blocos.append(bloco)

    if not blocos:
        return pd.DataFrame(columns=df.columns)

    return pd.concat(blocos, ignore_index=True)


def executar_distribuicao_devedores(
    session: requests.Session,
    df_molde: pd.DataFrame,
    limites_equipes: Dict[Any, Any],
    log: LogFn = None,
    progresso: ProgressFn = None,
    pausa_entre_requisicoes: float = PAUSA_ENTRE_REQUISICOES,
) -> Dict[str, Any]:
    """
    Distribui os devedores das equipes selecionadas até o limite final de cada equipe.

    Regras principais:
    - A equipe da linha é preservada e correlacionada ao código oficial.
    - O limite é o quantitativo final desejado da equipe, e não apenas o volume a adicionar.
    - A quantidade enviada em cada POST é limitada ao saldo restante da equipe.
    - Linhas de equipes não selecionadas são registradas no XLSX como ignoradas.
    - Ao final, os quantitativos são consultados novamente para conferência.
    """
    if df_molde is None or df_molde.empty:
        raise ValueError("A planilha validada está vazia.")

    obrigatorias = {"Devedor", "DevedorNumero", "Qtde", "EquipeCod", "Equipe"}
    ausentes = obrigatorias.difference(df_molde.columns)
    if ausentes:
        raise ValueError(
            "DataFrame sem as colunas obrigatórias: " + ", ".join(sorted(ausentes))
        )

    limites = _normalizar_limites(limites_equipes)
    codigos_selecionados = list(limites.keys())

    inicio = time.monotonic()
    duracoes_recentes: deque[float] = deque(maxlen=30)
    logs: List[Dict[str, Any]] = []

    quantitativos_antes = consultar_quantidades_atuais_equipes(
        session=session,
        log=log,
    )

    mapa_antes = {
        str(row.EquipeCod): int(row.QuantidadeAtual)
        for row in quantitativos_antes.itertuples(index=False)
    }
    mapa_encontradas = {
        str(row.EquipeCod): bool(row.EncontradaNoSIOR)
        for row in quantitativos_antes.itertuples(index=False)
    }

    equipes_nao_encontradas = [
        descricao_equipe(codigo)
        for codigo in codigos_selecionados
        if not mapa_encontradas.get(codigo, False)
    ]
    if equipes_nao_encontradas:
        raise RuntimeError(
            "Não foi possível confirmar o quantitativo atual no SIOR para: "
            + "; ".join(equipes_nao_encontradas)
            + ". A execução foi interrompida para evitar distribuição acima do limite."
        )

    estado_equipes: Dict[str, Dict[str, Any]] = {}
    for codigo in codigos_selecionados:
        quantidade_inicial = int(mapa_antes.get(codigo, 0))
        estado_equipes[codigo] = {
            "EquipeCod": codigo,
            "Equipe": nome_equipe_por_codigo(codigo),
            "LimiteFinal": int(limites[codigo]),
            "QuantidadeInicial": quantidade_inicial,
            "QuantidadeAtualCalculada": quantidade_inicial,
            "QuantidadeDistribuidaExecucao": 0,
            "DevedoresComSucesso": 0,
            "DevedoresComErro": 0,
            "LinhasIgnoradas": 0,
        }

    df_execucao = _ordenar_df_por_equipes_selecionadas(
        df=df_molde,
        codigos_selecionados=codigos_selecionados,
    )

    if df_execucao.empty:
        raise ValueError(
            "Nenhuma linha da planilha pertence às equipes selecionadas."
        )

    total = int(len(df_execucao))
    processados = 0
    sucessos = 0
    erros = 0
    ignorados = 0
    qtde_distribuida_total = 0

    _emitir_progresso(
        progresso,
        {
            "fase": "iniciando",
            "mensagem": "Quantitativos atuais carregados. Iniciando a distribuição.",
            "processados": 0,
            "total": total,
            "restantes": total,
            "percentual": 0.0,
            "sucessos": 0,
            "erros": 0,
            "ignorados": 0,
            "qtde_distribuida": 0,
            "tempo_decorrido_segundos": 0.0,
            "velocidade_itens_min": None,
            "eta_segundos": None,
            "previsao_termino": None,
            "equipes": {
                codigo: {
                    "nome": dados["Equipe"],
                    "inicial": dados["QuantidadeInicial"],
                    "atual": dados["QuantidadeAtualCalculada"],
                    "limite": dados["LimiteFinal"],
                }
                for codigo, dados in estado_equipes.items()
            },
        },
    )

    for ordem, (_, row) in enumerate(df_execucao.iterrows(), start=1):
        inicio_item = time.monotonic()

        codigo = str(row.get("EquipeCod", "")).strip().replace(".0", "")
        equipe = nome_equipe_por_codigo(codigo)
        devedor = str(row.get("Devedor", "")).strip()
        devedor_numero = normalizar_devedor_numero(row.get("DevedorNumero", devedor))
        qtde_planilha = int(row.get("Qtde", 0))
        linha_excel = _inteiro(row.get("LinhaExcel"), 0)

        estado = estado_equipes[codigo]
        limite = int(estado["LimiteFinal"])
        quantidade_inicial = int(estado["QuantidadeInicial"])
        quantidade_atual = int(estado["QuantidadeAtualCalculada"])
        saldo_antes = max(0, limite - quantidade_atual)

        base_log = {
            "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            "RegistroDistribuicao": "",
            "OrdemExecucao": ordem,
            "LinhaExcel": linha_excel,
            "Devedor": devedor,
            "DevedorNumero": devedor_numero,
            "QtdePlanilha": qtde_planilha,
            "Equipe": equipe,
            "EquipeCod": codigo,
            "LimiteFinalEquipe": limite,
            "QuantidadeInicialEquipe": quantidade_inicial,
            "SaldoAntes": saldo_antes,
            "QtdeSolicitada": 0,
            "QtdeDistribuida": 0,
            "QuantidadeCalculadaApos": quantidade_atual,
            "Status": "",
            "Mensagem": "",
            "HTTPStatus": None,
            "RespostaStatus": "",
            "RespostaResumo": "",
        }

        if quantidade_atual >= limite:
            base_log.update(
                {
                    "Status": "LIMITE_ATINGIDO",
                    "Mensagem": (
                        f"{equipe} já atingiu o limite final de {limite}. "
                        "Nenhum POST foi enviado para esta linha."
                    ),
                }
            )
            logs.append(base_log)
            ignorados += 1
            estado["LinhasIgnoradas"] += 1
            _log(
                log,
                f"ℹ️ {equipe}: limite {limite} já atingido. "
                f"Devedor {devedor_numero} não processado.",
            )
        else:
            quantidade_solicitada = min(qtde_planilha, saldo_antes)
            base_log["QtdeSolicitada"] = quantidade_solicitada

            _log(
                log,
                f"➡️ {equipe} | devedor {devedor_numero} | "
                f"solicitação {quantidade_solicitada} | saldo {saldo_antes}.",
            )

            resultado = distribuir_quantidade_devedor(
                session=session,
                devedor=devedor_numero,
                equipe_codigo=codigo,
                quantidade=quantidade_solicitada,
                log=log,
            )

            if resultado.get("sessao_expirada"):
                raise RuntimeError(
                    "A sessão do SIOR expirou durante a distribuição. "
                    "A execução foi interrompida para evitar registros inconsistentes."
                )

            base_log["HTTPStatus"] = resultado.get("http_status")
            base_log["RespostaStatus"] = resultado.get("status", "")
            base_log["RespostaResumo"] = resultado.get("resposta", "")

            if resultado.get("sucesso"):
                quantidade_atual += quantidade_solicitada
                estado["QuantidadeAtualCalculada"] = quantidade_atual
                estado["QuantidadeDistribuidaExecucao"] += quantidade_solicitada
                estado["DevedoresComSucesso"] += 1

                sucessos += 1
                qtde_distribuida_total += quantidade_solicitada

                status = (
                    "SUCESSO_PARCIAL_LIMITE"
                    if quantidade_solicitada < qtde_planilha
                    else "SUCESSO"
                )
                mensagem = (
                    f"Distribuição concluída. Quantidade enviada: {quantidade_solicitada}."
                )
                if status == "SUCESSO_PARCIAL_LIMITE":
                    mensagem += (
                        f" A linha informava {qtde_planilha}, mas somente o saldo "
                        f"de {quantidade_solicitada} foi necessário para atingir o limite."
                    )

                base_log.update(
                    {
                        "RegistroDistribuicao": montar_registro_distribuicao(
                            equipe=equipe,
                            quantidade=quantidade_solicitada,
                            devedor=devedor_numero,
                            data_hora=base_log["DataHora"],
                            distribuido=True,
                        ),
                        "QtdeDistribuida": quantidade_solicitada,
                        "QuantidadeCalculadaApos": quantidade_atual,
                        "Status": status,
                        "Mensagem": mensagem,
                    }
                )
                _log(
                    log,
                    f"✅ {equipe}: {quantidade_solicitada} distribuído(s) para "
                    f"{devedor_numero}. Total calculado: {quantidade_atual}/{limite}.",
                )
            else:
                erros += 1
                estado["DevedoresComErro"] += 1
                base_log.update(
                    {
                        "RegistroDistribuicao": montar_registro_distribuicao(
                            equipe=equipe,
                            quantidade=quantidade_solicitada,
                            devedor=devedor_numero,
                            data_hora=base_log["DataHora"],
                            distribuido=False,
                        ),
                        "Status": "ERRO",
                        "Mensagem": resultado.get("mensagem", "Falha na distribuição."),
                    }
                )
                _log(
                    log,
                    f"❌ {equipe}: falha ao distribuir devedor {devedor_numero}. "
                    f"{resultado.get('mensagem', '')}",
                )

            logs.append(base_log)

        processados += 1
        duracao_item = max(0.0001, time.monotonic() - inicio_item)
        duracoes_recentes.append(duracao_item)
        decorrido = time.monotonic() - inicio
        restantes = max(0, total - processados)
        media_item = (
            sum(duracoes_recentes) / len(duracoes_recentes)
            if duracoes_recentes
            else None
        )
        eta = media_item * restantes if media_item is not None else None
        previsao = (
            (datetime.now() + timedelta(seconds=eta)).strftime("%d/%m/%Y %H:%M:%S")
            if eta is not None
            else None
        )
        velocidade = (
            processados / (decorrido / 60)
            if decorrido > 0
            else None
        )

        _emitir_progresso(
            progresso,
            {
                "fase": "processando",
                "mensagem": (
                    f"Processando {equipe}. "
                    f"Total calculado: {estado['QuantidadeAtualCalculada']}/{limite}."
                ),
                "equipe_atual": equipe,
                "processados": processados,
                "total": total,
                "restantes": restantes,
                "percentual": (processados / total * 100) if total else 100.0,
                "sucessos": sucessos,
                "erros": erros,
                "ignorados": ignorados,
                "qtde_distribuida": qtde_distribuida_total,
                "tempo_decorrido_segundos": decorrido,
                "velocidade_itens_min": velocidade,
                "eta_segundos": eta,
                "previsao_termino": previsao,
                "equipes": {
                    cod: {
                        "nome": dados["Equipe"],
                        "inicial": dados["QuantidadeInicial"],
                        "atual": dados["QuantidadeAtualCalculada"],
                        "limite": dados["LimiteFinal"],
                    }
                    for cod, dados in estado_equipes.items()
                },
            },
        )

        if pausa_entre_requisicoes and processados < total:
            time.sleep(max(0.0, float(pausa_entre_requisicoes)))

    # Registra também linhas de equipes não selecionadas para auditoria completa.
    df_ignoradas = df_molde[
        ~df_molde["EquipeCod"].astype(str).isin(codigos_selecionados)
    ]
    for _, row in df_ignoradas.iterrows():
        codigo = str(row.get("EquipeCod", "")).strip().replace(".0", "")
        logs.append(
            {
                "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                "RegistroDistribuicao": "",
                "OrdemExecucao": None,
                "LinhaExcel": _inteiro(row.get("LinhaExcel"), 0),
                "Devedor": str(row.get("Devedor", "")).strip(),
                "DevedorNumero": normalizar_devedor_numero(row.get("DevedorNumero")),
                "QtdePlanilha": _inteiro(row.get("Qtde"), 0),
                "Equipe": nome_equipe_por_codigo(codigo),
                "EquipeCod": codigo,
                "LimiteFinalEquipe": None,
                "QuantidadeInicialEquipe": None,
                "SaldoAntes": None,
                "QtdeSolicitada": 0,
                "QtdeDistribuida": 0,
                "QuantidadeCalculadaApos": None,
                "Status": "EQUIPE_NAO_SELECIONADA",
                "Mensagem": "Linha mantida para auditoria; equipe não selecionada na interface.",
                "HTTPStatus": None,
                "RespostaStatus": "",
                "RespostaResumo": "",
            }
        )

    df_logs = pd.DataFrame(logs, columns=COLUNAS_LOG)

    try:
        quantitativos_depois = consultar_quantidades_atuais_equipes(
            session=session,
            log=log,
        )
    except Exception as ex:
        _log(log, f"⚠️ Não foi possível confirmar quantitativos finais: {ex}")
        quantitativos_depois = pd.DataFrame(
            [
                {
                    "EquipeCod": codigo,
                    "Equipe": dados["Equipe"],
                    "QuantidadeAtual": dados["QuantidadeAtualCalculada"],
                    "EncontradaNoSIOR": False,
                    "Fase": FASE_QUANTITATIVO_EQUIPE,
                }
                for codigo, dados in estado_equipes.items()
            ]
        )

    mapa_depois = {
        str(row.EquipeCod): int(row.QuantidadeAtual)
        for row in quantitativos_depois.itertuples(index=False)
    }

    resumo_equipes: List[Dict[str, Any]] = []
    for codigo, nome in EQUIPE_COD_NOME.items():
        selecionada = codigo in estado_equipes
        if selecionada:
            dados = estado_equipes[codigo]
            final_confirmada = int(
                mapa_depois.get(codigo, dados["QuantidadeAtualCalculada"])
            )
            limite = int(dados["LimiteFinal"])
            resumo_equipes.append(
                {
                    "EquipeCod": codigo,
                    "Equipe": nome,
                    "Selecionada": True,
                    "LimiteFinal": limite,
                    "QuantidadeInicial": int(dados["QuantidadeInicial"]),
                    "QuantidadeDistribuidaExecucao": int(
                        dados["QuantidadeDistribuidaExecucao"]
                    ),
                    "QuantidadeFinalCalculada": int(
                        dados["QuantidadeAtualCalculada"]
                    ),
                    "QuantidadeFinalConfirmada": final_confirmada,
                    "SaldoFinal": max(0, limite - final_confirmada),
                    "DevedoresComSucesso": int(dados["DevedoresComSucesso"]),
                    "DevedoresComErro": int(dados["DevedoresComErro"]),
                    "LinhasIgnoradas": int(dados["LinhasIgnoradas"]),
                    "LimiteAtingido": final_confirmada >= limite,
                }
            )
        else:
            quantidade = int(mapa_antes.get(codigo, 0))
            resumo_equipes.append(
                {
                    "EquipeCod": codigo,
                    "Equipe": nome,
                    "Selecionada": False,
                    "LimiteFinal": None,
                    "QuantidadeInicial": quantidade,
                    "QuantidadeDistribuidaExecucao": 0,
                    "QuantidadeFinalCalculada": quantidade,
                    "QuantidadeFinalConfirmada": int(
                        mapa_depois.get(codigo, quantidade)
                    ),
                    "SaldoFinal": None,
                    "DevedoresComSucesso": 0,
                    "DevedoresComErro": 0,
                    "LinhasIgnoradas": int(
                        (
                            df_molde["EquipeCod"].astype(str) == codigo
                        ).sum()
                    ),
                    "LimiteAtingido": False,
                }
            )

    df_resumo_equipes = pd.DataFrame(
        resumo_equipes,
        columns=COLUNAS_RESUMO_EQUIPE,
    )

    decorrido_total = time.monotonic() - inicio
    _emitir_progresso(
        progresso,
        {
            "fase": "concluido",
            "mensagem": "Distribuição finalizada e quantitativos finais conferidos.",
            "processados": total,
            "total": total,
            "restantes": 0,
            "percentual": 100.0,
            "sucessos": sucessos,
            "erros": erros,
            "ignorados": ignorados,
            "qtde_distribuida": qtde_distribuida_total,
            "tempo_decorrido_segundos": decorrido_total,
            "velocidade_itens_min": (
                total / (decorrido_total / 60) if decorrido_total > 0 else None
            ),
            "eta_segundos": 0.0,
            "previsao_termino": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        },
    )

    return {
        "logs": df_logs,
        "resumo_equipes": df_resumo_equipes,
        "quantitativos_antes": quantitativos_antes,
        "quantitativos_depois": quantitativos_depois,
        "total_linhas_processadas": total,
        "total_sucessos": sucessos,
        "total_erros": erros,
        "total_ignorados": ignorados,
        "quantidade_distribuida": qtde_distribuida_total,
        "duracao_segundos": decorrido_total,
    }
