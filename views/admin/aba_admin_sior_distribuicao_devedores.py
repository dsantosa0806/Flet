# ==========================================================
# ABA ADMIN - SIOR DISTRIBUIÇÃO DE DEVEDORES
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
from selenium.webdriver.common.by import By

import config
from navegador.sior_selenium_execution import (
    encerrar_navegador_sior,
    iniciar_sessao_sior,
    safe_get,
    sincronizar_cookies_navegador_para_session,
)
from requests_data.requisicoes_sior_distribuicao_devedores import (
    COLUNAS_LOG,
    COLUNAS_RESUMO_EQUIPE,
    EQUIPE_COD_NOME,
    URL_TELA_DISTRIBUICAO_DEVEDORES,
    codigo_equipe_por_valor,
    executar_distribuicao_devedores,
    inicializar_tela_distribuicao_devedores,
    nome_equipe_por_codigo,
    normalizar_devedor_numero,
    preparar_headers_distribuicao_devedores,
)
from utils.open_dir_downloads import abrir_pasta_exportacao
from utils.popups import mostrar_alerta


# ==========================================================
# PLANILHA / VALIDAÇÃO
# ==========================================================
def normalizar_nome_coluna(coluna: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(coluna or "").strip())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    texto = re.sub(r"[^A-Za-z0-9]+", "_", texto).strip("_")
    return texto.upper()


def _parse_int_positivo(valor: Any, campo: str, linha_excel: int) -> int:
    texto = str(valor or "").strip()
    if re.fullmatch(r"\d+\.0", texto):
        texto = texto[:-2]

    if not re.fullmatch(r"\d+", texto):
        raise ValueError(
            f"Linha {linha_excel}: {campo} deve ser um número inteiro positivo. "
            f"Valor informado: {valor}."
        )

    numero = int(texto)
    if numero <= 0:
        raise ValueError(
            f"Linha {linha_excel}: {campo} deve ser maior que zero."
        )
    return numero


def ler_planilha_origem(caminho_arquivo: str) -> pd.DataFrame:
    if not caminho_arquivo or not os.path.exists(caminho_arquivo):
        raise FileNotFoundError("Selecione uma planilha válida para execução.")

    df_original = pd.read_excel(caminho_arquivo, dtype=str)
    if df_original.empty:
        raise ValueError("A planilha selecionada está vazia.")

    mapa = {normalizar_nome_coluna(c): c for c in df_original.columns}

    # EQUIPECOD é aceito somente como compatibilidade com arquivos antigos.
    coluna_equipe = mapa.get("EQUIPE") or mapa.get("EQUIPECOD")
    ausentes = []
    if "DEVEDOR" not in mapa:
        ausentes.append("Devedor")
    if "QTDE" not in mapa:
        ausentes.append("Qtde")
    if not coluna_equipe:
        ausentes.append("Equipe")

    if ausentes:
        raise ValueError(
            "A planilha deve conter obrigatoriamente as colunas Devedor, Qtde e Equipe. "
            "Ausentes: " + ", ".join(ausentes)
        )

    df = df_original[
        [mapa["DEVEDOR"], mapa["QTDE"], coluna_equipe]
    ].copy()
    df.columns = ["Devedor", "Qtde", "EquipeOriginal"]
    df = df.fillna("")

    registros: List[Dict[str, Any]] = []
    erros: List[str] = []

    for idx, row in df.iterrows():
        linha_excel = int(idx) + 2
        devedor = str(row.get("Devedor", "")).strip()
        if not devedor:
            continue

        devedor_numero = normalizar_devedor_numero(devedor)
        if len(devedor_numero) not in (11, 14):
            erros.append(
                f"Linha {linha_excel}: Devedor deve ser CPF/CNPJ com 11 ou 14 dígitos. "
                f"Valor: {devedor}."
            )
            continue

        try:
            qtde = _parse_int_positivo(row.get("Qtde"), "Qtde", linha_excel)
            codigo = codigo_equipe_por_valor(row.get("EquipeOriginal"))
            if not codigo:
                raise ValueError(
                    "Equipe inválida. Use o nome completo ou um código válido: "
                    "2=Equipe Cobrança 1; 1=Equipe Cobrança 2; "
                    "3, 4, 5 e 6=respectivas equipes."
                )

            registros.append(
                {
                    "OrdemOriginal": len(registros) + 1,
                    "LinhaExcel": linha_excel,
                    "Devedor": devedor,
                    "DevedorNumero": devedor_numero,
                    "Qtde": qtde,
                    "EquipeOriginal": str(row.get("EquipeOriginal", "")).strip(),
                    "EquipeCod": codigo,
                    "Equipe": nome_equipe_por_codigo(codigo),
                }
            )
        except Exception as ex:
            erros.append(f"Linha {linha_excel}: {ex}")

    if not registros and not erros:
        raise ValueError("A planilha não possui devedores preenchidos.")

    if erros:
        raise ValueError(
            "Foram encontradas inconsistências na planilha:\n"
            + "\n".join(erros[:50])
        )

    df_validado = pd.DataFrame(registros)

    # Evita POSTs duplicados para a mesma combinação, preservando a primeira ordem.
    df_agrupado = (
        df_validado
        .groupby(["DevedorNumero", "EquipeCod"], as_index=False, sort=False)
        .agg(
            OrdemOriginal=("OrdemOriginal", "min"),
            LinhaExcel=("LinhaExcel", "min"),
            Devedor=("Devedor", "first"),
            Qtde=("Qtde", "sum"),
            EquipeOriginal=("EquipeOriginal", "first"),
            Equipe=("Equipe", "first"),
        )
        .sort_values("OrdemOriginal")
        .reset_index(drop=True)
    )

    return df_agrupado[
        [
            "OrdemOriginal",
            "LinhaExcel",
            "Devedor",
            "DevedorNumero",
            "Qtde",
            "EquipeOriginal",
            "EquipeCod",
            "Equipe",
        ]
    ].copy()


def gerar_planilha_molde(caminho_saida: str) -> None:
    df_molde = pd.DataFrame(
        [
            {
                "Devedor": "047.171.314-79",
                "Qtde": 8,
                "Equipe": "Equipe Cobrança 1",
            },
            {
                "Devedor": "12.345.678/0001-90",
                "Qtde": 15,
                "Equipe": "Equipe Cobrança 3",
            },
        ]
    )

    df_equipes = pd.DataFrame(
        [
            {"Código Equipe": codigo, "Equipe": nome}
            for codigo, nome in EQUIPE_COD_NOME.items()
        ]
    )

    df_instrucoes = pd.DataFrame(
        {
            "Instruções": [
                "Preencha obrigatoriamente as colunas Devedor, Qtde e Equipe.",
                "Devedor deve conter um CPF ou CNPJ válido em quantidade de dígitos.",
                "Qtde representa a quantidade disponível/prevista para aquele devedor.",
                "Equipe pode ser preenchida pelo nome ou pelo código indicado na aba Equipes.",
                "Na interface, selecione uma ou mais equipes e informe o limite final de cada uma.",
                "A automação limitará cada POST ao saldo necessário para atingir o limite final.",
                "Linhas de equipes não selecionadas serão mantidas no XLSX como não processadas.",
            ]
        }
    )

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        df_molde.to_excel(writer, sheet_name="Molde", index=False)
        df_equipes.to_excel(writer, sheet_name="Equipes", index=False)
        df_instrucoes.to_excel(writer, sheet_name="Instruções", index=False)

        for ws in writer.sheets.values():
            ws.freeze_panes = "A2"
            ws.auto_filter.ref = ws.dimensions
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1F4E78")
                cell.alignment = Alignment(horizontal="center")

        ws_molde = writer.sheets["Molde"]
        ws_molde.column_dimensions["A"].width = 26
        ws_molde.column_dimensions["B"].width = 14
        ws_molde.column_dimensions["C"].width = 28

        ws_equipes = writer.sheets["Equipes"]
        ws_equipes.column_dimensions["A"].width = 18
        ws_equipes.column_dimensions["B"].width = 28

        ws_instrucoes = writer.sheets["Instruções"]
        ws_instrucoes.column_dimensions["A"].width = 120
        for row in ws_instrucoes.iter_rows(min_row=2):
            row[0].alignment = Alignment(wrap_text=True, vertical="top")


def _ajustar_planilha(writer) -> None:
    for ws in writer.sheets.values():
        ws.freeze_panes = "A2"
        if ws.max_row >= 1 and ws.max_column >= 1:
            ws.auto_filter.ref = ws.dimensions
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="1F4E78")
                cell.alignment = Alignment(horizontal="center", vertical="center")

        for column_cells in ws.columns:
            letra = column_cells[0].column_letter
            maior = 0
            for cell in column_cells:
                try:
                    maior = max(maior, len(str(cell.value or "")))
                except Exception:
                    pass
            ws.column_dimensions[letra].width = min(max(maior + 2, 10), 70)


def exportar_logs_excel(
    caminho_saida: str,
    df_molde: pd.DataFrame,
    df_logs: pd.DataFrame,
    df_resumo_equipes: pd.DataFrame,
    df_quantitativos_antes: pd.DataFrame,
    df_quantitativos_depois: pd.DataFrame,
    eventos_sistema: List[Dict[str, Any]],
) -> None:
    df_logs = (
        df_logs.copy()
        if df_logs is not None and not df_logs.empty
        else pd.DataFrame(columns=COLUNAS_LOG)
    )
    df_resumo_equipes = (
        df_resumo_equipes.copy()
        if df_resumo_equipes is not None and not df_resumo_equipes.empty
        else pd.DataFrame(columns=COLUNAS_RESUMO_EQUIPE)
    )

    df_eventos = pd.DataFrame(
        eventos_sistema or [],
        columns=["DataHora", "Nivel", "Mensagem"],
    )

    total_sucessos = int(
        df_logs["Status"].isin(["SUCESSO", "SUCESSO_PARCIAL_LIMITE"]).sum()
    ) if "Status" in df_logs else 0
    total_erros = int((df_logs["Status"] == "ERRO").sum()) if "Status" in df_logs else 0
    qtde_distribuida = int(df_logs.get("QtdeDistribuida", pd.Series(dtype=int)).fillna(0).sum())

    df_resumo_geral = pd.DataFrame(
        [
            {"Indicador": "Linhas da planilha processada", "Valor": len(df_molde)},
            {"Indicador": "Devedores com sucesso", "Valor": total_sucessos},
            {"Indicador": "Devedores com erro", "Valor": total_erros},
            {"Indicador": "Quantidade distribuída", "Valor": qtde_distribuida},
            {
                "Indicador": "Equipes selecionadas",
                "Valor": int(df_resumo_equipes.get("Selecionada", pd.Series(dtype=bool)).fillna(False).sum()),
            },
        ]
    )

    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        df_resumo_geral.to_excel(writer, sheet_name="Resumo Geral", index=False)
        df_resumo_equipes.to_excel(writer, sheet_name="Resumo por Equipe", index=False)
        df_logs.to_excel(writer, sheet_name="Logs Distribuição", index=False)
        df_eventos.to_excel(writer, sheet_name="Todos os Eventos", index=False)
        df_molde.to_excel(writer, sheet_name="Planilha Processada", index=False)
        (df_quantitativos_antes if df_quantitativos_antes is not None else pd.DataFrame()).to_excel(
            writer, sheet_name="Quantitativos Antes", index=False
        )
        (df_quantitativos_depois if df_quantitativos_depois is not None else pd.DataFrame()).to_excel(
            writer, sheet_name="Quantitativos Depois", index=False
        )
        _ajustar_planilha(writer)


# ==========================================================
# ABA
# ==========================================================
def aba_admin_sior_distribuicao_devedores(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    pasta_base_saida = getattr(config, "PASTA_EXPORT_ADMIN", r"C:\Downloads")
    os.makedirs(pasta_base_saida, exist_ok=True)

    estado: Dict[str, Any] = {
        "arquivo_origem": None,
        "df_molde": pd.DataFrame(),
        "df_logs": pd.DataFrame(columns=COLUNAS_LOG),
        "df_resumo_equipes": pd.DataFrame(columns=COLUNAS_RESUMO_EQUIPE),
        "df_quantitativos_antes": pd.DataFrame(),
        "df_quantitativos_depois": pd.DataFrame(),
        "eventos_sistema": [],
        "controles_equipes": {},
        "caminho_saida": None,
        "pasta_saida": None,
    }

    alerta_dialogo = ft.AlertDialog(modal=True, title=ft.Text(""), content=ft.Text(""), actions=[])
    dialogo_confirmacao = ft.AlertDialog(modal=True, title=ft.Text(""), content=ft.Text(""), actions=[])

    # ======================================================
    # CONTROLES PRINCIPAIS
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
    btn_selecionar_todas = ft.OutlinedButton(
        "Selecionar todas as equipes",
        icon=ft.Icons.SELECT_ALL,
        visible=False,
    )
    btn_limpar_selecao = ft.OutlinedButton(
        "Desmarcar equipes",
        icon=ft.Icons.DESELECT,
        visible=False,
    )
    btn_executar = ft.ElevatedButton(
        "Iniciar Distribuição",
        icon=ft.Icons.PLAY_ARROW,
        bgcolor=ft.Colors.GREEN_700,
        color=ft.Colors.WHITE,
        disabled=True,
    )
    btn_abrir_logs = ft.ElevatedButton(
        "Abrir XLSX de logs",
        icon=ft.Icons.TABLE_VIEW,
        visible=False,
    )
    btn_abrir_pasta = ft.ElevatedButton(
        "Abrir pasta de saída",
        icon=ft.Icons.FOLDER_OPEN,
        visible=False,
    )
    btn_limpar = ft.ElevatedButton(
        "Limpar",
        icon=ft.Icons.CLEANING_SERVICES,
    )

    tabela_equipes = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("Selecionar", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Equipe", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Código", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Devedores", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Qtde na planilha", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Atual SIOR", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Final / projeção", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Limite final", size=DEFAULT_FONT_SIZE)),
        ],
        rows=[],
        visible=False,
        column_spacing=22,
        data_text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )

    container_equipes = ft.Container(
        visible=False,
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Icon(ft.Icons.GROUPS_OUTLINED, color=ft.Colors.BLUE_700),
                        ft.Text(
                            "Equipes identificadas na planilha",
                            size=DEFAULT_FONT_SIZE + 2,
                            weight="bold",
                        ),
                    ]
                ),
                ft.Text(
                    "Marque uma ou mais equipes e informe o quantitativo final desejado no SIOR. "
                    "O limite é comparado com o quantitativo atual da fase Equipe Cadastro Sapiens.",
                    size=DEFAULT_FONT_SIZE,
                    selectable=True,
                ),
                ft.Row([btn_selecionar_todas, btn_limpar_selecao], wrap=True),
                ft.Row([tabela_equipes], scroll=ft.ScrollMode.AUTO),
            ],
            spacing=8,
        ),
        padding=12,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.BLUE_300),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.BLUE),
    )

    tabela_preview = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("Devedor", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Qtde", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Equipe", size=DEFAULT_FONT_SIZE)),
            ft.DataColumn(ft.Text("Código", size=DEFAULT_FONT_SIZE)),
        ],
        rows=[],
        visible=False,
        data_text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    container_preview = ft.Container(
        visible=False,
        height=250,
        padding=10,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_500),
        content=ft.Column(
            [
                ft.Text(
                    "Prévia da planilha validada",
                    size=DEFAULT_FONT_SIZE + 1,
                    weight="bold",
                ),
                ft.Row([tabela_preview], scroll=ft.ScrollMode.AUTO),
            ],
            scroll=ft.ScrollMode.AUTO,
        ),
    )

    # ======================================================
    # PAINEL DE PROGRESSO
    # ======================================================
    txt_percentual = ft.Text("0,0%", size=20, weight="bold", color=ft.Colors.BLUE_700)
    barra_progresso = ft.ProgressBar(value=0, expand=True)
    txt_status = ft.Text(
        "Aguardando o início da distribuição.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.BLUE_700,
        weight="bold",
    )
    txt_processados = ft.Text("0 / 0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_restantes = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_qtde_distribuida = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_sucessos = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_erros = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_velocidade = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_previsao = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_tempo_restante = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_tempo_decorrido = ft.Text("00:00:00", size=DEFAULT_FONT_SIZE + 1, weight="bold")

    def card_indicador(titulo, valor, icone):
        return ft.Container(
            width=215,
            padding=10,
            border_radius=8,
            border=ft.border.all(1, ft.Colors.GREY_400),
            bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.ON_SURFACE),
            content=ft.Row(
                [
                    ft.Icon(icone, size=22, color=ft.Colors.BLUE_700),
                    ft.Column(
                        [
                            ft.Text(titulo, size=max(10, DEFAULT_FONT_SIZE - 1), color=ft.Colors.GREY_600),
                            valor,
                        ],
                        spacing=1,
                    ),
                ],
                spacing=8,
            ),
        )

    painel_progresso = ft.Container(
        visible=False,
        padding=14,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.BLUE_300),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.BLUE),
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.ACCOUNT_TREE_OUTLINED, color=ft.Colors.BLUE_700),
                                ft.Text(
                                    "Distribuição de Devedores",
                                    size=DEFAULT_FONT_SIZE + 2,
                                    weight="bold",
                                ),
                            ]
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
                        card_indicador("Qtde distribuída", txt_qtde_distribuida, ft.Icons.MOVE_DOWN),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    [
                        card_indicador("Sucessos", txt_sucessos, ft.Icons.CHECK_CIRCLE_OUTLINE),
                        card_indicador("Erros", txt_erros, ft.Icons.ERROR_OUTLINE),
                        card_indicador("Velocidade média", txt_velocidade, ft.Icons.SPEED),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    [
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
    )

    log_execucao = ft.TextField(
        label="Eventos recentes",
        multiline=True,
        read_only=True,
        expand=True,
        min_lines=10,
        max_lines=10,
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )

    arquivos_gerados = ft.Column(controls=[], spacing=4, visible=False)

    file_picker = ft.FilePicker()
    page.overlay.append(file_picker)

    eventos_recentes = deque(maxlen=10)
    lock_eventos = threading.RLock()
    lock_progresso = threading.RLock()

    # ======================================================
    # HELPERS UI
    # ======================================================
    def fmt_numero(valor) -> str:
        try:
            return f"{int(float(valor)):,}".replace(",", ".")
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
        minutos, segundos = divmod(resto, 60)
        return f"{horas:02d}:{minutos:02d}:{segundos:02d}"

    def nivel_mensagem(mensagem: str) -> str:
        texto = str(mensagem or "")
        if texto.startswith("❌"):
            return "ERRO"
        if texto.startswith(("⚠", "🚧")):
            return "ALERTA"
        if texto.startswith("✅"):
            return "SUCESSO"
        return "INFO"

    def adicionar_log(mensagem: str):
        mensagem = str(mensagem or "").strip()
        if not mensagem:
            return

        agora = datetime.now()
        registro = {
            "DataHora": agora.strftime("%d/%m/%Y %H:%M:%S"),
            "Nivel": nivel_mensagem(mensagem),
            "Mensagem": mensagem,
        }
        estado["eventos_sistema"].append(registro)

        with lock_eventos:
            eventos_recentes.append(f"[{agora.strftime('%H:%M:%S')}] {mensagem}")
            log_execucao.value = "\n".join(eventos_recentes)

    def resetar_progresso(ocultar=True):
        with lock_progresso:
            painel_progresso.visible = not ocultar
            barra_progresso.value = 0
            txt_percentual.value = "0,0%"
            txt_percentual.color = ft.Colors.BLUE_700
            txt_status.value = "Aguardando o início da distribuição."
            txt_status.color = ft.Colors.BLUE_700
            txt_processados.value = "0 / 0"
            txt_restantes.value = "0"
            txt_qtde_distribuida.value = "0"
            txt_sucessos.value = "0"
            txt_erros.value = "0"
            txt_velocidade.value = "Calculando..."
            txt_previsao.value = "Calculando..."
            txt_tempo_restante.value = "Calculando..."
            txt_tempo_decorrido.value = "00:00:00"

    def atualizar_progresso(dados: dict):
        with lock_progresso:
            painel_progresso.visible = True
            fase = str(dados.get("fase", "processando"))
            percentual = float(dados.get("percentual", 0) or 0)
            percentual = max(0, min(100, percentual))
            total = int(dados.get("total", 0) or 0)
            processados = int(dados.get("processados", 0) or 0)

            barra_progresso.value = percentual / 100
            txt_percentual.value = f"{percentual:.1f}%".replace(".", ",")
            txt_status.value = str(dados.get("mensagem") or "Processando...")
            txt_processados.value = f"{fmt_numero(processados)} / {fmt_numero(total)}"
            txt_restantes.value = fmt_numero(dados.get("restantes", max(0, total - processados)))
            txt_qtde_distribuida.value = fmt_numero(dados.get("qtde_distribuida", 0))
            txt_sucessos.value = fmt_numero(dados.get("sucessos", 0))
            txt_erros.value = fmt_numero(dados.get("erros", 0))

            velocidade = dados.get("velocidade_itens_min")
            txt_velocidade.value = (
                f"{float(velocidade):.1f} devedores/min".replace(".", ",")
                if velocidade is not None
                else "Calculando..."
            )
            txt_previsao.value = str(dados.get("previsao_termino") or "Calculando...")
            txt_tempo_restante.value = fmt_duracao(dados.get("eta_segundos"))
            txt_tempo_decorrido.value = fmt_duracao(dados.get("tempo_decorrido_segundos", 0))

            for codigo, dados_equipe in (dados.get("equipes") or {}).items():
                controle = estado.get("controles_equipes", {}).get(str(codigo))
                if not controle:
                    continue
                if dados_equipe.get("inicial") is not None:
                    controle["txt_atual_sior"].value = fmt_numero(dados_equipe.get("inicial"))
                if dados_equipe.get("atual") is not None:
                    controle["txt_final_projecao"].value = fmt_numero(dados_equipe.get("atual"))

            if fase == "concluido":
                txt_percentual.color = ft.Colors.GREEN_700
                txt_status.color = ft.Colors.GREEN_700
            elif fase == "erro":
                txt_percentual.color = ft.Colors.RED_700
                txt_status.color = ft.Colors.RED_700
            else:
                txt_percentual.color = ft.Colors.BLUE_700
                txt_status.color = ft.Colors.BLUE_700

        try:
            page.update()
        except Exception:
            pass

    def abrir_dialogo(dialogo):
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
        dialogo.open = False
        page.update()

    def registrar_arquivo(rotulo: str, caminho: str):
        arquivos_gerados.visible = True
        arquivos_gerados.controls.append(
            ft.Text(f"📄 {rotulo}: {caminho}", size=DEFAULT_FONT_SIZE, selectable=True)
        )

    def atualizar_botao_execucao(e=None):
        controles = estado.get("controles_equipes", {})
        alguma = any(bool(item["checkbox"].value) for item in controles.values())
        btn_executar.disabled = estado["df_molde"].empty or not alguma
        try:
            page.update()
        except Exception:
            pass

    def montar_tabela_equipes(df: pd.DataFrame):
        tabela_equipes.rows.clear()
        estado["controles_equipes"] = {}

        resumo = (
            df.groupby(["EquipeCod", "Equipe"], as_index=False, sort=False)
            .agg(
                Devedores=("DevedorNumero", "nunique"),
                QtdePlanilha=("Qtde", "sum"),
            )
        )

        for row in resumo.itertuples(index=False):
            codigo = str(row.EquipeCod)
            checkbox = ft.Checkbox(value=False, on_change=atualizar_botao_execucao)
            input_limite = ft.TextField(
                label="Limite final",
                value="",
                width=145,
                height=44,
                keyboard_type=ft.KeyboardType.NUMBER,
                hint_text="Ex.: 500",
                content_padding=ft.padding.symmetric(horizontal=8, vertical=6),
                label_style=ft.TextStyle(size=max(10, DEFAULT_FONT_SIZE - 1)),
                text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
            )

            txt_atual_sior = ft.Text("A consultar", size=DEFAULT_FONT_SIZE)
            txt_final_projecao = ft.Text("A consultar", size=DEFAULT_FONT_SIZE)

            estado["controles_equipes"][codigo] = {
                "checkbox": checkbox,
                "input_limite": input_limite,
                "txt_atual_sior": txt_atual_sior,
                "txt_final_projecao": txt_final_projecao,
                "equipe": row.Equipe,
                "devedores": int(row.Devedores),
                "qtde_planilha": int(row.QtdePlanilha),
            }

            tabela_equipes.rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(checkbox),
                        ft.DataCell(ft.Text(str(row.Equipe), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(codigo, size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(fmt_numero(row.Devedores), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(fmt_numero(row.QtdePlanilha), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(txt_atual_sior),
                        ft.DataCell(txt_final_projecao),
                        ft.DataCell(input_limite),
                    ]
                )
            )

        tabela_equipes.visible = True
        container_equipes.visible = True
        btn_selecionar_todas.visible = True
        btn_limpar_selecao.visible = True

    def montar_preview(df: pd.DataFrame):
        tabela_preview.rows.clear()
        for row in df.head(12).itertuples(index=False):
            tabela_preview.rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(row.Devedor), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(fmt_numero(row.Qtde), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.Equipe), size=DEFAULT_FONT_SIZE)),
                        ft.DataCell(ft.Text(str(row.EquipeCod), size=DEFAULT_FONT_SIZE)),
                    ]
                )
            )
        tabela_preview.visible = True
        container_preview.visible = True

    def coletar_limites_selecionados() -> Dict[str, int]:
        limites = {}
        erros = []

        for codigo, item in estado.get("controles_equipes", {}).items():
            if not item["checkbox"].value:
                continue

            texto = str(item["input_limite"].value or "").strip()
            if re.fullmatch(r"\d+\.0", texto):
                texto = texto[:-2]

            if not re.fullmatch(r"\d+", texto) or int(texto) <= 0:
                erros.append(
                    f"Informe um limite final inteiro e maior que zero para {item['equipe']}."
                )
                continue

            limites[codigo] = int(texto)

        if not limites and not erros:
            erros.append("Selecione ao menos uma equipe.")

        if erros:
            raise ValueError("\n".join(erros))

        return limites

    # ======================================================
    # EVENTOS DE ARQUIVO / SELEÇÃO
    # ======================================================
    def baixar_molde(e=None):
        try:
            caminho = os.path.join(
                pasta_base_saida,
                "Modelo_Distribuicao_Devedores_SIOR.xlsx",
            )
            gerar_planilha_molde(caminho)
            mostrar_alerta(
                ft,
                page,
                "Planilha molde gerada",
                f"Arquivo criado em:\n{caminho}",
                tipo="success",
            )
            try:
                abrir_pasta_exportacao(caminho)
            except Exception:
                pass
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro", str(ex), tipo="error")

    def selecionar_planilha(e=None):
        file_picker.pick_files(
            allow_multiple=False,
            allowed_extensions=["xlsx", "xls"],
            dialog_title="Selecione a planilha de Distribuição de Devedores",
        )

    def on_file_picked(e):
        try:
            if not e.files:
                return

            caminho = e.files[0].path
            df = ler_planilha_origem(caminho)

            estado["arquivo_origem"] = caminho
            estado["df_molde"] = df
            estado["df_logs"] = pd.DataFrame(columns=COLUNAS_LOG)
            estado["df_resumo_equipes"] = pd.DataFrame(columns=COLUNAS_RESUMO_EQUIPE)
            estado["df_quantitativos_antes"] = pd.DataFrame()
            estado["df_quantitativos_depois"] = pd.DataFrame()
            estado["caminho_saida"] = None
            estado["pasta_saida"] = None
            estado["eventos_sistema"] = []

            equipes = df["EquipeCod"].nunique()
            total_devedores = df["DevedorNumero"].nunique()
            total_qtde = int(df["Qtde"].sum())

            txt_arquivo.value = f"📄 Arquivo: {caminho}"
            txt_resumo_planilha.value = (
                f"Devedores únicos: {fmt_numero(total_devedores)} | "
                f"Combinações Devedor/Equipe: {fmt_numero(len(df))} | "
                f"Equipes identificadas: {fmt_numero(equipes)} | "
                f"Qtde total informada: {fmt_numero(total_qtde)}"
            )
            txt_resumo_planilha.visible = True

            montar_tabela_equipes(df)
            montar_preview(df)
            resetar_progresso(ocultar=True)
            btn_abrir_logs.visible = False
            btn_abrir_pasta.visible = False
            arquivos_gerados.controls.clear()
            arquivos_gerados.visible = False
            atualizar_botao_execucao()

            mostrar_alerta(
                ft,
                page,
                "Planilha validada",
                "Selecione as equipes, informe seus limites finais e inicie a distribuição.",
                tipo="success",
            )
            page.update()
        except Exception as ex:
            estado["df_molde"] = pd.DataFrame()
            btn_executar.disabled = True
            mostrar_alerta(ft, page, "Erro na planilha", str(ex), tipo="error")
            page.update()

    def selecionar_todas_equipes(e=None):
        for item in estado.get("controles_equipes", {}).values():
            item["checkbox"].value = True
        atualizar_botao_execucao()

    def limpar_selecao_equipes(e=None):
        for item in estado.get("controles_equipes", {}).values():
            item["checkbox"].value = False
        atualizar_botao_execucao()

    def limpar_tela(e=None):
        if btn_selecionar.disabled:
            return

        estado["arquivo_origem"] = None
        estado["df_molde"] = pd.DataFrame()
        estado["controles_equipes"] = {}
        estado["eventos_sistema"] = []
        txt_arquivo.value = "Nenhuma planilha selecionada."
        txt_resumo_planilha.value = ""
        txt_resumo_planilha.visible = False
        tabela_equipes.rows.clear()
        tabela_equipes.visible = False
        container_equipes.visible = False
        tabela_preview.rows.clear()
        tabela_preview.visible = False
        container_preview.visible = False
        btn_selecionar_todas.visible = False
        btn_limpar_selecao.visible = False
        btn_executar.disabled = True
        btn_abrir_logs.visible = False
        btn_abrir_pasta.visible = False
        arquivos_gerados.controls.clear()
        arquivos_gerados.visible = False
        eventos_recentes.clear()
        log_execucao.value = ""
        resetar_progresso(ocultar=True)
        page.update()

    def abrir_logs(e=None):
        caminho = estado.get("caminho_saida")
        if caminho:
            try:
                abrir_pasta_exportacao(caminho)
            except Exception as ex:
                mostrar_alerta(ft, page, "Erro", str(ex), tipo="error")

    def abrir_pasta(e=None):
        caminho = estado.get("pasta_saida") or estado.get("caminho_saida")
        if caminho:
            try:
                abrir_pasta_exportacao(caminho)
            except Exception as ex:
                mostrar_alerta(ft, page, "Erro", str(ex), tipo="error")

    # ======================================================
    # CONFIRMAÇÃO / EXECUÇÃO
    # ======================================================
    def abrir_confirmacao(e=None):
        try:
            df = estado.get("df_molde", pd.DataFrame())
            if df.empty:
                raise ValueError("Selecione e valide uma planilha antes de iniciar.")

            limites = coletar_limites_selecionados()
            linhas = []
            total_devedores = 0
            total_qtde = 0

            for codigo, limite in limites.items():
                item = estado["controles_equipes"][codigo]
                total_devedores += item["devedores"]
                total_qtde += item["qtde_planilha"]
                linhas.append(
                    f"• {item['equipe']} (código {codigo}): "
                    f"{item['devedores']} devedor(es), "
                    f"Qtde planilha {item['qtde_planilha']}, limite final {limite}."
                )

            def cancelar(ev=None):
                fechar_dialogo(dialogo_confirmacao)

            def confirmar(ev=None):
                fechar_dialogo(dialogo_confirmacao)
                executar_confirmado(limites)

            dialogo_confirmacao.title = ft.Text("Confirmar Distribuição de Devedores")
            dialogo_confirmacao.content = ft.Container(
                width=650,
                height=390,
                content=ft.Column(
                    [
                        ft.Text(
                            "Revise os dados antes de enviar as requisições POST ao SIOR.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Text(
                            f"Equipes selecionadas: {len(limites)}\n"
                            f"Devedores previstos: {total_devedores}\n"
                            f"Qtde total disponível na planilha: {total_qtde}",
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                            selectable=True,
                        ),
                        ft.Divider(),
                        ft.Text("\n".join(linhas), size=DEFAULT_FONT_SIZE, selectable=True),
                        ft.Divider(),
                        ft.Text(
                            "O SIOR será consultado para obter o quantitativo atual de cada equipe. "
                            "Cada devedor será distribuído somente para a equipe indicada na planilha, "
                            "e a quantidade do POST será reduzida automaticamente quando o saldo restante "
                            "for menor que a Qtde da linha.",
                            size=DEFAULT_FONT_SIZE,
                            color=ft.Colors.AMBER_800,
                            selectable=True,
                        ),
                    ],
                    spacing=8,
                    scroll=ft.ScrollMode.AUTO,
                ),
            )
            dialogo_confirmacao.actions = [
                ft.TextButton("Cancelar", on_click=cancelar),
                ft.ElevatedButton(
                    "Confirmar e distribuir",
                    icon=ft.Icons.CHECK,
                    bgcolor=ft.Colors.GREEN_700,
                    color=ft.Colors.WHITE,
                    on_click=confirmar,
                ),
            ]
            abrir_dialogo(dialogo_confirmacao)
        except Exception as ex:
            mostrar_alerta(ft, page, "Validação", str(ex), tipo="error")

    def exportar_xlsx_em_erro():
        try:
            pasta = estado.get("pasta_saida")
            if not pasta:
                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta = os.path.join(
                    pasta_base_saida,
                    f"Distribuicao_Devedores_SIOR_ERRO_{ts}",
                )
                os.makedirs(pasta, exist_ok=True)
                estado["pasta_saida"] = pasta

            caminho = os.path.join(
                pasta,
                f"logs_distribuicao_devedores_sior_erro_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.xlsx",
            )
            exportar_logs_excel(
                caminho_saida=caminho,
                df_molde=estado.get("df_molde", pd.DataFrame()),
                df_logs=estado.get("df_logs", pd.DataFrame(columns=COLUNAS_LOG)),
                df_resumo_equipes=estado.get(
                    "df_resumo_equipes", pd.DataFrame(columns=COLUNAS_RESUMO_EQUIPE)
                ),
                df_quantitativos_antes=estado.get("df_quantitativos_antes", pd.DataFrame()),
                df_quantitativos_depois=estado.get("df_quantitativos_depois", pd.DataFrame()),
                eventos_sistema=estado.get("eventos_sistema", []),
            )
            estado["caminho_saida"] = caminho
            registrar_arquivo("XLSX da execução com erro", caminho)
            btn_abrir_logs.visible = True
            btn_abrir_pasta.visible = True
        except Exception as ex:
            adicionar_log(f"❌ Falha ao exportar XLSX de erro: {ex}")

    def executar_confirmado(limites: Dict[str, int]):
        df_molde = estado["df_molde"].copy()
        total_execucao = int(
            df_molde["EquipeCod"].astype(str).isin(list(limites.keys())).sum()
        )

        btn_executar.disabled = True
        btn_executar.text = "Executando..."
        btn_selecionar.disabled = True
        btn_baixar_molde.disabled = True
        btn_limpar.disabled = True
        btn_selecionar_todas.disabled = True
        btn_limpar_selecao.disabled = True

        estado["eventos_sistema"] = []
        estado["df_logs"] = pd.DataFrame(columns=COLUNAS_LOG)
        estado["df_resumo_equipes"] = pd.DataFrame(columns=COLUNAS_RESUMO_EQUIPE)
        estado["df_quantitativos_antes"] = pd.DataFrame()
        estado["df_quantitativos_depois"] = pd.DataFrame()
        estado["caminho_saida"] = None
        estado["pasta_saida"] = None
        eventos_recentes.clear()
        log_execucao.value = ""
        arquivos_gerados.controls.clear()
        arquivos_gerados.visible = False
        btn_abrir_logs.visible = False
        btn_abrir_pasta.visible = False

        resetar_progresso(ocultar=False)
        atualizar_progresso(
            {
                "fase": "preparando",
                "mensagem": "Preparando sessão SIOR e os limites das equipes.",
                "processados": 0,
                "total": total_execucao,
                "restantes": total_execucao,
                "percentual": 0,
                "sucessos": 0,
                "erros": 0,
                "qtde_distribuida": 0,
                "tempo_decorrido_segundos": 0,
            }
        )

        def task():
            navegador = None
            try:
                bloquear()
                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Distribuicao_Devedores_SIOR_{ts}",
                )
                os.makedirs(pasta_saida, exist_ok=True)
                estado["pasta_saida"] = pasta_saida

                adicionar_log("🔐 Iniciando sessão SIOR...")
                atualizar_progresso(
                    {
                        "fase": "preparando",
                        "mensagem": "Iniciando e validando a sessão do SIOR.",
                        "total": total_execucao,
                    }
                )

                navegador, session = iniciar_sessao_sior(log=adicionar_log)
                if navegador is None or session is None:
                    raise RuntimeError("Não foi possível iniciar a sessão SIOR.")

                adicionar_log("🌐 Acessando tela de Distribuição de Devedores...")
                sucesso_tela = safe_get(
                    navegador=navegador,
                    url=f"{URL_TELA_DISTRIBUICAO_DEVEDORES}?Bind=true",
                    elemento_validacao=(By.TAG_NAME, "body"),
                    tentativas=3,
                    timeout_get=20,
                    timeout_elemento=10,
                    tempo_estabilizacao=1,
                )
                if not sucesso_tela:
                    raise RuntimeError(
                        "Não foi possível acessar a tela de Distribuição de Devedores do SIOR."
                    )

                total_cookies = sincronizar_cookies_navegador_para_session(
                    navegador, session
                )
                preparar_headers_distribuicao_devedores(session)
                inicializar_tela_distribuicao_devedores(
                    session=session,
                    log=adicionar_log,
                    renovar_guid=True,
                )
                adicionar_log(
                    f"✅ Sessão requests validada com {total_cookies} cookie(s)."
                )

                resultado = executar_distribuicao_devedores(
                    session=session,
                    df_molde=df_molde,
                    limites_equipes=limites,
                    log=adicionar_log,
                    progresso=atualizar_progresso,
                )

                estado["df_logs"] = resultado["logs"]
                estado["df_resumo_equipes"] = resultado["resumo_equipes"]
                estado["df_quantitativos_antes"] = resultado["quantitativos_antes"]
                estado["df_quantitativos_depois"] = resultado["quantitativos_depois"]

                for row in resultado["resumo_equipes"].itertuples(index=False):
                    controle = estado.get("controles_equipes", {}).get(str(row.EquipeCod))
                    if not controle:
                        continue
                    controle["txt_atual_sior"].value = fmt_numero(row.QuantidadeInicial)
                    controle["txt_final_projecao"].value = fmt_numero(row.QuantidadeFinalConfirmada)

                caminho_xlsx = os.path.join(
                    pasta_saida,
                    f"logs_distribuicao_devedores_sior_{ts}.xlsx",
                )
                exportar_logs_excel(
                    caminho_saida=caminho_xlsx,
                    df_molde=df_molde,
                    df_logs=resultado["logs"],
                    df_resumo_equipes=resultado["resumo_equipes"],
                    df_quantitativos_antes=resultado["quantitativos_antes"],
                    df_quantitativos_depois=resultado["quantitativos_depois"],
                    eventos_sistema=estado["eventos_sistema"],
                )

                estado["caminho_saida"] = caminho_xlsx
                registrar_arquivo("XLSX completo de auditoria", caminho_xlsx)
                btn_abrir_logs.visible = True
                btn_abrir_pasta.visible = True

                sucessos = int(resultado.get("total_sucessos", 0))
                erros = int(resultado.get("total_erros", 0))
                quantidade = int(resultado.get("quantidade_distribuida", 0))

                adicionar_log(
                    f"🎉 Execução finalizada: {sucessos} sucesso(s), "
                    f"{erros} erro(s), {quantidade} distribuído(s)."
                )

                mostrar_alerta(
                    ft,
                    page,
                    "Distribuição finalizada",
                    f"Execução concluída.\n\n"
                    f"Devedores com sucesso: {sucessos}\n"
                    f"Erros: {erros}\n"
                    f"Quantidade distribuída: {quantidade}\n\n"
                    f"XLSX de auditoria:\n{caminho_xlsx}",
                    tipo="success" if erros == 0 else "warning",
                )

                try:
                    abrir_pasta_exportacao(caminho_xlsx)
                except Exception:
                    pass

            except Exception as ex:
                adicionar_log(f"❌ Erro durante execução: {ex}")
                try:
                    traceback.print_exc()
                except Exception:
                    pass
                atualizar_progresso(
                    {
                        "fase": "erro",
                        "mensagem": str(ex),
                    }
                )
                exportar_xlsx_em_erro()
                mostrar_alerta(
                    ft,
                    page,
                    "Erro na distribuição",
                    f"{ex}\n\nOs eventos e dados disponíveis foram exportados em XLSX, quando possível.",
                    tipo="error",
                )
            finally:
                try:
                    if navegador:
                        encerrar_navegador_sior(navegador, log=adicionar_log)
                except Exception:
                    pass

                btn_executar.text = "Iniciar Distribuição"
                btn_selecionar.disabled = False
                btn_baixar_molde.disabled = False
                btn_limpar.disabled = False
                btn_selecionar_todas.disabled = False
                btn_limpar_selecao.disabled = False
                atualizar_botao_execucao()
                desbloquear()
                try:
                    page.update()
                except Exception:
                    pass

        threading.Thread(target=task, daemon=True).start()

    # ======================================================
    # BINDINGS
    # ======================================================
    file_picker.on_result = on_file_picked
    btn_baixar_molde.on_click = baixar_molde
    btn_selecionar.on_click = selecionar_planilha
    btn_selecionar_todas.on_click = selecionar_todas_equipes
    btn_limpar_selecao.on_click = limpar_selecao_equipes
    btn_executar.on_click = abrir_confirmacao
    btn_abrir_logs.on_click = abrir_logs
    btn_abrir_pasta.on_click = abrir_pasta
    btn_limpar.on_click = limpar_tela

    # ======================================================
    # RETORNO
    # ======================================================
    return ft.Column(
        controls=[
            ft.Row(
                [
                    ft.Text(
                        "Admin > SIOR > Distribuição de Devedores",
                        size=10,
                        weight="bold",
                    )
                ],
                alignment=ft.MainAxisAlignment.CENTER,
            ),
            ft.Divider(),
            ft.Container(
                padding=15,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_600),
                bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
                content=ft.Column(
                    [
                        ft.Text(
                            "📊 Distribuição de Devedores",
                            size=HEADING_FONT_SIZE,
                            weight="bold",
                        ),
                        ft.Text(
                            "Carregue uma planilha com Devedor, Qtde e Equipe. Após a leitura, "
                            "selecione uma ou mais equipes e informe o limite final de cada uma. "
                            "A automação consultará o quantitativo atual da fase Equipe Cadastro Sapiens, "
                            "distribuirá cada devedor somente para a equipe indicada e interromperá os POSTs "
                            "quando o limite for atingido. Antes da execução será exibida uma confirmação. "
                            "O XLSX final conterá todos os eventos, requisições, quantitativos antes/depois, "
                            "planilha processada e resumo por equipe.",
                            size=DEFAULT_FONT_SIZE,
                            selectable=True,
                        ),
                        ft.Row(
                            [
                                btn_baixar_molde,
                                btn_selecionar,
                                btn_executar,
                                btn_abrir_logs,
                                btn_abrir_pasta,
                                btn_limpar,
                            ],
                            wrap=True,
                            vertical_alignment=ft.CrossAxisAlignment.END,
                        ),
                        txt_arquivo,
                        txt_saida,
                        txt_resumo_planilha,
                    ],
                    spacing=10,
                ),
            ),
            container_equipes,
            container_preview,
            painel_progresso,
            ft.Container(
                padding=10,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_600),
                bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
                content=ft.Column(
                    [
                        ft.Text(
                            "📋 Eventos recentes da execução",
                            size=DEFAULT_FONT_SIZE + 1,
                            weight="bold",
                        ),
                        ft.Text(
                            "A tela mantém apenas os 10 eventos mais recentes. Todos os eventos e resultados permanecem no XLSX.",
                            size=max(10, DEFAULT_FONT_SIZE - 1),
                            color=ft.Colors.GREY_600,
                        ),
                        log_execucao,
                    ],
                    spacing=8,
                ),
            ),
            arquivos_gerados,
        ],
        expand=True,
        spacing=10,
        scroll=ft.ScrollMode.AUTO,
    )
