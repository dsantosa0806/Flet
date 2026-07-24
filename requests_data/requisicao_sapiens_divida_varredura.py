# ==========================================================
# REQUISIÇÕES - SUPER SAPIENS ADMINISTRATIVO
# VARREDURA PÓS-CADASTRO DO SAPIENS DÍVIDA E EXECUÇÃO SOLO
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
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd
import requests

from navegador.login_super_sapiens import (
    carregar_token_de_arquivo,
    obter_token_para_request,
    renovar_token_agora,
)


BACKEND = "https://supersapiensbackend.agu.gov.br"
URL_PROCESSO = f"{BACKEND}/v1/administrativo/processo"
URL_JUNTADA = f"{BACKEND}/v1/administrativo/juntada"
URL_INTERESSADO = f"{BACKEND}/v1/administrativo/interessado"
URL_ENDERECO = f"{BACKEND}/v1/administrativo/endereco"

TIMEOUT_REQUEST = 90
MAX_TENTATIVAS = 5
PAUSA_ENTRE_REQUESTS = 0.25
PAUSA_BLOQUEIO_PADRAO = 15
JANELA_MEDIA_DURACAO = 40
DNIT_PESSOA_ID = 7226

STATUS_SUCESSO = "SUCESSO"
STATUS_ERRO = "ERRO"
STATUS_NAO_ENCONTRADO = "NAO_ENCONTRADO"
STATUS_INTERROMPIDO = "INTERROMPIDO"
STATUS_VALIDACAO = "ERRO_VALIDACAO"

COLUNAS_LOG_VARREDURA = [
    "DataHora",
    "Ordem",
    "LinhaExcel",
    "NUP",
    "NUPLimpo",
    "IDProcesso",
    "Etapa",
    "Status",
    "Mensagem",
    "HTTPStatus",
    "RespostaResumo",
    "DuracaoSegundos",
    "OrigemExecucao",
]

# Ordem oficial da aba consolidada da varredura.
# Mantém exatamente o molde utilizado pelo código original.
COLUNAS_PROCESSOS_VARREDURA = [
    "ID Processo",
    "NUP",
    "NUPFormatado",
    "Genero Processo",
    "Titulo",
    "Outro Numero",
    "Especie Setor",
    "Unidade Sigla",
    "Unidade Nome",
    "Setor Sigla",
    "Interessado1 Nome",
    "Interessado1 ID",
    "Interessado1 Documento",
    "Interessado1 Nascimento",
    "Interessado2 Nome",
    "Interessado2 ID",
    "Interessado2 Documento",
    "Interessado2 Nascimento",
    "Assunto Nome",
    "Status",
    "Valor Econômico",
    "Numeracao Sequencial",
    "Tipo Documento",
    "Qtd Tipo Documento",
    "Volume",
    "Descricao Ativo",
    "Status_Juntada",
    # As 27 colunas históricas terminam em AA. Os quatro campos abaixo
    # são exportados exatamente de AB a AE.
    "Número Devedor1",
    "Polo1",
    "Número Devedor2",
    "Polo2",
]

LogFn = Optional[Callable[[str], None]]
ProgressFn = Optional[Callable[[Dict[str, Any]], None]]


class ErroVarreduraSapiens(RuntimeError):
    def __init__(
        self,
        mensagem: str,
        status_code: Optional[int] = None,
        resposta: str = "",
    ) -> None:
        super().__init__(mensagem)
        self.status_code = status_code
        self.resposta = resposta


class VarreduraInterrompida(RuntimeError):
    pass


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


def _normalizar_chave(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or "").strip())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    return re.sub(r"[^A-Za-z0-9]+", "_", texto).strip("_").upper()


def _valor_vazio(valor: Any) -> bool:
    if valor is None:
        return True
    try:
        if pd.isna(valor):
            return True
    except Exception:
        pass
    return str(valor).strip().lower() in {"", "nan", "nat", "none"}


def limpar_nup(valor: Any) -> str:
    if _valor_vazio(valor):
        return ""
    texto = str(valor).strip()
    if re.fullmatch(r"\d+\.0+", texto):
        texto = texto.split(".", 1)[0]
    return re.sub(r"\D", "", texto)


def formatar_nup(valor: Any) -> str:
    digitos = limpar_nup(valor)
    if len(digitos) != 17:
        raise ValueError(
            f"NUP inválido ({valor}). Informe 17 dígitos ou o formato 00000.000000/0000-00."
        )
    return f"{digitos[:5]}.{digitos[5:11]}/{digitos[11:15]}-{digitos[15:]}"


def _formatar_documento(valor: Any) -> str:
    digitos = re.sub(r"\D", "", str(valor or ""))
    if len(digitos) == 11:
        return f"{digitos[:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:]}"
    if len(digitos) == 14:
        return f"{digitos[:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:]}"
    return str(valor or "").strip()


def _formatar_tempo(segundos: Optional[float]) -> str:
    if segundos is None or segundos < 0 or not math.isfinite(segundos):
        return "Calculando..."
    segundos = int(segundos)
    horas, resto = divmod(segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    return f"{horas:02d}:{minutos:02d}:{segundos:02d}"


def _texto_resposta(resp: requests.Response, limite: int = 1500) -> str:
    try:
        texto = json.dumps(resp.json(), ensure_ascii=False)
    except Exception:
        texto = (resp.text or "").strip()
    return texto[:limite]


def _esperar_com_parada(stop_event: Optional[threading.Event], segundos: float) -> None:
    if segundos <= 0:
        return
    if stop_event:
        if stop_event.wait(segundos):
            raise VarreduraInterrompida("Varredura interrompida pelo usuário.")
    else:
        time.sleep(segundos)


def _parece_bloqueio_temporario(resp: requests.Response) -> bool:
    if resp.status_code in (423, 429, 503):
        return True
    if resp.status_code != 400:
        return False

    texto = _texto_resposta(resp).lower().strip()
    if not texto:
        return True

    indicadores = (
        "bloque",
        "tempor",
        "muitas requisi",
        "too many",
        "rate limit",
        "aguarde",
        "limite",
        "thrott",
    )
    return any(indicador in texto for indicador in indicadores)


def ler_planilha_varredura_solo(caminho_arquivo: str) -> Dict[str, pd.DataFrame]:
    if not caminho_arquivo:
        raise FileNotFoundError("Selecione uma planilha para a varredura.")

    df_original = pd.read_excel(caminho_arquivo, dtype=object)
    if df_original.empty:
        raise ValueError("A planilha selecionada está vazia.")

    mapa = {_normalizar_chave(coluna): coluna for coluna in df_original.columns}
    if "NUP" not in mapa:
        raise ValueError("A planilha da varredura deve conter a coluna NUP.")

    df = df_original[[mapa["NUP"]]].copy()
    df.columns = ["NUP"]

    validos: List[Dict[str, Any]] = []
    invalidos: List[Dict[str, Any]] = []
    encontrados: Dict[str, int] = {}

    for ordem, (_, row) in enumerate(df.iterrows(), start=1):
        linha_excel = ordem + 1
        valor = row.get("NUP")
        if _valor_vazio(valor):
            continue
        try:
            nup = formatar_nup(valor)
            nup_limpo = limpar_nup(nup)
            if nup_limpo in encontrados:
                raise ValueError(
                    f"NUP duplicado. Já informado na linha {encontrados[nup_limpo]}."
                )
            encontrados[nup_limpo] = linha_excel
            validos.append(
                {
                    "Ordem": ordem,
                    "LinhaExcel": linha_excel,
                    "NUP": nup,
                    "NUPLimpo": nup_limpo,
                }
            )
        except Exception as ex:
            invalidos.append(
                {
                    "Ordem": ordem,
                    "LinhaExcel": linha_excel,
                    "NUP": str(valor or "").strip(),
                    "NUPLimpo": limpar_nup(valor),
                    "Status": STATUS_VALIDACAO,
                    "Mensagem": str(ex),
                }
            )

    if not validos and not invalidos:
        raise ValueError("A planilha não possui NUPs preenchidos.")

    return {
        "originais": df_original.reset_index(drop=True),
        "validos": pd.DataFrame(validos),
        "invalidos": pd.DataFrame(invalidos),
    }


class ClienteSapiensAdministrativo:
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
        self.session.close()

    def _verificar_parada(self) -> None:
        if self.stop_event and self.stop_event.is_set():
            raise VarreduraInterrompida("Varredura interrompida pelo usuário.")

    def _respeitar_intervalo(self) -> None:
        restante = PAUSA_ENTRE_REQUESTS - (time.monotonic() - self._ultima_request)
        if restante > 0:
            _esperar_com_parada(self.stop_event, restante)

    def _token_mais_recente(self, forcar_refresh: bool = False) -> str:
        novo = obter_token_para_request(
            token_atual=self.token,
            forcar_refresh=forcar_refresh,
            fallback_login=False,
            log=self.log,
        )
        if novo:
            self.token = novo
        return self.token

    def _headers(self, token: str) -> Dict[str, str]:
        return {
            "Accept": "application/json, text/plain, */*",
            "Authorization": f"Bearer {token}",
            "Origin": "https://supersapiens.agu.gov.br",
            "Referer": "https://supersapiens.agu.gov.br/",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/150.0.0.0 Safari/537.36"
            ),
        }

    def request(
        self,
        metodo: str,
        url: str,
        descricao: str,
        params: Optional[Dict[str, Any]] = None,
        timeout: int = TIMEOUT_REQUEST,
    ) -> requests.Response:
        ultimo_erro: Optional[Exception] = None

        for tentativa in range(1, MAX_TENTATIVAS + 1):
            self._verificar_parada()
            self._respeitar_intervalo()
            token = carregar_token_de_arquivo() or self._token_mais_recente(False)

            try:
                resp = self.session.request(
                    metodo,
                    url,
                    headers=self._headers(token),
                    params=params,
                    timeout=timeout,
                )
                self._ultima_request = time.monotonic()
            except VarreduraInterrompida:
                raise
            except Exception as ex:
                ultimo_erro = ex
                if tentativa >= MAX_TENTATIVAS:
                    break
                espera = min(2 ** (tentativa - 1), 8)
                _log(
                    self.log,
                    f"⚠️ Falha de conexão em {descricao}. Nova tentativa em {espera}s: {ex}",
                )
                _esperar_com_parada(self.stop_event, espera)
                continue

            if resp.status_code in (200, 201):
                self.token = token
                return resp

            if resp.status_code in (401, 403):
                novo_token = renovar_token_agora(
                    token_atual=token,
                    log=self.log,
                    fallback_login=False,
                )
                if novo_token:
                    self.token = novo_token
                    if tentativa < MAX_TENTATIVAS:
                        continue

            if _parece_bloqueio_temporario(resp) and tentativa < MAX_TENTATIVAS:
                retry_after = resp.headers.get("Retry-After")
                try:
                    espera = int(retry_after) if retry_after else PAUSA_BLOQUEIO_PADRAO
                except Exception:
                    espera = PAUSA_BLOQUEIO_PADRAO
                espera = min(max(espera, 1), 200)
                _log(
                    self.log,
                    f"⏸️ Bloqueio temporário HTTP {resp.status_code} em {descricao}. "
                    f"Nova tentativa em {espera}s.",
                )
                renovar_token_agora(token_atual=token, log=self.log, fallback_login=False)
                _esperar_com_parada(self.stop_event, espera)
                continue

            raise ErroVarreduraSapiens(
                f"Falha em {descricao}. HTTP {resp.status_code}.",
                status_code=resp.status_code,
                resposta=_texto_resposta(resp),
            )

        raise ErroVarreduraSapiens(
            f"Falha de conexão em {descricao}: {ultimo_erro or 'tentativas esgotadas'}"
        )

    def obter_id_processo(self, nup: str) -> Tuple[int, Dict[str, Any]]:
        nup_limpo = limpar_nup(nup)
        where = {"andX": [{"NUP": f"like:{nup_limpo}%"}]}
        params = {
            "where": json.dumps(where, ensure_ascii=False, separators=(",", ":")),
            "limit": 30,
            "offset": 0,
            "order": json.dumps({}, separators=(",", ":")),
            "populate": json.dumps(["especieProcesso"], separators=(",", ":")),
            "context": json.dumps({"modulo": "administrativo"}, separators=(",", ":")),
        }
        resp = self.request(
            "GET",
            URL_PROCESSO,
            descricao=f"consulta do processo administrativo {nup}",
            params=params,
        )
        dados = resp.json() if resp.content else {}
        entidades = dados.get("entities") or []

        exatos = []
        for entidade in entidades:
            nup_retorno = limpar_nup(
                entidade.get("NUPFormatado") or entidade.get("NUP") or ""
            )
            if nup_retorno == nup_limpo:
                exatos.append(entidade)

        if not exatos:
            raise ErroVarreduraSapiens(
                f"Processo administrativo não encontrado para o NUP exato {nup}."
            )
        if len(exatos) > 1:
            ids = [str(item.get("id")) for item in exatos]
            raise ErroVarreduraSapiens(
                f"Mais de um processo foi retornado para o NUP {nup}: {', '.join(ids)}."
            )

        processo_id = exatos[0].get("id")
        if not processo_id:
            raise ErroVarreduraSapiens(f"Processo {nup} retornado sem ID.")
        return int(processo_id), exatos[0]

    def obter_capa(self, processo_id: int) -> Dict[str, Any]:
        populate = [
            "origemDados",
            "modalidadeMeio",
            "especieProcesso",
            "relevancias",
            "relevancias.especieRelevancia",
            "assuntos",
            "assuntos.assuntoAdministrativo",
            "interessados",
            "interessados.pessoa",
            "especieProcesso.generoProcesso",
            "setorAtual",
            "setorAtual.especieSetor",
            "setorAtual.unidade",
            "vinculacoesEtiquetas",
            "vinculacoesEtiquetas.etiqueta",
        ]
        params = {
            "populate": json.dumps(populate, separators=(",", ":")),
            "context": json.dumps(
                {"compartilhamentoUsuario": "processo"}, separators=(",", ":")
            ),
            "order": json.dumps({}, separators=(",", ":")),
        }
        resp = self.request(
            "GET",
            f"{URL_PROCESSO}/{int(processo_id)}",
            descricao=f"capa do processo {processo_id}",
            params=params,
        )
        dados = resp.json() if resp.content else {}
        if not isinstance(dados, dict):
            raise ErroVarreduraSapiens(
                f"Resposta inválida ao consultar a capa do processo {processo_id}."
            )
        return dados

    def obter_juntadas(self, processo_id: int) -> List[Dict[str, Any]]:
        populate = [
            "volume",
            "documento",
            "documento.tipoDocumento",
            "documento.processoOrigem",
        ]
        registros: List[Dict[str, Any]] = []
        limit = 100
        offset = 0

        while True:
            where = {
                "volume.processo.id": f"eq:{int(processo_id)}",
                "vinculada": "eq:0",
            }
            params = {
                "where": json.dumps(where, ensure_ascii=False, separators=(",", ":")),
                "limit": limit,
                "offset": offset,
                "order": json.dumps(
                    {"numeracaoSequencial": "DESC"}, separators=(",", ":")
                ),
                "populate": json.dumps(populate, separators=(",", ":")),
                "context": json.dumps({}, separators=(",", ":")),
            }
            resp = self.request(
                "GET",
                URL_JUNTADA,
                descricao=f"juntadas do processo {processo_id}",
                params=params,
            )
            dados = resp.json() if resp.content else {}
            entidades = dados.get("entities") or []
            if not entidades:
                break
            registros.extend(entidades)
            total = dados.get("total")
            if total is not None:
                try:
                    if len(registros) >= int(total):
                        break
                except Exception:
                    pass
            if len(entidades) < limit:
                break
            offset += limit

        return registros

    def obter_interessados(self, processo_id: int) -> List[Dict[str, Any]]:
        """
        Consulta os interessados do processo no endpoint específico.

        A capa do processo pode trazer pessoas sem todas as informações da
        modalidade. Esta consulta é a fonte de verdade para identificar o
        polo ativo e o polo passivo. O método pagina os resultados para não
        depender do limite 10 utilizado pela interface web.
        """
        registros: List[Dict[str, Any]] = []
        limit = 100
        offset = 0

        while True:
            where = {"processo.id": f"eq:{int(processo_id)}"}
            params = {
                "where": json.dumps(
                    where, ensure_ascii=False, separators=(",", ":")
                ),
                "limit": limit,
                "offset": offset,
                "order": json.dumps({}, separators=(",", ":")),
                "populate": json.dumps(
                    ["populateAll", "pessoa"], separators=(",", ":")
                ),
                "context": json.dumps({}, separators=(",", ":")),
            }
            resp = self.request(
                "GET",
                URL_INTERESSADO,
                descricao=f"interessados e polos do processo {processo_id}",
                params=params,
            )
            dados = resp.json() if resp.content else {}
            entidades = dados.get("entities") or []
            if not entidades:
                break

            registros.extend(entidades)
            total = dados.get("total")
            if total is not None:
                try:
                    if len(registros) >= int(total):
                        break
                except Exception:
                    pass
            if len(entidades) < limit:
                break
            offset += limit

        return registros

    def obter_enderecos_pessoa(self, pessoa_id: int) -> List[Dict[str, Any]]:
        populate = ["municipio", "municipio.estado", "pais", "pessoa", "origemDados"]
        where = {"pessoa.id": f"eq:{int(pessoa_id)}"}
        params = {
            "where": json.dumps(where, ensure_ascii=False, separators=(",", ":")),
            "limit": 100,
            "offset": 0,
            "order": json.dumps({"id": "DESC"}, separators=(",", ":")),
            "populate": json.dumps(populate, separators=(",", ":")),
            "context": json.dumps({}, separators=(",", ":")),
        }
        resp = self.request(
            "GET",
            URL_ENDERECO,
            descricao=f"endereços do interessado {pessoa_id}",
            params=params,
        )
        dados = resp.json() if resp.content else {}
        return dados.get("entities") or []


def _texto_polo(interessado: Dict[str, Any]) -> str:
    candidatos: List[Any] = [
        interessado.get("polo"),
        interessado.get("papel"),
        interessado.get("qualificacao"),
        interessado.get("tipo"),
    ]
    for chave in ("modalidadeInteressado", "tipoInteressado", "especieInteressado"):
        valor = interessado.get(chave)
        if isinstance(valor, dict):
            candidatos.extend([valor.get("nome"), valor.get("descricao")])
        else:
            candidatos.append(valor)
    texto = " ".join(str(v or "") for v in candidatos).upper()
    texto = unicodedata.normalize("NFKD", texto)
    return "".join(ch for ch in texto if not unicodedata.combining(ch))


def _ordenar_interessados(interessados: Sequence[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    passivo: Optional[Dict[str, Any]] = None
    ativo: Optional[Dict[str, Any]] = None
    restantes: List[Dict[str, Any]] = []

    for interessado in interessados or []:
        pessoa = interessado.get("pessoa") or {}
        if not pessoa:
            continue
        polo = _texto_polo(interessado)
        if any(t in polo for t in ("PASSIVO", "DEVEDOR", "REQUERIDO", "EXECUTADO")):
            passivo = passivo or pessoa
        elif any(t in polo for t in ("ATIVO", "CREDOR", "REQUERENTE", "EXEQUENTE")):
            ativo = ativo or pessoa
        else:
            restantes.append(pessoa)

    # Regra de negócio de fallback: DNIT tende a ser polo ativo; pessoa diversa, passivo.
    for pessoa in list(restantes):
        if pessoa.get("id") == DNIT_PESSOA_ID and ativo is None:
            ativo = pessoa
            restantes.remove(pessoa)
            break
    for pessoa in list(restantes):
        if pessoa.get("id") != DNIT_PESSOA_ID and passivo is None:
            passivo = pessoa
            restantes.remove(pessoa)
            break

    if passivo is None and restantes:
        passivo = restantes.pop(0)
    if ativo is None and restantes:
        ativo = restantes.pop(0)

    return passivo or {}, ativo or {}


def _descricao_modalidade_interessado(interessado: Dict[str, Any]) -> str:
    modalidade = interessado.get("modalidadeInteressado") or {}
    if isinstance(modalidade, dict):
        return str(
            modalidade.get("valor")
            or modalidade.get("descricao")
            or modalidade.get("nome")
            or ""
        ).strip()
    return str(modalidade or "").strip()


def _ordenar_entidades_interessados(
    interessados: Sequence[Dict[str, Any]],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Retorna primeiro o polo passivo e depois o polo ativo, independentemente
    da ordem em que a API devolver as entidades.
    """
    passivo: Optional[Dict[str, Any]] = None
    ativo: Optional[Dict[str, Any]] = None
    restantes: List[Dict[str, Any]] = []

    for interessado in interessados or []:
        pessoa = interessado.get("pessoa") or {}
        if not pessoa:
            continue
        polo = _texto_polo(interessado)
        if any(t in polo for t in ("PASSIVO", "DEVEDOR", "REQUERIDO", "EXECUTADO")):
            passivo = passivo or interessado
        elif any(t in polo for t in ("ATIVO", "CREDOR", "REQUERENTE", "EXEQUENTE")):
            ativo = ativo or interessado
        else:
            restantes.append(interessado)

    # Fallback seguro: DNIT costuma ser o polo ativo e a pessoa diversa,
    # o polo passivo. A modalidade explícita sempre prevalece.
    for interessado in list(restantes):
        pessoa = interessado.get("pessoa") or {}
        if pessoa.get("id") == DNIT_PESSOA_ID and ativo is None:
            ativo = interessado
            restantes.remove(interessado)
            break
    for interessado in list(restantes):
        pessoa = interessado.get("pessoa") or {}
        if pessoa.get("id") != DNIT_PESSOA_ID and passivo is None:
            passivo = interessado
            restantes.remove(interessado)
            break

    if passivo is None and restantes:
        passivo = restantes.pop(0)
    if ativo is None and restantes:
        ativo = restantes.pop(0)

    return passivo or {}, ativo or {}


def _normalizar_polos_interessados(
    interessados: Sequence[Dict[str, Any]],
    processo_id: int,
) -> Dict[str, Any]:
    passivo, ativo = _ordenar_entidades_interessados(interessados)
    pessoa_passivo = passivo.get("pessoa") or {}
    pessoa_ativo = ativo.get("pessoa") or {}

    return {
        "ID Processo": int(processo_id),
        "Número Devedor1": _formatar_documento(
            pessoa_passivo.get("numeroDocumentoPrincipal")
        ),
        "Polo1": _descricao_modalidade_interessado(passivo),
        "Número Devedor2": _formatar_documento(
            pessoa_ativo.get("numeroDocumentoPrincipal")
        ),
        "Polo2": _descricao_modalidade_interessado(ativo),
    }


def _normalizar_capa(dados: Dict[str, Any], processo_id: int) -> Dict[str, Any]:
    interessados = dados.get("interessados") or []
    interessado_passivo, interessado_ativo = _ordenar_interessados(interessados)

    assuntos = dados.get("assuntos") or []
    assunto_nome = ""
    if assuntos:
        assunto = assuntos[0].get("assuntoAdministrativo") or {}
        assunto_nome = assunto.get("nome") or ""

    etiquetas = []
    for vinculacao in dados.get("vinculacoesEtiquetas") or []:
        etiqueta = vinculacao.get("etiqueta") or {}
        nome = etiqueta.get("nome") or etiqueta.get("label")
        if nome:
            etiquetas.append(str(nome))

    return {
        "ID Processo": int(processo_id),
        "NUP": dados.get("NUP"),
        "NUPFormatado": dados.get("NUPFormatado"),
        "Genero Processo": ((dados.get("especieProcesso") or {}).get("generoProcesso") or {}).get("nome"),
        "Especie Processo": (dados.get("especieProcesso") or {}).get("nome"),
        "Titulo": dados.get("titulo"),
        "Outro Numero": dados.get("outroNumero"),
        "Especie Setor": ((dados.get("setorAtual") or {}).get("especieSetor") or {}).get("nome"),
        "Unidade Sigla": ((dados.get("setorAtual") or {}).get("unidade") or {}).get("sigla"),
        "Unidade Nome": ((dados.get("setorAtual") or {}).get("unidade") or {}).get("nome"),
        "Setor Sigla": (dados.get("setorAtual") or {}).get("sigla"),
        "Setor Nome": (dados.get("setorAtual") or {}).get("nome"),
        "Interessado1 Polo": "PASSIVO",
        "Interessado1 Nome": interessado_passivo.get("nome"),
        "Interessado1 ID": interessado_passivo.get("id"),
        "Interessado1 Documento": _formatar_documento(
            interessado_passivo.get("numeroDocumentoPrincipal")
        ),
        "Interessado1 Nascimento": interessado_passivo.get("dataNascimento"),
        "Interessado2 Polo": "ATIVO",
        "Interessado2 Nome": interessado_ativo.get("nome"),
        "Interessado2 ID": interessado_ativo.get("id"),
        "Interessado2 Documento": _formatar_documento(
            interessado_ativo.get("numeroDocumentoPrincipal")
        ),
        "Interessado2 Nascimento": interessado_ativo.get("dataNascimento"),
        "Assunto Nome": assunto_nome,
        "Etiquetas": ", ".join(dict.fromkeys(etiquetas)),
        "Status": "Sucesso",
    }


def _agregar_juntadas(entidades: Sequence[Dict[str, Any]], processo_id: int) -> Dict[str, Any]:
    if not entidades:
        return {
            "ID Processo": int(processo_id),
            "Valor Econômico": None,
            "Numeracao Sequencial": "",
            "Tipo Documento": "",
            "Qtd Tipo Documento": 0,
            "Volume": "",
            "Descricao Ativo": "",
            "Status_Juntada": "Sem juntadas",
        }

    valor_economico = None
    numeros: List[str] = []
    tipos: List[str] = []
    volumes: List[str] = []
    descricoes: List[str] = []

    for entidade in entidades:
        documento = entidade.get("documento") or {}
        processo_origem = documento.get("processoOrigem") or {}
        if valor_economico is None:
            valor_economico = processo_origem.get("valorEconomico")
        numero = entidade.get("numeracaoSequencial")
        if numero is not None:
            numeros.append(str(numero))
        tipo = (documento.get("tipoDocumento") or {}).get("nome")
        if tipo:
            tipos.append(str(tipo))
        volume = (entidade.get("volume") or {}).get("numeracaoSequencial")
        if volume is not None:
            volumes.append(str(volume))
        descricao = entidade.get("descricao")
        if descricao:
            descricoes.append(
                f"{descricao} ({'Ativo' if entidade.get('ativo') else 'Inativo'})"
            )

    return {
        "ID Processo": int(processo_id),
        "Valor Econômico": valor_economico,
        "Numeracao Sequencial": ", ".join(numeros),
        "Tipo Documento": ", ".join(tipos),
        "Qtd Tipo Documento": len(tipos),
        "Volume": ", ".join(dict.fromkeys(volumes)),
        "Descricao Ativo": ", ".join(descricoes),
        "Status_Juntada": "Sucesso",
    }


def _formatar_endereco(item: Dict[str, Any]) -> str:
    municipio = item.get("municipio") or {}
    estado = municipio.get("estado") or {}
    partes = [
        item.get("logradouro"),
        item.get("numero"),
        item.get("bairro"),
        (
            f"{municipio.get('nome')}-{estado.get('uf')}"
            if municipio.get("nome") or estado.get("uf")
            else None
        ),
        (item.get("pais") or {}).get("nome"),
        f"CEP {item.get('cep')}" if item.get("cep") else None,
        item.get("complemento"),
    ]
    texto = ", ".join(str(parte) for parte in partes if parte)
    if item.get("principal"):
        texto += " (Principal)"
    return texto


def _registro_log(
    *,
    ordem: int,
    linha_excel: Any,
    nup: str,
    nup_limpo: str,
    processo_id: Any,
    etapa: str,
    status: str,
    mensagem: str,
    origem_execucao: str,
    http_status: Any = "",
    resposta: str = "",
    duracao: Any = "",
) -> Dict[str, Any]:
    return {
        "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "Ordem": ordem,
        "LinhaExcel": linha_excel,
        "NUP": nup,
        "NUPLimpo": nup_limpo,
        "IDProcesso": processo_id or "",
        "Etapa": etapa,
        "Status": status,
        "Mensagem": mensagem,
        "HTTPStatus": http_status,
        "RespostaResumo": resposta,
        "DuracaoSegundos": duracao,
        "OrigemExecucao": origem_execucao,
    }


def normalizar_dataframe_processos_varredura(df: Optional[pd.DataFrame]) -> pd.DataFrame:
    """
    Retorna o consolidado da varredura no mesmo molde do código original.

    A função também aceita DataFrames produzidos por versões anteriores do
    módulo, convertendo aliases antigos e criando campos ausentes vazios.
    """
    if df is None or not isinstance(df, pd.DataFrame):
        df = pd.DataFrame()
    else:
        df = df.copy()

    aliases = {
        "Status Capa": "Status",
        "Status Juntadas": "Status_Juntada",
        "Qtd Documentos": "Qtd Tipo Documento",
    }
    for antigo, novo in aliases.items():
        if novo not in df.columns and antigo in df.columns:
            df[novo] = df[antigo]

    # Em versões intermediárias havia apenas a quantidade de tipos distintos.
    # Ela é usada somente como último fallback para não deixar a coluna vazia.
    if (
        "Qtd Tipo Documento" not in df.columns
        and "Qtd Tipos Documento Distintos" in df.columns
    ):
        df["Qtd Tipo Documento"] = df["Qtd Tipos Documento Distintos"]

    for coluna in COLUNAS_PROCESSOS_VARREDURA:
        if coluna not in df.columns:
            df[coluna] = ""

    return df[COLUNAS_PROCESSOS_VARREDURA].copy()


def executar_varredura_administrativa(
    nups: Iterable[Any] | pd.DataFrame,
    token: str,
    stop_event: Optional[threading.Event] = None,
    log: LogFn = None,
    progresso: ProgressFn = None,
    incluir_enderecos: bool = False,
    origem_execucao: str = "SOLO",
) -> Dict[str, Any]:
    stop_event = stop_event or threading.Event()
    inicio = time.monotonic()
    duracoes = deque(maxlen=JANELA_MEDIA_DURACAO)

    if isinstance(nups, pd.DataFrame):
        registros_entrada = nups.to_dict("records")
    else:
        registros_entrada = []
        for ordem, valor in enumerate(list(nups), start=1):
            if isinstance(valor, dict):
                item = dict(valor)
                item.setdefault("Ordem", ordem)
            else:
                item = {"Ordem": ordem, "NUP": valor}
            registros_entrada.append(item)

    normalizados: List[Dict[str, Any]] = []
    invalidos: List[Dict[str, Any]] = []
    vistos: set[str] = set()
    for ordem, item in enumerate(registros_entrada, start=1):
        try:
            nup = formatar_nup(item.get("NUP"))
            nup_limpo = limpar_nup(nup)
            if nup_limpo in vistos:
                raise ValueError("NUP duplicado na execução.")
            vistos.add(nup_limpo)
            normalizados.append(
                {
                    **item,
                    "Ordem": int(item.get("Ordem") or ordem),
                    "NUP": nup,
                    "NUPLimpo": nup_limpo,
                }
            )
        except Exception as ex:
            invalidos.append(
                {
                    **item,
                    "Ordem": int(item.get("Ordem") or ordem),
                    "Status": STATUS_VALIDACAO,
                    "Mensagem": str(ex),
                }
            )

    total = len(normalizados) + len(invalidos)
    logs: List[Dict[str, Any]] = []
    ids: List[Dict[str, Any]] = []
    capas: List[Dict[str, Any]] = []
    juntadas: List[Dict[str, Any]] = []
    enderecos: List[Dict[str, Any]] = []
    processados = len(invalidos)
    sucessos = 0
    erros = len(invalidos)

    for invalido in invalidos:
        logs.append(
            _registro_log(
                ordem=int(invalido.get("Ordem") or 0),
                linha_excel=invalido.get("LinhaExcel", ""),
                nup=str(invalido.get("NUP") or ""),
                nup_limpo=limpar_nup(invalido.get("NUP")),
                processo_id="",
                etapa="VALIDACAO",
                status=STATUS_VALIDACAO,
                mensagem=str(invalido.get("Mensagem") or "NUP inválido."),
                origem_execucao=origem_execucao,
            )
        )

    cliente = ClienteSapiensAdministrativo(token, stop_event=stop_event, log=log)

    def emitir(status_atual: str, nup_atual: str = "") -> None:
        restantes = max(total - processados, 0)
        decorrido = time.monotonic() - inicio
        media = sum(duracoes) / len(duracoes) if duracoes else None
        eta = media * restantes if media is not None else None
        percentual = processados / total * 100 if total else 100.0
        previsao = (
            (datetime.now() + timedelta(seconds=eta)).strftime("%d/%m/%Y %H:%M:%S")
            if eta is not None
            else "Calculando..."
        )
        _emitir_progresso(
            progresso,
            {
                "total": total,
                "processados": processados,
                "restantes": restantes,
                "sucessos": sucessos,
                "erros": erros,
                "percentual": percentual,
                "status": status_atual,
                "nup_atual": nup_atual,
                "tempo_decorrido": _formatar_tempo(decorrido),
                "tempo_restante": _formatar_tempo(eta),
                "previsao_termino": previsao,
                "velocidade_media": (
                    f"{60 / media:.2f} processo(s)/min"
                    if media and media > 0
                    else "Calculando..."
                ),
                "interrompido": stop_event.is_set(),
            },
        )

    emitir("Preparando varredura administrativa...")

    try:
        for item in normalizados:
            if stop_event.is_set():
                break

            ordem = int(item.get("Ordem") or 0)
            linha_excel = item.get("LinhaExcel", "")
            nup = item["NUP"]
            nup_limpo = item["NUPLimpo"]
            processo_id: Optional[int] = None
            inicio_item = time.monotonic()

            try:
                emitir(f"Localizando processo administrativo {nup}...", nup)
                inicio_etapa = time.monotonic()
                processo_id, entidade_busca = cliente.obter_id_processo(nup)
                duracao_etapa = time.monotonic() - inicio_etapa
                ids.append(
                    {
                        "Ordem": ordem,
                        "LinhaExcel": linha_excel,
                        "NUP": nup,
                        "NUPLimpo": nup_limpo,
                        "ID Processo": processo_id,
                        "Status": STATUS_SUCESSO,
                    }
                )
                logs.append(
                    _registro_log(
                        ordem=ordem,
                        linha_excel=linha_excel,
                        nup=nup,
                        nup_limpo=nup_limpo,
                        processo_id=processo_id,
                        etapa="CONSULTA_ID_PROCESSO",
                        status=STATUS_SUCESSO,
                        mensagem="ID do processo administrativo localizado.",
                        origem_execucao=origem_execucao,
                        duracao=round(duracao_etapa, 3),
                        resposta=json.dumps(
                            {"id": processo_id, "NUP": entidade_busca.get("NUP")},
                            ensure_ascii=False,
                        ),
                    )
                )

                emitir(f"Lendo capa do processo {nup}...", nup)
                inicio_etapa = time.monotonic()
                dados_capa = cliente.obter_capa(processo_id)
                capa = _normalizar_capa(dados_capa, processo_id)
                capa["Ordem"] = ordem
                capa["LinhaExcel"] = linha_excel
                capas.append(capa)
                logs.append(
                    _registro_log(
                        ordem=ordem,
                        linha_excel=linha_excel,
                        nup=nup,
                        nup_limpo=nup_limpo,
                        processo_id=processo_id,
                        etapa="CAPA_PROCESSO",
                        status=STATUS_SUCESSO,
                        mensagem="Dados de capa obtidos.",
                        origem_execucao=origem_execucao,
                        duracao=round(time.monotonic() - inicio_etapa, 3),
                    )
                )

                emitir(f"Identificando polo passivo e polo ativo de {nup}...", nup)
                inicio_etapa = time.monotonic()
                entidades_interessados = cliente.obter_interessados(processo_id)
                dados_polos = _normalizar_polos_interessados(
                    entidades_interessados, processo_id
                )
                capa.update(dados_polos)
                logs.append(
                    _registro_log(
                        ordem=ordem,
                        linha_excel=linha_excel,
                        nup=nup,
                        nup_limpo=nup_limpo,
                        processo_id=processo_id,
                        etapa="INTERESSADOS_POLOS",
                        status=STATUS_SUCESSO,
                        mensagem=(
                            f"{len(entidades_interessados)} interessado(s) consultado(s); "
                            "polos classificados com o passivo na primeira posição e o ativo na segunda."
                        ),
                        origem_execucao=origem_execucao,
                        duracao=round(time.monotonic() - inicio_etapa, 3),
                        resposta=json.dumps(
                            {
                                "Número Devedor1": dados_polos.get("Número Devedor1"),
                                "Polo1": dados_polos.get("Polo1"),
                                "Número Devedor2": dados_polos.get("Número Devedor2"),
                                "Polo2": dados_polos.get("Polo2"),
                            },
                            ensure_ascii=False,
                        ),
                    )
                )

                emitir(f"Consolidando juntadas do processo {nup}...", nup)
                inicio_etapa = time.monotonic()
                entidades_juntadas = cliente.obter_juntadas(processo_id)
                juntada = _agregar_juntadas(entidades_juntadas, processo_id)
                juntada["Ordem"] = ordem
                juntada["LinhaExcel"] = linha_excel
                juntadas.append(juntada)
                logs.append(
                    _registro_log(
                        ordem=ordem,
                        linha_excel=linha_excel,
                        nup=nup,
                        nup_limpo=nup_limpo,
                        processo_id=processo_id,
                        etapa="JUNTADAS",
                        status=STATUS_SUCESSO,
                        mensagem=f"{len(entidades_juntadas)} juntada(s) consolidada(s).",
                        origem_execucao=origem_execucao,
                        duracao=round(time.monotonic() - inicio_etapa, 3),
                    )
                )

                if incluir_enderecos:
                    emitir(f"Consultando endereços dos interessados de {nup}...", nup)
                    pessoa_ids = []
                    for coluna in ("Interessado1 ID", "Interessado2 ID"):
                        pessoa_id = capa.get(coluna)
                        if pessoa_id and int(pessoa_id) != DNIT_PESSOA_ID:
                            pessoa_ids.append(int(pessoa_id))
                    pessoa_ids = list(dict.fromkeys(pessoa_ids))
                    enderecos_texto: List[str] = []
                    for pessoa_id in pessoa_ids:
                        for endereco in cliente.obter_enderecos_pessoa(pessoa_id):
                            texto = _formatar_endereco(endereco)
                            if texto:
                                enderecos_texto.append(texto)
                    linha_endereco: Dict[str, Any] = {
                        "Ordem": ordem,
                        "LinhaExcel": linha_excel,
                        "NUP": nup,
                        "ID Processo": processo_id,
                        "Interessados Consultados": ", ".join(map(str, pessoa_ids)),
                        "Qtd Endereços": len(enderecos_texto),
                        "Status Endereços": STATUS_SUCESSO,
                    }
                    for idx, endereco in enumerate(enderecos_texto, start=1):
                        linha_endereco[f"Endereço{idx}"] = endereco
                    enderecos.append(linha_endereco)

                duracao_item = time.monotonic() - inicio_item
                duracoes.append(duracao_item)
                sucessos += 1
                _log(
                    log,
                    f"✅ Varredura administrativa concluída | {nup} | ID {processo_id}.",
                )

            except VarreduraInterrompida:
                stop_event.set()
                break
            except Exception as ex:
                duracao_item = time.monotonic() - inicio_item
                duracoes.append(duracao_item)
                erros += 1
                status_http = getattr(ex, "status_code", "") or ""
                resposta = getattr(ex, "resposta", "") or ""
                ids.append(
                    {
                        "Ordem": ordem,
                        "LinhaExcel": linha_excel,
                        "NUP": nup,
                        "NUPLimpo": nup_limpo,
                        "ID Processo": processo_id,
                        "Status": STATUS_ERRO,
                        "Mensagem": str(ex),
                    }
                )
                logs.append(
                    _registro_log(
                        ordem=ordem,
                        linha_excel=linha_excel,
                        nup=nup,
                        nup_limpo=nup_limpo,
                        processo_id=processo_id,
                        etapa="VARREDURA_PROCESSO",
                        status=STATUS_ERRO,
                        mensagem=str(ex),
                        origem_execucao=origem_execucao,
                        http_status=status_http,
                        resposta=resposta,
                        duracao=round(duracao_item, 3),
                    )
                )
                _log(log, f"❌ Falha na varredura administrativa | {nup} | {ex}")

            processados += 1
            emitir(f"Varredura processada: {nup}.", nup)

        if stop_event.is_set():
            emitir("Varredura interrompida pelo usuário.")
        else:
            emitir("Varredura administrativa finalizada.")

    finally:
        cliente.fechar()

    df_ids = pd.DataFrame(ids)
    df_capas = pd.DataFrame(capas)
    df_juntadas = pd.DataFrame(juntadas)
    df_enderecos = pd.DataFrame(enderecos)

    if not df_capas.empty and not df_juntadas.empty:
        df_processos = pd.merge(
            df_capas,
            df_juntadas,
            on=["ID Processo", "Ordem", "LinhaExcel"],
            how="left",
            suffixes=("", "_Juntada"),
        )
    elif not df_capas.empty:
        df_processos = df_capas.copy()
    elif not df_juntadas.empty:
        df_processos = df_juntadas.copy()
    else:
        df_processos = pd.DataFrame()

    if incluir_enderecos and not df_processos.empty and not df_enderecos.empty:
        df_processos = pd.merge(
            df_processos,
            df_enderecos,
            on=["ID Processo", "Ordem", "LinhaExcel"],
            how="left",
        )

    # A aba consolidada deve manter exatamente o molde histórico solicitado.
    # Endereços e campos técnicos continuam disponíveis nas abas específicas.
    df_processos = normalizar_dataframe_processos_varredura(df_processos)

    duracao_total = time.monotonic() - inicio
    return {
        "logs": pd.DataFrame(logs, columns=COLUNAS_LOG_VARREDURA),
        "ids": df_ids,
        "capas": df_capas,
        "juntadas": df_juntadas,
        "enderecos": df_enderecos,
        "processos": df_processos,
        "invalidos": pd.DataFrame(invalidos),
        "interrompido": stop_event.is_set(),
        "total": total,
        "total_processados": processados,
        "total_sucessos": sucessos,
        "total_erros": erros,
        "duracao_segundos": duracao_total,
        "duracao": _formatar_tempo(duracao_total),
        "origem_execucao": origem_execucao,
    }
