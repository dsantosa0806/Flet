# ==========================================================
# REQUISIÇÕES - SUPER SAPIENS
# VARREDURA NUCRED POR NUP E ID DA TAREFA
# ==========================================================
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import unicodedata
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, Iterable, List, Optional

import pandas as pd
import requests


# ==========================================================
# CONFIGURAÇÕES
# ==========================================================
BACKEND = "https://supersapiensbackend.agu.gov.br"
URL_PROCESSO = f"{BACKEND}/v1/administrativo/processo"
URL_TAREFA = f"{BACKEND}/v1/administrativo/tarefa"
URL_INTERESSADO = f"{BACKEND}/v1/administrativo/interessado"

SETOR_NUCRED_ID = 34430
SETOR_NUCRED_NOME = "NÚCLEO DE COBRANÇA E RECUPERAÇÃO DE CRÉDITOS (COB)"

TIMEOUT_REQUEST = int(os.getenv("SS_VARREDURA_TIMEOUT", "90"))
MAX_TENTATIVAS = int(os.getenv("SS_VARREDURA_TENTATIVAS", "5"))
PAUSA_ENTRE_REQUESTS = float(os.getenv("SS_VARREDURA_PAUSA", "0.25"))
PAUSA_BLOQUEIO_SEGUNDOS = int(os.getenv("SS_BLOQUEIO_ESPERA", "200"))
MAX_CICLOS_BLOQUEIO = int(os.getenv("SS_BLOQUEIO_MAX_CICLOS", "10"))
INTERVALO_SINCRONIZAR_TOKEN = int(os.getenv("SS_TOKEN_SYNC_SECONDS", "20"))
INTERVALO_CHECKPOINT = 100
INTERVALO_LOG = 50
INTERVALO_PROGRESSO_SEGUNDOS = float(os.getenv("SS_PROGRESS_INTERVAL_SECONDS", "1.0"))
JANELA_MEDIA_DURACAO = int(os.getenv("SS_PROGRESS_ROLLING_WINDOW", "60"))
VERSAO_VARREDURA = "2.4-polos-interessados"

LogFn = Optional[Callable[[str], None]]
ProgressFn = Optional[Callable[[Dict[str, Any]], None]]
TokenProvider = Optional[Callable[[], Optional[str]]]
TokenRefresher = Optional[Callable[[], Optional[str]]]
CheckpointFn = Optional[Callable[[], None]]


# ==========================================================
# HELPERS
# ==========================================================
def _log(log: LogFn, mensagem: str) -> None:
    if log:
        log(mensagem)
    else:
        print(mensagem)


def _emitir_progresso(progresso: ProgressFn, dados: Dict[str, Any]) -> None:
    """Emite progresso sem permitir que falhas da interface parem a varredura."""
    if not progresso:
        return
    try:
        progresso(dados)
    except Exception:
        pass


def _headers(token: str) -> dict:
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


def _limpar_nup(valor: Any) -> str:
    texto = str(valor or "").strip()
    if texto.endswith(".0") and texto[:-2].isdigit():
        texto = texto[:-2]
    digitos = re.sub(r"\D", "", texto)
    return digitos.zfill(17) if digitos and len(digitos) <= 17 else digitos


def _normalizar_id(valor: Any) -> str:
    texto = str(valor or "").strip()
    if texto.endswith(".0") and texto[:-2].isdigit():
        texto = texto[:-2]
    return texto


def _normalizar_especie(valor: Any) -> str:
    """Normaliza apenas para comparação, preservando o texto original no CSV."""
    return re.sub(r"\s+", " ", str(valor or "").strip()).casefold()


def _formatar_documento(valor: Any) -> str:
    """Formata CPF/CNPJ retornado pela pessoa sem alterar outros documentos."""
    texto = re.sub(r"\D", "", str(valor or "").strip())
    if len(texto) == 11:
        return f"{texto[:3]}.{texto[3:6]}.{texto[6:9]}-{texto[9:]}"
    if len(texto) == 14:
        return f"{texto[:2]}.{texto[2:5]}.{texto[5:8]}/{texto[8:12]}-{texto[12:]}"
    return str(valor or "").strip()


def _valor(objeto: Any, *caminho: str) -> Any:
    atual = objeto
    for chave in caminho:
        if not isinstance(atual, dict):
            return None
        atual = atual.get(chave)
    return atual


def _texto_erro_resposta(resp: requests.Response) -> str:
    try:
        return json.dumps(resp.json(), ensure_ascii=False)
    except Exception:
        return (resp.text or "").strip()


def _fmt_numero(valor: int) -> str:
    return f"{int(valor):,}".replace(",", ".")


def _status_geral(status_processo: str, status_tarefa: str) -> str:
    processo_ok = status_processo == "Sucesso"
    tarefa_ok = status_tarefa == "Sucesso"
    if processo_ok and tarefa_ok:
        return "Sucesso"
    if processo_ok or tarefa_ok:
        return "Parcial"
    return "Erro"


def _salvar_csv_atomico(df: pd.DataFrame, caminho: str) -> None:
    os.makedirs(os.path.dirname(caminho) or ".", exist_ok=True)
    temporario = caminho + ".tmp"
    df.to_csv(
        temporario,
        index=False,
        sep=";",
        encoding="utf-8-sig",
    )
    os.replace(temporario, caminho)


# ==========================================================
# CLIENTE HTTP COM RETENTATIVA E RENOVAÇÃO DO TOKEN
# ==========================================================
class ClienteSapiens:
    def __init__(
        self,
        token: str,
        token_provider: TokenProvider = None,
        token_refresher: TokenRefresher = None,
        on_block: CheckpointFn = None,
        progresso: ProgressFn = None,
        log: LogFn = None,
    ) -> None:
        if not token:
            raise ValueError("Token do Super Sapiens não informado.")

        self.token = token
        self.token_provider = token_provider
        self.token_refresher = token_refresher
        self.on_block = on_block
        self.progresso = progresso
        self.log = log
        self.session = requests.Session()
        self._ultima_sincronizacao_token = 0.0
        self._ultima_request = 0.0

    def fechar(self) -> None:
        self.session.close()

    def _sincronizar_token(self, forcar: bool = False) -> bool:
        if not self.token_provider:
            return False

        agora = time.monotonic()
        if (
            not forcar
            and agora - self._ultima_sincronizacao_token
            < INTERVALO_SINCRONIZAR_TOKEN
        ):
            return False

        self._ultima_sincronizacao_token = agora
        try:
            novo_token = self.token_provider()
        except Exception as ex:
            _log(self.log, f"⚠️ Falha ao ler o token atualizado: {ex}")
            return False

        if novo_token and novo_token != self.token:
            self.token = novo_token
            _log(self.log, "🔐 Token atualizado carregado durante a varredura.")
            return True

        return bool(novo_token)

    def _forcar_refresh_token(self) -> bool:
        novo_token = None

        if self.token_refresher:
            try:
                novo_token = self.token_refresher()
            except Exception as ex:
                _log(self.log, f"⚠️ Falha no refresh imediato do token: {ex}")

        if not novo_token and self.token_provider:
            try:
                novo_token = self.token_provider()
            except Exception:
                novo_token = None

        if novo_token:
            alterado = novo_token != self.token
            self.token = novo_token
            self._ultima_sincronizacao_token = time.monotonic()
            if alterado:
                _log(self.log, "🔐 Novo token aplicado à varredura.")
            return True

        return False

    def _respeitar_intervalo(self) -> None:
        decorrido = time.monotonic() - self._ultima_request
        restante = PAUSA_ENTRE_REQUESTS - decorrido
        if restante > 0:
            time.sleep(restante)

    @staticmethod
    def _parece_bloqueio_temporario(resp: requests.Response) -> bool:
        if resp.status_code in (423, 429):
            return True
        if resp.status_code != 400:
            return False

        texto = _texto_erro_resposta(resp).lower().strip()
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
        )
        return any(indicador in texto for indicador in indicadores)

    def _salvar_checkpoint_antes_da_espera(self) -> None:
        if not self.on_block:
            return
        try:
            self.on_block()
        except Exception as ex:
            _log(self.log, f"⚠️ Não foi possível salvar checkpoint no bloqueio: {ex}")

    def _espera_bloqueio(self, resp: requests.Response, ciclo: int, descricao: str) -> None:
        self._salvar_checkpoint_antes_da_espera()
        self._forcar_refresh_token()

        retry_after = resp.headers.get("Retry-After")
        try:
            espera = int(retry_after) if retry_after else PAUSA_BLOQUEIO_SEGUNDOS
        except Exception:
            espera = PAUSA_BLOQUEIO_SEGUNDOS

        if resp.status_code == 429 and not retry_after:
            espera = min(PAUSA_BLOQUEIO_SEGUNDOS, 60)

        mensagem = (
            f"Bloqueio temporário HTTP {resp.status_code}. "
            f"Aguardando {espera}s para retomar a mesma consulta "
            f"(ciclo {ciclo}/{MAX_CICLOS_BLOQUEIO})."
        )
        _log(
            self.log,
            f"🚧 {descricao}: {mensagem} Checkpoint salvo.",
        )
        _emitir_progresso(
            self.progresso,
            {
                "fase": "bloqueio",
                "mensagem": mensagem,
                "espera_segundos": espera,
            },
        )
        time.sleep(max(1, espera))
        _emitir_progresso(
            self.progresso,
            {
                "fase": "processando",
                "mensagem": "Bloqueio encerrado. Retomando a varredura.",
            },
        )

    def get(
        self,
        url: str,
        params: Optional[dict] = None,
        descricao: str = "requisição",
    ) -> requests.Response:
        tentativas_transitorias = 0
        ciclos_bloqueio = 0
        tentativas_autenticacao = 0

        while True:
            self._sincronizar_token()
            self._respeitar_intervalo()

            try:
                resp = self.session.get(
                    url,
                    headers=_headers(self.token),
                    params=params,
                    timeout=TIMEOUT_REQUEST,
                )
                self._ultima_request = time.monotonic()

            except requests.RequestException as ex:
                tentativas_transitorias += 1
                if tentativas_transitorias >= MAX_TENTATIVAS:
                    raise RuntimeError(f"Falha de conexão em {descricao}: {ex}") from ex

                espera = min(5 * tentativas_transitorias, 30)
                _log(
                    self.log,
                    f"⚠️ {descricao}: falha de conexão. Nova tentativa em "
                    f"{espera}s ({tentativas_transitorias}/{MAX_TENTATIVAS})...",
                )
                time.sleep(espera)
                continue

            if resp.status_code in (401, 403):
                tentativas_autenticacao += 1
                if tentativas_autenticacao <= 2 and self._forcar_refresh_token():
                    mensagem_auth = (
                        f"Token renovado após HTTP {resp.status_code}. "
                        "Repetindo a consulta atual."
                    )
                    _log(
                        self.log,
                        f"🔄 {descricao}: {mensagem_auth}",
                    )
                    _emitir_progresso(
                        self.progresso,
                        {"fase": "autenticacao", "mensagem": mensagem_auth},
                    )
                    continue
                return resp

            if self._parece_bloqueio_temporario(resp):
                ciclos_bloqueio += 1
                if ciclos_bloqueio > MAX_CICLOS_BLOQUEIO:
                    _log(
                        self.log,
                        f"⚠️ {descricao}: limite de ciclos de bloqueio atingido.",
                    )
                    return resp

                self._espera_bloqueio(resp, ciclos_bloqueio, descricao)
                tentativas_transitorias = 0
                tentativas_autenticacao = 0
                continue

            if resp.status_code in (408, 425, 500, 502, 503, 504):
                tentativas_transitorias += 1
                if tentativas_transitorias < MAX_TENTATIVAS:
                    espera = min(5 * tentativas_transitorias, 30)
                    _log(
                        self.log,
                        f"⚠️ {descricao}: HTTP {resp.status_code}. Nova tentativa "
                        f"em {espera}s ({tentativas_transitorias}/{MAX_TENTATIVAS})...",
                    )
                    time.sleep(espera)
                    continue

            return resp


# ==========================================================
# PROCESSO POR NUP E INTERESSADOS POR POLO
# ==========================================================
PROCESSO_POPULATE = [
    "modalidadeMeio",
    "especieProcesso",
    "especieProcesso.generoProcesso",
    "setorAtual",
    "setorAtual.especieSetor",
    "setorAtual.unidade",
    # Mantidos como fallback. A classificação oficial dos polos é feita
    # pela consulta específica ao endpoint /administrativo/interessado.
    "interessados",
    "interessados.pessoa",
]

INTERESSADO_POPULATE = [
    "populateAll",
    "pessoa",
]

POLO_PASSIVO = "POLO PASSIVO"
POLO_ATIVO = "POLO ATIVO"
POLO_NAO_IDENTIFICADO = "NÃO IDENTIFICADO"


def _normalizar_texto_classificacao(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(
        caractere for caractere in texto
        if not unicodedata.combining(caractere)
    )
    return re.sub(r"\s+", " ", texto).strip().upper()


def _classificar_polo(modalidade: Any) -> str:
    """
    Classifica a modalidade do interessado de forma resiliente.

    Regras conhecidas do Super Sapiens:
      - modalidade 2 / REQUERIDO = polo passivo;
      - modalidade 1 / REQUERENTE = polo ativo.
    """
    dados = modalidade if isinstance(modalidade, dict) else {}

    try:
        modalidade_id = int(dados.get("id"))
    except (TypeError, ValueError):
        modalidade_id = None

    if modalidade_id == 2:
        return POLO_PASSIVO
    if modalidade_id == 1:
        return POLO_ATIVO

    texto = _normalizar_texto_classificacao(
        " ".join(
            str(dados.get(chave) or "")
            for chave in ("valor", "descricao", "nome")
        )
    )

    if "POLO PASSIVO" in texto or "REQUERIDO" in texto:
        return POLO_PASSIVO
    if "POLO ATIVO" in texto or "REQUERENTE" in texto:
        return POLO_ATIVO

    return POLO_NAO_IDENTIFICADO


def _achatar_interessado(interessado: Any) -> Dict[str, Any]:
    """Extrai os dados do vínculo, pessoa e modalidade do interessado."""
    vinculo = interessado if isinstance(interessado, dict) else {}
    pessoa = vinculo.get("pessoa") if isinstance(vinculo.get("pessoa"), dict) else {}
    modalidade = (
        vinculo.get("modalidadeInteressado")
        if isinstance(vinculo.get("modalidadeInteressado"), dict)
        else {}
    )
    documento_original = pessoa.get("numeroDocumentoPrincipal")

    return {
        "VinculoId": vinculo.get("id"),
        "VinculoUUID": vinculo.get("uuid"),
        "PessoaId": pessoa.get("id"),
        "PessoaUUID": pessoa.get("uuid"),
        "Nome": pessoa.get("nome"),
        "Documento": _formatar_documento(documento_original),
        "DocumentoOriginal": documento_original,
        "DataNascimento": pessoa.get("dataNascimento"),
        "ModalidadeId": modalidade.get("id"),
        "ModalidadeUUID": modalidade.get("uuid"),
        "ModalidadeValor": modalidade.get("valor"),
        "ModalidadeDescricao": modalidade.get("descricao"),
        "Polo": _classificar_polo(modalidade),
    }


def _campos_interessados(
    interessados_brutos: Any,
    status_consulta: str = "Sucesso",
    detalhe_erro: str = "",
) -> Dict[str, Any]:
    """
    Monta as colunas dos interessados com posição semântica fixa:
      - Interessado1: primeiro interessado do POLO PASSIVO;
      - Interessado2: primeiro interessado do POLO ATIVO.

    Os demais interessados continuam preservados nas colunas agregadas e no JSON.
    """
    if not isinstance(interessados_brutos, list):
        interessados_brutos = []

    interessados = [_achatar_interessado(item) for item in interessados_brutos]
    interessados_validos = [
        item for item in interessados
        if any(
            item.get(chave) not in (None, "")
            for chave in (
                "VinculoId",
                "PessoaId",
                "Nome",
                "Documento",
                "ModalidadeId",
            )
        )
    ]

    passivos = [item for item in interessados_validos if item.get("Polo") == POLO_PASSIVO]
    ativos = [item for item in interessados_validos if item.get("Polo") == POLO_ATIVO]
    nao_identificados = [
        item
        for item in interessados_validos
        if item.get("Polo") not in (POLO_PASSIVO, POLO_ATIVO)
    ]

    # Ordem estável e útil para as colunas agregadas/JSON.
    interessados_ordenados = passivos + ativos + nao_identificados

    ids = [
        str(item.get("PessoaId"))
        for item in interessados_ordenados
        if item.get("PessoaId") not in (None, "")
    ]
    nomes = [
        str(item.get("Nome"))
        for item in interessados_ordenados
        if item.get("Nome") not in (None, "")
    ]
    documentos = [
        str(item.get("Documento"))
        for item in interessados_ordenados
        if item.get("Documento") not in (None, "")
    ]
    polos = [
        str(item.get("Polo"))
        for item in interessados_ordenados
        if item.get("Polo") not in (None, "")
    ]

    resumos = []
    for item in interessados_ordenados:
        partes = []
        if item.get("Polo"):
            partes.append(str(item["Polo"]))
        if item.get("ModalidadeValor"):
            partes.append(str(item["ModalidadeValor"]))
        if item.get("PessoaId") not in (None, ""):
            partes.append(f"ID {item['PessoaId']}")
        if item.get("Nome"):
            partes.append(str(item["Nome"]))
        if item.get("Documento"):
            partes.append(str(item["Documento"]))
        if item.get("DataNascimento"):
            partes.append(f"Nascimento {item['DataNascimento']}")
        resumos.append(" - ".join(partes))

    interessado1_passivo = passivos[0] if passivos else {}
    interessado2_ativo = ativos[0] if ativos else {}

    def campos_posicao(prefixo: str, item: Dict[str, Any]) -> Dict[str, Any]:
        return {
            f"{prefixo}_VinculoId": item.get("VinculoId", ""),
            f"{prefixo}_VinculoUUID": item.get("VinculoUUID", ""),
            f"{prefixo}_PessoaId": item.get("PessoaId", ""),
            f"{prefixo}_PessoaUUID": item.get("PessoaUUID", ""),
            f"{prefixo}_Nome": item.get("Nome", ""),
            f"{prefixo}_Documento": item.get("Documento", ""),
            f"{prefixo}_DataNascimento": item.get("DataNascimento", ""),
            f"{prefixo}_Polo": item.get("Polo", ""),
            f"{prefixo}_ModalidadeId": item.get("ModalidadeId", ""),
            f"{prefixo}_ModalidadeUUID": item.get("ModalidadeUUID", ""),
            f"{prefixo}_ModalidadeValor": item.get("ModalidadeValor", ""),
            f"{prefixo}_ModalidadeDescricao": item.get("ModalidadeDescricao", ""),
        }

    return {
        "Processo_InteressadosStatusConsulta": status_consulta,
        "Processo_InteressadosDetalheErro": detalhe_erro,
        "Processo_InteressadosQuantidade": len(interessados_ordenados),
        "Processo_InteressadosPassivosQuantidade": len(passivos),
        "Processo_InteressadosAtivosQuantidade": len(ativos),
        "Processo_InteressadosNaoIdentificadosQuantidade": len(nao_identificados),
        "Processo_InteressadosIds": " | ".join(ids),
        "Processo_InteressadosNomes": " | ".join(nomes),
        "Processo_InteressadosDocumentos": " | ".join(documentos),
        "Processo_InteressadosPolos": " | ".join(polos),
        "Processo_InteressadosResumo": " || ".join(resumos),
        "Processo_InteressadosJSON": json.dumps(
            interessados_ordenados,
            ensure_ascii=False,
        ),
        **campos_posicao(
            "Processo_Interessado1",
            interessado1_passivo,
        ),
        **campos_posicao(
            "Processo_Interessado2",
            interessado2_ativo,
        ),
    }


def _processo_vazio(status: str, detalhe: str = "") -> Dict[str, Any]:
    return {
        "Processo_StatusConsulta": status,
        "Processo_DetalheErro": detalhe,
        "Processo_Id": "",
        "Processo_UUID": "",
        "Processo_NUP": "",
        "Processo_NUPFormatado": "",
        "Processo_UnidadeArquivistica": "",
        "Processo_TipoProtocolo": "",
        "Processo_ValorEconomico": "",
        "Processo_SemValorEconomico": "",
        "Processo_ProtocoloEletronico": "",
        "Processo_EspecieId": "",
        "Processo_EspecieNome": "",
        "Processo_EspecieDescricao": "",
        "Processo_GeneroId": "",
        "Processo_GeneroNome": "",
        "Processo_VisibilidadeExterna": "",
        "Processo_DataHoraAbertura": "",
        "Processo_Titulo": "",
        "Processo_OutroNumero": "",
        "Processo_ChaveAcesso": "",
        "Processo_ModalidadeMeioId": "",
        "Processo_ModalidadeMeioValor": "",
        "Processo_SetorAtualId": "",
        "Processo_SetorAtualSigla": "",
        "Processo_SetorAtualNome": "",
        "Processo_SetorEspecieId": "",
        "Processo_SetorEspecieNome": "",
        "Processo_UnidadeId": "",
        "Processo_UnidadeSigla": "",
        "Processo_UnidadeNome": "",
        "Processo_AcessoRestrito": "",
        "Processo_HasBookmark": "",
        "Processo_HasFundamentacaoRestricao": "",
        **_campos_interessados(
            [],
            status_consulta="Não consultado",
            detalhe_erro="O processo não estava disponível para consultar interessados.",
        ),
        "Processo_CriadoEm": "",
        "Processo_AtualizadoEm": "",
    }


def consultar_interessados_por_processo(
    cliente: ClienteSapiens,
    processo_id: Any,
) -> Dict[str, Any]:
    """Consulta a capa do processo e classifica os interessados por polo."""
    processo_id_normalizado = _normalizar_id(processo_id)
    if not processo_id_normalizado or not processo_id_normalizado.isdigit():
        return _campos_interessados(
            [],
            status_consulta="ID de processo inválido",
            detalhe_erro="Não foi possível consultar os polos sem uma ID de processo válida.",
        )

    limite = 100
    offset = 0
    entidades_acumuladas: List[Dict[str, Any]] = []
    total_api: Optional[int] = None

    while True:
        params = {
            "where": json.dumps(
                {"processo.id": f"eq:{int(processo_id_normalizado)}"},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            "limit": limite,
            "offset": offset,
            "order": json.dumps({}, separators=(",", ":")),
            "populate": json.dumps(
                INTERESSADO_POPULATE,
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            "context": json.dumps({}, separators=(",", ":")),
        }

        try:
            resp = cliente.get(
                URL_INTERESSADO,
                params=params,
                descricao=(
                    "consulta dos interessados/polos do processo "
                    f"{processo_id_normalizado}"
                ),
            )
        except Exception as ex:
            return _campos_interessados(
                entidades_acumuladas,
                status_consulta="Erro",
                detalhe_erro=str(ex),
            )

        if resp.status_code != 200:
            return _campos_interessados(
                entidades_acumuladas,
                status_consulta=f"Erro HTTP {resp.status_code}",
                detalhe_erro=_texto_erro_resposta(resp),
            )

        try:
            dados = resp.json()
        except Exception as ex:
            return _campos_interessados(
                entidades_acumuladas,
                status_consulta="JSON inválido",
                detalhe_erro=str(ex),
            )

        entidades = dados.get("entities") if isinstance(dados, dict) else None
        if not isinstance(entidades, list):
            return _campos_interessados(
                entidades_acumuladas,
                status_consulta="Resposta inválida",
                detalhe_erro="O endpoint de interessados não retornou a lista 'entities'.",
            )

        entidades_acumuladas.extend(entidades)
        total_api = dados.get("total", total_api) if isinstance(dados, dict) else total_api

        if not entidades:
            break

        if total_api is not None:
            try:
                if len(entidades_acumuladas) >= int(total_api):
                    break
            except (TypeError, ValueError):
                pass

        if len(entidades) < limite:
            break

        offset += limite

    if not entidades_acumuladas:
        return _campos_interessados(
            [],
            status_consulta="Não encontrado",
            detalhe_erro="Nenhum interessado foi retornado para o processo.",
        )

    return _campos_interessados(
        entidades_acumuladas,
        status_consulta="Sucesso",
        detalhe_erro="",
    )


def achatar_processo(
    data: dict,
    campos_interessados: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    especie = data.get("especieProcesso") or {}
    genero = especie.get("generoProcesso") or {}
    modalidade = data.get("modalidadeMeio") or {}
    setor = data.get("setorAtual") or {}
    especie_setor = setor.get("especieSetor") or {}
    unidade = setor.get("unidade") or {}

    if campos_interessados is None:
        campos_interessados = _campos_interessados(
            data.get("interessados") or [],
            status_consulta="Fallback sem modalidade",
            detalhe_erro=(
                "Os interessados vieram no retorno do processo, mas sem garantia "
                "de classificação por polo."
            ),
        )

    status_interessados = str(
        campos_interessados.get("Processo_InteressadosStatusConsulta") or ""
    )
    status_processo = "Sucesso" if status_interessados == "Sucesso" else "Parcial"
    detalhe_processo = ""
    if status_interessados != "Sucesso":
        detalhe_processo = (
            "Processo localizado, mas a consulta/classificação dos interessados "
            f"não foi concluída: {status_interessados}. "
            + str(
                campos_interessados.get("Processo_InteressadosDetalheErro") or ""
            )
        ).strip()

    return {
        "Processo_StatusConsulta": status_processo,
        "Processo_DetalheErro": detalhe_processo,
        "Processo_Id": data.get("id"),
        "Processo_UUID": data.get("uuid"),
        "Processo_NUP": data.get("NUP"),
        "Processo_NUPFormatado": data.get("NUPFormatado"),
        "Processo_UnidadeArquivistica": data.get("unidadeArquivistica"),
        "Processo_TipoProtocolo": data.get("tipoProtocolo"),
        "Processo_ValorEconomico": data.get("valorEconomico"),
        "Processo_SemValorEconomico": data.get("semValorEconomico"),
        "Processo_ProtocoloEletronico": data.get("protocoloEletronico"),
        "Processo_EspecieId": especie.get("id"),
        "Processo_EspecieNome": especie.get("nome"),
        "Processo_EspecieDescricao": especie.get("descricao"),
        "Processo_GeneroId": genero.get("id"),
        "Processo_GeneroNome": genero.get("nome"),
        "Processo_VisibilidadeExterna": data.get("visibilidadeExterna"),
        "Processo_DataHoraAbertura": data.get("dataHoraAbertura"),
        "Processo_Titulo": data.get("titulo"),
        "Processo_OutroNumero": data.get("outroNumero"),
        "Processo_ChaveAcesso": data.get("chaveAcesso"),
        "Processo_ModalidadeMeioId": modalidade.get("id"),
        "Processo_ModalidadeMeioValor": modalidade.get("valor"),
        "Processo_SetorAtualId": setor.get("id"),
        "Processo_SetorAtualSigla": setor.get("sigla"),
        "Processo_SetorAtualNome": setor.get("nome"),
        "Processo_SetorEspecieId": especie_setor.get("id"),
        "Processo_SetorEspecieNome": especie_setor.get("nome"),
        "Processo_UnidadeId": unidade.get("id"),
        "Processo_UnidadeSigla": unidade.get("sigla"),
        "Processo_UnidadeNome": unidade.get("nome"),
        "Processo_AcessoRestrito": data.get("acessoRestrito"),
        "Processo_HasBookmark": data.get("hasBookmark"),
        "Processo_HasFundamentacaoRestricao": data.get("hasFundamentacaoRestricao"),
        **campos_interessados,
        "Processo_CriadoEm": data.get("criadoEm"),
        "Processo_AtualizadoEm": data.get("atualizadoEm"),
    }


def consultar_processo_por_nup(
    cliente: ClienteSapiens,
    nup: str,
) -> Dict[str, Any]:
    nup_limpo = _limpar_nup(nup)
    if not nup_limpo:
        return _processo_vazio("NUP inválido", "O NUP está vazio ou não possui números.")

    params = {
        "where": json.dumps(
            {"andX": [{"NUP": f"like:{nup_limpo}%"}]},
            ensure_ascii=False,
        ),
        "limit": 30,
        "offset": 0,
        "order": "{}",
        "populate": json.dumps(PROCESSO_POPULATE),
        "context": json.dumps({"modulo": "administrativo"}),
    }

    try:
        resp = cliente.get(
            URL_PROCESSO,
            params=params,
            descricao=f"consulta do processo pelo NUP {nup_limpo}",
        )
    except Exception as ex:
        return _processo_vazio("Erro", str(ex))

    if resp.status_code != 200:
        return _processo_vazio(
            f"Erro HTTP {resp.status_code}",
            _texto_erro_resposta(resp),
        )

    try:
        dados = resp.json()
    except Exception as ex:
        return _processo_vazio("JSON inválido", str(ex))

    entidades = dados.get("entities") if isinstance(dados, dict) else None
    if not isinstance(entidades, list) or not entidades:
        return _processo_vazio("Não encontrado", "Nenhum processo retornado para o NUP.")

    entidade_exata = None
    for entidade in entidades:
        if _limpar_nup(entidade.get("NUP")) == nup_limpo:
            entidade_exata = entidade
            break

    processo = entidade_exata or entidades[0]
    campos_interessados = consultar_interessados_por_processo(
        cliente,
        processo.get("id"),
    )

    # Se a consulta específica falhar, preserva os interessados do retorno do
    # processo somente nas colunas agregadas/JSON. Como esse fallback não traz
    # modalidade confiável, Interessado1/2 permanecem vazios para não inverter polos.
    if (
        campos_interessados.get("Processo_InteressadosStatusConsulta") != "Sucesso"
        and isinstance(processo.get("interessados"), list)
        and processo.get("interessados")
    ):
        status_original = str(
            campos_interessados.get("Processo_InteressadosStatusConsulta") or "Erro"
        )
        detalhe_original = str(
            campos_interessados.get("Processo_InteressadosDetalheErro") or ""
        )
        campos_interessados = _campos_interessados(
            processo.get("interessados"),
            status_consulta=status_original,
            detalhe_erro=(
                detalhe_original
                + " Fallback aplicado com interessados sem modalidade; "
                "os campos Interessado1/Interessado2 não foram preenchidos."
            ).strip(),
        )

    return achatar_processo(
        processo,
        campos_interessados=campos_interessados,
    )


# ==========================================================
# TAREFA POR ID
# ==========================================================
TAREFA_POPULATE = [
    "especieTarefa",
    "usuarioResponsavel",
    "usuarioResponsavel.colaborador",
    "setorResponsavel",
    "setorResponsavel.especieSetor",
    "setorResponsavel.unidade",
]


def _tarefa_vazia(status: str, detalhe: str = "") -> Dict[str, Any]:
    return {
        "Tarefa_StatusConsulta": status,
        "Tarefa_DetalheErro": detalhe,
        "Tarefa_Id": "",
        "Tarefa_UUID": "",
        "Tarefa_Urgente": "",
        "Tarefa_DataHoraInicioPrazo": "",
        "Tarefa_DataHoraFinalPrazo": "",
        "Tarefa_Observacao": "",
        "Tarefa_Locked": "",
        "Tarefa_RestartEsteiraVisivel": "",
        "Tarefa_NaoElegivelRestartEsteira": "",
        "Tarefa_DataHoraDistribuicao": "",
        "Tarefa_EspecieId": "",
        "Tarefa_EspecieNome": "",
        "Tarefa_EspecieDescricao": "",
        "Tarefa_UsuarioId": "",
        "Tarefa_UsuarioUUID": "",
        "Tarefa_UsuarioUsername": "",
        "Tarefa_UsuarioNome": "",
        "Tarefa_UsuarioEmail": "",
        "Tarefa_UsuarioEnabled": "",
        "Tarefa_UsuarioNivelAcesso": "",
        "Tarefa_UsuarioValidado": "",
        "Tarefa_UsuarioReset": "",
        "Tarefa_UsuarioDisponivel": "",
        "Tarefa_UsuarioLastLogin": "",
        "Tarefa_ColaboradorId": "",
        "Tarefa_ColaboradorUUID": "",
        "Tarefa_ColaboradorAtivo": "",
        "Tarefa_SetorResponsavelId": "",
        "Tarefa_SetorResponsavelSigla": "",
        "Tarefa_SetorResponsavelNome": "",
        "Tarefa_UnidadeId": "",
        "Tarefa_UnidadeSigla": "",
        "Tarefa_UnidadeNome": "",
        "Tarefa_Redistribuida": "",
        "Tarefa_DistribuicaoAutomatica": "",
        "Tarefa_LivreBalanceamento": "",
        "Tarefa_TipoDistribuicao": "",
        "Tarefa_IsRelevante": "",
        "Tarefa_CriadoEm": "",
        "Tarefa_AtualizadoEm": "",
    }


def achatar_tarefa(data: dict) -> Dict[str, Any]:
    especie = data.get("especieTarefa") or {}
    usuario = data.get("usuarioResponsavel") or {}
    colaborador = usuario.get("colaborador") or {}
    setor = data.get("setorResponsavel") or {}
    unidade = setor.get("unidade") or {}

    return {
        "Tarefa_StatusConsulta": "Sucesso",
        "Tarefa_DetalheErro": "",
        "Tarefa_Id": data.get("id"),
        "Tarefa_UUID": data.get("uuid"),
        "Tarefa_Urgente": data.get("urgente"),
        "Tarefa_DataHoraInicioPrazo": data.get("dataHoraInicioPrazo"),
        "Tarefa_DataHoraFinalPrazo": data.get("dataHoraFinalPrazo"),
        "Tarefa_Observacao": data.get("observacao"),
        "Tarefa_Locked": data.get("locked"),
        "Tarefa_RestartEsteiraVisivel": data.get("restartEsteiraVisivel"),
        "Tarefa_NaoElegivelRestartEsteira": data.get("naoElegivelRestartEsteira"),
        "Tarefa_DataHoraDistribuicao": data.get("dataHoraDistribuicao"),
        "Tarefa_EspecieId": especie.get("id"),
        "Tarefa_EspecieNome": especie.get("nome"),
        "Tarefa_EspecieDescricao": especie.get("descricao"),
        "Tarefa_UsuarioId": usuario.get("id"),
        "Tarefa_UsuarioUUID": usuario.get("uuid"),
        "Tarefa_UsuarioUsername": usuario.get("username"),
        "Tarefa_UsuarioNome": usuario.get("nome"),
        "Tarefa_UsuarioEmail": usuario.get("email"),
        "Tarefa_UsuarioEnabled": usuario.get("enabled"),
        "Tarefa_UsuarioNivelAcesso": usuario.get("nivelAcesso"),
        "Tarefa_UsuarioValidado": usuario.get("validado"),
        "Tarefa_UsuarioReset": usuario.get("reset"),
        "Tarefa_UsuarioDisponivel": usuario.get("isDisponivel"),
        "Tarefa_UsuarioLastLogin": usuario.get("lastLogin"),
        "Tarefa_ColaboradorId": colaborador.get("id"),
        "Tarefa_ColaboradorUUID": colaborador.get("uuid"),
        "Tarefa_ColaboradorAtivo": colaborador.get("ativo"),
        "Tarefa_SetorResponsavelId": setor.get("id"),
        "Tarefa_SetorResponsavelSigla": setor.get("sigla"),
        "Tarefa_SetorResponsavelNome": setor.get("nome"),
        "Tarefa_UnidadeId": unidade.get("id"),
        "Tarefa_UnidadeSigla": unidade.get("sigla"),
        "Tarefa_UnidadeNome": unidade.get("nome"),
        "Tarefa_Redistribuida": data.get("redistribuida"),
        "Tarefa_DistribuicaoAutomatica": data.get("distribuicaoAutomatica"),
        "Tarefa_LivreBalanceamento": data.get("livreBalanceamento"),
        "Tarefa_TipoDistribuicao": data.get("tipoDistribuicao"),
        "Tarefa_IsRelevante": data.get("isRelevante"),
        "Tarefa_CriadoEm": data.get("criadoEm"),
        "Tarefa_AtualizadoEm": data.get("atualizadoEm"),
    }


def consultar_tarefa_por_id(
    cliente: ClienteSapiens,
    tarefa_id: str,
) -> Dict[str, Any]:
    tarefa_id = _normalizar_id(tarefa_id)
    if not tarefa_id or not tarefa_id.isdigit():
        return _tarefa_vazia("ID inválido", "O ID da tarefa está vazio ou não é numérico.")

    params = {
        "where": json.dumps({"id": f"eq:{int(tarefa_id)}"}),
        "limit": 1,
        "offset": 0,
        "order": json.dumps({"id": "DESC"}),
        "populate": json.dumps(TAREFA_POPULATE),
        "context": "{}",
    }

    try:
        resp = cliente.get(
            URL_TAREFA,
            params=params,
            descricao=f"consulta da tarefa {tarefa_id}",
        )
    except Exception as ex:
        return _tarefa_vazia("Erro", str(ex))

    if resp.status_code != 200:
        return _tarefa_vazia(
            f"Erro HTTP {resp.status_code}",
            _texto_erro_resposta(resp),
        )

    try:
        dados = resp.json()
    except Exception as ex:
        return _tarefa_vazia("JSON inválido", str(ex))

    entidades = dados.get("entities") if isinstance(dados, dict) else None
    if isinstance(entidades, list) and entidades:
        return achatar_tarefa(entidades[0])

    # Fallback para instalações que aceitam consulta direta /tarefa/{id}.
    try:
        resp_direta = cliente.get(
            f"{URL_TAREFA}/{int(tarefa_id)}",
            params={
                "populate": json.dumps(TAREFA_POPULATE),
                "context": "{}",
                "order": "{}",
            },
            descricao=f"consulta direta da tarefa {tarefa_id}",
        )
    except Exception as ex:
        return _tarefa_vazia("Não encontrada", str(ex))

    if resp_direta.status_code != 200:
        return _tarefa_vazia(
            "Não encontrada",
            _texto_erro_resposta(resp_direta),
        )

    try:
        dados_diretos = resp_direta.json()
    except Exception as ex:
        return _tarefa_vazia("JSON inválido", str(ex))

    if isinstance(dados_diretos, dict) and dados_diretos.get("id"):
        return achatar_tarefa(dados_diretos)

    return _tarefa_vazia("Não encontrada", "Nenhuma tarefa retornada para o ID.")


# ==========================================================
# VARREDURA INTEGRAL COM CHECKPOINT E RETOMADA
# ==========================================================
def executar_varredura_nucred(
    caminho_csv_entrada: str,
    caminho_csv_saida: str,
    token: str,
    token_provider: TokenProvider = None,
    token_refresher: TokenRefresher = None,
    log: LogFn = None,
    progresso: ProgressFn = None,
    retomar: bool = True,
    especies_selecionadas: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """
    Enriquece todas as linhas do CSV NUCRED com:
      1. dados do processo localizado pelo NUP;
      2. interessados consultados pela ID do processo e classificados por polo;
      3. dados da tarefa localizada pelo campo Id.

    Regra das colunas principais:
      - Processo_Interessado1_* = primeiro interessado do POLO PASSIVO;
      - Processo_Interessado2_* = primeiro interessado do POLO ATIVO.

    Quando ``especies_selecionadas`` for informado, somente as linhas cuja
    coluna ``Especie`` estiver na seleção serão processadas. A previsão dinâmica
    e o percentual passam a considerar apenas esse subconjunto.

    Nenhuma falha individual interrompe a varredura. O erro fica registrado na
    própria linha e a execução continua. Um arquivo ``.parcial.csv`` é salvo a
    cada lote e usado para retomada automática.
    """
    if not os.path.exists(caminho_csv_entrada):
        raise FileNotFoundError(f"CSV de entrada não encontrado: {caminho_csv_entrada}")

    entrada = pd.read_csv(
        caminho_csv_entrada,
        sep=";",
        dtype=str,
        encoding="utf-8-sig",
        keep_default_na=False,
    )

    total_relatorio = len(entrada)
    especies_exibicao: List[str] = []
    especies_normalizadas = set()

    if especies_selecionadas is not None:
        if "Especie" not in entrada.columns:
            raise ValueError(
                "O CSV de entrada não possui a coluna 'Especie', necessária para o filtro."
            )

        for especie in especies_selecionadas:
            texto = re.sub(r"\s+", " ", str(especie or "").strip())
            normalizada = _normalizar_especie(texto)
            if normalizada not in especies_normalizadas:
                especies_normalizadas.add(normalizada)
                especies_exibicao.append(texto)

        if not especies_normalizadas:
            raise ValueError("Selecione pelo menos uma espécie para iniciar a varredura.")

        mascara = entrada["Especie"].map(_normalizar_especie).isin(especies_normalizadas)
        entrada = entrada.loc[mascara].copy()

        _log(
            log,
            f"🎯 Filtro de espécies aplicado: {_fmt_numero(len(entrada))} de "
            f"{_fmt_numero(total_relatorio)} tarefas serão processadas.",
        )
        _log(
            log,
            "📌 Espécies selecionadas: "
            + " | ".join(especie or "(SEM ESPÉCIE INFORMADA)" for especie in especies_exibicao),
        )

    faltantes = [coluna for coluna in ("Id", "NUP") if coluna not in entrada.columns]
    if faltantes:
        raise ValueError(
            "O CSV de entrada não contém as colunas obrigatórias: "
            + ", ".join(faltantes)
        )

    if "SetorId" in entrada.columns:
        setores = entrada["SetorId"].astype(str).str.strip()
        linhas_outros_setores = setores.ne(str(SETOR_NUCRED_ID))
        if linhas_outros_setores.any():
            raise ValueError(
                "A varredura detalhada só pode receber o CSV exclusivo do setor "
                f"NUCRED ({SETOR_NUCRED_ID})."
            )

    entrada = entrada.reset_index(drop=True)
    filtro_serializado = json.dumps(
        sorted(especies_normalizadas),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    filtro_hash = (
        hashlib.sha256(filtro_serializado.encode("utf-8")).hexdigest()[:16]
        if especies_selecionadas is not None
        else "TODAS"
    )
    entrada["Varredura_FiltroEspecies"] = " | ".join(
        especie or "(SEM ESPÉCIE INFORMADA)" for especie in especies_exibicao
    ) if especies_selecionadas is not None else "TODAS"
    entrada["Varredura_FiltroHash"] = filtro_hash
    entrada["Varredura_Chave"] = [
        f"{indice}|{_normalizar_id(linha.get('Id'))}|{_limpar_nup(linha.get('NUP'))}"
        for indice, linha in entrada.iterrows()
    ]

    total = len(entrada)
    if total == 0:
        raise RuntimeError("O CSV NUCRED não possui tarefas para varredura.")

    caminho_checkpoint = caminho_csv_saida + ".parcial.csv"
    concluidos: Dict[str, Dict[str, Any]] = {}
    resultados = []
    cache_processos: Dict[str, Dict[str, Any]] = {}

    if retomar and os.path.exists(caminho_checkpoint):
        try:
            parcial = pd.read_csv(
                caminho_checkpoint,
                sep=";",
                dtype=str,
                encoding="utf-8-sig",
                keep_default_na=False,
            )
            colunas_checkpoint_obrigatorias = {
                "Varredura_Chave",
                "Processo_InteressadosQuantidade",
                "Processo_InteressadosStatusConsulta",
                "Processo_InteressadosJSON",
                "Processo_Interessado1_Polo",
                "Processo_Interessado1_ModalidadeId",
                "Processo_Interessado2_Polo",
                "Processo_Interessado2_ModalidadeId",
                "Varredura_Versao",
                "Varredura_FiltroHash",
            }
            checkpoint_compativel = (
                colunas_checkpoint_obrigatorias.issubset(set(parcial.columns))
                and parcial["Varredura_Versao"].astype(str).eq(VERSAO_VARREDURA).all()
                and parcial["Varredura_FiltroHash"].astype(str).eq(filtro_hash).all()
            )
            if checkpoint_compativel:
                concluidos = {
                    str(linha["Varredura_Chave"]): linha.to_dict()
                    for _, linha in parcial.iterrows()
                }
                for linha in concluidos.values():
                    nup_cache = _limpar_nup(linha.get("NUP"))
                    if nup_cache and linha.get("Processo_StatusConsulta"):
                        cache_processos.setdefault(
                            nup_cache,
                            {
                                chave: valor
                                for chave, valor in linha.items()
                                if chave.startswith("Processo_")
                            },
                        )
                _log(
                    log,
                    f"♻️ Retomada localizada: {_fmt_numero(len(concluidos))} "
                    "linhas já processadas.",
                )
            else:
                _log(
                    log,
                    "ℹ️ Checkpoint incompatível ignorado. A versão ou o filtro "
                    "de espécies é diferente da execução atual.",
                )
        except Exception as ex:
            _log(log, f"⚠️ Checkpoint anterior ignorado por estar inválido: {ex}")
            concluidos = {}
            cache_processos = {}

    def salvar_checkpoint_bloqueio() -> None:
        if not resultados:
            return
        parcial_df = pd.DataFrame(resultados)
        _salvar_csv_atomico(parcial_df, caminho_checkpoint)
        _log(
            log,
            f"💾 Checkpoint preventivo salvo com {_fmt_numero(len(resultados))} linhas.",
        )

    cliente = ClienteSapiens(
        token=token,
        token_provider=token_provider,
        token_refresher=token_refresher,
        on_block=salvar_checkpoint_bloqueio,
        progresso=progresso,
        log=log,
    )

    retomados_total = len(concluidos)
    novos_processados = 0
    inicio_execucao = time.monotonic()
    ultima_emissao_progresso = 0.0
    duracoes_recentes = deque(maxlen=max(5, JANELA_MEDIA_DURACAO))

    def emitir_progresso_varredura(
        *,
        forcar: bool = False,
        fase: str = "processando",
        mensagem: Optional[str] = None,
    ) -> None:
        nonlocal ultima_emissao_progresso

        agora_monotonic = time.monotonic()
        if (
            not forcar
            and agora_monotonic - ultima_emissao_progresso
            < max(0.2, INTERVALO_PROGRESSO_SEGUNDOS)
        ):
            return

        ultima_emissao_progresso = agora_monotonic
        processados = min(total, retomados_total + novos_processados)
        restantes = max(0, total - processados)
        percentual = (processados / total * 100.0) if total else 100.0
        decorrido = max(0.0, agora_monotonic - inicio_execucao)

        media_segundos = None
        velocidade_linhas_min = None
        eta_segundos = None
        previsao_termino = None

        if len(duracoes_recentes) >= 3:
            media_segundos = sum(duracoes_recentes) / len(duracoes_recentes)
            if media_segundos > 0:
                velocidade_linhas_min = 60.0 / media_segundos
                eta_segundos = media_segundos * restantes
                previsao_termino = (
                    datetime.now() + timedelta(seconds=eta_segundos)
                ).strftime("%d/%m/%Y %H:%M:%S")

        _emitir_progresso(
            progresso,
            {
                "fase": fase,
                "mensagem": mensagem or "Consultando processos e tarefas do NUCRED.",
                "processados": processados,
                "total": total,
                "restantes": restantes,
                "percentual": percentual,
                "retomados": retomados_total,
                "novos_processados": novos_processados,
                "tempo_decorrido_segundos": decorrido,
                "media_segundos_linha": media_segundos,
                "velocidade_linhas_min": velocidade_linhas_min,
                "eta_segundos": eta_segundos,
                "previsao_termino": previsao_termino,
            },
        )

    emitir_progresso_varredura(
        forcar=True,
        fase="iniciando",
        mensagem=(
            f"Preparando a varredura de {_fmt_numero(total)} tarefas"
            + (
                f"; {_fmt_numero(retomados_total)} recuperadas do checkpoint."
                if retomados_total
                else "."
            )
        ),
    )

    _log(
        log,
        f"🔍 Iniciando varredura NUCRED de {_fmt_numero(total)} tarefas"
        + (
            f" selecionadas entre {_fmt_numero(total_relatorio)} do relatório."
            if especies_selecionadas is not None
            else "."
        ),
    )
    _log(
        log,
        "ℹ️ Cada NUP será enriquecido com o processo, os interessados classificados por polo e a tarefa pelo Id.",
    )

    try:
        for indice, linha in entrada.iterrows():
            original = linha.to_dict()
            chave = str(original["Varredura_Chave"])

            if chave in concluidos:
                resultados.append(concluidos[chave])
                continue

            inicio_linha = time.monotonic()
            tarefa_id = _normalizar_id(original.get("Id"))
            nup = _limpar_nup(original.get("NUP"))

            if nup in cache_processos:
                dados_processo = cache_processos[nup].copy()
            else:
                dados_processo = consultar_processo_por_nup(cliente, nup)
                cache_processos[nup] = dados_processo.copy()

            dados_tarefa = consultar_tarefa_por_id(cliente, tarefa_id)

            status_processo = str(dados_processo.get("Processo_StatusConsulta") or "")
            status_tarefa = str(dados_tarefa.get("Tarefa_StatusConsulta") or "")

            registro = {
                **original,
                **dados_processo,
                **dados_tarefa,
                "Varredura_Indice": str(indice + 1),
                "Varredura_DataHora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "Varredura_Versao": VERSAO_VARREDURA,
                "Varredura_StatusGeral": _status_geral(status_processo, status_tarefa),
            }
            resultados.append(registro)
            novos_processados += 1
            duracoes_recentes.append(max(0.001, time.monotonic() - inicio_linha))

            processados = len(resultados)
            processados_progresso = min(total, retomados_total + novos_processados)
            if processados % INTERVALO_CHECKPOINT == 0 or processados == total:
                parcial_df = pd.DataFrame(resultados)
                _salvar_csv_atomico(parcial_df, caminho_checkpoint)

            emitir_progresso_varredura(
                forcar=(processados_progresso == total),
                fase="processando",
                mensagem=(
                    f"Consultando processo do NUP e tarefa pelo Id "
                    f"({_fmt_numero(processados_progresso)}/{_fmt_numero(total)})."
                ),
            )

            if processados_progresso % INTERVALO_LOG == 0 or processados_progresso == total:
                _log(
                    log,
                    f"🔄 Varredura NUCRED: {_fmt_numero(processados_progresso)}/"
                    f"{_fmt_numero(total)} linhas processadas.",
                )

    finally:
        cliente.fechar()

    df_final = pd.DataFrame(resultados)

    if len(df_final) != total:
        raise RuntimeError(
            f"Falha de integridade: esperado {total} linhas, "
            f"mas a varredura reuniu {len(df_final)}."
        )

    # Restaura a ordem original, inclusive quando houve retomada.
    df_final["Varredura_Indice"] = pd.to_numeric(
        df_final["Varredura_Indice"],
        errors="coerce",
    )
    df_final = df_final.sort_values("Varredura_Indice", kind="stable").reset_index(drop=True)
    df_final["Varredura_Indice"] = df_final["Varredura_Indice"].astype("Int64").astype(str)

    _salvar_csv_atomico(df_final, caminho_csv_saida)

    validacao = pd.read_csv(
        caminho_csv_saida,
        sep=";",
        dtype=str,
        encoding="utf-8-sig",
        keep_default_na=False,
    )

    if len(validacao) != total:
        raise RuntimeError(
            f"CSV final incompleto: esperado {total}, salvo {len(validacao)}."
        )

    for posicao in (0, total - 1):
        if (
            _normalizar_id(validacao.iloc[posicao].get("Id"))
            != _normalizar_id(entrada.iloc[posicao].get("Id"))
            or _limpar_nup(validacao.iloc[posicao].get("NUP"))
            != _limpar_nup(entrada.iloc[posicao].get("NUP"))
        ):
            raise RuntimeError(
                "Falha de integridade: o primeiro ou o último registro do CSV "
                "detalhado não coincide com o relatório NUCRED."
            )

    if os.path.exists(caminho_checkpoint):
        try:
            os.remove(caminho_checkpoint)
        except OSError:
            pass

    sucessos = int((validacao["Varredura_StatusGeral"] == "Sucesso").sum())
    parciais = int((validacao["Varredura_StatusGeral"] == "Parcial").sum())
    erros = int((validacao["Varredura_StatusGeral"] == "Erro").sum())
    tempo_total_segundos = max(0.0, time.monotonic() - inicio_execucao)

    novos_processados = max(novos_processados, total - retomados_total)
    emitir_progresso_varredura(
        forcar=True,
        fase="concluido",
        mensagem="Varredura NUCRED concluída e CSV validado.",
    )

    _log(
        log,
        f"✅ Varredura NUCRED concluída e validada com {_fmt_numero(total)} linhas.",
    )
    _log(
        log,
        f"📊 Resultado: {_fmt_numero(sucessos)} sucessos, "
        f"{_fmt_numero(parciais)} parciais e {_fmt_numero(erros)} erros.",
    )
    _log(log, f"📁 CSV detalhado salvo em: {caminho_csv_saida}")

    return {
        "arquivo_csv": caminho_csv_saida,
        "quantidade_registros": total,
        "sucessos": sucessos,
        "parciais": parciais,
        "erros": erros,
        "quantidade_nups_unicos": len(cache_processos),
        "tempo_total_segundos": tempo_total_segundos,
        "retomados_checkpoint": retomados_total,
        "quantidade_registros_relatorio": total_relatorio,
        "quantidade_registros_filtrados": total,
        "especies_selecionadas": especies_exibicao,
        "filtro_hash": filtro_hash,
    }
