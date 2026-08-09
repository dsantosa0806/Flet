from __future__ import annotations

import threading
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Iterator, List

from openpyxl import load_workbook

from services.integracao.database import RepositorioNupsCadastrados
from services.integracao.paths import INTEGRACAO_DATA_DIR, garantir_estrutura
from utils.popups import mostrar_alerta


TAMANHO_LOTE_PADRAO = 5000
COLUNA_NUP_PADRAO = "NUP"
ORIGEM_IMPORTACAO = "IMPORTACAO_CADASTRADOS_BD_XLSX"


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


def _normalizar_cabecalho(valor: Any) -> str:
    """Mesma normalização utilizada por importar_cadastrados_bd.py."""
    texto = str(valor or "").strip().upper()
    texto = unicodedata.normalize("NFKD", texto)
    return "".join(ch for ch in texto if not unicodedata.combining(ch))


def _localizar_coluna(cabecalhos: Iterable[Any], nome_coluna: str) -> int:
    """Localiza a coluna sem diferenciar caixa ou acentuação."""
    procurado = _normalizar_cabecalho(nome_coluna)
    for indice, valor in enumerate(cabecalhos):
        if _normalizar_cabecalho(valor) == procurado:
            return indice

    encontrados = [str(v or "").strip() for v in cabecalhos]
    raise ValueError(
        f"Coluna '{nome_coluna}' não localizada. Cabeçalhos encontrados: {encontrados}"
    )


def _iterar_lotes(valores: Iterable[Any], tamanho: int) -> Iterator[List[Any]]:
    """Agrupa os valores em lotes, preservando a lógica do script histórico."""
    lote: List[Any] = []
    for valor in valores:
        lote.append(valor)
        if len(lote) >= tamanho:
            yield lote
            lote = []
    if lote:
        yield lote


def _formatar_inteiro(valor: int) -> str:
    return f"{int(valor):,}".replace(",", ".")


def aba_admin_sapiens_integracao_nups(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear=None,
    desbloquear=None,
):
    """Consulta, importação e manutenção do banco de NUPs cadastrados."""

    caminhos = garantir_estrutura()
    repositorio = RepositorioNupsCadastrados()
    estado = {"importando": False}

    # ======================================================
    # CONTROLES DE CONSULTA
    # ======================================================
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

    # ======================================================
    # CONTROLES DE IMPORTAÇÃO XLSX
    # ======================================================
    input_aba_importacao = ft.TextField(
        label="Aba da planilha (opcional)",
        hint_text="Em branco = primeira aba",
        width=240,
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    input_coluna_importacao = ft.TextField(
        label="Coluna de NUP",
        value=COLUNA_NUP_PADRAO,
        width=180,
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    input_lote_importacao = ft.TextField(
        label="Tamanho do lote",
        value=str(TAMANHO_LOTE_PADRAO),
        width=160,
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    switch_backup_importacao = ft.Switch(
        label="Criar backup antes da importação",
        value=True,
    )

    txt_arquivo_importacao = ft.Text(
        "Nenhuma planilha selecionada.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )
    txt_status_importacao = ft.Text(
        "Selecione um arquivo .xlsx para importar NUPs históricos.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )
    progresso_importacao = ft.ProgressBar(
        value=0,
        visible=False,
        expand=True,
    )

    btn_importar = ft.ElevatedButton(
        "Importar NUPs de XLSX",
        icon=ft.Icons.UPLOAD_FILE,
    )
    btn_atualizar = ft.OutlinedButton(
        "Atualizar",
        icon=ft.Icons.REFRESH,
    )
    btn_backup = ft.OutlinedButton(
        "Criar backup",
        icon=ft.Icons.BACKUP_OUTLINED,
    )
    btn_limpar = ft.ElevatedButton(
        "Limpar banco de NUPs",
        icon=ft.Icons.DELETE_SWEEP_OUTLINED,
        bgcolor=ft.Colors.RED_700,
        color=ft.Colors.WHITE,
    )
    btn_entenda = ft.OutlinedButton(
        "Entenda Mais",
        icon=ft.Icons.INFO_OUTLINE,
    )

    file_picker = ft.FilePicker()
    page.overlay.append(file_picker)

    def _atualizar_pagina() -> None:
        try:
            page.update()
        except Exception:
            pass

    def _definir_importando(importando: bool) -> None:
        estado["importando"] = importando
        btn_importar.disabled = importando
        btn_atualizar.disabled = importando
        btn_backup.disabled = importando
        btn_limpar.disabled = importando
        input_aba_importacao.disabled = importando
        input_coluna_importacao.disabled = importando
        input_lote_importacao.disabled = importando
        switch_backup_importacao.disabled = importando
        progresso_importacao.visible = importando

        _atualizar_pagina()

    # ======================================================
    # CONSULTA DO BANCO
    # ======================================================
    def atualizar(e=None):
        try:
            total = repositorio.quantidade()
            limite = int(dropdown_limite.value or 10)
            busca = str(input_busca.value or "").strip()
            registros = repositorio.listar(limite=limite, busca=busca)

            txt_quantidade.value = _formatar_inteiro(total)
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
                            ft.DataCell(
                                ft.Text(
                                    item.get("nup_formatado", ""),
                                    size=DEFAULT_FONT_SIZE,
                                )
                            ),
                            ft.DataCell(
                                ft.Text(
                                    str(item.get("credito_id") or ""),
                                    size=DEFAULT_FONT_SIZE,
                                )
                            ),
                            ft.DataCell(
                                ft.Text(
                                    str(item.get("numero_credito") or ""),
                                    size=DEFAULT_FONT_SIZE,
                                )
                            ),
                            ft.DataCell(
                                ft.Text(
                                    str(item.get("numero_auto") or ""),
                                    size=DEFAULT_FONT_SIZE,
                                )
                            ),
                            ft.DataCell(
                                ft.Text(cadastrado_em, size=DEFAULT_FONT_SIZE)
                            ),
                        ]
                    )
                )
            _atualizar_pagina()
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro ao consultar NUPs", str(ex), tipo="error")

    # ======================================================
    # IMPORTAÇÃO XLSX — ADAPTAÇÃO DE importar_cadastrados_bd.py
    # ======================================================
    def selecionar_planilha_importacao(e=None):
        if estado["importando"]:
            mostrar_alerta(
                ft,
                page,
                "Importação em andamento",
                "Aguarde a conclusão da importação atual.",
                tipo="warning",
            )
            return

        nome_aba = str(input_aba_importacao.value or "").strip() or None
        nome_coluna = str(input_coluna_importacao.value or "").strip() or COLUNA_NUP_PADRAO

        try:
            tamanho_lote = int(str(input_lote_importacao.value or TAMANHO_LOTE_PADRAO).strip())
        except (TypeError, ValueError):
            mostrar_alerta(
                ft,
                page,
                "Tamanho de lote inválido",
                "Informe um número inteiro maior que zero para o tamanho do lote.",
                tipo="error",
            )
            return

        if tamanho_lote <= 0:
            mostrar_alerta(
                ft,
                page,
                "Tamanho de lote inválido",
                "O tamanho do lote deve ser maior que zero.",
                tipo="error",
            )
            return

        criar_backup_automatico = bool(switch_backup_importacao.value)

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

            arquivo = Path(caminho)
            if arquivo.suffix.lower() != ".xlsx":
                mostrar_alerta(
                    ft,
                    page,
                    "Formato inválido",
                    "Selecione um arquivo no formato .xlsx.",
                    tipo="error",
                )
                return

            txt_arquivo_importacao.value = str(arquivo)
            txt_status_importacao.value = "Preparando a importação da planilha..."
            progresso_importacao.value = 0
            _definir_importando(True)

            def executar_importacao():
                workbook = None
                backup = ""
                quantidade_antes = 0
                quantidade_depois = 0
                aba_utilizada = ""
                lotes_processados = 0
                totais = {
                    "recebidos": 0,
                    "validos": 0,
                    "invalidos": 0,
                    "inseridos": 0,
                    "ignorados": 0,
                }

                try:
                    if not arquivo.exists():
                        raise FileNotFoundError(f"Arquivo não localizado: {arquivo}")

                    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                    execucao_id = f"IMPORTACAO_XLSX_{timestamp}"

                    quantidade_antes = repositorio.quantidade()

                    # Mantém exatamente a política do script original:
                    # só há backup automático se o banco já possuir registros.
                    if quantidade_antes > 0 and criar_backup_automatico:
                        backup_path = (
                            Path(INTEGRACAO_DATA_DIR)
                            / "backups"
                            / f"nups_antes_importacao_{timestamp}.sqlite3"
                        )
                        backup = str(repositorio.backup(backup_path) or backup_path)

                    txt_status_importacao.value = "Abrindo a planilha..."
                    _atualizar_pagina()

                    workbook = load_workbook(
                        arquivo,
                        read_only=True,
                        data_only=True,
                    )

                    if not workbook.sheetnames:
                        raise ValueError("A planilha não possui abas disponíveis.")

                    if nome_aba:
                        if nome_aba not in workbook.sheetnames:
                            raise ValueError(
                                f"Aba '{nome_aba}' não localizada. "
                                f"Abas disponíveis: {workbook.sheetnames}"
                            )
                        worksheet = workbook[nome_aba]
                    else:
                        worksheet = workbook[workbook.sheetnames[0]]

                    aba_utilizada = worksheet.title
                    linhas = worksheet.iter_rows(values_only=True)

                    try:
                        cabecalhos = next(linhas)
                    except StopIteration as exc:
                        raise ValueError("A planilha está vazia.") from exc

                    indice_nup = _localizar_coluna(cabecalhos, nome_coluna)
                    valores_nup = (
                        linha[indice_nup] if indice_nup < len(linha) else None
                        for linha in linhas
                    )

                    total_estimado = max(int(worksheet.max_row or 1) - 1, 0)
                    processados_estimados = 0

                    for lote in _iterar_lotes(valores_nup, tamanho_lote):
                        resultado = repositorio.inserir_nups_importados(
                            lote,
                            origem=ORIGEM_IMPORTACAO,
                            execucao_id=execucao_id,
                        )
                        lotes_processados += 1
                        processados_estimados += len(lote)

                        for chave in totais:
                            totais[chave] += int(resultado.get(chave, 0))

                        if total_estimado > 0:
                            percentual = min(
                                processados_estimados / total_estimado,
                                1.0,
                            )
                        else:
                            percentual = 0

                        progresso_importacao.value = percentual
                        txt_status_importacao.value = (
                            f"Lote {lotes_processados}: "
                            f"{_formatar_inteiro(totais['inseridos'])} inserido(s), "
                            f"{_formatar_inteiro(totais['ignorados'])} já existente(s), "
                            f"{_formatar_inteiro(totais['invalidos'])} inválido(s)."
                        )
                        _atualizar_pagina()

                    quantidade_depois = repositorio.quantidade()
                    progresso_importacao.value = 1
                    txt_quantidade.value = _formatar_inteiro(quantidade_depois)
                    txt_status_importacao.value = (
                        "Importação concluída. "
                        f"Inseridos: {_formatar_inteiro(totais['inseridos'])}; "
                        f"já existentes/duplicados: {_formatar_inteiro(totais['ignorados'])}; "
                        f"inválidos: {_formatar_inteiro(totais['invalidos'])}."
                    )

                    # Atualiza a grade para refletir imediatamente os novos NUPs.
                    atualizar()

                    resumo = (
                        "Importação concluída.\n\n"
                        f"Arquivo: {arquivo.name}\n"
                        f"Aba: {aba_utilizada}\n"
                        f"Coluna: {nome_coluna}\n"
                        f"Lotes processados: {_formatar_inteiro(lotes_processados)}\n"
                        f"NUPs recebidos: {_formatar_inteiro(totais['recebidos'])}\n"
                        f"NUPs válidos: {_formatar_inteiro(totais['validos'])}\n"
                        f"NUPs inseridos: {_formatar_inteiro(totais['inseridos'])}\n"
                        f"NUPs já existentes/duplicados: {_formatar_inteiro(totais['ignorados'])}\n"
                        f"NUPs inválidos: {_formatar_inteiro(totais['invalidos'])}\n"
                        f"Quantidade no banco antes: {_formatar_inteiro(quantidade_antes)}\n"
                        f"Quantidade no banco depois: {_formatar_inteiro(quantidade_depois)}"
                    )
                    if backup:
                        resumo += f"\nBackup anterior: {backup}"

                    mostrar_alerta(
                        ft,
                        page,
                        "NUPs importados",
                        resumo,
                        tipo="success",
                    )

                except Exception as ex:
                    txt_status_importacao.value = f"Falha na importação: {ex}"
                    mostrar_alerta(
                        ft,
                        page,
                        "Erro na importação de NUPs",
                        str(ex),
                        tipo="error",
                    )
                finally:
                    if workbook is not None:
                        try:
                            workbook.close()
                        except Exception:
                            pass
                    _definir_importando(False)

            threading.Thread(target=executar_importacao, daemon=True).start()

        file_picker.on_result = resultado_picker
        file_picker.pick_files(
            dialog_title="Selecione a planilha XLSX com os NUPs cadastrados",
            allowed_extensions=["xlsx"],
            allow_multiple=False,
        )

    # ======================================================
    # BACKUP MANUAL
    # ======================================================
    def criar_backup(e=None):
        if estado["importando"]:
            return
        try:
            backup_dir = Path(INTEGRACAO_DATA_DIR) / "backups"
            backup = backup_dir / (
                f"nups_cadastrados_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.sqlite3"
            )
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

    # ======================================================
    # LIMPEZA DO BANCO
    # ======================================================
    def limpar_banco(e=None):
        if estado["importando"]:
            mostrar_alerta(
                ft,
                page,
                "Importação em andamento",
                "A limpeza do banco ficará disponível após a conclusão da importação.",
                tipo="warning",
            )
            return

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
                backup = backup_dir / (
                    f"nups_cadastrados_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.sqlite3"
                )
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

    # ======================================================
    # ENTENDA MAIS
    # ======================================================
    def abrir_entenda_mais(e=None):
        dialogo = ft.AlertDialog(modal=True)

        def fechar(ev=None):
            _fechar_dialogo(page, dialogo)

        dialogo.title = ft.Text("Entenda Mais — Banco de NUPs cadastrados")
        dialogo.content = ft.Container(
            width=700,
            content=ft.Column(
                [
                    ft.Text(
                        "Este banco SQLite impede que um NUP já cadastrado seja enviado novamente para a aba "
                        "Apto Cadastro Sapiens Div.",
                        size=DEFAULT_FONT_SIZE,
                    ),
                    ft.Text(
                        "• Apenas cadastros concluídos com sucesso no Sapiens são inseridos automaticamente.\n"
                        "• Também é possível importar uma base histórica em formato .xlsx.\n"
                        "• Por padrão, a importação usa a primeira aba, a coluna NUP e lotes de 5.000 registros.\n"
                        "• O nome da aba, o nome da coluna e o tamanho do lote podem ser ajustados antes da seleção.\n"
                        "• O cabeçalho é comparado sem diferenciar maiúsculas/minúsculas ou acentuação.\n"
                        "• NUPs já existentes são ignorados; a importação é idempotente e não cria duplicidades.\n"
                        "• Quando habilitado e o banco já possui registros, é criado backup antes da importação.\n"
                        "• A consulta abaixo permite localizar NUPs e AUTOs já registrados.\n"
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

    # ======================================================
    # EVENTOS
    # ======================================================
    input_busca.on_submit = atualizar
    dropdown_limite.on_change = atualizar
    btn_importar.on_click = selecionar_planilha_importacao
    btn_atualizar.on_click = atualizar
    btn_backup.on_click = criar_backup
    btn_limpar.on_click = limpar_banco
    btn_entenda.on_click = abrir_entenda_mais

    # ======================================================
    # LAYOUT
    # ======================================================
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
                            "Consulte, importe, faça backup e mantenha a base usada para impedir cadastros duplicados.",
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Text(caminhos["banco_nups"], size=10, selectable=True),
                    ],
                    spacing=3,
                    expand=True,
                ),
                ft.Column(
                    [
                        ft.Text(
                            "NUPs cadastrados",
                            size=DEFAULT_FONT_SIZE,
                            color=ft.Colors.GREY_700,
                        ),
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

    painel_importacao = ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Icon(ft.Icons.UPLOAD_FILE, color=ft.Colors.BLUE_700),
                        ft.Text(
                            "Importar base histórica de NUPs",
                            size=DEFAULT_FONT_SIZE + 2,
                            weight="bold",
                        ),
                    ],
                    spacing=8,
                ),
                ft.Text(
                    "Selecione um arquivo .xlsx. A importação utiliza a mesma regra do importar_cadastrados_bd.py e "
                    "insere os registros diretamente neste banco local de NUPs.",
                    size=DEFAULT_FONT_SIZE,
                ),
                ft.Row(
                    [
                        input_aba_importacao,
                        input_coluna_importacao,
                        input_lote_importacao,
                        switch_backup_importacao,
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    [
                        btn_importar,
                        btn_atualizar,
                        btn_backup,
                        btn_limpar,
                        btn_entenda,
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                txt_arquivo_importacao,
                progresso_importacao,
                txt_status_importacao,
            ],
            spacing=10,
            tight=True,
        ),
        padding=12,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.BLUE_300),
        bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.BLUE),
    )

    consulta = ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        input_busca,
                        dropdown_limite,
                        ft.ElevatedButton(
                            "Pesquisar",
                            icon=ft.Icons.SEARCH,
                            on_click=atualizar,
                        ),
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
                painel_importacao,
                consulta,
            ],
            spacing=8,
            tight=True,
        )
    )
