from __future__ import annotations

from datetime import datetime
from typing import Any, Callable


def icon_from_name(ft, name: str):
    return getattr(ft.Icons, str(name or "APPS"), ft.Icons.APPS)


def format_datetime(value: str | None) -> str:
    if not value:
        return "—"
    try:
        parsed = datetime.fromisoformat(value)
        today = datetime.now().date()
        if parsed.date() == today:
            return f"Hoje, {parsed.strftime('%H:%M')}"
        return parsed.strftime("%d/%m/%Y %H:%M")
    except Exception:
        return str(value)


def format_duration(milliseconds: int | None) -> str:
    if milliseconds is None:
        return "—"
    try:
        seconds = max(0, int(milliseconds) // 1000)
    except Exception:
        return "—"
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def format_bytes(value: int | float | None) -> str:
    try:
        size = float(value or 0)
    except Exception:
        size = 0
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"



def page_header(
    ft,
    *,
    title: str,
    subtitle: str,
    icon,
    heading_size: int,
    font_size: int,
    icon_color=None,
    actions=None,
):
    """
    Cabeçalho compacto e responsivo para as telas da Home.

    O título e os botões ficam em linhas independentes. Isso evita o padrão
    problemático `Container(expand=True)` dentro de `Row(wrap=True)`, que em
    algumas versões do Flet cria uma grande faixa/área cinza vazia.
    """
    actions = [action for action in (actions or []) if action is not None]

    controls = [
        ft.Row(
            [
                ft.Icon(
                    icon,
                    color=icon_color or ft.Colors.BLUE_700,
                    size=30,
                ),
                ft.Column(
                    [
                        ft.Text(title, size=heading_size + 3, weight="bold"),
                        ft.Text(
                            subtitle,
                            size=font_size,
                            color=ft.Colors.GREY_600,
                        ),
                    ],
                    spacing=1,
                    tight=True,
                ),
            ],
            spacing=10,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            tight=True,
        )
    ]

    if actions:
        controls.append(
            ft.Row(
                actions,
                alignment=ft.MainAxisAlignment.END,
                wrap=True,
                spacing=8,
                run_spacing=8,
                tight=True,
            )
        )

    return ft.Column(controls, spacing=8, tight=True)

def route_card(
    ft,
    *,
    title: str,
    group: str,
    icon_name: str,
    on_open: Callable | None,
    subtitle: str | None = None,
    trailing=None,
    width: int = 330,
):
    controls = [
        ft.Icon(icon_from_name(ft, icon_name), color=ft.Colors.BLUE_700, size=28),
        ft.Column(
            [
                ft.Text(title, weight="bold", size=13, no_wrap=True),
                ft.Text(group, size=10, color=ft.Colors.GREY_600, no_wrap=True),
                ft.Text(subtitle, size=10, color=ft.Colors.GREY_500, no_wrap=True)
                if subtitle else ft.Container(),
            ],
            spacing=1,
            expand=True,
        ),
    ]
    if trailing is not None:
        controls.append(trailing)

    card = ft.Container(
        content=ft.Row(controls, spacing=10, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        width=width,
        padding=12,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_400),
        bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.ON_SURFACE),
        ink=on_open is not None,
        on_click=on_open,
    )
    return card


def stat_card(ft, *, title: str, value: str, icon, width: int = 215):
    return ft.Container(
        content=ft.Row(
            [
                ft.Icon(icon, color=ft.Colors.BLUE_700, size=24),
                ft.Column(
                    [
                        ft.Text(title, size=10, color=ft.Colors.GREY_600),
                        ft.Text(value, size=16, weight="bold"),
                    ],
                    spacing=1,
                    expand=True,
                ),
            ],
            spacing=8,
        ),
        width=width,
        padding=10,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_400),
        bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.ON_SURFACE),
    )


def open_dialog(page, dialog) -> None:
    try:
        page.open(dialog)
        return
    except Exception:
        pass
    try:
        page.dialog = dialog
        dialog.open = True
        page.update()
        return
    except Exception:
        pass
    try:
        if dialog not in page.overlay:
            page.overlay.append(dialog)
        dialog.open = True
        page.update()
    except Exception:
        pass


def close_dialog(page, dialog) -> None:
    try:
        page.close(dialog)
        return
    except Exception:
        pass
    try:
        dialog.open = False
        page.update()
    except Exception:
        pass
