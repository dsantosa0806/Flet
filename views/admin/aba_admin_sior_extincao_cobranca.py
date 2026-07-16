# ==========================================================
# ABA ADMIN - SIOR EXTINÇÃO DE COBRANÇA
# ==========================================================
from __future__ import annotations

import os
import re
import threading
import traceback
import unicodedata
from collections import deque
from datetime import datetime
from typing import Any, Dict, List

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation
from selenium.webdriver.common.by import By

import config
from navegador.sior_selenium_execution import (
    encerrar_navegador_sior,
    iniciar_sessao_sior,
    safe_get,
    sincronizar_cookies_navegador_para_session,
)
from requests_data.requisicoes_sior_extincao_cobranca import (
    COLUNAS_LOG,
    COLUNAS_LOTE,
    LIMITE_AUTOS_POR_LOTE,
    MOTIVO_CODIGO,
    URL_TELA_EXTINCAO,
    executar_extincoes_cobranca,
    inicializar_tela_extincao,
    preparar_headers_extincao,
)
from utils.open_dir_downloads import abrir_pasta_exportacao
from utils.popups import mostrar_alerta


# ==========================================================
# DESCRIÇÕES DE EXEMPLO
# ==========================================================
DESCRICOES_EXEMPLO = [
    "Extinção da Cobrança, tendo em vista o não cumprimento do prazo de 15 dias da expedição do Edital. (Edital XXX-XXXX NA prazo do DOU/EDITAL INTEIRO TEOR inferior a 15 dias).",
    "Extinção da Cobrança, tendo em vista o não cumprimento do prazo de 30 dias da expedição do Edital. (Edital XXX-XXXX NP prazo do DOU/EDITAL INTEIRO TEOR inferior a 30 dias).",
    "Extinção da Cobrança, tendo em vista o não cumprimento do prazo de 15 dias da expedição do Edital. (Edital Nº 011-2017 NA prazo do DOU e EDITAL INTEIRO TEOR inferior a 15 dias).",
    "Extinção da Cobrança, tendo em vista o erro no conteúdo do DOU-Edital Nº 014-2018. (Texto do DOU faz menção ao Edital 13/2018). Não houve Retificação.",
    "Extinção da Cobrança, Edital NA 089/2017, publicado no DOU, retificado para o Edital NA 001/2018, em 19/01/2018, sem a devolução de prazo para o interessado.",
    "Extinção da Cobrança, Edital NA 090/2017, publicado no DOU, retificado para o Edital NA 002/2018, em 19/01/2018, sem a devolução de prazo para o interessado.",
    "Extinção da Cobrança, tendo em vista que o AR/NA foi devolvido ao remetente e sem publicação editalícia. (OBS: ANALISAR SE HOUVE A MUDANÇA DE ENDEREÇO).",
    "Extinção da Cobrança, tendo em vista que o AR/NP foi devolvido ao remetente e sem publicação editalícia. (OBS: ANALISAR SE HOUVE A MUDANÇA DE ENDEREÇO).",
    "Extinção da Cobrança, tendo em vista a quitação por meio de GRU emitida pelo DETRAN/xx.",
    "Extinção da Cobrança, tendo em vista a ausência do AR digitalizado no SIOR e da publicação do edital.",
    "Extinção da Cobrança, tendo em vista a falha na identificação da placa.",
    "Extinção da Cobrança, tendo em vista a notória divergência do veículo.",
    "Extinção da Cobrança, tendo em vista que a Notificação foi enviada ao proprietário mesmo tendo sido identificado o embarcador/transportador no momento da autuação.",
    "Extinção da cobrança, tendo em vista insubsistência do Auto de Infração, com fundamento no artigo 281, parágrafo único, inciso I. - AUTO P)",
    "Extinção da Cobrança, tendo em vista a divergência do CPF SIOR/Receita Federal.",
    "Extinção da Cobrança, tendo em vista que não aparece o semáforo na imagem de autuação.",
    "Extinção da Cobrança, tendo em vista que não aparece o semáforo em foco vermelho na imagem de autuação.",
    "Extinção da Cobrança, tendo em vista o devedor ser considerado inapto.",
    "Extinção da Cobrança, tendo em vista que o AR/NA foi entregue fora do prazo.",
    "Extinção da Cobrança, tendo em vista que o AR/NP foi entregue fora do prazo.",
    "Extinção da cobrança, tendo em vista que o auto está abaixo do piso de ajuizamento.",
    "Extinção da Cobrança, tendo em vista que o AR foi devolvido ao remetente e não publicação do edital.",
    "Extinção da cobrança, tendo em vista o óbito do devedor.",
    "Extinção da cobrança, tendo em vista a necessidade de protocolar a solicitação de restituição oriunda de processo SEI.",
    "Extinção da cobrança, tendo em vista a necessidade de aplicação do efeito suspensivo para cumprimento de decisão judicial. Processo SEI:",
    "Extinção da cobrança, tendo em vista a ausência de notificação por edital e adesão ao SNE fora do prazo.",
    "Extinção da cobrança, tendo em vista a necessidade de tratamento da leva de cadastro.",
    "Extinção da cobrança, tendo em vista tratar-se de veículo de urgência/emergência.",
    "Extinção da cobrança, tendo em vista a PRESCRIÇÃO EXECUTÓRIA, após a constituição definitiva do crédito, transcorridos 5 anos, não foram identificados atos de cobrança para o processo.",
    "Extinção da cobrança, tendo em vista a apresentação de FICI (invalidado), tornando-se o AIT pendente para cadastro, conforme orientações da PFE.",
    "Extinção da cobrança, em razão da prescrição iminente do crédito, considerando que o prazo prescricional é inferior a 90 dias contados da data atual.",
]

DESCRICAO_PADRAO = DESCRICOES_EXEMPLO[28]


# ==========================================================
# PLANILHA / VALIDAÇÃO
# ==========================================================
def normalizar_nome_coluna(coluna: str) -> str:
    texto = unicodedata.normalize("NFKD", str(coluna or "").strip())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    texto = re.sub(r"[^A-Za-z0-9]+", "_", texto).strip("_")
    return texto.upper()


def normalizar_motivo(valor: Any) -> Dict[str, Any]:
    texto = unicodedata.normalize("NFKD", str(valor or "").strip())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    chave = re.sub(r"\s+", " ", texto).strip().upper()

    aliases = {
        "8": "INSUBSISTENTE",
        "INSUBSISTENTE": "INSUBSISTENTE",
        "10": "OUTRO",
        "OUTRO": "OUTRO",
        "OUTROS": "OUTRO",
    }
    chave = aliases.get(chave, chave)

    if chave not in MOTIVO_CODIGO:
        raise ValueError(
            f"Motivo inválido: {valor}. Use somente Insubsistente ou Outro."
        )

    return {
        "Motivo": "Insubsistente" if chave == "INSUBSISTENTE" else "Outro",
        "CodigoMotivo": int(MOTIVO_CODIGO[chave]),
    }


def validar_ait(auto: Any) -> str:
    texto = str(auto or "").strip().upper()
    if texto.endswith(".0") and texto[:-2].isalnum():
        texto = texto[:-2]

    if len(texto) != 10:
        raise ValueError(
            f"Auto {texto or '(vazio)'} deve conter exatamente 10 caracteres."
        )
    if not re.fullmatch(r"[A-Z][0-9]{9}", texto):
        raise ValueError(
            f"Auto {texto} deve seguir o padrão letra + 9 dígitos."
        )
    return texto


def ler_planilha_molde(caminho_arquivo: str) -> pd.DataFrame:
    if not caminho_arquivo or not os.path.exists(caminho_arquivo):
        raise FileNotFoundError("Selecione uma planilha válida para execução.")

    df_original = pd.read_excel(caminho_arquivo, dtype=str)
    if df_original.empty:
        raise ValueError("A planilha selecionada está vazia.")

    mapa = {normalizar_nome_coluna(c): c for c in df_original.columns}
    obrigatorias = ["AUTO", "MOTIVO", "DESCRICAO"]
    ausentes = [c for c in obrigatorias if c not in mapa]
    if ausentes:
        raise ValueError(
            "A planilha deve conter as colunas Auto, Motivo e Descrição. "
            "Ausentes: " + ", ".join(ausentes)
        )

    df = df_original[[mapa["AUTO"], mapa["MOTIVO"], mapa["DESCRICAO"]]].copy()
    df.columns = ["Auto", "Motivo", "Descricao"]
    df = df.fillna("")

    registros: List[Dict[str, Any]] = []
    erros: List[str] = []

    for idx, row in df.iterrows():
        linha_excel = idx + 2
        auto_original = str(row.get("Auto", "")).strip()
        if not auto_original:
            continue

        motivo_original = str(row.get("Motivo", "")).strip()
        descricao = str(row.get("Descricao", "")).strip()

        try:
            auto = validar_ait(auto_original)
            if not motivo_original:
                raise ValueError("Motivo vazio. Informe Insubsistente ou Outro na própria planilha.")
            motivo = normalizar_motivo(motivo_original)
            if not descricao:
                raise ValueError("Descrição vazia. Informe a descrição na própria planilha.")

            registros.append(
                {
                    "OrdemOriginal": linha_excel - 1,
                    "LinhaExcel": linha_excel,
                    "Auto": auto,
                    "Motivo": motivo["Motivo"],
                    "CodigoMotivo": motivo["CodigoMotivo"],
                    "Descricao": descricao,
                }
            )
        except Exception as ex:
            erros.append(f"Linha {linha_excel}: {ex}")

    if not registros and not erros:
        raise ValueError("A planilha não possui autos preenchidos na coluna Auto.")

    df_validado = pd.DataFrame(registros)
    if not df_validado.empty:
        duplicados = sorted(
            df_validado.loc[df_validado["Auto"].duplicated(keep=False), "Auto"].unique()
        )
        if duplicados:
            erros.append(
                "Autos duplicados não são permitidos: " + ", ".join(duplicados[:30])
            )

    if erros:
        raise ValueError(
            "Foram encontradas inconsistências na planilha:\n" + "\n".join(erros[:50])
        )

    return df_validado[
        [
            "OrdemOriginal",
            "LinhaExcel",
            "Auto",
            "Motivo",
            "CodigoMotivo",
            "Descricao",
        ]
    ].copy()


def gerar_planilha_molde(caminho_saida: str) -> None:
    df_molde = pd.DataFrame(
        [
            {
                "Auto": "S014267241",
                "Motivo": "Outro",
                "Descrição": DESCRICOES_EXEMPLO[28],
            },
            {
                "Auto": "S014270673",
                "Motivo": "Insubsistente",
                "Descrição": DESCRICOES_EXEMPLO[13],
            },
        ]
    )
    df_exemplos = pd.DataFrame(
        {
            "Nº": list(range(1, len(DESCRICOES_EXEMPLO) + 1)),
            "Descrição editável": DESCRICOES_EXEMPLO,
        }
    )
    df_instrucoes = pd.DataFrame(
        {
            "Instruções": [
                "A coluna Auto deve conter exatamente uma letra e nove dígitos.",
                "O Motivo aceita somente Insubsistente (código 8) ou Outro (código 10).",
                "A Descrição é obrigatória e pode ser alterada livremente.",
                "Autos com o mesmo Motivo e a mesma Descrição serão processados juntos, em lotes de até 100.",
                "Não repita o mesmo Auto em mais de uma linha.",
            ]
        }
    )

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        df_molde.to_excel(writer, sheet_name="Molde", index=False)
        df_exemplos.to_excel(writer, sheet_name="Exemplos de Descrição", index=False)
        df_instrucoes.to_excel(writer, sheet_name="Instruções", index=False)

        ws = writer.sheets["Molde"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        ws.column_dimensions["A"].width = 18
        ws.column_dimensions["B"].width = 20
        ws.column_dimensions["C"].width = 120

        validacao = DataValidation(
            type="list",
            formula1='"Insubsistente,Outro"',
            allow_blank=False,
        )
        validacao.error = "Selecione Insubsistente ou Outro."
        validacao.errorTitle = "Motivo inválido"
        ws.add_data_validation(validacao)
        validacao.add("B2:B5000")

        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1F4E78")
            cell.alignment = Alignment(horizontal="center")

        for row in ws.iter_rows(min_row=2, min_col=3, max_col=3):
            row[0].alignment = Alignment(wrap_text=True, vertical="top")

        ws_ex = writer.sheets["Exemplos de Descrição"]
        ws_ex.column_dimensions["A"].width = 8
        ws_ex.column_dimensions["B"].width = 140
        for row in ws_ex.iter_rows(min_row=2, min_col=2, max_col=2):
            row[0].alignment = Alignment(wrap_text=True, vertical="top")

        ws_ins = writer.sheets["Instruções"]
        ws_ins.column_dimensions["A"].width = 140
        for row in ws_ins.iter_rows(min_row=2, min_col=1, max_col=1):
            row[0].alignment = Alignment(wrap_text=True, vertical="top")


def exportar_logs_excel(
    caminho_saida: str,
    df_molde: pd.DataFrame,
    df_logs: pd.DataFrame,
    df_lotes: pd.DataFrame,
) -> None:
    df_logs = df_logs if df_logs is not None else pd.DataFrame(columns=COLUNAS_LOG)
    df_lotes = df_lotes if df_lotes is not None else pd.DataFrame(columns=COLUNAS_LOTE)

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        df_logs.to_excel(writer, sheet_name="Logs por Auto", index=False)
        df_lotes.to_excel(writer, sheet_name="Logs por Lote", index=False)
        df_molde.to_excel(writer, sheet_name="Molde Processado", index=False)

        if not df_logs.empty:
            resumo_status = (
                df_logs.groupby("Status", dropna=False)
                .size()
                .reset_index(name="Quantidade")
                .sort_values("Status")
            )
            resumo_motivo = (
                df_logs.groupby(["Motivo", "CodigoMotivo", "Status"], dropna=False)
                .size()
                .reset_index(name="Quantidade")
                .sort_values(["CodigoMotivo", "Status"])
            )
        else:
            resumo_status = pd.DataFrame(columns=["Status", "Quantidade"])
            resumo_motivo = pd.DataFrame(
                columns=["Motivo", "CodigoMotivo", "Status", "Quantidade"]
            )

        resumo_status.to_excel(writer, sheet_name="Resumo", index=False)
        resumo_motivo.to_excel(writer, sheet_name="Resumo por Motivo", index=False)

        for sheet in writer.sheets.values():
            sheet.freeze_panes = "A2"
            for column_cells in sheet.columns:
                letra = column_cells[0].column_letter
                maior = 0
                for cell in column_cells:
                    try:
                        maior = max(maior, len(str(cell.value or "")))
                    except Exception:
                        pass
                sheet.column_dimensions[letra].width = min(max(maior + 2, 10), 90)


def resumo_execucao_df(df: pd.DataFrame) -> Dict[str, Any]:
    if df is None or df.empty:
        return {
            "total_autos": 0,
            "total_grupos": 0,
            "total_lotes": 0,
            "por_motivo": pd.DataFrame(),
        }

    grupos = df.groupby(["CodigoMotivo", "Motivo", "Descricao"], sort=False).size()
    total_lotes = sum(
        (int(qtd) + LIMITE_AUTOS_POR_LOTE - 1) // LIMITE_AUTOS_POR_LOTE
        for qtd in grupos.tolist()
    )
    por_motivo = (
        df.groupby(["CodigoMotivo", "Motivo"], dropna=False)
        .agg(Autos=("Auto", "count"), Descricoes=("Descricao", "nunique"))
        .reset_index()
        .sort_values("CodigoMotivo")
    )
    return {
        "total_autos": int(len(df)),
        "total_grupos": int(len(grupos)),
        "total_lotes": int(total_lotes),
        "por_motivo": por_motivo,
    }


# ==========================================================
# ABA
# ==========================================================
def aba_admin_sior_extincao_cobranca(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    dialogo_confirmacao = ft.AlertDialog(
        modal=True,
        title=ft.Text(""),
        content=ft.Text(""),
        actions=[],
        open=False,
    )

    def abrir_dialogo(dialogo):
        """Abre o diálogo no overlay, sem ocupar espaço na Column principal."""
        try:
            if dialogo not in page.overlay:
                page.overlay.append(dialogo)
            dialogo.open = True
            page.update()
            return
        except Exception:
            pass

        try:
            page.open(dialogo)
            return
        except Exception:
            pass

        page.dialog = dialogo
        dialogo.open = True
        page.update()

    def fechar_dialogo(dialogo):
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

    pasta_base_saida = getattr(config, "PASTA_EXPORT_ADMIN", r"C:\Downloads")
    os.makedirs(pasta_base_saida, exist_ok=True)

    estado = {
        "arquivo_molde": None,
        "df_molde": pd.DataFrame(
            columns=[
                "OrdemOriginal",
                "LinhaExcel",
                "Auto",
                "Motivo",
                "CodigoMotivo",
                "Descricao",
            ]
        ),
        "df_logs": pd.DataFrame(columns=COLUNAS_LOG),
        "df_lotes": pd.DataFrame(columns=COLUNAS_LOTE),
        "caminho_saida": None,
        "pasta_saida": None,
    }

    # ======================================================
    # CONTROLES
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

    btn_baixar_molde = ft.ElevatedButton(
        "Gerar planilha molde",
        icon=ft.Icons.DOWNLOAD,
    )
    btn_selecionar = ft.ElevatedButton(
        "Selecionar planilha",
        icon=ft.Icons.UPLOAD_FILE,
    )
    btn_executar = ft.ElevatedButton(
        "Iniciar Extinção",
        icon=ft.Icons.PLAY_ARROW,
        bgcolor="green",
        color="white",
        disabled=True,
    )
    btn_exportar_logs = ft.ElevatedButton(
        "Abrir XLSX de logs",
        icon=ft.Icons.TABLE_VIEW,
        visible=False,
    )
    btn_limpar_logs = ft.ElevatedButton(
        "Limpar logs",
        icon=ft.Icons.CLEANING_SERVICES,
    )

    # ======================================================
    # PAINEL DE PROGRESSO — MESMO PADRÃO DO ENCAMINHAMENTO
    # ======================================================
    txt_percentual = ft.Text("0,0%", size=20, weight="bold", color=ft.Colors.BLUE_700)
    barra = ft.ProgressBar(value=0, expand=True)
    txt_status = ft.Text(
        "Aguardando o início da extinção.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.BLUE_700,
        weight="bold",
        selectable=True,
    )
    txt_processados = ft.Text("0 / 0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_restantes = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_velocidade = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_previsao = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_tempo = ft.Text("00:00:00", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_eta = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_resultado = ft.Text(
        "Sucessos: 0 • Erros: 0 • Autos extintos: 0 • Lotes: 0 / 0",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_700,
        selectable=True,
    )

    def criar_card_indicador(titulo: str, valor, icone):
        return ft.Container(
            content=ft.Row(
                controls=[
                    ft.Icon(icone, size=22, color=ft.Colors.BLUE_700),
                    ft.Column(
                        controls=[
                            ft.Text(
                                titulo,
                                size=max(10, DEFAULT_FONT_SIZE - 1),
                                color=ft.Colors.GREY_600,
                            ),
                            valor,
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
            controls=[
                ft.Row(
                    controls=[
                        ft.Row(
                            controls=[
                                ft.Icon(ft.Icons.REMOVE_CIRCLE_OUTLINE, color=ft.Colors.BLUE_700),
                                ft.Text(
                                    "Acompanhamento da Extinção de Cobrança SIOR",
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
                ft.Row(controls=[barra]),
                txt_resultado,
                ft.Row(
                    controls=[
                        criar_card_indicador("Processados", txt_processados, ft.Icons.CHECKLIST),
                        criar_card_indicador("Restantes", txt_restantes, ft.Icons.PENDING_ACTIONS),
                        criar_card_indicador("Velocidade média", txt_velocidade, ft.Icons.SPEED),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    controls=[
                        criar_card_indicador("Previsão de término", txt_previsao, ft.Icons.EVENT_AVAILABLE),
                        criar_card_indicador("Tempo restante", txt_eta, ft.Icons.HOURGLASS_BOTTOM),
                        criar_card_indicador("Tempo decorrido", txt_tempo, ft.Icons.TIMER_OUTLINED),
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
        label="📝 Últimos eventos relevantes",
        hint_text="Somente início, alertas, erros e conclusão serão exibidos aqui.",
        multiline=True,
        read_only=True,
        min_lines=5,
        max_lines=5,
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    resumo_planilha = ft.Text("", size=DEFAULT_FONT_SIZE, visible=False, selectable=True)
    arquivos_gerados = ft.Column(controls=[], spacing=5, visible=False)

    tabela_preview = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("Auto", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Motivo", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Código", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Descrição", size=DEFAULT_FONT_SIZE)),
        ],
        rows=[],
        visible=False,
        data_text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    container_preview = ft.Container(
        content=ft.Row([tabela_preview], scroll=ft.ScrollMode.AUTO),
        height=240,
        padding=10,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_600),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
        visible=False,
    )

    file_picker = ft.FilePicker()
    page.overlay.append(file_picker)

    eventos_relevantes = deque(maxlen=8)
    lock_eventos = threading.RLock()
    lock_progresso = threading.RLock()
    estado_progresso: Dict[str, Any] = {}

    # ======================================================
    # HELPERS UI
    # ======================================================
    def fmt_numero(valor: Any) -> str:
        try:
            return f"{int(valor):,}".replace(",", ".")
        except Exception:
            return "0"

    def fmt_duracao(segundos: Any) -> str:
        if segundos is None:
            return "Calculando..."
        try:
            total = max(0, int(float(segundos)))
        except Exception:
            return "Calculando..."
        horas, resto = divmod(total, 3600)
        minutos, segundos_restantes = divmod(resto, 60)
        return f"{horas:02d}:{minutos:02d}:{segundos_restantes:02d}"

    def _mensagem_relevante(mensagem: str) -> bool:
        texto = str(mensagem or "").strip()
        normalizado = texto.casefold()
        if texto.startswith(("❌", "⚠", "🚧", "🎉")):
            return True
        termos = (
            "iniciando sessão sior",
            "acessando tela de extinção",
            "sessão requests validada",
            "iniciando extinção",
            "execução finalizada",
            "lote ",
            "não localizado",
            "lista temporária",
            "sessão expirada",
            "falha",
        )
        return any(termo in normalizado for termo in termos)

    def adicionar_log(mensagem: str):
        try:
            mensagem = str(mensagem or "").strip()
            if not mensagem or not _mensagem_relevante(mensagem):
                return
            with lock_eventos:
                horario = datetime.now().strftime("%H:%M:%S")
                eventos_relevantes.append(f"[{horario}] {mensagem}")
                log_execucao.value = "\n".join(eventos_relevantes)
        except Exception:
            pass

    def resetar_progresso(ocultar: bool = True):
        with lock_progresso:
            estado_progresso.clear()
            painel_progresso.visible = not ocultar
            barra.value = 0
            txt_percentual.value = "0,0%"
            txt_percentual.color = ft.Colors.BLUE_700
            txt_status.value = "Aguardando o início da extinção."
            txt_status.color = ft.Colors.BLUE_700
            txt_processados.value = "0 / 0"
            txt_restantes.value = "0"
            txt_velocidade.value = "Calculando..."
            txt_previsao.value = "Calculando..."
            txt_eta.value = "Calculando..."
            txt_tempo.value = "00:00:00"
            txt_resultado.value = "Sucessos: 0 • Erros: 0 • Autos extintos: 0 • Lotes: 0 / 0"

    def atualizar_progresso(dados: Dict[str, Any]):
        try:
            with lock_progresso:
                estado_progresso.update(dados or {})
                atual = estado_progresso
                total = int(atual.get("total") or 0)
                processados = int(atual.get("processados") or 0)
                restantes = int(atual.get("restantes") if atual.get("restantes") is not None else max(0, total - processados))
                percentual = max(0.0, min(100.0, float(atual.get("percentual") or 0.0)))
                fase = str(atual.get("fase") or "processando")
                mensagem = str(atual.get("mensagem") or "Extinção em execução.")

                painel_progresso.visible = True
                barra.value = percentual / 100.0
                txt_percentual.value = f"{percentual:.1f}%".replace(".", ",")
                txt_processados.value = f"{fmt_numero(processados)} / {fmt_numero(total)}"
                txt_restantes.value = fmt_numero(restantes)

                velocidade = atual.get("velocidade_autos_min")
                txt_velocidade.value = (
                    "Calculando..."
                    if velocidade is None
                    else f"{float(velocidade):.1f} autos/min".replace(".", ",")
                )
                txt_previsao.value = atual.get("previsao_termino") or "Calculando..."
                txt_eta.value = fmt_duracao(atual.get("eta_segundos"))
                txt_tempo.value = fmt_duracao(atual.get("tempo_decorrido_segundos"))

                sucessos = int(atual.get("sucessos") or 0)
                erros = int(atual.get("erros") or 0)
                extintos = int(atual.get("autos_extintos") or 0)
                lotes_proc = int(atual.get("lotes_processados") or 0)
                lotes_total = int(atual.get("lotes_total") or 0)
                txt_resultado.value = (
                    f"Sucessos: {fmt_numero(sucessos)} • Erros: {fmt_numero(erros)} • "
                    f"Autos extintos: {fmt_numero(extintos)} • "
                    f"Lotes: {fmt_numero(lotes_proc)} / {fmt_numero(lotes_total)}"
                )

                if fase == "concluido":
                    txt_status.value = "✅ " + mensagem
                    txt_status.color = ft.Colors.GREEN_700
                    txt_percentual.color = ft.Colors.GREEN_700
                    barra.value = 1
                elif fase == "erro":
                    txt_status.value = "❌ " + mensagem
                    txt_status.color = ft.Colors.RED_700
                    txt_percentual.color = ft.Colors.RED_700
                elif fase in ("preparando", "iniciando"):
                    txt_status.value = "🔐 " + mensagem
                    txt_status.color = ft.Colors.BLUE_700
                    txt_percentual.color = ft.Colors.BLUE_700
                else:
                    txt_status.value = "🧾 " + mensagem
                    txt_status.color = ft.Colors.BLUE_700
                    txt_percentual.color = ft.Colors.BLUE_700

                page.update()
        except Exception:
            pass

    def registrar_arquivo(label: str, caminho: str):
        arquivos_gerados.controls.append(
            ft.Text(f"✅ {label}: {caminho}", size=DEFAULT_FONT_SIZE, selectable=True)
        )
        arquivos_gerados.visible = True

    def atualizar_preview():
        tabela_preview.rows.clear()
        df = estado["df_molde"]
        for _, row in df.head(8).iterrows():
            descricao = str(row.get("Descricao", ""))
            if len(descricao) > 150:
                descricao = descricao[:147] + "..."
            tabela_preview.rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(row.get("Auto", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.get("Motivo", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.get("CodigoMotivo", "")), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(descricao, size=DEFAULT_FONT_SIZE)),
                    ]
                )
            )

        resumo = resumo_execucao_df(df)
        resumo_planilha.value = (
            f"📄 Planilha carregada: {resumo['total_autos']} auto(s) | "
            f"{resumo['total_grupos']} combinação(ões) Motivo/Descrição | "
            f"{resumo['total_lotes']} lote(s) de até {LIMITE_AUTOS_POR_LOTE}."
        )
        resumo_planilha.visible = True
        tabela_preview.visible = len(df) > 0
        container_preview.visible = len(df) > 0
        btn_executar.disabled = len(df) == 0
        page.update()

    def limpar_logs(e=None):
        with lock_eventos:
            eventos_relevantes.clear()
            log_execucao.value = ""
        resetar_progresso(ocultar=True)
        arquivos_gerados.controls.clear()
        arquivos_gerados.visible = False
        btn_exportar_logs.visible = False
        estado["df_logs"] = pd.DataFrame(columns=COLUNAS_LOG)
        estado["df_lotes"] = pd.DataFrame(columns=COLUNAS_LOTE)
        estado["caminho_saida"] = None
        estado["pasta_saida"] = None
        page.update()

    # ======================================================
    # PLANILHA
    # ======================================================
    def baixar_molde(e=None):
        try:
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            caminho = os.path.join(
                pasta_base_saida,
                f"molde_sior_extincao_cobranca_{ts}.xlsx",
            )
            gerar_planilha_molde(caminho)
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
            df = ler_planilha_molde(caminho)
            estado["arquivo_molde"] = caminho
            estado["df_molde"] = df
            txt_arquivo.value = f"📄 Planilha selecionada: {caminho}"
            atualizar_preview()
            resumo = resumo_execucao_df(df)
            mostrar_alerta(
                ft,
                page,
                "Planilha validada",
                (
                    f"✅ {resumo['total_autos']} auto(s) validado(s).\n"
                    f"{resumo['total_grupos']} combinação(ões) Motivo/Descrição.\n"
                    f"{resumo['total_lotes']} lote(s) serão processados."
                ),
                tipo="success",
            )
        except Exception as ex:
            estado["arquivo_molde"] = None
            estado["df_molde"] = pd.DataFrame(
                columns=[
                    "OrdemOriginal",
                    "LinhaExcel",
                    "Auto",
                    "Motivo",
                    "CodigoMotivo",
                    "Descricao",
                ]
            )
            txt_arquivo.value = "Nenhuma planilha válida selecionada."
            btn_executar.disabled = True
            container_preview.visible = False
            resumo_planilha.visible = False
            mostrar_alerta(ft, page, "Erro na planilha", str(ex), tipo="error")
        finally:
            page.update()

    def abrir_logs(e=None):
        caminho = estado.get("caminho_saida")
        try:
            if not caminho or not os.path.exists(caminho):
                raise FileNotFoundError("Arquivo XLSX de logs não encontrado.")
            os.startfile(os.path.normpath(caminho))
        except Exception as ex:
            mostrar_alerta(ft, page, "Abrir logs", str(ex), tipo="warning")

    # ======================================================
    # CONFIRMAÇÃO
    # ======================================================
    def abrir_confirmacao(e=None):
        try:
            df = estado.get("df_molde")
            if df is None or df.empty:
                raise ValueError("Selecione uma planilha válida antes de executar.")

            # Relê o arquivo no momento da execução para usar exatamente os dados
            # atualmente salvos na planilha e repetir todas as validações.
            caminho_planilha = estado.get("arquivo_molde")
            if caminho_planilha:
                df = ler_planilha_molde(caminho_planilha)
                estado["df_molde"] = df
                atualizar_preview()

            resumo = resumo_execucao_df(df)
            linhas_motivo = []
            for _, row in resumo["por_motivo"].iterrows():
                linhas_motivo.append(
                    f"• {row['Motivo']} (código {row['CodigoMotivo']}): "
                    f"{int(row['Autos'])} auto(s), {int(row['Descricoes'])} descrição(ões)"
                )
            texto_motivos = "\n".join(linhas_motivo)

            def cancelar(ev=None):
                fechar_dialogo(dialogo_confirmacao)

            def confirmar(ev=None):
                fechar_dialogo(dialogo_confirmacao)
                btn_executar.disabled = True
                btn_executar.text = "Preparando..."
                page.update()
                executar_extincao_confirmada(df.copy())

            dialogo_confirmacao.title = ft.Text("Confirmar Extinção de Cobrança")
            dialogo_confirmacao.content = ft.Container(
                content=ft.Column(
                    controls=[
                        ft.Text(
                            "Confirme cuidadosamente antes de registrar a extinção no SIOR.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Text(
                            (
                                f"Autos: {resumo['total_autos']}\n"
                                f"Combinações Motivo/Descrição: {resumo['total_grupos']}\n"
                                f"Lotes de até {LIMITE_AUTOS_POR_LOTE}: {resumo['total_lotes']}"
                            ),
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                            selectable=True,
                        ),
                        ft.Divider(),
                        ft.Text(texto_motivos, size=DEFAULT_FONT_SIZE, selectable=True),
                        ft.Divider(),
                        ft.Text(
                            "A operação altera a cobrança no SIOR. Cada lote receberá exatamente um "
                            "Motivo e uma Descrição. Autos não localizados serão registrados como erro "
                            "e não serão enviados ao Create.",
                            size=DEFAULT_FONT_SIZE,
                            color=ft.Colors.RED_700,
                            weight="bold",
                            selectable=True,
                        ),
                        ft.Text(
                            "Por segurança, a execução será bloqueada se a sessão já tiver autos na "
                            "lista temporária de Extinção de Cobrança.",
                            size=DEFAULT_FONT_SIZE,
                            color=ft.Colors.AMBER_800,
                            selectable=True,
                        ),
                    ],
                    tight=True,
                    spacing=8,
                    scroll=ft.ScrollMode.AUTO,
                ),
                width=620,
                height=430,
            )
            dialogo_confirmacao.actions = [
                ft.TextButton("Cancelar", on_click=cancelar),
                ft.ElevatedButton(
                    "Confirmar e extinguir",
                    icon=ft.Icons.CHECK,
                    bgcolor="green",
                    color="white",
                    on_click=confirmar,
                ),
            ]
            abrir_dialogo(dialogo_confirmacao)
        except Exception as ex:
            mostrar_alerta(ft, page, "Validação", str(ex), tipo="error")
            page.update()

    # ======================================================
    # EXECUÇÃO
    # ======================================================
    def exportar_xlsx_logs_em_erro():
        try:
            pasta_saida = estado.get("pasta_saida")
            if not pasta_saida:
                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Extincao_Cobranca_SIOR_ERRO_{ts}",
                )
                os.makedirs(pasta_saida, exist_ok=True)
                estado["pasta_saida"] = pasta_saida

            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            caminho = os.path.join(
                pasta_saida,
                f"logs_extincao_cobranca_sior_erro_{ts}.xlsx",
            )
            exportar_logs_excel(
                caminho,
                estado.get("df_molde", pd.DataFrame()),
                estado.get("df_logs", pd.DataFrame(columns=COLUNAS_LOG)),
                estado.get("df_lotes", pd.DataFrame(columns=COLUNAS_LOTE)),
            )
            estado["caminho_saida"] = caminho
            registrar_arquivo("XLSX de logs da execução com erro", caminho)
            btn_exportar_logs.visible = True
        except Exception as ex:
            adicionar_log(f"❌ Falha ao exportar XLSX de erro: {ex}")

    def executar_extincao_confirmada(df_molde: pd.DataFrame):
        btn_executar.disabled = True
        btn_executar.text = "Executando..."
        btn_selecionar.disabled = True
        btn_baixar_molde.disabled = True

        with lock_eventos:
            eventos_relevantes.clear()
            log_execucao.value = ""

        arquivos_gerados.controls.clear()
        arquivos_gerados.visible = False
        btn_exportar_logs.visible = False
        estado["df_logs"] = pd.DataFrame(columns=COLUNAS_LOG)
        estado["df_lotes"] = pd.DataFrame(columns=COLUNAS_LOTE)
        estado["caminho_saida"] = None
        estado["pasta_saida"] = None

        resumo = resumo_execucao_df(df_molde)
        resetar_progresso(ocultar=False)
        atualizar_progresso(
            {
                "fase": "preparando",
                "mensagem": "Preparando a sessão e os lotes para extinção.",
                "processados": 0,
                "total": resumo["total_autos"],
                "restantes": resumo["total_autos"],
                "percentual": 0.0,
                "tempo_decorrido_segundos": 0.0,
                "velocidade_autos_min": None,
                "eta_segundos": None,
                "previsao_termino": None,
                "sucessos": 0,
                "erros": 0,
                "autos_extintos": 0,
                "lotes_processados": 0,
                "lotes_total": resumo["total_lotes"],
            }
        )

        def task():
            navegador = None
            try:
                bloquear()
                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Extincao_Cobranca_SIOR_{ts}",
                )
                os.makedirs(pasta_saida, exist_ok=True)
                estado["pasta_saida"] = pasta_saida

                adicionar_log("🔐 Iniciando sessão SIOR...")
                atualizar_progresso(
                    {"fase": "preparando", "mensagem": "Iniciando e validando a sessão do SIOR."}
                )
                navegador, session = iniciar_sessao_sior(log=adicionar_log)
                if navegador is None or session is None:
                    raise RuntimeError("Não foi possível iniciar a sessão SIOR.")

                adicionar_log("🌐 Acessando tela de Extinção de Cobrança SIOR...")
                atualizar_progresso(
                    {"fase": "preparando", "mensagem": "Acessando a tela de Extinção de Cobrança."}
                )
                sucesso_tela = safe_get(
                    navegador=navegador,
                    url=URL_TELA_EXTINCAO,
                    elemento_validacao=(By.TAG_NAME, "body"),
                    tentativas=3,
                    timeout_get=20,
                    timeout_elemento=10,
                    tempo_estabilizacao=1,
                )
                if not sucesso_tela:
                    raise RuntimeError("Não foi possível acessar a tela de Extinção de Cobrança do SIOR.")

                total_cookies = sincronizar_cookies_navegador_para_session(navegador, session)
                preparar_headers_extincao(session)
                inicializar_tela_extincao(session, log=adicionar_log, renovar_guid=True)
                adicionar_log("✅ Tela acessada e sessão requests validada.")
                adicionar_log(
                    f"🚀 Iniciando extinção: {resumo['total_autos']} auto(s) em "
                    f"{resumo['total_lotes']} lote(s)."
                )
                atualizar_progresso(
                    {
                        "fase": "iniciando",
                        "mensagem": (
                            f"Sessão validada com {total_cookies} cookie(s). "
                            f"Iniciando {resumo['total_lotes']} lote(s)."
                        ),
                    }
                )

                resultado = executar_extincoes_cobranca(
                    session=session,
                    df_molde=df_molde,
                    log=adicionar_log,
                    progresso=atualizar_progresso,
                    limite_lote=LIMITE_AUTOS_POR_LOTE,
                    pausa_entre_lotes=0.5,
                    abortar_em_lista_temporaria_preexistente=False,
                )
                df_logs = resultado.get("logs", pd.DataFrame(columns=COLUNAS_LOG))
                df_lotes = resultado.get("lotes", pd.DataFrame(columns=COLUNAS_LOTE))
                estado["df_logs"] = df_logs
                estado["df_lotes"] = df_lotes

                caminho_logs = os.path.join(
                    pasta_saida,
                    f"logs_extincao_cobranca_sior_{ts}.xlsx",
                )
                exportar_logs_excel(caminho_logs, df_molde, df_logs, df_lotes)
                estado["caminho_saida"] = caminho_logs
                registrar_arquivo("XLSX de logs", caminho_logs)
                btn_exportar_logs.visible = True

                total_sucesso = int((df_logs["Status"] == "SUCESSO").sum()) if not df_logs.empty else 0
                total_erro = int((df_logs["Status"] != "SUCESSO").sum()) if not df_logs.empty else 0
                total_extintos = total_sucesso
                mensagem_final = (
                    f"Execução finalizada com {total_sucesso} sucesso(s), "
                    f"{total_erro} erro(s) e {total_extintos} auto(s) extinto(s)."
                )
                adicionar_log(f"🎉 {mensagem_final}")
                atualizar_progresso(
                    {
                        "fase": "concluido",
                        "mensagem": mensagem_final,
                        "processados": len(df_logs),
                        "total": resumo["total_autos"],
                        "restantes": max(0, resumo["total_autos"] - len(df_logs)),
                        "percentual": 100.0,
                        "eta_segundos": 0.0,
                        "previsao_termino": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
                        "sucessos": total_sucesso,
                        "erros": total_erro,
                        "autos_extintos": total_extintos,
                        "lotes_processados": len(df_lotes),
                        "lotes_total": resumo["total_lotes"],
                    }
                )

                mostrar_alerta(
                    ft,
                    page,
                    "Extinção finalizada",
                    (
                        f"✅ Execução concluída.\n"
                        f"Autos extintos: {total_extintos}\n"
                        f"Erros/não processados: {total_erro}\n"
                        f"Lotes registrados: {len(df_lotes)}\n\n"
                        f"Logs em:\n{caminho_logs}"
                    ),
                    tipo="success" if total_erro == 0 else "warning",
                )
                try:
                    abrir_pasta_exportacao(caminho_logs)
                except Exception:
                    pass

            except Exception as ex:
                adicionar_log(f"❌ Erro durante execução: {ex}")
                atualizar_progresso({"fase": "erro", "mensagem": str(ex)})
                try:
                    traceback.print_exc()
                except Exception:
                    pass
                exportar_xlsx_logs_em_erro()
                mostrar_alerta(
                    ft,
                    page,
                    "Erro na extinção",
                    f"{ex}\n\nOs logs da falha foram exportados em XLSX, quando possível.",
                    tipo="error",
                )
            finally:
                try:
                    if navegador:
                        encerrar_navegador_sior(navegador, log=adicionar_log)
                except Exception:
                    pass
                btn_executar.disabled = estado["df_molde"].empty
                btn_executar.text = "Iniciar Extinção"
                btn_selecionar.disabled = False
                btn_baixar_molde.disabled = False
                desbloquear()
                page.update()

        threading.Thread(target=task, daemon=True).start()

    # ======================================================
    # EVENTS
    # ======================================================
    file_picker.on_result = on_file_picked
    btn_baixar_molde.on_click = baixar_molde
    btn_selecionar.on_click = selecionar_planilha
    btn_executar.on_click = abrir_confirmacao
    btn_exportar_logs.on_click = abrir_logs
    btn_limpar_logs.on_click = limpar_logs

    # ======================================================
    # RETURN
    # ======================================================
    return ft.Column(
        controls=[
            ft.Row(
                [
                    ft.Text(
                        "Admin > SIOR > Extinção de Cobrança",
                        size=10,
                        weight="bold",
                    )
                ],
                alignment="center",
            ),
            ft.Divider(),
            ft.Container(
                content=ft.Column(
                    controls=[
                        ft.Text(
                            "🧾 Extinção de Cobrança SIOR",
                            size=HEADING_FONT_SIZE,
                            weight="bold",
                        ),
                        ft.Text(
                            "Carregue uma planilha com as colunas Auto, Motivo e Descrição. "
                            "O Auto deve ter 10 caracteres no padrão letra + 9 dígitos. "
                            "O Motivo aceita somente Insubsistente (código 8) ou Outro (código 10), "
                            "e a Descrição deve estar preenchida em cada linha da planilha. "
                            "O processamento agrupa cada combinação Motivo/Descrição e envia lotes "
                            "de até 100 autos. Antes da execução, será exibida uma confirmação; "
                            "durante o processamento, o painel azul apresentará o andamento e a previsão.",
                            size=DEFAULT_FONT_SIZE,
                            selectable=True,
                        ),
                        ft.Row(
                            controls=[
                                btn_baixar_molde,
                                btn_selecionar,
                                btn_executar,
                                btn_exportar_logs,
                                btn_limpar_logs,
                            ],
                            vertical_alignment=ft.CrossAxisAlignment.END,
                            wrap=True,
                        ),
                        txt_arquivo,
                        txt_saida,
                        resumo_planilha,
                    ],
                    spacing=10,
                ),
                padding=15,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_600),
                bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
            ),
            container_preview,
            painel_progresso,
            ft.Container(
                content=ft.Column(
                    controls=[
                        ft.Text(
                            "📋 Eventos relevantes da execução",
                            size=DEFAULT_FONT_SIZE + 1,
                            weight="bold",
                        ),
                        ft.Text(
                            "A tela mantém somente os 8 eventos mais recentes. O detalhamento completo permanece no XLSX.",
                            size=max(10, DEFAULT_FONT_SIZE - 1),
                            color=ft.Colors.GREY_600,
                        ),
                        log_execucao,
                    ],
                    spacing=8,
                ),
                padding=10,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_600),
                bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
            ),
            arquivos_gerados,
        ],
        expand=True,
        spacing=10,
        scroll=ft.ScrollMode.AUTO,
    )
