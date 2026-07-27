from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict

from services.integracao.autos_editais_repository import RepositorioAutosEditais
from services.integracao.paths import garantir_estrutura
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


def aba_admin_sapiens_integracao_base_auto(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear=None,
    desbloquear=None,
):
    """Tela exclusiva para importação da base de apoio AUTO → Editais."""

    caminhos = garantir_estrutura()
    repositorio = RepositorioAutosEditais()
    estado = {"importando": False}

    txt_quantidade = ft.Text("0", size=DEFAULT_FONT_SIZE + 8, weight="bold")
    txt_status = ft.Text(
        "Nenhuma importação em andamento.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )
    progresso = ft.ProgressBar(value=0, visible=False, expand=True)
    btn_importar = ft.ElevatedButton(
        "Importar planilha AUTO/Editais",
        icon=ft.Icons.UPLOAD_FILE,
    )
    btn_atualizar = ft.OutlinedButton(
        "Atualizar quantidade",
        icon=ft.Icons.REFRESH,
    )
    btn_entenda = ft.OutlinedButton(
        "Entenda Mais",
        icon=ft.Icons.INFO_OUTLINE,
    )

    file_picker = ft.FilePicker()
    page.overlay.append(file_picker)

    def atualizar_quantidade(e=None):
        try:
            txt_quantidade.value = f"{repositorio.quantidade():,}".replace(",", ".")
            page.update()
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro", str(ex), tipo="error")

    def selecionar_planilha(e=None):
        if estado["importando"]:
            mostrar_alerta(
                ft,
                page,
                "Importação em andamento",
                "Aguarde a conclusão da importação atual.",
                tipo="warning",
            )
            return

        def resultado_picker(ev):
            arquivos = getattr(ev, "files", None) or []
            if not arquivos:
                return
            caminho = getattr(arquivos[0], "path", None)
            if not caminho:
                mostrar_alerta(
                    ft,
                    page,
                    "Arquivo indisponível",
                    "Não foi possível obter o caminho local da planilha selecionada.",
                    tipo="error",
                )
                return

            estado["importando"] = True
            btn_importar.disabled = True
            progresso.visible = True
            progresso.value = 0
            txt_status.value = f"Preparando importação: {caminho}"
            page.update()

            def callback(dados: Dict[str, Any]):
                processados = int(dados.get("processados") or 0)
                total = int(dados.get("total") or 0)
                percentual = float(dados.get("percentual") or 0)
                status = str(dados.get("status") or "Processando...")
                progresso.value = min(max(percentual / 100, 0), 1)
                processados_br = f"{processados:,}".replace(",", ".")
                percentual_br = f"{percentual:.1f}".replace(".", ",")
                if total:
                    total_br = f"{total:,}".replace(",", ".")
                    txt_status.value = (
                        f"{status} {processados_br}/{total_br} ({percentual_br}%)"
                    )
                else:
                    txt_status.value = f"{status} {processados_br} linha(s)"
                try:
                    page.update()
                except Exception:
                    pass

            def executar_importacao():
                try:
                    resultado = repositorio.importar_planilha(
                        Path(caminho),
                        origem=Path(caminho).name,
                        progress_callback=callback,
                    )
                    txt_quantidade.value = f"{repositorio.quantidade():,}".replace(",", ".")
                    txt_status.value = (
                        f"Importação concluída pela aba '{resultado.aba}'. "
                        f"Novos: {resultado.novos:,}; atualizados: {resultado.atualizados:,}; "
                        f"sem alteração: {resultado.sem_alteracao:,}; inválidos: {resultado.invalidos:,}."
                    ).replace(",", ".")
                    mostrar_alerta(
                        ft,
                        page,
                        "Base AUTO/Editais importada",
                        "Importação concluída.\n\n"
                        f"Aba: {resultado.aba}\n"
                        f"Linhas lidas: {resultado.linhas_lidas:,}\n"
                        f"Autos únicos: {resultado.autos_unicos:,}\n"
                        f"Novos: {resultado.novos:,}\n"
                        f"Atualizados: {resultado.atualizados:,}\n"
                        f"Sem alteração: {resultado.sem_alteracao:,}\n"
                        f"Inválidos: {resultado.invalidos:,}".replace(",", "."),
                        tipo="success",
                    )
                except Exception as ex:
                    txt_status.value = f"Falha na importação: {ex}"
                    mostrar_alerta(ft, page, "Erro na importação", str(ex), tipo="error")
                finally:
                    estado["importando"] = False
                    btn_importar.disabled = False
                    progresso.visible = False
                    try:
                        page.update()
                    except Exception:
                        pass

            threading.Thread(target=executar_importacao, daemon=True).start()

        file_picker.on_result = resultado_picker
        file_picker.pick_files(
            dialog_title="Selecione a planilha com a aba Autos Leva",
            allowed_extensions=["xlsx"],
            allow_multiple=False,
        )

    def abrir_entenda_mais(e=None):
        dialogo = ft.AlertDialog(modal=True)

        def fechar(ev=None):
            _fechar_dialogo(page, dialogo)

        dialogo.title = ft.Text("Entenda Mais — Base de apoio AUTO")
        dialogo.content = ft.Container(
            width=700,
            content=ft.Column(
                [
                    ft.Text(
                        "Esta tela alimenta o banco que relaciona cada AUTO aos editais NA e NP correspondentes.",
                        size=DEFAULT_FONT_SIZE,
                    ),
                    ft.Text(
                        "• A planilha deve estar em formato .xlsx.\n"
                        "• A aba recomendada é Autos Leva.\n"
                        "• As colunas esperadas são AUTO, EDITAL NA e EDITAL NP.\n"
                        "• O AUTO é a chave única: registros já existentes são atualizados, e não duplicados.\n"
                        "• Durante a classificação, o sistema pesquisa o AUTO nesta base para descobrir quais editais "
                        "devem ser consultados na tela Editais ativos.\n"
                        "• Se o AUTO não existir nesta base, nenhuma reprovação de edital é criada; o registro pode "
                        "seguir para Apto Cadastro Sapiens Div quando todas as demais regras forem aprovadas.",
                        size=DEFAULT_FONT_SIZE,
                        selectable=True,
                    ),
                    ft.Container(
                        content=ft.Text(
                            "A importação é realizada em lotes e preparada para bases extensas. Linhas sem AUTO válido "
                            "ou sem qualquer edital NA/NP são contabilizadas como inválidas.",
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                        ),
                        padding=10,
                        border_radius=8,
                        bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.INDIGO),
                        border=ft.border.all(1, ft.Colors.INDIGO_300),
                    ),
                ],
                tight=True,
                spacing=10,
            ),
        )
        dialogo.actions = [ft.TextButton("Fechar", on_click=fechar)]
        _abrir_dialogo(page, dialogo)

    btn_importar.on_click = selecionar_planilha
    btn_atualizar.on_click = atualizar_quantidade
    btn_entenda.on_click = abrir_entenda_mais

    cabecalho = ft.Container(
        content=ft.Row(
            [
                ft.Column(
                    [
                        ft.Text(
                            "Importação da Base de apoio AUTO",
                            size=HEADING_FONT_SIZE,
                            weight="bold",
                        ),
                        ft.Text(
                            "Importe a relação AUTO → EDITAL NA/NP usada na validação das datas do fluxo integrado.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Text(caminhos["banco_autos_editais"], size=10, selectable=True),
                    ],
                    spacing=3,
                    expand=True,
                ),
                ft.Column(
                    [
                        ft.Text("Autos cadastrados", size=DEFAULT_FONT_SIZE, color=ft.Colors.GREY_700),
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
        border=ft.border.all(1, ft.Colors.INDIGO_200),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.INDIGO),
    )

    painel_importacao = ft.Container(
        content=ft.Column(
            [
                ft.Text(
                    "Selecione uma planilha com a aba Autos Leva ou com as colunas esperadas na primeira aba.",
                    size=DEFAULT_FONT_SIZE,
                ),
                ft.Row(
                    [btn_importar, btn_atualizar, btn_entenda],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                progresso,
                txt_status,
            ],
            spacing=10,
            tight=True,
        ),
        padding=12,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_400),
    )

    atualizar_quantidade()

    return ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text(
                            "Admin > Sapiens > Integração > Configurações > Base de apoio AUTO",
                            size=10,
                            weight="bold",
                        )
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                ),
                ft.Divider(height=1),
                cabecalho,
                painel_importacao,
            ],
            spacing=8,
            tight=True,
        )
    )
