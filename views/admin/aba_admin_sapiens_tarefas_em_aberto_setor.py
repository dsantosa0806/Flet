# ==========================================================
# ABA ADMIN - SUPER SAPIENS
# TAREFAS EM ABERTO EM UM SETOR
# ==========================================================
from __future__ import annotations

import os
import threading
import traceback
from datetime import datetime, timedelta

import pandas as pd

import config

from navegador.login_super_sapiens import (
    carregar_token_de_arquivo,
    obter_token,
    parar_refresh_token_periodico,
    refresh_token_periodicamente,
    renovar_token_agora,
)
from requests_data.requisicao_tarefas_em_aberto_setor import (
    SETOR_ID_PADRAO,
    SETORES_DISPONIVEIS,
    consolidar_csvs_tarefas,
    executar_fluxo_tarefas_em_aberto_setor,
    listar_especies_tarefas_csv,
)
from requests_data.requisicao_varredura_nucred import (
    SETOR_NUCRED_ID,
    executar_varredura_nucred,
)
from utils.popups import mostrar_alerta


def aba_admin_sapiens_tarefas_em_aberto_setor(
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

    pasta_base_saida = getattr(config, "PASTA_EXPORT_ADMIN", r"C:\Downloads")

    txt_saida = ft.Text(
        f"📁 Saída padrão: {pasta_base_saida}",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )

    checkboxes_setores = {}
    for setor_id, setor_nome in SETORES_DISPONIVEIS.items():
        checkboxes_setores[setor_id] = ft.Checkbox(
            label=f"{setor_nome} ({setor_id})",
            value=(setor_id == SETOR_ID_PADRAO),
        )

    # A seleção de espécies é carregada somente após o CSV do NUCRED ser gerado.
    checkboxes_especies = {}
    estado_preparacao_nucred = {
        "arquivo_csv": None,
        "pasta_varredura": None,
        "itens": [],
        "total_relatorio": 0,
    }

    txt_especies_resumo = ft.Text(
        "Nenhuma espécie selecionada.",
        size=DEFAULT_FONT_SIZE,
        weight="bold",
    )
    txt_especies_detalhe = ft.Text(
        "Gere o relatório NUCRED para carregar as opções.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
    )
    coluna_especies = ft.Column(
        controls=[],
        spacing=2,
        scroll=ft.ScrollMode.AUTO,
        height=280,
    )

    btn_selecionar_todas_especies = ft.OutlinedButton(
        "Selecionar todas",
        icon=ft.Icons.SELECT_ALL,
    )
    btn_limpar_especies = ft.OutlinedButton(
        "Limpar seleção",
        icon=ft.Icons.CLEAR_ALL,
    )
    btn_iniciar_varredura_especies = ft.ElevatedButton(
        "Iniciar varredura das espécies selecionadas",
        icon=ft.Icons.MANAGE_SEARCH,
        bgcolor=ft.Colors.BLUE_700,
        color=ft.Colors.WHITE,
        disabled=True,
    )

    seletor_multiespecies = ft.ExpansionTile(
        title=ft.Text(
            "Espécies da tarefa — seleção múltipla",
            size=DEFAULT_FONT_SIZE + 1,
            weight="bold",
        ),
        subtitle=txt_especies_resumo,
        controls=[
            ft.Container(
                content=ft.Column(
                    controls=[
                        txt_especies_detalhe,
                        ft.Row(
                            controls=[
                                btn_selecionar_todas_especies,
                                btn_limpar_especies,
                            ],
                            wrap=True,
                        ),
                        ft.Divider(height=1),
                        coluna_especies,
                    ],
                    spacing=8,
                ),
                padding=10,
            )
        ],
    )

    painel_selecao_especies = ft.Container(
        visible=False,
        content=ft.Column(
            controls=[
                ft.Row(
                    controls=[
                        ft.Icon(ft.Icons.FILTER_ALT, color=ft.Colors.BLUE_700),
                        ft.Text(
                            "Filtro da varredura NUCRED",
                            size=DEFAULT_FONT_SIZE + 2,
                            weight="bold",
                        ),
                    ],
                    spacing=8,
                ),
                ft.Text(
                    (
                        "O XLSX já foi baixado e convertido. Abra o seletor abaixo, "
                        "marque uma ou mais espécies e inicie apenas o bloco necessário. "
                        "O percentual e a previsão dinâmica considerarão somente as tarefas filtradas."
                    ),
                    size=DEFAULT_FONT_SIZE,
                ),
                seletor_multiespecies,
                ft.Row(
                    controls=[btn_iniciar_varredura_especies],
                    wrap=True,
                ),
            ],
            spacing=10,
        ),
        padding=14,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.BLUE_300),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.BLUE),
    )

    btn_executar = ft.ElevatedButton(
        "Gerar XLSX e CSV",
        icon=ft.Icons.PLAY_ARROW,
        bgcolor="green",
        color="white",
    )

    btn_abrir_csv = ft.ElevatedButton(
        "Abrir CSV consolidado",
        icon=ft.Icons.TABLE_VIEW,
        visible=False,
    )

    btn_abrir_varredura = ft.ElevatedButton(
        "Abrir varredura NUCRED",
        icon=ft.Icons.MANAGE_SEARCH,
        visible=False,
    )

    btn_abrir_pasta = ft.ElevatedButton(
        "Abrir pasta de saída",
        icon=ft.Icons.FOLDER_OPEN,
        visible=False,
    )

    progress = ft.ProgressBar(width=500, visible=False)

    txt_varredura_percentual = ft.Text(
        "0,0%",
        size=20,
        weight="bold",
        color=ft.Colors.BLUE_700,
    )
    barra_varredura = ft.ProgressBar(
        value=0,
        expand=True,
    )
    txt_varredura_status = ft.Text(
        "Aguardando o início da varredura.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.BLUE_700,
        weight="bold",
    )
    txt_varredura_processados = ft.Text("0 / 0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_varredura_restantes = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_varredura_velocidade = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_varredura_previsao = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_varredura_tempo = ft.Text("00:00:00", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_varredura_eta = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_varredura_retomados = ft.Text("", size=DEFAULT_FONT_SIZE, color=ft.Colors.GREY_600)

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

    painel_progresso_varredura = ft.Container(
        visible=False,
        content=ft.Column(
            controls=[
                ft.Row(
                    controls=[
                        ft.Row(
                            controls=[
                                ft.Icon(ft.Icons.MANAGE_SEARCH, color=ft.Colors.BLUE_700),
                                ft.Text(
                                    "Varredura detalhada NUCRED",
                                    size=DEFAULT_FONT_SIZE + 2,
                                    weight="bold",
                                ),
                            ],
                            spacing=8,
                        ),
                        txt_varredura_percentual,
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
                txt_varredura_status,
                ft.Row(
                    controls=[barra_varredura],
                ),
                txt_varredura_retomados,
                ft.Row(
                    controls=[
                        criar_card_indicador(
                            "Processadas",
                            txt_varredura_processados,
                            ft.Icons.CHECKLIST,
                        ),
                        criar_card_indicador(
                            "Restantes",
                            txt_varredura_restantes,
                            ft.Icons.PENDING_ACTIONS,
                        ),
                        criar_card_indicador(
                            "Velocidade média",
                            txt_varredura_velocidade,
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
                            txt_varredura_previsao,
                            ft.Icons.EVENT_AVAILABLE,
                        ),
                        criar_card_indicador(
                            "Tempo restante",
                            txt_varredura_eta,
                            ft.Icons.HOURGLASS_BOTTOM,
                        ),
                        criar_card_indicador(
                            "Tempo decorrido",
                            txt_varredura_tempo,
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

    status = ft.Text(
        "",
        size=DEFAULT_FONT_SIZE,
        color="blue",
        visible=False,
    )

    log_execucao = ft.TextField(
        label="📝 Logs de execução",
        multiline=True,
        read_only=True,
        expand=True,
        min_lines=18,
        max_lines=18,
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )

    arquivos_gerados = ft.Column(
        controls=[],
        spacing=5,
        visible=False,
    )

    pasta_saida_atual = {"path": None}
    arquivo_csv_atual = {"path": None}
    arquivo_varredura_nucred_atual = {"path": None}
    registros_logs = []
    lock_logs = threading.RLock()
    lock_progresso = threading.RLock()
    estado_progresso_varredura = {}

    def fmt_numero(valor: int) -> str:
        return f"{int(valor):,}".replace(",", ".")

    def fmt_duracao(segundos) -> str:
        if segundos is None:
            return "Calculando..."
        try:
            total_segundos = max(0, int(float(segundos)))
        except (TypeError, ValueError):
            return "Calculando..."

        horas, resto = divmod(total_segundos, 3600)
        minutos, segundos_restantes = divmod(resto, 60)
        return f"{horas:02d}:{minutos:02d}:{segundos_restantes:02d}"

    def resetar_progresso_varredura():
        with lock_progresso:
            estado_progresso_varredura.clear()
            painel_progresso_varredura.visible = False
            barra_varredura.value = 0
            txt_varredura_percentual.value = "0,0%"
            txt_varredura_percentual.color = ft.Colors.BLUE_700
            txt_varredura_status.value = "Aguardando o início da varredura."
            txt_varredura_status.color = ft.Colors.BLUE_700
            txt_varredura_processados.value = "0 / 0"
            txt_varredura_restantes.value = "0"
            txt_varredura_velocidade.value = "Calculando..."
            txt_varredura_previsao.value = "Calculando..."
            txt_varredura_eta.value = "Calculando..."
            txt_varredura_tempo.value = "00:00:00"
            txt_varredura_retomados.value = ""

    def atualizar_progresso_varredura(dados: dict):
        try:
            with lock_progresso:
                estado_progresso_varredura.update(dados or {})
                estado = estado_progresso_varredura
                if str(estado.get("fase") or "") != "bloqueio":
                    estado.pop("espera_segundos", None)

                total = int(estado.get("total") or 0)
                processados = int(estado.get("processados") or 0)
                restantes = int(estado.get("restantes") or max(0, total - processados))
                percentual = float(estado.get("percentual") or 0.0)
                percentual = max(0.0, min(100.0, percentual))
                fase = str(estado.get("fase") or "processando")
                mensagem = str(estado.get("mensagem") or "Varredura em execução.")

                painel_progresso_varredura.visible = True
                barra_varredura.value = percentual / 100.0
                txt_varredura_percentual.value = (
                    f"{percentual:.1f}%".replace(".", ",")
                )
                txt_varredura_processados.value = (
                    f"{fmt_numero(processados)} / {fmt_numero(total)}"
                )
                txt_varredura_restantes.value = fmt_numero(restantes)

                velocidade = estado.get("velocidade_linhas_min")
                if velocidade is None:
                    txt_varredura_velocidade.value = "Calculando..."
                else:
                    txt_varredura_velocidade.value = (
                        f"{float(velocidade):.1f} linhas/min".replace(".", ",")
                    )

                eta_exibicao = estado.get("eta_segundos")
                previsao_exibicao = estado.get("previsao_termino")
                if fase == "bloqueio":
                    try:
                        espera_bloqueio = int(estado.get("espera_segundos") or 0)
                    except (TypeError, ValueError):
                        espera_bloqueio = 0
                    if eta_exibicao is not None:
                        eta_exibicao = float(eta_exibicao) + espera_bloqueio
                        previsao_exibicao = (
                            datetime.now() + timedelta(seconds=eta_exibicao)
                        ).strftime("%d/%m/%Y %H:%M:%S")

                txt_varredura_previsao.value = (
                    previsao_exibicao or "Calculando..."
                )
                txt_varredura_eta.value = fmt_duracao(eta_exibicao)
                txt_varredura_tempo.value = fmt_duracao(
                    estado.get("tempo_decorrido_segundos")
                )

                retomados = int(estado.get("retomados") or 0)
                txt_varredura_retomados.value = (
                    f"♻️ {fmt_numero(retomados)} linhas recuperadas do checkpoint."
                    if retomados
                    else ""
                )

                if fase == "concluido":
                    txt_varredura_status.value = "✅ " + mensagem
                    txt_varredura_status.color = ft.Colors.GREEN_700
                    txt_varredura_percentual.color = ft.Colors.GREEN_700
                    barra_varredura.value = 1
                elif fase == "bloqueio":
                    txt_varredura_status.value = "🚧 " + mensagem
                    txt_varredura_status.color = ft.Colors.ORANGE_700
                    txt_varredura_percentual.color = ft.Colors.ORANGE_700
                elif fase == "autenticacao":
                    txt_varredura_status.value = "🔐 " + mensagem
                    txt_varredura_status.color = ft.Colors.BLUE_700
                    txt_varredura_percentual.color = ft.Colors.BLUE_700
                elif fase == "erro":
                    txt_varredura_status.value = "❌ " + mensagem
                    txt_varredura_status.color = ft.Colors.RED_700
                    txt_varredura_percentual.color = ft.Colors.RED_700
                else:
                    txt_varredura_status.value = "🔎 " + mensagem
                    txt_varredura_status.color = ft.Colors.BLUE_700
                    txt_varredura_percentual.color = ft.Colors.BLUE_700

                page.update()
        except Exception:
            pass

    # ======================================================
    # FUNÇÕES AUXILIARES
    # ======================================================
    def adicionar_log(mensagem: str, nivel: str = "INFO"):
        try:
            with lock_logs:
                agora = datetime.now()
                horario = agora.strftime("%H:%M:%S")
                data_hora = agora.strftime("%Y-%m-%d %H:%M:%S")
                mensagem = str(mensagem)

                log_execucao.value = (log_execucao.value or "") + f"[{horario}] {mensagem}\n"
                registros_logs.append({
                    "DataHora": data_hora,
                    "Nivel": nivel,
                    "Mensagem": mensagem,
                })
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
        page.update()

    def salvar_logs_xlsx(pasta_saida: str) -> str:
        os.makedirs(pasta_saida, exist_ok=True)
        caminho_logs = os.path.join(
            pasta_saida,
            "Logs_Tarefas_Em_Aberto_Setores.xlsx",
        )

        df_logs = pd.DataFrame(registros_logs)
        if df_logs.empty:
            df_logs = pd.DataFrame([{
                "DataHora": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "Nivel": "INFO",
                "Mensagem": "Nenhum log registrado.",
            }])

        with pd.ExcelWriter(caminho_logs, engine="openpyxl") as writer:
            df_logs.to_excel(writer, sheet_name="Logs", index=False)

        return caminho_logs

    def abrir_caminho(caminho: str, descricao: str):
        try:
            if not caminho or not os.path.exists(caminho):
                raise FileNotFoundError(f"{descricao} não encontrado.")

            os.startfile(os.path.normpath(caminho))
            adicionar_log(f"📂 {descricao} aberto: {caminho}")
        except Exception as ex:
            adicionar_log(
                f"⚠️ Não foi possível abrir {descricao.lower()}: {ex}",
                nivel="ERRO",
            )
            mostrar_alerta(
                ft,
                page,
                f"Abrir {descricao}",
                f"Não foi possível abrir automaticamente.\n\n{ex}",
                tipo="warning",
            )

    def setores_selecionados():
        return [
            (setor_id, SETORES_DISPONIVEIS[setor_id])
            for setor_id, checkbox in checkboxes_setores.items()
            if checkbox.value
        ]

    def especies_selecionadas():
        return [
            especie
            for especie, checkbox in checkboxes_especies.items()
            if checkbox.value
        ]

    def atualizar_resumo_especies(e=None):
        selecionadas = set(especies_selecionadas())
        itens = estado_preparacao_nucred.get("itens") or []
        quantidade_tarefas = sum(
            int(item.get("quantidade") or 0)
            for item in itens
            if item.get("especie") in selecionadas
        )
        total_relatorio = int(estado_preparacao_nucred.get("total_relatorio") or 0)

        txt_especies_resumo.value = (
            f"{fmt_numero(len(selecionadas))} de {fmt_numero(len(itens))} espécies • "
            f"{fmt_numero(quantidade_tarefas)} de {fmt_numero(total_relatorio)} tarefas"
        )
        txt_especies_detalhe.value = (
            "A varredura consultará apenas os NUPs e IDs das espécies marcadas. "
            f"Redução atual: {fmt_numero(max(0, total_relatorio - quantidade_tarefas))} tarefas."
        )
        btn_iniciar_varredura_especies.disabled = not bool(selecionadas)
        try:
            page.update()
        except Exception:
            pass

    def marcar_todas_especies(e=None):
        for checkbox in checkboxes_especies.values():
            checkbox.value = True
        atualizar_resumo_especies()

    def limpar_selecao_especies(e=None):
        for checkbox in checkboxes_especies.values():
            checkbox.value = False
        atualizar_resumo_especies()

    def habilitar_controles_especies(habilitar: bool):
        for checkbox in checkboxes_especies.values():
            checkbox.disabled = not habilitar
        btn_selecionar_todas_especies.disabled = not habilitar
        btn_limpar_especies.disabled = not habilitar
        btn_iniciar_varredura_especies.disabled = (
            not habilitar or not bool(especies_selecionadas())
        )

    def resetar_selecao_especies():
        checkboxes_especies.clear()
        coluna_especies.controls.clear()
        estado_preparacao_nucred.update({
            "arquivo_csv": None,
            "pasta_varredura": None,
            "itens": [],
            "total_relatorio": 0,
        })
        painel_selecao_especies.visible = False
        txt_especies_resumo.value = "Nenhuma espécie selecionada."
        txt_especies_detalhe.value = "Gere o relatório NUCRED para carregar as opções."
        btn_iniciar_varredura_especies.disabled = True

    def preparar_selecao_especies(caminho_csv: str, pasta_varredura: str):
        itens = listar_especies_tarefas_csv(caminho_csv, log=adicionar_log)
        if not itens:
            raise RuntimeError("Nenhuma espécie foi encontrada no relatório NUCRED.")

        checkboxes_especies.clear()
        coluna_especies.controls.clear()
        for item in itens:
            especie = str(item.get("especie") or "")
            descricao = str(item.get("descricao") or especie or "(SEM ESPÉCIE INFORMADA)")
            quantidade = int(item.get("quantidade") or 0)
            checkbox = ft.Checkbox(
                label=f"{descricao} ({fmt_numero(quantidade)} tarefas)",
                value=False,
                on_change=atualizar_resumo_especies,
            )
            checkboxes_especies[especie] = checkbox
            coluna_especies.controls.append(checkbox)

        total_relatorio = sum(int(item.get("quantidade") or 0) for item in itens)
        estado_preparacao_nucred.update({
            "arquivo_csv": caminho_csv,
            "pasta_varredura": pasta_varredura,
            "itens": itens,
            "total_relatorio": total_relatorio,
        })
        painel_selecao_especies.visible = True
        atualizar_resumo_especies()
        adicionar_log(
            "🎯 Relatório NUCRED preparado. Selecione uma ou mais espécies "
            "na interface para iniciar a varredura detalhada."
        )

    btn_selecionar_todas_especies.on_click = marcar_todas_especies
    btn_limpar_especies.on_click = limpar_selecao_especies

    btn_abrir_csv.on_click = lambda e: abrir_caminho(
        arquivo_csv_atual.get("path"),
        "CSV consolidado",
    )
    btn_abrir_varredura.on_click = lambda e: abrir_caminho(
        arquivo_varredura_nucred_atual.get("path"),
        "Varredura NUCRED",
    )
    btn_abrir_pasta.on_click = lambda e: abrir_caminho(
        pasta_saida_atual.get("path"),
        "Pasta de saída",
    )

    def iniciar_varredura_especies(e):
        caminho_csv = estado_preparacao_nucred.get("arquivo_csv")
        pasta_varredura = estado_preparacao_nucred.get("pasta_varredura")
        selecionadas = especies_selecionadas()

        if not caminho_csv or not os.path.exists(caminho_csv):
            mostrar_alerta(
                ft,
                page,
                "Relatório NUCRED indisponível",
                "Gere novamente o relatório NUCRED antes de iniciar a varredura.",
                tipo="warning",
            )
            return

        if not selecionadas:
            mostrar_alerta(
                ft,
                page,
                "Seleção obrigatória",
                "Selecione pelo menos uma espécie da tarefa.",
                tipo="warning",
            )
            return

        btn_executar.disabled = True
        habilitar_controles_especies(False)
        resetar_progresso_varredura()
        painel_progresso_varredura.visible = True
        status.visible = True
        status.value = "Preparando a varredura filtrada do NUCRED..."
        page.update()

        def task_varredura():
            controle_refresh_token = None
            try:
                bloquear()
                os.makedirs(pasta_varredura, exist_ok=True)

                adicionar_log(
                    "\n🔎 Iniciando varredura NUCRED filtrada por espécie..."
                )
                adicionar_log(
                    "📌 Seleção: "
                    + " | ".join(
                        especie or "(SEM ESPÉCIE INFORMADA)"
                        for especie in selecionadas
                    )
                )

                token_inicial = obter_token()
                if not token_inicial:
                    raise RuntimeError(
                        "Não foi possível obter token válido do Super Sapiens."
                    )

                adicionar_log(
                    "🔄 O token será renovado automaticamente pelo endpoint "
                    "/auth/refresh_token, sem abrir nova janela de login."
                )
                controle_refresh_token = refresh_token_periodicamente(
                    intervalo_refresh_min=45,
                    intervalo_ping_min=5,
                    log=adicionar_log,
                )

                def token_atual():
                    return carregar_token_de_arquivo() or token_inicial

                ts_varredura = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                caminho_varredura = os.path.join(
                    pasta_varredura,
                    (
                        "NUCRED_Processos_Tarefas_Filtrado_"
                        f"{len(selecionadas)}_Especies_{ts_varredura}.csv"
                    ),
                )

                resumo = executar_varredura_nucred(
                    caminho_csv_entrada=caminho_csv,
                    caminho_csv_saida=caminho_varredura,
                    token=token_atual(),
                    token_provider=token_atual,
                    token_refresher=lambda: renovar_token_agora(
                        token_atual=token_atual(),
                        log=adicionar_log,
                        fallback_login=False,
                    ),
                    log=adicionar_log,
                    progresso=atualizar_progresso_varredura,
                    retomar=True,
                    especies_selecionadas=selecionadas,
                )

                arquivo_varredura_nucred_atual["path"] = caminho_varredura
                btn_abrir_varredura.visible = True
                registrar_arquivo(
                    (
                        "CSV detalhado NUCRED filtrado "
                        f"({fmt_numero(resumo.get('quantidade_registros', 0))} linhas; "
                        f"{fmt_numero(len(selecionadas))} espécies)"
                    ),
                    caminho_varredura,
                )

                pasta_saida = pasta_saida_atual.get("path")
                if pasta_saida:
                    caminho_logs = salvar_logs_xlsx(pasta_saida)
                    registrar_arquivo("Logs XLSX atualizados", caminho_logs)

                mostrar_alerta(
                    ft,
                    page,
                    "Varredura NUCRED concluída",
                    (
                        f"✅ {fmt_numero(resumo.get('quantidade_registros', 0))} tarefas "
                        f"processadas em {fmt_numero(len(selecionadas))} espécies.\n\n"
                        f"Sucessos: {fmt_numero(resumo.get('sucessos', 0))}\n"
                        f"Parciais: {fmt_numero(resumo.get('parciais', 0))}\n"
                        f"Erros: {fmt_numero(resumo.get('erros', 0))}\n\n"
                        f"Arquivo:\n{caminho_varredura}"
                    ),
                    tipo="success",
                )

            except Exception as ex:
                atualizar_progresso_varredura({
                    "fase": "erro",
                    "mensagem": f"A varredura filtrada foi interrompida: {ex}",
                })
                adicionar_log(
                    f"❌ Erro durante a varredura NUCRED filtrada: {ex}",
                    nivel="ERRO",
                )
                adicionar_log(traceback.format_exc(), nivel="ERRO")
                mostrar_alerta(
                    ft,
                    page,
                    "Erro na varredura NUCRED",
                    str(ex),
                    tipo="error",
                )
            finally:
                parar_refresh_token_periodico(controle_refresh_token)
                btn_executar.disabled = False
                habilitar_controles_especies(True)
                desbloquear()
                page.update()

        threading.Thread(target=task_varredura, daemon=True).start()

    btn_iniciar_varredura_especies.on_click = iniciar_varredura_especies

    # ======================================================
    # EXECUÇÃO PRINCIPAL
    # ======================================================
    def executar(e):
        selecionados = setores_selecionados()
        if not selecionados:
            mostrar_alerta(
                ft,
                page,
                "Seleção obrigatória",
                "Selecione pelo menos um setor para gerar o relatório.",
                tipo="warning",
            )
            return

        btn_executar.disabled = True
        btn_executar.text = "Executando..."
        progress.visible = True
        progress.value = None
        status.visible = True
        status.value = "Preparando geração dos relatórios..."

        log_execucao.value = ""
        registros_logs.clear()
        arquivos_gerados.controls.clear()
        arquivos_gerados.visible = False
        pasta_saida_atual["path"] = None
        arquivo_csv_atual["path"] = None
        arquivo_varredura_nucred_atual["path"] = None
        btn_abrir_csv.visible = False
        btn_abrir_varredura.visible = False
        btn_abrir_pasta.visible = False
        resetar_progresso_varredura()
        resetar_selecao_especies()
        page.update()

        def task():
            pasta_saida = None
            controle_refresh_token = None
            try:
                bloquear()
                os.makedirs(pasta_base_saida, exist_ok=True)

                ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pasta_saida = os.path.join(
                    pasta_base_saida,
                    f"Sapiens_Tarefas_Em_Aberto_Setores_{ts}",
                )
                pasta_downloads = os.path.join(pasta_saida, "downloads_xlsx")
                pasta_csv = os.path.join(pasta_saida, "csv")
                pasta_varredura_nucred = os.path.join(pasta_saida, "varredura_nucred")
                os.makedirs(pasta_downloads, exist_ok=True)
                os.makedirs(pasta_csv, exist_ok=True)
                os.makedirs(pasta_varredura_nucred, exist_ok=True)

                pasta_saida_atual["path"] = pasta_saida
                btn_abrir_pasta.visible = True
                page.update()

                adicionar_log("🔐 Obtendo token de autenticação do Super Sapiens...")
                token = obter_token()
                if not token:
                    raise RuntimeError(
                        "Não foi possível obter token válido do Super Sapiens."
                    )

                adicionar_log("✅ Token obtido com sucesso.")

                adicionar_log(f"📁 Pasta de saída: {pasta_saida}")
                adicionar_log(
                    "🏢 Setores selecionados: "
                    + ", ".join(f"{nome} ({codigo})" for codigo, nome in selecionados)
                )

                csvs_setores = []
                quantidade_total = 0
                resumo_varredura_nucred = None

                for indice, (setor_id, setor_nome) in enumerate(selecionados, start=1):
                    token = carregar_token_de_arquivo() or token
                    adicionar_log(
                        f"\n🚀 [{indice}/{len(selecionados)}] Iniciando setor "
                        f"{setor_nome} ({setor_id})..."
                    )

                    resultado = executar_fluxo_tarefas_em_aberto_setor(
                        token=token,
                        diretorio_downloads=pasta_downloads,
                        diretorio_csv=pasta_csv,
                        setor_id=setor_id,
                        setor_nome=setor_nome,
                        gerar_csv=True,
                        log=adicionar_log,
                    )

                    arquivo_xlsx = resultado.get("arquivo_xlsx")
                    arquivo_csv = resultado.get("arquivo_csv")
                    quantidade = int(resultado.get("quantidade_registros") or 0)

                    if arquivo_xlsx:
                        registrar_arquivo(
                            f"XLSX - {setor_nome}",
                            arquivo_xlsx,
                        )

                    if arquivo_csv:
                        csvs_setores.append(arquivo_csv)
                        registrar_arquivo(
                            f"CSV - {setor_nome} ({quantidade} tarefas)",
                            arquivo_csv,
                        )

                    # Para o NUCRED, a varredura agora é iniciada em uma segunda
                    # ação, após o usuário selecionar uma ou mais espécies.
                    if int(setor_id) == SETOR_NUCRED_ID and arquivo_csv:
                        preparar_selecao_especies(
                            caminho_csv=arquivo_csv,
                            pasta_varredura=pasta_varredura_nucred,
                        )

                    quantidade_total += quantidade
                    adicionar_log(
                        f"📄 Relatório ID: {resultado.get('id_relatorio')} | "
                        f"Documento ID: {resultado.get('id_documento')} | "
                        f"Componente ID: {resultado.get('id_componente')}"
                    )
                    adicionar_log(
                        f"✅ Setor concluído com {fmt_numero(quantidade)} tarefas."
                    )

                if not csvs_setores:
                    raise RuntimeError("Nenhum CSV foi gerado pelos setores selecionados.")

                caminho_consolidado = os.path.join(
                    pasta_saida,
                    "Tarefas_Em_Aberto_Consolidado.csv",
                )
                consolidacao = consolidar_csvs_tarefas(
                    csvs_setores,
                    caminho_consolidado,
                    log=adicionar_log,
                )

                arquivo_csv_atual["path"] = caminho_consolidado
                btn_abrir_csv.visible = True
                registrar_arquivo(
                    "CSV consolidado",
                    caminho_consolidado,
                )

                caminho_logs = salvar_logs_xlsx(pasta_saida)
                registrar_arquivo("Logs XLSX", caminho_logs)

                total_consolidado = int(
                    consolidacao.get("quantidade_registros") or quantidade_total
                )
                adicionar_log(
                    f"\n🎉 Processo concluído com {fmt_numero(total_consolidado)} tarefas."
                )

                nucred_aguardando = bool(estado_preparacao_nucred.get("arquivo_csv"))
                detalhe_proxima_etapa = (
                    "\n\n🎯 O relatório NUCRED está pronto. Selecione uma ou mais "
                    "espécies no novo campo de seleção múltipla e clique em "
                    "'Iniciar varredura das espécies selecionadas'."
                    if nucred_aguardando
                    else ""
                )

                mostrar_alerta(
                    ft,
                    page,
                    "Relatórios concluídos",
                    (
                        f"✅ {fmt_numero(total_consolidado)} tarefas exportadas."
                        f"{detalhe_proxima_etapa}\n\n"
                        f"Arquivos gerados em:\n{pasta_saida}"
                    ),
                    tipo="success",
                )

            except Exception as ex:
                if painel_progresso_varredura.visible:
                    atualizar_progresso_varredura({
                        "fase": "erro",
                        "mensagem": f"A execução foi interrompida: {ex}",
                    })
                adicionar_log(f"❌ Erro durante a execução: {ex}", nivel="ERRO")
                adicionar_log(traceback.format_exc(), nivel="ERRO")

                try:
                    if pasta_saida:
                        caminho_logs = salvar_logs_xlsx(pasta_saida)
                        registrar_arquivo("Logs XLSX", caminho_logs)
                        adicionar_log(f"🧾 Logs de erro salvos em: {caminho_logs}")
                except Exception as ex_logs:
                    adicionar_log(
                        f"⚠️ Falha ao salvar os logs: {ex_logs}",
                        nivel="ERRO",
                    )

                mostrar_alerta(
                    ft,
                    page,
                    "Erro na geração dos relatórios",
                    str(ex),
                    tipo="error",
                )

            finally:
                parar_refresh_token_periodico(controle_refresh_token)
                btn_executar.disabled = False
                btn_executar.text = "Gerar XLSX e CSV"
                progress.visible = False
                desbloquear()
                page.update()

        threading.Thread(target=task, daemon=True).start()

    btn_executar.on_click = executar

    # ======================================================
    # RETURN
    # ======================================================
    return ft.Column(
        controls=[
            ft.Row(
                [
                    ft.Text(
                        "Admin > Super Sapiens > Tarefas em Aberto por Setor",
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
                            "⚙️ Tarefas em Aberto por Setor - Super Sapiens",
                            size=HEADING_FONT_SIZE,
                            weight="bold",
                        ),
                        ft.Text(
                            (
                                "Gera o relatório detalhado de tarefas em aberto "
                                "para os setores selecionados, baixa o XLSX e converte "
                                "todas as linhas para CSV. Quando o NUCRED (34430) for "
                                "selecionado, o sistema carrega as espécies da tarefa e "
                                "permite escolher quais serão consultadas por NUP e Id."
                            ),
                            size=DEFAULT_FONT_SIZE,
                        ),
                        ft.Container(
                            content=ft.Text(
                                (
                                    "ℹ️ A varredura detalhada ocorre somente para o NÚCLEO "
                                    "DE COBRANÇA E RECUPERAÇÃO DE CRÉDITOS (COB). Ela utiliza "
                                    "checkpoint periódico, registra falhas por linha e exibe "
                                    "percentual, velocidade média e previsão dinâmica de término. "
                                    "O cálculo considera somente as espécies selecionadas."
                                ),
                                size=DEFAULT_FONT_SIZE,
                                color=ft.Colors.BLUE_700,
                            ),
                            padding=10,
                            border_radius=8,
                            bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.BLUE),
                        ),
                        ft.Text(
                            "Selecione um ou mais setores:",
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                        ),
                        ft.Column(
                            controls=list(checkboxes_setores.values()),
                            spacing=2,
                        ),
                        ft.Row(
                            controls=[
                                btn_executar,
                                btn_abrir_csv,
                                btn_abrir_varredura,
                                btn_abrir_pasta,
                            ],
                            vertical_alignment=ft.CrossAxisAlignment.END,
                            wrap=True,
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
            status,
            progress,
            painel_selecao_especies,
            painel_progresso_varredura,
            ft.Container(
                content=ft.Column(
                    controls=[
                        ft.Text(
                            "📋 Acompanhamento da execução",
                            size=DEFAULT_FONT_SIZE + 1,
                            weight="bold",
                        ),
                        log_execucao,
                    ],
                    spacing=10,
                ),
                padding=10,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_600),
                bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.ON_SURFACE),
            ),
            arquivos_gerados,
            alerta_dialogo,
        ],
        expand=True,
        spacing=10,
        scroll=ft.ScrollMode.AUTO,
    )
