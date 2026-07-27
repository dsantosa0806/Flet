from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .tratamento import ABA_APTO, ABA_CORRECAO, ABA_PENDENTE, ResultadoTratamento


CORES_ABAS = {
    "Resumo": "1F4E78",
    ABA_APTO: "2E7D32",
    ABA_CORRECAO: "E65100",
    ABA_PENDENTE: "6A1B9A",
    "Logs Varredura SIOR": "1565C0",
    "Logs Cadastro Dívida": "00838F",
    "Logs Varredura Adm": "5D4037",
    "Logs Tarefas Dívida": "512DA8",
    "Auditoria Integrada": "37474F",
    "Dados Tratados": "455A64",
}


def _df(valor: Any) -> pd.DataFrame:
    return valor.copy() if isinstance(valor, pd.DataFrame) else pd.DataFrame()


def _sanear_para_excel(df: pd.DataFrame) -> pd.DataFrame:
    resultado = df.copy()
    for coluna in resultado.columns:
        if resultado[coluna].dtype == object:
            resultado[coluna] = resultado[coluna].map(
                lambda v: f"'{v}" if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v
            )
    return resultado



def exportar_planilha_classificada(
    caminho_saida: Path | str,
    tratamento: ResultadoTratamento,
) -> str:
    """Gera o arquivo intermediário que alimenta o cadastro no Sapiens Dívida.

    A etapa seguinte deve reler explicitamente a aba ``Apto Cadastro Sapiens Div``
    deste arquivo, garantindo que o mesmo conteúdo apresentado ao usuário seja o
    conteúdo efetivamente encaminhado ao módulo oficial de cadastro.
    """
    caminho_saida = Path(caminho_saida)
    caminho_saida.parent.mkdir(parents=True, exist_ok=True)
    resumo = pd.DataFrame(
        [
            {"Indicador": "Registros tratados", "Valor": tratamento.resumo.get("total", 0)},
            {"Indicador": "Aptos ao cadastro", "Valor": tratamento.resumo.get("aptos", 0)},
            {"Indicador": "Realizar correção", "Valor": tratamento.resumo.get("correcoes", 0)},
            {"Indicador": "Pendentes para cadastro", "Valor": tratamento.resumo.get("pendentes", 0)},
        ]
    )
    abas = {
        "Resumo": resumo,
        ABA_APTO: tratamento.aptos,
        ABA_CORRECAO: tratamento.correcoes,
        ABA_PENDENTE: tratamento.pendentes,
        "Dados Tratados": tratamento.todos,
    }

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        for nome, df in abas.items():
            # Este arquivo será relido pelo próprio fluxo; os valores precisam ser
            # preservados exatamente como foram classificados.
            df.to_excel(writer, sheet_name=nome[:31], index=False)

        for nome, ws in writer.sheets.items():
            cor = CORES_ABAS.get(nome, "546E7A")
            fill = PatternFill("solid", fgColor=cor)
            font = Font(color="FFFFFF", bold=True)
            ws.freeze_panes = "A2"
            if ws.max_row >= 1 and ws.max_column >= 1:
                ws.auto_filter.ref = ws.dimensions
                for cell in ws[1]:
                    cell.fill = fill
                    cell.font = font
                    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                ws.row_dimensions[1].height = 32

            for coluna_idx in range(1, ws.max_column + 1):
                letra = get_column_letter(coluna_idx)
                cabecalho = str(ws.cell(1, coluna_idx).value or "")
                largura = 14
                if any(chave in cabecalho.lower() for chave in ("observ", "mensagem", "detalhe", "orient", "resposta")):
                    largura = 60
                elif any(chave in cabecalho.lower() for chave in ("data", "hora", "nup", "numero", "número")):
                    largura = 22
                elif len(cabecalho) > 25:
                    largura = 34
                else:
                    amostra = [
                        len(str(ws.cell(row, coluna_idx).value or ""))
                        for row in range(1, min(ws.max_row, 100) + 1)
                    ]
                    largura = min(max(max(amostra or [10]) + 2, 12), 32)
                ws.column_dimensions[letra].width = largura

            for row in ws.iter_rows(min_row=2):
                for cell in row:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)

        ws_resumo = writer.sheets["Resumo"]
        ws_resumo.column_dimensions["A"].width = 42
        ws_resumo.column_dimensions["B"].width = 24
        for row in range(2, ws_resumo.max_row + 1):
            ws_resumo.cell(row, 1).font = Font(bold=True)

    return str(caminho_saida)

def exportar_resultado_integrado(
    caminho_saida: Path | str,
    tratamento: ResultadoTratamento,
    auditoria: pd.DataFrame,
    logs_sior: Optional[pd.DataFrame] = None,
    resultado_cadastro: Optional[Dict[str, Any]] = None,
    resultado_varredura: Optional[Dict[str, Any]] = None,
    resultado_lancamento: Optional[Dict[str, Any]] = None,
    metadados: Optional[Mapping[str, Any]] = None,
) -> str:
    caminho_saida = Path(caminho_saida)
    caminho_saida.parent.mkdir(parents=True, exist_ok=True)
    resultado_cadastro = resultado_cadastro or {}
    resultado_varredura = resultado_varredura or {}
    resultado_lancamento = resultado_lancamento or {}
    metadados = dict(metadados or {})

    resumo_linhas = [
        {"Indicador": "Execução ID", "Valor": metadados.get("execucao_id", "")},
        {"Indicador": "Início", "Valor": metadados.get("inicio", "")},
        {"Indicador": "Fim", "Valor": metadados.get("fim", datetime.now().strftime("%d/%m/%Y %H:%M:%S"))},
        {"Indicador": "Status final", "Valor": metadados.get("status", "")},
        {"Indicador": "Duração", "Valor": metadados.get("duracao", "")},
        {"Indicador": "Registros tratados", "Valor": tratamento.resumo.get("total", 0)},
        {"Indicador": "Aptos ao cadastro", "Valor": tratamento.resumo.get("aptos", 0)},
        {"Indicador": "Realizar correção", "Valor": tratamento.resumo.get("correcoes", 0)},
        {"Indicador": "Pendentes para cadastro", "Valor": tratamento.resumo.get("pendentes", 0)},
        {"Indicador": "Cadastros com sucesso", "Valor": resultado_cadastro.get("total_sucessos", 0)},
        {"Indicador": "Erros no cadastro", "Valor": resultado_cadastro.get("total_erros", 0)},
        {"Indicador": "Varreduras administrativas com sucesso", "Valor": resultado_varredura.get("total_sucessos", 0)},
        {"Indicador": "Erros na varredura administrativa", "Valor": resultado_varredura.get("total_erros", 0)},
        {"Indicador": "Tarefas lançadas", "Valor": resultado_lancamento.get("total_sucessos", 0)},
        {"Indicador": "Erros no lançamento", "Valor": resultado_lancamento.get("total_erros", 0)},
        {"Indicador": "Arquivo dados_cadastro_SD", "Valor": metadados.get("arquivo_dados_cadastro", "")},
        {"Indicador": "Arquivo classificado usado no cadastro", "Valor": metadados.get("arquivo_classificado", "")},
        {"Indicador": "Banco local de NUPs", "Valor": metadados.get("banco_nups", "")},
        {"Indicador": "Base de editais", "Valor": metadados.get("base_editais", "")},
    ]
    resumo = pd.DataFrame(resumo_linhas)

    abas = {
        "Resumo": resumo,
        ABA_APTO: tratamento.aptos,
        ABA_CORRECAO: tratamento.correcoes,
        ABA_PENDENTE: tratamento.pendentes,
        "Dados Tratados": tratamento.todos,
        "Logs Varredura SIOR": _df(logs_sior),
        "Logs Cadastro Dívida": _df(resultado_cadastro.get("logs")),
        "Logs Varredura Adm": _df(resultado_varredura.get("logs")),
        "Logs Tarefas Dívida": _df(resultado_lancamento.get("logs")),
        "Auditoria Integrada": _df(auditoria),
    }

    # Abas auxiliares preservam o retorno completo dos módulos existentes.
    auxiliares = {
        "Cadastro Sucessos": _df(resultado_cadastro.get("sucessos")),
        "Cadastro Erros": _df(resultado_cadastro.get("erros")),
        "Varredura Processos": _df(resultado_varredura.get("processos")),
        "Varredura IDs": _df(resultado_varredura.get("ids")),
        "Tarefas Sucessos": _df(resultado_lancamento.get("sucessos")),
        "Tarefas Erros": _df(resultado_lancamento.get("erros")),
    }
    abas.update(auxiliares)

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        for nome, df in abas.items():
            _sanear_para_excel(df).to_excel(writer, sheet_name=nome[:31], index=False)

        for nome, ws in writer.sheets.items():
            cor = CORES_ABAS.get(nome, "546E7A")
            fill = PatternFill("solid", fgColor=cor)
            font = Font(color="FFFFFF", bold=True)
            ws.freeze_panes = "A2"
            if ws.max_row >= 1 and ws.max_column >= 1:
                ws.auto_filter.ref = ws.dimensions
                for cell in ws[1]:
                    cell.fill = fill
                    cell.font = font
                    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                ws.row_dimensions[1].height = 32

            for coluna_idx in range(1, ws.max_column + 1):
                letra = get_column_letter(coluna_idx)
                cabecalho = str(ws.cell(1, coluna_idx).value or "")
                largura = 14
                if any(chave in cabecalho.lower() for chave in ("observ", "mensagem", "detalhe", "orient", "resposta")):
                    largura = 60
                elif any(chave in cabecalho.lower() for chave in ("data", "hora", "nup", "numero", "número")):
                    largura = 22
                elif len(cabecalho) > 25:
                    largura = 34
                else:
                    amostra = [
                        len(str(ws.cell(row, coluna_idx).value or ""))
                        for row in range(1, min(ws.max_row, 100) + 1)
                    ]
                    largura = min(max(max(amostra or [10]) + 2, 12), 32)
                ws.column_dimensions[letra].width = largura

            for row in ws.iter_rows(min_row=2):
                for cell in row:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)

        # Formatação específica do resumo.
        ws_resumo = writer.sheets["Resumo"]
        ws_resumo.column_dimensions["A"].width = 42
        ws_resumo.column_dimensions["B"].width = 90
        for row in range(2, ws_resumo.max_row + 1):
            ws_resumo.cell(row, 1).font = Font(bold=True)

    return str(caminho_saida)
