from __future__ import annotations

import os
import threading
import time
import traceback
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import pandas as pd

import config
from core.user_data.runtime import registrar_acao
from navegador.login_super_sapiens import (
    obter_token,
    parar_refresh_token_periodico,
    refresh_token_periodicamente,
)
from requests_data.requisicao_sapiens_divida_cadastro import (
    executar_cadastro_divida,
    ler_e_validar_planilha_divida,
)
from requests_data.requisicao_sapiens_divida_lancamento import (
    executar_lancamento_tarefas,
)
from requests_data.requisicao_sapiens_divida_varredura import (
    executar_varredura_administrativa,
)

from .audit import TrilhaAuditoriaIntegrada
from .autos_editais_repository import RepositorioAutosEditais
from .database import RepositorioNupsCadastrados
from .editais_repository import RepositorioEditaisAjustes
from .excel_export import exportar_planilha_classificada, exportar_resultado_integrado
from .paths import (
    ARQUIVO_EDITAIS_PATH,
    BANCO_NUPS_PATH,
    INTEGRACAO_DATA_DIR,
    garantir_estrutura,
)
from .sior_stage import executar_varredura_sior_integrada
from .tratamento import (
    ABA_APTO,
    ResultadoTratamento,
    converter_aptos_para_molde,
    particionar_dados_cadastro,
)


LogFn = Optional[Callable[[str], None]]
ProgressFn = Optional[Callable[[Dict[str, Any]], None]]


@dataclass
class ConfiguracaoFluxoIntegrado:
    varredura_sior: bool = True
    cadastro_divida: bool = True
    varredura_administrativa: bool = True
    lancamento_tarefas: bool = False
    equipes_sior: Sequence[int] = (1, 2, 3, 4, 5)
    arquivo_entrada: Optional[str] = None
    pasta_saida_base: Optional[str] = None
    incluir_enderecos_varredura: bool = False
    confirmacao_dia_atipico_lancamento: bool = False

    def validar(self) -> None:
        if not any(
            (
                self.varredura_sior,
                self.cadastro_divida,
                self.varredura_administrativa,
                self.lancamento_tarefas,
            )
        ):
            raise ValueError("Selecione ao menos uma etapa do fluxo integrado.")
        if self.varredura_sior:
            equipes = [int(e) for e in self.equipes_sior]
            if not equipes:
                raise ValueError("Informe ao menos uma equipe para a varredura SIOR.")
            if any(e <= 0 for e in equipes):
                raise ValueError("Os códigos das equipes devem ser números positivos.")
        elif not self.arquivo_entrada:
            raise ValueError(
                "Sem a varredura SIOR, selecione um arquivo dados_cadastro_SD.xlsx para continuar."
            )
        elif not Path(self.arquivo_entrada).exists():
            raise FileNotFoundError(f"Arquivo de entrada não localizado: {self.arquivo_entrada}")
        if self.lancamento_tarefas and not self.cadastro_divida:
            raise ValueError(
                "O lançamento de tarefas integrado depende do cadastro no Sapiens Dívida, "
                "pois utiliza o CréditoID retornado pelo cadastro."
            )


class OrquestradorCadastramentoIntegrado:
    def __init__(
        self,
        log: LogFn = None,
        progresso: ProgressFn = None,
        stop_event: Optional[threading.Event] = None,
    ) -> None:
        garantir_estrutura()
        self.log_callback = log
        self.progresso_callback = progresso
        self.stop_event = stop_event or threading.Event()
        self.execucao_id = str(uuid.uuid4())
        self.auditoria = TrilhaAuditoriaIntegrada(execucao_id=self.execucao_id)
        self.nups = RepositorioNupsCadastrados()
        self.editais = RepositorioEditaisAjustes()
        self.autos_editais = RepositorioAutosEditais()
        self._etapa_atual = "PREPARACAO"

    def _log(self, mensagem: str, status: str = "INFO") -> None:
        texto = str(mensagem or "").strip()
        if not texto:
            return
        self.auditoria.registrar(
            etapa=self._etapa_atual,
            evento="LOG_OPERACIONAL",
            status=status,
            mensagem=texto,
        )
        if self.log_callback:
            try:
                self.log_callback(texto)
            except Exception:
                pass
        else:
            print(texto)

    def _progresso_etapa(
        self,
        indice: int,
        total_etapas: int,
        nome_etapa: str,
        dados: Optional[Dict[str, Any]] = None,
    ) -> None:
        dados = dict(dados or {})
        percentual_local = float(dados.get("percentual") or 0)
        percentual_global = ((indice - 1) + min(max(percentual_local, 0), 100) / 100) / max(total_etapas, 1) * 100
        payload = {
            **dados,
            "etapa": nome_etapa,
            "etapa_indice": indice,
            "etapas_total": total_etapas,
            "percentual_etapa": percentual_local,
            "percentual": percentual_global,
            "status": dados.get("status") or nome_etapa,
            "execucao_id": self.execucao_id,
        }
        if self.progresso_callback:
            try:
                self.progresso_callback(payload)
            except Exception:
                pass

    def _verificar_parada(self) -> None:
        if self.stop_event.is_set():
            raise InterruptedError("Execução interrompida pelo usuário.")

    @staticmethod
    def _ler_arquivo_entrada(caminho: str) -> pd.DataFrame:
        excel = pd.ExcelFile(caminho)
        preferidas = [
            "Dados Tratados",
            "Apto Cadastro Sapiens Div",
            "dados_cadastro_SD",
        ]
        aba = next((nome for nome in preferidas if nome in excel.sheet_names), excel.sheet_names[0])
        return pd.read_excel(caminho, sheet_name=aba, dtype=object)

    def executar(self, configuracao: ConfiguracaoFluxoIntegrado) -> Dict[str, Any]:
        configuracao.validar()
        inicio_dt = datetime.now()
        inicio_mono = time.monotonic()
        pasta_base = Path(
            configuracao.pasta_saida_base
            or getattr(config, "PASTA_EXPORT_ADMIN", os.path.expanduser("~/Downloads"))
        )
        pasta_execucao = pasta_base / (
            "Cadastramento_Integrado_" + inicio_dt.strftime("%Y-%m-%d_%H-%M-%S")
        )
        pasta_execucao.mkdir(parents=True, exist_ok=True)
        caminho_resultado = pasta_execucao / "resultado_cadastramento_integrado.xlsx"
        caminho_resultado_resumido = pasta_execucao / "Resultado_Resumido.xlsx"
        caminho_classificado = pasta_execucao / "dados_cadastro_SD_classificado.xlsx"

        precisa_sapiens = any(
            (
                configuracao.cadastro_divida,
                configuracao.varredura_administrativa,
                configuracao.lancamento_tarefas,
            )
        )
        etapas = []
        if precisa_sapiens:
            etapas.append("Preparar sessão Super Sapiens")
        if configuracao.varredura_sior:
            etapas.append("Varredura Cadastro Dívida")
        else:
            etapas.append("Carregar dados_cadastro_SD")
        etapas.append("Tratar e particionar dados")
        if configuracao.cadastro_divida:
            etapas.append("Cadastramento Sapiens (Dívida)")
        if configuracao.varredura_administrativa:
            etapas.append("Varredura cadastro (Administrativo)")
        if configuracao.lancamento_tarefas:
            etapas.append("Lançamento de tarefas (Dívida)")
        etapas.append("Consolidar XLSX e auditoria")
        total_etapas = len(etapas)
        indice = 0

        token: Optional[str] = None
        refresh_controle = None
        tratamento = ResultadoTratamento(
            aptos=pd.DataFrame(),
            correcoes=pd.DataFrame(),
            pendentes=pd.DataFrame(),
            todos=pd.DataFrame(),
            resumo={"total": 0, "aptos": 0, "correcoes": 0, "pendentes": 0},
        )
        dados_tratados = pd.DataFrame()
        logs_sior = pd.DataFrame()
        resultado_sior: Dict[str, Any] = {}
        resultado_cadastro: Dict[str, Any] = {}
        resultado_varredura: Dict[str, Any] = {}
        resultado_lancamento: Dict[str, Any] = {}
        status_final = "SUCESSO"
        erro_final = ""

        self.auditoria.registrar(
            "PREPARACAO",
            "EXECUCAO_INICIADA",
            "PROCESSANDO",
            "Fluxo integrado iniciado.",
            detalhes={
                "configuracao": configuracao.__dict__,
                "pasta_execucao": str(pasta_execucao),
            },
        )
        registrar_acao(
            "integracao_execucao_iniciada",
            destino="ADMIN_Sapiens_Cadastramento_Integrado",
            status="processando",
            detalhes={"execucao_id": self.execucao_id},
        )

        try:
            if precisa_sapiens:
                indice += 1
                self._etapa_atual = "SESSAO_SAPIENS"
                self._progresso_etapa(indice, total_etapas, etapas[indice - 1], {"percentual": 5})
                self._log("🔐 Obtendo token do Super Sapiens antes das etapas longas...")
                token = obter_token(forcar_novo=False)
                if not token:
                    raise RuntimeError("Não foi possível obter o token do Super Sapiens.")
                refresh_controle = refresh_token_periodicamente(
                    intervalo_refresh_min=30,
                    intervalo_ping_min=5,
                    log=self._log,
                )
                self._progresso_etapa(
                    indice,
                    total_etapas,
                    etapas[indice - 1],
                    {"percentual": 100, "status": "Sessão Super Sapiens pronta e refresh de 30 minutos ativo."},
                )
                self.auditoria.registrar(
                    self._etapa_atual,
                    "SESSAO_PRONTA",
                    "SUCESSO",
                    "Token obtido e refresh periódico ativado.",
                )

            self._verificar_parada()
            indice += 1
            if configuracao.varredura_sior:
                self._etapa_atual = "VARREDURA_SIOR"
                self.auditoria.registrar(
                    self._etapa_atual,
                    "ETAPA_INICIADA",
                    "PROCESSANDO",
                    "Varredura Cadastro Dívida iniciada.",
                )
                resultado_sior = executar_varredura_sior_integrada(
                    equipes=[int(e) for e in configuracao.equipes_sior],
                    pasta_saida=pasta_execucao,
                    stop_event=self.stop_event,
                    log=self._log,
                    progresso=lambda d: self._progresso_etapa(
                        indice, total_etapas, etapas[indice - 1], d
                    ),
                )
                dados_tratados = resultado_sior["tratados"]
                logs_sior = resultado_sior.get("logs", pd.DataFrame())
                self.auditoria.registrar(
                    self._etapa_atual,
                    "ETAPA_CONCLUIDA",
                    "SUCESSO",
                    "Varredura SIOR concluída.",
                    quantidade=len(dados_tratados),
                )
            else:
                self._etapa_atual = "CARGA_ARQUIVO"
                self._progresso_etapa(indice, total_etapas, etapas[indice - 1], {"percentual": 10})
                self._log(f"📄 Carregando arquivo de entrada: {configuracao.arquivo_entrada}")
                dados_tratados = self._ler_arquivo_entrada(str(configuracao.arquivo_entrada))
                if dados_tratados.empty:
                    raise ValueError("O arquivo dados_cadastro_SD selecionado está vazio.")
                self._progresso_etapa(
                    indice,
                    total_etapas,
                    etapas[indice - 1],
                    {"percentual": 100, "status": f"{len(dados_tratados)} registros carregados."},
                )

            self._verificar_parada()
            indice += 1
            self._etapa_atual = "TRATAMENTO_XLSX"
            self._progresso_etapa(indice, total_etapas, etapas[indice - 1], {"percentual": 10})
            self._log("🧩 Aplicando dicionário de dados, duplicidade de NUP e validações de editais por AUTO...")
            tratamento = particionar_dados_cadastro(
                dados_tratados,
                repositorio_nups=self.nups,
                repositorio_editais=self.editais,
                repositorio_autos_editais=self.autos_editais,
            )
            self._progresso_etapa(
                indice,
                total_etapas,
                etapas[indice - 1],
                {
                    "percentual": 100,
                    "status": (
                        f"Tratamento concluído: {tratamento.resumo['aptos']} aptos, "
                        f"{tratamento.resumo['correcoes']} para correção e "
                        f"{tratamento.resumo['pendentes']} pendentes."
                    ),
                    "total": tratamento.resumo["total"],
                    "sucessos": tratamento.resumo["aptos"],
                    "erros": tratamento.resumo["correcoes"] + tratamento.resumo["pendentes"],
                },
            )
            self.auditoria.registrar(
                self._etapa_atual,
                "PARTICIONAMENTO_CONCLUIDO",
                "SUCESSO",
                "Dados separados nas três abas dinâmicas.",
                quantidade=tratamento.resumo["total"],
                detalhes=tratamento.resumo,
            )
            exportar_planilha_classificada(
                caminho_saida=caminho_classificado,
                tratamento=tratamento,
            )
            self._log(
                "📗 Arquivo classificado gerado. A etapa de cadastro relerá "
                f"a aba '{ABA_APTO}': {caminho_classificado}"
            )
            self.auditoria.registrar(
                self._etapa_atual,
                "ARQUIVO_CLASSIFICADO_GERADO",
                "SUCESSO",
                f"Arquivo intermediário gerado com a aba {ABA_APTO}.",
                quantidade=tratamento.resumo["aptos"],
                detalhes={"arquivo": str(caminho_classificado), "aba_cadastro": ABA_APTO},
            )

            if configuracao.cadastro_divida:
                self._verificar_parada()
                indice += 1
                self._etapa_atual = "CADASTRO_DIVIDA"
                if tratamento.aptos.empty:
                    self._log("⚠️ Nenhum registro apto para o cadastro no Sapiens Dívida.")
                    resultado_cadastro = {
                        "logs": pd.DataFrame(),
                        "sucessos": pd.DataFrame(),
                        "erros": pd.DataFrame(),
                        "total_sucessos": 0,
                        "total_erros": 0,
                    }
                    self._progresso_etapa(indice, total_etapas, etapas[indice - 1], {"percentual": 100})
                else:
                    # Regra explícita do fluxo integrado: o cadastro não usa o
                    # DataFrame em memória. Ele relê exatamente a aba apta do
                    # arquivo intermediário gerado na etapa anterior.
                    aptos_do_arquivo = pd.read_excel(
                        caminho_classificado,
                        sheet_name=ABA_APTO,
                        dtype=object,
                    )
                    if aptos_do_arquivo.empty:
                        raise ValueError(
                            f"A aba '{ABA_APTO}' do arquivo classificado está vazia."
                        )
                    entrada_cadastro = converter_aptos_para_molde(aptos_do_arquivo)
                    caminho_entrada = pasta_execucao / "entrada_cadastro_sapiens_divida.xlsx"
                    entrada_cadastro.to_excel(caminho_entrada, index=False)
                    self.auditoria.registrar(
                        self._etapa_atual,
                        "ABA_APTA_RELIDA",
                        "SUCESSO",
                        f"A aba {ABA_APTO} foi relida para alimentar o cadastro oficial.",
                        quantidade=len(aptos_do_arquivo),
                        detalhes={"arquivo": str(caminho_classificado)},
                    )
                    validados = ler_e_validar_planilha_divida(str(caminho_entrada))
                    if validados["validos"].empty:
                        raise ValueError(
                            "Após a validação oficial do módulo Dívida, nenhum registro permaneceu válido."
                        )
                    resultado_cadastro = executar_cadastro_divida(
                        df_validos=validados["validos"],
                        df_invalidos=validados["invalidos"],
                        token=str(token),
                        stop_event=self.stop_event,
                        log=self._log,
                        progresso=lambda d: self._progresso_etapa(
                            indice, total_etapas, etapas[indice - 1], d
                        ),
                        executar_varredura_automatica=False,
                        incluir_enderecos_varredura=False,
                        executar_lancamento_automatico=False,
                        confirmacao_dia_atipico_lancamento=False,
                    )
                    sucessos_df = resultado_cadastro.get("sucessos", pd.DataFrame())
                    insercao = self.nups.inserir_sucessos(
                        sucessos_df.to_dict("records") if isinstance(sucessos_df, pd.DataFrame) else [],
                        execucao_id=self.execucao_id,
                    )
                    self.auditoria.registrar(
                        self._etapa_atual,
                        "NUPS_PERSISTIDOS",
                        "SUCESSO",
                        "NUPs de cadastros bem-sucedidos inseridos no banco local.",
                        quantidade=insercao["inseridos"],
                        detalhes=insercao,
                    )

            if configuracao.varredura_administrativa:
                self._verificar_parada()
                indice += 1
                self._etapa_atual = "VARREDURA_ADMINISTRATIVA"
                if configuracao.cadastro_divida:
                    sucessos = resultado_cadastro.get("sucessos", pd.DataFrame())
                    nups_origem = sucessos[["NUP"]].copy() if isinstance(sucessos, pd.DataFrame) and "NUP" in sucessos.columns else pd.DataFrame(columns=["NUP"])
                else:
                    coluna_nup = "NUP Sapiens" if "NUP Sapiens" in tratamento.aptos.columns else "NUP"
                    nups_origem = tratamento.aptos[[coluna_nup]].rename(columns={coluna_nup: "NUP"}) if coluna_nup in tratamento.aptos.columns else pd.DataFrame(columns=["NUP"])
                if nups_origem.empty:
                    self._log("⚠️ Nenhum NUP disponível para a varredura administrativa.")
                    resultado_varredura = {
                        "logs": pd.DataFrame(),
                        "processos": pd.DataFrame(),
                        "ids": pd.DataFrame(),
                        "total_sucessos": 0,
                        "total_erros": 0,
                    }
                    self._progresso_etapa(indice, total_etapas, etapas[indice - 1], {"percentual": 100})
                else:
                    nups_origem = nups_origem.drop_duplicates().reset_index(drop=True)
                    nups_origem["Ordem"] = range(1, len(nups_origem) + 1)
                    nups_origem["LinhaExcel"] = range(2, len(nups_origem) + 2)
                    resultado_varredura = executar_varredura_administrativa(
                        nups=nups_origem,
                        token=str(token),
                        stop_event=self.stop_event,
                        log=self._log,
                        progresso=lambda d: self._progresso_etapa(
                            indice, total_etapas, etapas[indice - 1], d
                        ),
                        incluir_enderecos=configuracao.incluir_enderecos_varredura,
                        origem_execucao="CADASTRAMENTO_INTEGRADO",
                    )

            if configuracao.lancamento_tarefas:
                self._verificar_parada()
                indice += 1
                self._etapa_atual = "LANCAMENTO_TAREFAS"
                sucessos = resultado_cadastro.get("sucessos", pd.DataFrame())
                if isinstance(sucessos, pd.DataFrame) and not sucessos.empty and "CreditoID" in sucessos.columns:
                    creditos_validos = sucessos[
                        sucessos["CreditoID"].notna()
                        & sucessos["CreditoID"].astype(str).str.strip().ne("")
                        & sucessos["CreditoID"].astype(str).str.lower().ne("nan")
                    ].copy()
                else:
                    creditos_validos = pd.DataFrame()

                if creditos_validos.empty:
                    self._log("⚠️ Nenhum CréditoID válido retornado para lançamento de tarefas.")
                    resultado_lancamento = {
                        "logs": pd.DataFrame(),
                        "sucessos": pd.DataFrame(),
                        "erros": pd.DataFrame(),
                        "total_sucessos": 0,
                        "total_erros": 0,
                    }
                    self._progresso_etapa(indice, total_etapas, etapas[indice - 1], {"percentual": 100})
                else:
                    colunas_credito = ["CreditoID", "NUP", "NUMERO1", "NUMERO2"]
                    for coluna in colunas_credito:
                        if coluna not in creditos_validos.columns:
                            creditos_validos[coluna] = ""
                    creditos = creditos_validos[colunas_credito].copy()
                    creditos["ID"] = creditos["CreditoID"]
                    creditos["Ordem"] = range(1, len(creditos) + 1)
                    creditos["LinhaExcel"] = range(2, len(creditos) + 2)
                    resultado_lancamento = executar_lancamento_tarefas(
                        creditos=creditos,
                        token=str(token),
                        df_invalidos=pd.DataFrame(),
                        stop_event=self.stop_event,
                        log=self._log,
                        progresso=lambda d: self._progresso_etapa(
                            indice, total_etapas, etapas[indice - 1], d
                        ),
                        origem_execucao="CADASTRAMENTO_INTEGRADO",
                        confirmacao_dia_atipico=configuracao.confirmacao_dia_atipico_lancamento,
                    )

            self._verificar_parada()
        except InterruptedError as ex:
            status_final = "INTERROMPIDO"
            erro_final = str(ex)
            self._log(f"🛑 {ex}", status="INTERROMPIDO")
        except Exception as ex:
            status_final = "ERRO"
            erro_final = str(ex)
            self._log(f"❌ Erro no fluxo integrado: {ex}", status="ERRO")
            self.auditoria.registrar(
                self._etapa_atual,
                "ERRO_NAO_TRATADO",
                "ERRO",
                str(ex),
                detalhes={"traceback": traceback.format_exc()},
            )
        finally:
            if refresh_controle:
                parar_refresh_token_periodico(refresh_controle)
                self._log("🕒 Refresh periódico do Super Sapiens encerrado.")

            # Sempre tenta gerar um XLSX parcial/consolidado, inclusive em parada ou erro.
            indice_export = min(indice + 1, total_etapas)
            self._etapa_atual = "EXPORTACAO_FINAL"
            self._progresso_etapa(
                indice_export,
                total_etapas,
                etapas[-1],
                {"percentual": 20, "status": "Consolidando planilha final e auditoria..."},
            )
            fim_dt = datetime.now()
            duracao = _formatar_tempo(time.monotonic() - inicio_mono)
            self.auditoria.registrar(
                self._etapa_atual,
                "EXECUCAO_FINALIZADA",
                status_final,
                erro_final or "Fluxo finalizado.",
                detalhes={"duracao": duracao},
            )
            try:
                exportar_resultado_integrado(
                    caminho_saida=caminho_resultado,
                    tratamento=tratamento,
                    auditoria=self.auditoria.dataframe(),
                    logs_sior=logs_sior,
                    resultado_cadastro=resultado_cadastro,
                    resultado_varredura=resultado_varredura,
                    resultado_lancamento=resultado_lancamento,
                    metadados={
                        "execucao_id": self.execucao_id,
                        "inicio": inicio_dt.strftime("%d/%m/%Y %H:%M:%S"),
                        "fim": fim_dt.strftime("%d/%m/%Y %H:%M:%S"),
                        "status": status_final,
                        "duracao": duracao,
                        "arquivo_dados_cadastro": resultado_sior.get("arquivos", {}).get("dados_cadastro", configuracao.arquivo_entrada or ""),
                        "arquivo_classificado": str(caminho_classificado) if caminho_classificado.exists() else "",
                        "banco_nups": str(BANCO_NUPS_PATH),
                        "base_editais": str(ARQUIVO_EDITAIS_PATH),
                    },
                )
                self._progresso_etapa(
                    total_etapas,
                    total_etapas,
                    etapas[-1],
                    {
                        "percentual": 100,
                        "status": (
                            f"Arquivos gerados: {caminho_resultado.name} e "
                            f"{caminho_resultado_resumido.name}"
                        ),
                    },
                )
            except Exception as ex_export:
                status_final = "ERRO_EXPORTACAO" if status_final == "SUCESSO" else status_final
                erro_final = f"{erro_final} | Falha na exportação: {ex_export}".strip(" |")
                self._log(f"❌ Falha ao gerar a planilha consolidada: {ex_export}", status="ERRO")

            registrar_acao(
                "integracao_execucao_concluida",
                destino="ADMIN_Sapiens_Cadastramento_Integrado",
                status=status_final.lower(),
                quantidade=tratamento.resumo.get("total", 0),
                detalhes={
                    "execucao_id": self.execucao_id,
                    "arquivo": str(caminho_resultado),
                    "arquivo_resumido": (
                        str(caminho_resultado_resumido)
                        if caminho_resultado_resumido.exists()
                        else ""
                    ),
                    "erro": erro_final,
                    **tratamento.resumo,
                },
            )

        return {
            "execucao_id": self.execucao_id,
            "status": status_final,
            "erro": erro_final,
            "pasta_saida": str(pasta_execucao),
            "arquivo_resultado": str(caminho_resultado) if caminho_resultado.exists() else "",
            "arquivo_resultado_resumido": (
                str(caminho_resultado_resumido)
                if caminho_resultado_resumido.exists()
                else ""
            ),
            "arquivo_classificado": str(caminho_classificado) if caminho_classificado.exists() else "",
            "tratamento": tratamento,
            "sior": resultado_sior,
            "cadastro": resultado_cadastro,
            "varredura_administrativa": resultado_varredura,
            "lancamento": resultado_lancamento,
            "auditoria": self.auditoria.dataframe(),
            "duracao": _formatar_tempo(time.monotonic() - inicio_mono),
        }


def _formatar_tempo(segundos: float) -> str:
    segundos = max(int(segundos or 0), 0)
    horas, resto = divmod(segundos, 3600)
    minutos, segundos = divmod(resto, 60)
    return f"{horas:02d}:{minutos:02d}:{segundos:02d}"