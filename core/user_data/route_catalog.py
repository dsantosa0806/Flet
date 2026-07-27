from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RouteInfo:
    destination: str
    title: str
    group: str
    icon: str = "APPS"
    favorite_allowed: bool = True


_ROUTES = [
    RouteInfo("Inicio", "Início", "Home", "HOME", False),
    RouteInfo("Home_Favoritos", "Favoritos", "Home", "STAR", False),
    RouteInfo("Home_Historico", "Histórico de atividades", "Home", "HISTORY", False),
    RouteInfo("Home_Configuracoes", "Configurações", "Home", "SETTINGS", False),
    RouteInfo("Sobre", "Sobre", "Ajuda", "INFO_OUTLINE", False),
    RouteInfo("Login Manual SIOR", "Login Manual SIOR", "SIOR", "LOGIN"),
    RouteInfo("SIOR_Consulta", "Auto de Infração", "SIOR > Consulta", "DESCRIPTION_OUTLINED"),
    RouteInfo("SIOR_Proprietario", "Proprietário", "SIOR > Consulta", "PERSON_SEARCH_OUTLINED"),
    RouteInfo("SIOR_Placa", "Placa", "SIOR > Consulta", "DIRECTIONS_CAR_OUTLINED"),
    RouteInfo("SIOR_Consulta_Cobranca", "Auto de Infração Cobrança", "SIOR > Consulta", "REQUEST_QUOTE"),
    RouteInfo("SIOR_Consulta_Cobranca_Devedor", "Devedor em Cobrança", "SIOR > Consulta", "ACCOUNT_BALANCE_WALLET_OUTLINED"),
    RouteInfo("SIOR_Consulta_Painel_Super", "Acompanhamento Painel Supervisor", "SIOR > Consulta", "DASHBOARD_OUTLINED"),
    RouteInfo("SIOR_Distribuicao_Processos", "Distribuição de Processos", "SIOR", "ACCOUNT_TREE_OUTLINED"),
    RouteInfo("SIOR_Download", "Download Relatórios", "SIOR", "DOWNLOAD"),
    RouteInfo("SIOR_Download_Editais", "Download Editais", "SIOR", "DESCRIPTION_OUTLINED"),
    RouteInfo("Sapiens_Consulta", "Consulta Créditos", "Sapiens", "MONETIZATION_ON_OUTLINED"),
    RouteInfo("Sapiens_Copia_Pa", "Download P.A's", "Sapiens", "FOLDER_COPY_OUTLINED"),
    RouteInfo("CADIN_Consulta", "Consulta CADIN", "CADIN", "FACT_CHECK_OUTLINED"),
    RouteInfo("ADMIN_Varredura_SIOR", "Varredura - Cadastro Dívida", "Admin > SIOR", "ADMIN_PANEL_SETTINGS"),
    RouteInfo("ADMIN_Sapiens_Tarefas", "Relatórios de Tarefas", "Sapiens", "ASSIGNMENT_OUTLINED"),
    RouteInfo("ADMIN_Sapiens_Extintos_Pagamento", "Extintos por Pagamento", "Admin > Sapiens", "MONETIZATION_ON_OUTLINED"),
    RouteInfo("ADMIN_SIOR_Suspensao", "Suspensão - Cobrança", "Admin > SIOR", "PAUSE_CIRCLE_OUTLINE"),
    RouteInfo("ADMIN_SIOR_Reativacao", "Reativação - Cobrança", "Admin > SIOR", "REPLAY"),
    RouteInfo("ADMIN_SIOR_Extincao_Cobranca", "Extinção da Cobrança", "Admin > SIOR", "DELETE_SWEEP_OUTLINED"),
    RouteInfo("ADMIN_SIOR_Registro_Pagamento", "Registro de Pagamento", "Admin > SIOR", "PAYMENTS_OUTLINED"),
    RouteInfo("ADMIN_SIOR_Varredura_Encaminhamento", "Varredura SIOR Encaminhamento", "Admin > Encaminhamento SIOR", "MANAGE_SEARCH"),
    RouteInfo("ADMIN_SIOR_Distribuicao_Devedores", "Distribuição de Devedores", "Admin > SIOR", "ACCOUNT_TREE"),
    RouteInfo("ADMIN_SIOR_Encaminhar_Devedores", "Encaminhar Devedores SIOR", "Admin > Encaminhamento SIOR", "FORWARD_TO_INBOX"),
    RouteInfo("ADMIN_SIOR_Encaminhar_AIT", "Encaminhamento SIOR por AIT", "Admin > Encaminhamento SIOR", "ALT_ROUTE"),
    RouteInfo("ADMIN_SIOR_Recuperacao_PFE", "Análise Recuperação Créditos PFE", "Admin > SIOR", "ANALYTICS_OUTLINED"),
    RouteInfo("ADMIN_Sapiens_Tarefas_Em_Aberto_Setor", "Sapiens - Tarefas em Aberto Setor", "Admin > Sapiens", "PENDING_ACTIONS_OUTLINED"),
    RouteInfo("ADMIN_Sapiens_Creditos_Suspensos_Parcelamento", "Créditos Suspensos por Parcelamento", "Admin > Sapiens", "PAUSE_CIRCLE_OUTLINE"),
    RouteInfo("ADMIN_Sapiens_Divida", "Cadastro de Dívida", "Admin > Sapiens", "ACCOUNT_BALANCE_WALLET_OUTLINED"),
    RouteInfo("ADMIN_Sapiens_Download_Processo_NUP", "Download Processo por NUP", "Sapiens", "DOWNLOAD"),
    RouteInfo(
        "ADMIN_Sapiens_Cadastramento_Integrado",
        "Cadastramento Integrado",
        "Admin > Sapiens > Integração",
        "ACCOUNT_TREE_OUTLINED",
    ),

    RouteInfo(
        "ADMIN_Sapiens_Integracao_Editais",
        "Editais Ativos",
        "Admin > Sapiens > Integração > Configurações",
        "DESCRIPTION_OUTLINED",
    ),

    RouteInfo(
        "ADMIN_Sapiens_Integracao_Nups",
        "Banco de NUPs Cadastrados",
        "Admin > Sapiens > Integração > Configurações",
        "STORAGE_OUTLINED",
    ),

    RouteInfo(
        "ADMIN_Sapiens_Integracao_Base_Auto",
        "Importação Base de Apoio AUTO",
        "Admin > Sapiens > Integração > Configurações",
        "UPLOAD_FILE_OUTLINED",
    ),


]

ROUTES = {route.destination: route for route in _ROUTES}


def get_route(destination: str | None) -> RouteInfo:
    destination = str(destination or "").strip()
    return ROUTES.get(
        destination,
        RouteInfo(destination or "desconhecido", destination or "Desconhecido", "Outros", "APPS"),
    )


def all_routes() -> list[RouteInfo]:
    return list(_ROUTES)
