# ==========================================================
# REQUISIÇÕES - SUPER SAPIENS DÍVIDA
# CADASTRO DE CRÉDITOS POR PLANILHA
# ==========================================================
from __future__ import annotations

import json
import math
import re
import threading
import time
import unicodedata
from collections import deque
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import pandas as pd
import requests

from navegador.login_super_sapiens import (
    carregar_token_de_arquivo,
    obter_token_para_request,
    renovar_token_agora,
)
from requests_data.requisicao_sapiens_divida_varredura import (
    executar_varredura_administrativa,
)
from requests_data.requisicao_sapiens_divida_lancamento import (
    executar_lancamento_tarefas,
)


# ==========================================================
# CONFIGURAÇÕES DO SAPIENS DÍVIDA
# ==========================================================
BACKEND = "https://supersapiensbackend.agu.gov.br"
URL_PESSOA_SEARCH = f"{BACKEND}/v1/divida/pessoa/search"
URL_CREDITO = f"{BACKEND}/v1/divida/credito"

TIMEOUT_CONSULTA = 60
TIMEOUT_CADASTRO = 120
MAX_TENTATIVAS = 4
PAUSA_ENTRE_CADASTROS = 0.25
PAUSA_BLOQUEIO_PADRAO = 8
JANELA_MEDIA_DURACAO = 40

# IDs utilizados pelo código original fornecido pelo usuário.
CREDOR_ID_PADRAO = 902
REGIONAL_ID_PADRAO = 1423
UNIDADE_RESPONSAVEL_ID_PADRAO = 3541
MODALIDADE_DOCUMENTO_ORIGEM_ID = 2

# Estrutura oficial da planilha de cadastro no Sapiens Dívida.
# Todas as 24 colunas devem existir no arquivo, na ordem abaixo. As três
# colunas de defesa podem ficar sem valor, mas não podem ser removidas.
COLUNAS_MOLDE_DIVIDA = [
    "NUP",
    "CREDOR",
    "COMPLEMENTO1",
    "COMPLEMENTO2",
    "NUMERO1",
    "DEVEDOR",
    "VENCIMENTO",
    "MORA",
    "SELIC",
    "VALOR",
    "MODALIDADE",
    "NUMERO2",
    "INFRACAO",
    "NOTIFICACAO",
    "CONSTITUICAO",
    "DECURSO",
    "REGIONAL",
    "UNIDADE",
    "ETIQUETA",
    "POSTAGEM_NA",
    "POSTAGEM_NP",
    "DEFESA_PROTOCOLO",
    "DEFESA_JULGAMENTO",
    "DEFESA_CIENCIA",
]

# Mantidos para compatibilidade com a aba e integrações anteriores.
# "Obrigatórias" aqui significa obrigatórias na estrutura da planilha.
COLUNAS_OBRIGATORIAS = list(COLUNAS_MOLDE_DIVIDA)
COLUNAS_OPCIONAIS: List[str] = []
COLUNAS_VALOR_OPCIONAL = [
    "DEFESA_PROTOCOLO",
    "DEFESA_JULGAMENTO",
    "DEFESA_CIENCIA",
]

COLUNAS_LOG = [
    "DataHora",
    "LinhaExcel",
    "Ordem",
    "NUP",
    "Devedor",
    "DevedorNormalizado",
    "NumeroAuto",
    "Numero1",
    "Numero2",
    "ValorOriginario",
    "DefesaApresentada",
    "DefesaProtocolo",
    "DefesaJulgamento",
    "DefesaCiencia",
    "NotificacaoInicialOriginal",
    "NotificacaoInicialEnviada",
    "AjusteNotificacaoPorDefesa",
    "PessoaID",
    "CreditoID",
    "NumeroCredito",
    "StatusLancamentoTarefa",
    "MensagemLancamentoTarefa",
    "FaseID",
    "FaseUUID",
    "Status",
    "Etapa",
    "Mensagem",
    "HTTPStatus",
    "RespostaResumo",
    "DuracaoSegundos",
]

STATUS_SUCESSO = "SUCESSO"
STATUS_VALIDACAO = "ERRO_VALIDACAO"
STATUS_ERRO = "ERRO"
STATUS_NAO_PROCESSADO = "NAO_PROCESSADO"
STATUS_INTERROMPIDO = "INTERROMPIDO"

ESPECIES_CREDITO = {
    "DEMAIS MULTAS": 1121,
    "AVANCO": 1101,
    "PESO": 701,
    "VELOCIDADE": 841,
}

FUNDAMENTOS_LEGAIS = {
    "DEMAIS MULTAS": "LEI N. 9.503/1997 E OUTROS",
    "AVANCO": "ART. 208 DA LEI N. 9.503/1997 E OUTROS",
    "PESO": "ART. 231 DA LEI N. 9.503/1997 E OUTROS",
    "VELOCIDADE": "ART. 218 DA LEI N. 9.503/1997",
}

LogFn = Optional[Callable[[str], None]]
ProgressFn = Optional[Callable[[Dict[str, Any]], None]]


# ==========================================================
# EXCEÇÕES
# ==========================================================
class ErroRequisicaoSapiens(RuntimeError):
    def __init__(
        self,
        mensagem: str,
        status_code: Optional[int] = None,
        resposta: str = "",
    ) -> None:
        super().__init__(mensagem)
        self.status_code = status_code
        self.resposta = resposta


class ExecucaoInterrompida(RuntimeError):
    pass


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


def _texto_resposta(resp: requests.Response, limite: int = 1500) -> str:
    try:
        texto = json.dumps(resp.json(), ensure_ascii=False)
    except Exception:
        texto = (resp.text or "").strip()
    return texto[:limite]


def _normalizar_chave(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or "").strip())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    texto = re.sub(r"[^A-Za-z0-9]+", "_", texto).strip("_")
    return texto.upper()


def _normalizar_texto_comparacao(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or "").strip())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", texto).strip().upper()


def _valor_vazio(valor: Any) -> bool:
    if valor is None:
        return True
    try:
        if pd.isna(valor):
            return True
    except Exception:
        pass
    return str(valor).strip().lower() in {"", "nan", "nat", "none"}


def _texto_excel(valor: Any) -> str:
    if _valor_vazio(valor):
        return ""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    texto = str(valor).strip()
    if re.fullmatch(r"\d+\.0+", texto):
        return texto.split(".", 1)[0]
    return texto


def normalizar_documento(valor: Any) -> str:
    if _valor_vazio(valor):
        return ""

    if isinstance(valor, float):
        if math.isnan(valor):
            return ""
        valor = int(valor)

    texto = str(valor).strip()
    if re.fullmatch(r"\d+\.0+", texto):
        texto = texto.split(".", 1)[0]
    elif re.fullmatch(r"\d+(\.\d+)?[eE][+-]?\d+", texto):
        try:
            texto = str(int(Decimal(texto)))
        except (InvalidOperation, ValueError):
            pass

    digitos = re.sub(r"\D", "", texto)
    if len(digitos) in (9, 10):
        digitos = digitos.zfill(11)
    elif len(digitos) in (12, 13):
        digitos = digitos.zfill(14)
    return digitos


def _parse_data(valor: Any, nome_campo: str) -> Optional[pd.Timestamp]:
    if _valor_vazio(valor):
        return None
    data = pd.to_datetime(valor, dayfirst=True, errors="coerce")
    if pd.isna(data):
        raise ValueError(f"{nome_campo}: data inválida ({valor}).")
    return pd.Timestamp(data).normalize()


def _avaliar_defesa_registro(registro: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    """
    Identifica corretamente se há defesa apresentada no registro.

    Importante:
    ao transformar a lista de registros em DataFrame, o pandas converte valores
    None de colunas de data em pd.NaT quando pelo menos uma linha possui data.
    Portanto, verificações como ``valor is not None`` não são suficientes,
    porque ``pd.NaT is not None`` resulta em True.

    Retorna:
      - bool indicando se existe defesa;
      - dicionário com as três datas normalizadas/brutas do registro.

    Regras:
      - nenhuma das três datas preenchida -> sem defesa;
      - uma ou duas datas preenchidas -> erro de validação;
      - as três datas preenchidas -> defesa apresentada.
    """
    datas = {
        "DEFESA_PROTOCOLO": registro.get("_DEFESA_PROTOCOLO"),
        "DEFESA_JULGAMENTO": registro.get("_DEFESA_JULGAMENTO"),
        "DEFESA_CIENCIA": registro.get("_DEFESA_CIENCIA"),
    }

    preenchidas = {
        campo: not _valor_vazio(valor)
        for campo, valor in datas.items()
    }

    quantidade = sum(1 for preenchida in preenchidas.values() if preenchida)

    if quantidade == 0:
        # Força None para impedir que pd.NaT chegue ao payload.
        return False, {campo: None for campo in datas}

    if quantidade != 3:
        faltantes = [
            campo
            for campo, preenchida in preenchidas.items()
            if not preenchida
        ]
        raise ValueError(
            "Quando houver defesa apresentada, as três datas devem ser fornecidas: "
            "DEFESA_PROTOCOLO, DEFESA_JULGAMENTO e DEFESA_CIENCIA. "
            "Campos ausentes: " + ", ".join(faltantes)
        )

    return True, datas


def _resolver_notificacao_inicial_para_defesa(
    registro: Dict[str, Any],
    defesa_preenchida: bool,
    datas_defesa: Dict[str, Any],
) -> Tuple[Optional[pd.Timestamp], bool]:
    """Resolve a data de notificação inicial efetivamente enviada ao Sapiens.

    Regra de segurança:
      - sem defesa: mantém NOTIFICACAO;
      - com defesa e DEFESA_PROTOCOLO anterior à NOTIFICACAO:
        envia DEFESA_PROTOCOLO também como notificação inicial;
      - nos demais casos: mantém NOTIFICACAO.

    O ajuste garante que a data de apresentação da defesa seja igual ou
    posterior à data de notificação inicial, prevenindo o retorno HTTP 422.
    """
    notificacao = registro.get("_NOTIFICACAO")
    if not defesa_preenchida:
        return notificacao, False

    protocolo = datas_defesa.get("DEFESA_PROTOCOLO")
    if _valor_vazio(protocolo) or _valor_vazio(notificacao):
        return notificacao, False

    protocolo_data = pd.Timestamp(pd.to_datetime(protocolo, dayfirst=True)).normalize()
    notificacao_data = pd.Timestamp(pd.to_datetime(notificacao, dayfirst=True)).normalize()

    if protocolo_data < notificacao_data:
        return protocolo_data, True

    return notificacao_data, False


def _data_iso(valor: Any) -> Optional[str]:
    if valor is None or _valor_vazio(valor):
        return None
    data = pd.to_datetime(valor, dayfirst=True, errors="coerce")
    if pd.isna(data):
        return None
    return pd.Timestamp(data).strftime("%Y-%m-%dT00:00:00")


def _data_br(valor: Any) -> str:
    if valor is None or _valor_vazio(valor):
        return ""
    data = pd.to_datetime(valor, dayfirst=True, errors="coerce")
    if pd.isna(data):
        return ""
    return pd.Timestamp(data).strftime("%d/%m/%Y")


def _parse_valor_monetario(valor: Any) -> float:
    if _valor_vazio(valor):
        raise ValueError("VALOR: campo obrigatório vazio.")

    if isinstance(valor, (int, float, Decimal)) and not isinstance(valor, bool):
        numero = float(valor)
    else:
        texto = str(valor).strip().replace("R$", "").replace(" ", "")
        if "," in texto:
            texto = texto.replace(".", "").replace(",", ".")
        numero = float(texto)

    if not math.isfinite(numero) or numero <= 0:
        raise ValueError("VALOR: deve ser numérico e maior que zero.")
    return round(numero, 2)


def _validar_nup(valor: Any) -> str:
    texto = _texto_excel(valor)
    if not texto:
        raise ValueError("NUP: campo obrigatório vazio.")
    if not re.fullmatch(r"\d{5}\.\d{6}/\d{4}-\d{2}", texto):
        raise ValueError(
            f"NUP: formato inválido ({texto}). Use 00000.000000/0000-00."
        )
    return texto


def _validar_auto(valor: Any, nome_campo: str = "NUMERO1") -> str:
    texto = _texto_excel(valor).upper()
    if not re.fullmatch(r"[A-Z][0-9]{9}", texto):
        raise ValueError(
            f"{nome_campo}: auto inválido ({texto or 'vazio'}). Use letra + 9 dígitos."
        )
    return texto


def _especie_codigo(valor: Any) -> int:
    chave = _normalizar_texto_comparacao(valor)
    return ESPECIES_CREDITO.get(chave, 1)


def _fundamento_legal(valor: Any) -> str:
    chave = _normalizar_texto_comparacao(valor)
    return FUNDAMENTOS_LEGAIS.get(chave, "LEI N. 9.503/1997")


def _formatar_tempo(segundos: Optional[float]) -> str:
    if segundos is None or segundos < 0 or not math.isfinite(segundos):
        return "Calculando..."
    segundos = int(segundos)
    horas, resto = divmod(segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    return f"{horas:02d}:{minutos:02d}:{segundos:02d}"


def _esperar_com_parada(stop_event: Optional[threading.Event], segundos: float) -> None:
    if segundos <= 0:
        return
    if stop_event:
        if stop_event.wait(segundos):
            raise ExecucaoInterrompida("Execução interrompida pelo usuário.")
    else:
        time.sleep(segundos)


# ==========================================================
# LEITURA E VALIDAÇÃO DA PLANILHA
# ==========================================================
def ler_e_validar_planilha_divida(caminho_arquivo: str) -> Dict[str, pd.DataFrame]:
    if not caminho_arquivo:
        raise FileNotFoundError("Selecione uma planilha para continuar.")

    df_original = pd.read_excel(caminho_arquivo, dtype=object)
    if df_original.empty:
        raise ValueError("A planilha selecionada está vazia.")

    mapa = {_normalizar_chave(coluna): coluna for coluna in df_original.columns}
    ausentes = [col for col in COLUNAS_OBRIGATORIAS if col not in mapa]
    if ausentes:
        raise ValueError(
            "A planilha não contém todas as colunas obrigatórias. Ausentes: "
            + ", ".join(ausentes)
        )

    # Lê exatamente o molde oficial, independentemente da ordem física das
    # colunas no arquivo selecionado. A exportação volta a usar a ordem oficial.
    df = df_original[[mapa[coluna] for coluna in COLUNAS_MOLDE_DIVIDA]].copy()
    df.columns = COLUNAS_MOLDE_DIVIDA

    registros_validos: List[Dict[str, Any]] = []
    registros_invalidos: List[Dict[str, Any]] = []
    chaves_encontradas: Dict[Tuple[str, str, str, str], int] = {}

    for posicao, (_, row) in enumerate(df.iterrows(), start=1):
        linha_excel = posicao + 1
        if all(_valor_vazio(row.get(coluna)) for coluna in COLUNAS_OBRIGATORIAS):
            continue

        original = {coluna: row.get(coluna, "") for coluna in df.columns}
        erros: List[str] = []
        normalizado: Dict[str, Any] = dict(original)
        normalizado["LinhaExcel"] = linha_excel
        normalizado["Ordem"] = posicao

        try:
            normalizado["NUP"] = _validar_nup(row.get("NUP"))
        except Exception as ex:
            erros.append(str(ex))

        try:
            documento = normalizar_documento(row.get("DEVEDOR"))
            if len(documento) not in (11, 14):
                raise ValueError(
                    "DEVEDOR: informe CPF com 11 ou CNPJ com 14 dígitos."
                )
            normalizado["DEVEDOR_NORMALIZADO"] = documento
        except Exception as ex:
            erros.append(str(ex))
            normalizado["DEVEDOR_NORMALIZADO"] = normalizar_documento(row.get("DEVEDOR"))

        try:
            normalizado["NUMERO1"] = _validar_auto(row.get("NUMERO1"), "NUMERO1")
        except Exception as ex:
            erros.append(str(ex))

        try:
            normalizado["NUMERO2"] = _validar_auto(row.get("NUMERO2"), "NUMERO2")
        except Exception as ex:
            erros.append(str(ex))

        try:
            normalizado["VALOR_NUMERICO"] = _parse_valor_monetario(row.get("VALOR"))
        except Exception as ex:
            erros.append(str(ex))
            normalizado["VALOR_NUMERICO"] = None

        datas: Dict[str, Optional[pd.Timestamp]] = {}
        for coluna in [
            "VENCIMENTO",
            "MORA",
            "SELIC",
            "INFRACAO",
            "NOTIFICACAO",
            "CONSTITUICAO",
            "DECURSO",
            "POSTAGEM_NA",
            "POSTAGEM_NP",
            "DEFESA_PROTOCOLO",
            "DEFESA_JULGAMENTO",
            "DEFESA_CIENCIA",
        ]:
            try:
                datas[coluna] = _parse_data(row.get(coluna), coluna)
            except Exception as ex:
                erros.append(str(ex))
                datas[coluna] = None

        # Datas essenciais.
        for coluna in [
            "VENCIMENTO",
            "MORA",
            "SELIC",
            "INFRACAO",
            "NOTIFICACAO",
            "CONSTITUICAO",
            "DECURSO",
        ]:
            if datas.get(coluna) is None:
                erros.append(f"{coluna}: campo obrigatório vazio.")

        if all(datas.get(c) is not None for c in ["VENCIMENTO", "MORA", "SELIC"]):
            if not (datas["VENCIMENTO"] <= datas["MORA"] <= datas["SELIC"]):
                erros.append(
                    "Datas de cálculo inválidas: VENCIMENTO deve ser menor ou igual a MORA, "
                    "que deve ser menor ou igual a SELIC."
                )

        if all(datas.get(c) is not None for c in ["NOTIFICACAO", "DECURSO", "CONSTITUICAO"]):
            if not (
                datas["NOTIFICACAO"]
                <= datas["DECURSO"]
                <= datas["CONSTITUICAO"]
            ):
                erros.append(
                    "Datas administrativas inválidas: NOTIFICACAO deve ser menor ou igual "
                    "a DECURSO, que deve ser menor ou igual a CONSTITUICAO."
                )

        defesa_preenchida = any(
            not _valor_vazio(datas.get(c))
            for c in ["DEFESA_PROTOCOLO", "DEFESA_JULGAMENTO", "DEFESA_CIENCIA"]
        )
        if defesa_preenchida:
            faltantes_defesa = [
                c
                for c in ["DEFESA_PROTOCOLO", "DEFESA_JULGAMENTO", "DEFESA_CIENCIA"]
                if _valor_vazio(datas.get(c))
            ]
            if faltantes_defesa:
                erros.append(
                    "Quando houver defesa, preencha as três datas: "
                    "DEFESA_PROTOCOLO, DEFESA_JULGAMENTO e DEFESA_CIENCIA."
                )
            elif not (
                datas["DEFESA_PROTOCOLO"]
                <= datas["DEFESA_JULGAMENTO"]
                <= datas["DEFESA_CIENCIA"]
            ):
                erros.append(
                    "Datas de defesa inválidas: PROTOCOLO deve ser menor ou igual a JULGAMENTO, "
                    "que deve ser menor ou igual a CIENCIA."
                )

        for coluna, data in datas.items():
            normalizado[f"_{coluna}"] = data

        normalizado["_ESPECIE_CODIGO"] = _especie_codigo(row.get("COMPLEMENTO1"))
        normalizado["_FUNDAMENTO_LEGAL"] = _fundamento_legal(row.get("COMPLEMENTO1"))

        chave_duplicidade = (
            str(normalizado.get("NUP") or ""),
            str(normalizado.get("NUMERO1") or ""),
            str(normalizado.get("NUMERO2") or ""),
            str(normalizado.get("DEVEDOR_NORMALIZADO") or ""),
        )
        if all(chave_duplicidade):
            primeira_linha = chaves_encontradas.get(chave_duplicidade)
            if primeira_linha:
                erros.append(
                    "Registro duplicado na planilha. Mesma combinação NUP/NUMERO1/NUMERO2/DEVEDOR "
                    f"da linha {primeira_linha}."
                )
            else:
                chaves_encontradas[chave_duplicidade] = linha_excel

        if erros:
            invalido = dict(original)
            invalido["LinhaExcel"] = linha_excel
            invalido["Ordem"] = posicao
            invalido["ErrosValidacao"] = " | ".join(dict.fromkeys(erros))
            invalido["DEVEDOR_NORMALIZADO"] = normalizado.get("DEVEDOR_NORMALIZADO", "")
            registros_invalidos.append(invalido)
        else:
            registros_validos.append(normalizado)

    if not registros_validos and not registros_invalidos:
        raise ValueError("A planilha não possui registros preenchidos.")

    return {
        "originais": df.reset_index(drop=True),
        "validos": pd.DataFrame(registros_validos),
        "invalidos": pd.DataFrame(registros_invalidos),
    }


# ==========================================================
# CLIENTE HTTP COM TOKEN DINÂMICO E RETENTATIVAS
# ==========================================================
class ClienteSapiensDivida:
    def __init__(
        self,
        token: str,
        stop_event: Optional[threading.Event] = None,
        log: LogFn = None,
    ) -> None:
        if not token:
            raise ValueError("Token do Super Sapiens não informado.")
        self.token = token
        self.stop_event = stop_event
        self.log = log
        self.session = requests.Session()
        self._ultima_request = 0.0

    def fechar(self) -> None:
        try:
            self.session.close()
        except Exception:
            pass

    def _headers(self) -> Dict[str, str]:
        token_arquivo = carregar_token_de_arquivo()
        if token_arquivo:
            self.token = token_arquivo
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
            "Content-Type": "application/json",
        }

    def _verificar_parada(self) -> None:
        if self.stop_event and self.stop_event.is_set():
            raise ExecucaoInterrompida("Execução interrompida pelo usuário.")

    def _respeitar_intervalo(self) -> None:
        restante = PAUSA_ENTRE_CADASTROS - (time.monotonic() - self._ultima_request)
        if restante > 0:
            _esperar_com_parada(self.stop_event, restante)

    @staticmethod
    def _parece_bloqueio_temporario(resp: requests.Response) -> bool:
        if resp.status_code in (423, 429, 502, 503, 504):
            return True
        if resp.status_code != 400:
            return False
        texto = _texto_resposta(resp).lower()
        indicadores = (
            "bloque",
            "tempor",
            "muitas requisi",
            "too many",
            "rate limit",
            "aguarde",
            "limite de requisi",
        )
        return any(indicador in texto for indicador in indicadores)

    def _renovar_token(self) -> bool:
        novo_token = renovar_token_agora(
            token_atual=self.token,
            log=self.log,
            fallback_login=False,
        )
        if not novo_token:
            novo_token = obter_token_para_request(
                token_atual=self.token,
                forcar_refresh=True,
                fallback_login=False,
                log=self.log,
            )
        if novo_token:
            self.token = novo_token
            return True
        return False

    def request(
        self,
        metodo: str,
        url: str,
        *,
        descricao: str,
        timeout: int,
        **kwargs: Any,
    ) -> requests.Response:
        ultima_resposta: Optional[requests.Response] = None
        ultimo_erro: Optional[Exception] = None

        for tentativa in range(1, MAX_TENTATIVAS + 1):
            self._verificar_parada()
            self._respeitar_intervalo()

            kwargs_atual = dict(kwargs)
            kwargs_atual["headers"] = self._headers()
            kwargs_atual["timeout"] = timeout

            try:
                resp = self.session.request(metodo, url, **kwargs_atual)
                self._ultima_request = time.monotonic()
                ultima_resposta = resp
            except ExecucaoInterrompida:
                raise
            except Exception as ex:
                ultimo_erro = ex
                if tentativa >= MAX_TENTATIVAS:
                    break
                espera = min(3 * tentativa, 10)
                _log(
                    self.log,
                    f"⚠️ Falha de conexão em {descricao}. Nova tentativa em {espera}s: {ex}",
                )
                _esperar_com_parada(self.stop_event, espera)
                continue

            if resp.status_code in (200, 201):
                return resp

            if resp.status_code in (401, 403):
                if tentativa < MAX_TENTATIVAS and self._renovar_token():
                    _log(
                        self.log,
                        f"🔐 Token renovado após HTTP {resp.status_code} em {descricao}.",
                    )
                    continue

            if self._parece_bloqueio_temporario(resp) and tentativa < MAX_TENTATIVAS:
                retry_after = resp.headers.get("Retry-After")
                try:
                    espera = int(retry_after) if retry_after else PAUSA_BLOQUEIO_PADRAO * tentativa
                except Exception:
                    espera = PAUSA_BLOQUEIO_PADRAO * tentativa
                espera = min(max(espera, 2), 60)
                _log(
                    self.log,
                    f"⏸️ Bloqueio temporário HTTP {resp.status_code} em {descricao}. "
                    f"Nova tentativa em {espera}s.",
                )
                self._renovar_token()
                _esperar_com_parada(self.stop_event, espera)
                continue

            raise ErroRequisicaoSapiens(
                f"{descricao} falhou com HTTP {resp.status_code}.",
                status_code=resp.status_code,
                resposta=_texto_resposta(resp),
            )

        if ultima_resposta is not None:
            raise ErroRequisicaoSapiens(
                f"{descricao} falhou após {MAX_TENTATIVAS} tentativas.",
                status_code=ultima_resposta.status_code,
                resposta=_texto_resposta(ultima_resposta),
            )
        raise ErroRequisicaoSapiens(
            f"{descricao} falhou após {MAX_TENTATIVAS} tentativas: {ultimo_erro}",
            resposta=str(ultimo_erro or ""),
        )

    def consultar_pessoa(self, documento: str) -> Dict[str, Any]:
        documento = normalizar_documento(documento)
        if len(documento) not in (11, 14):
            raise ValueError("Documento do devedor inválido.")

        consultas = [
            {
                "where": {"andX": [{"numeroDocumentoPrincipal": f"eq:{documento}"}]},
                "limit": 10,
                "descricao": "consulta exata da pessoa",
            },
            {
                "where": {"andX": [{"numeroDocumentoPrincipal": f"like:%{documento}%"}]},
                "limit": 20,
                "descricao": "consulta alternativa da pessoa",
            },
        ]

        documentos_retornados: List[str] = []
        for consulta in consultas:
            params = {
                "where": json.dumps(consulta["where"], ensure_ascii=False, separators=(",", ":")),
                "limit": str(consulta["limit"]),
                "offset": "0",
                "order": json.dumps({}, separators=(",", ":")),
                "populate": json.dumps(["populateAll"], separators=(",", ":")),
                "context": json.dumps({}, separators=(",", ":")),
            }
            resp = self.request(
                "GET",
                URL_PESSOA_SEARCH,
                descricao=consulta["descricao"],
                timeout=TIMEOUT_CONSULTA,
                params=params,
            )
            dados = resp.json() if resp.content else {}
            entidades = dados.get("entities") or []

            for entidade in entidades:
                if not isinstance(entidade, dict):
                    continue
                doc_retorno = normalizar_documento(
                    entidade.get("numeroDocumentoPrincipal")
                    or entidade.get("documento")
                    or entidade.get("cpf")
                    or entidade.get("cnpj")
                )
                if doc_retorno:
                    documentos_retornados.append(
                        f"id={entidade.get('id')} doc={doc_retorno}"
                    )
                if entidade.get("id") and doc_retorno == documento:
                    return entidade

            if entidades:
                break

        detalhe = ", ".join(documentos_retornados[:10]) or "sem documentos retornados"
        raise ErroRequisicaoSapiens(
            "Pessoa não encontrada com correspondência exata do CPF/CNPJ. "
            f"Documento da planilha: {documento}. Retornos: {detalhe}."
        )

    def criar_credito(self, registro: Dict[str, Any], pessoa_id: int) -> Dict[str, Any]:
        # Não usar ``is not None`` aqui. Em DataFrames com mistura de linhas
        # com e sem defesa, o pandas converte os vazios em pd.NaT, que não é
        # None e fazia o sistema enviar defesaApresentada=True indevidamente.
        defesa_preenchida, datas_defesa = _avaliar_defesa_registro(registro)
        notificacao_inicial_envio, notificacao_ajustada = (
            _resolver_notificacao_inicial_para_defesa(
                registro,
                defesa_preenchida,
                datas_defesa,
            )
        )

        if notificacao_ajustada:
            _log(
                self.log,
                "ℹ️ Ajuste preventivo de defesa: a Notificação Inicial enviada ao "
                f"Sapiens foi alterada de {_data_br(registro.get('_NOTIFICACAO'))} "
                f"para {_data_br(notificacao_inicial_envio)}, pois o protocolo da "
                "defesa é anterior à notificação original.",
            )

        descricao = str(registro.get("COMPLEMENTO2") or "").strip()
        for campo, rotulo in [
            ("POSTAGEM_NA", "DATA POSTAGEM NA"),
            ("POSTAGEM_NP", "DATA POSTAGEM NP"),
        ]:
            data_formatada = _data_br(registro.get(f"_{campo}"))
            if data_formatada:
                descricao = (
                    f"{descricao} " if descricao else ""
                ) + f"{rotulo}: {data_formatada}"

        payload = {
            "numeroCredito": None,
            "numeroNUP": registro.get("NUP") or None,
            "dataInscricaoDivida": None,
            "valorInscricaoDivida": None,
            "numeroInscricaoDivida": None,
            "numInscricaoLivroEletronico": None,
            "numeroCreditoSistemaOriginario": registro.get("NUMERO1"),
            "dataInicioCompetencia": None,
            "dataFimCompetencia": None,
            "valorOriginario": float(registro.get("VALOR_NUMERICO")),
            "dataVencimento": _data_iso(registro.get("_VENCIMENTO")),
            "valorCorrecaoMonetariaPrincipalAteUniformizacaoSelic": None,
            "dataInicioCorrecaoMonetaria": None,
            "dataInicioJurosMora": None,
            "valorJurosMoraAteUniformizacaoSelic": None,
            "valorMultaOficio": None,
            "percentualPrefixadoEncargosLegais": None,
            "saldoAtualizado": None,
            "dataValidadeAtualizacao": None,
            "dataAtualizacao": None,
            "dataInicioMultaMora": _data_iso(registro.get("_MORA")),
            "dataInicioSelic": _data_iso(registro.get("_SELIC")),
            "descricaoComplementoFundamentoLegal": descricao,
            "creditoPosteriorUniformizacaoSelic": True,
            "defesaApresentada": bool(defesa_preenchida),
            "dataConstituicaoDefinitiva": _data_iso(registro.get("_CONSTITUICAO")),
            "dataNotificacaoInicial": _data_iso(notificacao_inicial_envio),
            "dataDecursoPrazoDefesa": (
                None if defesa_preenchida else _data_iso(registro.get("_DECURSO"))
            ),
            "dataDefesaApresentada": (
                _data_iso(datas_defesa["DEFESA_PROTOCOLO"]) if defesa_preenchida else None
            ),
            "dataCienciaDecisaoAdministrativa": (
                _data_iso(datas_defesa["DEFESA_CIENCIA"]) if defesa_preenchida else None
            ),
            "dataDecisaoAdministrativa": (
                _data_iso(datas_defesa["DEFESA_JULGAMENTO"]) if defesa_preenchida else None
            ),
            "postIt": str(registro.get("ETIQUETA") or "").strip(),
            "dataDocumentoOrigem": _data_iso(registro.get("_INFRACAO")),
            "numeroDocumentoOrigem": registro.get("NUMERO2"),
            "modalidadeDocumentoOrigem": MODALIDADE_DOCUMENTO_ORIGEM_ID,
            "especieCredito": int(registro.get("_ESPECIE_CODIGO") or 1),
            "credor": CREDOR_ID_PADRAO,
            "regional": REGIONAL_ID_PADRAO,
            "unidadeResponsavel": UNIDADE_RESPONSAVEL_ID_PADRAO,
            "loteAtual": None,
            "devedorPrincipal": int(pessoa_id),
            "creditoEspelho": None,
            "cadastroWebservice": None,
            "creditoAmostra": None,
            "prescreveEm": None,
            "parcelasXML": None,
            "plainPassword": None,
            "porCompetenciaTerritorial": None,
            "relacaoParcelas": None,
            "inscritoAnteriormente": None,
            "ajuizadoAnteriormente": None,
            "protestadoAnteriormente": None,
            "apenasAmostra": None,
            "complementoFundamentoLegal": registro.get("_FUNDAMENTO_LEGAL"),
        }

        params = {
            "populate": json.dumps(["populateAll"], separators=(",", ":")),
            "context": json.dumps({}, separators=(",", ":")),
        }
        resp = self.request(
            "POST",
            URL_CREDITO,
            descricao=f"cadastro do crédito {registro.get('NUMERO1')}",
            timeout=TIMEOUT_CADASTRO,
            params=params,
            json=payload,
        )

        if not resp.content or not (resp.text or "").strip():
            return {"id": None, "numeroCredito": None, "payload": payload}

        try:
            dados = resp.json()
        except Exception:
            dados = {}

        if not isinstance(dados, dict):
            dados = {}
        dados["payload"] = payload
        dados["notificacaoInicialOriginal"] = _data_br(registro.get("_NOTIFICACAO"))
        dados["notificacaoInicialEnviada"] = _data_br(notificacao_inicial_envio)
        dados["ajusteNotificacaoPorDefesa"] = bool(notificacao_ajustada)
        return dados


# ==========================================================
# EXECUÇÃO DO CADASTRO
# ==========================================================
def _registro_log_base(registro: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "LinhaExcel": registro.get("LinhaExcel", ""),
        "Ordem": registro.get("Ordem", ""),
        "NUP": registro.get("NUP", ""),
        "Devedor": registro.get("DEVEDOR", ""),
        "DevedorNormalizado": registro.get("DEVEDOR_NORMALIZADO", ""),
        "NumeroAuto": registro.get("NUMERO2", registro.get("NUMERO1", "")),
        "Numero1": registro.get("NUMERO1", ""),
        "Numero2": registro.get("NUMERO2", ""),
        "ValorOriginario": registro.get("VALOR_NUMERICO", registro.get("VALOR", "")),
        "DefesaApresentada": any(
            not _valor_vazio(registro.get(f"_{campo}"))
            for campo in ["DEFESA_PROTOCOLO", "DEFESA_JULGAMENTO", "DEFESA_CIENCIA"]
        ),
        "DefesaProtocolo": _data_br(registro.get("_DEFESA_PROTOCOLO")),
        "DefesaJulgamento": _data_br(registro.get("_DEFESA_JULGAMENTO")),
        "DefesaCiencia": _data_br(registro.get("_DEFESA_CIENCIA")),
        "NotificacaoInicialOriginal": _data_br(registro.get("_NOTIFICACAO")),
        "NotificacaoInicialEnviada": "",
        "AjusteNotificacaoPorDefesa": "",
        "PessoaID": "",
        "CreditoID": "",
        "NumeroCredito": "",
        "StatusLancamentoTarefa": "",
        "MensagemLancamentoTarefa": "",
        "FaseID": "",
        "FaseUUID": "",
        "Status": "",
        "Etapa": "",
        "Mensagem": "",
        "HTTPStatus": "",
        "RespostaResumo": "",
        "DuracaoSegundos": "",
    }


def executar_cadastro_divida(
    df_validos: pd.DataFrame,
    df_invalidos: Optional[pd.DataFrame],
    token: str,
    stop_event: Optional[threading.Event] = None,
    log: LogFn = None,
    progresso: ProgressFn = None,
    executar_varredura_automatica: bool = True,
    incluir_enderecos_varredura: bool = False,
    executar_lancamento_automatico: bool = False,
    confirmacao_dia_atipico_lancamento: bool = False,
) -> Dict[str, Any]:
    stop_event = stop_event or threading.Event()
    inicio_execucao = time.monotonic()
    duracoes = deque(maxlen=JANELA_MEDIA_DURACAO)

    validos = df_validos.copy() if df_validos is not None else pd.DataFrame()
    invalidos = df_invalidos.copy() if df_invalidos is not None else pd.DataFrame()

    total_validos = len(validos)
    total_invalidos = len(invalidos)
    total_geral = total_validos + total_invalidos

    logs: List[Dict[str, Any]] = []
    sucessos: List[Dict[str, Any]] = []
    erros: List[Dict[str, Any]] = []
    nao_processados: List[Dict[str, Any]] = []

    varredura_logs_frames: List[pd.DataFrame] = []
    varredura_ids_frames: List[pd.DataFrame] = []
    varredura_capas_frames: List[pd.DataFrame] = []
    varredura_juntadas_frames: List[pd.DataFrame] = []
    varredura_enderecos_frames: List[pd.DataFrame] = []
    varredura_processos_frames: List[pd.DataFrame] = []
    varreduras_sucesso = 0
    varreduras_erro = 0

    lancamento_logs_frames: List[pd.DataFrame] = []
    lancamento_sucessos_frames: List[pd.DataFrame] = []
    lancamento_erros_frames: List[pd.DataFrame] = []
    lancamento_nao_processados_frames: List[pd.DataFrame] = []
    lancamentos_sucesso = 0
    lancamentos_erro = 0

    for _, registro in invalidos.iterrows():
        item = registro.to_dict()
        log_item = _registro_log_base(item)
        log_item.update(
            {
                "Status": STATUS_VALIDACAO,
                "Etapa": "VALIDACAO_PLANILHA",
                "Mensagem": item.get("ErrosValidacao", "Registro inválido."),
            }
        )
        logs.append(log_item)
        erros.append(dict(item, Status=STATUS_VALIDACAO, Mensagem=log_item["Mensagem"]))

    processados_validos = 0
    sucessos_total = 0
    erros_total = total_invalidos
    cliente = ClienteSapiensDivida(token=token, stop_event=stop_event, log=log)

    def emitir(status_atual: str) -> None:
        processados_geral = total_invalidos + processados_validos
        restantes = max(total_geral - processados_geral, 0)
        decorrido = time.monotonic() - inicio_execucao
        media = sum(duracoes) / len(duracoes) if duracoes else None
        eta_segundos = media * restantes if media is not None else None
        previsao = (
            (datetime.now() + timedelta(seconds=eta_segundos)).strftime("%d/%m/%Y %H:%M:%S")
            if eta_segundos is not None
            else "Calculando..."
        )
        percentual = (processados_geral / total_geral * 100) if total_geral else 100.0
        _emitir_progresso(
            progresso,
            {
                "total": total_geral,
                "validos": total_validos,
                "invalidos": total_invalidos,
                "processados": processados_geral,
                "processados_validos": processados_validos,
                "restantes": restantes,
                "sucessos": sucessos_total,
                "erros": erros_total,
                "varreduras_sucesso": varreduras_sucesso,
                "varreduras_erro": varreduras_erro,
                "lancamentos_sucesso": lancamentos_sucesso,
                "lancamentos_erro": lancamentos_erro,
                "percentual": percentual,
                "tempo_decorrido": _formatar_tempo(decorrido),
                "tempo_restante": _formatar_tempo(eta_segundos),
                "previsao_termino": previsao,
                "velocidade_media": (
                    f"{60 / media:.2f} cadastro(s)/min" if media and media > 0 else "Calculando..."
                ),
                "status": status_atual,
                "interrompido": stop_event.is_set(),
            },
        )

    emitir("Preparando cadastro no Sapiens Dívida...")

    try:
        for indice, (_, serie) in enumerate(validos.iterrows()):
            registro = serie.to_dict()
            if stop_event.is_set():
                break

            inicio_item = time.monotonic()
            nup = registro.get("NUP") or "Sem NUP"
            numero1 = registro.get("NUMERO1") or "Sem NUMERO1"
            numero2 = registro.get("NUMERO2") or "Sem NUMERO2"
            auto = numero2
            documento = registro.get("DEVEDOR_NORMALIZADO") or registro.get("DEVEDOR")
            log_item = _registro_log_base(registro)

            try:
                emitir(f"Consultando devedor {documento} — {auto}...")
                pessoa = cliente.consultar_pessoa(str(documento))
                pessoa_id = pessoa.get("id")
                if not pessoa_id:
                    raise ErroRequisicaoSapiens("Pessoa retornada sem identificador.")

                emitir(f"Cadastrando crédito {numero1} / documento {numero2} no Sapiens Dívida...")
                resposta = cliente.criar_credito(registro, int(pessoa_id))
                notificacao_enviada = resposta.get("notificacaoInicialEnviada", "")
                ajuste_notificacao = bool(resposta.get("ajusteNotificacaoPorDefesa"))
                log_item.update(
                    {
                        "NotificacaoInicialOriginal": resposta.get(
                            "notificacaoInicialOriginal",
                            _data_br(registro.get("_NOTIFICACAO")),
                        ),
                        "NotificacaoInicialEnviada": notificacao_enviada,
                        "AjusteNotificacaoPorDefesa": "SIM" if ajuste_notificacao else "NÃO",
                    }
                )
                duracao_item = time.monotonic() - inicio_item
                duracoes.append(duracao_item)

                credito_id = resposta.get("id")
                numero_credito = resposta.get("numeroCredito")
                log_item.update(
                    {
                        "PessoaID": pessoa_id,
                        "CreditoID": credito_id or "",
                        "NumeroCredito": str(numero_credito or ""),
                        "Status": STATUS_SUCESSO,
                        "Etapa": "CADASTRO_CREDITO",
                        "Mensagem": "Crédito criado com sucesso.",
                        "HTTPStatus": 201,
                        "RespostaResumo": json.dumps(
                            {
                                "id": credito_id,
                                "numeroCredito": numero_credito,
                            },
                            ensure_ascii=False,
                        ),
                        "DuracaoSegundos": round(duracao_item, 3),
                    }
                )
                sucesso = dict(registro)
                sucesso.update(
                    {
                        "PessoaID": pessoa_id,
                        "CreditoID": credito_id,
                        "NumeroCredito": str(numero_credito or ""),
                        "Status": STATUS_SUCESSO,
                        "Mensagem": "Crédito criado com sucesso.",
                        "DataHoraCadastro": log_item["DataHora"],
                        "NotificacaoInicialOriginal": log_item["NotificacaoInicialOriginal"],
                        "NotificacaoInicialEnviada": log_item["NotificacaoInicialEnviada"],
                        "AjusteNotificacaoPorDefesa": log_item["AjusteNotificacaoPorDefesa"],
                        "StatusLancamentoTarefa": "NÃO SOLICITADO",
                        "MensagemLancamentoTarefa": "Lançamento automático não solicitado.",
                        "FaseID": "",
                        "FaseUUID": "",
                    }
                )
                sucessos.append(sucesso)
                sucessos_total += 1
                _log(
                    log,
                    f"✅ {nup} | {auto} | crédito {numero_credito or credito_id or 'criado'}.",
                )

                # Lançamento opcional da tarefa/fase 40 usando o CréditoID retornado
                # pelo cadastro. Uma falha nesta etapa não desfaz o crédito criado.
                if executar_lancamento_automatico:
                    emitir(f"Crédito {credito_id} criado. Iniciando lançamento da tarefa...")
                    try:
                        resultado_lancamento = executar_lancamento_tarefas(
                            creditos=[
                                {
                                    "Ordem": registro.get("Ordem", indice + 1),
                                    "LinhaExcel": registro.get("LinhaExcel", ""),
                                    "ID": credito_id,
                                    "CreditoID": credito_id,
                                    "NUP": nup,
                                    "NUMERO1": numero1,
                                    "NUMERO2": numero2,
                                }
                            ],
                            token=cliente.token,
                            stop_event=stop_event,
                            log=log,
                            progresso=lambda dados_lancamento: emitir(
                                str(dados_lancamento.get("status") or "Lançando tarefa...")
                            ),
                            origem_execucao="POS_CADASTRO",
                            confirmacao_dia_atipico=confirmacao_dia_atipico_lancamento,
                        )
                        if resultado_lancamento.get("token_final"):
                            cliente.token = resultado_lancamento["token_final"]

                        for chave, destino in [
                            ("logs", lancamento_logs_frames),
                            ("sucessos", lancamento_sucessos_frames),
                            ("erros", lancamento_erros_frames),
                            ("nao_processados", lancamento_nao_processados_frames),
                        ]:
                            frame = resultado_lancamento.get(chave)
                            if isinstance(frame, pd.DataFrame) and not frame.empty:
                                destino.append(frame.copy())

                        if resultado_lancamento.get("total_sucessos", 0) > 0:
                            lancamentos_sucesso += 1
                            linha_lancamento = resultado_lancamento["sucessos"].iloc[0].to_dict()
                            sucesso["StatusLancamentoTarefa"] = STATUS_SUCESSO
                            sucesso["MensagemLancamentoTarefa"] = "Tarefa lançada com sucesso após o cadastro."
                            sucesso["FaseID"] = linha_lancamento.get("FaseID", "")
                            sucesso["FaseUUID"] = linha_lancamento.get("FaseUUID", "")
                            log_item["StatusLancamentoTarefa"] = STATUS_SUCESSO
                            log_item["MensagemLancamentoTarefa"] = sucesso["MensagemLancamentoTarefa"]
                            log_item["FaseID"] = sucesso["FaseID"]
                            log_item["FaseUUID"] = sucesso["FaseUUID"]
                        else:
                            lancamentos_erro += 1
                            mensagem_lancamento = "O crédito foi criado, mas a tarefa não foi lançada."
                            if isinstance(resultado_lancamento.get("erros"), pd.DataFrame) and not resultado_lancamento["erros"].empty:
                                mensagem_lancamento = str(
                                    resultado_lancamento["erros"].iloc[0].get("Mensagem")
                                    or mensagem_lancamento
                                )
                            sucesso["StatusLancamentoTarefa"] = STATUS_ERRO
                            sucesso["MensagemLancamentoTarefa"] = mensagem_lancamento
                            log_item["StatusLancamentoTarefa"] = STATUS_ERRO
                            log_item["MensagemLancamentoTarefa"] = mensagem_lancamento
                    except Exception as ex_lancamento:
                        lancamentos_erro += 1
                        sucesso["StatusLancamentoTarefa"] = STATUS_ERRO
                        sucesso["MensagemLancamentoTarefa"] = str(ex_lancamento)
                        log_item["StatusLancamentoTarefa"] = STATUS_ERRO
                        log_item["MensagemLancamentoTarefa"] = str(ex_lancamento)
                        _log(
                            log,
                            f"⚠️ Crédito {credito_id} criado, mas o lançamento da tarefa falhou: {ex_lancamento}",
                        )

                # Regra de negócio: todo crédito criado com sucesso dispara imediatamente
                # a varredura do respectivo processo no Sapiens Administrativo.
                if executar_varredura_automatica:
                    emitir(f"Cadastro concluído. Iniciando varredura administrativa de {nup}...")

                    def progresso_varredura(dados_varredura: Dict[str, Any]) -> None:
                        status_varredura = str(
                            dados_varredura.get("status")
                            or f"Varredura administrativa de {nup} em andamento..."
                        )
                        emitir(status_varredura)

                    try:
                        resultado_varredura = executar_varredura_administrativa(
                            nups=[
                                {
                                    "Ordem": registro.get("Ordem", indice + 1),
                                    "LinhaExcel": registro.get("LinhaExcel", ""),
                                    "NUP": nup,
                                }
                            ],
                            token=cliente.token,
                            stop_event=stop_event,
                            log=log,
                            progresso=progresso_varredura,
                            incluir_enderecos=incluir_enderecos_varredura,
                            origem_execucao="POS_CADASTRO",
                        )

                        for chave, destino in [
                            ("logs", varredura_logs_frames),
                            ("ids", varredura_ids_frames),
                            ("capas", varredura_capas_frames),
                            ("juntadas", varredura_juntadas_frames),
                            ("enderecos", varredura_enderecos_frames),
                            ("processos", varredura_processos_frames),
                        ]:
                            frame = resultado_varredura.get(chave)
                            if isinstance(frame, pd.DataFrame) and not frame.empty:
                                destino.append(frame.copy())

                        if resultado_varredura.get("total_sucessos", 0) > 0:
                            varreduras_sucesso += 1
                            sucesso["StatusVarreduraAdministrativa"] = STATUS_SUCESSO
                            sucesso["MensagemVarreduraAdministrativa"] = (
                                "Processo administrativo varrido após o cadastro."
                            )
                        else:
                            varreduras_erro += 1
                            sucesso["StatusVarreduraAdministrativa"] = STATUS_ERRO
                            sucesso["MensagemVarreduraAdministrativa"] = (
                                "O crédito foi criado, mas a varredura administrativa não foi concluída."
                            )
                    except Exception as ex_varredura:
                        # A falha posterior não pode transformar um crédito já criado em erro de cadastro.
                        varreduras_erro += 1
                        sucesso["StatusVarreduraAdministrativa"] = STATUS_ERRO
                        sucesso["MensagemVarreduraAdministrativa"] = str(ex_varredura)
                        _log(
                            log,
                            f"⚠️ Crédito criado, mas a varredura de {nup} falhou: {ex_varredura}",
                        )

            except ExecucaoInterrompida:
                stop_event.set()
                break
            except Exception as ex:
                duracao_item = time.monotonic() - inicio_item
                duracoes.append(duracao_item)
                status_http = getattr(ex, "status_code", "") or ""
                resposta_erro = getattr(ex, "resposta", "") or ""
                mensagem = str(ex)
                log_item.update(
                    {
                        "Status": STATUS_ERRO,
                        "Etapa": "CONSULTA_PESSOA_OU_CADASTRO",
                        "Mensagem": mensagem,
                        "HTTPStatus": status_http,
                        "RespostaResumo": resposta_erro,
                        "DuracaoSegundos": round(duracao_item, 3),
                    }
                )
                erro = dict(registro)
                erro.update(
                    {
                        "Status": STATUS_ERRO,
                        "Mensagem": mensagem,
                        "HTTPStatus": status_http,
                        "RespostaResumo": resposta_erro,
                        "DataHoraErro": log_item["DataHora"],
                    }
                )
                erros.append(erro)
                erros_total += 1
                _log(log, f"❌ {nup} | {auto} | {mensagem}")

            logs.append(log_item)
            processados_validos += 1
            emitir(f"Processado {auto} ({processados_validos}/{total_validos}).")

        if stop_event.is_set():
            restantes_df = validos.iloc[processados_validos:].copy()
            for _, serie in restantes_df.iterrows():
                registro = serie.to_dict()
                item = _registro_log_base(registro)
                item.update(
                    {
                        "Status": STATUS_NAO_PROCESSADO,
                        "Etapa": "INTERRUPCAO_USUARIO",
                        "Mensagem": "Registro não processado porque a execução foi interrompida pelo usuário.",
                    }
                )
                logs.append(item)
                nao_processado = dict(registro)
                nao_processado.update(
                    {
                        "Status": STATUS_NAO_PROCESSADO,
                        "Mensagem": item["Mensagem"],
                    }
                )
                nao_processados.append(nao_processado)

            _log(
                log,
                "🛑 Cadastro interrompido de forma segura. O registro em andamento foi concluído "
                "ou encerrado antes da paralisação.",
            )
            emitir("Execução interrompida pelo usuário.")
        else:
            emitir("Cadastro no Sapiens Dívida finalizado.")

    finally:
        cliente.fechar()

    duracao_total = time.monotonic() - inicio_execucao
    df_logs = pd.DataFrame(logs, columns=COLUNAS_LOG)
    df_sucessos = pd.DataFrame(sucessos)
    df_erros = pd.DataFrame(erros)
    df_nao_processados = pd.DataFrame(nao_processados)

    def concatenar_frames(frames: List[pd.DataFrame]) -> pd.DataFrame:
        frames_validos = [frame for frame in frames if isinstance(frame, pd.DataFrame) and not frame.empty]
        return pd.concat(frames_validos, ignore_index=True, sort=False) if frames_validos else pd.DataFrame()

    return {
        "logs": df_logs,
        "sucessos": df_sucessos,
        "erros": df_erros,
        "nao_processados": df_nao_processados,
        "lancamento_logs": concatenar_frames(lancamento_logs_frames),
        "lancamento_sucessos": concatenar_frames(lancamento_sucessos_frames),
        "lancamento_erros": concatenar_frames(lancamento_erros_frames),
        "lancamento_nao_processados": concatenar_frames(lancamento_nao_processados_frames),
        "total_lancamentos_sucesso": lancamentos_sucesso,
        "total_lancamentos_erro": lancamentos_erro,
        "varredura_logs": concatenar_frames(varredura_logs_frames),
        "varredura_ids": concatenar_frames(varredura_ids_frames),
        "varredura_capas": concatenar_frames(varredura_capas_frames),
        "varredura_juntadas": concatenar_frames(varredura_juntadas_frames),
        "varredura_enderecos": concatenar_frames(varredura_enderecos_frames),
        "varredura_processos": concatenar_frames(varredura_processos_frames),
        "total_varreduras_sucesso": varreduras_sucesso,
        "total_varreduras_erro": varreduras_erro,
        "interrompido": stop_event.is_set(),
        "total": total_geral,
        "total_validos": total_validos,
        "total_invalidos": total_invalidos,
        "total_sucessos": sucessos_total,
        "total_erros": erros_total,
        "total_nao_processados": len(df_nao_processados),
        "duracao_segundos": duracao_total,
        "duracao": _formatar_tempo(duracao_total),
    }
