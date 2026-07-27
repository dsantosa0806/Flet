from __future__ import annotations

import math
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from requests_data.requisicao_sapiens_divida_lancamento import (
    PALAVRA_CONFIRMACAO,
    confirmacao_dia_atipico_valida,
    dia_livre_para_lancamento,
    nome_dia_semana,
)
from services.integracao.database import RepositorioNupsCadastrados
from services.integracao.autos_editais_repository import RepositorioAutosEditais
from services.integracao.editais_repository import RepositorioEditaisAjustes, data_br
from services.integracao.orchestrator import (
    ConfiguracaoFluxoIntegrado,
    OrquestradorCadastramentoIntegrado,
)
from services.integracao.paths import INTEGRACAO_DATA_DIR, garantir_estrutura
from utils.open_dir_downloads import abrir_pasta_exportacao
from utils.popups import mostrar_alerta


def aba_admin_sapiens_integracao(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    caminhos = garantir_estrutura()
    repositorio_nups = RepositorioNupsCadastrados()
    repositorio_editais = RepositorioEditaisAjustes()
    repositorio_autos_editais = RepositorioAutosEditais()
    estado = {
        "executando": False,
        "arquivo_entrada": "",
        "pasta_saida": "",
        "stop_event": None,
        "resultado": None,
        "pagina_editais": 1,
        "itens_por_pagina": 6,
        "total_editais_filtrados": 0,
        "importando_autos_editais": False,
    }
    eventos = deque(maxlen=180)
    lock_eventos = threading.RLock()

    # ==========================================================
    # DIMENSIONAMENTO DO VIEWPORT
    # ==========================================================
    # O controle raiz desta aba é inserido em um Container(expand=True) no app.
    # Em algumas versões do Flet, combinar Tabs(expand=True) com Columns
    # roláveis também expandidas pode gerar altura sem limite, tela em branco e
    # rolagem contínua. Por isso, esta tela trabalha com um viewport concreto.
    def obter_altura_pagina() -> float:
        candidatos = [
            getattr(page, "height", None),
            getattr(getattr(page, "window", None), "height", None),
        ]
        for valor in candidatos:
            try:
                altura = float(valor)
            except (TypeError, ValueError):
                continue
            if altura > 0:
                return altura
        return 800.0

    altura_pagina = obter_altura_pagina()
    # Reserva espaço para cabeçalho, menu e divisores já existentes no app.
    ALTURA_VIEWPORT = min(max(360.0, altura_pagina - 165.0), 920.0)
    ALTURA_TABS = max(320.0, ALTURA_VIEWPORT - 30.0)
    ALTURA_CONTEUDO_ABA = max(260.0, ALTURA_TABS - 52.0)

    # ==========================================================
    # COMPONENTES GERAIS / EXECUÇÃO
    # ==========================================================
    input_equipes = ft.TextField(
        label="Equipes SIOR",
        value="1,2,3,4,5",
        width=260,
        hint_text="Ex.: 1,2,3,4,5",
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    txt_arquivo = ft.Text(
        "Nenhum dados_cadastro_SD selecionado.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )
    txt_saida = ft.Text(
        f"📁 Saída padrão: {getattr(__import__('config'), 'PASTA_EXPORT_ADMIN', 'Downloads')}",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )

    txt_etapa = ft.Text("Aguardando início", size=DEFAULT_FONT_SIZE, weight="bold")
    txt_percentual = ft.Text("0,0%", size=DEFAULT_FONT_SIZE + 5, weight="bold")
    txt_processados = ft.Text("0 / 0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_sucessos = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_erros = ft.Text("0", size=DEFAULT_FONT_SIZE + 1, weight="bold")
    txt_previsao = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE, weight="bold")
    txt_restante = ft.Text("Calculando...", size=DEFAULT_FONT_SIZE, weight="bold")
    txt_decorrido = ft.Text("00:00:00", size=DEFAULT_FONT_SIZE, weight="bold")
    barra = ft.ProgressBar(value=0, expand=True)

    def card_indicador(titulo, controle, icone):
        return ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(icone, size=18, color=ft.Colors.BLUE_700),
                            ft.Text(titulo, size=DEFAULT_FONT_SIZE - 1, color=ft.Colors.GREY_700),
                        ],
                        spacing=5,
                    ),
                    controle,
                ],
                spacing=4,
            ),
            width=180,
            padding=8,
            border_radius=8,
            border=ft.border.all(1, ft.Colors.BLUE_200),
            bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.BLUE),
        )

    painel = ft.Container(
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Icon(ft.Icons.ACCOUNT_TREE_OUTLINED, color=ft.Colors.BLUE_700),
                        ft.Column(
                            [
                                ft.Text("Acompanhamento em tempo real", weight="bold", size=DEFAULT_FONT_SIZE + 2),
                                txt_etapa,
                            ],
                            spacing=2,
                            expand=True,
                        ),
                        txt_percentual,
                    ]
                ),
                barra,
                ft.Row(
                    [
                        card_indicador("Processados", txt_processados, ft.Icons.CHECKLIST),
                        card_indicador("Sucessos / Aptos", txt_sucessos, ft.Icons.CHECK_CIRCLE_OUTLINE),
                        card_indicador("Erros / Pendências", txt_erros, ft.Icons.ERROR_OUTLINE),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    [
                        card_indicador("Previsão", txt_previsao, ft.Icons.EVENT_AVAILABLE),
                        card_indicador("Tempo restante", txt_restante, ft.Icons.HOURGLASS_BOTTOM),
                        card_indicador("Tempo decorrido", txt_decorrido, ft.Icons.TIMER_OUTLINED),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
            ],
            spacing=10,
        ),
        padding=10,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.BLUE_300),
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.BLUE),
    )

    log_execucao = ft.TextField(
        label="📝 Eventos relevantes da integração",
        multiline=True,
        read_only=True,
        min_lines=7,
        max_lines=7,
        height=178,
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )

    btn_iniciar = ft.ElevatedButton(
        "Iniciar",
        icon=ft.Icons.PLAY_ARROW,
        bgcolor=ft.Colors.GREEN_700,
        color=ft.Colors.WHITE,
    )
    btn_entenda_mais = ft.OutlinedButton(
        "Entenda Mais",
        icon=ft.Icons.INFO_OUTLINE,
    )
    btn_parar = ft.ElevatedButton(
        "Parar com segurança",
        icon=ft.Icons.STOP_CIRCLE_OUTLINED,
        bgcolor=ft.Colors.RED_700,
        color=ft.Colors.WHITE,
        disabled=True,
    )
    btn_abrir_pasta = ft.OutlinedButton(
        "Abrir pasta da execução",
        icon=ft.Icons.FOLDER_OPEN,
        disabled=True,
    )
    btn_selecionar_arquivo = ft.OutlinedButton(
        "Selecionar dados_cadastro_SD",
        icon=ft.Icons.UPLOAD_FILE,
    )

    file_picker = ft.FilePicker()
    file_picker_autos_editais = ft.FilePicker()
    page.overlay.append(file_picker)
    page.overlay.append(file_picker_autos_editais)

    def adicionar_log(mensagem: str):
        texto = str(mensagem or "").strip()
        if not texto:
            return
        with lock_eventos:
            eventos.append(f"[{datetime.now().strftime('%H:%M:%S')}] {texto}")
            log_execucao.value = "\n".join(eventos)
        try:
            page.update()
        except Exception:
            pass

    def atualizar_progresso(dados: Dict[str, Any]):
        try:
            percentual = float(dados.get("percentual") or 0)
            total = int(dados.get("total") or 0)
            processados = int(dados.get("processados") or 0)
            sucessos = int(dados.get("sucessos") or 0)
            erros = int(dados.get("erros") or 0)
            txt_percentual.value = f"{percentual:.1f}%".replace(".", ",")
            barra.value = min(max(percentual / 100, 0), 1)
            etapa = str(dados.get("etapa") or "")
            status = str(dados.get("status") or "Processando...")
            txt_etapa.value = f"{etapa}: {status}" if etapa else status
            txt_processados.value = f"{processados} / {total}" if total else str(processados)
            txt_sucessos.value = str(sucessos)
            txt_erros.value = str(erros)
            txt_previsao.value = str(dados.get("previsao_termino") or "Calculando...")
            txt_restante.value = str(dados.get("tempo_restante") or "Calculando...")
            txt_decorrido.value = str(dados.get("tempo_decorrido") or "00:00:00")
            page.update()
        except Exception:
            pass

    def selecionar_arquivo(e=None):
        def resultado_picker(ev):
            arquivos = getattr(ev, "files", None) or []
            if not arquivos:
                return
            caminho = arquivos[0].path
            estado["arquivo_entrada"] = caminho
            txt_arquivo.value = f"📄 Arquivo selecionado: {caminho}"
            page.update()

        file_picker.on_result = resultado_picker
        file_picker.pick_files(
            dialog_title="Selecione dados_cadastro_SD.xlsx",
            allowed_extensions=["xlsx"],
            allow_multiple=False,
        )

    btn_selecionar_arquivo.on_click = selecionar_arquivo

    def parse_equipes():
        partes = [p.strip() for p in str(input_equipes.value or "").split(",") if p.strip()]
        if not partes:
            raise ValueError("Informe ao menos uma equipe SIOR.")
        if any(not p.isdigit() for p in partes):
            raise ValueError("Use somente números de equipe separados por vírgula.")
        return [int(p) for p in partes]

    def abrir_pasta(e=None):
        if estado.get("pasta_saida"):
            abrir_pasta_exportacao(estado["pasta_saida"])

    btn_abrir_pasta.on_click = abrir_pasta

    def solicitar_parada(e=None):
        stop_event = estado.get("stop_event")
        if stop_event and hasattr(stop_event, "set"):
            stop_event.set()
            adicionar_log("🛑 Parada solicitada. A automação concluirá com segurança a operação em andamento.")
            btn_parar.disabled = True
            page.update()

    btn_parar.on_click = solicitar_parada

    def executar_fluxo(configuracao: ConfiguracaoFluxoIntegrado):
        estado["executando"] = True
        estado["stop_event"] = threading.Event()
        btn_iniciar.disabled = True
        btn_parar.disabled = False
        btn_abrir_pasta.disabled = True
        input_equipes.disabled = True
        btn_selecionar_arquivo.disabled = True
        eventos.clear()
        log_execucao.value = ""
        barra.value = 0
        txt_percentual.value = "0,0%"
        txt_etapa.value = "Preparando fluxo integrado..."
        page.update()

        def task():
            status_desbloqueio = "sucesso"
            try:
                bloquear()
                orquestrador = OrquestradorCadastramentoIntegrado(
                    log=adicionar_log,
                    progresso=atualizar_progresso,
                    stop_event=estado["stop_event"],
                )
                resultado = orquestrador.executar(configuracao)
                estado["resultado"] = resultado
                estado["pasta_saida"] = resultado.get("pasta_saida", "")
                status = resultado.get("status", "ERRO")
                status_desbloqueio = "sucesso" if status == "SUCESSO" else status.lower()
                btn_abrir_pasta.disabled = not bool(estado["pasta_saida"])
                if status == "SUCESSO":
                    mostrar_alerta(
                        ft,
                        page,
                        "Cadastramento Integrado concluído",
                        "✅ Fluxo finalizado.\n\n"
                        f"Arquivo classificado usado no cadastro:\n{resultado.get('arquivo_classificado', '')}\n\n"
                        f"Arquivo consolidado:\n{resultado.get('arquivo_resultado', '')}",
                        tipo="success",
                    )
                elif status == "INTERROMPIDO":
                    mostrar_alerta(
                        ft,
                        page,
                        "Execução interrompida",
                        f"A execução foi interrompida com segurança. O XLSX parcial foi salvo em:\n{resultado.get('arquivo_resultado', '')}",
                        tipo="warning",
                    )
                else:
                    mostrar_alerta(
                        ft,
                        page,
                        "Falha no fluxo integrado",
                        f"{resultado.get('erro', 'Erro não identificado.')}\n\nArquivo parcial:\n{resultado.get('arquivo_resultado', '')}",
                        tipo="error",
                    )
            except Exception as ex:
                status_desbloqueio = "erro"
                adicionar_log(f"❌ Erro ao iniciar a integração: {ex}")
                mostrar_alerta(ft, page, "Erro", str(ex), tipo="error")
            finally:
                estado["executando"] = False
                btn_iniciar.disabled = False
                btn_parar.disabled = True
                input_equipes.disabled = False
                btn_selecionar_arquivo.disabled = False
                try:
                    desbloquear(
                        status_execucao=status_desbloqueio,
                        detalhes={"modulo": "Cadastramento Integrado"},
                    )
                except TypeError:
                    desbloquear()
                page.update()

        threading.Thread(target=task, daemon=True).start()

    def abrir_modal_fluxo(e=None):
        if estado["executando"]:
            mostrar_alerta(ft, page, "Aguarde", "Já existe uma integração em execução.", tipo="warning")
            return
        try:
            equipes = parse_equipes()
        except Exception as ex:
            mostrar_alerta(ft, page, "Validação", str(ex), tipo="error")
            return

        dialogo = ft.AlertDialog(modal=True)
        chk_sior = ft.Checkbox(label="Varredura - Cadastro Dívida", value=True)
        chk_cadastro = ft.Checkbox(label="Cadastramento Sapiens (Dívida)", value=True)
        chk_varredura = ft.Checkbox(label="Varredura cadastro (Administrativo)", value=True)
        chk_tarefas = ft.Checkbox(label="Lançamento de tarefas (Dívida)", value=False)
        chk_enderecos = ft.Checkbox(
            label="Incluir endereços na varredura administrativa",
            value=False,
        )
        txt_confirmacao = ft.TextField(
            label=f"Digite {PALAVRA_CONFIRMACAO} para autorizar o lançamento hoje",
            visible=False,
            width=430,
        )
        aviso_dia = ft.Container(
            visible=False,
            padding=10,
            border_radius=8,
            bgcolor=ft.Colors.with_opacity(0.10, ft.Colors.AMBER),
            border=ft.border.all(1, ft.Colors.AMBER_500),
            content=ft.Text(
                f"Hoje é {nome_dia_semana()}. Fora de terça, quarta e quinta, "
                f"o lançamento exige a palavra '{PALAVRA_CONFIRMACAO}'.",
                size=DEFAULT_FONT_SIZE,
            ),
        )
        aviso_arquivo = ft.Container(
            visible=False,
            padding=10,
            border_radius=8,
            bgcolor=ft.Colors.with_opacity(0.08, ft.Colors.BLUE),
            border=ft.border.all(1, ft.Colors.BLUE_300),
            content=ft.Text(
                "Ao desmarcar a varredura SIOR, será usado o arquivo dados_cadastro_SD selecionado na tela principal.",
                size=DEFAULT_FONT_SIZE,
            ),
        )

        def fechar(ev=None):
            try:
                page.close(dialogo)
            except Exception:
                dialogo.open = False
                page.update()

        def atualizar_regras(ev=None):
            exige_palavra = bool(chk_tarefas.value) and not dia_livre_para_lancamento()
            txt_confirmacao.visible = exige_palavra
            aviso_dia.visible = exige_palavra
            aviso_arquivo.visible = not bool(chk_sior.value)
            chk_enderecos.visible = bool(chk_varredura.value)
            page.update()

        chk_sior.on_change = atualizar_regras
        chk_tarefas.on_change = atualizar_regras
        chk_varredura.on_change = atualizar_regras

        def confirmar(ev=None):
            try:
                if not any([chk_sior.value, chk_cadastro.value, chk_varredura.value, chk_tarefas.value]):
                    raise ValueError("Selecione ao menos uma etapa.")
                if chk_tarefas.value and not chk_cadastro.value:
                    raise ValueError("O lançamento integrado depende do Cadastramento Sapiens (Dívida).")
                if not chk_sior.value and not estado.get("arquivo_entrada"):
                    raise ValueError("Selecione dados_cadastro_SD.xlsx antes de executar sem a varredura SIOR.")
                confirmacao = dia_livre_para_lancamento() or confirmacao_dia_atipico_valida(txt_confirmacao.value)
                if chk_tarefas.value and not confirmacao:
                    raise ValueError(f"Digite '{PALAVRA_CONFIRMACAO}' para autorizar o lançamento hoje.")

                config_fluxo = ConfiguracaoFluxoIntegrado(
                    varredura_sior=bool(chk_sior.value),
                    cadastro_divida=bool(chk_cadastro.value),
                    varredura_administrativa=bool(chk_varredura.value),
                    lancamento_tarefas=bool(chk_tarefas.value),
                    equipes_sior=equipes,
                    arquivo_entrada=estado.get("arquivo_entrada") or None,
                    incluir_enderecos_varredura=bool(chk_enderecos.value),
                    confirmacao_dia_atipico_lancamento=bool(confirmacao),
                )
                config_fluxo.validar()
                fechar()
                executar_fluxo(config_fluxo)
            except Exception as ex:
                mostrar_alerta(ft, page, "Validação do fluxo", str(ex), tipo="error")

        dialogo.title = ft.Text("Selecione o fluxo do Cadastramento Integrado")
        dialogo.content = ft.Container(
            width=560,
            content=ft.Column(
                [
                    ft.Text(
                        "As etapas serão executadas sequencialmente. Os módulos atuais são reutilizados sem alterar suas requests.",
                        size=DEFAULT_FONT_SIZE,
                    ),
                    chk_sior,
                    chk_cadastro,
                    chk_varredura,
                    chk_enderecos,
                    chk_tarefas,
                    aviso_arquivo,
                    aviso_dia,
                    txt_confirmacao,
                ],
                tight=True,
                spacing=8,
                scroll=ft.ScrollMode.AUTO,
            ),
        )
        dialogo.actions = [
            ft.TextButton("Cancelar", on_click=fechar),
            ft.ElevatedButton(
                "Confirmar e iniciar",
                icon=ft.Icons.PLAY_ARROW,
                bgcolor=ft.Colors.GREEN_700,
                color=ft.Colors.WHITE,
                on_click=confirmar,
            ),
        ]
        atualizar_regras()
        try:
            page.open(dialogo)
        except Exception:
            page.dialog = dialogo
            dialogo.open = True
            page.update()

    def abrir_entenda_mais(e=None):
        dialogo = ft.AlertDialog(modal=True)

        def fechar(ev=None):
            try:
                page.close(dialogo)
            except Exception:
                dialogo.open = False
                page.update()

        def etapa(numero: str, titulo: str, descricao: str, icone):
            return ft.Container(
                content=ft.Row(
                    [
                        ft.Container(
                            content=ft.Text(numero, weight="bold", color=ft.Colors.WHITE),
                            width=34,
                            height=34,
                            alignment=ft.alignment.center,
                            border_radius=17,
                            bgcolor=ft.Colors.BLUE_700,
                        ),
                        ft.Icon(icone, color=ft.Colors.BLUE_700, size=22),
                        ft.Column(
                            [
                                ft.Text(titulo, weight="bold", size=DEFAULT_FONT_SIZE + 1),
                                ft.Text(descricao, size=DEFAULT_FONT_SIZE, selectable=True),
                            ],
                            spacing=3,
                            expand=True,
                        ),
                    ],
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
                padding=10,
                border_radius=8,
                border=ft.border.all(1, ft.Colors.BLUE_100),
                bgcolor=ft.Colors.with_opacity(0.03, ft.Colors.BLUE),
            )

        dialogo.title = ft.Text("Como funciona a execução completa")
        dialogo.content = ft.Container(
            width=760,
            height=570,
            content=ft.Column(
                [
                    ft.Text(
                        "O fluxo é sequencial e cada etapa usa somente o retorno validado da etapa anterior. "
                        "As requests dos módulos existentes permanecem inalteradas.",
                        size=DEFAULT_FONT_SIZE,
                    ),
                    etapa(
                        "1",
                        "Preparação da sessão Super Sapiens",
                        "Quando alguma etapa do Sapiens está selecionada, o token é obtido antes da varredura SIOR. "
                        "O refresh é mantido a cada 30 minutos durante toda a execução.",
                        ft.Icons.LOCK_OUTLINE,
                    ),
                    etapa(
                        "2",
                        "Varredura Cadastro Dívida no SIOR",
                        "A automação consulta as equipes selecionadas, consolida os dados e gera o dados_cadastro_SD. "
                        "Se essa etapa for desmarcada, será usado o arquivo selecionado na tela.",
                        ft.Icons.SEARCH,
                    ),
                    etapa(
                        "3",
                        "Classificação e geração do arquivo intermediário",
                        "O dicionário e a base de NUPs são aplicados primeiro. Para editais, o fluxo consulta o AUTO "
                        "na base de apoio AUTO → Editais NA/NP e usa esses números para comparar as datas de publicação "
                        "e vencimento com a base de ajustes. AUTO não localizado não gera restrição de edital. Depois, "
                        "os registros são separados nas abas Apto Cadastro Sapiens Div, Realizar Correção e Pendente "
                        "para Cadastro, e o dados_cadastro_SD_classificado.xlsx é salvo antes de qualquer cadastro.",
                        ft.Icons.TABLE_VIEW_OUTLINED,
                    ),
                    etapa(
                        "4",
                        "Leitura da aba Apto Cadastro Sapiens Div",
                        "O cadastro não usa diretamente o DataFrame que ficou em memória. O fluxo relê a aba "
                        "Apto Cadastro Sapiens Div do arquivo classificado, converte para o molde oficial e executa "
                        "a validação original do módulo Sapiens Dívida.",
                        ft.Icons.UPLOAD_FILE,
                    ),
                    etapa(
                        "5",
                        "Cadastramento Sapiens Dívida",
                        "Para cada sucesso, o módulo retorna NUP, CreditoID, NumeroCredito, NUMERO1 e NUMERO2. "
                        "Somente os NUPs efetivamente cadastrados são inseridos no banco local de duplicidades.",
                        ft.Icons.SAVE_OUTLINED,
                    ),
                    etapa(
                        "6",
                        "Varredura administrativa",
                        "A etapa recebe apenas os NUPs presentes no retorno de sucesso do cadastro. Ela é executada "
                        "separadamente para permitir seleção no modal, logs próprios e evitar varrer registros que falharam.",
                        ft.Icons.FACT_CHECK_OUTLINED,
                    ),
                    etapa(
                        "7",
                        "Lançamento de tarefas",
                        "A etapa usa o CreditoID retornado pelo cadastro. As regras de terça, quarta e quinta e a "
                        f"confirmação '{PALAVRA_CONFIRMACAO}' fora desses dias continuam sendo aplicadas.",
                        ft.Icons.PLAYLIST_ADD_CHECK,
                    ),
                    etapa(
                        "8",
                        "Consolidação e auditoria",
                        "Ao final, são gerados o XLSX consolidado, os logs de cada módulo e a trilha integrada. "
                        "Em erro ou parada segura, o sistema tenta preservar um arquivo parcial.",
                        ft.Icons.ASSIGNMENT_TURNED_IN_OUTLINED,
                    ),
                    ft.Container(
                        content=ft.Text(
                            "Por que as etapas posteriores não são acionadas automaticamente dentro do cadastro? "
                            "O módulo original possui essa capacidade, mas o fluxo integrado a desativa e chama cada "
                            "etapa de forma explícita. Isso evita duplicidade, respeita as caixas selecionadas e mantém "
                            "o acompanhamento e a auditoria separados.",
                            size=DEFAULT_FONT_SIZE,
                            weight="bold",
                        ),
                        padding=12,
                        border_radius=8,
                        bgcolor=ft.Colors.with_opacity(0.10, ft.Colors.AMBER),
                        border=ft.border.all(1, ft.Colors.AMBER_500),
                    ),
                ],
                spacing=8,
                scroll=ft.ScrollMode.AUTO,
            ),
        )
        dialogo.actions = [ft.TextButton("Fechar", on_click=fechar)]
        try:
            page.open(dialogo)
        except Exception:
            page.dialog = dialogo
            dialogo.open = True
            page.update()

    btn_iniciar.on_click = abrir_modal_fluxo
    btn_entenda_mais.on_click = abrir_entenda_mais

    # A rolagem fica restrita à área útil da aba. O modo AUTO só cria a
    # barra quando o conteúdo realmente ultrapassa a altura disponível.
    tela_execucao = ft.Container(
        height=ALTURA_CONTEUDO_ABA,
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
        content=ft.Column(
            [
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Text(
                                "⚙️ Varredura Cadastro Dívida — Cadastramento Integrado",
                                size=HEADING_FONT_SIZE,
                                weight="bold",
                            ),
                            ft.Text(
                                "A tela inicia pela varredura do SIOR e permite encadear cadastro no Sapiens Dívida, "
                                "varredura administrativa e lançamento de tarefas em um único fluxo auditável.",
                                size=DEFAULT_FONT_SIZE,
                            ),
                            ft.Row(
                                [
                                    input_equipes,
                                    btn_selecionar_arquivo,
                                    btn_iniciar,
                                    btn_entenda_mais,
                                    btn_parar,
                                ],
                                wrap=True,
                                spacing=8,
                                run_spacing=8,
                                vertical_alignment=ft.CrossAxisAlignment.END,
                            ),
                            txt_arquivo,
                            txt_saida,
                            ft.Row([btn_abrir_pasta]),
                        ],
                        spacing=8,
                    ),
                    padding=12,
                    border_radius=10,
                    border=ft.border.all(1, ft.Colors.GREY_500),
                    bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
                ),
                painel,
                log_execucao,
            ],
            spacing=8,
            scroll=ft.ScrollMode.AUTO,
        ),
    )

    # ==========================================================
    # CONFIGURAÇÕES: NUPS, BASE AUTO/EDITAIS E CRUD DE EDITAIS
    # ==========================================================
    txt_qtd_nups = ft.Text("0", size=DEFAULT_FONT_SIZE + 8, weight="bold")
    txt_qtd_editais = ft.Text("0", size=DEFAULT_FONT_SIZE + 8, weight="bold")
    txt_qtd_autos_editais = ft.Text("0", size=DEFAULT_FONT_SIZE + 8, weight="bold")
    txt_status_importacao_autos = ft.Text(
        "Nenhuma importação em andamento.",
        size=DEFAULT_FONT_SIZE,
        color=ft.Colors.GREY_600,
        selectable=True,
    )
    progresso_importacao_autos = ft.ProgressBar(value=0, visible=False, expand=True)
    btn_importar_autos_editais = ft.ElevatedButton(
        "Importar planilha AUTO/Editais",
        icon=ft.Icons.UPLOAD_FILE,
    )
    input_busca_edital = ft.TextField(
        label="Pesquisar edital/orientação",
        width=330,
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
    )
    dropdown_tipo_edital = ft.Dropdown(
        label="Tipo",
        width=130,
        value="TODOS",
        options=[
            ft.dropdown.Option("TODOS"),
            ft.dropdown.Option("NA"),
            ft.dropdown.Option("NP"),
        ],
    )
    dropdown_itens_pagina = ft.Dropdown(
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
    btn_primeira_pagina = ft.IconButton(
        icon=ft.Icons.FIRST_PAGE,
        tooltip="Primeira página",
    )
    btn_pagina_anterior = ft.IconButton(
        icon=ft.Icons.CHEVRON_LEFT,
        tooltip="Página anterior",
    )
    btn_proxima_pagina = ft.IconButton(
        icon=ft.Icons.CHEVRON_RIGHT,
        tooltip="Próxima página",
    )
    btn_ultima_pagina = ft.IconButton(
        icon=ft.Icons.LAST_PAGE,
        tooltip="Última página",
    )

    tabela_editais = ft.DataTable(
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

    def abrir_formulario_edital(item: Optional[Dict[str, Any]] = None):
        item = item or {}
        dialogo = ft.AlertDialog(modal=True)
        campo_tipo = ft.Dropdown(
            label="Tipo",
            value=item.get("tipo", "NA"),
            options=[ft.dropdown.Option("NA"), ft.dropdown.Option("NP")],
            width=120,
        )
        campo_numero = ft.TextField(label="Número do edital", value=item.get("numero", ""), width=220)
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

        def fechar(ev=None):
            try:
                page.close(dialogo)
            except Exception:
                dialogo.open = False
                page.update()

        def salvar(ev=None):
            try:
                repositorio_editais.salvar(
                    tipo=campo_tipo.value,
                    numero=campo_numero.value,
                    data_publicacao=campo_publicacao.value,
                    data_vencimento=campo_vencimento.value,
                    orientacao=campo_orientacao.value,
                    edital_id=item.get("id"),
                )
                fechar()
                atualizar_configuracoes()
                mostrar_alerta(ft, page, "Edital salvo", "Base de editais atualizada com sucesso.", tipo="success")
            except Exception as ex:
                mostrar_alerta(ft, page, "Validação", str(ex), tipo="error")

        dialogo.title = ft.Text("Editar edital" if item else "Adicionar edital")
        dialogo.content = ft.Container(
            width=600,
            content=ft.Column(
                [
                    ft.Row([campo_tipo, campo_numero]),
                    ft.Row([campo_publicacao, campo_vencimento]),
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
        try:
            page.open(dialogo)
        except Exception:
            page.dialog = dialogo
            dialogo.open = True
            page.update()

    def confirmar_exclusao_edital(item):
        dialogo = ft.AlertDialog(modal=True)

        def fechar(ev=None):
            try:
                page.close(dialogo)
            except Exception:
                dialogo.open = False
                page.update()

        def excluir(ev=None):
            repositorio_editais.excluir(int(item["id"]))
            fechar()
            atualizar_configuracoes()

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
        try:
            page.open(dialogo)
        except Exception:
            page.dialog = dialogo
            dialogo.open = True
            page.update()

    def selecionar_base_autos_editais(e=None):
        if estado.get("importando_autos_editais"):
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

            estado["importando_autos_editais"] = True
            btn_importar_autos_editais.disabled = True
            progresso_importacao_autos.visible = True
            progresso_importacao_autos.value = 0
            txt_status_importacao_autos.value = f"Preparando importação: {caminho}"
            page.update()

            def progresso(dados: Dict[str, Any]):
                processados = int(dados.get("processados") or 0)
                total = int(dados.get("total") or 0)
                percentual = float(dados.get("percentual") or 0)
                status = str(dados.get("status") or "Processando...")
                progresso_importacao_autos.value = min(max(percentual / 100, 0), 1)
                processados_br = f"{processados:,}".replace(",", ".")
                percentual_br = f"{percentual:.1f}".replace(".", ",")
                if total:
                    total_br = f"{total:,}".replace(",", ".")
                    txt_status_importacao_autos.value = (
                        f"{status} {processados_br} de {total_br} linhas "
                        f"({percentual_br}%)."
                    )
                else:
                    txt_status_importacao_autos.value = (
                        f"{status} {processados_br} linhas."
                    )
                try:
                    page.update()
                except Exception:
                    pass


            def executar_importacao():
                try:
                    resultado = repositorio_autos_editais.importar_planilha(
                        caminho,
                        progress_callback=progresso,
                    )
                    txt_status_importacao_autos.value = (
                        f"Concluído: {resultado.autos_unicos:,} autos únicos; "
                        f"{resultado.novos:,} novos; {resultado.atualizados:,} atualizados; "
                        f"{resultado.sem_alteracao:,} sem alteração; "
                        f"{resultado.invalidos:,} inválidos."
                    ).replace(",", ".")
                    atualizar_configuracoes()
                    mostrar_alerta(
                        ft,
                        page,
                        "Base AUTO/Editais importada",
                        (
                            f"Aba: {resultado.aba}\n"
                            f"Linhas lidas: {resultado.linhas_lidas:,}\n"
                            f"Autos únicos: {resultado.autos_unicos:,}\n"
                            f"Novos: {resultado.novos:,}\n"
                            f"Atualizados: {resultado.atualizados:,}\n"
                            f"Sem alteração: {resultado.sem_alteracao:,}\n"
                            f"Inválidos/sem edital: {resultado.invalidos:,}"
                        ).replace(",", "."),
                        tipo="success",
                    )
                except Exception as ex:
                    txt_status_importacao_autos.value = f"Falha na importação: {ex}"
                    mostrar_alerta(
                        ft,
                        page,
                        "Erro ao importar AUTO/Editais",
                        str(ex),
                        tipo="error",
                    )
                finally:
                    estado["importando_autos_editais"] = False
                    btn_importar_autos_editais.disabled = False
                    progresso_importacao_autos.visible = False
                    try:
                        page.update()
                    except Exception:
                        pass

            threading.Thread(target=executar_importacao, daemon=True).start()

        file_picker_autos_editais.on_result = resultado_picker
        file_picker_autos_editais.pick_files(
            dialog_title="Selecione a planilha com a aba Autos Leva",
            allowed_extensions=["xlsx"],
            allow_multiple=False,
        )

    btn_importar_autos_editais.on_click = selecionar_base_autos_editais

    def atualizar_configuracoes(e=None, resetar_pagina: bool = False):
        try:
            txt_qtd_nups.value = f"{repositorio_nups.quantidade():,}".replace(",", ".")
            txt_qtd_editais.value = str(repositorio_editais.quantidade())
            txt_qtd_autos_editais.value = (
                f"{repositorio_autos_editais.quantidade():,}".replace(",", ".")
            )

            if resetar_pagina:
                estado["pagina_editais"] = 1
            tipo_selecionado = dropdown_tipo_edital.value
            tipo_filtro = "" if tipo_selecionado == "TODOS" else tipo_selecionado
            busca = input_busca_edital.value or ""
            por_pagina = int(dropdown_itens_pagina.value or estado["itens_por_pagina"] or 6)
            estado["itens_por_pagina"] = por_pagina

            total_filtrado = repositorio_editais.quantidade(busca=busca, tipo=tipo_filtro)
            estado["total_editais_filtrados"] = total_filtrado
            total_paginas = max(1, math.ceil(total_filtrado / por_pagina))
            pagina_atual = max(1, min(int(estado.get("pagina_editais") or 1), total_paginas))
            estado["pagina_editais"] = pagina_atual
            offset = (pagina_atual - 1) * por_pagina

            itens = repositorio_editais.listar(
                busca=busca,
                tipo=tipo_filtro,
                limite=por_pagina,
                offset=offset,
            )
            tabela_editais.rows.clear()
            for item in itens:
                orientacao = str(item.get("orientacao") or "")
                resumo = orientacao if len(orientacao) <= 82 else orientacao[:79] + "..."
                tabela_editais.rows.append(
                    ft.DataRow(
                        cells=[
                            ft.DataCell(ft.Text(item.get("tipo", ""), size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(ft.Text(item.get("numero", ""), size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(ft.Text(data_br(item.get("data_publicacao")), size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(ft.Text(data_br(item.get("data_vencimento")), size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(ft.Text(resumo, size=DEFAULT_FONT_SIZE)),
                            ft.DataCell(
                                ft.Row(
                                    [
                                        ft.IconButton(
                                            icon=ft.Icons.EDIT_OUTLINED,
                                            tooltip="Editar",
                                            on_click=lambda ev, registro=item: abrir_formulario_edital(registro),
                                        ),
                                        ft.IconButton(
                                            icon=ft.Icons.DELETE_OUTLINE,
                                            icon_color=ft.Colors.RED_600,
                                            tooltip="Excluir",
                                            on_click=lambda ev, registro=item: confirmar_exclusao_edital(registro),
                                        ),
                                    ],
                                    spacing=0,
                                )
                            ),
                        ]
                    )
                )

            inicio = offset + 1 if total_filtrado else 0
            fim = min(offset + len(itens), total_filtrado)
            txt_paginacao.value = (
                f"Página {pagina_atual} de {total_paginas} • "
                f"registros {inicio}–{fim} de {total_filtrado}"
            )
            btn_primeira_pagina.disabled = pagina_atual <= 1
            btn_pagina_anterior.disabled = pagina_atual <= 1
            btn_proxima_pagina.disabled = pagina_atual >= total_paginas
            btn_ultima_pagina.disabled = pagina_atual >= total_paginas
            page.update()
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro nas configurações", str(ex), tipo="error")

    def pesquisar_editais(e=None):
        atualizar_configuracoes(resetar_pagina=True)

    def ir_primeira_pagina(e=None):
        estado["pagina_editais"] = 1
        atualizar_configuracoes()

    def ir_pagina_anterior(e=None):
        estado["pagina_editais"] = max(1, int(estado.get("pagina_editais") or 1) - 1)
        atualizar_configuracoes()

    def ir_proxima_pagina(e=None):
        estado["pagina_editais"] = int(estado.get("pagina_editais") or 1) + 1
        atualizar_configuracoes()

    def ir_ultima_pagina(e=None):
        por_pagina = int(dropdown_itens_pagina.value or 6)
        total = int(estado.get("total_editais_filtrados") or 0)
        estado["pagina_editais"] = max(1, math.ceil(total / por_pagina))
        atualizar_configuracoes()

    input_busca_edital.on_submit = pesquisar_editais
    dropdown_tipo_edital.on_change = pesquisar_editais
    dropdown_itens_pagina.on_change = pesquisar_editais
    btn_primeira_pagina.on_click = ir_primeira_pagina
    btn_pagina_anterior.on_click = ir_pagina_anterior
    btn_proxima_pagina.on_click = ir_proxima_pagina
    btn_ultima_pagina.on_click = ir_ultima_pagina

    def limpar_banco_nups(e=None):
        dialogo = ft.AlertDialog(modal=True)
        campo = ft.TextField(label="Digite LIMPAR NUPS para confirmar", width=360)

        def fechar(ev=None):
            try:
                page.close(dialogo)
            except Exception:
                dialogo.open = False
                page.update()

        def confirmar(ev=None):
            if str(campo.value or "").strip().upper() != "LIMPAR NUPS":
                mostrar_alerta(ft, page, "Confirmação inválida", "Digite exatamente LIMPAR NUPS.", tipo="error")
                return
            backup_dir = Path(INTEGRACAO_DATA_DIR) / "backups"
            backup = backup_dir / f"nups_cadastrados_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.sqlite3"
            repositorio_nups.backup(backup)
            removidos = repositorio_nups.limpar()
            fechar()
            atualizar_configuracoes()
            mostrar_alerta(
                ft,
                page,
                "Banco de NUPs limpo",
                f"{removidos} NUP(s) removido(s). Backup automático:\n{backup}",
                tipo="success",
            )

        dialogo.title = ft.Text("Limpar banco local de NUPs")
        dialogo.content = ft.Column(
            [
                ft.Text(
                    "Esta operação remove o histórico usado para bloquear duplicidades. Um backup será criado automaticamente antes da limpeza.",
                    size=DEFAULT_FONT_SIZE,
                ),
                campo,
            ],
            tight=True,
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
        try:
            page.open(dialogo)
        except Exception:
            page.dialog = dialogo
            dialogo.open = True
            page.update()

    def recarregar_base_editais(e=None):
        try:
            quantidade = repositorio_editais.sincronizar_da_planilha(substituir=True)
            atualizar_configuracoes()
            mostrar_alerta(
                ft,
                page,
                "Base recarregada",
                f"{quantidade} edital(is) importado(s) da planilha de referência.",
                tipo="success",
            )
        except Exception as ex:
            mostrar_alerta(ft, page, "Erro", str(ex), tipo="error")

    # A área externa delimita o viewport da aba. Assim, o scroll não aumenta
    # indefinidamente: ele só é ativado quando os controles excedem o espaço.
    tela_configuracoes = ft.Container(
        height=ALTURA_CONTEUDO_ABA,
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
        content=ft.Column(
            [
            ft.Row(
                [
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text("NUPs cadastrados", size=DEFAULT_FONT_SIZE, color=ft.Colors.GREY_700),
                                txt_qtd_nups,
                                ft.Text(caminhos["banco_nups"], size=10, selectable=True),
                                ft.ElevatedButton(
                                    "Limpar banco de NUPs",
                                    icon=ft.Icons.DELETE_SWEEP_OUTLINED,
                                    bgcolor=ft.Colors.RED_700,
                                    color=ft.Colors.WHITE,
                                    on_click=limpar_banco_nups,
                                ),
                            ],
                            spacing=8,
                        ),
                        expand=True,
                        padding=10,
                        border_radius=10,
                        border=ft.border.all(1, ft.Colors.RED_200),
                        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.RED),
                    ),
                    ft.Container(
                        content=ft.Column(
                            [
                                ft.Text("Editais ativos", size=DEFAULT_FONT_SIZE, color=ft.Colors.GREY_700),
                                txt_qtd_editais,
                                ft.Text(caminhos["editais_xlsx"], size=10, selectable=True),
                                ft.Row(
                                    [
                                        ft.ElevatedButton(
                                            "Adicionar edital",
                                            icon=ft.Icons.ADD,
                                            on_click=lambda ev: abrir_formulario_edital(),
                                        ),
                                        ft.OutlinedButton(
                                            "Recarregar base XLSX",
                                            icon=ft.Icons.SYNC,
                                            on_click=recarregar_base_editais,
                                        ),
                                    ],
                                    wrap=True,
                                ),
                            ],
                            spacing=8,
                        ),
                        expand=True,
                        padding=10,
                        border_radius=10,
                        border=ft.border.all(1, ft.Colors.BLUE_200),
                        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.BLUE),
                    ),
                ],
                spacing=10,
            ),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.LINK_OUTLINED, color=ft.Colors.INDIGO_700),
                                ft.Column(
                                    [
                                        ft.Text(
                                            "Base de apoio AUTO → Editais NA/NP",
                                            size=HEADING_FONT_SIZE,
                                            weight="bold",
                                        ),
                                        ft.Text(
                                            "Importe uma planilha .xlsx com as colunas AUTO, EDITAL NA e EDITAL NP. "
                                            "A aba recomendada é Autos Leva. Registros repetidos são atualizados pelo AUTO.",
                                            size=DEFAULT_FONT_SIZE,
                                        ),
                                    ],
                                    spacing=2,
                                    expand=True,
                                ),
                                ft.Column(
                                    [
                                        ft.Text(
                                            "Autos cadastrados",
                                            size=DEFAULT_FONT_SIZE,
                                            color=ft.Colors.GREY_700,
                                        ),
                                        txt_qtd_autos_editais,
                                    ],
                                    spacing=2,
                                    horizontal_alignment=ft.CrossAxisAlignment.END,
                                ),
                            ],
                            vertical_alignment=ft.CrossAxisAlignment.START,
                        ),
                        ft.Text(
                            caminhos["banco_autos_editais"],
                            size=10,
                            selectable=True,
                        ),
                        ft.Row(
                            [
                                btn_importar_autos_editais,
                                ft.Text(
                                    "O processamento é feito em lotes e suporta bases extensas.",
                                    size=DEFAULT_FONT_SIZE,
                                    color=ft.Colors.GREY_600,
                                ),
                            ],
                            wrap=True,
                            spacing=10,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        progresso_importacao_autos,
                        txt_status_importacao_autos,
                    ],
                    spacing=8,
                ),
                padding=12,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.INDIGO_200),
                bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.INDIGO),
            ),
            ft.Container(
                content=ft.Column(
                    [
                        ft.Text("CRUD — Editais NA/NP com ajustes", size=HEADING_FONT_SIZE, weight="bold"),
                        ft.Row(
                            [
                                input_busca_edital,
                                dropdown_tipo_edital,
                                dropdown_itens_pagina,
                                ft.ElevatedButton("Pesquisar", icon=ft.Icons.SEARCH, on_click=pesquisar_editais),
                            ],
                            wrap=True,
                            spacing=8,
                        ),
                        ft.Container(
                            content=ft.Row([tabela_editais], scroll=ft.ScrollMode.AUTO),
                            border_radius=8,
                        ),
                        ft.Row(
                            [
                                btn_primeira_pagina,
                                btn_pagina_anterior,
                                txt_paginacao,
                                btn_proxima_pagina,
                                btn_ultima_pagina,
                            ],
                            alignment=ft.MainAxisAlignment.CENTER,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=4,
                        ),
                    ],
                    spacing=10,
                ),
                padding=12,
                border_radius=10,
                border=ft.border.all(1, ft.Colors.GREY_400),
            ),
            ],
            spacing=8,
            scroll=ft.ScrollMode.AUTO,
        ),
    )

    atualizar_configuracoes()

    tabs = ft.Tabs(
        selected_index=0,
        animation_duration=200,
        height=ALTURA_TABS,
        tabs=[
            ft.Tab(text="Execução integrada", icon=ft.Icons.ACCOUNT_TREE_OUTLINED, content=tela_execucao),
            ft.Tab(text="Configurações", icon=ft.Icons.SETTINGS_OUTLINED, content=tela_configuracoes),
        ],
    )

    # O contêiner raiz possui altura concreta. Dessa forma, a página externa
    # nunca recebe uma extensão vertical indefinida; somente o conteúdo interno
    # de cada aba pode rolar e apenas quando ultrapassar o espaço disponível.
    return ft.Container(
        height=ALTURA_VIEWPORT,
        clip_behavior=ft.ClipBehavior.HARD_EDGE,
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Text(
                            "Admin > Sapiens > Integração > Cadastramento Integrado",
                            size=10,
                            weight="bold",
                        )
                    ],
                    alignment=ft.MainAxisAlignment.CENTER,
                ),
                ft.Divider(height=1),
                ft.Container(
                    content=tabs,
                    height=ALTURA_TABS,
                    clip_behavior=ft.ClipBehavior.HARD_EDGE,
                ),
            ],
            spacing=4,
        ),
    )