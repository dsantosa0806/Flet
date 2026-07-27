from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

import pandas as pd
import re
import unicodedata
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
    "Cadastro Sucessos": "2E7D32",
    "Cadastro Erros": "C62828",
    "Varredura Processos": "5D4037",
    "Tarefas Erros": "C62828",
    "Defesas": "6A1B9A",
}


def _df(valor: Any) -> pd.DataFrame:
    return valor.copy() if isinstance(valor, pd.DataFrame) else pd.DataFrame()


def _sanear_para_excel(df: pd.DataFrame) -> pd.DataFrame:
    resultado = df.copy()
    for coluna in resultado.columns:
        if resultado[coluna].dtype == object:
            resultado[coluna] = resultado[coluna].map(
                lambda v: (
                    f"'{v}"
                    if isinstance(v, str)
                    and (
                        v.startswith(("=", "+", "@"))
                        or (v.startswith("-") and v.strip() != "-")
                    )
                    else v
                )
            )
    return resultado


def _desabilitar_quebras_pagina(ws: Any) -> None:
    """Faz a planilha abrir no modo Normal, sem exibir quebras de página.

    Além de ocultar as linhas pontilhadas, remove eventuais quebras manuais
    herdadas de modelos ou de manipulações anteriores do workbook.
    """
    try:
        ws.sheet_view.view = "normal"
        ws.sheet_view.showPageBreaks = False
    except Exception:
        pass

    try:
        ws.row_breaks.brk = []
    except Exception:
        pass

    try:
        ws.col_breaks.brk = []
    except Exception:
        pass


# Ordem obrigatória da aba "Cadastro Sucessos". Este bloco replica o molde
# principal de dados_cadastro_SD.xlsx. Somente depois dele são acrescentados
# os identificadores e retornos técnicos produzidos pelo cadastro no Sapiens.
COLUNAS_CADASTRO_SUCESSOS = [
    "NUP Sapiens",
    "Credor",
    "Complemento1",
    "Complemento2",
    "Número do Auto - Auto de Infração",
    "Devedor",
    "Data do Vencimento do Último Boleto - Análise e Conferência Sapiens",
    "Data de Início da Multa de Mora - Análise e Conferência Sapiens",
    "Data de Início da Taxa SELIC - Análise e Conferência Sapiens",
    "Valor Original - Financeiro",
    "Modalidade",
    "Número do Auto2",
    "Data da Infração",
    "Data da Notificação Inicial",
    "Const. Def. Cred",
    "Decurso do prazo da defesa",
    "Regional",
    "Unidade",
    "Etiqueta",
    "Prescrição Executória",
    "TecnicoAnalise",
    "DataAnalise",
    "TecnicoConferencia",
    "DataConferencia",
    "Data Cadastro ADM",
    "Data Cadastro Dívida",
    "30 Dias - Decadencial",
    "3 anos - Intercorrente",
    "5 anos - Executória",
    "Validação Data Infração vs Notificação",
    "Validação Data Infração vs Decurso Defesa",
    "Validação Decurso Defesa vs Notificação Inicial",
    "Validação Postagem NA x Publicação NA DOU",
    "Validação Vencimento NA x Postagem NP",
    "Validação Postagem NP x Publicação NP DOU",
    "Validação Postagem NP x Publicação NP DOU * (Duplicada)",
    "Validação Vencimento NP",
    "Validação Data Atual x Prescrição Executória",
    "Validação Utilizou AR NA ou Edital NA",
    "Validação Utilizou AR NP ou Edital NP",
    "Encaminhamento CCOBE *(Modificada)",
    "Recuperação de Crédito *(Modificada)",
    "Inscrito em DAU",
    "Data Inscrito *(Modificada)",
    "Supervisor",
    "Concat Devedor",
]


MAPEAMENTO_CADASTRO_SUCESSOS = {
    "NUP Sapiens": ["NUP Sapiens", "NUP"],
    "Credor": ["Credor", "CREDOR"],
    "Complemento1": ["Complemento1", "COMPLEMENTO1"],
    "Complemento2": ["Complemento2", "COMPLEMENTO2"],
    "Número do Auto - Auto de Infração": [
        "Número do Auto - Auto de Infração", "NUMERO1", "Número do Auto2", "NUMERO2"
    ],
    "Devedor": ["Devedor", "DEVEDOR", "DevedorNormalizado", "DEVEDOR_NORMALIZADO"],
    "Data do Vencimento do Último Boleto - Análise e Conferência Sapiens": [
        "Data do Vencimento do Último Boleto - Análise e Conferência Sapiens", "VENCIMENTO"
    ],
    "Data de Início da Multa de Mora - Análise e Conferência Sapiens": [
        "Data de Início da Multa de Mora - Análise e Conferência Sapiens", "MORA"
    ],
    "Data de Início da Taxa SELIC - Análise e Conferência Sapiens": [
        "Data de Início da Taxa SELIC - Análise e Conferência Sapiens", "SELIC"
    ],
    "Valor Original - Financeiro": ["Valor Original - Financeiro", "VALOR", "VALOR_NUMERICO"],
    "Modalidade": ["Modalidade", "MODALIDADE"],
    "Número do Auto2": ["Número do Auto2", "NUMERO2", "Número do Auto - Auto de Infração", "NUMERO1"],
    "Data da Infração": ["Data da Infração", "INFRACAO"],
    "Data da Notificação Inicial": ["Data da Notificação Inicial", "NOTIFICACAO"],
    "Const. Def. Cred": ["Const. Def. Cred", "CONSTITUICAO"],
    "Decurso do prazo da defesa": ["Decurso do prazo da defesa", "DECURSO"],
    "Regional": ["Regional", "REGIONAL"],
    "Unidade": ["Unidade", "UNIDADE"],
    "Etiqueta": ["Etiqueta", "ETIQUETA"],
    "Prescrição Executória": ["Prescrição Executória"],
    "TecnicoAnalise": ["TecnicoAnalise"],
    "DataAnalise": ["DataAnalise"],
    "TecnicoConferencia": ["TecnicoConferencia"],
    "DataConferencia": ["DataConferencia"],
    "Data Cadastro ADM": ["Data Cadastro ADM"],
    "Data Cadastro Dívida": ["Data Cadastro Dívida"],
    "30 Dias - Decadencial": ["30 Dias - Decadencial"],
    "3 anos - Intercorrente": ["3 anos - Intercorrente"],
    "5 anos - Executória": ["5 anos - Executória"],
    "Validação Data Infração vs Notificação": ["Validação Data Infração vs Notificação"],
    "Validação Data Infração vs Decurso Defesa": ["Validação Data Infração vs Decurso Defesa"],
    "Validação Decurso Defesa vs Notificação Inicial": ["Validação Decurso Defesa vs Notificação Inicial"],
    "Validação Postagem NA x Publicação NA DOU": ["Validação Postagem NA x Publicação NA DOU"],
    "Validação Vencimento NA x Postagem NP": ["Validação Vencimento NA x Postagem NP"],
    "Validação Postagem NP x Publicação NP DOU": ["Validação Postagem NP x Publicação NP DOU"],
    "Validação Postagem NP x Publicação NP DOU * (Duplicada)": [
        "Validação Postagem NP x Publicação NP DOU * (Duplicada)"
    ],
    "Validação Vencimento NP": ["Validação Vencimento NP"],
    "Validação Data Atual x Prescrição Executória": ["Validação Data Atual x Prescrição Executória"],
    "Validação Utilizou AR NA ou Edital NA": ["Validação Utilizou AR NA ou Edital NA"],
    "Validação Utilizou AR NP ou Edital NP": ["Validação Utilizou AR NP ou Edital NP"],
    "Encaminhamento CCOBE *(Modificada)": ["Encaminhamento CCOBE *(Modificada)"],
    "Recuperação de Crédito *(Modificada)": ["Recuperação de Crédito *(Modificada)"],
    "Inscrito em DAU": ["Inscrito em DAU"],
    "Data Inscrito *(Modificada)": ["Data Inscrito *(Modificada)"],
    "Supervisor": ["Supervisor"],
    "Concat Devedor": ["Concat Devedor", "Devedor", "DEVEDOR"],
}


COLUNAS_DATA_CADASTRO_SUCESSOS = {
    "Data do Vencimento do Último Boleto - Análise e Conferência Sapiens",
    "Data de Início da Multa de Mora - Análise e Conferência Sapiens",
    "Data de Início da Taxa SELIC - Análise e Conferência Sapiens",
    "Data da Infração",
    "Data da Notificação Inicial",
    "Const. Def. Cred",
    "Decurso do prazo da defesa",
    "Prescrição Executória",
    "DataAnalise",
    "DataConferencia",
    "Data Cadastro ADM",
    "Data Cadastro Dívida",
    "Data Inscrito *(Modificada)",
}


COLUNAS_RETORNO_CADASTRO_PRIORITARIAS = [
    "PessoaID",
    "CreditoID",
    "NumeroCredito",
    "Status",
    "Mensagem",
    "DataHoraCadastro",
    "StatusLancamentoTarefa",
    "MensagemLancamentoTarefa",
    "FaseID",
    "FaseUUID",
]


def _normalizar_nome_coluna(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    return re.sub(r"[^A-Z0-9]+", "_", texto.upper()).strip("_")


def _normalizar_nup_chave(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _normalizar_auto_chave(valor: Any) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(valor or "").upper())


def _valor_preenchido(valor: Any) -> bool:
    if valor is None:
        return False
    try:
        if pd.isna(valor):
            return False
    except (TypeError, ValueError):
        pass
    return str(valor).strip().lower() not in {"", "nan", "nat", "none"}


def _mapa_colunas(df: pd.DataFrame) -> Dict[str, str]:
    return {_normalizar_nome_coluna(coluna): coluna for coluna in df.columns}


def _obter_valor_alias(
    registro: Optional[pd.Series],
    mapa_colunas: Mapping[str, str],
    aliases: Sequence[str],
) -> Any:
    if registro is None:
        return ""
    for alias in aliases:
        coluna = mapa_colunas.get(_normalizar_nome_coluna(alias))
        if coluna is None:
            continue
        valor = registro.get(coluna, "")
        if _valor_preenchido(valor):
            return valor
    return ""


def _serie_por_alias(
    df: pd.DataFrame,
    mapa_colunas: Mapping[str, str],
    aliases: Sequence[str],
) -> pd.Series:
    for alias in aliases:
        coluna = mapa_colunas.get(_normalizar_nome_coluna(alias))
        if coluna is not None:
            return df[coluna]
    return pd.Series([""] * len(df), index=df.index, dtype=object)


def _converter_data_para_excel(valor: Any) -> Any:
    if not _valor_preenchido(valor):
        return ""
    if isinstance(valor, pd.Timestamp):
        if pd.isna(valor):
            return ""
        return valor.normalize().to_pydatetime()
    if isinstance(valor, datetime):
        return valor.replace(hour=0, minute=0, second=0, microsecond=0)
    if isinstance(valor, date):
        return datetime(valor.year, valor.month, valor.day)

    texto = str(valor).strip()
    if texto.lower() in {"sem data", "não informado", "nao informado", "-"}:
        return texto

    # Datas oriundas do Excel podem chegar como número serial.
    if isinstance(valor, (int, float)) and 1 <= float(valor) <= 100000:
        try:
            convertido = pd.Timestamp("1899-12-30") + pd.to_timedelta(float(valor), unit="D")
            return convertido.normalize().to_pydatetime()
        except (TypeError, ValueError, OverflowError):
            pass

    # Datas ISO devem ser interpretadas como ano-mês-dia. Aplicar dayfirst=True
    # indiscriminadamente transformaria, por exemplo, 2026-07-01 em 07/01/2026.
    if re.match(r"^\d{4}[-/]\d{2}[-/]\d{2}(?:[T\s].*)?$", texto):
        convertido = pd.to_datetime(texto, yearfirst=True, errors="coerce")
    else:
        convertido = pd.to_datetime(texto, dayfirst=True, errors="coerce")
    if pd.isna(convertido):
        return valor
    return convertido.normalize().to_pydatetime()


def _eh_coluna_data_cadastro_sucessos(coluna: str) -> bool:
    return (
        coluna in COLUNAS_DATA_CADASTRO_SUCESSOS
        or _normalizar_nome_coluna(coluna).startswith("DATA")
    )


def montar_cadastro_sucessos(
    aptos: Optional[pd.DataFrame],
    sucessos: Optional[pd.DataFrame],
) -> pd.DataFrame:
    """Monta a aba de sucessos no molde completo de dados_cadastro_SD.

    O registro de retorno do módulo de cadastro possui somente o molde oficial
    de entrada e os identificadores criados pelo Sapiens. Para recuperar as
    colunas analíticas, o método faz o de/para com a aba apta pelo conjunto
    NUP + AUTO. Quando o AUTO não estiver disponível, utiliza o NUP somente se
    ele identificar de forma inequívoca um único registro apto.
    """
    df_sucessos = _df(sucessos).reset_index(drop=True)
    df_aptos = _df(aptos).reset_index(drop=True)
    if df_sucessos.empty:
        return pd.DataFrame(columns=COLUNAS_CADASTRO_SUCESSOS)

    mapa_sucessos = _mapa_colunas(df_sucessos)
    mapa_aptos = _mapa_colunas(df_aptos)

    aptos_composto: Dict[str, int] = {}
    aptos_por_nup: Dict[str, int] = {}
    nups_duplicados = set()

    if not df_aptos.empty:
        nups_aptos = _serie_por_alias(df_aptos, mapa_aptos, ["NUP Sapiens", "NUP"]).map(_normalizar_nup_chave)
        autos_aptos = _serie_por_alias(
            df_aptos,
            mapa_aptos,
            ["Número do Auto2", "Número do Auto - Auto de Infração", "NUMERO2", "NUMERO1"],
        ).map(_normalizar_auto_chave)

        for indice_linha, (nup, auto) in enumerate(zip(nups_aptos, autos_aptos)):
            if nup and auto:
                aptos_composto.setdefault(f"{nup}|{auto}", indice_linha)
            if nup:
                if nup in aptos_por_nup:
                    nups_duplicados.add(nup)
                else:
                    aptos_por_nup[nup] = indice_linha
        for nup in nups_duplicados:
            aptos_por_nup.pop(nup, None)

    linhas: List[Dict[str, Any]] = []
    aliases_representados = {
        _normalizar_nome_coluna(alias)
        for aliases in MAPEAMENTO_CADASTRO_SUCESSOS.values()
        for alias in aliases
    }
    colunas_extras = [
        coluna
        for coluna in COLUNAS_RETORNO_CADASTRO_PRIORITARIAS
        if _normalizar_nome_coluna(coluna) in mapa_sucessos
    ]
    colunas_extras.extend(
        coluna
        for coluna in df_sucessos.columns
        if not str(coluna).startswith("_")
        and _normalizar_nome_coluna(coluna) not in aliases_representados
        and coluna not in colunas_extras
    )

    for _, registro_sucesso in df_sucessos.iterrows():
        nup = _normalizar_nup_chave(
            _obter_valor_alias(registro_sucesso, mapa_sucessos, ["NUP", "NUP Sapiens"])
        )
        auto = _normalizar_auto_chave(
            _obter_valor_alias(
                registro_sucesso,
                mapa_sucessos,
                ["NUMERO2", "NUMERO1", "Número do Auto2", "Número do Auto - Auto de Infração"],
            )
        )
        indice_apto = aptos_composto.get(f"{nup}|{auto}") if nup and auto else None
        if indice_apto is None and nup:
            indice_apto = aptos_por_nup.get(nup)
        registro_apto = df_aptos.iloc[indice_apto] if indice_apto is not None else None

        linha: Dict[str, Any] = {}
        for coluna_destino in COLUNAS_CADASTRO_SUCESSOS:
            aliases = MAPEAMENTO_CADASTRO_SUCESSOS[coluna_destino]
            valor = _obter_valor_alias(registro_apto, mapa_aptos, aliases)
            if not _valor_preenchido(valor):
                valor = _obter_valor_alias(registro_sucesso, mapa_sucessos, aliases)
            linha[coluna_destino] = (
                _converter_data_para_excel(valor)
                if coluna_destino in COLUNAS_DATA_CADASTRO_SUCESSOS
                else valor
            )

        for coluna_extra in colunas_extras:
            valor = registro_sucesso.get(coluna_extra, "")
            linha[coluna_extra] = (
                _converter_data_para_excel(valor)
                if _eh_coluna_data_cadastro_sucessos(str(coluna_extra))
                else valor
            )
        linhas.append(linha)

    return pd.DataFrame(linhas, columns=COLUNAS_CADASTRO_SUCESSOS + colunas_extras)


COLUNAS_DEFESAS = [
    "NUP",
    "DEFESA_PROTOCOLO",
    "DEFESA_JULGAMENTO",
    "DEFESA_CIENCIA",
]


def montar_defesas(cadastro_sucessos: Optional[pd.DataFrame]) -> pd.DataFrame:
    """Monta a aba Defesas somente com cadastros concluídos com sucesso.

    A existência de defesa é determinada pelo preenchimento de
    ``DEFESA_PROTOCOLO``. Como a validação do cadastro exige as três datas
    quando há defesa, julgamento e ciência são preservados no mesmo registro.
    """
    df = _df(cadastro_sucessos).reset_index(drop=True)
    if df.empty:
        return pd.DataFrame(columns=COLUNAS_DEFESAS)

    mapa = _mapa_colunas(df)
    coluna_nup = (
        mapa.get(_normalizar_nome_coluna("NUP Sapiens"))
        or mapa.get(_normalizar_nome_coluna("NUP"))
    )
    coluna_protocolo = mapa.get(_normalizar_nome_coluna("DEFESA_PROTOCOLO"))
    coluna_julgamento = mapa.get(_normalizar_nome_coluna("DEFESA_JULGAMENTO"))
    coluna_ciencia = mapa.get(_normalizar_nome_coluna("DEFESA_CIENCIA"))

    if coluna_protocolo is None:
        return pd.DataFrame(columns=COLUNAS_DEFESAS)

    linhas: List[Dict[str, Any]] = []
    for _, registro in df.iterrows():
        protocolo = registro.get(coluna_protocolo, "")
        if not _valor_preenchido(protocolo):
            continue

        linhas.append(
            {
                "NUP": registro.get(coluna_nup, "") if coluna_nup else "",
                "DEFESA_PROTOCOLO": _converter_data_para_excel(protocolo),
                "DEFESA_JULGAMENTO": _converter_data_para_excel(
                    registro.get(coluna_julgamento, "") if coluna_julgamento else ""
                ),
                "DEFESA_CIENCIA": _converter_data_para_excel(
                    registro.get(coluna_ciencia, "") if coluna_ciencia else ""
                ),
            }
        )

    return pd.DataFrame(linhas, columns=COLUNAS_DEFESAS)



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
            _desabilitar_quebras_pagina(ws)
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

def _gravar_abas_resultado(
    caminho_saida: Path | str,
    abas: Mapping[str, pd.DataFrame],
) -> str:
    """Grava e formata um conjunto de abas do resultado integrado."""
    caminho_saida = Path(caminho_saida)
    caminho_saida.parent.mkdir(parents=True, exist_ok=True)

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        for nome, df in abas.items():
            _sanear_para_excel(_df(df)).to_excel(
                writer,
                sheet_name=nome[:31],
                index=False,
            )

        for nome, ws in writer.sheets.items():
            _desabilitar_quebras_pagina(ws)
            cor = CORES_ABAS.get(nome, "546E7A")
            fill = PatternFill("solid", fgColor=cor)
            font = Font(color="FFFFFF", bold=True)
            ws.freeze_panes = "A2"

            if ws.max_row >= 1 and ws.max_column >= 1:
                ws.auto_filter.ref = ws.dimensions
                for cell in ws[1]:
                    cell.fill = fill
                    cell.font = font
                    cell.alignment = Alignment(
                        horizontal="center",
                        vertical="center",
                        wrap_text=True,
                    )
                ws.row_dimensions[1].height = 32

            for coluna_idx in range(1, ws.max_column + 1):
                letra = get_column_letter(coluna_idx)
                cabecalho = str(ws.cell(1, coluna_idx).value or "")
                largura = 14
                if any(
                    chave in cabecalho.lower()
                    for chave in ("observ", "mensagem", "detalhe", "orient", "resposta")
                ):
                    largura = 60
                elif any(
                    chave in cabecalho.lower()
                    for chave in ("data", "hora", "nup", "numero", "número")
                ):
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

            if nome == "Cadastro Sucessos" and ws.max_row >= 2:
                for coluna_idx in range(1, ws.max_column + 1):
                    cabecalho = str(ws.cell(1, coluna_idx).value or "")
                    if _eh_coluna_data_cadastro_sucessos(cabecalho):
                        for linha_idx in range(2, ws.max_row + 1):
                            ws.cell(linha_idx, coluna_idx).number_format = "dd/mm/yyyy"

            if nome == "Defesas" and ws.max_row >= 2:
                for coluna_idx in range(1, ws.max_column + 1):
                    cabecalho = str(ws.cell(1, coluna_idx).value or "")
                    if cabecalho in {
                        "DEFESA_PROTOCOLO",
                        "DEFESA_JULGAMENTO",
                        "DEFESA_CIENCIA",
                    }:
                        for linha_idx in range(2, ws.max_row + 1):
                            ws.cell(linha_idx, coluna_idx).number_format = "dd/mm/yyyy"

        if "Resumo" in writer.sheets:
            ws_resumo = writer.sheets["Resumo"]
            ws_resumo.column_dimensions["A"].width = 42
            ws_resumo.column_dimensions["B"].width = 90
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
    cadastro_sucessos = montar_cadastro_sucessos(
        tratamento.aptos,
        _df(resultado_cadastro.get("sucessos")),
    )

    defesas = montar_defesas(cadastro_sucessos)

    auxiliares = {
        "Cadastro Sucessos": cadastro_sucessos,
        "Cadastro Erros": _df(resultado_cadastro.get("erros")),
        "Varredura Processos": _df(resultado_varredura.get("processos")),
        "Varredura IDs": _df(resultado_varredura.get("ids")),
        "Tarefas Sucessos": _df(resultado_lancamento.get("sucessos")),
        "Tarefas Erros": _df(resultado_lancamento.get("erros")),
        "Defesas": defesas,
    }
    abas.update(auxiliares)

    _gravar_abas_resultado(caminho_saida, abas)

    # Arquivo operacional reduzido, criado automaticamente na mesma pasta.
    # Ele contém apenas as abas solicitadas para conferência e tratamento.
    caminho_resumido = caminho_saida.with_name("Resultado_Resumido.xlsx")
    nomes_resumidos = [
        "Resumo",
        "Cadastro Sucessos",
        "Cadastro Erros",
        ABA_CORRECAO,
        ABA_PENDENTE,
        "Varredura Processos",
        "Tarefas Erros",
        "Defesas",
    ]
    abas_resumidas = {
        nome: abas.get(nome, pd.DataFrame())
        for nome in nomes_resumidos
    }
    _gravar_abas_resultado(caminho_resumido, abas_resumidas)

    return str(caminho_saida)