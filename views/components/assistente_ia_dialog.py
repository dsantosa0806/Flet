# ==========================================================
# COMPONENTE - POPUP ASSISTENTE IA
# ==========================================================

import threading

from services.assistente_ia_service import (
    perguntar_ia,
    obter_status_ia,
)


def _abrir_dialogo(page, dialog):
    """
    Abre AlertDialog com compatibilidade entre versões do Flet.
    """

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
    except Exception as ex:
        print(f"Erro ao abrir diálogo Assistente IA: {ex}")


def _fechar_dialogo(page, dialog):
    """
    Fecha AlertDialog com compatibilidade entre versões do Flet.
    """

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


def abrir_assistente_ia_dialog(
        ft,
        page,
        contexto_base: str = "",
):
    """
    Abre o assistente IA em popup.

    Parâmetros:
    - ft: módulo flet
    - page: página atual
    - contexto_base: texto com contexto da aplicação/aba/perfil
    """

    dialog = None

    tipo_acao = ft.Dropdown(
        label="Tipo de ajuda",
        value="Pergunta livre",
        options=[
            ft.dropdown.Option("Pergunta livre"),
            ft.dropdown.Option("Explicar erro/log"),
            ft.dropdown.Option("Sugerir correção de código"),
            ft.dropdown.Option("Resumir texto/relatório"),
            ft.dropdown.Option("Gerar SQL/DAX/Fórmula"),
            ft.dropdown.Option("Melhorar texto/comunicado"),
        ],
        width=260,
        dense=True,
    )

    pergunta = ft.TextField(
        label="Digite sua pergunta ou cole um erro/log",
        hint_text=(
            "Ex: Explique esse erro HTTP 500 e sugira correção..."
        ),
        multiline=True,
        min_lines=6,
        max_lines=10,
        expand=True,
    )

    contexto = ft.TextField(
        label="Contexto adicional opcional",
        value=contexto_base or "",
        multiline=True,
        min_lines=3,
        max_lines=5,
        expand=True,
    )

    resposta = ft.TextField(
        label="Resposta da IA",
        multiline=True,
        min_lines=10,
        max_lines=16,
        read_only=True,
        expand=True,
        value="",
    )

    txt_status = ft.Text(
        value=obter_status_ia(),
        size=11,
        italic=True,
        color=ft.Colors.GREY_600,
        selectable=True,
    )

    txt_alerta = ft.Container(
        padding=10,
        border_radius=8,
        bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.AMBER),
        border=ft.border.all(1, ft.Colors.AMBER_300),
        content=ft.Row(
            [
                ft.Icon(
                    ft.Icons.WARNING_AMBER_ROUNDED,
                    color=ft.Colors.AMBER_800,
                    size=20,
                ),
                ft.Text(
                    "Evite enviar CPF, CNPJ, cookies, senhas, tokens ou dados sensíveis para a IA.",
                    size=11,
                    color=ft.Colors.AMBER_900,
                    expand=True,
                )
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
    )

    progress = ft.ProgressBar(
        visible=False,
        width=700,
    )

    btn_enviar = ft.ElevatedButton(
        text="Perguntar",
        icon=ft.Icons.SEND,
    )

    btn_limpar = ft.TextButton(
        text="Limpar",
        icon=ft.Icons.CLEANING_SERVICES_OUTLINED,
    )

    btn_fechar = ft.TextButton(
        text="Fechar",
        icon=ft.Icons.CLOSE,
    )

    def limpar(e=None):
        pergunta.value = ""
        resposta.value = ""
        txt_status.value = obter_status_ia()
        txt_status.color = ft.Colors.GREY_600
        page.update()

    def enviar(e=None):
        texto_pergunta = str(pergunta.value or "").strip()

        if not texto_pergunta:
            txt_status.value = "Informe uma pergunta antes de enviar."
            txt_status.color = ft.Colors.ORANGE
            page.update()
            return

        btn_enviar.disabled = True
        btn_limpar.disabled = True
        progress.visible = True
        resposta.value = ""
        txt_status.value = "Consultando IA..."
        txt_status.color = ft.Colors.BLUE_700
        page.update()

        def task():
            try:
                retorno = perguntar_ia(
                    pergunta=texto_pergunta,
                    contexto=contexto.value,
                    tipo_acao=tipo_acao.value,
                )

                if retorno.sucesso:
                    resposta.value = retorno.texto
                    txt_status.value = "Resposta gerada com sucesso."
                    txt_status.color = ft.Colors.GREEN_700
                else:
                    resposta.value = ""
                    txt_status.value = retorno.erro
                    txt_status.color = ft.Colors.RED_700

            except Exception as ex:
                resposta.value = ""
                txt_status.value = f"Erro inesperado no Assistente IA: {ex}"
                txt_status.color = ft.Colors.RED_700

            finally:
                btn_enviar.disabled = False
                btn_limpar.disabled = False
                progress.visible = False
                page.update()

        threading.Thread(
            target=task,
            daemon=True
        ).start()

    def fechar(e=None):
        _fechar_dialogo(page, dialog)

    btn_enviar.on_click = enviar
    btn_limpar.on_click = limpar
    btn_fechar.on_click = fechar

    dialog = ft.AlertDialog(
        modal=False,
        title=ft.Row(
            [
                ft.Icon(
                    ft.Icons.AUTO_AWESOME,
                    color=ft.Colors.BLUE_700,
                    size=24,
                ),
                ft.Text(
                    "Assistente IA",
                    weight="bold",
                ),
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        content=ft.Container(
            width=850,
            height=760,
            content=ft.Column(
                [
                    txt_alerta,

                    ft.Row(
                        [
                            tipo_acao,
                            ft.Container(expand=True),
                            txt_status,
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),

                    pergunta,

                    ft.ExpansionTile(
                        title=ft.Text(
                            "Contexto enviado junto com a pergunta",
                            size=12,
                            weight="bold",
                        ),
                        leading=ft.Icon(ft.Icons.INFO_OUTLINE),
                        initially_expanded=False,
                        controls=[
                            ft.Container(
                                content=contexto,
                                padding=ft.padding.only(
                                    left=10,
                                    right=10,
                                    bottom=10,
                                )
                            )
                        ]
                    ),

                    progress,

                    resposta,
                ],
                spacing=10,
                scroll=ft.ScrollMode.AUTO,
            ),
            padding=10,
        ),
        actions=[
            btn_limpar,
            btn_fechar,
            btn_enviar,
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )

    _abrir_dialogo(page, dialog)