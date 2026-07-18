# ==========================================================
# ABA SIOR - DOWNLOAD DE EDITAIS NA / NP E DOU
# ==========================================================
from __future__ import annotations

import os
import threading
import traceback
from collections import deque
from datetime import datetime
from typing import Any, Dict, List

import pandas as pd
from selenium.webdriver.common.by import By

import config
from navegador.sior_selenium_execution import (
    encerrar_navegador_sior,
    iniciar_sessao_sior,
    safe_get,
    sincronizar_cookies_navegador_para_session,
)
from requests_data.requisicoes_sior_download_editais import (
    COLUNAS_LOG,
    executar_download_editais,
    exportar_logs_download_editais,
    inicializar_tela_download_editais,
    normalizar_lista_editais,
    preparar_headers_download_editais,
    url_tela_categoria,
    validar_tipos_documento,
)
from utils.open_dir_downloads import abrir_pasta_exportacao
from utils.popups import mostrar_alerta


def aba_download_editais(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    # ======================================================
    # ESTADO
    # ======================================================
    pasta_base_saida = getattr(
        config,
        "caminho_padrao",
        os.path.join(os.path.expanduser("~"), "Downloads"),
    )
    os.makedirs(pasta_base_saida, exist_ok=True)

    estado = {
        "pasta_saida": None,
        "caminho_logs": None,
        "df_logs": pd.DataFrame(columns=COLUNAS_LOG),
        "editais": [],
        "tipos": [],
    }

    # ======================================================
    # CONTROLES DE ENTRADA
    # ======================================================
    input_editais = ft.TextField(
        label="Números dos editais — um por linha",
        hint_text="007/2022\n025/2022\n043/2022",
        multiline=True,
        min_lines=7,
        max_lines=12,
        height=210,
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )

    check_edital_na = ft.Checkbox(label="Edital NA", value=True)
    check_dou_na = ft.Checkbox(label="DOU NA", value=False)
    check_edital_np = ft.Checkbox(label="Edital NP", value=False)
    check_dou_np = ft.Checkbox(label="DOU NP", value=False)

    txt_selecao = ft.Text(
        "Selecionado: Edital NA",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.BLUE_700,
        weight="bold",
    )

    txt_saida = ft.Text(
        f"📁 Saída padrão: {pasta_base_saida}",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )

    btn_download = ft.ElevatedButton(
        "Iniciar downloads",
        icon=ft.Icons.DOWNLOAD,
        bgcolor=ft.Colors.GREEN_700,
        color=ft.Colors.WHITE,
    )
    btn_abrir_pasta = ft.ElevatedButton(
        "Abrir pasta de saída",
        icon=ft.Icons.FOLDER_OPEN,
        visible=False,
    )
    btn_abrir_logs = ft.ElevatedButton(
        "Abrir XLSX de logs",
        icon=ft.Icons.TABLE_VIEW,
        visible=False,
    )
    btn_limpar = ft.ElevatedButton(
        "Limpar",
        icon=ft.Icons.CLEANING_SERVICES,
    )

    # ======================================================
    # PAINEL DE PROGRESSO
    # ======================================================
    txt_percentual = ft.Text(
        "0,0%",
        size=20,
        weight="bold",
        color=ft.Colors.BLUE_700,
    )
    barra = ft.ProgressBar(value=0, expand=True)
    txt_status = ft.Text(
        "Aguardando o início dos downloads.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.BLUE_700,
        weight="bold",
        selectable=True,
    )
    txt_processados = ft.Text("0 / 0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_restantes = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_velocidade = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_previsao = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_tempo = ft.Text("00:00:00", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_eta = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_resultado = ft.Text(
        "Sucessos: 0 • Erros: 0 • Arquivos baixados: 0",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_700,
        selectable=True,
    )

    def criar_card_indicador(titulo: str, valor, icone):
        return ft.Container(
            content=ft.Row(
                controls=[
                    ft.Icon(icone, size=22, color=ft.Colors.BLUE_700),
                    ft.Column(
                        controls=[
                            ft.Text(
                                titulo,
                                size=max(10, DEFAULT_FONT_SIZE - 1),
                                color=ft.Colors.GREY_600,
                            ),
                            valor,
                        ],
                        spacing=1,
                    ),
                ],
                spacing=8,
            ),
            width=220,
            padding=10,
            border_radius=8,
            border=ft.border.all(1, ft.Colors.GREY_400),
            bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.ON_SURFACE),
        )

    painel_progresso = ft.Container(
        visible=False,
        content=ft.Column(
            controls=[
                ft.Row(
                    controls=[
                        ft.Row(
                            controls=[
                                ft.Icon(ft.Icons.DOWNLOAD, color=ft.Colors.BLUE_700),
                                ft.Text(
                                    "Acompanhamento do Download de Editais SIOR",
                                    size=DEFAULT_FONT_SIZE + 2,
                                    weight="bold",
                                ),
                            ],
                            spacing=8,
                        ),
                        txt_percentual,
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                txt_status,
                ft.Row(controls=[barra]),
                txt_resultado,
                ft.Row(
                    controls=[
                        criar_card_indicador(
                            "Processados",
                            txt_processados,
                            ft.Icons.CHECKLIST,
                        ),
                        criar_card_indicador(
                            "Restantes",
                            txt_restantes,
                            ft.Icons.PENDING_ACTIONS,
                        ),
                        criar_card_indicador(
                            "Velocidade média",
                            txt_velocidade,
                            ft.Icons.SPEED,
                        ),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    controls=[
                        criar_card_indicador(
                            "Previsão de término",
                            txt_previsao,
                            ft.Icons.EVENT_AVAILABLE,
                        ),
                        criar_card_indicador(
                            "Tempo restante",
                            txt_eta,
                            ft.Icons.HOURGLASS_BOTTOM,
                        ),
                        criar_card_indicador(
                            "Tempo decorrido",
                            txt_tempo,
                            ft.Icons.TIMER_OUTLINED,
                        ),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
            ],
            spacing=10,
        ),
        padding=14,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.BLUE_300),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.BLUE),
    )

    # ======================================================
    # LOGS / ARQUIVOS
    # ======================================================
    log_execucao = ft.TextField(
        label="📝 Últimos eventos relevantes",
        hint_text="A tela manterá somente os eventos principais; o detalhamento ficará no XLSX.",
        multiline=True,
        read_only=True,
        min_lines=6,
        max_lines=6,
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    arquivos_gerados = ft.Column(controls=[], spacing=5, visible=False)

    eventos_relevantes = deque(maxlen=8)
    lock_eventos = threading.RLock()
    lock_progresso = threading.RLock()
    estado_progresso: Dict[str, Any] = {}

    # ======================================================
    # HELPERS UI
    # ======================================================
    def fmt_numero(valor: Any) -> str:
        try:
            return f"{int(valor):,}".replace(",", ".")
        except Exception:
            return "0"

    def fmt_duracao(segundos: Any) -> str:
        if segundos is None:
            return "Calculando..."
        try:
            total = max(0, int(float(segundos)))
        except Exception:
            return "Calculando..."
        horas, resto = divmod(total, 3600)
        minutos, segundos_restantes = divmod(resto, 60)
        return f"{horas:02d}:{minutos:02d}:{segundos_restantes:02d}"

    def obter_tipos_selecionados() -> List[str]:
        selecionados = []
        if check_edital_na.value:
            selecionados.append("EDITAL_NA")
        if check_dou_na.value:
            selecionados.append("DOU_NA")
        if check_edital_np.value:
            selecionados.append("EDITAL_NP")
        if check_dou_np.value:
            selecionados.append("DOU_NP")
        return selecionados

    def nomes_tipos(tipos: List[str]) -> List[str]:
        mapa = {
            "EDITAL_NA": "Edital NA",
            "DOU_NA": "DOU NA",
            "EDITAL_NP": "Edital NP",
            "DOU_NP": "DOU NP",
        }
        return [mapa[tipo] for tipo in tipos if tipo in mapa]

    def atualizar_resumo_selecao(e=None):
        tipos = obter_tipos_selecionados()
        if tipos:
            txt_selecao.value = "Selecionado: " + ", ".join(nomes_tipos(tipos))
            txt_selecao.color = ft.Colors.BLUE_700
        else:
            txt_selecao.value = "Selecione ao menos um tipo de arquivo."
            txt_selecao.color = ft.Colors.RED_700
        try:
            page.update()
        except Exception:
            pass

    for checkbox in (check_edital_na, check_dou_na, check_edital_np, check_dou_np):
        checkbox.on_change = atualizar_resumo_selecao

    def _mensagem_relevante(mensagem: str) -> bool:
        texto = str(mensagem or "").strip()
        normalizado = texto.casefold()
        if texto.startswith(("❌", "⚠", "🚧", "🎉", "🔐", "🌐", "🚀")):
            return True
        termos = (
            "sessão recuperada",
            "telas de editais",
            "não localizado",
            "não está disponível",
            "download finalizado",
            "arquivo baixado",
            "falha",
            "expirada",
        )
        return any(termo in normalizado for termo in termos)

    def adicionar_log(mensagem: str):
        try:
            mensagem = str(mensagem or "").strip()
            if not mensagem or not _mensagem_relevante(mensagem):
                return
            with lock_eventos:
                horario = datetime.now().strftime("%H:%M:%S")
                eventos_relevantes.append(f"[{horario}] {mensagem}")
                log_execucao.value = "\n".join(eventos_relevantes)
        except Exception:
            pass

    def resetar_progresso(ocultar: bool = True):
        with lock_progresso:
            estado_progresso.clear()
            painel_progresso.visible = not ocultar
            barra.value = 0
            txt_percentual.value = "0,0%"
            txt_percentual.color = ft.Colors.BLUE_700
            txt_status.value = "Aguardando o início dos downloads."
            txt_status.color = ft.Colors.BLUE_700
            txt_processados.value = "0 / 0"
            txt_restantes.value = "0"
            txt_velocidade.value = "Calculando..."
            txt_previsao.value = "Calculando..."
            txt_eta.value = "Calculando..."
            txt_tempo.value = "00:00:00"
            txt_resultado.value = "Sucessos: 0 • Erros: 0 • Arquivos baixados: 0"

    def atualizar_progresso(dados: Dict[str, Any]):
        try:
            with lock_progresso:
                estado_progresso.update(dados or {})
                atual = estado_progresso
                total = int(atual.get("total") or 0)
                processados = int(atual.get("processados") or 0)
                restantes = int(
                    atual.get("restantes")
                    if atual.get("restantes") is not None
                    else max(0, total - processados)
                )
                percentual = max(
                    0.0,
                    min(100.0, float(atual.get("percentual") or 0.0)),
                )
                fase = str(atual.get("fase") or "processando")
                mensagem = str(atual.get("mensagem") or "Downloads em execução.")

                painel_progresso.visible = True
                barra.value = percentual / 100.0
                txt_percentual.value = f"{percentual:.1f}%".replace(".", ",")
                txt_processados.value = (
                    f"{fmt_numero(processados)} / {fmt_numero(total)}"
                )
                txt_restantes.value = fmt_numero(restantes)

                velocidade = atual.get("velocidade_documentos_min")
                txt_velocidade.value = (
                    "Calculando..."
                    if velocidade is None
                    else f"{float(velocidade):.1f} arquivos/min".replace(".", ",")
                )
                txt_previsao.value = atual.get("previsao_termino") or "Calculando..."
                txt_eta.value = fmt_duracao(atual.get("eta_segundos"))
                txt_tempo.value = fmt_duracao(atual.get("tempo_decorrido_segundos"))

                sucessos = int(atual.get("sucessos") or 0)
                erros = int(atual.get("erros") or 0)
                baixados = int(atual.get("arquivos_baixados") or 0)
                txt_resultado.value = (
                    f"Sucessos: {fmt_numero(sucessos)} • "
                    f"Erros: {fmt_numero(erros)} • "
                    f"Arquivos baixados: {fmt_numero(baixados)}"
                )

                if fase == "concluido":
                    txt_status.value = "✅ " + mensagem
                    txt_status.color = ft.Colors.GREEN_700
                    txt_percentual.color = ft.Colors.GREEN_700
                    barra.value = 1
                elif fase == "concluido_com_erros":
                    txt_status.value = "⚠️ " + mensagem
                    txt_status.color = ft.Colors.AMBER_800
                    txt_percentual.color = ft.Colors.AMBER_800
                    barra.value = 1
                elif fase == "erro":
                    txt_status.value = "❌ " + mensagem
                    txt_status.color = ft.Colors.RED_700
                    txt_percentual.color = ft.Colors.RED_700
                elif fase in ("preparando", "iniciando"):
                    txt_status.value = "🔐 " + mensagem
                    txt_status.color = ft.Colors.BLUE_700
                    txt_percentual.color = ft.Colors.BLUE_700
                else:
                    txt_status.value = "📥 " + mensagem
                    txt_status.color = ft.Colors.BLUE_700
                    txt_percentual.color = ft.Colors.BLUE_700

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

    def abrir_pasta(e=None):
        caminho = estado.get("pasta_saida")
        if not caminho:
            return
        try:
            abrir_pasta_exportacao(caminho)
        except Exception:
            try:
                os.startfile(caminho)
            except Exception as ex:
                mostrar_alerta(
                    ft,
                    page,
                    "Pasta de saída",
                    f"Não foi possível abrir a pasta automaticamente.\n{ex}\n\n{caminho}",
                    tipo="warning",
                )

    def abrir_logs(e=None):
        caminho = estado.get("caminho_logs")
        if not caminho:
            return
        try:
            os.startfile(caminho)
        except Exception as ex:
            mostrar_alerta(
                ft,
                page,
                "Logs da execução",
                f"Não foi possível abrir o XLSX automaticamente.\n{ex}\n\n{caminho}",
                tipo="warning",
            )

    def limpar(e=None):
        if btn_download.disabled:
            return
        input_editais.value = ""
        with lock_eventos:
            eventos_relevantes.clear()
            log_execucao.value = ""
        arquivos_gerados.controls.clear()
        arquivos_gerados.visible = False
        btn_abrir_pasta.visible = False
        btn_abrir_logs.visible = False
        estado.update(
            {
                "pasta_saida": None,
                "caminho_logs": None,
                "df_logs": pd.DataFrame(columns=COLUNAS_LOG),
                "editais": [],
                "tipos": [],
            }
        )
        resetar_progresso(ocultar=True)
        page.update()

    # ======================================================
    # EXECUÇÃO
    # ======================================================
    def iniciar_download(e=None):
        try:
            editais = normalizar_lista_editais(input_editais.value.splitlines())
            tipos = validar_tipos_documento(obter_tipos_selecionados())
        except Exception as ex:
            mostrar_alerta(
                ft,
                page,
                "Validação do Download de Editais",
                str(ex),
                tipo="error",
            )
            return

        total_itens = len(editais) * len(tipos)
        estado["editais"] = editais
        estado["tipos"] = tipos

        btn_download.disabled = True
        btn_download.text = "Processando..."
        btn_limpar.disabled = True
        for checkbox in (check_edital_na, check_dou_na, check_edital_np, check_dou_np):
            checkbox.disabled = True
        input_editais.disabled = True

        with lock_eventos:
            eventos_relevantes.clear()
            log_execucao.value = ""
        arquivos_gerados.controls.clear()
        arquivos_gerados.visible = False
        btn_abrir_pasta.visible = False
        btn_abrir_logs.visible = False
        estado["df_logs"] = pd.DataFrame(columns=COLUNAS_LOG)
        estado["pasta_saida"] = None
        estado["caminho_logs"] = None

        resetar_progresso(ocultar=False)
        atualizar_progresso(
            {
                "fase": "preparando",
                "mensagem": (
                    f"Preparando {len(editais)} edital(is) e {total_itens} arquivo(s) solicitado(s)."
                ),
                "processados": 0,
                "total": total_itens,
                "restantes": total_itens,
                "percentual": 0.0,
                "tempo_decorrido_segundos": 0.0,
                "velocidade_documentos_min": None,
                "eta_segundos": None,
                "previsao_termino": None,
                "sucessos": 0,
                "erros": 0,
                "arquivos_baixados": 0,
            }
        )

        bloquear()

        def task():
            navegador = None
            session = None
            try:
                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Download_Editais_SIOR_{ts}",
                )
                os.makedirs(pasta_saida, exist_ok=True)
                estado["pasta_saida"] = pasta_saida

                categorias = []
                if any(tipo.endswith("_NA") for tipo in tipos):
                    categorias.append("NA")
                if any(tipo.endswith("_NP") for tipo in tipos):
                    categorias.append("NP")

                adicionar_log("🔐 Iniciando sessão SIOR...")
                atualizar_progresso(
                    {
                        "fase": "preparando",
                        "mensagem": "Iniciando e validando a sessão do SIOR.",
                    }
                )
                navegador, session = iniciar_sessao_sior(log=adicionar_log)
                if navegador is None or session is None:
                    raise RuntimeError("Não foi possível iniciar a sessão SIOR.")

                primeira_categoria = categorias[0]
                tela_inicial = url_tela_categoria(primeira_categoria)
                adicionar_log(
                    f"🌐 Acessando a tela de Editais {primeira_categoria} do SIOR..."
                )
                sucesso_tela = safe_get(
                    navegador=navegador,
                    url=tela_inicial,
                    elemento_validacao=(By.TAG_NAME, "body"),
                    tentativas=3,
                    timeout_get=20,
                    timeout_elemento=10,
                    tempo_estabilizacao=1,
                )
                if not sucesso_tela:
                    raise RuntimeError(
                        f"Não foi possível acessar a tela de Editais {primeira_categoria} do SIOR."
                    )

                total_cookies = sincronizar_cookies_navegador_para_session(
                    navegador,
                    session,
                )
                preparar_headers_download_editais(session)
                inicializar_tela_download_editais(
                    session=session,
                    categorias=categorias,
                    log=adicionar_log,
                    renovar_guid=True,
                )
                adicionar_log(
                    f"🚀 Sessão validada com {total_cookies} cookie(s). "
                    f"Iniciando {total_itens} download(s)."
                )

                resultado = executar_download_editais(
                    session=session,
                    editais=editais,
                    tipos_documento=tipos,
                    pasta_destino=pasta_saida,
                    log=adicionar_log,
                    progresso=atualizar_progresso,
                )

                df_logs = resultado.get("logs", pd.DataFrame(columns=COLUNAS_LOG))
                estado["df_logs"] = df_logs
                caminho_logs = os.path.join(
                    pasta_saida,
                    f"logs_download_editais_{ts}.xlsx",
                )
                exportar_logs_download_editais(
                    caminho_saida=caminho_logs,
                    df_logs=df_logs,
                    editais=editais,
                    tipos_documento=tipos,
                )
                estado["caminho_logs"] = caminho_logs

                registrar_arquivo("Pasta dos documentos", pasta_saida)
                registrar_arquivo("XLSX de logs", caminho_logs)
                btn_abrir_pasta.visible = True
                btn_abrir_logs.visible = True

                sucessos = int(resultado.get("sucessos") or 0)
                erros = int(resultado.get("erros") or 0)
                mensagem = (
                    f"Downloads concluídos: {sucessos} arquivo(s) baixado(s) "
                    f"e {erros} erro(s)."
                )
                adicionar_log(f"🎉 {mensagem}")

                mostrar_alerta(
                    ft,
                    page,
                    "Download de Editais finalizado",
                    (
                        f"Arquivos baixados: {sucessos}\n"
                        f"Erros ou documentos não disponíveis: {erros}\n\n"
                        f"Pasta de saída:\n{pasta_saida}\n\n"
                        f"Logs:\n{caminho_logs}"
                    ),
                    tipo="success" if erros == 0 else "warning",
                )

                try:
                    abrir_pasta_exportacao(pasta_saida)
                except Exception:
                    pass

            except Exception as ex:
                adicionar_log(f"❌ Erro durante o download de editais: {ex}")
                atualizar_progresso(
                    {
                        "fase": "erro",
                        "mensagem": str(ex),
                    }
                )
                try:
                    traceback.print_exc()
                except Exception:
                    pass
                mostrar_alerta(
                    ft,
                    page,
                    "Erro no Download de Editais",
                    str(ex),
                    tipo="error",
                )

            finally:
                try:
                    if navegador:
                        encerrar_navegador_sior(navegador, log=adicionar_log)
                except Exception:
                    pass

                btn_download.disabled = False
                btn_download.text = "Iniciar downloads"
                btn_limpar.disabled = False
                input_editais.disabled = False
                for checkbox in (
                    check_edital_na,
                    check_dou_na,
                    check_edital_np,
                    check_dou_np,
                ):
                    checkbox.disabled = False
                desbloquear()
                try:
                    page.update()
                except Exception:
                    pass

        threading.Thread(target=task, daemon=True).start()

    btn_download.on_click = iniciar_download
    btn_abrir_pasta.on_click = abrir_pasta
    btn_abrir_logs.on_click = abrir_logs
    btn_limpar.on_click = limpar

    # ======================================================
    # RETORNO
    # ======================================================
    return ft.Column(
        controls=[
            ft.Row(
                [
                    ft.Text(
                        "SIOR > Download Editais",
                        size=10,
                        weight="bold",
                    )
                ],
                alignment="center",
            ),
            ft.Divider(),
            ft.Container(
                content=ft.Column(
                    controls=[
                        ft.Text(
                            "📚 Download de Editais NA/NP e publicações no DOU",
                            size=HEADING_FONT_SIZE,
                            weight="bold",
                        ),
                        ft.Text(
                            "Informe os números dos editais, um por linha, e selecione exatamente "
                            "quais documentos deverão ser baixados. Para cada categoria escolhida, "
                            "a aplicação consulta o ID do edital, acessa a tela de detalhes, localiza "
                            "o link seguro do Edital Completo ou do extrato publicado no DOU e salva "
                            "somente os arquivos marcados. O painel azul apresenta o percentual, "
                            "a velocidade média e a previsão dinâmica de término.",
                            size=DEFAULT_FONT_SIZE,
                            selectable=True,
                        ),
                        ft.Row(
                            controls=[
                                ft.Container(content=input_editais, expand=True),
                                ft.Container(
                                    width=330,
                                    padding=12,
                                    border_radius=10,
                                    border=ft.border.all(1, ft.Colors.GREY_500),
                                    content=ft.Column(
                                        controls=[
                                            ft.Text(
                                                "Arquivos a baixar",
                                                size=DEFAULT_FONT_SIZE + 1,
                                                weight="bold",
                                            ),
                                            check_edital_na,
                                            check_dou_na,
                                            check_edital_np,
                                            check_dou_np,
                                            ft.Divider(height=1),
                                            txt_selecao,
                                        ],
                                        spacing=2,
                                    ),
                                ),
                            ],
                            vertical_alignment=ft.CrossAxisAlignment.START,
                            wrap=True,
                        ),
                        ft.Row(
                            controls=[
                                btn_download,
                                btn_abrir_pasta,
                                btn_abrir_logs,
                                btn_limpar,
                            ],
                            wrap=True,
                            spacing=8,
                        ),
                        txt_saida,
                    ],
                    spacing=10,
                ),
                padding=15,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_600),
                bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
            ),
            painel_progresso,
            ft.Container(
                content=ft.Column(
                    controls=[
                        ft.Text(
                            "📋 Eventos relevantes da execução",
                            size=DEFAULT_FONT_SIZE + 1,
                            weight="bold",
                        ),
                        ft.Text(
                            "A tela mantém somente os 8 eventos mais recentes. "
                            "O resultado individual de cada arquivo permanece no XLSX de logs.",
                            size=max(10, DEFAULT_FONT_SIZE - 1),
                            color=ft.Colors.GREY_600,
                        ),
                        log_execucao,
                    ],
                    spacing=8,
                ),
                padding=10,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_600),
                bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
            ),
            arquivos_gerados,
        ],
        expand=True,
        spacing=10,
        scroll=ft.ScrollMode.AUTO,
    )