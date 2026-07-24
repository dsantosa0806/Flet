from __future__ import annotations

from views.home_components import page_header, route_card


def aba_favoritos(
    ft,
    HEADING_FONT_SIZE,
    DEFAULT_FONT_SIZE,
    page,
    navegar,
    pode_acessar,
    user_data,
):
    favoritos = user_data.favorites(allowed=pode_acessar)

    def remover(destino: str):
        def handler(e=None):
            user_data.remove_favorite(destino)
            navegar("Home_Favoritos")
        return handler

    cards = []
    for item in favoritos:
        destino = item.get("destino")
        cards.append(
            route_card(
                ft,
                title=item.get("titulo", destino),
                group=item.get("grupo", ""),
                icon_name=item.get("icone", "STAR"),
                subtitle="Clique para abrir",
                on_open=lambda e, d=destino: navegar(d),
                trailing=ft.IconButton(
                    icon=ft.Icons.STAR,
                    icon_color=ft.Colors.AMBER_700,
                    tooltip="Remover dos favoritos",
                    on_click=remover(destino),
                ),
            )
        )

    content = (
        ft.Row(cards, wrap=True, spacing=10, run_spacing=10)
        if cards
        else ft.Container(
            content=ft.Column(
                [
                    ft.Icon(ft.Icons.STAR_BORDER, size=52, color=ft.Colors.GREY_500),
                    ft.Text("Você ainda não possui favoritos.", weight="bold"),
                    ft.Text(
                        "Na tela inicial, use a estrela dos itens recentes para criar atalhos.",
                        color=ft.Colors.GREY_600,
                    ),
                    ft.ElevatedButton("Voltar ao Início", icon=ft.Icons.HOME, on_click=lambda _: navegar("Inicio")),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=30,
            alignment=ft.alignment.center,
        )
    )

    return ft.Column(
        [
            page_header(
                ft,
                title="Favoritos",
                subtitle="Atalhos pessoais separados por usuário e perfil.",
                icon=ft.Icons.STAR,
                icon_color=ft.Colors.AMBER_700,
                heading_size=HEADING_FONT_SIZE,
                font_size=DEFAULT_FONT_SIZE,
                actions=[
                    ft.OutlinedButton(
                        "Início",
                        icon=ft.Icons.HOME,
                        on_click=lambda _: navegar("Inicio"),
                    )
                ],
            ),
            ft.Divider(),
            content,
        ],
        expand=True,
        scroll=ft.ScrollMode.AUTO,
        spacing=12,
    )
