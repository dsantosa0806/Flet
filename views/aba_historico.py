from __future__ import annotations

from core.user_data import get_route
from views.home_components import format_datetime, format_duration, icon_from_name, page_header


_EVENT_LABELS = {
    "aplicacao_aberta": "Aplicação aberta",
    "aplicacao_fechada": "Aplicação fechada",
    "navegacao": "Tela acessada",
    "navegacao_bloqueada": "Navegação bloqueada",
    "acesso_negado": "Acesso negado",
    "execucao_iniciada": "Execução iniciada",
    "execucao_concluida": "Execução concluída",
    "favorito_adicionado": "Favorito adicionado",
    "favorito_removido": "Favorito removido",
    "preferencia_alterada": "Preferência alterada",
}


def aba_historico(
    ft,
    HEADING_FONT_SIZE,
    DEFAULT_FONT_SIZE,
    page,
    navegar,
    pode_acessar,
    user_data,
):
    eventos = user_data.events(limit=200)

    def status_color(status):
        if status == "erro":
            return ft.Colors.RED_600
        if status in ("sucesso", "concluido"):
            return ft.Colors.GREEN_700
        if status in ("negado", "bloqueado"):
            return ft.Colors.AMBER_800
        return ft.Colors.BLUE_700

    rows = []
    for event in eventos:
        destination = event.get("destino")
        route = get_route(destination)
        title = event.get("titulo") or route.title or "Aplicação"
        event_label = _EVENT_LABELS.get(event.get("tipo"), event.get("tipo", "Ação"))
        status = event.get("status") or "—"
        can_open = bool(destination and pode_acessar(destination))

        rows.append(
            ft.Container(
                content=ft.Row(
                    [
                        ft.Icon(icon_from_name(ft, route.icon), color=ft.Colors.BLUE_700, size=24),
                        ft.Column(
                            [
                                ft.Text(title, weight="bold", size=DEFAULT_FONT_SIZE),
                                ft.Text(
                                    f"{event_label}  •  {format_datetime(event.get('data_hora'))}",
                                    size=max(10, DEFAULT_FONT_SIZE - 1),
                                    color=ft.Colors.GREY_600,
                                ),
                            ],
                            spacing=1,
                            expand=True,
                        ),
                        ft.Container(
                            content=ft.Text(status.upper(), size=9, weight="bold", color=ft.Colors.WHITE),
                            bgcolor=status_color(status),
                            padding=ft.padding.symmetric(horizontal=8, vertical=3),
                            border_radius=12,
                        ),
                        ft.Text(
                            format_duration(event.get("duracao_ms")),
                            width=70,
                            size=10,
                            color=ft.Colors.GREY_600,
                        ),
                        ft.IconButton(
                            icon=ft.Icons.OPEN_IN_NEW,
                            tooltip="Abrir funcionalidade",
                            disabled=not can_open,
                            on_click=(lambda e, d=destination: navegar(d)) if can_open else None,
                        ),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=8,
                ),
                padding=10,
                border_radius=8,
                border=ft.border.all(1, ft.Colors.GREY_400),
                bgcolor=ft.Colors.with_opacity(0.02, ft.Colors.ON_SURFACE),
            )
        )

    if not rows:
        rows = [
            ft.Container(
                content=ft.Column(
                    [
                        ft.Icon(ft.Icons.HISTORY, size=50, color=ft.Colors.GREY_500),
                        ft.Text("Nenhuma atividade registrada.", weight="bold"),
                    ],
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                padding=30,
                alignment=ft.alignment.center,
            )
        ]

    return ft.Column(
        [
            page_header(
                ft,
                title="Histórico de atividades",
                subtitle="Últimas 200 ações funcionais registradas localmente.",
                icon=ft.Icons.HISTORY,
                heading_size=HEADING_FONT_SIZE,
                font_size=DEFAULT_FONT_SIZE,
                actions=[
                    ft.OutlinedButton(
                        "Configurações",
                        icon=ft.Icons.SETTINGS,
                        on_click=lambda _: navegar("Home_Configuracoes"),
                    )
                ],
            ),
            ft.Divider(),
            ft.Column(rows, spacing=6),
        ],
        expand=True,
        scroll=ft.ScrollMode.AUTO,
        spacing=10,
    )
