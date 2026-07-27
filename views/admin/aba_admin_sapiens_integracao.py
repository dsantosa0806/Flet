from __future__ import annotations

import threading
from collections import deque
from datetime import datetime
from typing import Any, Dict

from requests_data.requisicao_sapiens_divida_lancamento import (
    PALAVRA_CONFIRMACAO,
    confirmacao_dia_atipico_valida,
    dia_livre_para_lancamento,
    nome_dia_semana,
)
from services.integracao.orchestrator import (
    ConfiguracaoFluxoIntegrado,
    OrquestradorCadastramentoIntegrado,
)
from utils.open_dir_downloads import abrir_pasta_exportacao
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


def aba_admin_sapiens_integracao(
    ft,
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    page,
    bloquear,
    desbloquear,
):
    """Tela exclusiva da execução integrada.

    A tela não usa altura fixa, Tabs ou rolagem vertical própria. O tamanho é
    determinado pelos controles realmente exibidos e a rolagem, quando
    necessária, fica sob responsabilidade da página principal da aplicação.
    """

    estado = {
        "executando": False,
        "pasta_saida": "",
        "stop_event": None,
        "resultado": None,
    }
    eventos = deque(maxlen=180)
    lock_eventos = threading.RLock()

    input_equipes = ft.TextField(
        label="Equipes SIOR",
        value="1,2,3,4,5",
        width=260,
        hint_text="Ex.: 1,2,3,4,5",
        text_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
        label_style=ft.TextStyle(size=DEFAULT_FONT_SIZE),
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
                            ft.Text(
                                titulo,
                                size=DEFAULT_FONT_SIZE - 1,
                                color=ft.Colors.GREY_700,
                            ),
                        ],
                        spacing=5,
                    ),
                    controle,
                ],
                spacing=4,
                tight=True,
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
                        ft.Icon(
                            ft.Icons.ACCOUNT_TREE_OUTLINED,
                            color=ft.Colors.BLUE_700,
                        ),
                        ft.Column(
                            [
                                ft.Text(
                                    "Acompanhamento em tempo real",
                                    weight="bold",
                                    size=DEFAULT_FONT_SIZE + 2,
                                ),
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
                        card_indicador(
                            "Sucessos / Aptos",
                            txt_sucessos,
                            ft.Icons.CHECK_CIRCLE_OUTLINE,
                        ),
                        card_indicador(
                            "Erros / Pendências",
                            txt_erros,
                            ft.Icons.ERROR_OUTLINE,
                        ),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Row(
                    [
                        card_indicador("Previsão", txt_previsao, ft.Icons.EVENT_AVAILABLE),
                        card_indicador(
                            "Tempo restante",
                            txt_restante,
                            ft.Icons.HOURGLASS_BOTTOM,
                        ),
                        card_indicador(
                            "Tempo decorrido",
                            txt_decorrido,
                            ft.Icons.TIMER_OUTLINED,
                        ),
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                ),
            ],
            spacing=10,
            tight=True,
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

    def parse_equipes():
        partes = [
            parte.strip()
            for parte in str(input_equipes.value or "").split(",")
            if parte.strip()
        ]
        if not partes:
            raise ValueError("Informe ao menos uma equipe SIOR.")
        if any(not parte.isdigit() for parte in partes):
            raise ValueError("Use somente números de equipe separados por vírgula.")
        return [int(parte) for parte in partes]

    def abrir_pasta(e=None):
        if estado.get("pasta_saida"):
            abrir_pasta_exportacao(estado["pasta_saida"])

    btn_abrir_pasta.on_click = abrir_pasta

    def solicitar_parada(e=None):
        stop_event = estado.get("stop_event")
        if stop_event and hasattr(stop_event, "set"):
            stop_event.set()
            adicionar_log(
                "🛑 Parada solicitada. A automação concluirá com segurança a operação em andamento."
            )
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
                        "A execução foi interrompida com segurança. "
                        f"O XLSX parcial foi salvo em:\n{resultado.get('arquivo_resultado', '')}",
                        tipo="warning",
                    )
                else:
                    mostrar_alerta(
                        ft,
                        page,
                        "Falha no fluxo integrado",
                        f"{resultado.get('erro', 'Erro não identificado.')}\n\n"
                        f"Arquivo parcial:\n{resultado.get('arquivo_resultado', '')}",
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
            mostrar_alerta(
                ft,
                page,
                "Aguarde",
                "Já existe uma integração em execução.",
                tipo="warning",
            )
            return

        try:
            equipes = parse_equipes()
        except Exception as ex:
            mostrar_alerta(ft, page, "Validação", str(ex), tipo="error")
            return

        dialogo = ft.AlertDialog(modal=True)
        chk_sior = ft.Checkbox(
            label="Varredura - Cadastro Dívida (etapa obrigatória)",
            value=True,
            disabled=True,
        )
        chk_cadastro = ft.Checkbox(
            label="Cadastramento Sapiens (Dívida)",
            value=True,
        )
        chk_varredura = ft.Checkbox(
            label="Varredura cadastro (Administrativo)",
            value=True,
        )
        chk_tarefas = ft.Checkbox(
            label="Lançamento de tarefas (Dívida)",
            value=False,
        )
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

        def fechar(ev=None):
            _fechar_dialogo(page, dialogo)

        def atualizar_regras(ev=None):
            exige_palavra = bool(chk_tarefas.value) and not dia_livre_para_lancamento()
            txt_confirmacao.visible = exige_palavra
            aviso_dia.visible = exige_palavra
            chk_enderecos.visible = bool(chk_varredura.value)
            page.update()

        chk_tarefas.on_change = atualizar_regras
        chk_varredura.on_change = atualizar_regras

        def confirmar(ev=None):
            try:
                if chk_tarefas.value and not chk_cadastro.value:
                    raise ValueError(
                        "O lançamento integrado depende do Cadastramento Sapiens (Dívida)."
                    )
                if chk_varredura.value and not chk_cadastro.value:
                    raise ValueError(
                        "A varredura administrativa integrada depende dos NUPs cadastrados com sucesso."
                    )

                confirmacao = dia_livre_para_lancamento() or confirmacao_dia_atipico_valida(
                    txt_confirmacao.value
                )
                if chk_tarefas.value and not confirmacao:
                    raise ValueError(
                        f"Digite '{PALAVRA_CONFIRMACAO}' para autorizar o lançamento hoje."
                    )

                config_fluxo = ConfiguracaoFluxoIntegrado(
                    varredura_sior=True,
                    cadastro_divida=bool(chk_cadastro.value),
                    varredura_administrativa=bool(chk_varredura.value),
                    lancamento_tarefas=bool(chk_tarefas.value),
                    equipes_sior=equipes,
                    arquivo_entrada=None,
                    incluir_enderecos_varredura=bool(chk_enderecos.value),
                    confirmacao_dia_atipico_lancamento=bool(confirmacao),
                )
                config_fluxo.validar()
                fechar()
                executar_fluxo(config_fluxo)
            except Exception as ex:
                mostrar_alerta(ft, page, "Validação do fluxo", str(ex), tipo="error")

        dialogo.title = ft.Text("Selecione as etapas do fluxo integrado")
        dialogo.content = ft.Container(
            width=560,
            content=ft.Column(
                [
                    ft.Text(
                        "A varredura SIOR sempre inicia o fluxo e gera o arquivo que será classificado. "
                        "As demais etapas são opcionais e executadas sequencialmente.",
                        size=DEFAULT_FONT_SIZE,
                    ),
                    chk_sior,
                    chk_cadastro,
                    chk_varredura,
                    chk_enderecos,
                    chk_tarefas,
                    aviso_dia,
                    txt_confirmacao,
                ],
                tight=True,
                spacing=8,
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
        _abrir_dialogo(page, dialogo)

    def abrir_entenda_mais(e=None):
        dialogo = ft.AlertDialog(modal=True)

        def fechar(ev=None):
            _fechar_dialogo(page, dialogo)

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
                                ft.Text(
                                    titulo,
                                    weight="bold",
                                    size=DEFAULT_FONT_SIZE + 1,
                                ),
                                ft.Text(
                                    descricao,
                                    size=DEFAULT_FONT_SIZE,
                                    selectable=True,
                                ),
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
                        "A varredura SIOR é obrigatória no fluxo integrado. Ela consulta as equipes selecionadas, "
                        "consolida os dados e gera o dados_cadastro_SD que alimentará a classificação.",
                        ft.Icons.SEARCH,
                    ),
                    etapa(
                        "3",
                        "Classificação e geração do arquivo intermediário",
                        "O dicionário, a base de NUPs e as bases de editais são aplicados. Os registros são separados "
                        "nas abas Apto Cadastro Sapiens Div, Realizar Correção e Pendente para Cadastro. O arquivo "
                        "dados_cadastro_SD_classificado.xlsx é salvo antes de qualquer cadastro.",
                        ft.Icons.TABLE_VIEW_OUTLINED,
                    ),
                    etapa(
                        "4",
                        "Leitura da aba Apto Cadastro Sapiens Div",
                        "O fluxo relê expressamente a aba Apto Cadastro Sapiens Div do arquivo classificado, "
                        "converte os dados para o molde oficial e só então inicia o cadastro Sapiens Dívida.",
                        ft.Icons.UPLOAD_FILE,
                    ),
                    etapa(
                        "5",
                        "Cadastramento Sapiens Dívida",
                        "Para cada sucesso, o módulo retorna NUP, CreditoID, NumeroCredito, NUMERO1 e NUMERO2. "
                        "Somente os NUPs efetivamente cadastrados são gravados no banco local de duplicidades.",
                        ft.Icons.SAVE_OUTLINED,
                    ),
                    etapa(
                        "6",
                        "Varredura administrativa",
                        "A etapa recebe apenas os NUPs presentes no retorno de sucesso do cadastro, evitando "
                        "varrer registros que falharam ou foram classificados fora da aba de aptos.",
                        ft.Icons.FACT_CHECK_OUTLINED,
                    ),
                    etapa(
                        "7",
                        "Lançamento de tarefas",
                        "A etapa utiliza o CreditoID retornado pelo cadastro. As regras de terça, quarta e quinta e "
                        f"a confirmação '{PALAVRA_CONFIRMACAO}' fora desses dias continuam sendo aplicadas.",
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
                            "As etapas posteriores são chamadas explicitamente pelo orquestrador, e não de forma "
                            "automática dentro do cadastro. Isso evita duplicidade, respeita a seleção feita no "
                            "modal e mantém logs e auditoria separados por etapa.",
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
        _abrir_dialogo(page, dialogo)

    btn_iniciar.on_click = abrir_modal_fluxo
    btn_entenda_mais.on_click = abrir_entenda_mais

    cabecalho = ft.Container(
        content=ft.Column(
            [
                ft.Text(
                    "⚙️ Varredura Cadastro Dívida — Cadastramento Integrado",
                    size=HEADING_FONT_SIZE,
                    weight="bold",
                ),
                ft.Text(
                    "O fluxo sempre começa pela varredura do SIOR e pode encadear cadastro no Sapiens Dívida, "
                    "varredura administrativa e lançamento de tarefas em uma única execução auditável.",
                    size=DEFAULT_FONT_SIZE,
                ),
                ft.Row(
                    [
                        input_equipes,
                        btn_iniciar,
                        btn_entenda_mais,
                        btn_parar,
                    ],
                    wrap=True,
                    spacing=8,
                    run_spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.END,
                ),
                txt_saida,
                ft.Row([btn_abrir_pasta]),
            ],
            spacing=8,
            tight=True,
        ),
        padding=12,
        border_radius=10,
        border=ft.border.all(1, ft.Colors.GREY_500),
        bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
    )

    return ft.Container(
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
                cabecalho,
                painel,
                log_execucao,
            ],
            spacing=8,
            tight=True,
        )
    )
