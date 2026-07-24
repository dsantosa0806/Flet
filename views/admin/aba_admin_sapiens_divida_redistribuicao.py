# ==========================================================
# ABA ADMIN - SUPER SAPIENS DÍVIDA
# REDISTRIBUIR CRÉDITOS POR USUÁRIO POST-IT
# ==========================================================
from __future__ import annotations

import os
import subprocess
import threading
import traceback
from collections import deque
from datetime import datetime, timedelta
from typing import Any, Dict

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill

import config
from navegador.login_super_sapiens import (
    encerrar_navegadores_super_sapiens,
    obter_token,
    parar_refresh_token_periodico,
    refresh_token_periodicamente,
)
from requests_data.requisicao_sapiens_divida_redistribuicao import (
    COLUNAS_LOG_EXECUCAO,
    COLUNAS_LOG_VARREDURA,
    PALAVRA_CONFIRMACAO_REDISTRIBUICAO,
    STATUS_ALVO,
    UNIDADE_DESTINO_ID,
    UNIDADE_ORIGEM_ID,
    USUARIOS_POSTIT_PADRAO,
    confirmacao_redistribuicao_valida,
    executar_redistribuicao_creditos,
    executar_varredura_redistribuicao,
    normalizar_usuarios_postit,
)
from utils.popups import mostrar_alerta


LIMITE_PREVIEW = 100
VALIDADE_VARREDURA_MINUTOS = 60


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
            letra = coluna_cells[0].column_letter
            maximo = 0
            for cell in coluna_cells:
                try:
                    maximo = max(maximo, len(str(cell.value or "")))
                except Exception:
                    pass
            ws.column_dimensions[letra].width = min(max(maximo + 2, 12), 70)


def exportar_snapshot_varredura(caminho_saida: str, resultado: Dict[str, Any]) -> None:
    creditos = resultado.get("creditos", pd.DataFrame())
    elegiveis = (
        creditos[creditos["Elegivel"] == True].copy()  # noqa: E712
        if not creditos.empty and "Elegivel" in creditos.columns
        else pd.DataFrame()
    )
    inelegiveis = (
        creditos[creditos["Elegivel"] != True].copy()  # noqa: E712
        if not creditos.empty and "Elegivel" in creditos.columns
        else pd.DataFrame()
    )
    metadados = pd.DataFrame(
        [
            {"Campo": "Unidade de origem", "Valor": UNIDADE_ORIGEM_ID},
            {"Campo": "Unidade de destino", "Valor": UNIDADE_DESTINO_ID},
            {"Campo": "Status alvo", "Valor": STATUS_ALVO},
            {"Campo": "Total encontrado", "Valor": resultado.get("total_creditos", 0)},
            {"Campo": "Total elegível", "Valor": resultado.get("total_elegiveis", 0)},
            {"Campo": "Total inelegível", "Valor": resultado.get("total_inelegiveis", 0)},
            {"Campo": "Interrompida", "Valor": "Sim" if resultado.get("interrompido") else "Não"},
            {"Campo": "Duração", "Valor": resultado.get("duracao", "")},
            {"Campo": "Hash do snapshot", "Valor": resultado.get("snapshot_hash", "")},
            {
                "Campo": "Data/Hora da varredura",
                "Valor": resultado.get("data_hora_varredura", datetime.now()).strftime("%d/%m/%Y %H:%M:%S"),
            },
        ]
    )
    os.makedirs(os.path.dirname(caminho_saida) or ".", exist_ok=True)
    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        resultado.get("resumo_usuarios", pd.DataFrame()).to_excel(
            writer, sheet_name="Resumo Usuários", index=False
        )
        elegiveis.to_excel(writer, sheet_name="Créditos Elegíveis", index=False)
        inelegiveis.to_excel(writer, sheet_name="Créditos Inelegíveis", index=False)
        creditos.to_excel(writer, sheet_name="Todos os Créditos", index=False)
        resultado.get("logs_varredura", pd.DataFrame(columns=COLUNAS_LOG_VARREDURA)).to_excel(
            writer, sheet_name="Logs Varredura", index=False
        )
        metadados.to_excel(writer, sheet_name="Metadados", index=False)
        _ajustar_planilha_excel(writer)


def exportar_resultado_redistribuicao(
    caminho_saida: str,
    resultado_execucao: Dict[str, Any],
    resultado_varredura: Dict[str, Any],
) -> None:
    resumo = pd.DataFrame(
        [
            {"Indicador": "Usuários selecionados", "Valor": " | ".join(resultado_execucao.get("usuarios_selecionados", []))},
            {"Indicador": "Créditos selecionados", "Valor": resultado_execucao.get("total", 0)},
            {"Indicador": "Processados", "Valor": resultado_execucao.get("total_processados", 0)},
            {"Indicador": "Sucessos", "Valor": resultado_execucao.get("total_sucessos", 0)},
            {"Indicador": "Erros", "Valor": resultado_execucao.get("total_erros", 0)},
            {"Indicador": "Ignorados após revalidação", "Valor": resultado_execucao.get("total_ignorados", 0)},
            {"Indicador": "Não processados", "Valor": resultado_execucao.get("total_nao_processados", 0)},
            {"Indicador": "Interrompida", "Valor": "Sim" if resultado_execucao.get("interrompido") else "Não"},
            {"Indicador": "Unidade de origem", "Valor": UNIDADE_ORIGEM_ID},
            {"Indicador": "Unidade de destino", "Valor": UNIDADE_DESTINO_ID},
            {"Indicador": "Status alvo", "Valor": STATUS_ALVO},
            {"Indicador": "Hash do snapshot", "Valor": resultado_execucao.get("snapshot_hash", "")},
            {"Indicador": "Checkpoint JSONL", "Valor": resultado_execucao.get("checkpoint_path", "")},
            {"Indicador": "Duração", "Valor": resultado_execucao.get("duracao", "")},
            {"Indicador": "Data/Hora da exportação", "Valor": datetime.now().strftime("%d/%m/%Y %H:%M:%S")},
        ]
    )
    os.makedirs(os.path.dirname(caminho_saida) or ".", exist_ok=True)
    with pd.ExcelWriter(caminho_saida, engine="openpyxl") as writer:
        resumo.to_excel(writer, sheet_name="Resumo", index=False)
        resultado_execucao.get("creditos_selecionados", pd.DataFrame()).to_excel(
            writer, sheet_name="Créditos Selecionados", index=False
        )
        resultado_execucao.get("logs", pd.DataFrame(columns=COLUNAS_LOG_EXECUCAO)).to_excel(
            writer, sheet_name="Todos os Logs", index=False
        )
        resultado_execucao.get("sucessos", pd.DataFrame()).to_excel(
            writer, sheet_name="Sucessos", index=False
        )
        resultado_execucao.get("erros", pd.DataFrame()).to_excel(
            writer, sheet_name="Erros", index=False
        )
        resultado_execucao.get("ignorados", pd.DataFrame()).to_excel(
            writer, sheet_name="Ignorados Revalidação", index=False
        )
        resultado_execucao.get("nao_processados", pd.DataFrame()).to_excel(
            writer, sheet_name="Não Processados", index=False
        )
        resultado_varredura.get("resumo_usuarios", pd.DataFrame()).to_excel(
            writer, sheet_name="Resumo da Varredura", index=False
        )
        resultado_varredura.get("creditos", pd.DataFrame()).to_excel(
            writer, sheet_name="Snapshot Varredura", index=False
        )
        resultado_varredura.get("logs_varredura", pd.DataFrame(columns=COLUNAS_LOG_VARREDURA)).to_excel(
            writer, sheet_name="Logs da Varredura", index=False
        )
        _ajustar_planilha_excel(writer)


def _abrir_caminho(caminho: str) -> None:
    if not caminho or not os.path.exists(caminho):
        raise FileNotFoundError("O arquivo ou diretório ainda não existe.")
    if os.name == "nt":
        os.startfile(caminho)  # type: ignore[attr-defined]
    elif os.uname().sysname == "Darwin":
        subprocess.Popen(["open", caminho])
    else:
        subprocess.Popen(["xdg-open", caminho])


def _abrir_dialogo(page, dialogo) -> None:
    try:
        page.open(dialogo)
        return
    except Exception:
        pass
    page.dialog = dialogo
    dialogo.open = True
    page.update()


def _fechar_dialogo(page, dialogo) -> None:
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


def aba_admin_sapiens_divida_redistribuicao(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    pasta_saida = getattr(config, "PASTA_EXPORT_ADMIN", r"C:\Downloads")
    os.makedirs(pasta_saida, exist_ok=True)

    estado = {
        "resultado_varredura": None,
        "resultado_execucao": None,
        "caminho_snapshot": None,
        "caminho_resultado": None,
        "checkpoint_path": None,
        "stop_event_varredura": None,
        "stop_event_execucao": None,
        "refresh_controle": None,
        "executando_varredura": False,
        "executando_redistribuicao": False,
        "checkboxes": {},
    }
    eventos = deque(maxlen=180)
    lock_eventos = threading.RLock()

    def registrar_log(mensagem: str) -> None:
        agora = datetime.now().strftime("%H:%M:%S")
        with lock_eventos:
            eventos.append(f"[{agora}] {mensagem}")
            log_texto.value = "\n".join(eventos)
        try:
            page.update()
        except Exception:
            pass

    input_usuarios = ft.TextField(
        label="USUARIOS_POSTIT — um nome por linha",
        value="\n".join(USUARIOS_POSTIT_PADRAO),
        multiline=True,
        min_lines=4,
        max_lines=8,
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        helper_text=(
            "A varredura será executada para todos os nomes informados. "
            "Nenhum crédito é alterado nesta etapa."
        ),
    )

    txt_saida = ft.Text(
        f"📁 Saída padrão: {pasta_saida}",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )
    txt_status_geral = ft.Text(
        "Aguardando a varredura inicial.",
        size=DEFAULT_FONT_SIZE,
        weight="bold",
        color=ft.Colors.BLUE_700,
    )
    txt_snapshot = ft.Text("", size=DEFAULT_FONT_SIZE, visible=False, selectable=True)
    txt_resultado = ft.Text("", size=DEFAULT_FONT_SIZE, visible=False, selectable=True)

    btn_entenda = ft.ElevatedButton(
        "Entenda mais",
        icon=ft.Icons.HELP_OUTLINE,
        bgcolor=ft.Colors.INDIGO_600,
        color=ft.Colors.WHITE,
    )
    btn_varrer = ft.ElevatedButton(
        "1. Realizar varredura",
        icon=ft.Icons.MANAGE_SEARCH,
        bgcolor=ft.Colors.BLUE_700,
        color=ft.Colors.WHITE,
    )
    btn_parar_varredura = ft.ElevatedButton(
        "Parar varredura",
        icon=ft.Icons.STOP_CIRCLE_OUTLINED,
        bgcolor=ft.Colors.RED_700,
        color=ft.Colors.WHITE,
        visible=False,
        disabled=True,
    )
    btn_abrir_snapshot = ft.ElevatedButton(
        "Abrir snapshot XLSX",
        icon=ft.Icons.TABLE_VIEW,
        visible=False,
    )
    btn_selecionar_todos = ft.OutlinedButton(
        "Selecionar todos os elegíveis",
        icon=ft.Icons.SELECT_ALL,
        disabled=True,
    )
    btn_desmarcar_todos = ft.OutlinedButton(
        "Desmarcar todos",
        icon=ft.Icons.CLEAR_ALL,
        disabled=True,
    )
    btn_redistribuir = ft.ElevatedButton(
        "2. Redistribuir usuários selecionados",
        icon=ft.Icons.SWAP_HORIZ,
        bgcolor=ft.Colors.DEEP_ORANGE_700,
        color=ft.Colors.WHITE,
        disabled=True,
    )
    btn_parar_execucao = ft.ElevatedButton(
        "Parar redistribuição",
        icon=ft.Icons.STOP_CIRCLE,
        bgcolor=ft.Colors.RED_800,
        color=ft.Colors.WHITE,
        visible=False,
        disabled=True,
    )
    btn_abrir_resultado = ft.ElevatedButton(
        "Abrir resultado XLSX",
        icon=ft.Icons.TABLE_CHART_OUTLINED,
        visible=False,
    )
    btn_abrir_pasta = ft.OutlinedButton(
        "Abrir pasta de saída",
        icon=ft.Icons.FOLDER_OPEN,
    )
    btn_limpar = ft.OutlinedButton("Limpar tela", icon=ft.Icons.CLEANING_SERVICES)

    # Painel da varredura
    barra_varredura = ft.ProgressBar(value=0)
    txt_varredura_percentual = ft.Text("0,0%", size=20, weight="bold", color=ft.Colors.BLUE_700)
    txt_varredura_status = ft.Text("Aguardando.", size=DEFAULT_FONT_SIZE, weight="bold")
    txt_varredura_usuarios = ft.Text("0 / 0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_varredura_creditos = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")

    painel_varredura = ft.Container(
        visible=False,
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Varredura dos USUARIOS_POSTIT", weight="bold", size=DEFAULT_FONT_SIZE + 2),
                        txt_varredura_percentual,
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                txt_varredura_status,
                barra_varredura,
                ft.Row(
                    [
                        ft.Container(
                            content=ft.Column([ft.Text("Usuários processados", size=10), txt_varredura_usuarios], spacing=2),
                            width=210,
                            padding=10,
                            border=ft.border.all(1, ft.Colors.BLUE_200),
                            border_radius=8,
                        ),
                        ft.Container(
                            content=ft.Column([ft.Text("Créditos encontrados", size=10), txt_varredura_creditos], spacing=2),
                            width=210,
                            padding=10,
                            border=ft.border.all(1, ft.Colors.BLUE_200),
                            border_radius=8,
                        ),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
            ],
            spacing=8,
        ),
        padding=14,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.BLUE_300),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.BLUE),
    )

    # Painel da execução
    barra_execucao = ft.ProgressBar(value=0)
    txt_execucao_percentual = ft.Text("0,0%", size=20, weight="bold", color=ft.Colors.DEEP_ORANGE_700)
    txt_execucao_status = ft.Text("Aguardando.", size=DEFAULT_FONT_SIZE, weight="bold")
    txt_execucao_processados = ft.Text("0 / 0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_execucao_sucessos = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_execucao_erros = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_execucao_ignorados = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_execucao_previsao = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_execucao_restante = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_execucao_decorrido = ft.Text("00:00:00", size=DEFAULT_FONT_SIZE + 1, weight="bold")

    def card_indicador(titulo, controle, largura=205):
        return ft.Container(
            content=ft.Column([ft.Text(titulo, size=10, color=ft.Colors.GREY_600), controle], spacing=2),
            width=largura,
            padding=10,
            border=ft.border.all(1, ft.Colors.ORANGE_200),
            border_radius=8,
        )

    painel_execucao = ft.Container(
        visible=False,
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Redistribuição irreversível", weight="bold", size=DEFAULT_FONT_SIZE + 2),
                        txt_execucao_percentual,
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                txt_execucao_status,
                barra_execucao,
                ft.Row(
                    [
                        card_indicador("Processados", txt_execucao_processados),
                        card_indicador("Sucessos", txt_execucao_sucessos),
                        card_indicador("Erros", txt_execucao_erros),
                        card_indicador("Ignorados", txt_execucao_ignorados),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    [
                        card_indicador("Previsão de término", txt_execucao_previsao, 250),
                        card_indicador("Tempo restante", txt_execucao_restante, 220),
                        card_indicador("Tempo decorrido", txt_execucao_decorrido, 220),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
            ],
            spacing=8,
        ),
        padding=14,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.DEEP_ORANGE_300),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.DEEP_ORANGE),
    )

    coluna_usuarios = ft.Column([], spacing=8)
    painel_usuarios = ft.Container(
        visible=False,
        content=ft.Column(
            [
                ft.Text("Resultado por usuário", size=DEFAULT_FONT_SIZE + 2, weight="bold"),
                ft.Text(
                    "Marque somente os usuários cujos créditos devem ser redistribuídos. "
                    "Usuários sem créditos elegíveis permanecerão desabilitados.",
                    size=DEFAULT_FONT_SIZE,
                ),
                ft.Row([btn_selecionar_todos, btn_desmarcar_todos], wrap=True, spacing=8),
                coluna_usuarios,
            ],
            spacing=10,
        ),
        padding=14,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_400),
        bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.ON_SURFACE),
    )

    tabela_preview = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("Usuário")),
            ft.DataColumn(ft.Text("CreditoID")),
            ft.DataColumn(ft.Text("Número origem")),
            ft.DataColumn(ft.Text("Devedor")),
            ft.DataColumn(ft.Text("Valor")),
            ft.DataColumn(ft.Text("Elegível")),
        ],
        rows=[],
        column_spacing=18,
        data_text_style=ft.TextStyle(size=max(DEFAULT_FONT_SIZE - 2, 9)),
    )
    txt_preview = ft.Text("", size=DEFAULT_FONT_SIZE, visible=False)
    container_preview = ft.Container(
        visible=False,
        content=ft.Column(
            [
                ft.Text("Amostra do snapshot", size=DEFAULT_FONT_SIZE + 2, weight="bold"),
                txt_preview,
                ft.Row([tabela_preview], scroll=ft.ScrollMode.AUTO),
            ],
            spacing=8,
        ),
        padding=12,
        border=ft.border.all(1, ft.Colors.GREY_300),
        border_radius=8,
    )

    log_texto = ft.TextField(
        value="",
        multiline=True,
        read_only=True,
        min_lines=8,
        max_lines=14,
        text_style=ft.TextStyle(size=max(DEFAULT_FONT_SIZE - 1, 10)),
    )
    logs_tile = ft.ExpansionTile(
        title=ft.Text("Logs principais", size=DEFAULT_FONT_SIZE + 1, weight="bold"),
        subtitle=ft.Text("Eventos recentes; o detalhamento completo é salvo nos arquivos XLSX."),
        controls=[ft.Container(content=log_texto, padding=10)],
    )

    def atualizar_botoes() -> None:
        em_execucao = bool(estado["executando_varredura"] or estado["executando_redistribuicao"])
        btn_varrer.disabled = em_execucao
        input_usuarios.disabled = em_execucao or estado["resultado_varredura"] is not None
        btn_parar_varredura.visible = estado["executando_varredura"]
        btn_parar_varredura.disabled = not estado["executando_varredura"]
        btn_parar_execucao.visible = estado["executando_redistribuicao"]
        btn_parar_execucao.disabled = not estado["executando_redistribuicao"]
        btn_redistribuir.disabled = em_execucao or not any(
            bool(cb.value) and not cb.disabled for cb in estado["checkboxes"].values()
        )
        btn_selecionar_todos.disabled = em_execucao or not estado["checkboxes"]
        btn_desmarcar_todos.disabled = em_execucao or not estado["checkboxes"]
        btn_limpar.disabled = em_execucao

    def atualizar_selecao(e=None) -> None:
        atualizar_botoes()
        page.update()

    def preencher_resultado_varredura(resultado: Dict[str, Any]) -> None:
        coluna_usuarios.controls.clear()
        estado["checkboxes"] = {}
        resumo = resultado.get("resumo_usuarios", pd.DataFrame())
        for _, row in resumo.iterrows():
            usuario = str(row.get("UsuarioPostIt") or "")
            total = int(row.get("TotalEncontrado") or 0)
            elegiveis = int(row.get("TotalElegivel") or 0)
            inelegiveis = int(row.get("TotalInelegivel") or 0)
            valor = float(row.get("ValorOriginarioElegivel") or 0)
            checkbox = ft.Checkbox(
                label=usuario,
                value=False,
                disabled=elegiveis <= 0,
                on_change=atualizar_selecao,
            )
            estado["checkboxes"][usuario] = checkbox
            coluna_usuarios.controls.append(
                ft.Container(
                    content=ft.Row(
                        [
                            ft.Container(content=checkbox, width=360),
                            ft.Text(f"Encontrados: {total}", width=120),
                            ft.Text(f"Elegíveis: {elegiveis}", width=110, weight="bold"),
                            ft.Text(f"Inelegíveis: {inelegiveis}", width=115),
                            ft.Text(f"Valor: R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", "."), width=155),
                        ],
                        wrap=True,
                        spacing=6,
                        run_spacing=4,
                    ),
                    padding=8,
                    border=ft.border.all(1, ft.Colors.GREY_300),
                    border_radius=7,
                )
            )
        painel_usuarios.visible = True

        creditos = resultado.get("creditos", pd.DataFrame())
        tabela_preview.rows.clear()
        for _, row in creditos.head(LIMITE_PREVIEW).iterrows():
            valor = row.get("ValorOriginario", "")
            try:
                valor_txt = f"R$ {float(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            except Exception:
                valor_txt = str(valor or "")
            elegivel = bool(row.get("Elegivel"))
            tabela_preview.rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(row.get("UsuarioPostItConsulta") or ""), size=10)),
                        ft.DataCell(ft.Text(str(row.get("CreditoID") or ""), size=10)),
                        ft.DataCell(ft.Text(str(row.get("NumeroCreditoSistemaOriginario") or ""), size=10)),
                        ft.DataCell(ft.Text(str(row.get("DevedorNome") or "")[:45], size=10)),
                        ft.DataCell(ft.Text(valor_txt, size=10)),
                        ft.DataCell(
                            ft.Text(
                                "Sim" if elegivel else "Não",
                                size=10,
                                color=ft.Colors.GREEN_700 if elegivel else ft.Colors.RED_700,
                                weight="bold",
                            )
                        ),
                    ]
                )
            )
        txt_preview.value = (
            f"Exibindo {min(len(creditos), LIMITE_PREVIEW)} de {len(creditos)} crédito(s). "
            "Consulte o snapshot XLSX para o conjunto completo e os motivos de inelegibilidade."
        )
        txt_preview.visible = True
        container_preview.visible = True
        btn_abrir_snapshot.visible = bool(estado["caminho_snapshot"])
        atualizar_botoes()

    def progresso_varredura(dados: Dict[str, Any]) -> None:
        percentual = float(dados.get("percentual", 0) or 0)
        barra_varredura.value = max(0, min(percentual / 100, 1))
        txt_varredura_percentual.value = f"{percentual:.1f}%".replace(".", ",")
        txt_varredura_status.value = str(dados.get("status") or "")
        txt_varredura_usuarios.value = f"{dados.get('usuarios_processados', 0)} / {dados.get('usuarios_total', 0)}"
        txt_varredura_creditos.value = str(dados.get("creditos_encontrados", 0))
        try:
            page.update()
        except Exception:
            pass

    def progresso_execucao(dados: Dict[str, Any]) -> None:
        percentual = float(dados.get("percentual", 0) or 0)
        barra_execucao.value = max(0, min(percentual / 100, 1))
        txt_execucao_percentual.value = f"{percentual:.1f}%".replace(".", ",")
        txt_execucao_status.value = str(dados.get("status") or "")
        txt_execucao_processados.value = f"{dados.get('processados', 0)} / {dados.get('total', 0)}"
        txt_execucao_sucessos.value = str(dados.get("sucessos", 0))
        txt_execucao_erros.value = str(dados.get("erros", 0))
        txt_execucao_ignorados.value = str(dados.get("ignorados", 0))
        txt_execucao_previsao.value = str(dados.get("previsao_termino") or "Calculando...")
        txt_execucao_restante.value = str(dados.get("tempo_restante") or "Calculando...")
        txt_execucao_decorrido.value = str(dados.get("tempo_decorrido") or "00:00:00")
        try:
            page.update()
        except Exception:
            pass

    def iniciar_varredura(e=None) -> None:
        try:
            usuarios = normalizar_usuarios_postit(input_usuarios.value or "")
        except Exception as ex:
            mostrar_alerta(ft, page, "Usuários inválidos", str(ex), tipo="error")
            return

        estado["executando_varredura"] = True
        estado["stop_event_varredura"] = threading.Event()
        estado["resultado_varredura"] = None
        estado["resultado_execucao"] = None
        estado["caminho_snapshot"] = None
        estado["caminho_resultado"] = None
        estado["checkboxes"] = {}
        painel_varredura.visible = True
        painel_usuarios.visible = False
        container_preview.visible = False
        painel_execucao.visible = False
        txt_snapshot.visible = False
        txt_resultado.visible = False
        txt_status_geral.value = "Executando varredura sem alterar créditos..."
        eventos.clear()
        registrar_log(f"🔎 Varredura iniciada para {len(usuarios)} usuário(s).")
        atualizar_botoes()
        bloquear()
        page.update()

        def worker():
            controle_refresh = None
            try:
                token = obter_token()
                if estado["stop_event_varredura"].is_set():
                    raise RuntimeError("Varredura interrompida durante o login.")
                controle_refresh = refresh_token_periodicamente(
                    intervalo_refresh_min=50,
                    intervalo_ping_min=5,
                )
                estado["refresh_controle"] = controle_refresh
                resultado = executar_varredura_redistribuicao(
                    usuarios_postit=usuarios,
                    token=token,
                    stop_event=estado["stop_event_varredura"],
                    log=registrar_log,
                    progresso=progresso_varredura,
                )
                estado["resultado_varredura"] = resultado
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                caminho = os.path.join(
                    pasta_saida,
                    f"Redistribuicao_Creditos_Snapshot_{timestamp}.xlsx",
                )
                exportar_snapshot_varredura(caminho, resultado)
                estado["caminho_snapshot"] = caminho
                txt_snapshot.value = f"📄 Snapshot salvo: {caminho}"
                txt_snapshot.visible = True
                preencher_resultado_varredura(resultado)
                txt_status_geral.value = (
                    f"Varredura concluída: {resultado.get('total_creditos', 0)} encontrado(s), "
                    f"{resultado.get('total_elegiveis', 0)} elegível(is). Revise o XLSX antes de redistribuir."
                )
                registrar_log(
                    f"📊 Snapshot concluído. Elegíveis: {resultado.get('total_elegiveis', 0)}; "
                    f"inelegíveis: {resultado.get('total_inelegiveis', 0)}."
                )
                btn_abrir_snapshot.visible = True
            except Exception as ex:
                registrar_log(f"❌ Falha na varredura: {ex}")
                txt_status_geral.value = f"Falha na varredura: {ex}"
                mostrar_alerta(
                    ft,
                    page,
                    "Falha na varredura",
                    f"{ex}\n\n{traceback.format_exc()[-1800:]}",
                    tipo="error",
                )
            finally:
                try:
                    parar_refresh_token_periodico(controle_refresh)
                except Exception:
                    pass
                estado["refresh_controle"] = None
                estado["executando_varredura"] = False
                atualizar_botoes()
                desbloquear(
                    status_execucao="interrompido" if estado["stop_event_varredura"].is_set() else "sucesso",
                    quantidade=(estado.get("resultado_varredura") or {}).get("total_creditos"),
                    detalhes={"modulo": "redistribuicao_creditos", "fase": "varredura"},
                )
                try:
                    page.update()
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def parar_varredura(e=None) -> None:
        evento = estado.get("stop_event_varredura")
        if evento:
            evento.set()
        registrar_log("🛑 Parada da varredura solicitada. Fechando navegadores abertos pelo login.")
        try:
            encerrar_navegadores_super_sapiens(log=registrar_log)
        except Exception:
            pass
        btn_parar_varredura.disabled = True
        page.update()

    def selecionar_todos(e=None) -> None:
        for checkbox in estado["checkboxes"].values():
            if not checkbox.disabled:
                checkbox.value = True
        atualizar_selecao()

    def desmarcar_todos(e=None) -> None:
        for checkbox in estado["checkboxes"].values():
            checkbox.value = False
        atualizar_selecao()

    def usuarios_selecionados():
        return [
            usuario
            for usuario, checkbox in estado["checkboxes"].items()
            if bool(checkbox.value) and not checkbox.disabled
        ]

    def abrir_confirmacao_redistribuicao(e=None) -> None:
        resultado_varredura = estado.get("resultado_varredura")
        if not resultado_varredura:
            mostrar_alerta(ft, page, "Varredura necessária", "Execute a varredura antes de redistribuir.", tipo="warning")
            return
        data_varredura = resultado_varredura.get("data_hora_varredura")
        if not isinstance(data_varredura, datetime) or datetime.now() - data_varredura > timedelta(minutes=VALIDADE_VARREDURA_MINUTOS):
            mostrar_alerta(
                ft,
                page,
                "Snapshot expirado",
                f"A varredura tem validade operacional de {VALIDADE_VARREDURA_MINUTOS} minutos. "
                "Execute uma nova varredura para revalidar o conjunto.",
                tipo="warning",
            )
            return
        selecionados = usuarios_selecionados()
        if not selecionados:
            mostrar_alerta(ft, page, "Seleção necessária", "Selecione ao menos um usuário com créditos elegíveis.", tipo="warning")
            return
        creditos = resultado_varredura.get("creditos", pd.DataFrame())
        chaves = {usuario.casefold() for usuario in selecionados}
        usuarios_normalizados = creditos["UsuarioPostItConsulta"].apply(
            lambda valor: str(valor or "").casefold()
        )
        total = len(
            creditos[
                usuarios_normalizados.isin(chaves)
                & creditos["Elegivel"].fillna(False).astype(bool)
            ]
        )
        if total <= 0:
            mostrar_alerta(ft, page, "Sem créditos elegíveis", "A seleção não possui créditos elegíveis.", tipo="warning")
            return

        input_confirmacao = ft.TextField(
            label=f"Digite {PALAVRA_CONFIRMACAO_REDISTRIBUICAO}",
            hint_text=PALAVRA_CONFIRMACAO_REDISTRIBUICAO,
            autofocus=True,
        )
        chk_ciencia = ft.Checkbox(
            label=(
                "Declaro que revisei o snapshot XLSX e compreendo que, após o PATCH, "
                "o crédito poderá deixar de estar acessível nesta fila."
            ),
            value=False,
        )
        btn_avancar = ft.ElevatedButton(
            "Confirmar e redistribuir",
            icon=ft.Icons.WARNING_AMBER,
            bgcolor=ft.Colors.RED_800,
            color=ft.Colors.WHITE,
            disabled=True,
        )
        dialogo = ft.AlertDialog(
            modal=True,
            title=ft.Text("Confirmação de operação irreversível"),
            content=ft.Container(
                width=760,
                content=ft.Column(
                    [
                        ft.Container(
                            content=ft.Text(
                                "ATENÇÃO: nenhuma alteração foi realizada durante a varredura. "
                                "Ao confirmar, será feita uma revalidação individual e, somente se o crédito "
                                "ainda estiver na unidade/status/postIt esperados, será executado o PATCH.",
                                weight="bold",
                                color=ft.Colors.RED_800,
                            ),
                            padding=12,
                            bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.RED),
                            border=ft.border.all(1, ft.Colors.RED_300),
                            border_radius=8,
                        ),
                        ft.Text(f"Usuários selecionados ({len(selecionados)}):", weight="bold"),
                        ft.Text("\n".join(f"• {u}" for u in selecionados), selectable=True),
                        ft.Text(f"Total máximo de créditos elegíveis: {total}", size=16, weight="bold"),
                        ft.Text(
                            f"Origem: unidade {UNIDADE_ORIGEM_ID} | Destino: unidade {UNIDADE_DESTINO_ID}\n"
                            f"Status exigido antes do PATCH: {STATUS_ALVO}",
                            selectable=True,
                        ),
                        chk_ciencia,
                        input_confirmacao,
                    ],
                    spacing=12,
                    scroll=ft.ScrollMode.AUTO,
                    height=470,
                ),
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda _: _fechar_dialogo(page, dialogo)),
                btn_avancar,
            ],
        )

        def validar_confirmacao(e=None):
            btn_avancar.disabled = not (
                confirmacao_redistribuicao_valida(input_confirmacao.value)
                and bool(chk_ciencia.value)
            )
            page.update()

        def confirmar(e=None):
            if btn_avancar.disabled:
                return
            _fechar_dialogo(page, dialogo)
            iniciar_redistribuicao(selecionados)

        input_confirmacao.on_change = validar_confirmacao
        chk_ciencia.on_change = validar_confirmacao
        btn_avancar.on_click = confirmar
        _abrir_dialogo(page, dialogo)

    def iniciar_redistribuicao(selecionados) -> None:
        resultado_varredura = estado["resultado_varredura"]
        estado["executando_redistribuicao"] = True
        estado["stop_event_execucao"] = threading.Event()
        painel_execucao.visible = True
        txt_resultado.visible = False
        btn_abrir_resultado.visible = False
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        estado["checkpoint_path"] = os.path.join(
            pasta_saida,
            f"Redistribuicao_Creditos_Checkpoint_{timestamp}.jsonl",
        )
        estado["caminho_resultado"] = os.path.join(
            pasta_saida,
            f"Redistribuicao_Creditos_Resultado_{timestamp}.xlsx",
        )
        registrar_log(
            f"⚠️ Redistribuição iniciada para {len(selecionados)} usuário(s). "
            f"Checkpoint: {estado['checkpoint_path']}"
        )
        txt_status_geral.value = "Redistribuição em andamento. Cada crédito será revalidado antes do PATCH."
        atualizar_botoes()
        bloquear()
        page.update()

        def worker():
            controle_refresh = None
            resultado = None
            try:
                token = obter_token()
                if estado["stop_event_execucao"].is_set():
                    raise RuntimeError("Redistribuição interrompida durante o login.")
                controle_refresh = refresh_token_periodicamente(
                    intervalo_refresh_min=50,
                    intervalo_ping_min=5,
                )
                estado["refresh_controle"] = controle_refresh
                resultado = executar_redistribuicao_creditos(
                    df_creditos_varredura=resultado_varredura["creditos"],
                    usuarios_selecionados=selecionados,
                    token=token,
                    snapshot_hash_esperado=resultado_varredura["snapshot_hash"],
                    confirmacao_explicita=True,
                    stop_event=estado["stop_event_execucao"],
                    log=registrar_log,
                    progresso=progresso_execucao,
                    checkpoint_path=estado["checkpoint_path"],
                )
                estado["resultado_execucao"] = resultado
                exportar_resultado_redistribuicao(
                    estado["caminho_resultado"],
                    resultado,
                    resultado_varredura,
                )
                txt_resultado.value = f"📄 Resultado salvo: {estado['caminho_resultado']}"
                txt_resultado.visible = True
                btn_abrir_resultado.visible = True
                txt_status_geral.value = (
                    f"Redistribuição concluída: {resultado.get('total_sucessos', 0)} sucesso(s), "
                    f"{resultado.get('total_erros', 0)} erro(s), "
                    f"{resultado.get('total_ignorados', 0)} ignorado(s) após revalidação."
                )
                registrar_log(
                    f"🏁 Execução finalizada. Sucessos: {resultado.get('total_sucessos', 0)}; "
                    f"erros: {resultado.get('total_erros', 0)}; "
                    f"ignorados: {resultado.get('total_ignorados', 0)}."
                )
            except Exception as ex:
                registrar_log(f"❌ Falha na redistribuição: {ex}")
                txt_status_geral.value = f"Falha na redistribuição: {ex}"
                mostrar_alerta(
                    ft,
                    page,
                    "Falha na redistribuição",
                    f"{ex}\n\nConsulte também o checkpoint JSONL em:\n{estado.get('checkpoint_path')}\n\n"
                    f"{traceback.format_exc()[-1600:]}",
                    tipo="error",
                )
            finally:
                # Se a rotina retornou normalmente, inclusive por parada, o XLSX parcial já é gerado.
                if resultado is not None and not os.path.exists(estado["caminho_resultado"]):
                    try:
                        exportar_resultado_redistribuicao(
                            estado["caminho_resultado"],
                            resultado,
                            resultado_varredura,
                        )
                        txt_resultado.value = f"📄 Resultado parcial salvo: {estado['caminho_resultado']}"
                        txt_resultado.visible = True
                        btn_abrir_resultado.visible = True
                    except Exception as ex_export:
                        registrar_log(f"⚠️ Falha ao gerar XLSX parcial: {ex_export}")
                try:
                    parar_refresh_token_periodico(controle_refresh)
                except Exception:
                    pass
                estado["refresh_controle"] = None
                estado["executando_redistribuicao"] = False
                atualizar_botoes()
                desbloquear(
                    status_execucao=(
                        "interrompido"
                        if estado["stop_event_execucao"].is_set()
                        else ("erro" if resultado is None else "sucesso")
                    ),
                    quantidade=(resultado or {}).get("total_processados"),
                    detalhes={"modulo": "redistribuicao_creditos", "fase": "patch"},
                )
                try:
                    page.update()
                except Exception:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def parar_execucao(e=None) -> None:
        evento = estado.get("stop_event_execucao")
        if evento:
            evento.set()
        registrar_log(
            "🛑 Parada solicitada. O crédito cuja requisição já foi enviada será registrado; "
            "nenhum novo crédito será iniciado."
        )
        try:
            encerrar_navegadores_super_sapiens(log=registrar_log)
        except Exception:
            pass
        btn_parar_execucao.disabled = True
        page.update()

    def abrir_snapshot(e=None) -> None:
        try:
            _abrir_caminho(estado.get("caminho_snapshot"))
        except Exception as ex:
            mostrar_alerta(ft, page, "Abrir snapshot", str(ex), tipo="error")

    def abrir_resultado(e=None) -> None:
        try:
            _abrir_caminho(estado.get("caminho_resultado"))
        except Exception as ex:
            mostrar_alerta(ft, page, "Abrir resultado", str(ex), tipo="error")

    def abrir_pasta(e=None) -> None:
        try:
            _abrir_caminho(pasta_saida)
        except Exception as ex:
            mostrar_alerta(ft, page, "Abrir pasta", str(ex), tipo="error")

    def limpar(e=None) -> None:
        if estado["executando_varredura"] or estado["executando_redistribuicao"]:
            return
        estado.update(
            {
                "resultado_varredura": None,
                "resultado_execucao": None,
                "caminho_snapshot": None,
                "caminho_resultado": None,
                "checkpoint_path": None,
                "checkboxes": {},
            }
        )
        input_usuarios.disabled = False
        painel_varredura.visible = False
        painel_execucao.visible = False
        painel_usuarios.visible = False
        container_preview.visible = False
        btn_abrir_snapshot.visible = False
        btn_abrir_resultado.visible = False
        txt_snapshot.visible = False
        txt_resultado.visible = False
        txt_status_geral.value = "Aguardando a varredura inicial."
        eventos.clear()
        log_texto.value = ""
        atualizar_botoes()
        page.update()

    def abrir_entenda(e=None) -> None:
        dialogo = ft.AlertDialog(
            modal=True,
            title=ft.Text("Redistribuir Créditos — regras e proteções"),
            content=ft.Container(
                width=820,
                content=ft.Column(
                    [
                        ft.Text("1. Varredura sem alteração", weight="bold", size=15),
                        ft.Text(
                            f"Consulta créditos da unidade {UNIDADE_ORIGEM_ID}, no status {STATUS_ALVO}, "
                            "filtrados pelo texto do postIt de cada usuário. A paginação coleta todo o conjunto."
                        ),
                        ft.Text("2. Elegibilidade", weight="bold", size=15),
                        ft.Text(
                            "O crédito precisa ter ID válido, permanecer associado ao usuário consultado e não pode "
                            "aparecer para mais de um usuário. Duplicidades globais são bloqueadas."
                        ),
                        ft.Text("3. Snapshot obrigatório", weight="bold", size=15),
                        ft.Text(
                            "Antes de qualquer PATCH, é salvo um XLSX com resumo por usuário, créditos elegíveis, "
                            "inelegíveis, motivos, logs e hash do conjunto."
                        ),
                        ft.Text("4. Seleção e confirmação", weight="bold", size=15),
                        ft.Text(
                            f"Somente usuários marcados serão processados. A tela exige ciência expressa e a palavra "
                            f"{PALAVRA_CONFIRMACAO_REDISTRIBUICAO}. O snapshot expira em "
                            f"{VALIDADE_VARREDURA_MINUTOS} minutos."
                        ),
                        ft.Text("5. Revalidação imediatamente antes do PATCH", weight="bold", size=15),
                        ft.Text(
                            "Cada crédito é consultado novamente. Se unidade, status ou postIt mudaram, ele é ignorado "
                            "sem alteração e o motivo fica registrado."
                        ),
                        ft.Text("6. Redistribuição", weight="bold", size=15),
                        ft.Text(
                            f"O PATCH altera unidadeResponsavel para {UNIDADE_DESTINO_ID} e mantém "
                            "porCompetenciaTerritorial como nulo, conforme o código funcional fornecido."
                        ),
                        ft.Text("7. Falhas, bloqueios e ambiguidade", weight="bold", size=15),
                        ft.Text(
                            "401/403 acionam renovação de token. Bloqueios temporários têm retentativa controlada. "
                            "Após falha de conexão no PATCH, o sistema consulta o crédito antes de repetir; se não puder "
                            "confirmar o estado, classifica como ERRO_AMBIGUO e não repete automaticamente."
                        ),
                        ft.Text("8. Parada e auditoria", weight="bold", size=15),
                        ft.Text(
                            "A parada impede novos créditos. Cada resultado é persistido em checkpoint JSONL e o fluxo "
                            "gera XLSX final ou parcial com sucessos, erros, ignorados e não processados."
                        ),
                    ],
                    spacing=9,
                    scroll=ft.ScrollMode.AUTO,
                    height=560,
                ),
            ),
            actions=[ft.TextButton("Fechar", on_click=lambda _: _fechar_dialogo(page, dialogo))],
        )
        _abrir_dialogo(page, dialogo)

    btn_entenda.on_click = abrir_entenda
    btn_varrer.on_click = iniciar_varredura
    btn_parar_varredura.on_click = parar_varredura
    btn_abrir_snapshot.on_click = abrir_snapshot
    btn_selecionar_todos.on_click = selecionar_todos
    btn_desmarcar_todos.on_click = desmarcar_todos
    btn_redistribuir.on_click = abrir_confirmacao_redistribuicao
    btn_parar_execucao.on_click = parar_execucao
    btn_abrir_resultado.on_click = abrir_resultado
    btn_abrir_pasta.on_click = abrir_pasta
    btn_limpar.on_click = limpar

    cabecalho = ft.Row(
        [
            ft.Text(
                "Admin > Sapiens > Cadastro Sapiens > Redistribuir Créditos",
                size=10,
                weight="bold",
            )
        ],
        alignment=ft.MainAxisAlignment.CENTER,
    )

    bloco_principal = ft.Container(
        content=ft.Column(
            [
                ft.Text("🔁 Redistribuir Créditos", size=HEADING_FONT_SIZE, weight="bold"),
                ft.Row([btn_entenda], wrap=True, spacing=8),
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Text("Operação sensível e potencialmente irreversível", weight="bold", color=ft.Colors.RED_800),
                            ft.Text(
                                "A primeira etapa somente consulta e salva um snapshot. Nenhum PATCH é executado antes "
                                "da seleção dos usuários e da confirmação digitada."
                            ),
                        ],
                        spacing=4,
                    ),
                    padding=12,
                    border=ft.border.all(1, ft.Colors.RED_300),
                    border_radius=8,
                    bgcolor=ft.Colors.with_opacity(0.06, ft.Colors.RED),
                ),
                input_usuarios,
                ft.Row(
                    [
                        btn_varrer,
                        btn_parar_varredura,
                        btn_abrir_snapshot,
                        btn_redistribuir,
                        btn_parar_execucao,
                        btn_abrir_resultado,
                        btn_abrir_pasta,
                        btn_limpar,
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                txt_saida,
                txt_status_geral,
                txt_snapshot,
                txt_resultado,
            ],
            spacing=10,
        ),
        padding=15,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_500),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
    )

    return ft.Column(
        controls=[
            cabecalho,
            ft.Divider(),
            bloco_principal,
            painel_varredura,
            painel_usuarios,
            container_preview,
            painel_execucao,
            logs_tile,
        ],
        expand=True,
        spacing=10,
        scroll=ft.ScrollMode.AUTO,
    )
