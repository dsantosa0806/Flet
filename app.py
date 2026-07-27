import flet as ft
from views.aba_consulta_sapiens_divida import aba_consulta_sapiens
from views.aba_consulta_sior import aba_consulta
from views.aba_consulta_sior_cobranca import aba_consulta_auto_cobranca
from views.aba_consulta_sior_painel_supervisor import aba_consulta_sior_painel_supervisor
from views.aba_consulta_sior_placa import aba_consulta_sior_placa
from views.aba_consulta_sior_proprietario import aba_consulta_sior_proprietario
from views.aba_download import aba_download
from views.aba_download_editais_v2 import aba_download_editais_v2
from views.aba_sobre import aba_sobre
from views.popup_login_sior_manual import aba_login_manual_sior
from config import (
    DEFAULT_FONT_SIZE,
    HEADING_FONT_SIZE,
    WINDOW_WIDTH,
    WINDOW_HEIGHT,
    APP_TITLE,
    APP_PROFILE,
    ROTULO_PERFIL,
    IS_ADMIN,
    IS_SUPERVISAO,
    IS_TECNICO,
)
from views.aba_inicial import aba_inicial
from views.aba_favoritos import aba_favoritos
from views.aba_historico import aba_historico
from views.aba_configuracoes import aba_configuracoes
from views.aba_consulta_sior_cobranca_devedor import aba_consulta_auto_cobranca_devedor
from views.aba_copia_pa import aba_copia_pa
from views.aba_consulta_cadin import aba_consulta_cadin
from utils.expiry_login import obter_texto_expiracoes_login
from navegador.sior_selenium_execution import finalizar_navegadores_sior_imediato
import threading
from utils.popups import mostrar_alerta
from core.auth import obter_perfil_aplicacao
from core.permissoes import Recurso, tem_permissao
from views.admin.aba_admin_varredura_sior import aba_admin_varredura_sior
from views.admin.aba_admin_backlog import aba_admin_backlog
from views.admin.aba_admin_sapiens_tarefas import aba_admin_sapiens_tarefas
from views.admin.aba_admin_sapiens_extintos_pagamento import (
    aba_admin_sapiens_extintos_pagamento
)
from views.admin.aba_admin_sior_suspensao import aba_admin_sior_suspensao
from views.admin.aba_admin_sior_reativacao import aba_admin_sior_reativacao
from views.admin.aba_admin_sior_registro_pagamento import aba_admin_sior_registro_pagamento
from views.admin.aba_admin_sior_varredura_encaminhamento import (
    aba_admin_sior_varredura_encaminhamento
)
from views.admin.aba_admin_sior_encaminhar_devedores import (
    aba_admin_sior_encaminhar_devedores
)
from views.admin.aba_admin_sior_distribuicao_devedores import (
    aba_admin_sior_distribuicao_devedores
)
from views.admin.aba_admin_sior_encaminhar_ait import (
    aba_admin_sior_encaminhar_ait
)
from views.admin.aba_admin_sior_extincao_cobranca import (
    aba_admin_sior_extincao_cobranca
)
from views.admin.aba_admin_sapiens_tarefas_em_aberto_setor import (
    aba_admin_sapiens_tarefas_em_aberto_setor
)
from views.admin.aba_admin_sapiens_creditos_suspensos_parcelamento import (
    aba_admin_sapiens_creditos_suspensos_parcelamento
)
from views.admin.aba_admin_sapiens_divida import (
    aba_admin_sapiens_divida,
    aba_admin_sapiens_divida_cadastro,
    aba_admin_sapiens_divida_varredura_solo,
    aba_admin_sapiens_divida_lancamento_solo,
)
from views.admin.aba_admin_sapiens_divida_redistribuicao import (
    aba_admin_sapiens_divida_redistribuicao,
)
from views.admin.aba_admin_sapiens_integracao import (
    aba_admin_sapiens_integracao,
)
from views.admin.aba_admin_sapiens_integracao_editais import (
    aba_admin_sapiens_integracao_editais,
)
from views.admin.aba_admin_sapiens_integracao_nups import (
    aba_admin_sapiens_integracao_nups,
)
from views.admin.aba_admin_sapiens_integracao_base_auto import (
    aba_admin_sapiens_integracao_base_auto,
)
from views.admin.aba_admin_sapiens_download_processo import (
    aba_admin_sapiens_download_processo)
from views.aba_sior_distribuicao_processos import aba_sior_distribuicao_processos
from views.admin.aba_admin_sior_recuperacao_pfe import (
    aba_admin_sior_recuperacao_pfe)
from views.tela_renovacao_app import exigir_renovacao_antes_de_abrir
from views.components.assistente_ia_dialog import abrir_assistente_ia_dialog
from core.user_data import UserDataService, get_route, set_current_service


def construir_cabecalho(toggle_switch):
    return ft.Row([
        ft.Text(APP_TITLE, size=HEADING_FONT_SIZE, weight="bold"),
        toggle_switch
    ])


def main(page: ft.Page):

    def montar_aplicacao():
        perfil_atual = obter_perfil_aplicacao()
        perfil_nome = getattr(perfil_atual, "value", str(perfil_atual))
        user_data = UserDataService(profile=perfil_nome)
        set_current_service(user_data)
        try:
            user_data.cleanup()
        except Exception as ex:
            print(f"Falha na limpeza automática do histórico: {ex}")
        user_data.record("aplicacao_aberta", destination="Inicio", status="sucesso")

        aba_atual = {
            "destino": "Inicio"
        }

        def abrir_assistente_ia(e=None):
            contexto_base = (
                f"Aplicação: {APP_TITLE}\n"
                f"Perfil: {ROTULO_PERFIL}\n"
                f"Destino/Aba atual: {aba_atual.get('destino', 'Inicio')}\n"
                f"Versão/Canal: {APP_PROFILE}\n"
            )

            abrir_assistente_ia_dialog(
                ft=ft,
                page=page,
                contexto_base=contexto_base
            )

        def acesso_negado():
            return ft.Column(
                [
                    ft.Icon(ft.Icons.LOCK_OUTLINE, size=48, color=ft.Colors.RED_400),
                    ft.Text(
                        "Acesso não autorizado",
                        size=HEADING_FONT_SIZE,
                        weight="bold",
                        color=ft.Colors.RED_400
                    ),
                    ft.Text(
                        "Seu perfil não possui permissão para acessar esta funcionalidade.",
                        size=DEFAULT_FONT_SIZE
                    )
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                alignment=ft.MainAxisAlignment.CENTER,
                expand=True
            )

        def pode_acessar(destino: str) -> bool:
            destino = str(destino or "").strip()
            if destino in {"Inicio", "Home_Favoritos", "Home_Historico", "Home_Configuracoes", "Sobre"}:
                return True

            try:
                recurso = Recurso(destino)
                if not tem_permissao(perfil_atual, recurso):
                    return False
            except ValueError:
                pass

            rotas_somente_admin = {
                "ADMIN_Backlog",
                "ADMIN_Varredura_SIOR",
                "ADMIN_Sapiens_Extintos_Pagamento",
                "ADMIN_SIOR_Suspensao",
                "ADMIN_SIOR_Reativacao",
                "ADMIN_SIOR_Extincao_Cobranca",
                "ADMIN_SIOR_Registro_Pagamento",
                "ADMIN_SIOR_Varredura_Encaminhamento",
                "ADMIN_SIOR_Distribuicao_Devedores",
                "ADMIN_SIOR_Encaminhar_Devedores",
                "ADMIN_SIOR_Encaminhar_AIT",
                "ADMIN_SIOR_Recuperacao_PFE",
                "ADMIN_Sapiens_Tarefas_Em_Aberto_Setor",
                "ADMIN_Sapiens_Creditos_Suspensos_Parcelamento",
                "ADMIN_Sapiens_Divida",
                "ADMIN_Sapiens_Divida_Cadastro",
                "ADMIN_Sapiens_Divida_Varredura",
                "ADMIN_Sapiens_Divida_Lancamento",
                "ADMIN_Sapiens_Divida_Redistribuicao",
                "ADMIN_Sapiens_Cadastramento_Integrado",
                "ADMIN_Sapiens_Integracao_Editais",
                "ADMIN_Sapiens_Integracao_Nups",
                "ADMIN_Sapiens_Integracao_Base_Auto",
            }
            if destino in rotas_somente_admin:
                return IS_ADMIN
            if destino in {"SIOR_Consulta_Painel_Super", "SIOR_Distribuicao_Processos"}:
                return not IS_TECNICO
            return True

        bloqueio_navegacao = ft.Ref[bool]()
        bloqueio_navegacao.current = False

        fechando_aplicacao = ft.Ref[bool]()
        fechando_aplicacao.current = False

        execucao_atual = {"token": None}

        dialogo_versao = ft.AlertDialog(
            modal=True,
            title=ft.Text(""),
            content=ft.Text(""),
            actions=[],
            open=False
        )

        page.dialog = dialogo_versao
        page.title = APP_TITLE
        page.window_width = WINDOW_WIDTH
        page.window_height = WINDOW_HEIGHT
        page.scroll = "AUTO"
        page.padding = 25
        preferencias_iniciais = user_data.preferences()
        tema_inicial = "dark" if preferencias_iniciais.get("tema") == "dark" else "light"
        page.theme_mode = tema_inicial
        page.window_resizable = True
        page.window_prevent_close = False

        # =========================================================
        # FECHAMENTO SEGURO DA APLICAÇÃO
        # =========================================================

        def ao_fechar_app(e):
            evento = getattr(e, "data", "")

            if evento not in ("close", "closing"):
                return

            if fechando_aplicacao.current:
                return

            fechando_aplicacao.current = True
            bloqueio_navegacao.current = True

            try:
                if execucao_atual.get("token"):
                    user_data.end_execution(
                        execucao_atual.get("token"),
                        status="interrompido",
                        details={"motivo": "fechamento_aplicacao"},
                    )
                    execucao_atual["token"] = None
                user_data.record(
                    "aplicacao_fechada",
                    destination=aba_atual.get("destino"),
                    status="sucesso",
                )
            except Exception:
                pass

            try:
                mostrar_alerta(
                    ft,
                    page,
                    "Aplicação em encerramento",
                    "Estamos fechando a aplicação. Aguarde um instante...",
                    tipo="info",
                    duracao=0.6
                )
            except Exception as ex:
                print(f"Erro ao exibir popup de encerramento: {ex}")

            def fechar_definitivamente():
                try:
                    finalizar_navegadores_sior_imediato()
                except Exception as ex:
                    print(f"Erro ao disparar fechamento imediato SIOR: {ex}")

                try:
                    page.window_prevent_close = False
                except Exception:
                    pass

                try:
                    page.window.prevent_close = False
                except Exception:
                    pass

                try:
                    page.window_destroy()
                    return
                except Exception:
                    pass

                try:
                    page.window.destroy()
                    return
                except Exception:
                    pass

            timer = threading.Timer(0.7, fechar_definitivamente)
            timer.daemon = True
            timer.start()

        # Compatibilidade com versões antigas do Flet
        try:
            page.window_prevent_close = True
            page.on_window_event = ao_fechar_app
        except Exception:
            pass

        # Compatibilidade com versões mais recentes do Flet
        try:
            page.window.prevent_close = True
            page.window.on_event = ao_fechar_app
        except Exception:
            pass

        # =========================================================
        # ALTERNÂNCIA DE TEMA
        # =========================================================

        def aplicar_tema(tema: str, salvar: bool = False):
            tema = "dark" if tema == "dark" else "light"
            page.theme_mode = tema
            toggle_switch.value = tema == "dark"
            toggle_switch.label = "🌞 Modo Claro" if tema == "dark" else "🌙 Modo Escuro"
            if salvar:
                user_data.update_preferences(tema=tema)
            page.update()

        def toggle_theme(e):
            tema = "dark" if bool(e.control.value) else "light"
            aplicar_tema(tema, salvar=True)

        toggle_switch = ft.Switch(
            label="🌞 Modo Claro" if tema_inicial == "dark" else "🌙 Modo Escuro",
            value=tema_inicial == "dark",
            on_change=toggle_theme,
            tooltip="Alternar claro/escuro"
        )

        txt_expiracao_login = ft.Text(
            value=obter_texto_expiracoes_login(),
            size=10,
            italic=True,
            color=ft.Colors.GREY_400,
            selectable=True
        )

        def cor_badge_perfil():
            if IS_ADMIN:
                return ft.Colors.RED_600

            if IS_SUPERVISAO:
                return ft.Colors.BLUE_600

            return ft.Colors.GREEN_700

        txt_perfil = ft.Container(
            content=ft.Text(
                f"Perfil: {ROTULO_PERFIL}",
                size=10,
                weight="bold",
                color="white"
            ),
            bgcolor=cor_badge_perfil(),
            padding=ft.padding.symmetric(horizontal=10, vertical=4),
            border_radius=20
        )

        btn_assistente_ia = ft.IconButton(
            icon=ft.Icons.AUTO_AWESOME,
            tooltip="Assistente IA",
            icon_color=ft.Colors.BLUE_700,
            # on_click=abrir_assistente_ia
        )

        def atualizar_botao_favorito():
            destino = aba_atual.get("destino", "Inicio")
            # Compatibilidade: o route_catalog não faz parte deste patch.
            # Evita que uma versão antiga do catálogo impeça a abertura da nova tela.
            if destino in {
                "ADMIN_Sapiens_Cadastramento_Integrado",
                "ADMIN_Sapiens_Integracao_Editais",
                "ADMIN_Sapiens_Integracao_Nups",
                "ADMIN_Sapiens_Integracao_Base_Auto",
            }:
                btn_favorito_atual.disabled = True
                btn_favorito_atual.icon = ft.Icons.STAR_BORDER
                btn_favorito_atual.icon_color = ft.Colors.GREY_500
                btn_favorito_atual.tooltip = "Favorito indisponível para esta rota nesta versão."
                return
            rota = get_route(destino)
            favorito_permitido = rota.favorite_allowed or destino in {"Sobre", "ADMIN_Backlog"}
            permitido = favorito_permitido and pode_acessar(destino)
            favorito = permitido and user_data.is_favorite(destino)
            btn_favorito_atual.disabled = not permitido
            btn_favorito_atual.icon = ft.Icons.STAR if favorito else ft.Icons.STAR_BORDER
            btn_favorito_atual.icon_color = (
                ft.Colors.AMBER_700 if favorito else ft.Colors.GREY_500
            )
            btn_favorito_atual.tooltip = (
                "Remover esta funcionalidade dos favoritos"
                if favorito
                else "Adicionar esta funcionalidade aos favoritos"
            )

        def alternar_favorito_atual(e=None):
            destino = aba_atual.get("destino", "Inicio")
            rota = get_route(destino)
            favorito_permitido = rota.favorite_allowed or destino in {"Sobre", "ADMIN_Backlog"}
            if not favorito_permitido:
                return
            favorito = user_data.toggle_favorite(destino)
            atualizar_botao_favorito()
            page.snack_bar = ft.SnackBar(
                ft.Text(
                    "⭐ Funcionalidade adicionada aos favoritos."
                    if favorito
                    else "☆ Funcionalidade removida dos favoritos."
                ),
                bgcolor=ft.Colors.BLUE_700,
            )
            page.snack_bar.open = True
            page.update()

        btn_favorito_atual = ft.IconButton(
            icon=ft.Icons.STAR_BORDER,
            tooltip="Adicionar esta funcionalidade aos favoritos",
            icon_color=ft.Colors.GREY_500,
            on_click=alternar_favorito_atual,
            disabled=True,
        )

        cabecalho = ft.Row([
            ft.Text(APP_TITLE, size=HEADING_FONT_SIZE, weight="bold"),
            txt_perfil,
            ft.Container(expand=True),
            btn_favorito_atual,
            btn_assistente_ia,
            txt_expiracao_login,
            toggle_switch
        ])

        conteudo_abas = ft.Container(expand=True)

        def bloquear():
            if not bloqueio_navegacao.current:
                try:
                    execucao_atual["token"] = user_data.begin_execution(
                        aba_atual.get("destino", "Inicio")
                    )
                except Exception:
                    execucao_atual["token"] = None
            bloqueio_navegacao.current = True

        def desbloquear(status_execucao: str = "sucesso", quantidade=None, detalhes=None):
            bloqueio_navegacao.current = False
            try:
                user_data.end_execution(
                    execucao_atual.get("token"),
                    status=status_execucao,
                    quantity=quantidade,
                    details=detalhes,
                )
            except Exception:
                pass
            finally:
                execucao_atual["token"] = None
            txt_expiracao_login.value = obter_texto_expiracoes_login()

        # =========================================================
        # CALLBACK PARA MUDAR CONTEÚDO
        # =========================================================

        def atualizar_conteudo(opcao: str):
            if bloqueio_navegacao.current:
                user_data.record(
                    "navegacao_bloqueada",
                    destination=opcao,
                    status="bloqueado",
                    details={"aba_em_execucao": aba_atual.get("destino")},
                )
                page.snack_bar = ft.SnackBar(
                    ft.Text("⚠ Aguarde a finalização do processo atual antes de trocar de aba."),
                    bgcolor=ft.Colors.AMBER
                )
                page.snack_bar.open = True
                page.update()
                return

            if not pode_acessar(opcao):
                user_data.record("acesso_negado", destination=opcao, status="negado")
                conteudo_abas.content = acesso_negado()
                page.snack_bar = ft.SnackBar(
                    ft.Text("🔒 Seu perfil não possui permissão para esta funcionalidade."),
                    bgcolor=ft.Colors.RED_400
                )
                page.snack_bar.open = True
                page.update()
                return

            match opcao:
                case "ADMIN_Backlog":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_backlog(
                        ft,
                        HEADING_FONT_SIZE,
                        DEFAULT_FONT_SIZE,
                        page=page,
                    )

                case "ADMIN_Varredura_SIOR":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_varredura_sior(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Tarefas":
                    conteudo_abas.content = aba_admin_sapiens_tarefas(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Extintos_Pagamento":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_extintos_pagamento(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_SIOR_Suspensao":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sior_suspensao(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_SIOR_Reativacao":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sior_reativacao(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_SIOR_Extincao_Cobranca":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sior_extincao_cobranca(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_SIOR_Registro_Pagamento":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sior_registro_pagamento(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_SIOR_Varredura_Encaminhamento":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sior_varredura_encaminhamento(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_SIOR_Distribuicao_Devedores":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sior_distribuicao_devedores(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_SIOR_Encaminhar_Devedores":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sior_encaminhar_devedores(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_SIOR_Encaminhar_AIT":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sior_encaminhar_ait(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_SIOR_Recuperacao_PFE":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sior_recuperacao_pfe(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Tarefas_Em_Aberto_Setor":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_tarefas_em_aberto_setor(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Creditos_Suspensos_Parcelamento":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_creditos_suspensos_parcelamento(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Divida" | "ADMIN_Sapiens_Divida_Cadastro":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_divida_cadastro(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Divida_Varredura":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_divida_varredura_solo(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Divida_Lancamento":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_divida_lancamento_solo(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Cadastramento_Integrado":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_integracao(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Integracao_Editais":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_integracao_editais(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Integracao_Nups":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_integracao_nups(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Integracao_Base_Auto":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_integracao_base_auto(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Divida_Redistribuicao":
                    if not IS_ADMIN:
                        conteudo_abas.content = acesso_negado()
                        page.snack_bar = ft.SnackBar(
                            ft.Text("🔒 Acesso restrito ao administrador."),
                            bgcolor=ft.Colors.RED_400
                        )
                        page.snack_bar.open = True
                        page.update()
                        return

                    conteudo_abas.content = aba_admin_sapiens_divida_redistribuicao(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "ADMIN_Sapiens_Download_Processo_NUP":
                    conteudo_abas.content = aba_admin_sapiens_download_processo(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "SIOR_Distribuicao_Processos":
                    conteudo_abas.content = aba_sior_distribuicao_processos(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "SIOR_Consulta":
                    conteudo_abas.content = aba_consulta(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "SIOR_Proprietario":
                    conteudo_abas.content = aba_consulta_sior_proprietario(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "SIOR_Placa":
                    conteudo_abas.content = aba_consulta_sior_placa(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "SIOR_Download":
                    conteudo_abas.content = aba_download(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "SIOR_Download_Editais":
                    conteudo_abas.content = aba_download_editais_v2(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "Sapiens_Consulta":
                    conteudo_abas.content = aba_consulta_sapiens(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "Sapiens_Copia_Pa":
                    conteudo_abas.content = aba_copia_pa(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "Sobre":
                    conteudo_abas.content = aba_sobre(
                        ft,
                        HEADING_FONT_SIZE,
                        DEFAULT_FONT_SIZE,
                        page=page,
                        navegar=atualizar_conteudo,
                        pode_acessar=pode_acessar,
                    )

                case "Login Manual SIOR":
                    conteudo_abas.content = aba_login_manual_sior(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page
                    )

                case "Inicio":
                    conteudo_abas.content = aba_inicial(
                        ft,
                        HEADING_FONT_SIZE,
                        DEFAULT_FONT_SIZE,
                        page,
                        navegar=atualizar_conteudo,
                        perfil_atual=perfil_atual,
                        pode_acessar=pode_acessar,
                        user_data=user_data,
                    )

                case "Home_Favoritos":
                    conteudo_abas.content = aba_favoritos(
                        ft,
                        HEADING_FONT_SIZE,
                        DEFAULT_FONT_SIZE,
                        page,
                        navegar=atualizar_conteudo,
                        pode_acessar=pode_acessar,
                        user_data=user_data,
                    )

                case "Home_Historico":
                    conteudo_abas.content = aba_historico(
                        ft,
                        HEADING_FONT_SIZE,
                        DEFAULT_FONT_SIZE,
                        page,
                        navegar=atualizar_conteudo,
                        pode_acessar=pode_acessar,
                        user_data=user_data,
                    )

                case "Home_Configuracoes":
                    conteudo_abas.content = aba_configuracoes(
                        ft,
                        HEADING_FONT_SIZE,
                        DEFAULT_FONT_SIZE,
                        page,
                        navegar=atualizar_conteudo,
                        user_data=user_data,
                        aplicar_tema=lambda tema: aplicar_tema(tema, salvar=False),
                    )

                case "SIOR_Consulta_Cobranca":
                    conteudo_abas.content = aba_consulta_auto_cobranca(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "SIOR_Consulta_Cobranca_Devedor":
                    conteudo_abas.content = aba_consulta_auto_cobranca_devedor(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "SIOR_Consulta_Painel_Super":
                    conteudo_abas.content = aba_consulta_sior_painel_supervisor(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page,
                        bloquear,
                        desbloquear
                    )

                case "CADIN_Consulta":
                    conteudo_abas.content = aba_consulta_cadin(
                        ft,
                        DEFAULT_FONT_SIZE,
                        HEADING_FONT_SIZE,
                        page
                    )

                case _:
                    page.snack_bar = ft.SnackBar(
                        ft.Text(f"⚠ Opção de menu não encontrada: {opcao}"),
                        bgcolor=ft.Colors.RED_400
                    )
                    page.snack_bar.open = True

            aba_atual["destino"] = opcao
            user_data.navigate(opcao)
            atualizar_botao_favorito()
            txt_expiracao_login.value = obter_texto_expiracoes_login()
            page.update()

        # =========================================================
        # MENU PRINCIPAL COM SUBMENUS E ÍCONES SIMPLES
        # =========================================================

        def texto_menu_principal(texto: str):
            return ft.Container(
                content=ft.Text(
                    texto,
                    weight="bold",
                    no_wrap=True
                ),
                padding=ft.padding.symmetric(
                    horizontal=4,
                    vertical=2
                )
            )

        def texto_item_menu(texto: str, largura: int = 250):
            return ft.Container(
                content=ft.Text(
                    texto,
                    no_wrap=True,
                    overflow=ft.TextOverflow.VISIBLE
                ),
                width=largura,
                padding=ft.padding.symmetric(
                    horizontal=2,
                    vertical=2
                )
            )

        def somente_permitidos(controles):
            """
            Remove itens None da lista de controles.

            Hoje todos os menus são de acesso geral.
            No futuro, quando houver módulos restritos,
            o item_menu poderá retornar None para esconder
            opções não permitidas.
            """
            return [
                controle
                for controle in controles
                if controle is not None
            ]

        def item_menu(
                texto: str,
                icone,
                destino: str,
                largura: int = 250,
                permitido: bool = True
        ):
            """
            Cria um item de menu.

            Parâmetro permitido:
            - True: exibe o item normalmente.
            - False: retorna None e o item será removido
              pelo somente_permitidos().
            """

            if not permitido:
                return None

            return ft.MenuItemButton(
                leading=ft.Icon(
                    icone,
                    size=18
                ),
                content=texto_item_menu(
                    texto,
                    largura
                ),
                on_click=lambda e: atualizar_conteudo(
                    destino
                )
            )

        def submenu_menu(
                texto: str,
                icone,
                controles,
                largura: int = 250
        ):
            """
            Cria um submenu com ícone e seta lateral.
            """

            controles = somente_permitidos(controles)

            if not controles:
                return None

            return ft.SubmenuButton(
                content=ft.Container(
                    content=ft.Row(
                        controls=[
                            ft.Icon(
                                icone,
                                size=18
                            ),
                            ft.Text(
                                texto,
                                no_wrap=True
                            ),
                            ft.Container(
                                expand=True
                            ),
                            ft.Icon(
                                ft.Icons.CHEVRON_RIGHT,
                                size=18
                            ),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER
                    ),
                    width=largura,
                    padding=ft.padding.symmetric(
                        horizontal=2,
                        vertical=2
                    )
                ),
                controls=controles
            )

        # =========================================================
        # HOME
        # =========================================================
        menu_admin = None

        if IS_ADMIN:
            def texto_submenu_admin(titulo, icone):
                return ft.Row(
                    controls=[
                        ft.Icon(
                            icone,
                            size=18
                        ),
                        ft.Text(
                            titulo,
                            size=DEFAULT_FONT_SIZE,
                            weight="bold"
                        )
                    ],
                    spacing=8
                )

            menu_admin = ft.SubmenuButton(
                content=texto_menu_principal("Admin"),
                controls=somente_permitidos([

                    item_menu(
                        "Backlog Técnico",
                        ft.Icons.ARCHITECTURE,
                        "ADMIN_Backlog",
                        largura=280,
                        permitido=True
                    ),

                    # ==================================================
                    # SUBMENU ADMIN > SIOR
                    # ==================================================
                    ft.SubmenuButton(
                        content=texto_submenu_admin(
                            "SIOR",
                            ft.Icons.HUB_OUTLINED
                        ),
                        controls=somente_permitidos([

                            item_menu(
                                "Varredura - Cadastro Dívida",
                                ft.Icons.ADMIN_PANEL_SETTINGS,
                                "ADMIN_Varredura_SIOR",
                                largura=280,
                                permitido=True
                            ),

                            item_menu(
                                "Suspensão - Cobrança",
                                ft.Icons.PAUSE_CIRCLE_OUTLINE,
                                "ADMIN_SIOR_Suspensao",
                                largura=280,
                                permitido=True
                            ),

                            item_menu(
                                "Reativação - Cobrança",
                                ft.Icons.RESTART_ALT,
                                "ADMIN_SIOR_Reativacao",
                                largura=280,
                                permitido=True
                            ),

                            item_menu(
                                "Extinção de Cobrança",
                                ft.Icons.REMOVE_CIRCLE_OUTLINE,
                                "ADMIN_SIOR_Extincao_Cobranca",
                                largura=280,
                                permitido=True
                            ),

                            item_menu(
                                "Registro de Pagamento",
                                ft.Icons.PAYMENT,
                                "ADMIN_SIOR_Registro_Pagamento",
                                largura=280,
                                permitido=True
                            ),

                            item_menu(
                                "Distribuição de Devedores",
                                ft.Icons.ACCOUNT_TREE_OUTLINED,
                                "ADMIN_SIOR_Distribuicao_Devedores",
                                largura=280,
                                permitido=True
                            ),

                            ft.SubmenuButton(
                                content=texto_submenu_admin(
                                    "Encaminhamento SIOR",
                                    ft.Icons.FORWARD_TO_INBOX_OUTLINED
                                ),
                                controls=somente_permitidos([
                                    item_menu(
                                        "Varredura SIOR - Encaminhamento",
                                        ft.Icons.DASHBOARD_OUTLINED,
                                        "ADMIN_SIOR_Varredura_Encaminhamento",
                                        largura=310,
                                        permitido=True
                                    ),

                                    item_menu(
                                        "Encaminhar Devedores SIOR",
                                        ft.Icons.SEND,
                                        "ADMIN_SIOR_Encaminhar_Devedores",
                                        largura=310,
                                        permitido=True
                                    ),

                                    item_menu(
                                        "Encaminhamento SIOR por AIT",
                                        ft.Icons.FACT_CHECK_OUTLINED,
                                        "ADMIN_SIOR_Encaminhar_AIT",
                                        largura=310,
                                        permitido=True
                                    ),
                                ])
                            ),

                            item_menu(
                                "Análise Recuperação Créditos PFE",
                                ft.Icons.INSIGHTS_OUTLINED,
                                "ADMIN_SIOR_Recuperacao_PFE",
                                largura=330,
                                permitido=True
                            ),
                        ])
                    ),

                    # ==================================================
                    # SUBMENU ADMIN > SAPIENS
                    # ==================================================
                    ft.SubmenuButton(
                        content=texto_submenu_admin(
                            "Sapiens",
                            ft.Icons.ACCOUNT_TREE_OUTLINED
                        ),
                        controls=somente_permitidos([

                            ft.SubmenuButton(
                                content=texto_submenu_admin(
                                    "Relatórios",
                                    ft.Icons.ASSESSMENT_OUTLINED
                                ),
                                controls=somente_permitidos([
                                    item_menu(
                                        "Relatórios de Tarefas",
                                        ft.Icons.ASSIGNMENT_OUTLINED,
                                        "ADMIN_Sapiens_Tarefas",
                                        largura=330,
                                        permitido=True
                                    ),
                                    item_menu(
                                        "Extintos por Pagamento",
                                        ft.Icons.MONETIZATION_ON_OUTLINED,
                                        "ADMIN_Sapiens_Extintos_Pagamento",
                                        largura=330,
                                        permitido=True
                                    ),
                                    item_menu(
                                        "Sapiens - Tarefas em Aberto Setor",
                                        ft.Icons.PENDING_ACTIONS_OUTLINED,
                                        "ADMIN_Sapiens_Tarefas_Em_Aberto_Setor",
                                        largura=350,
                                        permitido=True
                                    ),
                                    item_menu(
                                        "Créditos Suspensos por Parcelamento",
                                        ft.Icons.PAUSE_CIRCLE_OUTLINE,
                                        "ADMIN_Sapiens_Creditos_Suspensos_Parcelamento",
                                        largura=380,
                                        permitido=True
                                    ),
                                ])
                            ),

                            ft.SubmenuButton(
                                content=texto_submenu_admin(
                                    "Integração",
                                    ft.Icons.ACCOUNT_TREE_OUTLINED
                                ),
                                controls=somente_permitidos([
                                    item_menu(
                                        "Cadastramento Integrado",
                                        ft.Icons.HUB_OUTLINED,
                                        "ADMIN_Sapiens_Cadastramento_Integrado",
                                        largura=350,
                                        permitido=True
                                    ),
                                    ft.SubmenuButton(
                                        content=texto_submenu_admin(
                                            "Configurações",
                                            ft.Icons.SETTINGS_OUTLINED
                                        ),
                                        controls=somente_permitidos([
                                            item_menu(
                                                "Editais ativos",
                                                ft.Icons.EVENT_AVAILABLE,
                                                "ADMIN_Sapiens_Integracao_Editais",
                                                largura=340,
                                                permitido=True
                                            ),
                                            item_menu(
                                                "Banco de NUPs cadastrados",
                                                ft.Icons.STORAGE,
                                                "ADMIN_Sapiens_Integracao_Nups",
                                                largura=360,
                                                permitido=True
                                            ),
                                            item_menu(
                                                "Importação Base de apoio AUTO",
                                                ft.Icons.UPLOAD_FILE,
                                                "ADMIN_Sapiens_Integracao_Base_Auto",
                                                largura=380,
                                                permitido=True
                                            ),
                                        ])
                                    ),
                                ])
                            ),

                            ft.SubmenuButton(
                                content=texto_submenu_admin(
                                    "Cadastro Sapiens",
                                    ft.Icons.APP_REGISTRATION_OUTLINED
                                ),
                                controls=somente_permitidos([
                                    item_menu(
                                        "Cadastramento Sapiens (dívida)",
                                        ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED,
                                        "ADMIN_Sapiens_Divida_Cadastro",
                                        largura=330,
                                        permitido=True
                                    ),
                                    item_menu(
                                        "Varredura cadastro (administrativo)",
                                        ft.Icons.MANAGE_SEARCH,
                                        "ADMIN_Sapiens_Divida_Varredura",
                                        largura=330,
                                        permitido=True
                                    ),
                                    item_menu(
                                        "Lançamento de tarefas (dívida)",
                                        ft.Icons.TASK_ALT,
                                        "ADMIN_Sapiens_Divida_Lancamento",
                                        largura=350,
                                        permitido=True
                                    ),
                                    item_menu(
                                        "Redistribuir Créditos (dívida)",
                                        ft.Icons.SWAP_HORIZ,
                                        "ADMIN_Sapiens_Divida_Redistribuicao",
                                        largura=350,
                                        permitido=True
                                    ),
                                ])
                            ),

                            item_menu(
                                "Download Processo por NUP",
                                ft.Icons.DOWNLOAD,
                                "ADMIN_Sapiens_Download_Processo_NUP",
                                largura=330,
                                permitido=True
                            ),
                        ])
                    ),
                ])
            )

        menu_home = ft.SubmenuButton(
            content=texto_menu_principal("Home"),
            controls=somente_permitidos([
                item_menu(
                    "Início",
                    ft.Icons.HOME_OUTLINED,
                    "Inicio",
                    largura=260
                ),
                item_menu(
                    "Favoritos",
                    ft.Icons.STAR_OUTLINE,
                    "Home_Favoritos",
                    largura=260
                ),
                submenu_menu(
                    "Histórico",
                    ft.Icons.HISTORY,
                    somente_permitidos([
                        item_menu(
                            "Atividades recentes",
                            ft.Icons.RECEIPT_LONG_OUTLINED,
                            "Home_Historico",
                            largura=280
                        ),
                        item_menu(
                            "Configurações",
                            ft.Icons.SETTINGS_OUTLINED,
                            "Home_Configuracoes",
                            largura=280
                        ),
                    ]),
                    largura=260
                ),
            ])
        )

        # =========================================================
        # SIOR
        # =========================================================

        menu_sior = ft.SubmenuButton(
            content=texto_menu_principal("SIOR"),
            controls=somente_permitidos([

                submenu_menu(
                    "Consulta",
                    ft.Icons.SEARCH,
                    somente_permitidos([
                        item_menu(
                            "Auto de Infração",
                            ft.Icons.DESCRIPTION_OUTLINED,
                            "SIOR_Consulta",
                            largura=260
                        ),

                        item_menu(
                            "Proprietário",
                            ft.Icons.PERSON_SEARCH_OUTLINED,
                            "SIOR_Proprietario",
                            largura=260
                        ),

                        item_menu(
                            "Placa",
                            ft.Icons.DIRECTIONS_CAR_OUTLINED,
                            "SIOR_Placa",
                            largura=260
                        ),

                        item_menu(
                            "Auto de Infração Cobrança",
                            ft.Icons.REQUEST_QUOTE,
                            "SIOR_Consulta_Cobranca",
                            largura=260
                        ),

                        item_menu(
                            "Devedor em Cobrança",
                            ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED,
                            "SIOR_Consulta_Cobranca_Devedor",
                            largura=260
                        ),

                        item_menu(
                            "Acompanhamento Painel Supervisor",
                            ft.Icons.DASHBOARD_OUTLINED,
                            "SIOR_Consulta_Painel_Super",
                            largura=260,
                            permitido=not IS_TECNICO
                        ),

                    ]),
                    largura=240
                ),

                item_menu(
                    "Distribuição de Processos",
                    ft.Icons.ACCOUNT_TREE_OUTLINED,
                    "SIOR_Distribuicao_Processos",
                    largura=280,
                    permitido=not IS_TECNICO
                ),

                item_menu(
                    "Download Relatórios",
                    ft.Icons.DOWNLOAD,
                    "SIOR_Download",
                    largura=240
                ),

                item_menu(
                    "Download Editais",
                    ft.Icons.DESCRIPTION_OUTLINED,
                    "SIOR_Download_Editais",
                    largura=240
                ),

                item_menu(
                    "Login Manual SIOR",
                    ft.Icons.LOGIN,
                    "Login Manual SIOR",
                    largura=240
                ),
            ])
        )

        # =========================================================
        # SAPIENS
        # =========================================================

        menu_sapiens = ft.SubmenuButton(
            content=texto_menu_principal("Sapiens"),
            controls=somente_permitidos([
                item_menu(
                    "Consulta Créditos",
                    ft.Icons.MONETIZATION_ON_OUTLINED,
                    "Sapiens_Consulta",
                    largura=240
                ),
                item_menu(
                    "Relatórios de Tarefas",
                    ft.Icons.ASSIGNMENT_OUTLINED,
                    "ADMIN_Sapiens_Tarefas",
                    largura=280,
                    permitido=not IS_TECNICO
                ),
                item_menu(
                    "Download Processo por NUP",
                    ft.Icons.DOWNLOAD,
                    "ADMIN_Sapiens_Download_Processo_NUP",
                    largura=330,
                ),

                # Caso queira reativar futuramente:
                # item_menu(
                #     "Download P.A's",
                #     ft.Icons.FOLDER_COPY_OUTLINED,
                #     "Sapiens_Copia_Pa",
                #     largura=240
                # ),
            ])
        )

        # =========================================================
        # CADIN
        # =========================================================

        menu_cadin = ft.SubmenuButton(
            content=texto_menu_principal("CADIN"),
            controls=somente_permitidos([
                item_menu(
                    "Consulta CADIN",
                    ft.Icons.FACT_CHECK_OUTLINED,
                    "CADIN_Consulta",
                    largura=240
                ),
            ])
        )

        # =========================================================
        # AJUDA
        # =========================================================

        menu_ajuda = ft.SubmenuButton(
            content=texto_menu_principal("Ajuda"),
            controls=somente_permitidos([
                item_menu(
                    "Sobre",
                    ft.Icons.INFO_OUTLINE,
                    "Sobre",
                    largura=240
                ),

                item_menu(
                    "Login Manual SIOR",
                    ft.Icons.LOGIN,
                    "Login Manual SIOR",
                    largura=240
                ),
            ])
        )

        # =========================================================
        # MENU FINAL
        # =========================================================

        menu = ft.MenuBar(
            controls=somente_permitidos([
                menu_admin,
                menu_home,
                menu_sior,
                menu_sapiens,
                menu_cadin,
                menu_ajuda,
            ])
        )

        # =========================================================
        # CONTEÚDO INICIAL PADRÃO
        # =========================================================

        rota_inicial = "Inicio"
        preferencias_abertura = user_data.preferences()
        if preferencias_abertura.get("abrir_ultima_tela"):
            candidata = str(preferencias_abertura.get("ultima_tela") or "Inicio")
            if pode_acessar(candidata):
                rota_inicial = candidata
        atualizar_conteudo(rota_inicial)

        layout = ft.Column([
            cabecalho,
            menu,
            ft.Divider(),
            conteudo_abas,
            dialogo_versao
        ], expand=True)

        page.add(layout)

    # =========================================================
    # VERIFICAÇÃO DE LICENÇA / RENOVAÇÃO ANTES DE ABRIR O APP
    # =========================================================
    exigir_renovacao_antes_de_abrir(
        ft=ft,
        page=page,
        montar_aplicacao_callback=montar_aplicacao,
    )

