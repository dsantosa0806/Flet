# ==========================================================
# ABA ADMIN - SUPER SAPIENS DOWNLOAD DE PROCESSO POR NUP
# ==========================================================
import os
import threading
import traceback
from datetime import datetime

import pandas as pd

import config

from requests_data.requisicao_sapiens_download_processo import (
    LIMITE_NUPS,
    validar_lista_nups,
    formatar_nup,
    executar_download_processos_por_nup,
    exportar_logs_download_processos,
)
from utils.open_dir_downloads import abrir_pasta_exportacao
from utils.popups import mostrar_alerta


# ==========================================================
# TOKEN SUPER SAPIENS
# ==========================================================
def obter_token_sapiens_reaproveitado(log=None) -> str:
    """
    Reaproveita a camada de login/token já existente no projeto.
    Mantém import tardio para a aba não quebrar caso o arquivo esteja em
    navegador.login_super_sapiens no projeto final.
    """
    try:
        from navegador.login_super_sapiens import obter_token
    except Exception:
        try:
            from login_super_sapiens import obter_token
        except Exception as ex:
            raise RuntimeError(
                "Não foi possível importar a função obter_token do Super Sapiens. "
                "Confirme se o arquivo navegador/login_super_sapiens.py está no projeto. "
                f"Detalhe: {ex}"
            )

    if log:
        log("🔐 Obtendo token do Super Sapiens pela rotina já existente...")

    token = obter_token()

    if not token:
        raise RuntimeError("Não foi possível obter token JWT válido do Super Sapiens.")

    return token


# ==========================================================
# ABA
# ==========================================================
def aba_admin_sapiens_download_processo(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    alerta_dialogo = ft.AlertDialog(
        modal=True,
        title=ft.Text(""),
        content=ft.Text(""),
        actions=[],
        open=False,
    )

    page.dialog = alerta_dialogo

    pasta_base_saida = getattr(
        config,
        "PASTA_EXPORT_ADMIN",
        r"C:\Downloads",
    )

    os.makedirs(
        pasta_base_saida,
        exist_ok=True,
    )

    estado = {
        "nups": [],
        "df_logs": pd.DataFrame(),
        "df_juntadas": pd.DataFrame(),
        "logs_interface": [],
        "caminho_xlsx": None,
        "pasta_saida": None,
        "arquivos_pdf": [],
    }

    # ======================================================
    # CONTROLES
    # ======================================================
    titulo = ft.Text(
        "Download de Processo por NUP - Super Sapiens",
        size=HEADING_FONT_SIZE,
        weight="bold",
    )

    descricao = ft.Text(
        (
            "Informe até 100 NUPs. A rotina localiza o processo no Super Sapiens, "
            "lista as juntadas no visualizador, baixa os componentes digitais e gera "
            "um PDF único final por processo."
        ),
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_700,
        selectable=True,
    )

    input_nups = ft.TextField(
        label="NUPs do processo",
        hint_text=(
            "Exemplo: 50630.424147/2020-03\n"
            "Aceita também: 50630424147202003\n"
            "Separe por linha, vírgula ou ponto e vírgula."
        ),
        multiline=True,
        min_lines=5,
        max_lines=8,
        expand=True,
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )

    txt_saida = ft.Text(
        f"📁 Saída padrão: {pasta_base_saida}",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )

    switch_apenas_administrativo = ft.Switch(
        label="Baixar apenas o processo administrativo?",
        value=False,
        tooltip=(
            "Ativado: baixa e mescla apenas arquivos PDF. "
            "Desativado: baixa todos os arquivos, incluindo HTML, converte e renderiza antes da mesclagem."
        ),
    )

    txt_info_modo_download = ft.Text(
        (
            "Modo completo: baixa PDFs e também arquivos HTML, convertendo/renderizando para PDF. "
            "Esse fluxo costuma levar em média 2 minutos por processo, conforme a quantidade de arquivos."
        ),
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_700,
        selectable=True,
    )

    def atualizar_texto_modo_download(e=None):
        if switch_apenas_administrativo.value:
            txt_info_modo_download.value = (
                "Modo apenas processo administrativo: serão baixados e mesclados somente os arquivos PDF. "
                "Arquivos HTML serão ignorados, sem conversão/renderização."
            )
            txt_info_modo_download.color = ft.Colors.BLUE_700
        else:
            txt_info_modo_download.value = (
                "Modo completo: baixa PDFs e também arquivos HTML, convertendo/renderizando para PDF. "
                "Esse fluxo costuma levar em média 2 minutos por processo, conforme a quantidade de arquivos."
            )
            txt_info_modo_download.color = ft.Colors.GREY_700
        page.update()

    switch_apenas_administrativo.on_change = atualizar_texto_modo_download

    txt_validacao = ft.Text(
        "",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_700,
        visible=False,
        selectable=True,
    )

    btn_validar = ft.ElevatedButton(
        "Validar NUPs",
        icon=ft.Icons.FACT_CHECK_OUTLINED,
    )

    btn_executar = ft.ElevatedButton(
        "Iniciar Download",
        icon=ft.Icons.DOWNLOAD,
        bgcolor="green",
        color="white",
    )

    btn_abrir_pasta = ft.ElevatedButton(
        "Abrir pasta gerada",
        icon=ft.Icons.FOLDER_OPEN,
        visible=False,
    )

    btn_abrir_xlsx = ft.ElevatedButton(
        "Abrir XLSX de logs",
        icon=ft.Icons.TABLE_VIEW,
        visible=False,
    )

    btn_limpar_logs = ft.ElevatedButton(
        "Limpar logs",
        icon=ft.Icons.CLEANING_SERVICES,
    )

    progress = ft.ProgressBar(
        width=500,
        visible=False,
    )

    status = ft.Text(
        "",
        size=DEFAULT_FONT_SIZE,
        color="blue",
        visible=False,
        selectable=True,
    )

    log_execucao = ft.TextField(
        label="📝 Logs do Download de Processo",
        multiline=True,
        read_only=True,
        expand=True,
        min_lines=16,
        max_lines=16,
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )

    arquivos_gerados = ft.Column(
        controls=[],
        spacing=5,
        visible=False,
    )

    tabela_preview = ft.DataTable(
        columns=[
            ft.DataColumn(ft.Text("NUP", size=DEFAULT_FONT_SIZE)),
        ],
        rows=[],
        visible=False,
        data_text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )

    container_preview = ft.Container(
        content=ft.Column(
            controls=[
                ft.Text(
                    "Prévia dos NUPs validados",
                    size=DEFAULT_FONT_SIZE + 1,
                    weight="bold",
                ),
                tabela_preview,
            ],
            spacing=8,
            scroll=ft.ScrollMode.AUTO,
        ),
        height=180,
        padding=10,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_600),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
        visible=False,
    )

    container_logs = ft.Container(
        content=ft.Column(
            controls=[
                ft.Text(
                    "📋 Logs da Execução",
                    size=DEFAULT_FONT_SIZE + 1,
                    weight="bold",
                ),
                log_execucao,
            ],
            spacing=10,
            scroll=ft.ScrollMode.AUTO,
        ),
        height=360,
        padding=10,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_600),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
    )

    # ======================================================
    # HELPERS UI
    # ======================================================
    def adicionar_log(mensagem: str):
        try:
            horario = datetime.now().strftime("%H:%M:%S")
            data_hora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

            log_execucao.value += f"[{horario}] {mensagem}\n"
            estado["logs_interface"].append({"DataHora": data_hora, "Mensagem": mensagem})

            status.value = mensagem
            status.visible = True
            page.update()
        except Exception:
            pass

    def registrar_arquivo(label: str, caminho: str):
        arquivos_gerados.controls.append(
            ft.Text(
                f"✅ {label}: {caminho}",
                size=DEFAULT_FONT_SIZE,
                selectable=True,
            )
        )
        arquivos_gerados.visible = True

    def set_processando(processando: bool, texto_status: str = None):
        btn_validar.disabled = processando
        btn_executar.disabled = processando
        btn_limpar_logs.disabled = processando
        input_nups.disabled = processando
        switch_apenas_administrativo.disabled = processando
        progress.visible = processando
        progress.value = None if processando else 0

        if texto_status:
            status.value = texto_status
            status.visible = True

        page.update()

    def atualizar_preview(nups):
        tabela_preview.rows.clear()

        for nup in nups[:10]:
            tabela_preview.rows.append(
                ft.DataRow(
                    cells=[
                        ft.DataCell(
                            ft.Text(
                                formatar_nup(nup),
                                size=DEFAULT_FONT_SIZE,
                                selectable=True,
                            )
                        )
                    ]
                )
            )

        tabela_preview.visible = bool(nups)
        container_preview.visible = bool(nups)

        complemento = "" if len(nups) <= 10 else f" | exibindo 10 de {len(nups)}"
        txt_validacao.value = f"✅ {len(nups)} NUP(s) válido(s) para execução{complemento}."
        txt_validacao.color = ft.Colors.GREEN_700
        txt_validacao.visible = True

        page.update()

    def validar_nups(e=None):
        try:
            nups = validar_lista_nups(input_nups.value)
            estado["nups"] = nups
            atualizar_preview(nups)
            return nups

        except Exception as ex:
            estado["nups"] = []
            tabela_preview.rows.clear()
            tabela_preview.visible = False
            container_preview.visible = False

            txt_validacao.value = str(ex)
            txt_validacao.color = ft.Colors.RED_700
            txt_validacao.visible = True

            mostrar_alerta(
                ft,
                page,
                "Validação dos NUPs",
                str(ex),
                tipo="warning",
            )
            page.update()
            return []

    def limpar_logs(e=None):
        estado["nups"] = []
        estado["df_logs"] = pd.DataFrame()
        estado["df_juntadas"] = pd.DataFrame()
        estado["logs_interface"] = []
        estado["caminho_xlsx"] = None
        estado["pasta_saida"] = None
        estado["arquivos_pdf"] = []

        log_execucao.value = ""
        status.value = ""
        status.visible = False
        progress.visible = False
        progress.value = 0

        txt_validacao.value = ""
        txt_validacao.visible = False
        tabela_preview.rows.clear()
        tabela_preview.visible = False
        container_preview.visible = False

        arquivos_gerados.controls.clear()
        arquivos_gerados.visible = False
        btn_abrir_pasta.visible = False
        btn_abrir_xlsx.visible = False

        page.update()

    def abrir_pasta(e=None):
        caminho = estado.get("pasta_saida")

        if caminho and os.path.exists(caminho):
            abrir_pasta_exportacao(caminho)
        else:
            mostrar_alerta(
                ft,
                page,
                "Pasta não encontrada",
                "A pasta da execução ainda não foi gerada ou não está disponível.",
                tipo="warning",
            )
            page.update()

    def abrir_xlsx(e=None):
        caminho = estado.get("caminho_xlsx")

        if caminho and os.path.exists(caminho):
            abrir_pasta_exportacao(caminho)
        else:
            mostrar_alerta(
                ft,
                page,
                "Arquivo não encontrado",
                "O XLSX de logs ainda não foi gerado ou não está disponível.",
                tipo="warning",
            )
            page.update()

    def exportar_logs_em_erro():
        try:
            pasta_saida = estado.get("pasta_saida")

            if not pasta_saida:
                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Download_Processos_NUP_ERRO_{ts}",
                )
                os.makedirs(pasta_saida, exist_ok=True)
                estado["pasta_saida"] = pasta_saida

            caminho_xlsx = os.path.join(
                pasta_saida,
                f"logs_download_processos_nup_erro_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.xlsx",
            )

            df_logs = pd.DataFrame(estado.get("logs_interface", []))
            exportar_logs_download_processos(
                caminho_xlsx=caminho_xlsx,
                df_logs=df_logs,
                df_juntadas=estado.get("df_juntadas", pd.DataFrame()),
            )

            estado["caminho_xlsx"] = caminho_xlsx
            registrar_arquivo("XLSX de logs da execução com erro", caminho_xlsx)
            btn_abrir_xlsx.visible = True

        except Exception as ex:
            try:
                log_execucao.value += f"\nFalha ao exportar logs de erro: {ex}"
            except Exception:
                pass

    def executar(e=None):
        nups = validar_nups()

        if not nups:
            return

        def worker():
            bloquear()
            set_processando(True, "Executando download dos processos...")

            try:
                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Download_Processos_NUP_{ts}",
                )
                os.makedirs(pasta_saida, exist_ok=True)
                estado["pasta_saida"] = pasta_saida

                apenas_administrativo = bool(switch_apenas_administrativo.value)

                adicionar_log(f"📁 Pasta da execução: {pasta_saida}")
                adicionar_log(f"📌 Total de NUPs validados: {len(nups)}")

                if apenas_administrativo:
                    adicionar_log(
                        "🔘 Modo selecionado pelo usuário: Apenas processo administrativo. "
                        "Serão baixados somente PDFs; HTML não será convertido."
                    )
                else:
                    adicionar_log(
                        "🔘 Modo selecionado pelo usuário: Todos os arquivos. "
                        "HTML será convertido/renderizado para PDF. Tempo médio estimado: 2 min por processo."
                    )

                token = obter_token_sapiens_reaproveitado(log=adicionar_log)

                resultado = executar_download_processos_por_nup(
                    token=token,
                    nups=nups,
                    diretorio_saida=pasta_saida,
                    log=adicionar_log,
                    apenas_processo_administrativo=apenas_administrativo,
                )

                estado["arquivos_pdf"] = resultado.get("arquivos", [])
                estado["df_logs"] = resultado.get("df_logs", pd.DataFrame())
                estado["df_juntadas"] = resultado.get("df_juntadas", pd.DataFrame())
                estado["caminho_xlsx"] = resultado.get("caminho_xlsx")
                estado["pasta_saida"] = resultado.get("diretorio_saida")

                if estado["caminho_xlsx"]:
                    registrar_arquivo("XLSX de logs", estado["caminho_xlsx"])
                    btn_abrir_xlsx.visible = True

                for caminho_pdf in estado["arquivos_pdf"][:20]:
                    registrar_arquivo("PDF baixado", caminho_pdf)

                if len(estado["arquivos_pdf"]) > 20:
                    registrar_arquivo(
                        "PDFs adicionais",
                        f"{len(estado['arquivos_pdf']) - 20} arquivo(s) adicional(is) na pasta gerada",
                    )

                btn_abrir_pasta.visible = True

                total_sucesso = 0
                total_erro = 0

                try:
                    df_logs = estado["df_logs"]
                    status_series = df_logs["Status"].astype(str).str.upper()
                    total_sucesso = int((status_series == "SUCESSO").sum()) if not df_logs.empty else 0
                    total_erro = int((status_series != "SUCESSO").sum()) if not df_logs.empty else 0
                except Exception:
                    pass

                adicionar_log(
                    f"✅ Execução concluída. Sucesso: {total_sucesso} | Pendências/erros: {total_erro}."
                )

                mostrar_alerta(
                    ft,
                    page,
                    "Download concluído",
                    (
                        f"Processamento finalizado.\n"
                        f"PDFs baixados: {len(estado['arquivos_pdf'])}\n"
                        f"XLSX de logs: {estado.get('caminho_xlsx')}"
                    ),
                    tipo="success",
                )

            except Exception as ex:
                erro = str(ex)
                adicionar_log(f"❌ Erro durante execução: {erro}")
                adicionar_log(traceback.format_exc())
                exportar_logs_em_erro()

                mostrar_alerta(
                    ft,
                    page,
                    "Erro na execução",
                    erro,
                    tipo="error",
                )

            finally:
                desbloquear()
                set_processando(False, "Execução finalizada.")

        threading.Thread(target=worker, daemon=True).start()

    btn_validar.on_click = validar_nups
    btn_executar.on_click = executar
    btn_abrir_pasta.on_click = abrir_pasta
    btn_abrir_xlsx.on_click = abrir_xlsx
    btn_limpar_logs.on_click = limpar_logs

    # ======================================================
    # LAYOUT
    # ======================================================
    return ft.Column(
        controls=[
            ft.Row(
                [
                    ft.Text(
                        "> Sapiens > Download P.A's",
                        size=10,
                        weight="bold"
                    )
                ],
                alignment="center"
            ),
            titulo,
            descricao,
            txt_saida,
            ft.Container(
                content=ft.Column(
                    controls=[
                        switch_apenas_administrativo,
                        txt_info_modo_download,
                    ],
                    spacing=4,
                ),
                padding=10,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_400),
                bgcolor=ft.Colors.with_opacity(0.035, ft.Colors.ON_SURFACE),
            ),
            ft.Container(
                content=input_nups,
                padding=10,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_600),
                bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
            ),
            ft.Row(
                controls=[
                    btn_validar,
                    btn_executar,
                    btn_abrir_pasta,
                    btn_abrir_xlsx,
                    btn_limpar_logs,
                ],
                wrap=True,
                spacing=10,
            ),
            txt_validacao,
            container_preview,
            progress,
            status,
            arquivos_gerados,
            container_logs,
            ft.Text(
                (
                    f"Observação: limite de {LIMITE_NUPS} NUPs por tentativa. "
                    "No modo completo, os arquivos HTML são renderizados e convertidos para PDF, "
                    "o que costuma levar em média 2 minutos por processo."
                ),
                size=DEFAULT_FONT_SIZE,
                color=ft.Colors.GREY_600,
                selectable=True,
            ),
        ],
        spacing=12,
        expand=True,
        scroll=ft.ScrollMode.AUTO,
    )
