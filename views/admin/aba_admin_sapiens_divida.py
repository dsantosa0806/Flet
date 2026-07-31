# ==========================================================
# ABA ADMIN - SUPER SAPIENS
# CADASTRO NO SAPIENS DÍVIDA
# ==========================================================
from __future__ import annotations

import os
import threading
import traceback
import uuid
from collections import deque
from datetime import datetime
from typing import Any, Dict

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

import config
from navegador.login_super_sapiens import (
    encerrar_navegadores_super_sapiens,
    obter_token,
    parar_refresh_token_periodico,
    refresh_token_periodicamente,
)
from services.integracao.database import RepositorioNupsCadastrados
from services.integracao.paths import garantir_estrutura
from requests_data.requisicao_sapiens_divida_cadastro import (
    COLUNAS_LOG,
    COLUNAS_MOLDE_DIVIDA,
    COLUNAS_OBRIGATORIAS,
    COLUNAS_OPCIONAIS,
    executar_cadastro_divida,
    ler_e_validar_planilha_divida,
)
from requests_data.requisicao_sapiens_divida_varredura import (
    COLUNAS_LOG_VARREDURA,
    COLUNAS_PROCESSOS_VARREDURA,
    executar_varredura_administrativa,
    ler_planilha_varredura_solo,
    normalizar_dataframe_processos_varredura,
)
from requests_data.requisicao_sapiens_divida_lancamento import (
    COLUNAS_LOG_LANCAMENTO,
    COLUNAS_MOLDE_LANCAMENTO,
    PALAVRA_CONFIRMACAO,
    confirmacao_dia_atipico_valida,
    dia_livre_para_lancamento,
    executar_lancamento_tarefas,
    ler_e_validar_planilha_lancamento,
    nome_dia_semana,
)
from utils.open_dir_downloads import abrir_pasta_exportacao
from utils.popups import mostrar_alerta


# ==========================================================
# PERSISTÊNCIA COMPARTILHADA DE NUPS CADASTRADOS
# ==========================================================
def persistir_nups_cadastrados_solo(
    resultado: Dict[str, Any],
    execucao_id: str,
) -> Dict[str, Any]:
    """
    Persiste no mesmo banco do Cadastramento Integrado somente os créditos
    efetivamente criados com sucesso pelo módulo de cadastro isolado.

    O método do repositório é idempotente: um NUP já existente não deve gerar
    novo registro. Qualquer falha de persistência é propagada para que a tela
    gere o XLSX de erro e não esconda uma possível divergência entre o Sapiens
    e o banco local.
    """
    sucessos = resultado.get("sucessos", pd.DataFrame())

    if not isinstance(sucessos, pd.DataFrame) or sucessos.empty:
        return {
            "recebidos": 0,
            "inseridos": 0,
            "ja_existentes": 0,
            "execucao_id": execucao_id,
        }

    garantir_estrutura()
    repositorio = RepositorioNupsCadastrados()
    registros = sucessos.to_dict("records")
    insercao = repositorio.inserir_sucessos(
        registros,
        execucao_id=execucao_id,
    )

    if not isinstance(insercao, dict):
        insercao = {}

    return {
        "recebidos": len(registros),
        "inseridos": int(insercao.get("inseridos", 0) or 0),
        "ja_existentes": int(
            insercao.get("ja_existentes", insercao.get("ignorados", 0)) or 0
        ),
        "execucao_id": execucao_id,
        **insercao,
    }


# ==========================================================
# PLANILHA MOLDE E EXPORTAÇÃO
# ==========================================================
def gerar_planilha_molde_divida(caminho_saida: str) -> None:
    colunas = list(COLUNAS_MOLDE_DIVIDA)
    exemplos = [
        {
            "NUP": "50630.000001/2026-01",
            "CREDOR": "DNIT",
            "COMPLEMENTO1": "VELOCIDADE",
            "COMPLEMENTO2": "ART. 218 DA LEI N. 9.503/1997",
            "NUMERO1": "S014267241",
            "DEVEDOR": "000.000.000-00",
            "VENCIMENTO": "01/07/2026",
            "MORA": "02/07/2026",
            "SELIC": "02/07/2026",
            "VALOR": 293.47,
            "MODALIDADE": "AUTO DE INFRAÇÃO",
            "NUMERO2": "S014267241",
            "INFRACAO": "01/01/2025",
            "NOTIFICACAO": "15/01/2025",
            "CONSTITUICAO": "01/07/2026",
            "DECURSO": "15/02/2025",
            "REGIONAL": "DNIT",
            "UNIDADE": "PFE-DNIT",
            "ETIQUETA": "CADASTRO AUTOMÁTICO",
            "POSTAGEM_NA": "10/01/2025",
            "POSTAGEM_NP": "01/06/2026",
            "DEFESA_PROTOCOLO": "",
            "DEFESA_JULGAMENTO": "",
            "DEFESA_CIENCIA": "",
        },
        {
            "NUP": "50630.000002/2026-02",
            "CREDOR": "DNIT",
            "COMPLEMENTO1": "DEMAIS MULTAS",
            "COMPLEMENTO2": "LEI N. 9.503/1997 E OUTROS",
            "NUMERO1": "S014270673",
            "DEVEDOR": "00.000.000/0001-00",
            "VENCIMENTO": "10/07/2026",
            "MORA": "11/07/2026",
            "SELIC": "11/07/2026",
            "VALOR": 500.00,
            "MODALIDADE": "AUTO DE INFRAÇÃO",
            "NUMERO2": "S014270673",
            "INFRACAO": "10/01/2025",
            "NOTIFICACAO": "25/01/2025",
            "CONSTITUICAO": "10/07/2026",
            "DECURSO": "25/02/2025",
            "REGIONAL": "DNIT",
            "UNIDADE": "PFE-DNIT",
            "ETIQUETA": "CADASTRO COM DEFESA",
            "POSTAGEM_NA": "20/01/2025",
            "POSTAGEM_NP": "10/06/2026",
            "DEFESA_PROTOCOLO": "20/02/2025",
            "DEFESA_JULGAMENTO": "15/05/2026",
            "DEFESA_CIENCIA": "01/06/2026",
        },
    ]

    instrucoes = pd.DataFrame(
        [
            {
                "Campo": "NUP",
                "Obrigatório": "Sim",
                "Regra": "Formato 00000.000000/0000-00.",
            },
            {
                "Campo": "NUMERO1",
                "Obrigatório": "Sim",
                "Regra": "Número do crédito no sistema originário. Use AIT com letra + 9 dígitos.",
            },
            {
                "Campo": "NUMERO2",
                "Obrigatório": "Sim",
                "Regra": "Número do documento de origem. Use AIT com letra + 9 dígitos.",
            },
            {
                "Campo": "DEVEDOR",
                "Obrigatório": "Sim",
                "Regra": "CPF ou CNPJ. A pessoa deve existir no Sapiens Dívida.",
            },
            {
                "Campo": "VENCIMENTO / MORA / SELIC",
                "Obrigatório": "Sim",
                "Regra": "VENCIMENTO <= MORA <= SELIC.",
            },
            {
                "Campo": "NOTIFICACAO / DECURSO / CONSTITUICAO",
                "Obrigatório": "Sim",
                "Regra": "NOTIFICACAO <= DECURSO <= CONSTITUICAO.",
            },
            {
                "Campo": "DEFESA_*",
                "Obrigatório": "Colunas sim; valores não",
                "Regra": "As três colunas devem existir. Quando houver defesa, preencher as três datas em ordem cronológica.",
            },
            {
                "Campo": "COMPLEMENTO1",
                "Obrigatório": "Sim",
                "Regra": "VELOCIDADE, AVANÇO, PESO ou DEMAIS MULTAS.",
            },
            {
                "Campo": "VALOR",
                "Obrigatório": "Sim",
                "Regra": "Valor monetário maior que zero.",
            },
        ]
    )

    os.makedirs(os.path.dirname(caminho_saida) or ".", exist_ok=True)
    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        pd.DataFrame(exemplos, columns=colunas).to_excel(
            writer,
            sheet_name="Molde Cadastro",
            index=False,
        )
        instrucoes.to_excel(writer, sheet_name="Instruções", index=False)

        ws = writer.sheets["Molde Cadastro"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

        preenchimento = PatternFill("solid", fgColor="1F4E78")
        fonte = Font(color="FFFFFF", bold=True)
        for cell in ws[1]:
            cell.fill = preenchimento
            cell.font = fonte
            cell.alignment = Alignment(horizontal="center", vertical="center")

        largura = {
            "A": 24,  # NUP
            "B": 18,  # CREDOR
            "C": 20,  # COMPLEMENTO1
            "D": 46,  # COMPLEMENTO2
            "E": 17,  # NUMERO1
            "F": 22,  # DEVEDOR
            "G": 15,  # VENCIMENTO
            "H": 15,  # MORA
            "I": 15,  # SELIC
            "J": 14,  # VALOR
            "K": 22,  # MODALIDADE
            "L": 17,  # NUMERO2
            "M": 15,  # INFRACAO
            "N": 15,  # NOTIFICACAO
            "O": 15,  # CONSTITUICAO
            "P": 15,  # DECURSO
            "Q": 18,  # REGIONAL
            "R": 18,  # UNIDADE
            "S": 28,  # ETIQUETA
            "T": 15,  # POSTAGEM_NA
            "U": 15,  # POSTAGEM_NP
            "V": 19,  # DEFESA_PROTOCOLO
            "W": 21,  # DEFESA_JULGAMENTO
            "X": 18,  # DEFESA_CIENCIA
        }
        for coluna, valor in largura.items():
            ws.column_dimensions[coluna].width = valor

        validacao_especie = DataValidation(
            type="list",
            formula1='"VELOCIDADE,AVANÇO,PESO,DEMAIS MULTAS"',
            allow_blank=False,
        )
        ws.add_data_validation(validacao_especie)
        validacao_especie.add("C2:C5000")

        ws_instrucao = writer.sheets["Instruções"]
        ws_instrucao.freeze_panes = "A2"
        ws_instrucao.column_dimensions["A"].width = 40
        ws_instrucao.column_dimensions["B"].width = 15
        ws_instrucao.column_dimensions["C"].width = 90
        for cell in ws_instrucao[1]:
            cell.fill = preenchimento
            cell.font = fonte


def gerar_planilha_molde_varredura(caminho_saida: str) -> None:
    os.makedirs(os.path.dirname(caminho_saida) or ".", exist_ok=True)
    exemplo = pd.DataFrame(
        [
            {"NUP": "50630.000001/2026-01"},
            {"NUP": "50630.000002/2026-02"},
        ]
    )
    instrucoes = pd.DataFrame(
        [
            {
                "Campo": "NUP",
                "Obrigatório": "Sim",
                "Regra": "Informe um NUP por linha no formato 00000.000000/0000-00.",
            },
            {
                "Campo": "Duplicidade",
                "Obrigatório": "-",
                "Regra": "NUPs duplicados serão rejeitados na validação.",
            },
        ]
    )
    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        exemplo.to_excel(writer, sheet_name="Molde Varredura", index=False)
        instrucoes.to_excel(writer, sheet_name="Instruções", index=False)
        _ajustar_planilha_excel(writer)


def exportar_resultado_varredura(
    caminho_saida: str,
    resultado: Dict[str, Any],
    planilha_original: pd.DataFrame,
    df_validos: pd.DataFrame,
    df_invalidos: pd.DataFrame,
) -> None:
    resumo = pd.DataFrame(
        [
            {"Indicador": "Total", "Valor": resultado.get("total", 0)},
            {"Indicador": "Processados", "Valor": resultado.get("total_processados", 0)},
            {"Indicador": "Sucessos", "Valor": resultado.get("total_sucessos", 0)},
            {"Indicador": "Erros", "Valor": resultado.get("total_erros", 0)},
            {
                "Indicador": "Interrompida",
                "Valor": "Sim" if resultado.get("interrompido") else "Não",
            },
            {"Indicador": "Duração", "Valor": resultado.get("duracao", "")},
            {
                "Indicador": "Data/Hora da exportação",
                "Valor": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            },
        ]
    )

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        resumo.to_excel(writer, sheet_name="Resumo", index=False)
        normalizar_dataframe_processos_varredura(
            resultado.get("processos", pd.DataFrame())
        ).to_excel(writer, sheet_name="Processos", index=False)
        resultado.get("ids", pd.DataFrame()).to_excel(
            writer, sheet_name="IDs Processos", index=False
        )
        resultado.get("capas", pd.DataFrame()).to_excel(
            writer, sheet_name="Capas", index=False
        )
        resultado.get("juntadas", pd.DataFrame()).to_excel(
            writer, sheet_name="Juntadas", index=False
        )
        resultado.get("enderecos", pd.DataFrame()).to_excel(
            writer, sheet_name="Endereços", index=False
        )
        resultado.get("logs", pd.DataFrame(columns=COLUNAS_LOG_VARREDURA)).to_excel(
            writer, sheet_name="Todos os Logs", index=False
        )
        _limpar_colunas_tecnicas(df_validos).to_excel(
            writer, sheet_name="NUPs Válidos", index=False
        )
        _limpar_colunas_tecnicas(df_invalidos).to_excel(
            writer, sheet_name="Falhas Validação", index=False
        )
        planilha_original.to_excel(writer, sheet_name="Planilha Original", index=False)
        _ajustar_planilha_excel(writer)


def gerar_planilha_molde_lancamento(caminho_saida: str) -> None:
    os.makedirs(os.path.dirname(caminho_saida) or ".", exist_ok=True)
    exemplo = pd.DataFrame([{"ID": 123456789}, {"ID": 987654321}], columns=COLUNAS_MOLDE_LANCAMENTO)
    instrucoes = pd.DataFrame(
        [
            {
                "Campo": "ID",
                "Obrigatório": "Sim",
                "Regra": "Identificador numérico positivo do crédito criado no Sapiens Dívida.",
            },
            {
                "Campo": "Duplicidade",
                "Obrigatório": "-",
                "Regra": "IDs repetidos são rejeitados antes da execução.",
            },
            {
                "Campo": "Dia de execução",
                "Obrigatório": "-",
                "Regra": (
                    "Terça, quarta e quinta são dias rotineiros. Nos demais dias, "
                    "o usuário deve confirmar digitando a palavra continuar."
                ),
            },
        ]
    )
    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        exemplo.to_excel(writer, sheet_name="Molde Lançamento", index=False)
        instrucoes.to_excel(writer, sheet_name="Instruções", index=False)
        _ajustar_planilha_excel(writer)


def exportar_resultado_lancamento(
    caminho_saida: str,
    resultado: Dict[str, Any],
    planilha_original: pd.DataFrame,
    df_validos: pd.DataFrame,
    df_invalidos: pd.DataFrame,
) -> None:
    resumo = pd.DataFrame(
        [
            {"Indicador": "Total", "Valor": resultado.get("total", 0)},
            {"Indicador": "IDs válidos", "Valor": resultado.get("total_validos", 0)},
            {"Indicador": "Falhas de validação", "Valor": resultado.get("total_invalidos", 0)},
            {"Indicador": "Tarefas lançadas", "Valor": resultado.get("total_sucessos", 0)},
            {"Indicador": "Erros", "Valor": resultado.get("total_erros", 0)},
            {
                "Indicador": "Não processados por interrupção",
                "Valor": resultado.get("total_nao_processados", 0),
            },
            {
                "Indicador": "Execução interrompida",
                "Valor": "Sim" if resultado.get("interrompido") else "Não",
            },
            {"Indicador": "Duração", "Valor": resultado.get("duracao", "")},
            {
                "Indicador": "Data/Hora da exportação",
                "Valor": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            },
        ]
    )
    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        resumo.to_excel(writer, sheet_name="Resumo", index=False)
        resultado.get("logs", pd.DataFrame(columns=COLUNAS_LOG_LANCAMENTO)).to_excel(
            writer, sheet_name="Todos os Logs", index=False
        )
        resultado.get("sucessos", pd.DataFrame()).to_excel(
            writer, sheet_name="Sucessos", index=False
        )
        resultado.get("erros", pd.DataFrame()).to_excel(
            writer, sheet_name="Erros", index=False
        )
        resultado.get("nao_processados", pd.DataFrame()).to_excel(
            writer, sheet_name="Não Processados", index=False
        )
        _limpar_colunas_tecnicas(df_invalidos).to_excel(
            writer, sheet_name="Falhas Validação", index=False
        )
        _limpar_colunas_tecnicas(df_validos).to_excel(
            writer, sheet_name="IDs Válidos", index=False
        )
        planilha_original.to_excel(writer, sheet_name="Planilha Original", index=False)
        _ajustar_planilha_excel(writer)


def _limpar_colunas_tecnicas(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    colunas = [coluna for coluna in df.columns if not str(coluna).startswith("_")]
    return df[colunas].copy()


def _ajustar_planilha_excel(writer) -> None:
    preenchimento = PatternFill("solid", fgColor="1F4E78")
    fonte = Font(color="FFFFFF", bold=True)

    for ws in writer.sheets.values():
        ws.freeze_panes = "A2"
        if ws.max_row >= 1 and ws.max_column >= 1:
            ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.fill = preenchimento
            cell.font = fonte
            cell.alignment = Alignment(horizontal="center", vertical="center")

        for coluna_cells in ws.columns:
            maximo = 0
            letra = coluna_cells[0].column_letter
            for cell in coluna_cells:
                try:
                    maximo = max(maximo, len(str(cell.value or "")))
                except Exception:
                    pass
            ws.column_dimensions[letra].width = min(max(maximo + 2, 12), 70)


def exportar_resultado_divida(
    caminho_saida: str,
    resultado: Dict[str, Any],
    planilha_original: pd.DataFrame,
    df_validos: pd.DataFrame,
    df_invalidos: pd.DataFrame,
) -> None:
    resumo = pd.DataFrame(
        [
            {"Indicador": "Total da planilha", "Valor": resultado.get("total", 0)},
            {"Indicador": "Registros válidos", "Valor": resultado.get("total_validos", 0)},
            {"Indicador": "Erros de validação", "Valor": resultado.get("total_invalidos", 0)},
            {"Indicador": "Créditos cadastrados", "Valor": resultado.get("total_sucessos", 0)},
            {
                "Indicador": "Varreduras administrativas concluídas",
                "Valor": resultado.get("total_varreduras_sucesso", 0),
            },
            {
                "Indicador": "Falhas na varredura pós-cadastro",
                "Valor": resultado.get("total_varreduras_erro", 0),
            },
            {
                "Indicador": "Tarefas lançadas após o cadastro",
                "Valor": resultado.get("total_lancamentos_sucesso", 0),
            },
            {
                "Indicador": "Falhas no lançamento pós-cadastro",
                "Valor": resultado.get("total_lancamentos_erro", 0),
            },
            {"Indicador": "Erros totais", "Valor": resultado.get("total_erros", 0)},
            {
                "Indicador": "Não processados por interrupção",
                "Valor": resultado.get("total_nao_processados", 0),
            },
            {"Indicador": "Execução interrompida", "Valor": "Sim" if resultado.get("interrompido") else "Não"},
            {"Indicador": "Duração", "Valor": resultado.get("duracao", "")},
            {"Indicador": "Data/Hora da exportação", "Valor": datetime.now().strftime("%d/%m/%Y %H:%M:%S")},
        ]
    )

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        resumo.to_excel(writer, sheet_name="Resumo", index=False)
        resultado.get("logs", pd.DataFrame(columns=COLUNAS_LOG)).to_excel(
            writer, sheet_name="Todos os Logs", index=False
        )
        _limpar_colunas_tecnicas(resultado.get("sucessos", pd.DataFrame())).to_excel(
            writer, sheet_name="Sucessos", index=False
        )
        _limpar_colunas_tecnicas(resultado.get("erros", pd.DataFrame())).to_excel(
            writer, sheet_name="Erros", index=False
        )
        _limpar_colunas_tecnicas(
            resultado.get("nao_processados", pd.DataFrame())
        ).to_excel(writer, sheet_name="Não Processados", index=False)
        resultado.get("lancamento_logs", pd.DataFrame(columns=COLUNAS_LOG_LANCAMENTO)).to_excel(
            writer, sheet_name="Logs Lançamento", index=False
        )
        resultado.get("lancamento_sucessos", pd.DataFrame()).to_excel(
            writer, sheet_name="Tarefas Sucesso", index=False
        )
        resultado.get("lancamento_erros", pd.DataFrame()).to_excel(
            writer, sheet_name="Tarefas Erros", index=False
        )
        resultado.get("lancamento_nao_processados", pd.DataFrame()).to_excel(
            writer, sheet_name="Tarefas Não Proc", index=False
        )
        normalizar_dataframe_processos_varredura(
            resultado.get("varredura_processos", pd.DataFrame())
        ).to_excel(writer, sheet_name="Varredura Processos", index=False)
        resultado.get("varredura_ids", pd.DataFrame()).to_excel(
            writer, sheet_name="Varredura IDs", index=False
        )
        resultado.get("varredura_capas", pd.DataFrame()).to_excel(
            writer, sheet_name="Varredura Capas", index=False
        )
        resultado.get("varredura_juntadas", pd.DataFrame()).to_excel(
            writer, sheet_name="Varredura Juntadas", index=False
        )
        resultado.get("varredura_enderecos", pd.DataFrame()).to_excel(
            writer, sheet_name="Varredura Endereços", index=False
        )
        resultado.get("varredura_logs", pd.DataFrame()).to_excel(
            writer, sheet_name="Logs Varredura", index=False
        )
        _limpar_colunas_tecnicas(df_invalidos).to_excel(
            writer, sheet_name="Falhas Validação", index=False
        )
        _limpar_colunas_tecnicas(df_validos).to_excel(
            writer, sheet_name="Registros Válidos", index=False
        )
        planilha_original.to_excel(writer, sheet_name="Planilha Original", index=False)
        _ajustar_planilha_excel(writer)


def _resultado_cadastro_interrompido_antes_do_nucleo(
    df_validos: pd.DataFrame,
    df_invalidos: pd.DataFrame,
    mensagem: str,
) -> Dict[str, Any]:
    """Monta um resultado exportável quando a parada ocorre durante o login."""
    agora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    logs = []
    erros = []
    nao_processados = []

    for _, row in (df_invalidos if df_invalidos is not None else pd.DataFrame()).iterrows():
        item = row.to_dict()
        msg = item.get("ErrosValidacao", "Registro inválido.")
        logs.append({
            "DataHora": agora,
            "LinhaExcel": item.get("LinhaExcel", ""),
            "Ordem": item.get("Ordem", ""),
            "NUP": item.get("NUP", ""),
            "Devedor": item.get("DEVEDOR", ""),
            "DevedorNormalizado": item.get("DEVEDOR_NORMALIZADO", ""),
            "NumeroAuto": item.get("NUMERO2", item.get("NUMERO1", "")),
            "Numero1": item.get("NUMERO1", ""),
            "Numero2": item.get("NUMERO2", ""),
            "ValorOriginario": item.get("VALOR", ""),
            "Status": "ERRO_VALIDACAO",
            "Etapa": "VALIDACAO_PLANILHA",
            "Mensagem": msg,
        })
        erros.append(dict(item, Status="ERRO_VALIDACAO", Mensagem=msg))

    for _, row in (df_validos if df_validos is not None else pd.DataFrame()).iterrows():
        item = row.to_dict()
        logs.append({
            "DataHora": agora,
            "LinhaExcel": item.get("LinhaExcel", ""),
            "Ordem": item.get("Ordem", ""),
            "NUP": item.get("NUP", ""),
            "Devedor": item.get("DEVEDOR", ""),
            "DevedorNormalizado": item.get("DEVEDOR_NORMALIZADO", ""),
            "NumeroAuto": item.get("NUMERO2", item.get("NUMERO1", "")),
            "Numero1": item.get("NUMERO1", ""),
            "Numero2": item.get("NUMERO2", ""),
            "ValorOriginario": item.get("VALOR_NUMERICO", item.get("VALOR", "")),
            "Status": "NAO_PROCESSADO",
            "Etapa": "INTERRUPCAO_USUARIO",
            "Mensagem": mensagem,
        })
        nao_processados.append(dict(item, Status="NAO_PROCESSADO", Mensagem=mensagem))

    df_logs = pd.DataFrame(logs)
    for coluna in COLUNAS_LOG:
        if coluna not in df_logs.columns:
            df_logs[coluna] = ""
    df_logs = df_logs[COLUNAS_LOG]

    return {
        "logs": df_logs,
        "sucessos": pd.DataFrame(),
        "erros": pd.DataFrame(erros),
        "nao_processados": pd.DataFrame(nao_processados),
        "lancamento_logs": pd.DataFrame(columns=COLUNAS_LOG_LANCAMENTO),
        "lancamento_sucessos": pd.DataFrame(),
        "lancamento_erros": pd.DataFrame(),
        "lancamento_nao_processados": pd.DataFrame(),
        "total_lancamentos_sucesso": 0,
        "total_lancamentos_erro": 0,
        "varredura_logs": pd.DataFrame(),
        "varredura_ids": pd.DataFrame(),
        "varredura_capas": pd.DataFrame(),
        "varredura_juntadas": pd.DataFrame(),
        "varredura_enderecos": pd.DataFrame(),
        "varredura_processos": pd.DataFrame(columns=COLUNAS_PROCESSOS_VARREDURA),
        "total_varreduras_sucesso": 0,
        "total_varreduras_erro": 0,
        "interrompido": True,
        "total": len(df_validos) + len(df_invalidos),
        "total_validos": len(df_validos),
        "total_invalidos": len(df_invalidos),
        "total_sucessos": 0,
        "total_erros": len(df_invalidos),
        "total_nao_processados": len(df_validos),
        "duracao_segundos": 0,
        "duracao": "00:00:00",
    }


def _resultado_varredura_interrompida_antes_do_nucleo(
    df_validos: pd.DataFrame,
    mensagem: str,
) -> Dict[str, Any]:
    agora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
    logs = []
    for _, row in (df_validos if df_validos is not None else pd.DataFrame()).iterrows():
        item = row.to_dict()
        nup = str(item.get("NUP", ""))
        logs.append({
            "DataHora": agora,
            "Ordem": item.get("Ordem", ""),
            "LinhaExcel": item.get("LinhaExcel", ""),
            "NUP": nup,
            "NUPLimpo": "".join(ch for ch in nup if ch.isdigit()),
            "IDProcesso": "",
            "Etapa": "INTERRUPCAO_USUARIO",
            "Status": "NAO_PROCESSADO",
            "Mensagem": mensagem,
            "HTTPStatus": "",
            "RespostaResumo": "",
            "DuracaoSegundos": "",
            "OrigemExecucao": "SOLO",
        })
    return {
        "logs": pd.DataFrame(logs, columns=COLUNAS_LOG_VARREDURA),
        "ids": pd.DataFrame(),
        "capas": pd.DataFrame(),
        "juntadas": pd.DataFrame(),
        "enderecos": pd.DataFrame(),
        "processos": pd.DataFrame(columns=COLUNAS_PROCESSOS_VARREDURA),
        "invalidos": pd.DataFrame(),
        "interrompido": True,
        "total": len(df_validos),
        "total_processados": 0,
        "total_sucessos": 0,
        "total_erros": 0,
        "duracao_segundos": 0,
        "duracao": "00:00:00",
        "origem_execucao": "SOLO",
    }


# ==========================================================
# ABA FLET
# ==========================================================
def aba_admin_sapiens_divida(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
    modo: str = "cadastro",
):
    modo = str(modo or "cadastro").strip().casefold()
    if modo not in {"cadastro", "varredura", "lancamento"}:
        modo = "cadastro"
    pasta_base_saida = getattr(config, "PASTA_EXPORT_ADMIN", r"C:\Downloads")
    os.makedirs(pasta_base_saida, exist_ok=True)

    estado = {
        "arquivo": None,
        "originais": pd.DataFrame(),
        "validos": pd.DataFrame(),
        "invalidos": pd.DataFrame(),
        "resultado": None,
        "caminho_saida": None,
        "stop_event": None,
        "refresh_controle": None,
        "executando": False,
    }

    estado_varredura = {
        "arquivo": None,
        "originais": pd.DataFrame(),
        "validos": pd.DataFrame(),
        "invalidos": pd.DataFrame(),
        "resultado": None,
        "caminho_saida": None,
        "stop_event": None,
        "refresh_controle": None,
        "executando": False,
    }

    estado_lancamento = {
        "arquivo": None,
        "originais": pd.DataFrame(),
        "validos": pd.DataFrame(),
        "invalidos": pd.DataFrame(),
        "resultado": None,
        "caminho_saida": None,
        "stop_event": None,
        "refresh_controle": None,
        "executando": False,
    }

    eventos_interface = deque(maxlen=150)
    lock_eventos = threading.RLock()

    # ======================================================
    # CONTROLES DE ARQUIVO E AÇÃO
    # ======================================================
    txt_arquivo = ft.Text(
        "Nenhuma planilha selecionada.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )
    txt_saida = ft.Text(
        f"📁 Saída padrão: {pasta_base_saida}",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )
    txt_resumo_planilha = ft.Text(
        "",
        size=DEFAULT_FONT_SIZE,
        weight="bold",
        visible=False,
        selectable=True,
    )

    btn_molde = ft.ElevatedButton(
        "Gerar planilha molde",
        icon=ft.Icons.DOWNLOAD,
    )
    btn_selecionar = ft.ElevatedButton(
        "Selecionar planilha",
        icon=ft.Icons.UPLOAD_FILE,
    )
    btn_executar = ft.ElevatedButton(
        "Iniciar cadastramento",
        icon=ft.Icons.PLAY_ARROW,
        bgcolor=ft.Colors.GREEN_700,
        color=ft.Colors.WHITE,
        disabled=True,
    )
    btn_parar = ft.ElevatedButton(
        "Parar cadastramento",
        icon=ft.Icons.STOP_CIRCLE_OUTLINED,
        bgcolor=ft.Colors.RED_700,
        color=ft.Colors.WHITE,
        disabled=True,
        visible=False,
    )
    btn_abrir_resultado = ft.ElevatedButton(
        "Abrir XLSX gerado",
        icon=ft.Icons.TABLE_VIEW,
        visible=False,
    )
    btn_limpar = ft.ElevatedButton(
        "Limpar",
        icon=ft.Icons.CLEANING_SERVICES,
    )
    btn_entenda_mais = ft.ElevatedButton(
        "Entenda mais",
        icon=ft.Icons.HELP_OUTLINE,
        bgcolor=ft.Colors.INDIGO_600,
        color="white",
        height=34,
        tooltip=(
            "Abrir o guia técnico com o fluxo, validações, tratamentos e "
            "arquivos gerados pelas automações de cadastro e varredura."
        ),
    )
    chk_enderecos_automatico = ft.Checkbox(
        label="Incluir endereços na varredura automática",
        value=False,
        tooltip=(
            "Após cada cadastro bem-sucedido, consulta também os endereços dos "
            "interessados diferentes do DNIT. Isso acrescenta requisições à execução."
        ),
    )

    # ======================================================
    # PREVIEW
    # ======================================================
    tabela_preview = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("Linha", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("NUP", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("NUMERO1", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("NUMERO2", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Devedor", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Valor", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Validação", size=DEFAULT_FONT_SIZE)),
        ],
        rows=[],
        visible=False,
        data_text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    container_preview = ft.Container(
        content=ft.Row([tabela_preview], scroll=ft.ScrollMode.AUTO),
        height=260,
        padding=10,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_500),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
        visible=False,
    )

    # ======================================================
    # PAINEL DE PROGRESSO
    # ======================================================
    txt_percentual = ft.Text(
        "0,0%",
        size=20,
        weight="bold",
        color=ft.Colors.BLUE_700,
    )
    barra_progresso = ft.ProgressBar(value=0, expand=True)
    txt_status = ft.Text(
        "Aguardando o início do cadastramento.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.BLUE_700,
        weight="bold",
    )
    txt_processados = ft.Text("0 / 0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_restantes = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_sucessos = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_erros = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_varreduras_ok = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_varreduras_erro = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_lancamentos_ok = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_lancamentos_erro = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_velocidade = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_previsao = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_tempo_restante = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_tempo_decorrido = ft.Text("00:00:00", size=DEFAULT_FONT_SIZE + 1, weight="bold")

    def card_indicador(titulo: str, controle, icone):
        return ft.Container(
            content=ft.Row(
                [
                    ft.Icon(icone, size=22, color=ft.Colors.BLUE_700),
                    ft.Column(
                        [
                            ft.Text(
                                titulo,
                                size=max(10, DEFAULT_FONT_SIZE - 1),
                                color=ft.Colors.GREY_600,
                            ),
                            controle,
                        ],
                        spacing=1,
                    ),
                ],
                spacing=8,
            ),
            width=220,
            padding=10,
            border_radius=8,
            border=ft.border.all(1, ft.Colors.GREY_400),
            bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.ON_SURFACE),
        )

    painel_progresso = ft.Container(
        visible=False,
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.CLOUD_UPLOAD_OUTLINED, color=ft.Colors.BLUE_700),
                                ft.Text(
                                    "Cadastro no Sapiens Dívida",
                                    size=DEFAULT_FONT_SIZE + 2,
                                    weight="bold",
                                ),
                            ],
                            spacing=8,
                        ),
                        txt_percentual,
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                txt_status,
                ft.Row([barra_progresso]),
                ft.Row(
                    [
                        card_indicador("Processados", txt_processados, ft.Icons.CHECKLIST),
                        card_indicador("Restantes", txt_restantes, ft.Icons.PENDING_ACTIONS),
                        card_indicador("Cadastros concluídos", txt_sucessos, ft.Icons.CHECK_CIRCLE_OUTLINE),
                        card_indicador("Erros de cadastro", txt_erros, ft.Icons.ERROR_OUTLINE),
                        card_indicador("Varreduras concluídas", txt_varreduras_ok, ft.Icons.MANAGE_SEARCH),
                        card_indicador("Falhas na varredura", txt_varreduras_erro, ft.Icons.WARNING_AMBER_OUTLINED),
                        card_indicador("Tarefas lançadas", txt_lancamentos_ok, ft.Icons.TASK_ALT),
                        card_indicador("Falhas no lançamento", txt_lancamentos_erro, ft.Icons.ERROR_OUTLINE),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    [
                        card_indicador("Velocidade média", txt_velocidade, ft.Icons.SPEED),
                        card_indicador("Previsão de término", txt_previsao, ft.Icons.EVENT_AVAILABLE),
                        card_indicador("Tempo restante", txt_tempo_restante, ft.Icons.HOURGLASS_BOTTOM),
                        card_indicador("Tempo decorrido", txt_tempo_decorrido, ft.Icons.TIMER_OUTLINED),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
            ],
            spacing=10,
        ),
        padding=14,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.BLUE_300),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.BLUE),
    )

    log_execucao = ft.TextField(
        label="📝 Eventos relevantes",
        multiline=True,
        read_only=True,
        min_lines=10,
        max_lines=10,
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )

    file_picker = ft.FilePicker()
    page.overlay.append(file_picker)

    # ======================================================
    # GUIA TÉCNICO — ENTENDA MAIS
    # ======================================================
    def abrir_entenda_mais(e=None):
        dialogo = ft.AlertDialog(modal=True)

        def fechar_dialogo(ev=None):
            try:
                page.close(dialogo)
                return
            except Exception:
                pass

            try:
                dialogo.open = False
                page.update()
            except Exception:
                pass

        def item_regra(texto: str, destaque: bool = False):
            return ft.Container(
                content=ft.Text(
                    f"• {texto}",
                    size=DEFAULT_FONT_SIZE,
                    weight="bold" if destaque else None,
                    selectable=True,
                ),
                padding=ft.padding.only(left=4, right=4),
            )

        def secao(titulo: str, descricao: str, regras, icone, cor):
            controles = [
                ft.Row(
                    [
                        ft.Icon(icone, color=cor, size=22),
                        ft.Text(
                            titulo,
                            size=DEFAULT_FONT_SIZE + 2,
                            weight="bold",
                            color=cor,
                        ),
                    ],
                    spacing=8,
                ),
                ft.Text(
                    descricao,
                    size=DEFAULT_FONT_SIZE,
                    selectable=True,
                ),
            ]
            controles.extend(item_regra(regra) for regra in regras)
            return ft.Container(
                content=ft.Column(controles, spacing=6),
                padding=12,
                border_radius=10,
                border=ft.border.all(1, cor),
                bgcolor=ft.Colors.with_opacity(0.04, cor),
            )

        conteudo = ft.Column(
            [
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Text(
                                "Visão geral das automações",
                                size=DEFAULT_FONT_SIZE + 3,
                                weight="bold",
                            ),
                            ft.Text(
                                "O módulo Dívida reúne três rotinas integradas: o cadastro de créditos "
                                "no Sapiens Dívida, a varredura dos processos no Sapiens Administrativo e o "
                                "lançamento da fase 40. A varredura é automática após cada cadastro; "
                                "varredura e lançamento também podem ser executados de forma independente.",
                                size=DEFAULT_FONT_SIZE,
                                selectable=True,
                            ),
                        ],
                        spacing=6,
                    ),
                    padding=12,
                    border_radius=10,
                    bgcolor=ft.Colors.with_opacity(0.06, ft.Colors.INDIGO),
                    border=ft.border.all(1, ft.Colors.INDIGO_300),
                ),
                secao(
                    "1. Fluxo do cadastro no Sapiens Dívida",
                    "Etapas executadas para cada linha válida da planilha de cadastro.",
                    [
                        "Lê a planilha, normaliza os nomes das colunas e reorganiza os dados na ordem oficial do molde.",
                        "Ignora linhas totalmente vazias e separa os registros em válidos e inválidos antes de iniciar as requisições.",
                        "Obtém um token válido do Super Sapiens e mantém a renovação ativa durante a execução.",
                        "Pesquisa o devedor no Sapiens Dívida pelo CPF/CNPJ e somente aceita uma pessoa cujo documento retornado seja exatamente igual ao documento normalizado da planilha.",
                        "Cria o crédito pelo endpoint do Sapiens Dívida e registra IDs, número do crédito, resposta HTTP, duração e mensagem da operação.",
                        "Após um cadastro bem-sucedido, executa automaticamente a varredura do mesmo NUP no Sapiens Administrativo.",
                        "Na confirmação inicial, o usuário pode optar pelo lançamento da tarefa. Quando selecionado, o CréditoID retornado pelo cadastro cria a fase 40 — ANÁLISE PARA INSCRIÇÃO/VALIDAÇÃO.",
                        "Falhas na varredura ou no lançamento não desfazem o crédito já criado; cada etapa possui status e logs independentes.",
                    ],
                    ft.Icons.ACCOUNT_BALANCE_OUTLINED,
                    ft.Colors.BLUE_700,
                ),
                secao(
                    "2. Estrutura obrigatória da planilha de cadastro",
                    "As 24 colunas abaixo devem existir no arquivo. A ordem física pode ser diferente, pois o sistema reorganiza o conteúdo internamente.",
                    [
                        "NUP, CREDOR, COMPLEMENTO1, COMPLEMENTO2, NUMERO1, DEVEDOR, VENCIMENTO, MORA, SELIC, VALOR, MODALIDADE, NUMERO2, INFRACAO, NOTIFICACAO, CONSTITUICAO, DECURSO, REGIONAL, UNIDADE, ETIQUETA, POSTAGEM_NA, POSTAGEM_NP, DEFESA_PROTOCOLO, DEFESA_JULGAMENTO e DEFESA_CIENCIA.",
                        "As três colunas de defesa devem existir, embora seus valores possam permanecer vazios quando não houver defesa.",
                        "A ausência de qualquer coluna estrutural impede o carregamento da planilha e informa quais campos estão faltando.",
                    ],
                    ft.Icons.TABLE_VIEW,
                    ft.Colors.TEAL_700,
                ),
                secao(
                    "3. Validações dos campos do cadastro",
                    "Regras aplicadas antes de qualquer requisição de criação do crédito.",
                    [
                        "NUP: obrigatório e no formato exato 00000.000000/0000-00.",
                        "DEVEDOR: remove máscara e caracteres não numéricos, trata valores do Excel com .0 ou notação científica e recompõe zeros à esquerda em casos compatíveis. Deve resultar em 11 dígitos para CPF ou 14 para CNPJ. A validação local é por tamanho; a existência e a correspondência exata são confirmadas no Sapiens.",
                        "NUMERO1: obrigatório no padrão letra + 9 dígitos. É enviado como numeroCreditoSistemaOriginario.",
                        "NUMERO2: obrigatório no padrão letra + 9 dígitos. É enviado como numeroDocumentoOrigem.",
                        "VALOR: aceita número ou texto monetário com R$, ponto de milhar e vírgula decimal; deve ser finito e maior que zero.",
                        "VENCIMENTO, MORA, SELIC, INFRACAO, NOTIFICACAO, CONSTITUICAO e DECURSO: são datas obrigatórias e devem ser reconhecidas no padrão brasileiro, com leitura day-first.",
                        "Datas de cálculo: VENCIMENTO deve ser menor ou igual a MORA, e MORA menor ou igual a SELIC.",
                        "Datas administrativas: NOTIFICACAO deve ser menor ou igual a DECURSO, e DECURSO menor ou igual a CONSTITUICAO.",
                        "DEFESA_PROTOCOLO, DEFESA_JULGAMENTO e DEFESA_CIENCIA: são opcionais em conjunto. Se uma for preenchida, as três devem ser informadas e obedecer PROTOCOLO <= JULGAMENTO <= CIENCIA.",
                        "POSTAGEM_NA e POSTAGEM_NP: são opcionais; quando preenchidas, devem conter datas válidas e são acrescentadas à descrição complementar do crédito.",
                        "COMPLEMENTO1: é normalizado sem distinção de maiúsculas ou acentos. VELOCIDADE, AVANÇO, PESO e DEMAIS MULTAS são convertidos para os códigos de espécie configurados. Texto não reconhecido usa a espécie genérica e o fundamento legal padrão.",
                        "COMPLEMENTO2: forma a descrição complementar inicial e recebe também as datas de postagem NA/NP quando existentes.",
                        "ETIQUETA: é enviada ao campo postIt do crédito.",
                        "CREDOR, MODALIDADE, REGIONAL e UNIDADE: as colunas devem existir no molde; no payload atual são utilizados os IDs fixos configurados para DNIT/PFE-DNIT (credor 902, modalidade 2, regional 1423 e unidade responsável 3541).",
                        "Duplicidade: rejeita a repetição da mesma combinação NUP + NUMERO1 + NUMERO2 + DEVEDOR normalizado e informa a primeira linha em que o registro apareceu.",
                    ],
                    ft.Icons.FACT_CHECK_OUTLINED,
                    ft.Colors.GREEN_700,
                ),
                secao(
                    "4. Regras da varredura no Sapiens Administrativo",
                    "A mesma rotina atende a varredura automática pós-cadastro e a execução solo.",
                    [
                        "Varredura automática: recebe o NUP do crédito cadastrado com sucesso e inicia imediatamente a consulta administrativa.",
                        "Varredura solo: lê uma planilha contendo a coluna NUP, exige o mesmo formato oficial e rejeita NUPs duplicados.",
                        "A pesquisa inicial pode usar filtro por prefixo, mas o processo só é aceito quando o NUP retornado é exatamente igual ao solicitado.",
                        "Nenhum resultado, mais de um resultado exato ou processo sem ID são tratados como erro da varredura.",
                        "Após localizar o ID, consulta a capa e realiza uma requisição específica ao endpoint administrativo/interessado para identificar a modalidade e o documento de cada polo.",
                        "A classificação é independente da ordem da resposta: Número Devedor1/Polo1 representam prioritariamente o polo passivo; Número Devedor2/Polo2 representam o polo ativo. Quando a modalidade não está explícita, o DNIT (ID 7226) é priorizado como ativo e a pessoa diversa como passivo.",
                        "Consulta todas as páginas de juntadas não vinculadas, ordenadas da mais recente para a mais antiga, e consolida valor econômico, numeração, tipos de documento, quantidade, volume, descrição e situação ativa/inativa.",
                        "A consulta de endereços é opcional. Quando ativada, ignora o cadastro do DNIT, consulta os demais interessados e identifica o endereço principal.",
                        "A aba consolidada Processos mantém as 27 colunas históricas e acrescenta, de AB a AE, Número Devedor1, Polo1, Número Devedor2 e Polo2; IDs, capas, juntadas, endereços e logs continuam em abas próprias.",
                    ],
                    ft.Icons.MANAGE_SEARCH,
                    ft.Colors.INDIGO_700,
                ),
                secao(
                    "5. Regras do lançamento de tarefas",
                    "Criação da fase de análise para créditos recém-cadastrados ou informados em planilha.",
                    [
                        "O endpoint utilizado é POST /v1/divida/fase, com especieStatus 40 — ANÁLISE PARA INSCRIÇÃO/VALIDAÇÃO.",
                        "No fluxo integrado, o CréditoID é capturado diretamente da resposta do cadastro bem-sucedido; não é necessário informá-lo na planilha de cadastro.",
                        "Na execução solo, a planilha deve conter a coluna ID com identificadores numéricos positivos; IDs vazios, inválidos e duplicados são rejeitados antes da requisição.",
                        "Terça, quarta e quinta são dias rotineiros e não exigem confirmação adicional.",
                        "Na segunda, sexta, sábado ou domingo, o lançamento somente é liberado após o usuário digitar exatamente a palavra continuar no diálogo de confirmação.",
                        "Uma falha de lançamento é registrada separadamente e não reclassifica um crédito já criado como erro de cadastro.",
                        "A execução solo possui progresso, previsão, parada segura e XLSX com Resumo, Todos os Logs, Sucessos, Erros, Não Processados, Falhas Validação, IDs Válidos e Planilha Original.",
                    ],
                    ft.Icons.TASK_ALT,
                    ft.Colors.DEEP_PURPLE_700,
                ),
                secao(
                    "6. Token, requisições e tratamentos de falha",
                    "Proteções utilizadas para execuções longas e instabilidades do Super Sapiens.",
                    [
                        "Cada requisição utiliza o token mais recente salvo pelo módulo de login.",
                        "HTTP 401 ou 403 dispara tentativa de renovação imediata do token sem abrir uma nova janela de login.",
                        "HTTP 400 somente é tratado como bloqueio temporário quando a resposta contém indícios de limitação, bloqueio ou excesso de requisições; erros de negócio não são mascarados como bloqueio.",
                        "HTTP 423, 429, 502, 503 e 504 no cadastro, e os códigos temporários reconhecidos na varredura, acionam espera controlada e nova tentativa.",
                        "Falhas de conexão utilizam retentativas com espera progressiva. O cadastro possui até 4 tentativas por operação.",
                        "O intervalo mínimo entre requisições reduz o risco de bloqueio e pode ser interrompido pelo botão de parada.",
                        "Respostas HTTP não recuperáveis são registradas com código, etapa e resumo da resposta para auditoria.",
                    ],
                    ft.Icons.SECURITY_OUTLINED,
                    ft.Colors.ORANGE_800,
                ),
                secao(
                    "7. Parada segura e preservação dos resultados",
                    "Comportamento dos botões Parar cadastramento e Parar varredura.",
                    [
                        "A parada é cooperativa: não inicia um novo registro e interrompe esperas e retentativas assim que possível.",
                        "Os navegadores Selenium registrados pelo módulo do Super Sapiens são encerrados.",
                        "O refresh periódico do token é finalizado ao encerrar a rotina.",
                        "Tudo o que já foi cadastrado, consultado ou validado é preservado e exportado.",
                        "Os registros válidos ainda não iniciados são marcados como NAO_PROCESSADO.",
                        "Se a parada ocorrer durante a preparação ou login, ainda assim é criado um XLSX parcial com falhas de validação, registros válidos e itens não processados.",
                    ],
                    ft.Icons.STOP_CIRCLE_OUTLINED,
                    ft.Colors.RED_700,
                ),
                secao(
                    "8. Arquivos XLSX e rastreabilidade",
                    "Os resultados são separados em abas para facilitar conferência e auditoria.",
                    [
                        "Cadastro integrado: Resumo, Todos os Logs, Sucessos, Erros, Não Processados, Logs Lançamento, Tarefas Sucesso, Tarefas Erros, Tarefas Não Proc, Varredura Processos, Varredura IDs, Varredura Capas, Varredura Juntadas, Varredura Endereços, Logs Varredura, Falhas Validação, Registros Válidos e Planilha Original.",
                        "Varredura solo: Resumo, Processos, IDs Processos, Capas, Juntadas, Endereços, Todos os Logs, NUPs Válidos, Falhas Validação e Planilha Original.",
                        "Os cabeçalhos são formatados, as planilhas recebem autofiltro, congelamento da primeira linha e ajuste automático de largura.",
                        "Os logs exibidos na tela são limitados aos eventos recentes para preservar o desempenho; o XLSX mantém o histórico completo produzido pela execução.",
                    ],
                    ft.Icons.DESCRIPTION_OUTLINED,
                    ft.Colors.PURPLE_700,
                ),
            ],
            spacing=10,
            scroll=ft.ScrollMode.AUTO,
        )

        dialogo.title = ft.Row(
            [
                ft.Icon(ft.Icons.INFO_OUTLINE, color=ft.Colors.INDIGO_700),
                ft.Text(
                    "Entenda mais — Cadastro, Varredura e Lançamento Sapiens",
                    size=DEFAULT_FONT_SIZE + 4,
                    weight="bold",
                ),
            ],
            spacing=8,
        )
        dialogo.content = ft.Container(
            width=920,
            height=650,
            content=conteudo,
            padding=4,
        )
        dialogo.actions = [
            ft.ElevatedButton(
                "Fechar",
                icon=ft.Icons.CLOSE,
                on_click=fechar_dialogo,
            )
        ]
        dialogo.actions_alignment = ft.MainAxisAlignment.END

        try:
            page.open(dialogo)
        except Exception:
            page.dialog = dialogo
            dialogo.open = True
            page.update()

    # ======================================================
    # HELPERS DE INTERFACE
    # ======================================================
    def atualizar_logs_interface() -> None:
        with lock_eventos:
            log_execucao.value = "\n".join(eventos_interface)
        try:
            page.update()
        except Exception:
            pass

    def adicionar_log(mensagem: str) -> None:
        texto = str(mensagem or "").strip()
        if not texto:
            return
        horario = datetime.now().strftime("%H:%M:%S")
        with lock_eventos:
            eventos_interface.append(f"[{horario}] {texto}")
        atualizar_logs_interface()

    def atualizar_progresso(dados: Dict[str, Any]) -> None:
        try:
            total = int(dados.get("total") or 0)
            processados = int(dados.get("processados") or 0)
            percentual = float(dados.get("percentual") or 0.0)
            painel_progresso.visible = True
            txt_percentual.value = f"{percentual:.1f}%".replace(".", ",")
            barra_progresso.value = min(max(percentual / 100, 0), 1)
            txt_status.value = str(dados.get("status") or "Processando...")
            txt_processados.value = f"{processados} / {total}"
            txt_restantes.value = str(dados.get("restantes") or 0)
            txt_sucessos.value = str(dados.get("sucessos") or 0)
            txt_erros.value = str(dados.get("erros") or 0)
            txt_varreduras_ok.value = str(dados.get("varreduras_sucesso") or 0)
            txt_varreduras_erro.value = str(dados.get("varreduras_erro") or 0)
            txt_lancamentos_ok.value = str(dados.get("lancamentos_sucesso") or 0)
            txt_lancamentos_erro.value = str(dados.get("lancamentos_erro") or 0)
            txt_velocidade.value = str(dados.get("velocidade_media") or "Calculando...")
            txt_previsao.value = str(dados.get("previsao_termino") or "Calculando...")
            txt_tempo_restante.value = str(dados.get("tempo_restante") or "Calculando...")
            txt_tempo_decorrido.value = str(dados.get("tempo_decorrido") or "00:00:00")
            page.update()
        except Exception:
            pass

    def atualizar_preview() -> None:
        tabela_preview.rows.clear()
        validos = estado["validos"]
        invalidos = estado["invalidos"]

        itens = []
        for _, row in validos.head(5).iterrows():
            itens.append((row.to_dict(), "✅ Válido"))
        quantidade_restante = max(0, 8 - len(itens))
        for _, row in invalidos.head(quantidade_restante).iterrows():
            itens.append((row.to_dict(), "❌ " + str(row.get("ErrosValidacao", "Inválido"))[:90]))

        for row, validacao in itens:
            tabela_preview.rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(row.get("LinhaExcel", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.get("NUP", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.get("NUMERO1", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.get("NUMERO2", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.get("DEVEDOR", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.get("VALOR", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(validacao, size=DEFAULT_FONT_SIZE)),
                    ]
                )
            )

        total = len(validos) + len(invalidos)
        txt_resumo_planilha.value = (
            f"📄 Registros identificados: {total} | "
            f"Válidos para cadastro: {len(validos)} | "
            f"Falhas de validação: {len(invalidos)}."
        )
        txt_resumo_planilha.visible = total > 0
        tabela_preview.visible = total > 0
        container_preview.visible = total > 0
        btn_executar.disabled = len(validos) == 0 or estado["executando"]
        page.update()

    def resetar_progresso() -> None:
        txt_percentual.value = "0,0%"
        barra_progresso.value = 0
        txt_status.value = "Aguardando o início do cadastramento."
        txt_processados.value = "0 / 0"
        txt_restantes.value = "0"
        txt_sucessos.value = "0"
        txt_erros.value = "0"
        txt_varreduras_ok.value = "0"
        txt_varreduras_erro.value = "0"
        txt_velocidade.value = "Calculando..."
        txt_previsao.value = "Calculando..."
        txt_tempo_restante.value = "Calculando..."
        txt_tempo_decorrido.value = "00:00:00"
        painel_progresso.visible = False

    # ======================================================
    # AÇÕES DE ARQUIVO
    # ======================================================
    def baixar_molde(e=None):
        try:
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            caminho = os.path.join(
                pasta_base_saida,
                f"molde_cadastro_sapiens_divida_{ts}.xlsx",
            )
            gerar_planilha_molde_divida(caminho)
            mostrar_alerta(
                ft,
                page,
                "Molde gerado",
                f"✅ Planilha molde gerada em:\n{caminho}",
                tipo="success",
            )
            abrir_pasta_exportacao(caminho)
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro ao gerar molde", str(ex), tipo="error")
        finally:
            page.update()

    def selecionar_planilha(e=None):
        file_picker.pick_files(
            allow_multiple=False,
            allowed_extensions=["xlsx", "xls"],
        )

    def on_file_picked(e):
        try:
            if not e.files:
                return
            caminho = e.files[0].path
            dados = ler_e_validar_planilha_divida(caminho)
            estado["arquivo"] = caminho
            estado["originais"] = dados["originais"]
            estado["validos"] = dados["validos"]
            estado["invalidos"] = dados["invalidos"]
            estado["resultado"] = None
            estado["caminho_saida"] = None

            txt_arquivo.value = f"📄 Planilha selecionada: {caminho}"
            btn_abrir_resultado.visible = False
            resetar_progresso()
            atualizar_preview()

            tipo = "success" if dados["invalidos"].empty else "warning"
            mostrar_alerta(
                ft,
                page,
                "Planilha analisada",
                (
                    f"Registros válidos: {len(dados['validos'])}\n"
                    f"Falhas de validação: {len(dados['invalidos'])}\n\n"
                    "As falhas serão incluídas no XLSX final e não serão enviadas ao Sapiens."
                ),
                tipo=tipo,
            )
        except Exception as ex:
            estado["arquivo"] = None
            estado["originais"] = pd.DataFrame()
            estado["validos"] = pd.DataFrame()
            estado["invalidos"] = pd.DataFrame()
            btn_executar.disabled = True
            container_preview.visible = False
            txt_resumo_planilha.visible = False
            mostrar_alerta(ft, page, "Validação da planilha", str(ex), tipo="error")
        finally:
            page.update()

    def abrir_resultado(e=None):
        caminho = estado.get("caminho_saida")
        if caminho and os.path.exists(caminho):
            abrir_pasta_exportacao(caminho)
        else:
            mostrar_alerta(
                ft,
                page,
                "Arquivo não encontrado",
                "O XLSX da execução ainda não foi gerado.",
                tipo="warning",
            )
            page.update()

    def limpar(e=None):
        if estado["executando"]:
            mostrar_alerta(
                ft,
                page,
                "Execução em andamento",
                "Pare ou aguarde o cadastramento antes de limpar a tela.",
                tipo="warning",
            )
            return
        estado.update(
            {
                "arquivo": None,
                "originais": pd.DataFrame(),
                "validos": pd.DataFrame(),
                "invalidos": pd.DataFrame(),
                "resultado": None,
                "caminho_saida": None,
                "stop_event": None,
            }
        )
        txt_arquivo.value = "Nenhuma planilha selecionada."
        txt_resumo_planilha.visible = False
        container_preview.visible = False
        tabela_preview.rows.clear()
        btn_executar.disabled = True
        btn_abrir_resultado.visible = False
        with lock_eventos:
            eventos_interface.clear()
            log_execucao.value = ""
        resetar_progresso()
        page.update()

    # ======================================================
    # PARADA E EXECUÇÃO
    # ======================================================
    def parar_cadastramento(e=None):
        stop_event = estado.get("stop_event")
        if stop_event and not stop_event.is_set():
            stop_event.set()
            btn_parar.disabled = True
            btn_parar.text = "Parada solicitada..."
            txt_status.value = (
                "Parada solicitada. A automação finalizará a requisição atual e não iniciará o próximo cadastro."
            )
            adicionar_log(
                "🛑 Parada solicitada pelo usuário. A interrupção ocorrerá de forma segura após a requisição atual."
            )
            encerrar_navegadores_super_sapiens(log=adicionar_log)
            page.update()

    def executar_confirmado(
        df_validos: pd.DataFrame,
        df_invalidos: pd.DataFrame,
        executar_lancamento: bool = False,
        confirmacao_dia_atipico: bool = False,
    ):
        if estado_varredura["executando"]:
            mostrar_alerta(
                ft,
                page,
                "Execução em andamento",
                "A varredura solo está em execução. Aguarde ou solicite a parada antes do cadastro.",
                tipo="warning",
            )
            return

        estado["executando"] = True
        estado["stop_event"] = threading.Event()
        estado["resultado"] = None
        estado["caminho_saida"] = None

        btn_executar.disabled = True
        btn_executar.text = "Cadastrando..."
        btn_selecionar.disabled = True
        btn_molde.disabled = True
        btn_limpar.disabled = True
        btn_parar.visible = True
        btn_parar.disabled = False
        btn_parar.text = "Parar cadastramento"
        btn_abrir_resultado.visible = False
        painel_progresso.visible = True

        btn_executar_varredura.disabled = True
        btn_selecionar_varredura.disabled = True
        btn_molde_varredura.disabled = True
        btn_limpar_varredura.disabled = True
        chk_enderecos_solo.disabled = True
        chk_enderecos_automatico.disabled = True

        with lock_eventos:
            eventos_interface.clear()
            log_execucao.value = ""
        resetar_progresso()
        painel_progresso.visible = True
        page.update()

        def task():
            try:
                bloquear()
                adicionar_log("🔐 Obtendo token do Super Sapiens...")
                token = obter_token()
                if not token:
                    raise RuntimeError("Não foi possível obter um token válido do Super Sapiens.")

                estado["refresh_controle"] = refresh_token_periodicamente(
                    intervalo_refresh_min=45,
                    intervalo_ping_min=5,
                    log=adicionar_log,
                )
                adicionar_log(
                    f"🚀 Iniciando cadastro de {len(df_validos)} registro(s) válido(s). "
                    f"Falhas prévias de validação: {len(df_invalidos)}."
                )

                resultado = executar_cadastro_divida(
                    df_validos=df_validos,
                    df_invalidos=df_invalidos,
                    token=token,
                    stop_event=estado["stop_event"],
                    log=adicionar_log,
                    progresso=atualizar_progresso,
                    executar_varredura_automatica=True,
                    incluir_enderecos_varredura=bool(chk_enderecos_automatico.value),
                    executar_lancamento_automatico=bool(executar_lancamento),
                    confirmacao_dia_atipico_lancamento=bool(confirmacao_dia_atipico),
                )
                estado["resultado"] = resultado

                # Usa o mesmo repositório do Cadastramento Integrado. A
                # persistência ocorre somente após o backend confirmar a criação
                # do crédito e considera exclusivamente resultado["sucessos"].
                execucao_id_banco = (
                    f"CADASTRO_SAPIENS_SOLO-{uuid.uuid4()}"
                )
                try:
                    persistencia_nups = persistir_nups_cadastrados_solo(
                        resultado=resultado,
                        execucao_id=execucao_id_banco,
                    )
                except Exception as ex_persistencia:
                    raise RuntimeError(
                        "Os créditos foram processados pelo Sapiens, mas não foi "
                        "possível atualizar o banco local de NUPs cadastrados. "
                        "O XLSX será preservado para conferência. Erro: "
                        f"{ex_persistencia}"
                    ) from ex_persistencia

                resultado["persistencia_nups"] = persistencia_nups
                adicionar_log(
                    "🗃️ Banco local de NUPs atualizado. "
                    f"Sucessos recebidos: {persistencia_nups.get('recebidos', 0)} | "
                    f"Inseridos: {persistencia_nups.get('inseridos', 0)} | "
                    f"Já existentes: {persistencia_nups.get('ja_existentes', 0)} | "
                    f"Execução: {execucao_id_banco}."
                )

                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Cadastro_Sapiens_Divida_{ts}",
                )
                os.makedirs(pasta_saida, exist_ok=True)
                caminho_xlsx = os.path.join(
                    pasta_saida,
                    f"logs_cadastro_sapiens_divida_{ts}.xlsx",
                )
                exportar_resultado_divida(
                    caminho_saida=caminho_xlsx,
                    resultado=resultado,
                    planilha_original=estado["originais"],
                    df_validos=df_validos,
                    df_invalidos=df_invalidos,
                )
                estado["caminho_saida"] = caminho_xlsx
                btn_abrir_resultado.visible = True

                interrompido = resultado.get("interrompido", False)
                adicionar_log(
                    (
                        "🏁 Execução interrompida e logs preservados. "
                        if interrompido
                        else "🎉 Execução finalizada. "
                    )
                    + f"Sucessos: {resultado.get('total_sucessos', 0)} | "
                    + f"Erros: {resultado.get('total_erros', 0)} | "
                    + f"Varreduras concluídas: {resultado.get('total_varreduras_sucesso', 0)} | "
                    + f"Falhas de varredura: {resultado.get('total_varreduras_erro', 0)} | "
                    + f"Tarefas lançadas: {resultado.get('total_lancamentos_sucesso', 0)} | "
                    + f"Falhas de lançamento: {resultado.get('total_lancamentos_erro', 0)} | "
                    + f"Não processados: {resultado.get('total_nao_processados', 0)} | "
                    + f"Duração: {resultado.get('duracao', '')}."
                )

                mostrar_alerta(
                    ft,
                    page,
                    "Cadastro interrompido" if interrompido else "Cadastro finalizado",
                    (
                        f"Créditos cadastrados: {resultado.get('total_sucessos', 0)}\n"
                        f"Erros de cadastro/validação: {resultado.get('total_erros', 0)}\n"
                        f"Varreduras administrativas concluídas: {resultado.get('total_varreduras_sucesso', 0)}\n"
                        f"Falhas na varredura pós-cadastro: {resultado.get('total_varreduras_erro', 0)}\n"
                        f"Tarefas lançadas: {resultado.get('total_lancamentos_sucesso', 0)}\n"
                        f"Falhas no lançamento: {resultado.get('total_lancamentos_erro', 0)}\n"
                        f"Não processados: {resultado.get('total_nao_processados', 0)}\n"
                        f"Duração: {resultado.get('duracao', '')}\n\n"
                        f"Todos os logs foram salvos em:\n{caminho_xlsx}"
                    ),
                    tipo=(
                        "warning"
                        if interrompido or resultado.get("total_erros", 0) > 0
                        else "success"
                    ),
                )

            except Exception as ex:
                parada_solicitada = bool(
                    estado.get("stop_event") and estado["stop_event"].is_set()
                )
                if parada_solicitada:
                    adicionar_log(
                        "🛑 Cadastro interrompido durante a preparação/login. "
                        "Gerando XLSX parcial com todos os registros preservados."
                    )
                else:
                    adicionar_log(f"❌ Erro geral no cadastro: {ex}")
                    adicionar_log(traceback.format_exc())

                resultado = estado.get("resultado")
                if not resultado and parada_solicitada:
                    resultado = _resultado_cadastro_interrompido_antes_do_nucleo(
                        df_validos=df_validos,
                        df_invalidos=df_invalidos,
                        mensagem=(
                            "Registro não processado porque a execução foi interrompida "
                            "pelo usuário antes do início do núcleo de cadastro."
                        ),
                    )
                    estado["resultado"] = resultado

                caminho_xlsx = None
                if resultado:
                    try:
                        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                        pasta_saida = os.path.join(
                            pasta_base_saida,
                            f"Cadastro_Sapiens_Divida_{ts}",
                        )
                        os.makedirs(pasta_saida, exist_ok=True)
                        sufixo = "INTERROMPIDO" if parada_solicitada else "ERRO"
                        caminho_xlsx = os.path.join(
                            pasta_saida,
                            f"logs_cadastro_sapiens_divida_{sufixo}_{ts}.xlsx",
                        )
                        exportar_resultado_divida(
                            caminho_saida=caminho_xlsx,
                            resultado=resultado,
                            planilha_original=estado["originais"],
                            df_validos=df_validos,
                            df_invalidos=df_invalidos,
                        )
                        estado["caminho_saida"] = caminho_xlsx
                        btn_abrir_resultado.visible = True
                        adicionar_log(f"💾 XLSX parcial gerado em: {caminho_xlsx}")
                    except Exception as ex_exportacao:
                        adicionar_log(
                            f"❌ Não foi possível gerar o XLSX parcial: {ex_exportacao}"
                        )

                mostrar_alerta(
                    ft,
                    page,
                    "Cadastro interrompido" if parada_solicitada else "Erro no cadastro Sapiens Dívida",
                    (
                        "A execução foi interrompida e o navegador foi encerrado.\n\n"
                        f"Logs parciais: {caminho_xlsx or 'não foi possível gerar o arquivo'}"
                        if parada_solicitada
                        else str(ex)
                    ),
                    tipo="warning" if parada_solicitada else "error",
                )

            finally:
                try:
                    parar_refresh_token_periodico(estado.get("refresh_controle"))
                except Exception:
                    pass
                if estado.get("stop_event") and estado["stop_event"].is_set():
                    encerrar_navegadores_super_sapiens(log=adicionar_log)
                estado["refresh_controle"] = None
                estado["executando"] = False
                btn_executar.text = "Iniciar cadastramento"
                btn_executar.disabled = estado["validos"].empty
                btn_selecionar.disabled = False
                btn_molde.disabled = False
                btn_limpar.disabled = False
                btn_parar.visible = False
                btn_parar.disabled = True
                btn_parar.text = "Parar cadastramento"
                chk_enderecos_automatico.disabled = False

                btn_executar_varredura.disabled = estado_varredura["validos"].empty
                btn_selecionar_varredura.disabled = False
                btn_molde_varredura.disabled = False
                btn_limpar_varredura.disabled = False
                chk_enderecos_solo.disabled = False
                desbloquear()
                page.update()

        threading.Thread(target=task, daemon=True).start()

    def abrir_confirmacao(e=None):
        try:
            if estado_varredura["executando"] or estado_lancamento["executando"]:
                raise ValueError("Existe outra automação deste módulo em execução.")
            if not estado.get("arquivo"):
                raise ValueError("Selecione uma planilha antes de iniciar.")

            dados = ler_e_validar_planilha_divida(estado["arquivo"])
            estado["originais"] = dados["originais"]
            estado["validos"] = dados["validos"]
            estado["invalidos"] = dados["invalidos"]
            atualizar_preview()

            if dados["validos"].empty:
                raise ValueError(
                    "Nenhum registro válido foi encontrado. Corrija a planilha antes de executar."
                )

            dialogo = ft.AlertDialog(modal=True)
            dia_livre = dia_livre_para_lancamento()
            chk_lancamento = ft.Checkbox(
                label="Também lançar a tarefa do crédito após cada cadastro bem-sucedido",
                value=False,
            )
            txt_confirmacao = ft.TextField(
                label=f"Digite {PALAVRA_CONFIRMACAO} para autorizar o lançamento hoje",
                visible=False,
                width=420,
            )
            aviso_dia = ft.Container(
                visible=False,
                padding=10,
                border_radius=8,
                bgcolor=ft.Colors.with_opacity(0.10, ft.Colors.AMBER),
                border=ft.border.all(1, ft.Colors.AMBER_500),
                content=ft.Row(
                    [
                        ft.Icon(ft.Icons.WARNING_AMBER_OUTLINED, color=ft.Colors.AMBER_800),
                        ft.Text(
                            (
                                f"Hoje é {nome_dia_semana()}. Terça, quarta e quinta são os dias "
                                f"rotineiros para lançamento de tarefas. Para prosseguir hoje, "
                                f"digite '{PALAVRA_CONFIRMACAO}' no campo abaixo."
                            ),
                            size=DEFAULT_FONT_SIZE,
                            color=ft.Colors.AMBER_900,
                        ),
                    ],
                    spacing=8,
                ),
            )

            btn_confirmar = ft.ElevatedButton(
                "Confirmar e iniciar",
                icon=ft.Icons.PLAY_ARROW,
                bgcolor=ft.Colors.GREEN_700,
                color=ft.Colors.WHITE,
            )

            def atualizar_regra_lancamento(ev=None):
                selecionado = bool(chk_lancamento.value)
                exige_palavra = selecionado and not dia_livre
                aviso_dia.visible = exige_palavra
                txt_confirmacao.visible = exige_palavra
                btn_confirmar.disabled = bool(
                    exige_palavra and not confirmacao_dia_atipico_valida(txt_confirmacao.value)
                )
                page.update()

            def cancelar(ev=None):
                try:
                    page.close(dialogo)
                except Exception:
                    dialogo.open = False
                    page.update()

            def confirmar(ev=None):
                executar_lancamento = bool(chk_lancamento.value)
                confirmacao_atipica = bool(
                    dia_livre
                    or not executar_lancamento
                    or confirmacao_dia_atipico_valida(txt_confirmacao.value)
                )
                if executar_lancamento and not confirmacao_atipica:
                    mostrar_alerta(
                        ft,
                        page,
                        "Confirmação necessária",
                        f"Digite a palavra {PALAVRA_CONFIRMACAO} para autorizar o lançamento hoje.",
                        tipo="warning",
                    )
                    return
                try:
                    page.close(dialogo)
                except Exception:
                    dialogo.open = False
                    page.update()
                executar_confirmado(
                    dados["validos"].copy(),
                    dados["invalidos"].copy(),
                    executar_lancamento=executar_lancamento,
                    confirmacao_dia_atipico=confirmacao_atipica,
                )

            chk_lancamento.on_change = atualizar_regra_lancamento
            txt_confirmacao.on_change = atualizar_regra_lancamento
            btn_confirmar.on_click = confirmar

            dialogo.title = ft.Text("Confirmar cadastro no Sapiens Dívida")
            dialogo.content = ft.Container(
                width=680,
                content=ft.Column(
                    [
                        ft.Text(
                            "A automação consultará o CPF/CNPJ, criará o crédito e, após cada sucesso, "
                            "executará a varredura do mesmo NUP no Sapiens Administrativo.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Text(
                            (
                                f"Registros válidos a cadastrar: {len(dados['validos'])}\n"
                                f"Falhas de validação que não serão enviadas: {len(dados['invalidos'])}\n"
                                f"Valor total dos registros válidos: R$ "
                                f"{dados['validos']['VALOR_NUMERICO'].sum():,.2f}"
                            ).replace(",", "X").replace(".", ",").replace("X", "."),
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                            selectable=True,
                        ),
                        ft.Divider(),
                        chk_lancamento,
                        ft.Text(
                            "Quando selecionado, o CréditoID retornado pelo cadastro é usado para criar "
                            "a fase de espécie 40 — ANÁLISE PARA INSCRIÇÃO/VALIDAÇÃO.",
                            size=DEFAULT_FONT_SIZE,
                            italic=True,
                        ),
                        aviso_dia,
                        txt_confirmacao,
                        ft.Divider(),
                        ft.Text(
                            "O botão Parar cadastramento interrompe o fluxo de forma cooperativa: "
                            "a requisição já iniciada termina e nenhuma nova etapa é iniciada. "
                            "O XLSX parcial é gerado com tudo o que foi processado.",
                            size=DEFAULT_FONT_SIZE,
                            color=ft.Colors.AMBER_800,
                        ),
                    ],
                    spacing=10,
                    tight=True,
                    scroll=ft.ScrollMode.AUTO,
                ),
            )
            dialogo.actions = [
                ft.TextButton("Cancelar", on_click=cancelar),
                btn_confirmar,
            ]
            dialogo.actions_alignment = ft.MainAxisAlignment.END
            atualizar_regra_lancamento()
            try:
                page.open(dialogo)
            except Exception:
                page.dialog = dialogo
                dialogo.open = True
                page.update()

        except Exception as ex:
            mostrar_alerta(ft, page, "Validação", str(ex), tipo="error")
            page.update()

    # ======================================================
    # VARREDURA ADMINISTRATIVA SOLO
    # ======================================================
    eventos_varredura = deque(maxlen=150)
    lock_eventos_varredura = threading.RLock()

    txt_arquivo_varredura = ft.Text(
        "Nenhuma planilha de varredura selecionada.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )
    txt_resumo_varredura = ft.Text(
        "",
        size=DEFAULT_FONT_SIZE,
        weight="bold",
        visible=False,
        selectable=True,
    )
    chk_enderecos_solo = ft.Checkbox(
        label="Incluir endereços dos interessados na varredura solo",
        value=False,
    )

    btn_molde_varredura = ft.ElevatedButton(
        "Gerar molde da varredura",
        icon=ft.Icons.DOWNLOAD,
    )
    btn_selecionar_varredura = ft.ElevatedButton(
        "Selecionar planilha de NUPs",
        icon=ft.Icons.UPLOAD_FILE,
    )
    btn_executar_varredura = ft.ElevatedButton(
        "Iniciar varredura solo",
        icon=ft.Icons.MANAGE_SEARCH,
        bgcolor=ft.Colors.INDIGO_700,
        color=ft.Colors.WHITE,
        disabled=True,
    )
    btn_parar_varredura = ft.ElevatedButton(
        "Parar varredura",
        icon=ft.Icons.STOP_CIRCLE_OUTLINED,
        bgcolor=ft.Colors.RED_700,
        color=ft.Colors.WHITE,
        disabled=True,
        visible=False,
    )
    btn_abrir_varredura = ft.ElevatedButton(
        "Abrir XLSX da varredura",
        icon=ft.Icons.TABLE_VIEW,
        visible=False,
    )
    btn_limpar_varredura = ft.ElevatedButton(
        "Limpar varredura",
        icon=ft.Icons.CLEANING_SERVICES,
    )

    tabela_preview_varredura = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("Linha", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("NUP", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Validação", size=DEFAULT_FONT_SIZE)),
        ],
        rows=[],
        visible=False,
        data_text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    container_preview_varredura = ft.Container(
        content=ft.Row([tabela_preview_varredura], scroll=ft.ScrollMode.AUTO),
        height=220,
        padding=10,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_500),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
        visible=False,
    )

    txt_percentual_varredura = ft.Text(
        "0,0%", size=20, weight="bold", color=ft.Colors.INDIGO_700
    )
    barra_varredura = ft.ProgressBar(value=0, expand=True)
    txt_status_varredura = ft.Text(
        "Aguardando o início da varredura.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.INDIGO_700,
        weight="bold",
    )
    txt_processados_varredura = ft.Text("0 / 0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_restantes_varredura = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_sucessos_varredura = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_erros_varredura = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_velocidade_varredura = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_previsao_varredura = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_restante_varredura = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_decorrido_varredura = ft.Text("00:00:00", size=DEFAULT_FONT_SIZE + 1, weight="bold")

    painel_varredura = ft.Container(
        visible=False,
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.MANAGE_SEARCH, color=ft.Colors.INDIGO_700),
                                ft.Text(
                                    "Varredura do Sapiens Administrativo",
                                    size=DEFAULT_FONT_SIZE + 2,
                                    weight="bold",
                                ),
                            ],
                            spacing=8,
                        ),
                        txt_percentual_varredura,
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                txt_status_varredura,
                ft.Row([barra_varredura]),
                ft.Row(
                    [
                        card_indicador("Processados", txt_processados_varredura, ft.Icons.CHECKLIST),
                        card_indicador("Restantes", txt_restantes_varredura, ft.Icons.PENDING_ACTIONS),
                        card_indicador("Sucessos", txt_sucessos_varredura, ft.Icons.CHECK_CIRCLE_OUTLINE),
                        card_indicador("Erros", txt_erros_varredura, ft.Icons.ERROR_OUTLINE),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    [
                        card_indicador("Velocidade média", txt_velocidade_varredura, ft.Icons.SPEED),
                        card_indicador("Previsão de término", txt_previsao_varredura, ft.Icons.EVENT_AVAILABLE),
                        card_indicador("Tempo restante", txt_restante_varredura, ft.Icons.HOURGLASS_BOTTOM),
                        card_indicador("Tempo decorrido", txt_decorrido_varredura, ft.Icons.TIMER_OUTLINED),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
            ],
            spacing=10,
        ),
        padding=14,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.INDIGO_300),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.INDIGO),
    )

    log_varredura = ft.TextField(
        label="📝 Eventos da varredura solo",
        multiline=True,
        read_only=True,
        min_lines=9,
        max_lines=9,
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )

    file_picker_varredura = ft.FilePicker()
    page.overlay.append(file_picker_varredura)

    def atualizar_logs_varredura() -> None:
        with lock_eventos_varredura:
            log_varredura.value = "\n".join(eventos_varredura)
        try:
            page.update()
        except Exception:
            pass

    def adicionar_log_varredura(mensagem: str) -> None:
        texto = str(mensagem or "").strip()
        if not texto:
            return
        horario = datetime.now().strftime("%H:%M:%S")
        with lock_eventos_varredura:
            eventos_varredura.append(f"[{horario}] {texto}")
        atualizar_logs_varredura()

    def atualizar_progresso_varredura(dados: Dict[str, Any]) -> None:
        try:
            total = int(dados.get("total") or 0)
            processados = int(dados.get("processados") or 0)
            percentual = float(dados.get("percentual") or 0.0)
            painel_varredura.visible = True
            txt_percentual_varredura.value = f"{percentual:.1f}%".replace(".", ",")
            barra_varredura.value = min(max(percentual / 100, 0), 1)
            txt_status_varredura.value = str(dados.get("status") or "Processando...")
            txt_processados_varredura.value = f"{processados} / {total}"
            txt_restantes_varredura.value = str(dados.get("restantes") or 0)
            txt_sucessos_varredura.value = str(dados.get("sucessos") or 0)
            txt_erros_varredura.value = str(dados.get("erros") or 0)
            txt_velocidade_varredura.value = str(dados.get("velocidade_media") or "Calculando...")
            txt_previsao_varredura.value = str(dados.get("previsao_termino") or "Calculando...")
            txt_restante_varredura.value = str(dados.get("tempo_restante") or "Calculando...")
            txt_decorrido_varredura.value = str(dados.get("tempo_decorrido") or "00:00:00")
            page.update()
        except Exception:
            pass

    def resetar_progresso_varredura() -> None:
        txt_percentual_varredura.value = "0,0%"
        barra_varredura.value = 0
        txt_status_varredura.value = "Aguardando o início da varredura."
        txt_processados_varredura.value = "0 / 0"
        txt_restantes_varredura.value = "0"
        txt_sucessos_varredura.value = "0"
        txt_erros_varredura.value = "0"
        txt_velocidade_varredura.value = "Calculando..."
        txt_previsao_varredura.value = "Calculando..."
        txt_restante_varredura.value = "Calculando..."
        txt_decorrido_varredura.value = "00:00:00"
        painel_varredura.visible = False

    def atualizar_preview_varredura() -> None:
        tabela_preview_varredura.rows.clear()
        itens = []
        for _, row in estado_varredura["validos"].head(6).iterrows():
            itens.append((row.to_dict(), "✅ Válido"))
        restante = max(0, 8 - len(itens))
        for _, row in estado_varredura["invalidos"].head(restante).iterrows():
            itens.append((row.to_dict(), "❌ " + str(row.get("Mensagem", "Inválido"))[:100]))

        for row, validacao in itens:
            tabela_preview_varredura.rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(row.get("LinhaExcel", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.get("NUP", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(validacao, size=DEFAULT_FONT_SIZE)),
                    ]
                )
            )

        total = len(estado_varredura["validos"]) + len(estado_varredura["invalidos"])
        txt_resumo_varredura.value = (
            f"📄 NUPs identificados: {total} | "
            f"Válidos: {len(estado_varredura['validos'])} | "
            f"Falhas de validação: {len(estado_varredura['invalidos'])}."
        )
        txt_resumo_varredura.visible = total > 0
        tabela_preview_varredura.visible = total > 0
        container_preview_varredura.visible = total > 0
        btn_executar_varredura.disabled = (
            len(estado_varredura["validos"]) == 0
            or estado_varredura["executando"]
            or estado["executando"]
        )
        page.update()

    def baixar_molde_varredura(e=None):
        try:
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            caminho = os.path.join(
                pasta_base_saida,
                f"molde_varredura_sapiens_administrativo_{ts}.xlsx",
            )
            gerar_planilha_molde_varredura(caminho)
            mostrar_alerta(
                ft,
                page,
                "Molde da varredura gerado",
                f"✅ Planilha gerada em:\n{caminho}",
                tipo="success",
            )
            abrir_pasta_exportacao(caminho)
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro ao gerar molde", str(ex), tipo="error")
        finally:
            page.update()

    def selecionar_planilha_varredura(e=None):
        file_picker_varredura.pick_files(
            allow_multiple=False,
            allowed_extensions=["xlsx", "xls"],
        )

    def on_file_picked_varredura(e):
        try:
            if not e.files:
                return
            caminho = e.files[0].path
            dados = ler_planilha_varredura_solo(caminho)
            estado_varredura["arquivo"] = caminho
            estado_varredura["originais"] = dados["originais"]
            estado_varredura["validos"] = dados["validos"]
            estado_varredura["invalidos"] = dados["invalidos"]
            estado_varredura["resultado"] = None
            estado_varredura["caminho_saida"] = None
            txt_arquivo_varredura.value = f"📄 Planilha selecionada: {caminho}"
            btn_abrir_varredura.visible = False
            resetar_progresso_varredura()
            atualizar_preview_varredura()
            mostrar_alerta(
                ft,
                page,
                "Planilha da varredura analisada",
                (
                    f"NUPs válidos: {len(dados['validos'])}\n"
                    f"Falhas de validação: {len(dados['invalidos'])}"
                ),
                tipo="success" if dados["invalidos"].empty else "warning",
            )
        except Exception as ex:
            estado_varredura["arquivo"] = None
            estado_varredura["originais"] = pd.DataFrame()
            estado_varredura["validos"] = pd.DataFrame()
            estado_varredura["invalidos"] = pd.DataFrame()
            btn_executar_varredura.disabled = True
            container_preview_varredura.visible = False
            txt_resumo_varredura.visible = False
            mostrar_alerta(ft, page, "Validação da varredura", str(ex), tipo="error")
        finally:
            page.update()

    def abrir_resultado_varredura(e=None):
        caminho = estado_varredura.get("caminho_saida")
        if caminho and os.path.exists(caminho):
            abrir_pasta_exportacao(caminho)
        else:
            mostrar_alerta(
                ft,
                page,
                "Arquivo não encontrado",
                "O XLSX da varredura ainda não foi gerado.",
                tipo="warning",
            )
            page.update()

    def limpar_varredura(e=None):
        if estado_varredura["executando"]:
            mostrar_alerta(
                ft,
                page,
                "Varredura em andamento",
                "Pare ou aguarde a varredura antes de limpar a tela.",
                tipo="warning",
            )
            return
        estado_varredura.update(
            {
                "arquivo": None,
                "originais": pd.DataFrame(),
                "validos": pd.DataFrame(),
                "invalidos": pd.DataFrame(),
                "resultado": None,
                "caminho_saida": None,
                "stop_event": None,
            }
        )
        txt_arquivo_varredura.value = "Nenhuma planilha de varredura selecionada."
        txt_resumo_varredura.visible = False
        container_preview_varredura.visible = False
        tabela_preview_varredura.rows.clear()
        btn_executar_varredura.disabled = True
        btn_abrir_varredura.visible = False
        with lock_eventos_varredura:
            eventos_varredura.clear()
            log_varredura.value = ""
        resetar_progresso_varredura()
        page.update()

    def parar_varredura_solo(e=None):
        stop_event = estado_varredura.get("stop_event")
        if stop_event and not stop_event.is_set():
            stop_event.set()
            btn_parar_varredura.disabled = True
            btn_parar_varredura.text = "Parada solicitada..."
            txt_status_varredura.value = (
                "Parada solicitada. A requisição atual será encerrada antes da interrupção."
            )
            adicionar_log_varredura("🛑 Parada segura solicitada pelo usuário.")
            encerrar_navegadores_super_sapiens(log=adicionar_log_varredura)
            page.update()

    def executar_varredura_solo_confirmada():
        if estado["executando"] or estado_varredura["executando"]:
            mostrar_alerta(
                ft,
                page,
                "Execução em andamento",
                "Já existe uma automação do módulo Dívida em execução.",
                tipo="warning",
            )
            return

        estado_varredura["executando"] = True
        estado_varredura["stop_event"] = threading.Event()
        estado_varredura["resultado"] = None
        estado_varredura["caminho_saida"] = None

        btn_executar_varredura.disabled = True
        btn_executar_varredura.text = "Executando varredura..."
        btn_selecionar_varredura.disabled = True
        btn_molde_varredura.disabled = True
        btn_limpar_varredura.disabled = True
        btn_parar_varredura.visible = True
        btn_parar_varredura.disabled = False
        btn_parar_varredura.text = "Parar varredura"
        btn_abrir_varredura.visible = False

        btn_executar.disabled = True
        btn_selecionar.disabled = True
        btn_molde.disabled = True
        btn_limpar.disabled = True
        chk_enderecos_automatico.disabled = True
        chk_enderecos_solo.disabled = True

        with lock_eventos_varredura:
            eventos_varredura.clear()
            log_varredura.value = ""
        resetar_progresso_varredura()
        painel_varredura.visible = True
        page.update()

        def task_varredura():
            try:
                bloquear()
                adicionar_log_varredura("🔐 Obtendo token do Super Sapiens...")
                token = obter_token()
                if not token:
                    raise RuntimeError("Não foi possível obter um token válido do Super Sapiens.")

                estado_varredura["refresh_controle"] = refresh_token_periodicamente(
                    intervalo_refresh_min=45,
                    intervalo_ping_min=5,
                    log=adicionar_log_varredura,
                )
                adicionar_log_varredura(
                    f"🚀 Iniciando varredura solo de {len(estado_varredura['validos'])} NUP(s)."
                )

                resultado = executar_varredura_administrativa(
                    nups=estado_varredura["validos"].copy(),
                    token=token,
                    stop_event=estado_varredura["stop_event"],
                    log=adicionar_log_varredura,
                    progresso=atualizar_progresso_varredura,
                    incluir_enderecos=bool(chk_enderecos_solo.value),
                    origem_execucao="SOLO",
                )
                estado_varredura["resultado"] = resultado

                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Varredura_Sapiens_Administrativo_{ts}",
                )
                os.makedirs(pasta_saida, exist_ok=True)
                caminho_xlsx = os.path.join(
                    pasta_saida,
                    f"varredura_sapiens_administrativo_{ts}.xlsx",
                )
                exportar_resultado_varredura(
                    caminho_saida=caminho_xlsx,
                    resultado=resultado,
                    planilha_original=estado_varredura["originais"],
                    df_validos=estado_varredura["validos"],
                    df_invalidos=estado_varredura["invalidos"],
                )
                estado_varredura["caminho_saida"] = caminho_xlsx
                btn_abrir_varredura.visible = True

                interrompido = resultado.get("interrompido", False)
                adicionar_log_varredura(
                    (
                        "🏁 Varredura interrompida e resultados preservados. "
                        if interrompido
                        else "🎉 Varredura solo finalizada. "
                    )
                    + f"Sucessos: {resultado.get('total_sucessos', 0)} | "
                    + f"Erros: {resultado.get('total_erros', 0)} | "
                    + f"Duração: {resultado.get('duracao', '')}."
                )
                mostrar_alerta(
                    ft,
                    page,
                    "Varredura interrompida" if interrompido else "Varredura finalizada",
                    (
                        f"Processos varridos: {resultado.get('total_sucessos', 0)}\n"
                        f"Erros: {resultado.get('total_erros', 0)}\n"
                        f"Duração: {resultado.get('duracao', '')}\n\n"
                        f"Arquivo gerado em:\n{caminho_xlsx}"
                    ),
                    tipo=(
                        "warning"
                        if interrompido or resultado.get("total_erros", 0) > 0
                        else "success"
                    ),
                )

            except Exception as ex:
                parada_solicitada = bool(
                    estado_varredura.get("stop_event")
                    and estado_varredura["stop_event"].is_set()
                )
                if parada_solicitada:
                    adicionar_log_varredura(
                        "🛑 Varredura interrompida durante a preparação/login. "
                        "Gerando XLSX parcial com os NUPs não processados."
                    )
                else:
                    adicionar_log_varredura(f"❌ Erro geral na varredura solo: {ex}")
                    adicionar_log_varredura(traceback.format_exc())

                caminho_xlsx = None
                if parada_solicitada:
                    resultado = _resultado_varredura_interrompida_antes_do_nucleo(
                        df_validos=estado_varredura["validos"],
                        mensagem=(
                            "NUP não processado porque a varredura foi interrompida "
                            "pelo usuário antes do início do núcleo."
                        ),
                    )
                    estado_varredura["resultado"] = resultado
                    try:
                        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                        pasta_saida = os.path.join(
                            pasta_base_saida,
                            f"Varredura_Sapiens_Administrativo_{ts}",
                        )
                        os.makedirs(pasta_saida, exist_ok=True)
                        caminho_xlsx = os.path.join(
                            pasta_saida,
                            f"varredura_sapiens_administrativo_INTERROMPIDA_{ts}.xlsx",
                        )
                        exportar_resultado_varredura(
                            caminho_saida=caminho_xlsx,
                            resultado=resultado,
                            planilha_original=estado_varredura["originais"],
                            df_validos=estado_varredura["validos"],
                            df_invalidos=estado_varredura["invalidos"],
                        )
                        estado_varredura["caminho_saida"] = caminho_xlsx
                        btn_abrir_varredura.visible = True
                        adicionar_log_varredura(
                            f"💾 XLSX parcial da varredura gerado em: {caminho_xlsx}"
                        )
                    except Exception as ex_exportacao:
                        adicionar_log_varredura(
                            f"❌ Não foi possível gerar o XLSX parcial: {ex_exportacao}"
                        )

                mostrar_alerta(
                    ft,
                    page,
                    "Varredura interrompida" if parada_solicitada else "Erro na varredura do Sapiens Administrativo",
                    (
                        "A execução foi interrompida e o navegador foi encerrado.\n\n"
                        f"Logs parciais: {caminho_xlsx or 'não foi possível gerar o arquivo'}"
                        if parada_solicitada
                        else str(ex)
                    ),
                    tipo="warning" if parada_solicitada else "error",
                )
            finally:
                try:
                    parar_refresh_token_periodico(
                        estado_varredura.get("refresh_controle")
                    )
                except Exception:
                    pass
                if (
                    estado_varredura.get("stop_event")
                    and estado_varredura["stop_event"].is_set()
                ):
                    encerrar_navegadores_super_sapiens(log=adicionar_log_varredura)
                estado_varredura["refresh_controle"] = None
                estado_varredura["executando"] = False
                btn_executar_varredura.text = "Iniciar varredura solo"
                btn_executar_varredura.disabled = estado_varredura["validos"].empty
                btn_selecionar_varredura.disabled = False
                btn_molde_varredura.disabled = False
                btn_limpar_varredura.disabled = False
                btn_parar_varredura.visible = False
                btn_parar_varredura.disabled = True
                btn_parar_varredura.text = "Parar varredura"

                btn_executar.disabled = estado["validos"].empty
                btn_selecionar.disabled = False
                btn_molde.disabled = False
                btn_limpar.disabled = False
                chk_enderecos_automatico.disabled = False
                chk_enderecos_solo.disabled = False
                desbloquear()
                page.update()

        threading.Thread(target=task_varredura, daemon=True).start()

    def abrir_confirmacao_varredura(e=None):
        try:
            if not estado_varredura.get("arquivo"):
                raise ValueError("Selecione uma planilha de NUPs antes de iniciar.")
            dados = ler_planilha_varredura_solo(estado_varredura["arquivo"])
            estado_varredura["originais"] = dados["originais"]
            estado_varredura["validos"] = dados["validos"]
            estado_varredura["invalidos"] = dados["invalidos"]
            atualizar_preview_varredura()
            if dados["validos"].empty:
                raise ValueError("Nenhum NUP válido foi encontrado para a varredura.")

            dialogo = ft.AlertDialog(modal=True)

            def cancelar(ev=None):
                try:
                    page.close(dialogo)
                except Exception:
                    dialogo.open = False
                    page.update()

            def confirmar(ev=None):
                try:
                    page.close(dialogo)
                except Exception:
                    dialogo.open = False
                    page.update()
                executar_varredura_solo_confirmada()

            dialogo.title = ft.Text("Confirmar varredura administrativa solo")
            dialogo.content = ft.Container(
                width=620,
                content=ft.Column(
                    [
                        ft.Text(
                            "A rotina localizará cada processo pelo NUP exato, lerá a capa e "
                            "consolidará todas as páginas de juntadas.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Text(
                            (
                                f"NUPs válidos: {len(dados['validos'])}\n"
                                f"Falhas de validação: {len(dados['invalidos'])}\n"
                                f"Consultar endereços: {'Sim' if chk_enderecos_solo.value else 'Não'}"
                            ),
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                        ),
                    ],
                    spacing=10,
                    tight=True,
                ),
            )
            dialogo.actions = [
                ft.TextButton("Cancelar", on_click=cancelar),
                ft.ElevatedButton(
                    "Confirmar e iniciar",
                    icon=ft.Icons.PLAY_ARROW,
                    bgcolor=ft.Colors.INDIGO_700,
                    color=ft.Colors.WHITE,
                    on_click=confirmar,
                ),
            ]
            try:
                page.open(dialogo)
            except Exception:
                page.dialog = dialogo
                dialogo.open = True
                page.update()
        except Exception as ex:
            mostrar_alerta(ft, page, "Validação da varredura", str(ex), tipo="error")
            page.update()

    container_varredura_solo = ft.Container(
        content=ft.Column(
            [
                ft.Text(
                    "🔎 Varredura solo do Sapiens Administrativo",
                    size=HEADING_FONT_SIZE,
                    weight="bold",
                ),
                ft.Text(
                    "Use esta execução quando o crédito já estiver cadastrado ou quando precisar "
                    "repetir somente a leitura do processo. A planilha necessita apenas da coluna NUP.",
                    size=DEFAULT_FONT_SIZE,
                ),
                ft.Row(
                    [
                        btn_molde_varredura,
                        btn_selecionar_varredura,
                        btn_executar_varredura,
                        btn_parar_varredura,
                        btn_abrir_varredura,
                        btn_limpar_varredura,
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                chk_enderecos_solo,
                txt_arquivo_varredura,
                txt_resumo_varredura,
            ],
            spacing=10,
        ),
        padding=15,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.INDIGO_300),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.INDIGO),
    )


    # ======================================================
    # EVENTOS
    # ======================================================
    file_picker.on_result = on_file_picked
    file_picker_varredura.on_result = on_file_picked_varredura
    btn_entenda_mais.on_click = abrir_entenda_mais
    btn_molde.on_click = baixar_molde
    btn_selecionar.on_click = selecionar_planilha
    btn_executar.on_click = abrir_confirmacao
    btn_parar.on_click = parar_cadastramento
    btn_abrir_resultado.on_click = abrir_resultado
    btn_limpar.on_click = limpar
    btn_molde_varredura.on_click = baixar_molde_varredura
    btn_selecionar_varredura.on_click = selecionar_planilha_varredura
    btn_executar_varredura.on_click = abrir_confirmacao_varredura
    btn_parar_varredura.on_click = parar_varredura_solo
    btn_abrir_varredura.on_click = abrir_resultado_varredura
    btn_limpar_varredura.on_click = limpar_varredura

    # ======================================================
    # RETORNO POR ROTA
    # ======================================================
    cabecalho_cadastro = ft.Row(
        [
            ft.Text(
                "Admin > Sapiens > Cadastro Sapiens > Cadastramento Sapiens",
                size=10,
                weight="bold",
            )
        ],
        alignment=ft.MainAxisAlignment.CENTER,
    )
    bloco_cadastro = ft.Container(
        content=ft.Column(
            [
                ft.Text(
                    "⚖️ Cadastro no Sapiens Dívida",
                    size=HEADING_FONT_SIZE,
                    weight="bold",
                ),
                ft.Row(
                    controls=[btn_entenda_mais],
                    wrap=True,
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Text(
                    "Carregue a planilha molde para validar os dados, localizar o devedor pelo CPF/CNPJ "
                    "e cadastrar os créditos no Sapiens Dívida. Depois de cada cadastro bem-sucedido, "
                    "o NUP é varrido no Sapiens Administrativo. Na confirmação, também é possível optar "
                    "pelo lançamento da tarefa usando o CréditoID retornado pelo cadastro.",
                    size=DEFAULT_FONT_SIZE,
                ),
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Icon(ft.Icons.INFO_OUTLINE, color=ft.Colors.BLUE_700),
                            ft.Text(
                                "A varredura administrativa é automática após o sucesso. O lançamento da "
                                "tarefa é opcional e cria a fase 40 — ANÁLISE PARA INSCRIÇÃO/VALIDAÇÃO.",
                                size=DEFAULT_FONT_SIZE,
                                italic=True,
                            ),
                        ],
                        spacing=8,
                    ),
                    padding=10,
                    border_radius=8,
                    bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.BLUE),
                    border=ft.border.all(1, ft.Colors.BLUE_200),
                ),
                ft.Row(
                    [
                        btn_molde,
                        btn_selecionar,
                        btn_executar,
                        btn_parar,
                        btn_abrir_resultado,
                        btn_limpar,
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                chk_enderecos_automatico,
                txt_arquivo,
                txt_saida,
                txt_resumo_planilha,
            ],
            spacing=10,
        ),
        padding=15,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_500),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
    )
    logs_cadastro = ft.ExpansionTile(
        title=ft.Text(
            "Logs principais da execução",
            size=DEFAULT_FONT_SIZE + 1,
            weight="bold",
        ),
        subtitle=ft.Text(
            "A lista é limitada aos eventos recentes para preservar o desempenho da interface.",
            size=DEFAULT_FONT_SIZE,
        ),
        controls=[ft.Container(content=log_execucao, padding=10)],
    )

    cabecalho_varredura = ft.Row(
        [
            ft.Text(
                "Admin > Sapiens > Cadastro Sapiens > Varredura solo",
                size=10,
                weight="bold",
            )
        ],
        alignment=ft.MainAxisAlignment.CENTER,
    )
    logs_varredura_tile = ft.ExpansionTile(
        title=ft.Text(
            "Logs da varredura solo",
            size=DEFAULT_FONT_SIZE + 1,
            weight="bold",
        ),
        subtitle=ft.Text(
            "Eventos recentes da execução independente no Sapiens Administrativo.",
            size=DEFAULT_FONT_SIZE,
        ),
        controls=[ft.Container(content=log_varredura, padding=10)],
    )

    if modo == "varredura":
        controles_retorno = [
            cabecalho_varredura,
            ft.Divider(),
            container_varredura_solo,
            container_preview_varredura,
            painel_varredura,
            logs_varredura_tile,
        ]
    else:
        controles_retorno = [
            cabecalho_cadastro,
            ft.Divider(),
            bloco_cadastro,
            container_preview,
            painel_progresso,
            logs_cadastro,
        ]

    return ft.Column(
        controls=controles_retorno,
        expand=True,
        spacing=10,
        scroll=ft.ScrollMode.AUTO,
    )


def aba_admin_sapiens_divida_cadastro(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    return aba_admin_sapiens_divida(
        ft,
        DEFAULT_FONT_SIZE,
        HEADING_FONT_SIZE,
        page,
        bloquear,
        desbloquear,
        modo="cadastro",
    )


def aba_admin_sapiens_divida_varredura_solo(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    return aba_admin_sapiens_divida(
        ft,
        DEFAULT_FONT_SIZE,
        HEADING_FONT_SIZE,
        page,
        bloquear,
        desbloquear,
        modo="varredura",
    )


def aba_admin_sapiens_divida_lancamento_solo(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    pasta_base_saida = getattr(config, "PASTA_EXPORT_ADMIN", r"C:\Downloads")
    os.makedirs(pasta_base_saida, exist_ok=True)

    estado = {
        "arquivo": None,
        "originais": pd.DataFrame(),
        "validos": pd.DataFrame(),
        "invalidos": pd.DataFrame(),
        "resultado": None,
        "caminho_saida": None,
        "stop_event": None,
        "refresh_controle": None,
        "executando": False,
    }
    eventos = deque(maxlen=150)
    lock_eventos = threading.RLock()

    txt_arquivo = ft.Text(
        "Nenhuma planilha de IDs selecionada.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )
    txt_resumo = ft.Text("", size=DEFAULT_FONT_SIZE, weight="bold", visible=False)
    txt_saida = ft.Text(
        f"📁 Saída padrão: {pasta_base_saida}",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )

    btn_molde = ft.ElevatedButton("Gerar planilha molde", icon=ft.Icons.DOWNLOAD)
    btn_selecionar = ft.ElevatedButton("Selecionar planilha", icon=ft.Icons.UPLOAD_FILE)
    btn_executar = ft.ElevatedButton(
        "Iniciar lançamento de tarefas",
        icon=ft.Icons.PLAY_ARROW,
        bgcolor=ft.Colors.DEEP_PURPLE_700,
        color=ft.Colors.WHITE,
        disabled=True,
    )
    btn_parar = ft.ElevatedButton(
        "Parar lançamento",
        icon=ft.Icons.STOP_CIRCLE_OUTLINED,
        bgcolor=ft.Colors.RED_700,
        color=ft.Colors.WHITE,
        visible=False,
        disabled=True,
    )
    btn_abrir = ft.ElevatedButton(
        "Abrir XLSX gerado",
        icon=ft.Icons.TABLE_VIEW,
        visible=False,
    )
    btn_limpar = ft.ElevatedButton("Limpar", icon=ft.Icons.CLEANING_SERVICES)

    tabela = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("Linha", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("CréditoID", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Validação", size=DEFAULT_FONT_SIZE)),
        ],
        rows=[],
        visible=False,
        data_text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    container_preview = ft.Container(
        content=ft.Row([tabela], scroll=ft.ScrollMode.AUTO),
        height=250,
        padding=10,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_500),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
        visible=False,
    )

    txt_percentual = ft.Text("0,0%", size=20, weight="bold", color=ft.Colors.DEEP_PURPLE_700)
    barra = ft.ProgressBar(value=0, expand=True)
    txt_status = ft.Text(
        "Aguardando o início.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.DEEP_PURPLE_700,
        weight="bold",
    )
    txt_processados = ft.Text("0 / 0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_restantes = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_sucessos = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_erros = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_velocidade = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_previsao = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_restante_tempo = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_decorrido = ft.Text("00:00:00", size=DEFAULT_FONT_SIZE + 1, weight="bold")

    def card(titulo, controle, icone):
        return ft.Container(
            content=ft.Row(
                [
                    ft.Icon(icone, size=22, color=ft.Colors.DEEP_PURPLE_700),
                    ft.Column(
                        [
                            ft.Text(titulo, size=max(DEFAULT_FONT_SIZE - 1, 10), color=ft.Colors.GREY_600),
                            controle,
                        ],
                        spacing=1,
                    ),
                ],
                spacing=8,
            ),
            width=220,
            padding=10,
            border_radius=8,
            border=ft.border.all(1, ft.Colors.GREY_400),
            bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.ON_SURFACE),
        )

    painel = ft.Container(
        visible=False,
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.TASK_ALT, color=ft.Colors.DEEP_PURPLE_700),
                                ft.Text(
                                    "Lançamento de tarefas no Sapiens Dívida",
                                    size=DEFAULT_FONT_SIZE + 2,
                                    weight="bold",
                                ),
                            ],
                            spacing=8,
                        ),
                        txt_percentual,
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                txt_status,
                ft.Row([barra]),
                ft.Row(
                    [
                        card("Processados", txt_processados, ft.Icons.CHECKLIST),
                        card("Restantes", txt_restantes, ft.Icons.PENDING_ACTIONS),
                        card("Tarefas lançadas", txt_sucessos, ft.Icons.TASK_ALT),
                        card("Erros", txt_erros, ft.Icons.ERROR_OUTLINE),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    [
                        card("Velocidade média", txt_velocidade, ft.Icons.SPEED),
                        card("Previsão de término", txt_previsao, ft.Icons.EVENT_AVAILABLE),
                        card("Tempo restante", txt_restante_tempo, ft.Icons.HOURGLASS_BOTTOM),
                        card("Tempo decorrido", txt_decorrido, ft.Icons.TIMER_OUTLINED),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
            ],
            spacing=10,
        ),
        padding=14,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.DEEP_PURPLE_300),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.DEEP_PURPLE),
    )

    log_execucao = ft.TextField(
        label="📝 Eventos relevantes",
        multiline=True,
        read_only=True,
        min_lines=10,
        max_lines=10,
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    file_picker = ft.FilePicker()
    page.overlay.append(file_picker)

    def adicionar_log(mensagem: str):
        texto = str(mensagem or "").strip()
        if not texto:
            return
        with lock_eventos:
            eventos.append(f"[{datetime.now().strftime('%H:%M:%S')}] {texto}")
            log_execucao.value = "\n".join(eventos)
        try:
            page.update()
        except Exception:
            pass

    def atualizar_progresso(dados: Dict[str, Any]):
        try:
            total = int(dados.get("total") or 0)
            processados = int(dados.get("processados") or 0)
            percentual = float(dados.get("percentual") or 0)
            painel.visible = True
            txt_percentual.value = f"{percentual:.1f}%".replace(".", ",")
            barra.value = min(max(percentual / 100, 0), 1)
            txt_status.value = str(dados.get("status") or "Processando...")
            txt_processados.value = f"{processados} / {total}"
            txt_restantes.value = str(dados.get("restantes") or 0)
            txt_sucessos.value = str(dados.get("sucessos") or 0)
            txt_erros.value = str(dados.get("erros") or 0)
            txt_velocidade.value = str(dados.get("velocidade_media") or "Calculando...")
            txt_previsao.value = str(dados.get("previsao_termino") or "Calculando...")
            txt_restante_tempo.value = str(dados.get("tempo_restante") or "Calculando...")
            txt_decorrido.value = str(dados.get("tempo_decorrido") or "00:00:00")
            page.update()
        except Exception:
            pass

    def atualizar_preview():
        tabela.rows.clear()
        itens = []
        for _, row in estado["validos"].head(6).iterrows():
            itens.append((row.to_dict(), "✅ Válido"))
        for _, row in estado["invalidos"].head(max(0, 8 - len(itens))).iterrows():
            itens.append((row.to_dict(), "❌ " + str(row.get("ErrosValidacao", "Inválido"))[:100]))
        for row, status in itens:
            tabela.rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(row.get("LinhaExcel", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.get("CreditoID", row.get("ID", ""))), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(status, size=DEFAULT_FONT_SIZE)),
                    ]
                )
            )
        tabela.visible = bool(itens)
        container_preview.visible = bool(itens)
        txt_resumo.value = (
            f"IDs válidos: {len(estado['validos'])} | "
            f"Falhas de validação: {len(estado['invalidos'])}"
        )
        txt_resumo.visible = True
        btn_executar.disabled = estado["validos"].empty
        page.update()

    def on_file_picked(e):
        if not e.files:
            return
        try:
            caminho = e.files[0].path
            dados = ler_e_validar_planilha_lancamento(caminho)
            estado["arquivo"] = caminho
            estado["originais"] = dados["originais"]
            estado["validos"] = dados["validos"]
            estado["invalidos"] = dados["invalidos"]
            txt_arquivo.value = f"📄 {caminho}"
            atualizar_preview()
        except Exception as ex:
            mostrar_alerta(ft, page, "Planilha inválida", str(ex), tipo="error")

    def baixar_molde(e=None):
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        caminho = os.path.join(pasta_base_saida, f"Molde_Lancamento_Tarefas_{ts}.xlsx")
        gerar_planilha_molde_lancamento(caminho)
        mostrar_alerta(ft, page, "Molde gerado", f"Arquivo criado em:\n{caminho}", tipo="success")
        try:
            os.startfile(caminho)
        except Exception:
            pass

    def selecionar_planilha(e=None):
        file_picker.pick_files(
            dialog_title="Selecionar planilha com os IDs dos créditos",
            allowed_extensions=["xlsx", "xls"],
            allow_multiple=False,
        )

    def limpar(e=None):
        if estado["executando"]:
            return
        estado.update(
            {
                "arquivo": None,
                "originais": pd.DataFrame(),
                "validos": pd.DataFrame(),
                "invalidos": pd.DataFrame(),
                "resultado": None,
                "caminho_saida": None,
            }
        )
        txt_arquivo.value = "Nenhuma planilha de IDs selecionada."
        txt_resumo.visible = False
        tabela.rows.clear()
        tabela.visible = False
        container_preview.visible = False
        painel.visible = False
        btn_executar.disabled = True
        btn_abrir.visible = False
        with lock_eventos:
            eventos.clear()
            log_execucao.value = ""
        page.update()

    def abrir_resultado(e=None):
        caminho = estado.get("caminho_saida")
        if not caminho or not os.path.exists(caminho):
            mostrar_alerta(ft, page, "Arquivo indisponível", "Nenhum XLSX foi gerado.", tipo="warning")
            return
        try:
            os.startfile(caminho)
        except Exception:
            abrir_pasta_exportacao(os.path.dirname(caminho))

    def parar(e=None):
        if not estado["executando"]:
            return
        if estado.get("stop_event"):
            estado["stop_event"].set()
        btn_parar.disabled = True
        btn_parar.text = "Parando..."
        adicionar_log("🛑 Parada solicitada. Encerrando o navegador e preservando os resultados parciais...")
        encerrar_navegadores_super_sapiens(log=adicionar_log)
        page.update()

    def resultado_interrompido_antes_nucleo(df_validos, df_invalidos):
        agora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        logs = []
        erros = []
        nao_processados = []
        for _, row in df_invalidos.iterrows():
            r = row.to_dict()
            msg = r.get("ErrosValidacao", "Registro inválido.")
            logs.append(
                {
                    "DataHora": agora,
                    "LinhaExcel": r.get("LinhaExcel", ""),
                    "Ordem": r.get("Ordem", ""),
                    "CreditoID": r.get("CreditoID", r.get("ID", "")),
                    "OrigemExecucao": "SOLO",
                    "Status": "ERRO_VALIDACAO",
                    "Etapa": "VALIDACAO_PLANILHA",
                    "Mensagem": msg,
                }
            )
            erros.append(dict(r, Status="ERRO_VALIDACAO", Mensagem=msg))
        for _, row in df_validos.iterrows():
            r = row.to_dict()
            msg = "ID não processado porque a execução foi interrompida antes do início do núcleo."
            logs.append(
                {
                    "DataHora": agora,
                    "LinhaExcel": r.get("LinhaExcel", ""),
                    "Ordem": r.get("Ordem", ""),
                    "CreditoID": r.get("CreditoID", r.get("ID", "")),
                    "OrigemExecucao": "SOLO",
                    "Status": "NAO_PROCESSADO",
                    "Etapa": "INTERRUPCAO_USUARIO",
                    "Mensagem": msg,
                }
            )
            nao_processados.append(dict(r, Status="NAO_PROCESSADO", Mensagem=msg))
        df_logs = pd.DataFrame(logs)
        for coluna in COLUNAS_LOG_LANCAMENTO:
            if coluna not in df_logs.columns:
                df_logs[coluna] = ""
        return {
            "logs": df_logs[COLUNAS_LOG_LANCAMENTO],
            "sucessos": pd.DataFrame(),
            "erros": pd.DataFrame(erros),
            "nao_processados": pd.DataFrame(nao_processados),
            "interrompido": True,
            "total": len(df_validos) + len(df_invalidos),
            "total_validos": len(df_validos),
            "total_invalidos": len(df_invalidos),
            "total_sucessos": 0,
            "total_erros": len(df_invalidos),
            "total_nao_processados": len(df_validos),
            "duracao": "00:00:00",
        }

    def executar_confirmado(confirmacao_dia_atipico: bool):
        if estado["executando"]:
            return
        df_validos = estado["validos"].copy()
        df_invalidos = estado["invalidos"].copy()
        estado["executando"] = True
        estado["stop_event"] = threading.Event()
        estado["resultado"] = None
        bloquear()
        btn_executar.disabled = True
        btn_selecionar.disabled = True
        btn_molde.disabled = True
        btn_limpar.disabled = True
        btn_parar.visible = True
        btn_parar.disabled = False
        btn_abrir.visible = False
        painel.visible = True
        page.update()

        def task():
            resultado = None
            try:
                adicionar_log("🔐 Obtendo token do Super Sapiens...")
                token = obter_token()
                if estado["stop_event"].is_set():
                    raise RuntimeError("Execução interrompida durante o login.")
                estado["refresh_controle"] = refresh_token_periodicamente(
                    intervalo_refresh_min=40,
                    intervalo_ping_min=5,
                    log=adicionar_log,
                )
                resultado = executar_lancamento_tarefas(
                    creditos=df_validos,
                    df_invalidos=df_invalidos,
                    token=token,
                    stop_event=estado["stop_event"],
                    log=adicionar_log,
                    progresso=atualizar_progresso,
                    origem_execucao="SOLO",
                    confirmacao_dia_atipico=confirmacao_dia_atipico,
                )
                estado["resultado"] = resultado
            except Exception as ex:
                if estado["stop_event"].is_set():
                    adicionar_log("🛑 Execução interrompida durante a preparação/login.")
                    resultado = resultado_interrompido_antes_nucleo(df_validos, df_invalidos)
                    estado["resultado"] = resultado
                else:
                    adicionar_log(f"❌ Erro geral: {ex}")
                    adicionar_log(traceback.format_exc())
                    mostrar_alerta(ft, page, "Erro no lançamento de tarefas", str(ex), tipo="error")
            finally:
                try:
                    parar_refresh_token_periodico(estado.get("refresh_controle"))
                except Exception:
                    pass
                if estado["stop_event"].is_set():
                    encerrar_navegadores_super_sapiens(log=adicionar_log)

                resultado = estado.get("resultado")
                if resultado:
                    try:
                        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                        pasta = os.path.join(pasta_base_saida, f"Lancamento_Tarefas_Sapiens_{ts}")
                        os.makedirs(pasta, exist_ok=True)
                        caminho = os.path.join(pasta, f"logs_lancamento_tarefas_{ts}.xlsx")
                        exportar_resultado_lancamento(
                            caminho,
                            resultado,
                            estado["originais"],
                            df_validos,
                            df_invalidos,
                        )
                        estado["caminho_saida"] = caminho
                        btn_abrir.visible = True
                        adicionar_log(f"💾 XLSX gerado em: {caminho}")
                        mostrar_alerta(
                            ft,
                            page,
                            "Lançamento interrompido" if resultado.get("interrompido") else "Lançamento finalizado",
                            (
                                f"Tarefas lançadas: {resultado.get('total_sucessos', 0)}\n"
                                f"Erros: {resultado.get('total_erros', 0)}\n"
                                f"Não processados: {resultado.get('total_nao_processados', 0)}\n"
                                f"Duração: {resultado.get('duracao', '')}\n\n"
                                f"Arquivo: {caminho}"
                            ),
                            tipo=(
                                "warning"
                                if resultado.get("interrompido") or resultado.get("total_erros", 0) > 0
                                else "success"
                            ),
                        )
                    except Exception as ex_export:
                        adicionar_log(f"❌ Falha ao exportar XLSX: {ex_export}")

                estado["executando"] = False
                estado["refresh_controle"] = None
                btn_executar.disabled = estado["validos"].empty
                btn_selecionar.disabled = False
                btn_molde.disabled = False
                btn_limpar.disabled = False
                btn_parar.visible = False
                btn_parar.disabled = True
                btn_parar.text = "Parar lançamento"
                desbloquear()
                page.update()

        threading.Thread(target=task, daemon=True).start()

    def abrir_confirmacao(e=None):
        try:
            if not estado.get("arquivo"):
                raise ValueError("Selecione uma planilha antes de iniciar.")
            dados = ler_e_validar_planilha_lancamento(estado["arquivo"])
            estado["originais"] = dados["originais"]
            estado["validos"] = dados["validos"]
            estado["invalidos"] = dados["invalidos"]
            atualizar_preview()
            if dados["validos"].empty:
                raise ValueError("Nenhum ID válido foi encontrado.")

            dia_livre = dia_livre_para_lancamento()
            dialogo = ft.AlertDialog(modal=True)
            campo = ft.TextField(
                label=f"Digite {PALAVRA_CONFIRMACAO}",
                visible=not dia_livre,
                width=360,
            )
            btn_confirmar = ft.ElevatedButton(
                "Confirmar e iniciar",
                icon=ft.Icons.PLAY_ARROW,
                bgcolor=ft.Colors.DEEP_PURPLE_700,
                color=ft.Colors.WHITE,
                disabled=not dia_livre,
            )

            def validar_campo(ev=None):
                btn_confirmar.disabled = bool(
                    not dia_livre and not confirmacao_dia_atipico_valida(campo.value)
                )
                page.update()

            def cancelar(ev=None):
                try:
                    page.close(dialogo)
                except Exception:
                    dialogo.open = False
                    page.update()

            def confirmar(ev=None):
                autorizado = dia_livre or confirmacao_dia_atipico_valida(campo.value)
                if not autorizado:
                    return
                try:
                    page.close(dialogo)
                except Exception:
                    dialogo.open = False
                    page.update()
                executar_confirmado(confirmacao_dia_atipico=autorizado)

            campo.on_change = validar_campo
            btn_confirmar.on_click = confirmar
            alerta = ft.Container(
                padding=10,
                border_radius=8,
                bgcolor=ft.Colors.with_opacity(
                    0.08,
                    ft.Colors.GREEN if dia_livre else ft.Colors.AMBER,
                ),
                border=ft.border.all(
                    1,
                    ft.Colors.GREEN_400 if dia_livre else ft.Colors.AMBER_500,
                ),
                content=ft.Text(
                    (
                        f"Hoje é {nome_dia_semana()}: dia rotineiro para lançamento de tarefas."
                        if dia_livre
                        else (
                            f"Hoje é {nome_dia_semana()}. Os dias rotineiros são terça, quarta e quinta. "
                            f"Para continuar, digite '{PALAVRA_CONFIRMACAO}'."
                        )
                    ),
                    size=DEFAULT_FONT_SIZE,
                    weight="bold",
                ),
            )
            dialogo.title = ft.Text("Confirmar lançamento de tarefas")
            dialogo.content = ft.Container(
                width=620,
                content=ft.Column(
                    [
                        ft.Text(
                            "A automação criará a fase de espécie 40 — ANÁLISE PARA INSCRIÇÃO/VALIDAÇÃO "
                            "para cada CréditoID válido.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Text(
                            f"IDs válidos: {len(dados['validos'])}\n"
                            f"Falhas de validação: {len(dados['invalidos'])}",
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                        ),
                        alerta,
                        campo,
                    ],
                    spacing=10,
                    tight=True,
                ),
            )
            dialogo.actions = [
                ft.TextButton("Cancelar", on_click=cancelar),
                btn_confirmar,
            ]
            try:
                page.open(dialogo)
            except Exception:
                page.dialog = dialogo
                dialogo.open = True
                page.update()
        except Exception as ex:
            mostrar_alerta(ft, page, "Validação", str(ex), tipo="error")

    file_picker.on_result = on_file_picked
    btn_molde.on_click = baixar_molde
    btn_selecionar.on_click = selecionar_planilha
    btn_executar.on_click = abrir_confirmacao
    btn_parar.on_click = parar
    btn_abrir.on_click = abrir_resultado
    btn_limpar.on_click = limpar

    aviso_regra = ft.Container(
        content=ft.Row(
            [
                ft.Icon(ft.Icons.WARNING_AMBER_OUTLINED, color=ft.Colors.AMBER_800),
                ft.Text(
                    "Terça, quarta e quinta são dias rotineiros para lançamento. Nos demais dias, "
                    f"será obrigatório digitar a palavra '{PALAVRA_CONFIRMACAO}' na confirmação.",
                    size=DEFAULT_FONT_SIZE,
                    weight="bold",
                ),
            ],
            spacing=8,
        ),
        padding=12,
        border_radius=8,
        bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.AMBER),
        border=ft.border.all(1, ft.Colors.AMBER_500),
    )

    return ft.Column(
        controls=[
            ft.Row(
                [
                    ft.Text(
                        "Admin > Sapiens > Cadastro Sapiens > Lançamento de tarefas solo",
                        size=10,
                        weight="bold",
                    )
                ],
                alignment=ft.MainAxisAlignment.CENTER,
            ),
            ft.Divider(),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "📌 Lançamento de tarefas por CréditoID",
                            size=HEADING_FONT_SIZE,
                            weight="bold",
                        ),
                        ft.Text(
                            "Selecione uma planilha com a coluna ID. Para cada crédito, a automação cria "
                            "a fase de espécie 40 — ANÁLISE PARA INSCRIÇÃO/VALIDAÇÃO.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        aviso_regra,
                        ft.Row(
                            [
                                btn_molde,
                                btn_selecionar,
                                btn_executar,
                                btn_parar,
                                btn_abrir,
                                btn_limpar,
                            ],
                            wrap=True,
                            spacing=8,
                            run_spacing=8,
                        ),
                        txt_arquivo,
                        txt_saida,
                        txt_resumo,
                    ],
                    spacing=10,
                ),
                padding=15,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.DEEP_PURPLE_300),
                bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.DEEP_PURPLE),
            ),
            container_preview,
            painel,
            ft.ExpansionTile(
                title=ft.Text(
                    "Logs do lançamento de tarefas",
                    size=DEFAULT_FONT_SIZE + 1,
                    weight="bold",
                ),
                subtitle=ft.Text(
                    "Eventos recentes; o histórico completo é salvo no XLSX.",
                    size=DEFAULT_FONT_SIZE,
                ),
                controls=[ft.Container(content=log_execucao, padding=10)],
            ),
        ],
        expand=True,
        spacing=10,
        scroll=ft.ScrollMode.AUTO,
    )
