from __future__ import annotations

from datetime import datetime
from pathlib import Path

from services.integracao.database import RepositorioNupsCadastrados
from services.integracao.paths import INTEGRACAO_DATA_DIR, garantir_estrutura
from utils.popups import mostrar_alerta


def _abrir_dialogo(page, dialogo) -> None:
    try:
        page.open(dialogo)
    except Exception:
        page.dialog = dialogo
        dialogo.open = True
        page.update()


def _fechar_dialogo(page, dialogo) -> None:
    try:
        page.close(dialogo)
    except Exception:
        dialogo.open = False
        page.update()


def aba_admin_sapiens_integracao_nups(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear=None,
    desbloquear=None,
):
    """Consulta e manutenção do banco de NUPs cadastrados."""

    caminhos = garantir_estrutura()
    repositorio = RepositorioNupsCadastrados()

    txt_quantidade = ft.Text("0", size=DEFAULT_FONT_SIZE + 8, weight="bold")
    txt_status = ft.Text(
        "Exibindo os registros mais recentes.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
    )
    input_busca = ft.TextField(
        label="Pesquisar por NUP ou AUTO",
        width=330,
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    dropdown_limite = ft.Dropdown(
        label="Registros exibidos",
        width=170,
        value="10",
        options=[
            ft.dropdown.Option("10"),
            ft.dropdown.Option("25"),
            ft.dropdown.Option("50"),
            ft.dropdown.Option("100"),
        ],
    )

    tabela = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("NUP")),
            ft.DataColumn(ft.Text("Crédito ID")),
            ft.DataColumn(ft.Text("Número crédito")),
            ft.DataColumn(ft.Text("AUTO")),
            ft.DataColumn(ft.Text("Cadastrado em")),
        ],
        rows=[],
        column_spacing=16,
        data_row_max_height=52,
    )

    def atualizar(e=None):
        try:
            total = repositorio.quantidade()
            limite = int(dropdown_limite.value or 10)
            busca = str(input_busca.value or "").strip()
            registros = repositorio.listar(limite=limite, busca=busca)

            txt_quantidade.value = f"{total:,}".replace(",", ".")
            txt_status.value = (
                f"{len(registros)} registro(s) exibido(s)"
                + (f" para a busca '{busca}'." if busca else " entre os mais recentes.")
            )
            tabela.rows.clear()
            for item in registros:
                cadastrado_em = str(item.get("cadastrado_em") or "")
                if "T" in cadastrado_em:
                    cadastrado_em = cadastrado_em.replace("T", " ")
                tabela.rows.append(
                    ft.DataRow(
                        cells=[
                            ft.DataCell(ft.Text(item.get("nup_formatado", ""), size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(ft.Text(str(item.get("credito_id") or ""), size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(ft.Text(str(item.get("numero_credito") or ""), size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(ft.Text(str(item.get("numero_auto") or ""), size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(ft.Text(cadastrado_em, size=DEFAULT_FONT_SIZE)),
                        ]
                    )
                )
            page.update()
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro ao consultar NUPs", str(ex), tipo="error")

    def criar_backup(e=None):
        try:
            backup_dir = Path(INTEGRACAO_DATA_DIR) / "backups"
            backup = backup_dir / f"nups_cadastrados_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.sqlite3"
            repositorio.backup(backup)
            mostrar_alerta(
                ft,
                page,
                "Backup criado",
                f"O banco de NUPs foi copiado para:\n{backup}",
                tipo="success",
            )
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro ao criar backup", str(ex), tipo="error")

    def limpar_banco(e=None):
        dialogo = ft.AlertDialog(modal=True)
        campo = ft.TextField(label="Digite LIMPAR NUPS para confirmar", width=360)

        def fechar(ev=None):
            _fechar_dialogo(page, dialogo)

        def confirmar(ev=None):
            if str(campo.value or "").strip().upper() != "LIMPAR NUPS":
                mostrar_alerta(
                    ft,
                    page,
                    "Confirmação inválida",
                    "Digite exatamente LIMPAR NUPS.",
                    tipo="error",
                )
                return
            try:
                backup_dir = Path(INTEGRACAO_DATA_DIR) / "backups"
                backup = backup_dir / f"nups_cadastrados_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.sqlite3"
                repositorio.backup(backup)
                removidos = repositorio.limpar()
                fechar()
                atualizar()
                mostrar_alerta(
                    ft,
                    page,
                    "Banco de NUPs limpo",
                    f"{removidos} NUP(s) removido(s). Backup automático:\n{backup}",
                    tipo="success",
                )
            except Exception as ex:
                mostrar_alerta(ft, page, "Erro", str(ex), tipo="error")

        dialogo.title = ft.Text("Limpar banco local de NUPs")
        dialogo.content = ft.Column(
            [
                ft.Text(
                    "Esta operação remove o histórico usado para bloquear duplicidades. "
                    "Um backup será criado automaticamente antes da limpeza.",
                    size=DEFAULT_FONT_SIZE,
                ),
                campo,
            ],
            tight=True,
            spacing=8,
        )
        dialogo.actions = [
            ft.TextButton("Cancelar", on_click=fechar),
            ft.ElevatedButton(
                "Criar backup e limpar",
                bgcolor=ft.Colors.RED_700,
                color=ft.Colors.WHITE,
                on_click=confirmar,
            ),
        ]
        _abrir_dialogo(page, dialogo)

    def abrir_entenda_mais(e=None):
        dialogo = ft.AlertDialog(modal=True)

        def fechar(ev=None):
            _fechar_dialogo(page, dialogo)

        dialogo.title = ft.Text("Entenda Mais — Banco de NUPs cadastrados")
        dialogo.content = ft.Container(
            width=680,
            content=ft.Column(
                [
                    ft.Text(
                        "Este banco SQLite impede que um NUP já cadastrado seja enviado novamente para a aba "
                        "Apto Cadastro Sapiens Div.",
                        size=DEFAULT_FONT_SIZE,
                    ),
                    ft.Text(
                        "• Apenas cadastros concluídos com sucesso no Sapiens são inseridos automaticamente.\n"
                        "• A base histórica importada anteriormente também permanece disponível.\n"
                        "• A consulta abaixo permite localizar NUPs e AUTOs já registrados.\n"
                        "• O backup cria uma cópia completa do banco sem interromper a utilização.\n"
                        "• A limpeza remove o bloqueio de duplicidades e deve ser usada somente em manutenção controlada.",
                        size=DEFAULT_FONT_SIZE,
                        selectable=True,
                    ),
                    ft.Container(
                        content=ft.Text(
                            "Durante a classificação, um NUP localizado nesta base é enviado para Pendente para Cadastro, "
                            "e não para a aba de aptos.",
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                        ),
                        padding=10,
                        border_radius=8,
                        bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.BLUE),
                        border=ft.border.all(1, ft.Colors.BLUE_300),
                    ),
                ],
                tight=True,
                spacing=10,
            ),
        )
        dialogo.actions = [ft.TextButton("Fechar", on_click=fechar)]
        _abrir_dialogo(page, dialogo)

    input_busca.on_submit = atualizar
    dropdown_limite.on_change = atualizar

    cabecalho = ft.Container(
        content=ft.Row(
            [
                ft.Column(
                    [
                        ft.Text(
                            "Banco de NUPs cadastrados",
                            size=HEADING_FONT_SIZE,
                            weight="bold",
                        ),
                        ft.Text(
                            "Consulte, faça backup e mantenha a base usada para impedir cadastros duplicados.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Text(caminhos["banco_nups"], size=10, selectable=True),
                    ],
                    spacing=3,
                    expand=True,
                ),
                ft.Column(
                    [
                        ft.Text("NUPs cadastrados", size=DEFAULT_FONT_SIZE, color=ft.Colors.GREY_700),
                        txt_quantidade,
                    ],
                    horizontal_alignment=ft.CrossAxisAlignment.END,
                    spacing=2,
                ),
            ],
            vertical_alignment=ft.CrossAxisAlignment.START,
        ),
        padding=12,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.RED_200),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.RED),
    )

    acoes = ft.Row(
        [
            ft.OutlinedButton("Atualizar", icon=ft.Icons.REFRESH, on_click=atualizar),
            ft.OutlinedButton("Criar backup", icon=ft.Icons.BACKUP_OUTLINED, on_click=criar_backup),
            ft.ElevatedButton(
                "Limpar banco de NUPs",
                icon=ft.Icons.DELETE_SWEEP_OUTLINED,
                bgcolor=ft.Colors.RED_700,
                color=ft.Colors.WHITE,
                on_click=limpar_banco,
            ),
            ft.OutlinedButton(
                "Entenda Mais",
                icon=ft.Icons.INFO_OUTLINE,
                on_click=abrir_entenda_mais,
            ),
        ],
        wrap=True,
        spacing=8,
        run_spacing=8,
    )

    consulta = ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        input_busca,
                        dropdown_limite,
                        ft.ElevatedButton("Pesquisar", icon=ft.Icons.SEARCH, on_click=atualizar),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                txt_status,
                ft.Container(
                    content=ft.Row([tabela], scroll=ft.ScrollMode.AUTO),
                    border_radius=8,
                ),
            ],
            spacing=10,
            tight=True,
        ),
        padding=12,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_400),
    )

    atualizar()

    return ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text(
                            "Admin > Sapiens > Integração > Configurações > Banco de NUPs",
                            size=10,
                            weight="bold",
                        )
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                ),
                ft.Divider(height=1),
                cabecalho,
                acoes,
                consulta,
            ],
            spacing=8,
            tight=True,
        )
    )
