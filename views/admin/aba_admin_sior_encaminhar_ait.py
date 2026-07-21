# ==========================================================
# ABA ADMIN - SIOR ENCAMINHAMENTO POR AIT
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
from selenium.webdriver.common.by import By

import config
from navegador.sior_selenium_execution import (
    encerrar_navegador_sior,
    iniciar_sessao_sior,
    safe_get,
    sincronizar_cookies_navegador_para_session,
)
from requests_data.requisicoes_sior_encaminhar_ait import (
    COLUNAS_DETALHE_AIT,
    COLUNAS_LOG_AIT,
    URL_TELA_ENCAMINHAMENTO,
    descricao_equipe_por_codigo,
    executar_encaminhamento_por_ait,
    inicializar_tela_encaminhar_devedores,
    nome_equipe_por_codigo,
    normalizar_ait,
    normalizar_devedor_numero,
    preparar_headers_encaminhar_devedores,
)
from requests_data.requisicoes_sior_encaminhar_devedores import (
    EQUIPE_COD_NOME,
    codigo_equipe_por_nome,
)
from utils.open_dir_downloads import abrir_pasta_exportacao
from utils.popups import mostrar_alerta


# ==========================================================
# PLANILHA / VALIDAÇÕES
# ==========================================================
def normalizar_nome_coluna(coluna: str) -> str:
    texto = unicodedata.normalize("NFKD", str(coluna or "").strip())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    texto = re.sub(r"[^A-Za-z0-9]+", "_", texto).strip("_")
    return texto.upper()


def _parse_equipe_cod(valor: Any, linha_excel: int) -> int:
    codigo = codigo_equipe_por_nome(valor)
    if not codigo:
        raise ValueError(
            f"Linha {linha_excel}: EquipeCod inválido. Use 1, 2, 3, 4 ou 5 "
            "ou o nome completo da equipe."
        )
    if codigo not in EQUIPE_COD_NOME:
        raise ValueError(
            f"Linha {linha_excel}: EquipeCod {codigo} não está mapeado. "
            "Correlação: 2=Equipe Cobrança 1; 1=Equipe Cobrança 2; "
            "3=Equipe Cobrança 3; 4=Equipe Cobrança 4; 5=Equipe Cobrança 5."
        )
    return int(codigo)


def validar_ait(valor: Any, linha_excel: int) -> str:
    ait = normalizar_ait(valor)
    if not re.fullmatch(r"[A-Z][0-9]{9}", ait):
        raise ValueError(
            f"Linha {linha_excel}: AIT inválido ({valor}). "
            "Use exatamente uma letra seguida de nove dígitos."
        )
    return ait


def ler_planilha_molde(caminho_arquivo: str) -> pd.DataFrame:
    if not caminho_arquivo or not os.path.exists(caminho_arquivo):
        raise FileNotFoundError("Selecione uma planilha válida para execução.")

    df_original = pd.read_excel(caminho_arquivo, dtype=str)
    if df_original.empty:
        raise ValueError("A planilha selecionada está vazia.")

    mapa = {normalizar_nome_coluna(c): c for c in df_original.columns}
    coluna_ait = mapa.get("AIT") or mapa.get("AUTO")
    ausentes = []
    if "DEVEDOR" not in mapa:
        ausentes.append("Devedor")
    if not coluna_ait:
        ausentes.append("AIT")
    if "EQUIPECOD" not in mapa:
        ausentes.append("EquipeCod")

    if ausentes:
        raise ValueError(
            "A planilha deve conter as colunas Devedor, AIT e EquipeCod. "
            "Ausentes: " + ", ".join(ausentes)
        )

    df = df_original[
        [mapa["DEVEDOR"], coluna_ait, mapa["EQUIPECOD"]]
    ].copy()
    df.columns = ["Devedor", "AIT", "EquipeCod"]
    df = df.fillna("")

    registros: List[Dict[str, Any]] = []
    erros: List[str] = []

    for idx, row in df.iterrows():
        linha_excel = idx + 2
        devedor = str(row.get("Devedor", "")).strip()
        ait_original = str(row.get("AIT", "")).strip()

        if not devedor and not ait_original:
            continue

        try:
            if not devedor:
                raise ValueError(f"Linha {linha_excel}: Devedor vazio.")

            devedor_numero = normalizar_devedor_numero(devedor)
            if len(devedor_numero) not in (11, 14):
                raise ValueError(
                    f"Linha {linha_excel}: Devedor deve ser CPF/CNPJ com 11 ou 14 dígitos. "
                    f"Valor: {devedor}"
                )

            ait = validar_ait(ait_original, linha_excel)
            equipe_cod = _parse_equipe_cod(row.get("EquipeCod"), linha_excel)

            registros.append(
                {
                    "OrdemOriginal": len(registros) + 1,
                    "LinhaExcel": linha_excel,
                    "Devedor": devedor,
                    "DevedorNumero": devedor_numero,
                    "AIT": ait,
                    "EquipeCod": equipe_cod,
                    "EquipeNome": nome_equipe_por_codigo(equipe_cod),
                    "EquipeDestino": descricao_equipe_por_codigo(equipe_cod),
                }
            )

        except Exception as ex:
            erros.append(str(ex))

    if not registros and not erros:
        raise ValueError("A planilha não possui linhas preenchidas.")

    df_validado = pd.DataFrame(registros)
    if not df_validado.empty:
        duplicados = sorted(
            df_validado.loc[
                df_validado["AIT"].duplicated(keep=False),
                "AIT",
            ].unique()
        )
        if duplicados:
            erros.append(
                "AITs duplicados não são permitidos: "
                + ", ".join(duplicados[:30])
            )

    if erros:
        raise ValueError(
            "Foram encontradas inconsistências na planilha:\n"
            + "\n".join(erros[:50])
        )

    return df_validado[
        [
            "OrdemOriginal",
            "LinhaExcel",
            "Devedor",
            "DevedorNumero",
            "AIT",
            "EquipeCod",
            "EquipeNome",
            "EquipeDestino",
        ]
    ].copy()


def gerar_planilha_molde(caminho_saida: str) -> None:
    df_molde = pd.DataFrame(
        [
            {
                "Devedor": "000.000.000-00",
                "AIT": "S000000001",
                "EquipeCod": 3,
            },
            {
                "Devedor": "00.000.000/0000-00",
                "AIT": "S000000002",
                "EquipeCod": 3,
            },
        ]
    )
    df_instrucoes = pd.DataFrame(
        {
            "Instruções": [
                "Devedor: informe CPF ou CNPJ, com ou sem pontuação.",
                "AIT: informe exatamente uma letra e nove dígitos.",
                "EquipeCod: 2=Equipe Cobrança 1; 1=Equipe Cobrança 2; 3, 4 e 5=Equipes Cobrança 3, 4 e 5.",
                "Cada AIT será localizado e encaminhado individualmente. Não repita o mesmo AIT.",
                "O sistema não encaminhará outros autos retornados para o mesmo devedor/equipe.",
            ]
        }
    )

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        df_molde.to_excel(writer, sheet_name="Molde", index=False)
        df_instrucoes.to_excel(writer, sheet_name="Instruções", index=False)

        ws = writer.sheets["Molde"]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        ws.column_dimensions["A"].width = 24
        ws.column_dimensions["B"].width = 18
        ws.column_dimensions["C"].width = 14
        for cell in ws[1]:
            cell.style = "Headline 3"

        ws_inst = writer.sheets["Instruções"]
        ws_inst.column_dimensions["A"].width = 120


def exportar_logs_excel(
    caminho_saida: str,
    df_molde: pd.DataFrame,
    df_logs: pd.DataFrame,
    df_detalhes: pd.DataFrame,
) -> None:
    if df_logs is None or df_logs.empty:
        df_logs = pd.DataFrame(columns=COLUNAS_LOG_AIT)
    if df_detalhes is None or df_detalhes.empty:
        df_detalhes = pd.DataFrame(columns=COLUNAS_DETALHE_AIT)

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        df_logs.to_excel(writer, sheet_name="Logs por AIT", index=False)
        df_detalhes.to_excel(writer, sheet_name="Autos retornados SIOR", index=False)
        df_molde.to_excel(writer, sheet_name="Molde Processado", index=False)

        if not df_logs.empty:
            resumo_status = (
                df_logs.groupby("Status", dropna=False)
                .size()
                .reset_index(name="Quantidade")
                .sort_values("Status")
            )
            resumo_equipe = (
                df_logs.groupby(
                    ["EquipeCod", "EquipeNome", "Status"],
                    dropna=False,
                )
                .agg(
                    AITs=("AIT", "count"),
                    Devedores=("DevedorNumero", "nunique"),
                )
                .reset_index()
                .sort_values(["EquipeCod", "Status"])
            )
        else:
            resumo_status = pd.DataFrame(columns=["Status", "Quantidade"])
            resumo_equipe = pd.DataFrame(
                columns=["EquipeCod", "EquipeNome", "Status", "AITs", "Devedores"]
            )

        resumo_status.to_excel(writer, sheet_name="Resumo", index=False)
        resumo_equipe.to_excel(writer, sheet_name="Resumo por Equipe", index=False)

        for sheet in writer.sheets.values():
            sheet.freeze_panes = "A2"
            if sheet.max_row >= 1 and sheet.max_column >= 1:
                sheet.auto_filter.ref = sheet.dimensions
            for column_cells in sheet.columns:
                max_length = 0
                column_letter = column_cells[0].column_letter
                for cell in column_cells:
                    max_length = max(max_length, len(str(cell.value or "")))
                sheet.column_dimensions[column_letter].width = min(
                    max(max_length + 2, 10),
                    70,
                )


# ==========================================================
# ABA
# ==========================================================
def aba_admin_sior_encaminhar_ait(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    alerta_dialogo = ft.AlertDialog(
        modal=True,
        title=ft.Text(""),
        content=ft.Text(""),
        actions=[],
        open=False,
    )
    dialogo_confirmacao = ft.AlertDialog(
        modal=True,
        title=ft.Text(""),
        content=ft.Text(""),
        actions=[],
        open=False,
    )
    page.dialog = alerta_dialogo

    pasta_base_saida = getattr(config, "PASTA_EXPORT_ADMIN", r"C:\Downloads")
    os.makedirs(pasta_base_saida, exist_ok=True)

    estado = {
        "arquivo_molde": None,
        "df_molde": pd.DataFrame(),
        "df_logs": pd.DataFrame(columns=COLUNAS_LOG_AIT),
        "df_detalhes": pd.DataFrame(columns=COLUNAS_DETALHE_AIT),
        "caminho_saida": None,
        "pasta_saida": None,
    }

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
    resumo_planilha = ft.Text(
        "",
        size=DEFAULT_FONT_SIZE,
        visible=False,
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
        "Iniciar Encaminhamento por AIT",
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
        "Limpar acompanhamento",
        icon=ft.Icons.CLEANING_SERVICES,
    )

    tabela_preview = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("Devedor", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("AIT", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Equipe destino", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("EquipeCod", size=DEFAULT_FONT_SIZE)),
        ],
        rows=[],
        visible=False,
        data_text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    container_preview = ft.Container(
        content=tabela_preview,
        height=220,
        padding=10,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_600),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
        visible=False,
    )

    txt_percentual = ft.Text(
        "0,0%",
        size=20,
        weight="bold",
        color=ft.Colors.BLUE_700,
    )
    barra = ft.ProgressBar(value=0, expand=True)
    txt_status = ft.Text(
        "Aguardando o início do encaminhamento.",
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
        "Sucessos: 0 • Erros: 0 • AITs encaminhados: 0",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_700,
        selectable=True,
    )
    txt_atual = ft.Text(
        "",
        size=max(10, DEFAULT_FONT_SIZE - 1),
        color=ft.Colors.GREY_700,
        selectable=True,
    )

    def criar_card(titulo, valor, icone):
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
            [
                ft.Row(
                    [
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.FACT_CHECK_OUTLINED, color=ft.Colors.BLUE_700),
                                ft.Text(
                                    "Acompanhamento do Encaminhamento por AIT",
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
                txt_resultado,
                txt_atual,
                ft.Row(
                    [
                        criar_card("Processados", txt_processados, ft.Icons.CHECKLIST),
                        criar_card("Restantes", txt_restantes, ft.Icons.PENDING_ACTIONS),
                        criar_card("Velocidade média", txt_velocidade, ft.Icons.SPEED),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    [
                        criar_card("Previsão de término", txt_previsao, ft.Icons.EVENT_AVAILABLE),
                        criar_card("Tempo restante", txt_eta, ft.Icons.HOURGLASS_BOTTOM),
                        criar_card("Tempo decorrido", txt_tempo, ft.Icons.TIMER_OUTLINED),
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
        multiline=True,
        read_only=True,
        min_lines=5,
        max_lines=5,
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    arquivos_gerados = ft.Column(controls=[], spacing=5, visible=False)

    file_picker = ft.FilePicker()
    page.overlay.append(file_picker)

    eventos_relevantes = deque(maxlen=8)
    lock_eventos = threading.RLock()
    lock_progresso = threading.RLock()
    estado_progresso: Dict[str, Any] = {}

    def fmt_numero(valor) -> str:
        try:
            return f"{int(valor):,}".replace(",", ".")
        except Exception:
            return "0"

    def fmt_duracao(segundos) -> str:
        if segundos is None:
            return "Calculando..."
        try:
            total = max(0, int(float(segundos)))
        except Exception:
            return "Calculando..."
        horas, resto = divmod(total, 3600)
        minutos, segundos_restantes = divmod(resto, 60)
        return f"{horas:02d}:{minutos:02d}:{segundos_restantes:02d}"

    def mensagem_relevante(mensagem: str) -> bool:
        texto = str(mensagem or "").strip()
        normalizado = texto.casefold()
        if texto.startswith(("❌", "⚠", "🚧", "🎉", "🔐", "🚀")):
            return True
        return any(
            termo in normalizado
            for termo in (
                "sessão sior",
                "tela de encaminhamento",
                "finaliz",
                "erro",
                "falha",
                "não localizado",
            )
        )

    def adicionar_log(mensagem: str):
        try:
            if not mensagem_relevante(mensagem):
                return
            horario = datetime.now().strftime("%H:%M:%S")
            with lock_eventos:
                eventos_relevantes.append(f"[{horario}] {mensagem}")
                log_execucao.value = "\n".join(eventos_relevantes)
            page.update()
        except Exception:
            pass

    def registrar_arquivo(label: str, caminho: str):
        arquivos_gerados.controls.append(
            ft.Text(
                f"✅ {label}: {caminho}",
                size=DEFAULT_FONT_SIZE,
                selectable=True,
            )
        )
        arquivos_gerados.visible = True

    def resetar_progresso(ocultar: bool = True):
        with lock_progresso:
            estado_progresso.clear()
            painel_progresso.visible = not ocultar
            barra.value = 0
            txt_percentual.value = "0,0%"
            txt_percentual.color = ft.Colors.BLUE_700
            txt_status.value = "Aguardando o início do encaminhamento."
            txt_status.color = ft.Colors.BLUE_700
            txt_processados.value = "0 / 0"
            txt_restantes.value = "0"
            txt_velocidade.value = "Calculando..."
            txt_previsao.value = "Calculando..."
            txt_eta.value = "Calculando..."
            txt_tempo.value = "00:00:00"
            txt_resultado.value = "Sucessos: 0 • Erros: 0 • AITs encaminhados: 0"
            txt_atual.value = ""

    def atualizar_progresso(dados: dict):
        try:
            with lock_progresso:
                estado_progresso.update(dados or {})
                estado_atual = estado_progresso
                total = int(estado_atual.get("total") or 0)
                processados = int(estado_atual.get("processados") or 0)
                restantes = int(
                    estado_atual.get("restantes")
                    if estado_atual.get("restantes") is not None
                    else max(0, total - processados)
                )
                percentual = max(
                    0.0,
                    min(100.0, float(estado_atual.get("percentual") or 0.0)),
                )
                fase = str(estado_atual.get("fase") or "processando")
                mensagem = str(
                    estado_atual.get("mensagem") or "Encaminhamento em execução."
                )

                painel_progresso.visible = True
                barra.value = percentual / 100.0
                txt_percentual.value = f"{percentual:.1f}%".replace(".", ",")
                txt_processados.value = f"{fmt_numero(processados)} / {fmt_numero(total)}"
                txt_restantes.value = fmt_numero(restantes)
                txt_tempo.value = fmt_duracao(
                    estado_atual.get("tempo_decorrido_segundos")
                )
                txt_eta.value = fmt_duracao(estado_atual.get("eta_segundos"))
                txt_previsao.value = str(
                    estado_atual.get("previsao_termino") or "Calculando..."
                )

                velocidade = estado_atual.get("velocidade_itens_min")
                txt_velocidade.value = (
                    f"{float(velocidade):.2f} AIT/min".replace(".", ",")
                    if velocidade is not None
                    else "Calculando..."
                )

                sucessos = int(estado_atual.get("sucessos") or 0)
                erros = int(estado_atual.get("erros") or 0)
                encaminhados = int(estado_atual.get("autos_encaminhados") or 0)
                txt_resultado.value = (
                    f"Sucessos: {fmt_numero(sucessos)} • "
                    f"Erros: {fmt_numero(erros)} • "
                    f"AITs encaminhados: {fmt_numero(encaminhados)}"
                )
                txt_status.value = mensagem
                txt_atual.value = (
                    f"AIT atual: {estado_atual.get('ait_atual') or '-'} • "
                    f"Devedor: {estado_atual.get('devedor_atual') or '-'} • "
                    f"Destino: {estado_atual.get('equipe_destino') or '-'}"
                )

                if fase == "erro":
                    txt_status.color = ft.Colors.RED_700
                    txt_percentual.color = ft.Colors.RED_700
                elif fase == "concluido":
                    txt_status.color = ft.Colors.GREEN_700
                    txt_percentual.color = ft.Colors.GREEN_700
                else:
                    txt_status.color = ft.Colors.BLUE_700
                    txt_percentual.color = ft.Colors.BLUE_700

            page.update()
        except Exception:
            pass

    def resumo_execucao_df(df: pd.DataFrame) -> dict:
        if df is None or df.empty:
            return {
                "total_aits": 0,
                "total_devedores": 0,
                "total_grupos": 0,
                "equipes": pd.DataFrame(),
            }

        resumo_equipes = (
            df.groupby(["EquipeCod", "EquipeNome", "EquipeDestino"], dropna=False)
            .agg(
                AITs=("AIT", "count"),
                Devedores=("DevedorNumero", "nunique"),
            )
            .reset_index()
            .sort_values("EquipeCod")
        )
        return {
            "total_aits": len(df),
            "total_devedores": int(df["DevedorNumero"].nunique()),
            "total_grupos": int(
                df[["DevedorNumero", "EquipeCod"]].drop_duplicates().shape[0]
            ),
            "equipes": resumo_equipes,
        }

    def atualizar_preview():
        tabela_preview.rows.clear()
        df = estado["df_molde"]
        for _, row in df.head(8).iterrows():
            tabela_preview.rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(row["Devedor"]), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row["AIT"]), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row["EquipeNome"]), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row["EquipeCod"]), size=DEFAULT_FONT_SIZE)),
                    ]
                )
            )

        resumo = resumo_execucao_df(df)
        resumo_planilha.value = (
            f"📄 Planilha carregada: {resumo['total_aits']} AIT(s) • "
            f"{resumo['total_devedores']} devedor(es) • "
            f"{resumo['total_grupos']} combinação(ões) Devedor/Equipe."
        )
        resumo_planilha.visible = not df.empty
        tabela_preview.visible = not df.empty
        container_preview.visible = not df.empty
        btn_executar.disabled = df.empty
        page.update()

    def limpar_logs(e=None):
        with lock_eventos:
            eventos_relevantes.clear()
            log_execucao.value = ""
        resetar_progresso(ocultar=True)
        arquivos_gerados.controls.clear()
        arquivos_gerados.visible = False
        btn_exportar_logs.visible = False
        estado["df_logs"] = pd.DataFrame(columns=COLUNAS_LOG_AIT)
        estado["df_detalhes"] = pd.DataFrame(columns=COLUNAS_DETALHE_AIT)
        estado["caminho_saida"] = None
        estado["pasta_saida"] = None
        page.update()

    def baixar_molde(e):
        try:
            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            caminho = os.path.join(
                pasta_base_saida,
                f"molde_encaminhamento_sior_por_ait_{ts}.xlsx",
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

    def selecionar_planilha(e):
        file_picker.pick_files(
            allow_multiple=False,
            allowed_extensions=["xlsx", "xls"],
        )

    def on_file_picked(e):
        try:
            if not e.files:
                return
            caminho = e.files[0].path
            estado["arquivo_molde"] = caminho
            txt_arquivo.value = f"📄 Planilha selecionada: {caminho}"
            estado["df_molde"] = ler_planilha_molde(caminho)
            atualizar_preview()

            resumo = resumo_execucao_df(estado["df_molde"])
            mostrar_alerta(
                ft,
                page,
                "Planilha carregada",
                (
                    f"✅ {resumo['total_aits']} AIT(s) carregado(s).\n"
                    f"Devedores: {resumo['total_devedores']}\n"
                    f"Combinações Devedor/Equipe: {resumo['total_grupos']}"
                ),
                tipo="success",
            )
        except Exception as ex:
            estado["df_molde"] = pd.DataFrame()
            btn_executar.disabled = True
            container_preview.visible = False
            resumo_planilha.visible = False
            mostrar_alerta(ft, page, "Validação da planilha", str(ex), tipo="error")
        finally:
            page.update()

    def abrir_logs(e=None):
        caminho = estado.get("caminho_saida")
        if caminho and os.path.exists(caminho):
            abrir_pasta_exportacao(caminho)
        else:
            mostrar_alerta(
                ft,
                page,
                "Arquivo não encontrado",
                "O XLSX de logs ainda não foi gerado.",
                tipo="warning",
            )
            page.update()

    def abrir_confirmacao(e):
        try:
            df_molde = estado["df_molde"].copy()
            if df_molde.empty:
                raise ValueError("Selecione e valide uma planilha antes de iniciar.")

            if estado.get("arquivo_molde"):
                df_molde = ler_planilha_molde(estado["arquivo_molde"])
                estado["df_molde"] = df_molde
                atualizar_preview()

            resumo = resumo_execucao_df(df_molde)
            linhas_equipes = [
                f"{row['EquipeDestino']}: {int(row['AITs'])} AIT(s), "
                f"{int(row['Devedores'])} devedor(es)."
                for _, row in resumo["equipes"].iterrows()
            ]

            def cancelar(ev=None):
                dialogo_confirmacao.open = False
                page.update()

            def confirmar(ev=None):
                dialogo_confirmacao.open = False
                page.update()
                executar_confirmado(df_molde)

            dialogo_confirmacao.title = ft.Text(
                "Confirmar Encaminhamento SIOR por AIT"
            )
            dialogo_confirmacao.content = ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "Confirme a execução. Cada POST conterá somente um AIT.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Text(
                            (
                                f"AITs: {resumo['total_aits']}\n"
                                f"Devedores: {resumo['total_devedores']}\n"
                                f"Combinações Devedor/Equipe: {resumo['total_grupos']}"
                            ),
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                            selectable=True,
                        ),
                        ft.Divider(),
                        ft.Text(
                            "\n".join(linhas_equipes),
                            size=DEFAULT_FONT_SIZE,
                            selectable=True,
                        ),
                        ft.Divider(),
                        ft.Text(
                            "Segurança: os demais autos retornados pelo SIOR serão apenas registrados "
                            "no XLSX. Somente o AIT da linha da planilha será enviado no POST.",
                            size=DEFAULT_FONT_SIZE,
                            color=ft.Colors.AMBER_800,
                            selectable=True,
                        ),
                    ],
                    tight=True,
                    spacing=8,
                    scroll=ft.ScrollMode.AUTO,
                ),
                width=580,
                height=350,
            )
            dialogo_confirmacao.actions = [
                ft.TextButton("Cancelar", on_click=cancelar),
                ft.ElevatedButton(
                    "Confirmar e encaminhar",
                    icon=ft.Icons.CHECK,
                    bgcolor="green",
                    color="white",
                    on_click=confirmar,
                ),
            ]
            page.dialog = dialogo_confirmacao
            dialogo_confirmacao.open = True
            page.update()

        except Exception as ex:
            mostrar_alerta(ft, page, "Validação", str(ex), tipo="error")
            page.update()

    def exportar_xlsx_erro():
        try:
            pasta_saida = estado.get("pasta_saida")
            if not pasta_saida:
                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Encaminhamento_SIOR_por_AIT_ERRO_{ts}",
                )
                os.makedirs(pasta_saida, exist_ok=True)
                estado["pasta_saida"] = pasta_saida

            ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            caminho = os.path.join(
                pasta_saida,
                f"logs_encaminhamento_sior_por_ait_erro_{ts}.xlsx",
            )
            exportar_logs_excel(
                caminho,
                estado.get("df_molde", pd.DataFrame()),
                estado.get("df_logs", pd.DataFrame(columns=COLUNAS_LOG_AIT)),
                estado.get("df_detalhes", pd.DataFrame(columns=COLUNAS_DETALHE_AIT)),
            )
            estado["caminho_saida"] = caminho
            registrar_arquivo("XLSX de logs da execução com erro", caminho)
            btn_exportar_logs.visible = True
        except Exception as ex:
            adicionar_log(f"❌ Falha ao exportar XLSX de erro: {ex}")

    def executar_confirmado(df_molde: pd.DataFrame):
        btn_executar.disabled = True
        btn_executar.text = "Executando..."
        btn_selecionar.disabled = True
        btn_baixar_molde.disabled = True

        with lock_eventos:
            eventos_relevantes.clear()
            log_execucao.value = ""
        resetar_progresso(ocultar=False)
        arquivos_gerados.controls.clear()
        arquivos_gerados.visible = False
        btn_exportar_logs.visible = False
        estado["df_logs"] = pd.DataFrame(columns=COLUNAS_LOG_AIT)
        estado["df_detalhes"] = pd.DataFrame(columns=COLUNAS_DETALHE_AIT)
        estado["caminho_saida"] = None
        estado["pasta_saida"] = None
        page.update()

        def task():
            navegador = None
            try:
                bloquear()
                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Encaminhamento_SIOR_por_AIT_{ts}",
                )
                os.makedirs(pasta_saida, exist_ok=True)
                estado["pasta_saida"] = pasta_saida

                adicionar_log("🔐 Iniciando sessão SIOR...")
                navegador, session = iniciar_sessao_sior(log=adicionar_log)
                if navegador is None or session is None:
                    raise RuntimeError("Não foi possível iniciar a sessão SIOR.")

                adicionar_log("🌐 Acessando tela de Encaminhamento SIOR...")
                sucesso_tela = safe_get(
                    navegador=navegador,
                    url=f"{URL_TELA_ENCAMINHAMENTO}?Bind=true",
                    elemento_validacao=(By.TAG_NAME, "body"),
                    tentativas=3,
                    timeout_get=20,
                    timeout_elemento=10,
                    tempo_estabilizacao=1,
                )
                if not sucesso_tela:
                    raise RuntimeError(
                        "Não foi possível acessar a tela de Encaminhamento do SIOR."
                    )

                total_cookies = sincronizar_cookies_navegador_para_session(
                    navegador,
                    session,
                )
                preparar_headers_encaminhar_devedores(session)
                inicializar_tela_encaminhar_devedores(
                    session=session,
                    log=adicionar_log,
                    renovar_guid=True,
                )
                adicionar_log(
                    f"✅ Sessão requests validada com {total_cookies} cookie(s)."
                )

                resumo = resumo_execucao_df(df_molde)
                adicionar_log(
                    f"🚀 Iniciando encaminhamento individual de {resumo['total_aits']} AIT(s)."
                )

                resultado = executar_encaminhamento_por_ait(
                    session=session,
                    df_molde=df_molde,
                    log=adicionar_log,
                    progresso=atualizar_progresso,
                    pausa_entre_aits=0.35,
                )
                df_logs = resultado.get(
                    "logs",
                    pd.DataFrame(columns=COLUNAS_LOG_AIT),
                )
                df_detalhes = resultado.get(
                    "detalhes",
                    pd.DataFrame(columns=COLUNAS_DETALHE_AIT),
                )
                estado["df_logs"] = df_logs
                estado["df_detalhes"] = df_detalhes

                caminho_logs = os.path.join(
                    pasta_saida,
                    f"logs_encaminhamento_sior_por_ait_{ts}.xlsx",
                )
                exportar_logs_excel(
                    caminho_logs,
                    df_molde,
                    df_logs,
                    df_detalhes,
                )
                estado["caminho_saida"] = caminho_logs
                registrar_arquivo("XLSX de logs", caminho_logs)
                btn_exportar_logs.visible = True

                total_sucesso = (
                    int((df_logs["Status"] == "SUCESSO").sum())
                    if not df_logs.empty
                    else 0
                )
                total_erro = len(df_logs) - total_sucesso
                mensagem_final = (
                    f"Execução finalizada com {total_sucesso} AIT(s) encaminhado(s) "
                    f"e {total_erro} falha(s)."
                )
                adicionar_log(f"🎉 {mensagem_final}")
                atualizar_progresso(
                    {
                        "fase": "concluido",
                        "mensagem": mensagem_final,
                        "processados": len(df_molde),
                        "total": len(df_molde),
                        "restantes": 0,
                        "percentual": 100.0,
                        "eta_segundos": 0.0,
                        "previsao_termino": datetime.now().strftime(
                            "%d/%m/%Y %H:%M:%S"
                        ),
                        "sucessos": total_sucesso,
                        "erros": total_erro,
                        "autos_encaminhados": total_sucesso,
                    }
                )

                mostrar_alerta(
                    ft,
                    page,
                    "Encaminhamento por AIT finalizado",
                    (
                        f"✅ AITs encaminhados: {total_sucesso}\n"
                        f"Falhas: {total_erro}\n\n"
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
                exportar_xlsx_erro()
                mostrar_alerta(
                    ft,
                    page,
                    "Erro no encaminhamento por AIT",
                    f"{ex}\n\nOs logs foram exportados quando possível.",
                    tipo="error",
                )

            finally:
                try:
                    if navegador:
                        encerrar_navegador_sior(navegador, log=adicionar_log)
                except Exception:
                    pass
                btn_executar.disabled = estado["df_molde"].empty
                btn_executar.text = "Iniciar Encaminhamento por AIT"
                btn_selecionar.disabled = False
                btn_baixar_molde.disabled = False
                desbloquear()
                page.update()

        threading.Thread(target=task, daemon=True).start()

    file_picker.on_result = on_file_picked
    btn_baixar_molde.on_click = baixar_molde
    btn_selecionar.on_click = selecionar_planilha
    btn_executar.on_click = abrir_confirmacao
    btn_exportar_logs.on_click = abrir_logs
    btn_limpar_logs.on_click = limpar_logs

    return ft.Column(
        controls=[
            ft.Row(
                [
                    ft.Text(
                        "Admin > SIOR > Encaminhamento SIOR > Encaminhamento SIOR por AIT",
                        size=10,
                        weight="bold",
                    )
                ],
                alignment="center",
            ),
            ft.Divider(),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text(
                            "📤 Encaminhamento SIOR por AIT",
                            size=HEADING_FONT_SIZE,
                            weight="bold",
                        ),
                        ft.Text(
                            "Carregue uma planilha com Devedor, AIT e EquipeCod. A rotina consultará "
                            "a equipe do devedor, listará os autos vinculados e localizará exatamente "
                            "o AIT da planilha. A confirmação e o POST serão realizados AIT por AIT, "
                            "contendo somente CodigoProcessoCobranca e CobrancaRowVersion do auto selecionado. "
                            "Os demais autos retornados não serão encaminhados e ficarão registrados apenas "
                            "na planilha de auditoria.",
                            size=DEFAULT_FONT_SIZE,
                            selectable=True,
                        ),
                        ft.Row(
                            [
                                btn_baixar_molde,
                                btn_selecionar,
                                btn_executar,
                                btn_exportar_logs,
                                btn_limpar_logs,
                            ],
                            wrap=True,
                            vertical_alignment=ft.CrossAxisAlignment.END,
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
                    [
                        ft.Text(
                            "📋 Eventos relevantes da execução",
                            size=DEFAULT_FONT_SIZE + 1,
                            weight="bold",
                        ),
                        ft.Text(
                            "A tela mantém somente os eventos recentes. O detalhamento completo permanece no XLSX.",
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
            alerta_dialogo,
            dialogo_confirmacao,
        ],
        expand=True,
        spacing=10,
        scroll=ft.ScrollMode.AUTO,
    )
