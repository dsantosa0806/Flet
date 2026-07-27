from __future__ import annotations

import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import pandas as pd
from selenium.webdriver.common.by import By

from navegador.sior_selenium_execution import (
    encerrar_navegador_sior,
    iniciar_sessao_sior,
    safe_get,
    sincronizar_cookies_navegador_para_session,
)
from requests_data.requisicoes_sior_cadastro_divida import (
    enviar_requisicao_get,
    get_data_sior,
)
from utils.analisys import etl_data


LogFn = Optional[Callable[[str], None]]
ProgressFn = Optional[Callable[[Dict[str, Any]], None]]


URL_SUPERVISAO = (
    "https://servicos.dnit.gov.br/sior/"
    "Cobranca/SupervisaoSapiensAcompanhamento"
)


COLUNAS_LOG_SIOR = ["DataHora", "Etapa", "Status", "Mensagem"]


def _norm(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    return re.sub(r"[^A-Z0-9]+", "_", texto.upper()).strip("_")


def _escolher_coluna(
    df: pd.DataFrame,
    obrigatorios: Sequence[str],
    proibidos: Sequence[str] = (),
) -> Optional[str]:
    candidatos = []
    for coluna in df.columns:
        normalizada = _norm(coluna)
        if all(item in normalizada for item in obrigatorios) and not any(
            item in normalizada for item in proibidos
        ):
            candidatos.append(coluna)
    if not candidatos:
        return None
    # Campos [2] normalmente representam a ocorrência efetivamente usada no checklist.
    return sorted(candidatos, key=lambda c: ("_2" not in _norm(c), len(str(c))))[0]


def _anexar_colunas_editais(
    tratados: pd.DataFrame,
    detalhados: pd.DataFrame,
) -> pd.DataFrame:
    if tratados.empty or detalhados.empty:
        return tratados

    mapa_campos = {
        "Edital NA": _escolher_coluna(
            detalhados,
            ["EDITAL", "AUTUACAO"],
            ["DATA", "PUBLICACAO", "VENCIMENTO", "UTILIZACAO"],
        ),
        "Edital NP": _escolher_coluna(
            detalhados,
            ["EDITAL", "PENALIDADE"],
            ["DATA", "PUBLICACAO", "VENCIMENTO", "UTILIZACAO"],
        ),
        "Data Publicação Edital NA": _escolher_coluna(
            detalhados,
            ["DATA", "PUBLICACAO", "AUTUACAO"],
        ),
        "Data Vencimento Edital NA": _escolher_coluna(
            detalhados,
            ["DATA", "VENCIMENTO", "EDITAL", "AUTUACAO"],
        ),
        "Data Publicação Edital NP": _escolher_coluna(
            detalhados,
            ["DATA", "PUBLICACAO", "PENALIDADE"],
        ),
        "Data Vencimento Edital NP": _escolher_coluna(
            detalhados,
            ["DATA", "VENCIMENTO", "EDITAL", "PENALIDADE"],
        ),
    }
    selecionadas = {
        destino: origem for destino, origem in mapa_campos.items() if origem
    }
    if not selecionadas:
        return tratados

    chave = "CodigoProcessoInfracao"
    if chave in tratados.columns and chave in detalhados.columns:
        complemento = detalhados[[chave, *selecionadas.values()]].copy()
        complemento = complemento.drop_duplicates(subset=[chave], keep="first")
        complemento = complemento.rename(columns={v: k for k, v in selecionadas.items()})
        return tratados.merge(complemento, on=chave, how="left")

    resultado = tratados.copy()
    for destino, origem in selecionadas.items():
        resultado[destino] = detalhados[origem].reset_index(drop=True).reindex(resultado.index)
    return resultado


def executar_varredura_sior_integrada(
    equipes: Sequence[int],
    pasta_saida: Path | str,
    stop_event,
    log: LogFn = None,
    progresso: ProgressFn = None,
) -> Dict[str, Any]:
    pasta_saida = Path(pasta_saida)
    pasta_saida.mkdir(parents=True, exist_ok=True)
    navegador = None
    logs: List[Dict[str, Any]] = []
    inicio = time.monotonic()

    def registrar(mensagem: str, etapa: str = "VARREDURA_SIOR", status: str = "INFO") -> None:
        texto = str(mensagem or "").strip()
        if not texto:
            return
        logs.append(
            {
                "DataHora": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                "Etapa": etapa,
                "Status": status,
                "Mensagem": texto,
            }
        )
        if log:
            log(texto)

    def emitir(percentual: float, status: str, **extras: Any) -> None:
        if progresso:
            progresso(
                {
                    "percentual": percentual,
                    "status": status,
                    "tempo_decorrido": _formatar_tempo(time.monotonic() - inicio),
                    **extras,
                }
            )

    try:
        if stop_event.is_set():
            raise RuntimeError("Execução interrompida antes do login no SIOR.")

        emitir(2, "Iniciando sessão SIOR...")
        registrar("🔐 Iniciando sessão SIOR...", "LOGIN_SIOR")
        navegador, session = iniciar_sessao_sior(log=registrar)
        if navegador is None or session is None:
            raise RuntimeError("Não foi possível iniciar a sessão autenticada do SIOR.")

        registrar("🌐 Acessando a tela de Supervisão/Acompanhamento...", "LOGIN_SIOR")
        sucesso = safe_get(
            navegador=navegador,
            url=URL_SUPERVISAO,
            elemento_validacao=(By.TAG_NAME, "body"),
            tentativas=3,
            timeout_get=20,
            timeout_elemento=10,
            tempo_estabilizacao=1,
        )
        if not sucesso:
            raise RuntimeError("Não foi possível acessar a Supervisão/Acompanhamento do SIOR.")

        sincronizar_cookies_navegador_para_session(navegador, session)
        session.headers.update(
            {
                "Referer": URL_SUPERVISAO,
                "Origin": "https://servicos.dnit.gov.br",
                "Host": "servicos.dnit.gov.br",
                "X-Requested-With": "XMLHttpRequest",
            }
        )
        emitir(8, "Sessão SIOR pronta. Consultando equipes...")

        if stop_event.is_set():
            raise RuntimeError("Execução interrompida antes da consulta das equipes.")
        painel = enviar_requisicao_get(
            session,
            codigos_equipes=list(equipes),
            log=lambda m: registrar(m, "PAINEL_SIOR"),
        )
        if painel.empty:
            raise RuntimeError("A varredura do painel não retornou registros.")
        caminho_dados = pasta_saida / "dados.xlsx"
        painel.to_excel(caminho_dados, index=False)
        emitir(25, f"Painel concluído: {len(painel)} registros.", total=len(painel))

        if stop_event.is_set():
            raise RuntimeError("Execução interrompida antes do detalhamento do SIOR.")
        registrar(
            f"📄 Iniciando detalhamento de {len(painel)} registros do painel...",
            "DETALHAMENTO_SIOR",
        )
        detalhados = get_data_sior(
            session,
            painel,
            log=lambda m: registrar(m, "DETALHAMENTO_SIOR"),
        )
        if detalhados.empty:
            raise RuntimeError("A varredura detalhada não retornou registros.")
        caminho_finais = pasta_saida / "dados_finais.xlsx"
        detalhados.to_excel(caminho_finais, index=False)
        emitir(70, f"Detalhamento concluído: {len(detalhados)} registros.")

        if stop_event.is_set():
            raise RuntimeError("Execução interrompida antes do tratamento dos dados.")
        registrar("🛠️ Executando o ETL existente de dados_cadastro_SD...", "ETL_SIOR")
        tratados = etl_data(painel, detalhados)
        tratados = _anexar_colunas_editais(tratados, detalhados)
        caminho_cadastro = pasta_saida / "dados_cadastro_SD.xlsx"
        tratados.to_excel(caminho_cadastro, index=False)

        colunas_editais = [
            coluna
            for coluna in [
                "Número do Auto - Auto de Infração",
                "Edital NA",
                "Data Publicação Edital NA",
                "Data Vencimento Edital NA",
                "Edital NP",
                "Data Publicação Edital NP",
                "Data Vencimento Edital NP",
            ]
            if coluna in tratados.columns
        ]
        caminho_editais = pasta_saida / "editais_analisar.xlsx"
        tratados[colunas_editais].to_excel(caminho_editais, index=False)
        emitir(100, f"Varredura SIOR concluída: {len(tratados)} registros tratados.")
        registrar("🎉 Varredura SIOR integrada concluída com sucesso.", status="SUCESSO")

        return {
            "painel": painel,
            "detalhados": detalhados,
            "tratados": tratados,
            "logs": pd.DataFrame(logs, columns=COLUNAS_LOG_SIOR),
            "arquivos": {
                "dados": str(caminho_dados),
                "dados_finais": str(caminho_finais),
                "dados_cadastro": str(caminho_cadastro),
                "editais": str(caminho_editais),
            },
            "duracao": _formatar_tempo(time.monotonic() - inicio),
        }
    except Exception as ex:
        registrar(f"❌ Falha na varredura SIOR integrada: {ex}", status="ERRO")
        raise
    finally:
        if navegador is not None:
            try:
                encerrar_navegador_sior(navegador, log=lambda m: registrar(m, "LOGIN_SIOR"))
            except Exception:
                pass


def _formatar_tempo(segundos: float) -> str:
    segundos = max(int(segundos or 0), 0)
    horas, resto = divmod(segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    return f"{horas:02d}:{minutos:02d}:{segundos:02d}"
