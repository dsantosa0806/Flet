from __future__ import annotations

import math
from typing import Any, Dict, Optional

from services.integracao.editais_repository import RepositorioEditaisAjustes, data_br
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


def aba_admin_sapiens_integracao_editais(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear=None,
    desbloquear=None,
):
    """CRUD paginado dos editais NA e NP usados na validação integrada."""

    caminhos = garantir_estrutura()
    repositorio = RepositorioEditaisAjustes()
    estado = {
        "pagina": 1,
        "itens_por_pagina": 6,
        "total_filtrado": 0,
    }

    txt_quantidade = ft.Text("0", size=DEFAULT_FONT_SIZE + 8, weight="bold")
    input_busca = ft.TextField(
        label="Pesquisar edital/orientação",
        width=330,
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    dropdown_tipo = ft.Dropdown(
        label="Tipo",
        width=130,
        value="TODOS",
        options=[
            ft.dropdown.Option("TODOS"),
            ft.dropdown.Option("NA"),
            ft.dropdown.Option("NP"),
        ],
    )
    dropdown_itens = ft.Dropdown(
        label="Itens por página",
        width=150,
        value="6",
        options=[
            ft.dropdown.Option("6"),
            ft.dropdown.Option("12"),
            ft.dropdown.Option("24"),
        ],
    )
    txt_paginacao = ft.Text("Página 1 de 1", size=DEFAULT_FONT_SIZE, weight="bold")
    btn_primeira = ft.IconButton(icon=ft.Icons.FIRST_PAGE, tooltip="Primeira página")
    btn_anterior = ft.IconButton(icon=ft.Icons.CHEVRON_LEFT, tooltip="Página anterior")
    btn_proxima = ft.IconButton(icon=ft.Icons.CHEVRON_RIGHT, tooltip="Próxima página")
    btn_ultima = ft.IconButton(icon=ft.Icons.LAST_PAGE, tooltip="Última página")

    tabela = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("Tipo")),
            ft.DataColumn(ft.Text("Edital")),
            ft.DataColumn(ft.Text("Publicação")),
            ft.DataColumn(ft.Text("Vencimento")),
            ft.DataColumn(ft.Text("Orientação")),
            ft.DataColumn(ft.Text("Ações")),
        ],
        rows=[],
        column_spacing=16,
        data_row_max_height=58,
    )

    def abrir_formulario(item: Optional[Dict[str, Any]] = None):
        item = item or {}
        dialogo = ft.AlertDialog(modal=True)
        campo_tipo = ft.Dropdown(
            label="Tipo",
            value=item.get("tipo", "NA"),
            options=[ft.dropdown.Option("NA"), ft.dropdown.Option("NP")],
            width=120,
        )
        campo_numero = ft.TextField(
            label="Número do edital",
            value=item.get("numero", ""),
            width=220,
        )
        campo_publicacao = ft.TextField(
            label="Data de publicação (dd/mm/aaaa)",
            value=data_br(item.get("data_publicacao")),
            width=260,
        )
        campo_vencimento = ft.TextField(
            label="Data de vencimento (dd/mm/aaaa)",
            value=data_br(item.get("data_vencimento")),
            width=260,
        )
        campo_orientacao = ft.TextField(
            label="Providência / orientação",
            value=item.get("orientacao", ""),
            multiline=True,
            min_lines=4,
            max_lines=6,
            width=560,
        )

        def fechar(e=None):
            _fechar_dialogo(page, dialogo)

        def salvar(e=None):
            try:
                repositorio.salvar(
                    tipo=campo_tipo.value,
                    numero=campo_numero.value,
                    data_publicacao=campo_publicacao.value,
                    data_vencimento=campo_vencimento.value,
                    orientacao=campo_orientacao.value,
                    edital_id=item.get("id"),
                )
                fechar()
                atualizar(reset_pagina=False)
                mostrar_alerta(
                    ft,
                    page,
                    "Edital salvo",
                    "Base de editais atualizada com sucesso.",
                    tipo="success",
                )
            except Exception as ex:
                mostrar_alerta(ft, page, "Validação", str(ex), tipo="error")

        dialogo.title = ft.Text("Editar edital" if item else "Adicionar edital")
        dialogo.content = ft.Container(
            width=600,
            content=ft.Column(
                [
                    ft.Row([campo_tipo, campo_numero], wrap=True),
                    ft.Row([campo_publicacao, campo_vencimento], wrap=True),
                    campo_orientacao,
                ],
                tight=True,
                spacing=10,
            ),
        )
        dialogo.actions = [
            ft.TextButton("Cancelar", on_click=fechar),
            ft.ElevatedButton("Salvar", icon=ft.Icons.SAVE, on_click=salvar),
        ]
        _abrir_dialogo(page, dialogo)

    def confirmar_exclusao(item: Dict[str, Any]):
        dialogo = ft.AlertDialog(modal=True)

        def fechar(e=None):
            _fechar_dialogo(page, dialogo)

        def excluir(e=None):
            try:
                repositorio.excluir(int(item["id"]))
                fechar()
                atualizar(reset_pagina=False)
                mostrar_alerta(
                    ft,
                    page,
                    "Edital removido",
                    "O edital foi desativado e a planilha de referência foi atualizada.",
                    tipo="success",
                )
            except Exception as ex:
                mostrar_alerta(ft, page, "Erro", str(ex), tipo="error")

        dialogo.title = ft.Text("Excluir edital")
        dialogo.content = ft.Text(
            f"Confirma a exclusão do edital {item.get('tipo')} {item.get('numero')}?"
        )
        dialogo.actions = [
            ft.TextButton("Cancelar", on_click=fechar),
            ft.ElevatedButton(
                "Excluir",
                icon=ft.Icons.DELETE_OUTLINE,
                bgcolor=ft.Colors.RED_700,
                color=ft.Colors.WHITE,
                on_click=excluir,
            ),
        ]
        _abrir_dialogo(page, dialogo)

    def atualizar(e=None, reset_pagina: bool = False):
        try:
            if reset_pagina:
                estado["pagina"] = 1

            tipo_selecionado = str(dropdown_tipo.value or "TODOS")
            tipo_filtro = "" if tipo_selecionado == "TODOS" else tipo_selecionado
            busca = str(input_busca.value or "")
            por_pagina = int(dropdown_itens.value or 6)
            estado["itens_por_pagina"] = por_pagina

            total = repositorio.quantidade(busca=busca, tipo=tipo_filtro)
            estado["total_filtrado"] = total
            total_paginas = max(1, math.ceil(total / por_pagina))
            pagina = max(1, min(int(estado.get("pagina") or 1), total_paginas))
            estado["pagina"] = pagina
            offset = (pagina - 1) * por_pagina

            itens = repositorio.listar(
                busca=busca,
                tipo=tipo_filtro,
                limite=por_pagina,
                offset=offset,
            )
            tabela.rows.clear()
            for item in itens:
                orientacao = str(item.get("orientacao") or "")
                resumo = orientacao if len(orientacao) <= 82 else orientacao[:79] + "..."
                tabela.rows.append(
                    ft.DataRow(
                        cells=[
                            ft.DataCell(ft.Text(item.get("tipo", ""), size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(ft.Text(item.get("numero", ""), size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(
                                ft.Text(data_br(item.get("data_publicacao")), size=DEFAULT_FONT_SIZE)
                            ),
                            ft.DataCell(
                                ft.Text(data_br(item.get("data_vencimento")), size=DEFAULT_FONT_SIZE)
                            ),
                            ft.DataCell(ft.Text(resumo, size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(
                                ft.Row(
                                    [
                                        ft.IconButton(
                                            icon=ft.Icons.EDIT_OUTLINED,
                                            tooltip="Editar",
                                            on_click=lambda ev, registro=item: abrir_formulario(registro),
                                        ),
                                        ft.IconButton(
                                            icon=ft.Icons.DELETE_OUTLINE,
                                            icon_color=ft.Colors.RED_600,
                                            tooltip="Excluir",
                                            on_click=lambda ev, registro=item: confirmar_exclusao(registro),
                                        ),
                                    ],
                                    spacing=0,
                                )
                            ),
                        ]
                    )
                )

            inicio = offset + 1 if total else 0
            fim = min(offset + len(itens), total)
            txt_quantidade.value = f"{repositorio.quantidade():,}".replace(",", ".")
            txt_paginacao.value = (
                f"Página {pagina} de {total_paginas} • registros {inicio}–{fim} de {total}"
            )
            btn_primeira.disabled = pagina <= 1
            btn_anterior.disabled = pagina <= 1
            btn_proxima.disabled = pagina >= total_paginas
            btn_ultima.disabled = pagina >= total_paginas
            page.update()
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro ao carregar editais", str(ex), tipo="error")

    def pesquisar(e=None):
        atualizar(reset_pagina=True)

    def primeira(e=None):
        estado["pagina"] = 1
        atualizar()

    def anterior(e=None):
        estado["pagina"] = max(1, int(estado.get("pagina") or 1) - 1)
        atualizar()

    def proxima(e=None):
        estado["pagina"] = int(estado.get("pagina") or 1) + 1
        atualizar()

    def ultima(e=None):
        por_pagina = int(dropdown_itens.value or 6)
        total = int(estado.get("total_filtrado") or 0)
        estado["pagina"] = max(1, math.ceil(total / por_pagina))
        atualizar()

    def recarregar_base(e=None):
        try:
            quantidade = repositorio.sincronizar_da_planilha(substituir=True)
            atualizar(reset_pagina=True)
            mostrar_alerta(
                ft,
                page,
                "Base recarregada",
                f"{quantidade} edital(is) importado(s) da planilha de referência.",
                tipo="success",
            )
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro", str(ex), tipo="error")

    def abrir_entenda_mais(e=None):
        dialogo = ft.AlertDialog(modal=True)

        def fechar(ev=None):
            _fechar_dialogo(page, dialogo)

        dialogo.title = ft.Text("Entenda Mais — Editais ativos")
        dialogo.content = ft.Container(
            width=680,
            content=ft.Column(
                [
                    ft.Text(
                        "Esta tela mantém a base de editais NA e NP utilizada na comparação das datas durante o "
                        "Cadastramento Integrado.",
                        size=DEFAULT_FONT_SIZE,
                    ),
                    ft.Text(
                        "• Cada edital possui tipo, número, data de publicação, data de vencimento e orientação.\n"
                        "• O CRUD permite adicionar, editar e desativar registros.\n"
                        "• Toda alteração é refletida no banco SQLite e na planilha de referência.\n"
                        "• A paginação limita a quantidade de linhas exibidas e evita barras de rolagem excessivas.\n"
                        "• Durante a integração, o número do edital vem da Base de apoio AUTO e é consultado aqui "
                        "para obter as datas esperadas.",
                        size=DEFAULT_FONT_SIZE,
                        selectable=True,
                    ),
                    ft.Container(
                        content=ft.Text(
                            "A exclusão é lógica: o registro deixa de ser considerado ativo, mas a operação permanece "
                            "controlada pelo banco da aplicação.",
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                        ),
                        padding=10,
                        border_radius=8,
                        bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.AMBER),
                        border=ft.border.all(1, ft.Colors.AMBER_400),
                    ),
                ],
                tight=True,
                spacing=10,
            ),
        )
        dialogo.actions = [ft.TextButton("Fechar", on_click=fechar)]
        _abrir_dialogo(page, dialogo)

    input_busca.on_submit = pesquisar
    dropdown_tipo.on_change = pesquisar
    dropdown_itens.on_change = pesquisar
    btn_primeira.on_click = primeira
    btn_anterior.on_click = anterior
    btn_proxima.on_click = proxima
    btn_ultima.on_click = ultima

    cabecalho = ft.Container(
        content=ft.Row(
            [
                ft.Column(
                    [
                        ft.Text("Editais ativos — NA/NP", size=HEADING_FONT_SIZE, weight="bold"),
                        ft.Text(
                            "Gerencie as datas de publicação e vencimento usadas na validação dos autos.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Text(caminhos["editais_xlsx"], size=10, selectable=True),
                    ],
                    spacing=3,
                    expand=True,
                ),
                ft.Column(
                    [
                        ft.Text("Registros ativos", size=DEFAULT_FONT_SIZE, color=ft.Colors.GREY_700),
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
        border=ft.border.all(1, ft.Colors.BLUE_200),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.BLUE),
    )

    acoes = ft.Row(
        [
            ft.ElevatedButton(
                "Adicionar edital",
                icon=ft.Icons.ADD,
                on_click=lambda ev: abrir_formulario(),
            ),
            ft.OutlinedButton(
                "Recarregar base XLSX",
                icon=ft.Icons.SYNC,
                on_click=recarregar_base,
            ),
            ft.OutlinedButton(
                "Entenda Mais",
                icon=ft.Icons.INFO_OUTLINE,
                on_click=abrir_entenda_mais,
            ),
        ],
        wrap=True,
        spacing=8,
    )

    crud = ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        input_busca,
                        dropdown_tipo,
                        dropdown_itens,
                        ft.ElevatedButton("Pesquisar", icon=ft.Icons.SEARCH, on_click=pesquisar),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Container(
                    content=ft.Row([tabela], scroll=ft.ScrollMode.AUTO),
                    border_radius=8,
                ),
                ft.Row(
                    [btn_primeira, btn_anterior, txt_paginacao, btn_proxima, btn_ultima],
                    alignment=ft.MainAxisAlignment.CENTER,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    spacing=4,
                    wrap=True,
                ),
            ],
            spacing=10,
            tight=True,
        ),
        padding=12,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_400),
    )

    atualizar(reset_pagina=True)

    return ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text(
                            "Admin > Sapiens > Integração > Configurações > Editais ativos",
                            size=10,
                            weight="bold",
                        )
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                ),
                ft.Divider(height=1),
                cabecalho,
                acoes,
                crud,
            ],
            spacing=8,
            tight=True,
        )
    )
