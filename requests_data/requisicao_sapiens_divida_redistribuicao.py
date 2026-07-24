# ==========================================================
# REQUISIÇÕES - SUPER SAPIENS DÍVIDA
# REDISTRIBUIÇÃO SEGURA DE CRÉDITOS POR USUÁRIO POST-IT
# ==========================================================
from __future__ import annotations

import hashlib
import json
import math
import os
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
URL_CREDITO = f"{BACKEND}/v1/divida/credito"

UNIDADE_ORIGEM_ID = 3541
UNIDADE_DESTINO_ID = 20190
STATUS_ALVO = "ANÁLISE PARA INSCRIÇÃO/VALIDAÇÃO"

USUARIOS_POSTIT_PADRAO = [
    "ARTHUR MOREIRA ALVES DE SOUZA",
    "LUIZA ALVES DA CRUZ",
    "RAIANA TEIXEIRA DE SOUSA",
    "SABRINA NERES CARVALHO",
    "YAN GABRIEL TAVARES RODRIGUES"
]

TIMEOUT_REQUEST = 60
MAX_TENTATIVAS_LEITURA = 5
MAX_TENTATIVAS_PATCH = 4
PAUSA_ENTRE_REQUESTS = 0.25
PAUSA_BLOQUEIO_PADRAO = 8
LIMITE_PAGINA = 500
JANELA_MEDIA_DURACAO = 40

PALAVRA_CONFIRMACAO_REDISTRIBUICAO = "redistribuir"

POPULATE_CREDITO = [
    "devedorPrincipal",
    "faseAtual",
    "faseAtual.especieStatus",
    "especieStatusAtual",
    "especieCredito",
    "unidadeResponsavel",
]

COLUNAS_CREDITOS_VARREDURA = [
    "UsuarioPostItConsulta",
    "OrdemUsuario",
    "CreditoID",
    "NumeroCredito",
    "NumeroCreditoSistemaOriginario",
    "ValorOriginario",
    "DevedorDocumento",
    "DevedorNome",
    "PostIt",
    "FaseAtual",
    "EspecieStatusAtual",
    "SituacaoFase",
    "EspecieCredito",
    "UnidadeResponsavelID",
    "UnidadeResponsavelNome",
    "CriadoEm",
    "AtualizadoEm",
    "Elegivel",
    "MotivoInelegivel",
    "DuplicadoEntreUsuarios",
    "UsuariosConflitantes",
]

COLUNAS_RESUMO_USUARIOS = [
    "UsuarioPostIt",
    "TotalEncontrado",
    "TotalElegivel",
    "TotalInelegivel",
    "ValorOriginarioElegivel",
]

COLUNAS_LOG_VARREDURA = [
    "DataHora",
    "Etapa",
    "UsuarioPostIt",
    "Offset",
    "QuantidadePagina",
    "TotalAPI",
    "Status",
    "Mensagem",
    "HTTPStatus",
    "DuracaoSegundos",
]

COLUNAS_LOG_EXECUCAO = [
    "DataHora",
    "Ordem",
    "UsuarioPostIt",
    "CreditoID",
    "NumeroCredito",
    "NumeroCreditoSistemaOriginario",
    "DevedorDocumento",
    "DevedorNome",
    "ValorOriginario",
    "Status",
    "Etapa",
    "Mensagem",
    "HTTPStatus",
    "UnidadeAntes",
    "UnidadeDepois",
    "PostItAntes",
    "EspecieStatusAntes",
    "NumeroCreditoResponse",
    "NumeroOrigemResponse",
    "ValorOriginarioResponse",
    "PostItResponse",
    "AtualizadoEmResponse",
    "RespostaResumo",
    "DuracaoSegundos",
]

LogFn = Optional[Callable[[str], None]]
ProgressFn = Optional[Callable[[Dict[str, Any]], None]]
CheckpointFn = Optional[Callable[[Dict[str, Any]], None]]


class RedistribuicaoInterrompida(RuntimeError):
    pass


class ErroRedistribuicao(RuntimeError):
    def __init__(
        self,
        mensagem: str,
        status_code: Optional[int] = None,
        resposta: str = "",
        ambiguo: bool = False,
    ) -> None:
        super().__init__(mensagem)
        self.status_code = status_code
        self.resposta = resposta
        self.ambiguo = ambiguo


# ==========================================================
# HELPERS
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


def _texto_sem_acentos(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    return "".join(ch for ch in texto if not unicodedata.combining(ch))


def _normalizar_texto(valor: Any) -> str:
    return re.sub(r"\s+", " ", _texto_sem_acentos(valor).strip()).casefold()


def normalizar_usuarios_postit(valor: str | Iterable[Any]) -> List[str]:
    if isinstance(valor, str):
        partes = re.split(r"[\n\r;]+", valor)
    else:
        partes = list(valor or [])

    usuarios: List[str] = []
    vistos = set()
    for item in partes:
        nome = re.sub(r"\s+", " ", str(item or "").strip())
        if not nome:
            continue
        chave = _normalizar_texto(nome)
        if chave in vistos:
            continue
        vistos.add(chave)
        usuarios.append(nome.upper())

    if not usuarios:
        raise ValueError("Informe ao menos um USUARIO_POSTIT para a varredura.")
    if len(usuarios) > 50:
        raise ValueError("Informe no máximo 50 usuários por varredura.")
    return usuarios


def confirmacao_redistribuicao_valida(valor: Any) -> bool:
    return str(valor or "").strip().casefold() == PALAVRA_CONFIRMACAO_REDISTRIBUICAO


def _valor(objeto: Any, *caminho: str) -> Any:
    atual = objeto
    for chave in caminho:
        if not isinstance(atual, dict):
            return None
        atual = atual.get(chave)
    return atual


def _id_entidade(valor: Any) -> Optional[int]:
    if isinstance(valor, dict):
        valor = valor.get("id")
    try:
        if valor is None or isinstance(valor, bool):
            return None
        numero = int(float(str(valor).strip()))
        return numero if numero > 0 else None
    except Exception:
        return None


def _descricao_entidade(valor: Any) -> str:
    if isinstance(valor, dict):
        for chave in ("nome", "descricao", "valor", "sigla"):
            if valor.get(chave) not in (None, ""):
                return str(valor.get(chave)).strip()
    return str(valor or "").strip()


def _credito_id(valor: Any) -> int:
    if valor is None or isinstance(valor, bool):
        raise ValueError("CreditoID inválido.")
    if isinstance(valor, int):
        numero = valor
    elif isinstance(valor, float):
        if not math.isfinite(valor) or not valor.is_integer():
            raise ValueError(f"CreditoID deve ser inteiro: {valor}.")
        numero = int(valor)
    else:
        texto = str(valor).strip()
        if re.fullmatch(r"\d+\.0", texto):
            texto = texto[:-2]
        if not re.fullmatch(r"\d+", texto):
            raise ValueError(f"CreditoID inválido: {valor}.")
        numero = int(texto)
    if numero <= 0:
        raise ValueError("CreditoID deve ser maior que zero.")
    return numero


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
        raise RedistribuicaoInterrompida("Execução interrompida pelo usuário.")
    if not stop_event:
        time.sleep(segundos)


def _texto_resposta(resp: requests.Response, limite: int = 2500) -> str:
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


def _headers(token: str) -> Dict[str, str]:
    return {
        "Accept": "application/json, text/plain, */*",
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Origin": "https://supersapiens.agu.gov.br",
        "Referer": "https://supersapiens.agu.gov.br/",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/150.0.0.0 Safari/537.36"
        ),
    }


def _params_credito(where: Optional[Dict[str, Any]] = None, limit: int = 1, offset: int = 0) -> Dict[str, str]:
    params = {
        "limit": str(int(limit)),
        "offset": str(int(offset)),
        "order": json.dumps({"criadoEm": "DESC"}, ensure_ascii=False, separators=(",", ":")),
        "populate": json.dumps(POPULATE_CREDITO, ensure_ascii=False, separators=(",", ":")),
        "context": json.dumps({}, separators=(",", ":")),
    }
    if where is not None:
        params["where"] = json.dumps(where, ensure_ascii=False, separators=(",", ":"))
    return params


def _normalizar_credito_entidade(entidade: Dict[str, Any], usuario_consulta: str, ordem: int) -> Dict[str, Any]:
    devedor = entidade.get("devedorPrincipal") or {}
    fase_atual = entidade.get("faseAtual") or {}
    especie_status = entidade.get("especieStatusAtual") or _valor(fase_atual, "especieStatus") or {}
    especie_credito = entidade.get("especieCredito") or {}
    unidade = entidade.get("unidadeResponsavel") or {}

    registro = {
        "UsuarioPostItConsulta": usuario_consulta,
        "OrdemUsuario": ordem,
        "CreditoID": entidade.get("id"),
        "NumeroCredito": entidade.get("numeroCredito"),
        "NumeroCreditoSistemaOriginario": entidade.get("numeroCreditoSistemaOriginario"),
        "ValorOriginario": entidade.get("valorOriginario"),
        "DevedorDocumento": devedor.get("numeroDocumentoPrincipal") if isinstance(devedor, dict) else "",
        "DevedorNome": devedor.get("nome") if isinstance(devedor, dict) else "",
        "PostIt": entidade.get("postIt"),
        "FaseAtual": _descricao_entidade(fase_atual),
        "EspecieStatusAtual": _descricao_entidade(especie_status),
        "SituacaoFase": entidade.get("situacaoFase"),
        "EspecieCredito": _descricao_entidade(especie_credito),
        "UnidadeResponsavelID": _id_entidade(unidade),
        "UnidadeResponsavelNome": _descricao_entidade(unidade),
        "CriadoEm": entidade.get("criadoEm"),
        "AtualizadoEm": entidade.get("atualizadoEm"),
        "Elegivel": True,
        "MotivoInelegivel": "",
        "DuplicadoEntreUsuarios": False,
        "UsuariosConflitantes": "",
    }
    motivos = []
    try:
        registro["CreditoID"] = _credito_id(registro["CreditoID"])
    except Exception as ex:
        motivos.append(str(ex))

    postit = str(registro.get("PostIt") or "")
    if _normalizar_texto(usuario_consulta) not in _normalizar_texto(postit):
        motivos.append("PostIt retornado não contém o usuário consultado.")

    unidade_id = registro.get("UnidadeResponsavelID")
    if unidade_id is not None and unidade_id != UNIDADE_ORIGEM_ID:
        motivos.append(
            f"Unidade atual divergente: {unidade_id}; esperado {UNIDADE_ORIGEM_ID}."
        )

    status_atual = str(registro.get("EspecieStatusAtual") or "").strip()
    if status_atual and _normalizar_texto(status_atual) != _normalizar_texto(STATUS_ALVO):
        motivos.append(f"Status atual divergente: {status_atual}.")

    registro["Elegivel"] = not motivos
    registro["MotivoInelegivel"] = " | ".join(motivos)
    return registro


def hash_snapshot_creditos(df_creditos: pd.DataFrame) -> str:
    if df_creditos is None or df_creditos.empty:
        return hashlib.sha256(b"").hexdigest()
    colunas = [
        "CreditoID",
        "UsuarioPostItConsulta",
        "PostIt",
        "Elegivel",
        "UnidadeResponsavelID",
        "EspecieStatusAtual",
        "NumeroCredito",
        "NumeroCreditoSistemaOriginario",
    ]
    base = df_creditos.copy()
    for coluna in colunas:
        if coluna not in base.columns:
            base[coluna] = ""
    linhas = (
        base[colunas]
        .fillna("")
        .astype(str)
        .sort_values(colunas, kind="stable")
        .to_dict(orient="records")
    )
    serializado = json.dumps(linhas, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serializado.encode("utf-8")).hexdigest()


# ==========================================================
# CLIENTE HTTP
# ==========================================================
class ClienteRedistribuicaoSapiens:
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
                permitir_login=False,
            )
        if novo:
            self.token = novo
            return True
        return False

    def _respeitar_intervalo(self) -> None:
        restante = PAUSA_ENTRE_REQUESTS - (time.monotonic() - self._ultima_request)
        if restante > 0:
            _esperar_com_parada(self.stop_event, restante)

    def _request_leitura(
        self,
        metodo: str,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        descricao: str,
    ) -> requests.Response:
        ultimo_erro: Optional[Exception] = None
        for tentativa in range(1, MAX_TENTATIVAS_LEITURA + 1):
            if self.stop_event.is_set():
                raise RedistribuicaoInterrompida("Execução interrompida pelo usuário.")
            self._sincronizar_token()
            self._respeitar_intervalo()
            try:
                resp = self.session.request(
                    metodo,
                    url,
                    headers=_headers(self.token),
                    params=params,
                    timeout=TIMEOUT_REQUEST,
                )
                self._ultima_request = time.monotonic()

                if resp.status_code == 200:
                    return resp

                if resp.status_code in (401, 403) and tentativa < MAX_TENTATIVAS_LEITURA:
                    _log(self.log, f"🔐 HTTP {resp.status_code} em {descricao}. Renovando token...")
                    if self._renovar_token():
                        continue

                if _parece_bloqueio_temporario(resp) and tentativa < MAX_TENTATIVAS_LEITURA:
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
                        f"🚧 Bloqueio temporário HTTP {resp.status_code} em {descricao}. "
                        f"Nova tentativa em {int(espera)}s.",
                    )
                    self._renovar_token()
                    _esperar_com_parada(self.stop_event, espera)
                    continue

                raise ErroRedistribuicao(
                    f"Falha em {descricao}. HTTP {resp.status_code}.",
                    status_code=resp.status_code,
                    resposta=_texto_resposta(resp),
                )

            except RedistribuicaoInterrompida:
                raise
            except ErroRedistribuicao:
                raise
            except requests.RequestException as ex:
                ultimo_erro = ex
                if tentativa >= MAX_TENTATIVAS_LEITURA:
                    break
                espera = min(3 * tentativa, 15)
                _log(self.log, f"⚠️ Falha de conexão em {descricao}: {ex}. Nova tentativa em {espera}s.")
                _esperar_com_parada(self.stop_event, espera)

        raise ErroRedistribuicao(
            f"Não foi possível concluir {descricao} após {MAX_TENTATIVAS_LEITURA} tentativas: {ultimo_erro}",
        )

    def varrer_usuario(
        self,
        usuario_postit: str,
        log_varredura: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        offset = 0
        coletados: List[Dict[str, Any]] = []
        total_api: Optional[int] = None
        ordem = 0

        while True:
            inicio_pagina = time.monotonic()
            where = {
                "unidadeResponsavel.id": f"eq:{UNIDADE_ORIGEM_ID}",
                "especieStatusAtual.nome": f"in:{STATUS_ALVO}",
                "postIt": f"like:%{usuario_postit}%",
            }
            resp = self._request_leitura(
                "GET",
                URL_CREDITO,
                params=_params_credito(where=where, limit=LIMITE_PAGINA, offset=offset),
                descricao=f"varredura do usuário {usuario_postit}, offset {offset}",
            )
            dados = resp.json() if resp.content else {}
            entidades = dados.get("entities", [])
            if not isinstance(entidades, list):
                raise ErroRedistribuicao(
                    f"Resposta inválida na varredura de {usuario_postit}: entities não é lista.",
                    resposta=json.dumps(dados, ensure_ascii=False)[:2500],
                )
            try:
                total_api = int(dados.get("total")) if dados.get("total") is not None else total_api
            except Exception:
                pass

            for entidade in entidades:
                ordem += 1
                coletados.append(_normalizar_credito_entidade(entidade, usuario_postit, ordem))

            duracao = time.monotonic() - inicio_pagina
            log_varredura.append(
                {
                    "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                    "Etapa": "VARREDURA_USUARIO",
                    "UsuarioPostIt": usuario_postit,
                    "Offset": offset,
                    "QuantidadePagina": len(entidades),
                    "TotalAPI": total_api if total_api is not None else "",
                    "Status": "SUCESSO",
                    "Mensagem": f"Página coletada: {len(entidades)} crédito(s).",
                    "HTTPStatus": resp.status_code,
                    "DuracaoSegundos": round(duracao, 3),
                }
            )
            _log(
                self.log,
                f"📦 {usuario_postit}: offset {offset}, +{len(entidades)}, "
                f"coletado {len(coletados)}/{total_api if total_api is not None else '?'}.",
            )

            if not entidades:
                break
            if total_api is not None and len(coletados) >= total_api:
                break
            if len(entidades) < LIMITE_PAGINA:
                break
            offset += LIMITE_PAGINA

        return coletados

    def consultar_credito_atual(self, credito_id: int) -> Dict[str, Any]:
        credito_id = _credito_id(credito_id)
        resp = self._request_leitura(
            "GET",
            f"{URL_CREDITO}/{credito_id}",
            params={
                "populate": json.dumps(POPULATE_CREDITO, ensure_ascii=False, separators=(",", ":")),
                "context": json.dumps({}, separators=(",", ":")),
            },
            descricao=f"revalidação do crédito {credito_id}",
        )
        dados = resp.json() if resp.content else {}
        return _normalizar_credito_entidade(dados, "REVALIDACAO", 1)

    @staticmethod
    def validar_revalidacao(registro_atual: Dict[str, Any], usuario_esperado: str) -> Tuple[bool, str]:
        motivos = []
        if _id_entidade(registro_atual.get("CreditoID")) is None:
            motivos.append("Crédito não retornado corretamente na revalidação.")

        unidade = registro_atual.get("UnidadeResponsavelID")
        if unidade != UNIDADE_ORIGEM_ID:
            motivos.append(f"Unidade atual {unidade}; esperada {UNIDADE_ORIGEM_ID}.")

        status_atual = str(registro_atual.get("EspecieStatusAtual") or "")
        if _normalizar_texto(status_atual) != _normalizar_texto(STATUS_ALVO):
            motivos.append(f"Status atual divergente: {status_atual or '(vazio)'}.")

        postit = str(registro_atual.get("PostIt") or "")
        if _normalizar_texto(usuario_esperado) not in _normalizar_texto(postit):
            motivos.append(
                f"PostIt atual não contém o usuário esperado {usuario_esperado}: {postit or '(vazio)'}."
            )

        return (not motivos, " | ".join(motivos))

    def _verificar_unidade_destino(self, credito_id: int) -> Tuple[Optional[bool], Dict[str, Any]]:
        try:
            atual = self.consultar_credito_atual(credito_id)
            unidade = atual.get("UnidadeResponsavelID")
            if unidade == UNIDADE_DESTINO_ID:
                return True, atual
            if unidade == UNIDADE_ORIGEM_ID:
                return False, atual
            return None, atual
        except Exception:
            return None, {}

    def redistribuir_credito(self, credito_id: int) -> Dict[str, Any]:
        credito_id = _credito_id(credito_id)
        url = f"{URL_CREDITO}/{credito_id}"
        params = {"populate": "[]", "context": "{}"}
        payload = {
            "unidadeResponsavel": UNIDADE_DESTINO_ID,
            "porCompetenciaTerritorial": None,
        }

        for tentativa in range(1, MAX_TENTATIVAS_PATCH + 1):
            if self.stop_event.is_set():
                raise RedistribuicaoInterrompida("Execução interrompida pelo usuário.")
            self._sincronizar_token()
            self._respeitar_intervalo()
            try:
                resp = self.session.patch(
                    url,
                    headers=_headers(self.token),
                    params=params,
                    json=payload,
                    timeout=TIMEOUT_REQUEST,
                )
                self._ultima_request = time.monotonic()

                if resp.status_code in (200, 201):
                    dados = resp.json() if resp.content else {}
                    unidade_resposta = _id_entidade(dados.get("unidadeResponsavel"))
                    return {
                        "http_status": resp.status_code,
                        "id": dados.get("id", credito_id),
                        "numeroCredito": dados.get("numeroCredito"),
                        "numeroCreditoSistemaOriginario": dados.get("numeroCreditoSistemaOriginario"),
                        "valorOriginario": dados.get("valorOriginario"),
                        "postIt": dados.get("postIt"),
                        "atualizadoEm": dados.get("atualizadoEm"),
                        "unidadeResponsavelID": unidade_resposta or UNIDADE_DESTINO_ID,
                        "resposta": dados,
                        "confirmado_por_consulta": False,
                    }

                if resp.status_code in (401, 403) and tentativa < MAX_TENTATIVAS_PATCH:
                    _log(self.log, f"🔐 HTTP {resp.status_code} no PATCH do crédito {credito_id}. Renovando token...")
                    if self._renovar_token():
                        continue

                if _parece_bloqueio_temporario(resp) and tentativa < MAX_TENTATIVAS_PATCH:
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
                        f"Nova tentativa em {int(espera)}s.",
                    )
                    self._renovar_token()
                    _esperar_com_parada(self.stop_event, espera)
                    continue

                raise ErroRedistribuicao(
                    f"Falha ao redistribuir o crédito {credito_id}. HTTP {resp.status_code}.",
                    status_code=resp.status_code,
                    resposta=_texto_resposta(resp),
                )

            except RedistribuicaoInterrompida:
                raise
            except ErroRedistribuicao:
                raise
            except requests.RequestException as ex:
                # O PATCH pode ter sido aplicado mesmo quando a resposta se perdeu.
                # Antes de qualquer repetição, consulta o estado atual pelo ID.
                confirmado, atual = self._verificar_unidade_destino(credito_id)
                if confirmado is True:
                    return {
                        "http_status": "CONFIRMADO_APOS_FALHA_CONEXAO",
                        "id": credito_id,
                        "numeroCredito": atual.get("NumeroCredito"),
                        "numeroCreditoSistemaOriginario": atual.get("NumeroCreditoSistemaOriginario"),
                        "valorOriginario": atual.get("ValorOriginario"),
                        "postIt": atual.get("PostIt"),
                        "atualizadoEm": atual.get("AtualizadoEm"),
                        "unidadeResponsavelID": UNIDADE_DESTINO_ID,
                        "resposta": atual,
                        "confirmado_por_consulta": True,
                    }
                if confirmado is False and tentativa < MAX_TENTATIVAS_PATCH:
                    espera = min(3 * tentativa, 12)
                    _log(
                        self.log,
                        f"⚠️ Falha de conexão no PATCH do crédito {credito_id}, mas ele ainda está "
                        f"na unidade {UNIDADE_ORIGEM_ID}. Nova tentativa em {espera}s.",
                    )
                    _esperar_com_parada(self.stop_event, espera)
                    continue

                raise ErroRedistribuicao(
                    f"Resultado ambíguo no crédito {credito_id}: falha de conexão após o PATCH e "
                    "não foi possível confirmar a unidade atual. O código não repetirá a operação automaticamente.",
                    resposta=str(ex),
                    ambiguo=True,
                )

        raise ErroRedistribuicao(
            f"Não foi possível redistribuir o crédito {credito_id} após {MAX_TENTATIVAS_PATCH} tentativas."
        )


# ==========================================================
# VARREDURA EM DUAS FASES
# ==========================================================
def executar_varredura_redistribuicao(
    usuarios_postit: Sequence[str] | str,
    token: str,
    stop_event: Optional[threading.Event] = None,
    log: LogFn = None,
    progresso: ProgressFn = None,
) -> Dict[str, Any]:
    usuarios = normalizar_usuarios_postit(usuarios_postit)
    stop_event = stop_event or threading.Event()
    inicio = time.monotonic()
    cliente = ClienteRedistribuicaoSapiens(token=token, stop_event=stop_event, log=log)
    registros: List[Dict[str, Any]] = []
    logs_varredura: List[Dict[str, Any]] = []

    try:
        for indice, usuario in enumerate(usuarios, start=1):
            if stop_event.is_set():
                break
            _emitir_progresso(
                progresso,
                {
                    "fase": "VARREDURA",
                    "status": f"Varrendo {usuario}...",
                    "usuario_atual": usuario,
                    "usuarios_total": len(usuarios),
                    "usuarios_processados": indice - 1,
                    "percentual": ((indice - 1) / len(usuarios) * 100) if usuarios else 100.0,
                    "creditos_encontrados": len(registros),
                },
            )
            _log(log, f"🔍 Iniciando varredura para {usuario}.")
            try:
                dados_usuario = cliente.varrer_usuario(usuario, logs_varredura)
                registros.extend(dados_usuario)
                _log(log, f"✅ {usuario}: {len(dados_usuario)} crédito(s) coletado(s).")
            except RedistribuicaoInterrompida:
                stop_event.set()
                break
            except Exception as ex:
                logs_varredura.append(
                    {
                        "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                        "Etapa": "VARREDURA_USUARIO",
                        "UsuarioPostIt": usuario,
                        "Offset": "",
                        "QuantidadePagina": 0,
                        "TotalAPI": "",
                        "Status": "ERRO",
                        "Mensagem": str(ex),
                        "HTTPStatus": getattr(ex, "status_code", "") or "",
                        "DuracaoSegundos": "",
                    }
                )
                _log(log, f"❌ Falha na varredura de {usuario}: {ex}")

            _emitir_progresso(
                progresso,
                {
                    "fase": "VARREDURA",
                    "status": f"Usuário {usuario} concluído.",
                    "usuario_atual": usuario,
                    "usuarios_total": len(usuarios),
                    "usuarios_processados": indice,
                    "percentual": (indice / len(usuarios) * 100) if usuarios else 100.0,
                    "creditos_encontrados": len(registros),
                },
            )
    finally:
        cliente.fechar()

    df_creditos = pd.DataFrame(registros, columns=COLUNAS_CREDITOS_VARREDURA)

    # Duplicidade global é bloqueante: a mesma operação nunca será enviada duas vezes.
    if not df_creditos.empty:
        ids_validos = pd.to_numeric(df_creditos["CreditoID"], errors="coerce")
        contagem = ids_validos.value_counts(dropna=True)
        duplicados = set(contagem[contagem > 1].index.astype(int).tolist())
        if duplicados:
            for credito_id in duplicados:
                mascara = ids_validos == credito_id
                usuarios_conflito = sorted(
                    set(df_creditos.loc[mascara, "UsuarioPostItConsulta"].astype(str).tolist())
                )
                df_creditos.loc[mascara, "DuplicadoEntreUsuarios"] = True
                df_creditos.loc[mascara, "UsuariosConflitantes"] = " | ".join(usuarios_conflito)
                df_creditos.loc[mascara, "Elegivel"] = False
                motivo_atual = df_creditos.loc[mascara, "MotivoInelegivel"].fillna("").astype(str)
                complemento = "CreditoID repetido entre usuários; envio bloqueado."
                df_creditos.loc[mascara, "MotivoInelegivel"] = motivo_atual.apply(
                    lambda texto: f"{texto} | {complemento}".strip(" |")
                )

    resumo = []
    for usuario in usuarios:
        bloco = df_creditos[df_creditos["UsuarioPostItConsulta"] == usuario] if not df_creditos.empty else pd.DataFrame()
        elegiveis = bloco[bloco["Elegivel"] == True] if not bloco.empty else pd.DataFrame()  # noqa: E712
        valor = pd.to_numeric(elegiveis.get("ValorOriginario", pd.Series(dtype=float)), errors="coerce").sum()
        resumo.append(
            {
                "UsuarioPostIt": usuario,
                "TotalEncontrado": len(bloco),
                "TotalElegivel": len(elegiveis),
                "TotalInelegivel": max(len(bloco) - len(elegiveis), 0),
                "ValorOriginarioElegivel": float(valor or 0),
            }
        )

    df_resumo = pd.DataFrame(resumo, columns=COLUNAS_RESUMO_USUARIOS)
    duracao = time.monotonic() - inicio
    snapshot_hash = hash_snapshot_creditos(df_creditos)
    return {
        "usuarios": usuarios,
        "resumo_usuarios": df_resumo,
        "creditos": df_creditos,
        "logs_varredura": pd.DataFrame(logs_varredura, columns=COLUNAS_LOG_VARREDURA),
        "interrompido": stop_event.is_set(),
        "total_creditos": len(df_creditos),
        "total_elegiveis": int((df_creditos["Elegivel"] == True).sum()) if not df_creditos.empty else 0,  # noqa: E712
        "total_inelegiveis": int((df_creditos["Elegivel"] != True).sum()) if not df_creditos.empty else 0,  # noqa: E712
        "snapshot_hash": snapshot_hash,
        "data_hora_varredura": datetime.now(),
        "duracao_segundos": duracao,
        "duracao": _formatar_tempo(duracao),
        "token_final": cliente.token,
    }


# ==========================================================
# EXECUÇÃO IRREVERSÍVEL APÓS SELEÇÃO
# ==========================================================
def _registro_log_execucao(registro: Dict[str, Any], ordem: int) -> Dict[str, Any]:
    return {
        "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "Ordem": ordem,
        "UsuarioPostIt": registro.get("UsuarioPostItConsulta", ""),
        "CreditoID": registro.get("CreditoID", ""),
        "NumeroCredito": registro.get("NumeroCredito", ""),
        "NumeroCreditoSistemaOriginario": registro.get("NumeroCreditoSistemaOriginario", ""),
        "DevedorDocumento": registro.get("DevedorDocumento", ""),
        "DevedorNome": registro.get("DevedorNome", ""),
        "ValorOriginario": registro.get("ValorOriginario", ""),
        "Status": "",
        "Etapa": "",
        "Mensagem": "",
        "HTTPStatus": "",
        "UnidadeAntes": "",
        "UnidadeDepois": "",
        "PostItAntes": "",
        "EspecieStatusAntes": "",
        "NumeroCreditoResponse": "",
        "NumeroOrigemResponse": "",
        "ValorOriginarioResponse": "",
        "PostItResponse": "",
        "AtualizadoEmResponse": "",
        "RespostaResumo": "",
        "DuracaoSegundos": "",
    }


def _append_checkpoint_jsonl(caminho: Optional[str], registro: Dict[str, Any]) -> None:
    if not caminho:
        return
    os.makedirs(os.path.dirname(caminho) or ".", exist_ok=True)
    linha = json.dumps(registro, ensure_ascii=False, default=str)
    with open(caminho, "a", encoding="utf-8") as arquivo:
        arquivo.write(linha + "\n")
        arquivo.flush()
        try:
            os.fsync(arquivo.fileno())
        except Exception:
            pass


def executar_redistribuicao_creditos(
    df_creditos_varredura: pd.DataFrame,
    usuarios_selecionados: Sequence[str],
    token: str,
    snapshot_hash_esperado: str,
    confirmacao_explicita: bool,
    stop_event: Optional[threading.Event] = None,
    log: LogFn = None,
    progresso: ProgressFn = None,
    checkpoint_path: Optional[str] = None,
    checkpoint_callback: CheckpointFn = None,
) -> Dict[str, Any]:
    if not confirmacao_explicita:
        raise ValueError(
            f"A redistribuição exige a confirmação digitada '{PALAVRA_CONFIRMACAO_REDISTRIBUICAO}'."
        )
    if df_creditos_varredura is None or df_creditos_varredura.empty:
        raise ValueError("Não há créditos de uma varredura válida para redistribuir.")

    hash_atual = hash_snapshot_creditos(df_creditos_varredura)
    if not snapshot_hash_esperado or hash_atual != snapshot_hash_esperado:
        raise ValueError(
            "O conjunto de créditos foi alterado após a varredura. Execute uma nova varredura antes de continuar."
        )

    usuarios = normalizar_usuarios_postit(usuarios_selecionados)
    chaves_usuarios = {_normalizar_texto(usuario) for usuario in usuarios}
    base = df_creditos_varredura.copy()
    mascara_usuario = base["UsuarioPostItConsulta"].apply(
        lambda valor: _normalizar_texto(valor) in chaves_usuarios
    )
    mascara_elegivel = base["Elegivel"].fillna(False).astype(bool)
    selecionados = base[mascara_usuario & mascara_elegivel].copy()
    if selecionados.empty:
        raise ValueError("Os usuários selecionados não possuem créditos elegíveis para redistribuição.")

    selecionados["CreditoID"] = selecionados["CreditoID"].apply(_credito_id)
    if selecionados["CreditoID"].duplicated().any():
        duplicados = selecionados.loc[selecionados["CreditoID"].duplicated(False), "CreditoID"].tolist()
        raise ValueError(
            "A execução foi bloqueada porque existem CreditoIDs duplicados no conjunto selecionado: "
            + ", ".join(map(str, sorted(set(duplicados))[:30]))
        )

    stop_event = stop_event or threading.Event()
    cliente = ClienteRedistribuicaoSapiens(token=token, stop_event=stop_event, log=log)
    inicio_execucao = time.monotonic()
    duracoes = deque(maxlen=JANELA_MEDIA_DURACAO)
    logs: List[Dict[str, Any]] = []
    sucessos: List[Dict[str, Any]] = []
    erros: List[Dict[str, Any]] = []
    ignorados: List[Dict[str, Any]] = []
    nao_processados: List[Dict[str, Any]] = []
    total = len(selecionados)
    processados = 0

    def emitir(status: str) -> None:
        restantes = max(total - processados, 0)
        decorrido = time.monotonic() - inicio_execucao
        media = (sum(duracoes) / len(duracoes)) if duracoes else None
        eta = media * restantes if media is not None else None
        previsao = (
            (datetime.now() + timedelta(seconds=eta)).strftime("%d/%m/%Y %H:%M:%S")
            if eta is not None
            else "Calculando..."
        )
        _emitir_progresso(
            progresso,
            {
                "fase": "REDISTRIBUICAO",
                "status": status,
                "total": total,
                "processados": processados,
                "restantes": restantes,
                "sucessos": len(sucessos),
                "erros": len(erros),
                "ignorados": len(ignorados),
                "percentual": (processados / total * 100) if total else 100.0,
                "tempo_decorrido": _formatar_tempo(decorrido),
                "tempo_restante": _formatar_tempo(eta),
                "previsao_termino": previsao,
                "velocidade_media": (
                    f"{60 / media:.2f} crédito(s)/min" if media and media > 0 else "Calculando..."
                ),
                "interrompido": stop_event.is_set(),
            },
        )

    emitir("Preparando revalidação dos créditos selecionados...")
    try:
        for indice, (_, serie) in enumerate(selecionados.iterrows(), start=1):
            if stop_event.is_set():
                break
            registro = serie.to_dict()
            credito_id = _credito_id(registro.get("CreditoID"))
            usuario = str(registro.get("UsuarioPostItConsulta") or "")
            inicio_item = time.monotonic()
            item_log = _registro_log_execucao(registro, indice)

            try:
                emitir(f"Revalidando crédito {credito_id} antes da redistribuição...")
                atual = cliente.consultar_credito_atual(credito_id)
                valido, motivo = cliente.validar_revalidacao(atual, usuario)
                item_log["UnidadeAntes"] = atual.get("UnidadeResponsavelID", "")
                item_log["PostItAntes"] = atual.get("PostIt", "")
                item_log["EspecieStatusAntes"] = atual.get("EspecieStatusAtual", "")

                if not valido:
                    duracao = time.monotonic() - inicio_item
                    duracoes.append(duracao)
                    item_log.update(
                        {
                            "Status": "IGNORADO_REVALIDACAO",
                            "Etapa": "REVALIDACAO_PRE_PATCH",
                            "Mensagem": motivo,
                            "DuracaoSegundos": round(duracao, 3),
                        }
                    )
                    logs.append(item_log)
                    ignorados.append(dict(registro, Status=item_log["Status"], Mensagem=motivo))
                    _log(log, f"⚠️ Crédito {credito_id} não alterado: {motivo}")
                else:
                    emitir(f"Redistribuindo crédito {credito_id} para a unidade {UNIDADE_DESTINO_ID}...")
                    dados = cliente.redistribuir_credito(credito_id)
                    duracao = time.monotonic() - inicio_item
                    duracoes.append(duracao)
                    item_log.update(
                        {
                            "Status": "SUCESSO",
                            "Etapa": "PATCH_REDIStribuicao",
                            "Mensagem": (
                                "Crédito redistribuído e confirmado após falha de conexão."
                                if dados.get("confirmado_por_consulta")
                                else "Crédito redistribuído com sucesso."
                            ),
                            "HTTPStatus": dados.get("http_status", ""),
                            "UnidadeDepois": dados.get("unidadeResponsavelID", UNIDADE_DESTINO_ID),
                            "NumeroCreditoResponse": dados.get("numeroCredito", ""),
                            "NumeroOrigemResponse": dados.get("numeroCreditoSistemaOriginario", ""),
                            "ValorOriginarioResponse": dados.get("valorOriginario", ""),
                            "PostItResponse": dados.get("postIt", ""),
                            "AtualizadoEmResponse": dados.get("atualizadoEm", ""),
                            "RespostaResumo": json.dumps(
                                dados.get("resposta", {}), ensure_ascii=False, default=str
                            )[:2500],
                            "DuracaoSegundos": round(duracao, 3),
                        }
                    )
                    logs.append(item_log)
                    sucessos.append(
                        dict(
                            registro,
                            Status="SUCESSO",
                            Mensagem=item_log["Mensagem"],
                            UnidadeAntes=item_log["UnidadeAntes"],
                            UnidadeDepois=item_log["UnidadeDepois"],
                            HTTPStatus=item_log["HTTPStatus"],
                            AtualizadoEmResponse=item_log["AtualizadoEmResponse"],
                        )
                    )
                    _log(log, f"✅ Crédito {credito_id} redistribuído para a unidade {UNIDADE_DESTINO_ID}.")

            except RedistribuicaoInterrompida:
                stop_event.set()
                break
            except Exception as ex:
                duracao = time.monotonic() - inicio_item
                duracoes.append(duracao)
                item_log.update(
                    {
                        "Status": "ERRO_AMBIGUO" if getattr(ex, "ambiguo", False) else "ERRO",
                        "Etapa": "PATCH_REDIStribuicao",
                        "Mensagem": str(ex),
                        "HTTPStatus": getattr(ex, "status_code", "") or "",
                        "RespostaResumo": getattr(ex, "resposta", "") or "",
                        "DuracaoSegundos": round(duracao, 3),
                    }
                )
                logs.append(item_log)
                erros.append(
                    dict(
                        registro,
                        Status=item_log["Status"],
                        Mensagem=str(ex),
                        HTTPStatus=item_log["HTTPStatus"],
                        RespostaResumo=item_log["RespostaResumo"],
                    )
                )
                _log(log, f"❌ Crédito {credito_id}: {ex}")

            processados += 1
            _append_checkpoint_jsonl(checkpoint_path, item_log)
            if checkpoint_callback:
                try:
                    checkpoint_callback(
                        {
                            "logs": pd.DataFrame(logs, columns=COLUNAS_LOG_EXECUCAO),
                            "sucessos": pd.DataFrame(sucessos),
                            "erros": pd.DataFrame(erros),
                            "ignorados": pd.DataFrame(ignorados),
                            "nao_processados": pd.DataFrame(nao_processados),
                            "processados": processados,
                            "total": total,
                        }
                    )
                except Exception:
                    pass
            emitir(f"Processados {processados}/{total} créditos selecionados.")

        if stop_event.is_set():
            for _, serie in selecionados.iloc[processados:].iterrows():
                registro = serie.to_dict()
                item = _registro_log_execucao(registro, processados + len(nao_processados) + 1)
                item.update(
                    {
                        "Status": "NAO_PROCESSADO",
                        "Etapa": "INTERRUPCAO_USUARIO",
                        "Mensagem": "Crédito não processado porque a execução foi interrompida pelo usuário.",
                    }
                )
                logs.append(item)
                nao_processados.append(
                    dict(registro, Status="NAO_PROCESSADO", Mensagem=item["Mensagem"])
                )
            emitir("Redistribuição interrompida pelo usuário.")
        else:
            emitir("Redistribuição finalizada.")
    finally:
        cliente.fechar()

    duracao_total = time.monotonic() - inicio_execucao
    return {
        "usuarios_selecionados": usuarios,
        "creditos_selecionados": selecionados,
        "logs": pd.DataFrame(logs, columns=COLUNAS_LOG_EXECUCAO),
        "sucessos": pd.DataFrame(sucessos),
        "erros": pd.DataFrame(erros),
        "ignorados": pd.DataFrame(ignorados),
        "nao_processados": pd.DataFrame(nao_processados),
        "interrompido": stop_event.is_set(),
        "total": total,
        "total_processados": processados,
        "total_sucessos": len(sucessos),
        "total_erros": len(erros),
        "total_ignorados": len(ignorados),
        "total_nao_processados": len(nao_processados),
        "duracao_segundos": duracao_total,
        "duracao": _formatar_tempo(duracao_total),
        "snapshot_hash": snapshot_hash_esperado,
        "checkpoint_path": checkpoint_path,
        "token_final": cliente.token,
    }
