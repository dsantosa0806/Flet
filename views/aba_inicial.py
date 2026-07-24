from __future__ import annotations

from requests_data.requisicoes_version import verificar_versao
from config import current_version

from core.user_data import get_route
from views.home_components import format_datetime, page_header, route_card, stat_card


VERSAO_LOCAL = current_version


def aba_inicial(
    ft,
    HEADING_FONT_SIZE,
    DEFAULT_FONT_SIZE,
    page,
    navegar=None,
    perfil_atual=None,
    pode_acessar=None,
    user_data=None,
):
    navegar = navegar or (lambda destino: None)
    pode_acessar = pode_acessar or (lambda destino: True)

    preferencias = user_data.preferences() if user_data else {}
    favoritos = user_data.favorites(allowed=pode_acessar) if user_data else []
    recentes = user_data.recent_destinations(allowed=pode_acessar) if user_data else []
    resumo = user_data.summary() if user_data else {}

    # A Home não deve sugerir a própria Home como "continuar".
    recentes_funcionais = [
        item for item in recentes
        if get_route(item.get("destino")).favorite_allowed
    ]
    ultimo = recentes_funcionais[0] if recentes_funcionais else None

    alerta_versao = ft.Container()
    if preferencias.get("mostrar_alerta_versao", True):
        try:
            versao_info = verificar_versao()
        except Exception:
            versao_info = None

        if versao_info:
            alerta_versao = ft.Container(
                content=ft.Row(
                    [
                        ft.Icon(ft.Icons.SYSTEM_UPDATE_ALT, color=ft.Colors.RED_600, size=28),
                        ft.Column(
                            [
                                ft.Text("Nova versão disponível", weight="bold", color=ft.Colors.RED_700),
                                ft.Text(
                                    f"Versão atual: {VERSAO_LOCAL}  •  Nova versão: {versao_info.get('nova_versao', '—')}",
                                    size=DEFAULT_FONT_SIZE,
                                ),
                                ft.Text(str(versao_info.get("changelog", "")), size=DEFAULT_FONT_SIZE),
                            ],
                            spacing=2,
                            expand=True,
                        ),
                        ft.TextButton(
                            "Baixar atualização",
                            icon=ft.Icons.DOWNLOAD,
                            on_click=lambda _: page.launch_url(versao_info.get("link", "")),
                        ),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.RED),
                padding=12,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.RED_300),
            )

    def alternar_favorito(destino: str):
        def handler(e=None):
            if user_data:
                user_data.toggle_favorite(destino)
            navegar("Inicio")
        return handler

    def card_destino(item, mostrar_data=False):
        destino = item.get("destino")
        favorito = bool(user_data and user_data.is_favorite(destino))
        trailing = ft.IconButton(
            icon=ft.Icons.STAR if favorito else ft.Icons.STAR_BORDER,
            icon_color=ft.Colors.AMBER_700 if favorito else ft.Colors.GREY_500,
            tooltip="Remover dos favoritos" if favorito else "Adicionar aos favoritos",
            on_click=alternar_favorito(destino),
        )
        subtitle = format_datetime(item.get("ultima_data")) if mostrar_data else None
        return route_card(
            ft,
            title=item.get("titulo", destino),
            group=item.get("grupo", ""),
            icon_name=item.get("icone", "APPS"),
            subtitle=subtitle,
            trailing=trailing,
            on_open=lambda e, d=destino: navegar(d),
        )

    header = page_header(
        ft,
        title="Início",
        subtitle="Seu painel é atualizado conforme o uso da aplicação.",
        icon=ft.Icons.HOME_OUTLINED,
        heading_size=HEADING_FONT_SIZE,
        font_size=DEFAULT_FONT_SIZE,
        actions=[
            ft.OutlinedButton(
                "Favoritos",
                icon=ft.Icons.STAR_OUTLINE,
                on_click=lambda _: navegar("Home_Favoritos"),
            ),
            ft.OutlinedButton(
                "Histórico",
                icon=ft.Icons.HISTORY,
                on_click=lambda _: navegar("Home_Historico"),
            ),
            ft.OutlinedButton(
                "Configurações",
                icon=ft.Icons.SETTINGS,
                on_click=lambda _: navegar("Home_Configuracoes"),
            ),
        ],
    )

    continue_section = ft.Container()
    if ultimo:
        continue_section = ft.Container(
            content=ft.Row(
                [
                    ft.Icon(ft.Icons.PLAY_CIRCLE_OUTLINE, size=38, color=ft.Colors.BLUE_700),
                    ft.Column(
                        [
                            ft.Text("Continuar de onde parou", size=DEFAULT_FONT_SIZE, color=ft.Colors.GREY_600),
                            ft.Text(ultimo.get("titulo", ""), size=DEFAULT_FONT_SIZE + 3, weight="bold"),
                            ft.Text(
                                f"{ultimo.get('grupo', '')}  •  {format_datetime(ultimo.get('ultima_data'))}",
                                size=DEFAULT_FONT_SIZE - 1,
                                color=ft.Colors.GREY_600,
                            ),
                        ],
                        spacing=2,
                        expand=True,
                    ),
                    ft.ElevatedButton(
                        "Abrir",
                        icon=ft.Icons.ARROW_FORWARD,
                        bgcolor=ft.Colors.BLUE_700,
                        color=ft.Colors.WHITE,
                        on_click=lambda _, d=ultimo.get("destino"): navegar(d),
                    ),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=16,
            border_radius=12,
            border=ft.border.all(1, ft.Colors.BLUE_300),
            bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.BLUE),
        )

    stats_section = ft.Container()
    if preferencias.get("mostrar_estatisticas", True):
        stats_section = ft.Column(
            [
                ft.Text("Resumo de utilização", size=DEFAULT_FONT_SIZE + 2, weight="bold"),
                ft.Row(
                    [
                        stat_card(ft, title="Ações hoje", value=str(resumo.get("acoes", 0)), icon=ft.Icons.TOUCH_APP_OUTLINED),
                        stat_card(ft, title="Execuções concluídas", value=str(resumo.get("concluidas", 0)), icon=ft.Icons.TASK_ALT),
                        stat_card(ft, title="Erros", value=str(resumo.get("erros", 0)), icon=ft.Icons.ERROR_OUTLINE),
                        stat_card(
                            ft,
                            title="Mais utilizada",
                            value=str(resumo.get("mais_usada_titulo") or "Sem dados"),
                            icon=ft.Icons.INSIGHTS,
                            width=300,
                        ),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
            ],
            spacing=8,
        )

    favorite_cards = [card_destino(item) for item in favoritos[:8]]
    if not favorite_cards:
        favorite_cards = [
            ft.Container(
                content=ft.Row(
                    [
                        ft.Icon(ft.Icons.STAR_BORDER, color=ft.Colors.GREY_500),
                        ft.Text(
                            "Nenhuma funcionalidade favoritada. Use a estrela nos itens recentes.",
                            color=ft.Colors.GREY_600,
                        ),
                    ]
                ),
                padding=12,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_400),
            )
        ]

    recent_cards = [card_destino(item, mostrar_data=True) for item in recentes_funcionais]
    if not recent_cards:
        recent_cards = [
            ft.Text(
                "Seu histórico começará a aparecer após você acessar as funcionalidades.",
                color=ft.Colors.GREY_600,
                italic=True,
            )
        ]

    tips = ft.ExpansionTile(
        title=ft.Text("Dicas importantes", weight="bold", size=DEFAULT_FONT_SIZE + 1),
        leading=ft.Icon(ft.Icons.LIGHTBULB_OUTLINE, color=ft.Colors.AMBER_700),
        controls=[
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("• Mantenha o Google Chrome instalado e atualizado."),
                        ft.Text("• Evite usar SIOR ou Sapiens manualmente durante uma automação."),
                        ft.Text("• A navegação ficará bloqueada enquanto uma execução estiver em andamento."),
                        ft.Text("• Dados sensíveis, tokens, cookies e senhas não são gravados no histórico da Home."),
                    ],
                    spacing=5,
                ),
                padding=10,
            )
        ],
    )

    return ft.Column(
        [
            header,
            ft.Divider(),
            alerta_versao,
            continue_section,
            stats_section,
            ft.Text("Favoritos", size=DEFAULT_FONT_SIZE + 2, weight="bold"),
            ft.Row(favorite_cards, wrap=True, spacing=10, run_spacing=10),
            ft.Row(
                [
                    ft.Text("Acessados recentemente", size=DEFAULT_FONT_SIZE + 2, weight="bold"),
                    ft.TextButton("Ver histórico completo", on_click=lambda _: navegar("Home_Historico")),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            ft.Row(recent_cards, wrap=True, spacing=10, run_spacing=10),
            ft.Divider(),
            tips,
        ],
        expand=True,
        scroll=ft.ScrollMode.AUTO,
        spacing=12,
    )
