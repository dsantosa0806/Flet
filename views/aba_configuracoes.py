from __future__ import annotations

import os
import subprocess

from views.home_components import close_dialog, format_bytes, open_dialog, page_header


def aba_configuracoes(
    ft,
    HEADING_FONT_SIZE,
    DEFAULT_FONT_SIZE,
    page,
    navegar,
    user_data,
    aplicar_tema=None,
):
    preferencias = user_data.preferences()
    storage = user_data.storage_info()

    dropdown_tema = ft.Dropdown(
        label="Tema da aplicação",
        width=250,
        value=preferencias.get("tema", "light"),
        options=[
            ft.dropdown.Option(key="light", text="Claro"),
            ft.dropdown.Option(key="dark", text="Escuro"),
        ],
    )
    switch_ultima_tela = ft.Switch(
        label="Abrir automaticamente a última tela utilizada",
        value=bool(preferencias.get("abrir_ultima_tela", False)),
    )
    switch_estatisticas = ft.Switch(
        label="Mostrar estatísticas na tela inicial",
        value=bool(preferencias.get("mostrar_estatisticas", True)),
    )
    input_recentes = ft.TextField(
        label="Quantidade de itens recentes",
        value=str(preferencias.get("quantidade_recentes", 8)),
        width=250,
        keyboard_type=ft.KeyboardType.NUMBER,
    )
    input_retencao = ft.TextField(
        label="Retenção do histórico em dias",
        value=str(preferencias.get("periodo_historico_dias", 90)),
        width=250,
        keyboard_type=ft.KeyboardType.NUMBER,
    )
    input_limite = ft.TextField(
        label="Limite máximo de eventos",
        value=str(preferencias.get("limite_eventos", 20000)),
        width=250,
        keyboard_type=ft.KeyboardType.NUMBER,
    )

    status = ft.Text("", visible=False, size=DEFAULT_FONT_SIZE)

    def show_status(message: str, success=True):
        status.value = message
        status.visible = True
        status.color = ft.Colors.GREEN_700 if success else ft.Colors.RED_700
        page.update()

    def save_preferences(e=None):
        try:
            recent = max(3, min(int(input_recentes.value or 8), 30))
            retention = max(1, min(int(input_retencao.value or 90), 3650))
            max_events = max(500, min(int(input_limite.value or 20000), 500000))
            theme = "dark" if dropdown_tema.value == "dark" else "light"

            user_data.update_preferences(
                tema=theme,
                abrir_ultima_tela=bool(switch_ultima_tela.value),
                mostrar_estatisticas=bool(switch_estatisticas.value),
                quantidade_recentes=recent,
                periodo_historico_dias=retention,
                limite_eventos=max_events,
            )
            user_data.cleanup()
            if aplicar_tema:
                aplicar_tema(theme)
            show_status("Preferências salvas com sucesso.")
        except Exception as ex:
            show_status(f"Não foi possível salvar as preferências: {ex}", success=False)

    def open_folder(e=None):
        folder = user_data.data_dir
        try:
            if os.name == "nt":
                os.startfile(folder)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as ex:
            show_status(f"Não foi possível abrir a pasta: {ex}", success=False)

    def confirm_action(title: str, message: str, action, after=None):
        dialog = ft.AlertDialog(modal=True)

        def cancel(e=None):
            close_dialog(page, dialog)

        def confirm(e=None):
            close_dialog(page, dialog)
            try:
                action()
                if after:
                    after()
                show_status("Limpeza concluída. Os arquivos padrão foram recriados quando necessário.")
            except Exception as ex:
                show_status(f"Falha ao executar a limpeza: {ex}", success=False)

        dialog.title = ft.Text(title)
        dialog.content = ft.Text(message)
        dialog.actions = [
            ft.TextButton("Cancelar", on_click=cancel),
            ft.ElevatedButton(
                "Confirmar exclusão",
                icon=ft.Icons.DELETE_FOREVER,
                bgcolor=ft.Colors.RED_600,
                color=ft.Colors.WHITE,
                on_click=confirm,
            ),
        ]
        open_dialog(page, dialog)

    def delete_preferences(e=None):
        confirm_action(
            "Excluir arquivo de preferências",
            "O arquivo preferencias.json será removido e recriado com os valores padrão.",
            user_data.delete_preferences_file,
            after=lambda: aplicar_tema("light") if aplicar_tema else None,
        )

    def delete_favorites(e=None):
        confirm_action(
            "Excluir arquivo de favoritos",
            "Todos os atalhos favoritados serão removidos.",
            user_data.delete_favorites_file,
        )

    def delete_history(e=None):
        confirm_action(
            "Excluir arquivo de histórico",
            "O banco historico.db e seus arquivos auxiliares serão apagados. Esta ação não pode ser desfeita.",
            user_data.delete_history_file,
        )

    def delete_all(e=None):
        confirm_action(
            "Excluir todos os dados locais",
            "Preferências, favoritos e histórico serão apagados e recriados vazios. Esta ação não pode ser desfeita.",
            user_data.delete_all_files,
            after=lambda: aplicar_tema("light") if aplicar_tema else None,
        )

    storage_cards = ft.Row(
        [
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("Preferências", size=10, color=ft.Colors.GREY_600),
                        ft.Text(format_bytes(storage.get("preferencias_bytes")), weight="bold"),
                    ], spacing=1
                ),
                width=180, padding=10, border_radius=8, border=ft.border.all(1, ft.Colors.GREY_400),
            ),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("Favoritos", size=10, color=ft.Colors.GREY_600),
                        ft.Text(f"{storage.get('favoritos_quantidade', 0)} item(ns) • {format_bytes(storage.get('favoritos_bytes'))}", weight="bold"),
                    ], spacing=1
                ),
                width=220, padding=10, border_radius=8, border=ft.border.all(1, ft.Colors.GREY_400),
            ),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("Histórico", size=10, color=ft.Colors.GREY_600),
                        ft.Text(format_bytes(storage.get("historico_bytes")), weight="bold"),
                    ], spacing=1
                ),
                width=180, padding=10, border_radius=8, border=ft.border.all(1, ft.Colors.GREY_400),
            ),
        ],
        wrap=True,
        spacing=8,
    )

    return ft.Column(
        [
            page_header(
                ft,
                title="Configurações",
                subtitle="Preferências e gerenciamento dos dados locais da Home.",
                icon=ft.Icons.SETTINGS,
                heading_size=HEADING_FONT_SIZE,
                font_size=DEFAULT_FONT_SIZE,
                actions=[
                    ft.OutlinedButton(
                        "Histórico",
                        icon=ft.Icons.HISTORY,
                        on_click=lambda _: navegar("Home_Historico"),
                    )
                ],
            ),
            ft.Divider(),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("Preferências da aplicação", size=DEFAULT_FONT_SIZE + 2, weight="bold"),
                        ft.Row([dropdown_tema, input_recentes, input_retencao, input_limite], wrap=True, spacing=10, run_spacing=10),
                        switch_ultima_tela,
                        switch_estatisticas,
                        ft.Row([
                            ft.ElevatedButton(
                                "Salvar preferências",
                                icon=ft.Icons.SAVE,
                                bgcolor=ft.Colors.BLUE_700,
                                color=ft.Colors.WHITE,
                                on_click=save_preferences,
                            ),
                            status,
                        ], wrap=True),
                    ],
                    spacing=10,
                ),
                padding=14,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.BLUE_300),
                bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.BLUE),
            ),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text("Armazenamento local", size=DEFAULT_FONT_SIZE + 2, weight="bold"),
                                ft.OutlinedButton("Abrir pasta", icon=ft.Icons.FOLDER_OPEN, on_click=open_folder),
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        ft.Text(
                            storage.get("diretorio", ""),
                            size=max(10, DEFAULT_FONT_SIZE - 1),
                            color=ft.Colors.GREY_600,
                            selectable=True,
                        ),
                        storage_cards,
                    ], spacing=8
                ),
                padding=14,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_400),
            ),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("Excluir dados locais", size=DEFAULT_FONT_SIZE + 2, weight="bold", color=ft.Colors.RED_700),
                        ft.Text(
                            "As exclusões são confirmadas antes de serem executadas. Tokens, cookies e arquivos de saída das automações não fazem parte desta limpeza.",
                            size=DEFAULT_FONT_SIZE,
                            color=ft.Colors.GREY_600,
                        ),
                        ft.Row(
                            [
                                ft.OutlinedButton("Excluir preferências", icon=ft.Icons.TUNE, on_click=delete_preferences),
                                ft.OutlinedButton("Excluir favoritos", icon=ft.Icons.STAR_BORDER, on_click=delete_favorites),
                                ft.OutlinedButton("Excluir histórico", icon=ft.Icons.HISTORY_TOGGLE_OFF, on_click=delete_history),
                                ft.ElevatedButton(
                                    "Excluir todos os arquivos",
                                    icon=ft.Icons.DELETE_FOREVER,
                                    bgcolor=ft.Colors.RED_600,
                                    color=ft.Colors.WHITE,
                                    on_click=delete_all,
                                ),
                            ],
                            wrap=True,
                            spacing=8,
                            run_spacing=8,
                        ),
                    ], spacing=8
                ),
                padding=14,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.RED_300),
                bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.RED),
            ),
        ],
        expand=True,
        scroll=ft.ScrollMode.AUTO,
        spacing=12,
    )
