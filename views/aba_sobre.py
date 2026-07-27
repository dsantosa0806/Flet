"""Tela Sobre / Central de Ajuda do projeto.

A implementação é orientada por dados para facilitar a inclusão de novos módulos.
Mantém a assinatura original esperada pelo app.py:

    aba_sobre(ft, HEADING_FONT_SIZE, DEFAULT_FONT_SIZE)
"""

from __future__ import annotations

import unicodedata
from typing import Any


def aba_sobre(
    ft,
    HEADING_FONT_SIZE,
    DEFAULT_FONT_SIZE,
    page=None,
    navegar=None,
    pode_acessar=None,
):
    titulo_size = max(int(HEADING_FONT_SIZE or 22), 22)
    texto_size = max(int(DEFAULT_FONT_SIZE or 12), 12)
    texto_auxiliar_size = max(texto_size - 1, 11)

    # ==============================================================
    # Catálogo dos módulos
    # ==============================================================
    # Para adicionar um novo módulo, basta inserir outro dicionário nesta
    # lista. A pesquisa, o filtro, o totalizador e os cards são atualizados
    # automaticamente.
    modulos: list[dict[str, Any]] = [
        {
            "categoria": "Home e organização",
            "titulo": "Início, Favoritos e Histórico",
            "icone": ft.Icons.HOME_OUTLINED,
            "cor": ft.Colors.BLUE_700,
            "perfil": "Todos os perfis",
            "descricao": (
                "Centraliza os acessos mais utilizados, atalhos favoritos, atividades "
                "recentes e preferências locais da aplicação."
            ),
            "passos": [
                "Use Início para visualizar os principais acessos e informações da aplicação.",
                "Adicione módulos recorrentes aos Favoritos para reduzir o tempo de navegação.",
                "Consulte o Histórico para revisar ações executadas e acessos recentes.",
                "Use Configurações do histórico para limpar dados locais quando necessário.",
            ],
            "resultados": ["Navegação rápida", "Rastreabilidade local", "Preferências persistidas"],
        },
        {
            "categoria": "SIOR — Consultas",
            "titulo": "Consulta de Auto de Infração",
            "icone": ft.Icons.DESCRIPTION_OUTLINED,
            "cor": ft.Colors.BLUE_700,
            "perfil": "Todos os perfis",
            "descricao": (
                "Consulta um ou vários AITs no SIOR, apresenta os dados em tabela e permite "
                "exportação estruturada."
            ),
            "passos": [
                "Informe os AITs no formato aceito pela tela.",
                "Inicie a consulta e acompanhe o processamento.",
                "Use filtros para localizar situações ou autos específicos.",
                "Exporte o resultado para XLSX quando precisar trabalhar externamente.",
            ],
            "resultados": ["Tabela paginada", "Dados do AIT", "Arquivo XLSX"],
        },
        {
            "categoria": "SIOR — Consultas",
            "titulo": "Consulta por Proprietário e Placa",
            "icone": ft.Icons.PERSON_SEARCH_OUTLINED,
            "cor": ft.Colors.BLUE_700,
            "perfil": "Todos os perfis",
            "descricao": (
                "Localiza registros relacionados ao proprietário ou à placa do veículo, "
                "facilitando a análise consolidada dos autos vinculados."
            ),
            "passos": [
                "Escolha a consulta por Proprietário ou por Placa.",
                "Informe o identificador solicitado pela tela.",
                "Revise os registros retornados e aplique os filtros necessários.",
            ],
            "resultados": ["Autos vinculados", "Consulta consolidada", "Exportação de dados"],
        },
        {
            "categoria": "SIOR — Consultas",
            "titulo": "Consulta de Cobrança e Devedor",
            "icone": ft.Icons.REQUEST_QUOTE_OUTLINED,
            "cor": ft.Colors.TEAL_700,
            "perfil": "Todos os perfis",
            "descricao": (
                "Consulta informações do auto em cobrança e consolida dados associados ao "
                "devedor para apoio às rotinas de recuperação de crédito."
            ),
            "passos": [
                "Selecione Auto de Infração Cobrança ou Devedor em Cobrança.",
                "Informe o identificador solicitado.",
                "Acompanhe o retorno e exporte os dados quando necessário.",
            ],
            "resultados": ["Situação da cobrança", "Dados do devedor", "Informações do crédito"],
        },
        {
            "categoria": "SIOR — Gestão",
            "titulo": "Acompanhamento Painel Supervisor",
            "icone": ft.Icons.DASHBOARD_OUTLINED,
            "cor": ft.Colors.INDIGO_700,
            "perfil": "Admin e Supervisão",
            "descricao": (
                "Apresenta indicadores de produção, fases, técnicos, devedores, valores e "
                "datas para acompanhamento gerencial das equipes."
            ),
            "passos": [
                "Selecione a equipe desejada.",
                "Execute a extração dos dados do SIOR.",
                "Analise os cartões, resumos e cruzamentos disponíveis.",
                "Exporte o arquivo consolidado para análises complementares.",
            ],
            "resultados": ["Indicadores da equipe", "Resumo por técnico", "Planilha gerencial"],
        },
        {
            "categoria": "SIOR — Gestão",
            "titulo": "Distribuição de Processos",
            "icone": ft.Icons.ACCOUNT_TREE_OUTLINED,
            "cor": ft.Colors.INDIGO_700,
            "perfil": "Admin e Supervisão",
            "descricao": (
                "Distribui autos entre analisadores e conferidores, respeitando prioridades, "
                "quantidades, limites e agrupamentos por devedor."
            ),
            "passos": [
                "Carregue a equipe e confira os quantitativos atuais.",
                "Defina quanto cada técnico deverá receber.",
                "Revise o resumo e confirme a distribuição.",
                "Acompanhe o progresso e consulte o arquivo de controle gerado.",
            ],
            "resultados": ["Distribuição controlada", "Registro por técnico", "Log em XLSX"],
        },
        {
            "categoria": "SIOR — Arquivos",
            "titulo": "Download de Relatórios",
            "icone": ft.Icons.DOWNLOAD_OUTLINED,
            "cor": ft.Colors.CYAN_800,
            "perfil": "Todos os perfis",
            "descricao": (
                "Baixa relatórios financeiros e/ou resumidos dos AITs informados e registra "
                "o andamento de cada tentativa."
            ),
            "passos": [
                "Cole os AITs, preferencialmente um por linha.",
                "Selecione os tipos de relatório.",
                "Inicie o processo e aguarde a conclusão dos downloads.",
                "Consulte os logs para identificar sucessos ou falhas.",
            ],
            "resultados": ["Relatórios baixados", "Controle de falhas", "Arquivos na pasta definida"],
        },
        {
            "categoria": "SIOR — Arquivos",
            "titulo": "Download de Editais",
            "icone": ft.Icons.FILE_DOWNLOAD_OUTLINED,
            "cor": ft.Colors.CYAN_800,
            "perfil": "Todos os perfis",
            "descricao": (
                "Localiza editais NA, NP ou publicações no DOU e executa o download pelo fluxo "
                "de navegação necessário no SIOR."
            ),
            "passos": [
                "Informe a relação de editais.",
                "Selecione NA, NP e/ou DOU.",
                "Inicie a automação e acompanhe o progresso.",
                "Revise os arquivos baixados e o relatório de execução.",
            ],
            "resultados": ["Edital completo", "Publicação no DOU", "Log de download"],
        },
        {
            "categoria": "SAPIENS — Consultas",
            "titulo": "Consulta de Créditos",
            "icone": ft.Icons.MONETIZATION_ON_OUTLINED,
            "cor": ft.Colors.GREEN_700,
            "perfil": "Todos os perfis",
            "descricao": (
                "Consulta créditos no Super Sapiens a partir do CPF ou CNPJ do devedor e "
                "organiza os resultados para conferência e exportação."
            ),
            "passos": [
                "Informe o CPF ou CNPJ.",
                "Certifique-se de que as credenciais do Sapiens estão atualizadas.",
                "Execute a consulta e confira os créditos localizados.",
                "Exporte os dados para XLSX quando necessário.",
            ],
            "resultados": ["Créditos do devedor", "Tabela consultável", "Arquivo XLSX"],
        },
        {
            "categoria": "SAPIENS — Relatórios",
            "titulo": "Relatórios de Tarefas",
            "icone": ft.Icons.ASSIGNMENT_OUTLINED,
            "cor": ft.Colors.DEEP_PURPLE_700,
            "perfil": "Admin e Supervisão",
            "descricao": (
                "Solicita e baixa relatórios de tarefas do Sapiens para acompanhamento de "
                "estoque, produção, situação e distribuição por unidade ou setor."
            ),
            "passos": [
                "Selecione os parâmetros disponíveis na tela.",
                "Solicite a geração do relatório.",
                "Acompanhe o processamento e faça o download.",
                "Use os filtros ou etapas adicionais de varredura quando disponíveis.",
            ],
            "resultados": ["Relatório de tarefas", "Dados por setor", "Base para análise"],
        },
        {
            "categoria": "SAPIENS — Relatórios",
            "titulo": "Extintos por Pagamento e Créditos Suspensos",
            "icone": ft.Icons.ASSESSMENT_OUTLINED,
            "cor": ft.Colors.DEEP_PURPLE_700,
            "perfil": "Administrador",
            "descricao": (
                "Executa relatórios administrativos específicos, incluindo extinções por "
                "pagamento e créditos suspensos por parcelamento."
            ),
            "passos": [
                "Acesse o relatório administrativo desejado.",
                "Defina os parâmetros da consulta.",
                "Execute a extração e acompanhe o progresso.",
                "Revise o XLSX final e os registros de erro.",
            ],
            "resultados": ["Relatório especializado", "Controle de ocorrências", "Planilha de saída"],
        },
        {
            "categoria": "SAPIENS — Arquivos",
            "titulo": "Download de Processo por NUP",
            "icone": ft.Icons.DOWNLOAD_FOR_OFFLINE_OUTLINED,
            "cor": ft.Colors.BLUE_GREY_700,
            "perfil": "Todos os perfis autorizados",
            "descricao": (
                "Solicita a íntegra do processo administrativo pelo NUP, aguarda a geração e "
                "baixa o PDF disponibilizado pelo Sapiens."
            ),
            "passos": [
                "Informe os NUPs no formato indicado.",
                "Inicie a busca dos processos e das juntadas.",
                "Aguarde a preparação dos arquivos.",
                "Revise os PDFs baixados e os logs de processamento.",
            ],
            "resultados": ["Processo integral em PDF", "Controle por NUP", "Log de disponibilidade"],
        },
        {
            "categoria": "Admin — Cadastro SAPIENS",
            "titulo": "Cadastramento Sapiens — Dívida",
            "icone": ft.Icons.APP_REGISTRATION_OUTLINED,
            "cor": ft.Colors.ORANGE_800,
            "perfil": "Administrador",
            "descricao": (
                "Lê a planilha padronizada, valida os campos e cadastra os créditos de dívida "
                "no Sapiens, registrando sucessos e inconsistências."
            ),
            "passos": [
                "Selecione a planilha no padrão do módulo.",
                "Revise as validações apresentadas.",
                "Inicie o cadastro e acompanhe a previsão de conclusão.",
                "Consulte as abas de sucesso e erro no XLSX final.",
            ],
            "resultados": ["Crédito cadastrado", "CreditoID", "Planilha de sucesso e erro"],
        },
        {
            "categoria": "Admin — Cadastro SAPIENS",
            "titulo": "Varredura de Cadastro — Administrativo",
            "icone": ft.Icons.MANAGE_SEARCH_OUTLINED,
            "cor": ft.Colors.ORANGE_800,
            "perfil": "Administrador",
            "descricao": (
                "Consulta os processos administrativos cadastrados e consolida dados de capa, "
                "interessados, unidade, assunto, documentos e juntadas."
            ),
            "passos": [
                "Informe ou receba os NUPs provenientes do cadastro.",
                "Execute a varredura administrativa.",
                "Acompanhe a quantidade processada e os eventuais bloqueios.",
                "Revise a planilha consolidada gerada ao final.",
            ],
            "resultados": ["Dados administrativos", "Interessados e polos", "Planilha consolidada"],
        },
        {
            "categoria": "Admin — Cadastro SAPIENS",
            "titulo": "Lançamento de Tarefas — Dívida",
            "icone": ft.Icons.TASK_ALT_OUTLINED,
            "cor": ft.Colors.ORANGE_800,
            "perfil": "Administrador",
            "descricao": (
                "Cria tarefas nos créditos cadastrados, aplicando as regras de dia da semana, "
                "palavra-chave e demais validações operacionais do módulo."
            ),
            "passos": [
                "Revise os créditos elegíveis e os CreditoIDs retornados.",
                "Informe a palavra-chave quando exigida.",
                "Confirme as regras do dia de execução.",
                "Execute e acompanhe os resultados individualmente.",
            ],
            "resultados": ["Tarefas lançadas", "Auditoria por crédito", "Registro de falhas"],
        },
        {
            "categoria": "Admin — Cadastro SAPIENS",
            "titulo": "Redistribuição de Créditos",
            "icone": ft.Icons.SWAP_HORIZ_OUTLINED,
            "cor": ft.Colors.ORANGE_800,
            "perfil": "Administrador",
            "descricao": (
                "Realiza uma varredura prévia dos processos por usuário, apresenta os totais e "
                "permite escolher quais grupos serão redistribuídos."
            ),
            "passos": [
                "Execute primeiro a varredura.",
                "Confira a quantidade de processos por usuário.",
                "Selecione somente os usuários que deverão ser enviados.",
                "Confirme a operação sensível e acompanhe cada requisição.",
            ],
            "resultados": ["Totais por usuário", "Redistribuição selecionada", "Auditoria da execução"],
        },
        {
            "categoria": "Admin — Integração",
            "titulo": "Cadastramento Integrado",
            "icone": ft.Icons.ACCOUNT_TREE_OUTLINED,
            "cor": ft.Colors.PURPLE_700,
            "perfil": "Administrador",
            "descricao": (
                "Orquestra o fluxo completo entre SIOR e Sapiens: varredura, classificação, "
                "cadastro da dívida, varredura administrativa e lançamento de tarefas."
            ),
            "passos": [
                "Execute a Varredura — Cadastro Dívida no SIOR.",
                "Aguarde a classificação pelas regras do dicionário e da base de editais.",
                "O sistema relê a aba Apto Cadastro Sapiens Div e cadastra os créditos.",
                "Os NUPs bem-sucedidos alimentam a varredura administrativa.",
                "Os CreditoIDs válidos alimentam o lançamento de tarefas.",
            ],
            "resultados": ["Fluxo ponta a ponta", "Três abas de classificação", "Auditoria integrada"],
        },
        {
            "categoria": "Admin — Integração",
            "titulo": "Editais Ativos",
            "icone": ft.Icons.EDIT_CALENDAR_OUTLINED,
            "cor": ft.Colors.PURPLE_700,
            "perfil": "Administrador",
            "descricao": (
                "Mantém o cadastro dos editais NA e NP e suas datas de referência, utilizado "
                "na validação dos registros durante o fluxo integrado."
            ),
            "passos": [
                "Pesquise ou filtre os editais existentes.",
                "Cadastre, altere ou desative registros pelo CRUD.",
                "Revise publicação, vencimento, tipo e orientação.",
                "Use a paginação para navegar sem carregar uma tabela excessiva.",
            ],
            "resultados": ["Base de editais", "Datas de referência", "CRUD paginado"],
        },
        {
            "categoria": "Admin — Integração",
            "titulo": "Banco de NUPs Cadastrados",
            "icone": ft.Icons.STORAGE_OUTLINED,
            "cor": ft.Colors.PURPLE_700,
            "perfil": "Administrador",
            "descricao": (
                "Armazena os NUPs cadastrados com sucesso e impede que o fluxo integrado tente "
                "cadastrar novamente um processo já tratado."
            ),
            "passos": [
                "Consulte a quantidade registrada no banco.",
                "Importe a base histórica quando necessário.",
                "Faça backup antes de uma limpeza administrativa.",
                "Use a exclusão integral somente em operações controladas.",
            ],
            "resultados": ["Prevenção de duplicidade", "Base histórica", "Operação SQLite"],
        },
        {
            "categoria": "Admin — Integração",
            "titulo": "Base de Apoio AUTO → Editais",
            "icone": ft.Icons.TABLE_VIEW_OUTLINED,
            "cor": ft.Colors.PURPLE_700,
            "perfil": "Administrador",
            "descricao": (
                "Importa a relação AUTO, EDITAL NA e EDITAL NP. Essa associação define quais "
                "editais devem ser usados na comparação das datas do registro."
            ),
            "passos": [
                "Prepare a planilha com AUTO, EDITAL NA e EDITAL NP.",
                "Faça o upload pela tela de importação.",
                "O sistema insere ou atualiza os registros por AUTO.",
                "Autos ausentes nessa base não são reprovados somente por falta de edital.",
            ],
            "resultados": ["Vínculo por AUTO", "Validação de datas", "Importação em lote"],
        },
        {
            "categoria": "Admin — SIOR",
            "titulo": "Varredura — Cadastro Dívida",
            "icone": ft.Icons.FACT_CHECK_OUTLINED,
            "cor": ft.Colors.RED_700,
            "perfil": "Administrador",
            "descricao": (
                "Extrai e trata os dados do SIOR necessários ao cadastro da dívida, gerando a "
                "base que alimenta as etapas de análise e cadastramento."
            ),
            "passos": [
                "Inicie a autenticação e a extração dos registros.",
                "Acompanhe a varredura e a previsão de término.",
                "Revise os arquivos intermediários e tratados.",
                "Use a saída no cadastro manual ou no fluxo integrado.",
            ],
            "resultados": ["dados_cadastro_SD", "Dados tratados", "Base para cadastro"],
        },
        {
            "categoria": "Admin — SIOR",
            "titulo": "Suspensão, Reativação e Extinção da Cobrança",
            "icone": ft.Icons.SETTINGS_BACKUP_RESTORE_OUTLINED,
            "cor": ft.Colors.RED_700,
            "perfil": "Administrador",
            "descricao": (
                "Executa alterações controladas na situação de cobrança a partir de planilhas "
                "padronizadas, com confirmação, acompanhamento e logs detalhados."
            ),
            "passos": [
                "Selecione a operação administrativa adequada.",
                "Carregue a planilha no modelo exigido.",
                "Revise motivos, descrições e quantidade de registros.",
                "Confirme a execução e acompanhe os lotes.",
            ],
            "resultados": ["Situação atualizada", "Sucessos e erros", "Log por registro"],
        },
        {
            "categoria": "Admin — SIOR",
            "titulo": "Registro de Pagamento",
            "icone": ft.Icons.PAYMENT_OUTLINED,
            "cor": ft.Colors.RED_700,
            "perfil": "Administrador",
            "descricao": (
                "Registra pagamentos no SIOR de forma controlada, utilizando dados previamente "
                "validados e produzindo evidências da operação."
            ),
            "passos": [
                "Carregue a planilha de entrada.",
                "Revise os autos e valores informados.",
                "Confirme a execução.",
                "Analise os resultados e os erros retornados.",
            ],
            "resultados": ["Pagamento registrado", "Controle individual", "Arquivo de auditoria"],
        },
        {
            "categoria": "Admin — SIOR",
            "titulo": "Encaminhamento SIOR",
            "icone": ft.Icons.FORWARD_TO_INBOX_OUTLINED,
            "cor": ft.Colors.RED_700,
            "perfil": "Administrador",
            "descricao": (
                "Reúne varredura, encaminhamento por devedor e encaminhamento por AIT, permitindo "
                "direcionar registros às equipes definidas."
            ),
            "passos": [
                "Use a varredura para preparar ou validar a base.",
                "Escolha o encaminhamento por devedor ou por AIT.",
                "Revise as equipes e os limites definidos.",
                "Execute e acompanhe o resultado de cada tentativa.",
            ],
            "resultados": ["Encaminhamento por equipe", "Controle por AIT/devedor", "Log em XLSX"],
        },
        {
            "categoria": "Admin — SIOR",
            "titulo": "Distribuição de Devedores",
            "icone": ft.Icons.GROUPS_OUTLINED,
            "cor": ft.Colors.RED_700,
            "perfil": "Administrador",
            "descricao": (
                "Distribui uma quantidade definida de devedores entre equipes, respeitando os "
                "limites informados e registrando cada tentativa."
            ),
            "passos": [
                "Carregue a planilha com Devedor, quantidade e equipe.",
                "Selecione as equipes participantes.",
                "Revise o total que será distribuído.",
                "Confirme a execução e acompanhe os logs.",
            ],
            "resultados": ["Devedores distribuídos", "Controle por equipe", "Histórico detalhado"],
        },
        {
            "categoria": "Admin — SIOR",
            "titulo": "Análise de Recuperação de Créditos PFE",
            "icone": ft.Icons.INSIGHTS_OUTLINED,
            "cor": ft.Colors.RED_700,
            "perfil": "Administrador",
            "descricao": (
                "Analisa a disponibilidade de créditos conforme o piso selecionado e produz "
                "bases para avaliação quantitativa e financeira."
            ),
            "passos": [
                "Selecione o piso de análise.",
                "Execute a consulta e acompanhe a extração.",
                "Revise os quantitativos e valores retornados.",
                "Exporte as bases em CSV ou XLSX.",
            ],
            "resultados": ["Quantitativos por piso", "Valores recuperáveis", "Arquivos analíticos"],
        },
        {
            "categoria": "SIOR — Acesso",
            "titulo": "Login Manual SIOR",
            "icone": ft.Icons.LOGIN,
            "cor": ft.Colors.BLUE_GREY_700,
            "perfil": "Todos os perfis",
            "descricao": (
                "Permite atualizar manualmente os cookies da sessão do SIOR quando o login "
                "automático não for confirmado ou quando a sessão estiver expirada."
            ),
            "passos": [
                "Acesse o SIOR pelo navegador e realize o login normalmente pelo Gov.br.",
                "Abra as ferramentas do desenvolvedor e localize os cookies do domínio do SIOR.",
                "Informe ASP.NET_SessionId, o expiry e o value de .SIOR_AUTH_prod_v2.",
                "Salve os cookies e execute novamente o módulo que dependia da autenticação.",
            ],
            "resultados": [
                "cookies.json atualizado",
                "Sessão SIOR restaurada",
                "Acesso às automações SIOR",
            ],
        },
        {
            "categoria": "CADIN",
            "titulo": "Consulta CADIN",
            "icone": ft.Icons.FACT_CHECK_OUTLINED,
            "cor": ft.Colors.BROWN_700,
            "perfil": "Perfis autorizados",
            "descricao": (
                "Consulta registros no CADIN a partir do CPF ou CNPJ, utilizando o token JWT "
                "obtido após a autenticação no portal."
            ),
            "passos": [
                "Realize o login no portal do CADIN e obtenha o token JWT.",
                "Informe o CPF ou CNPJ do devedor.",
                "Execute a consulta e confira os registros retornados.",
                "Exporte o resultado para XLSX quando necessário.",
            ],
            "resultados": ["Registros CADIN", "Consulta por devedor", "Arquivo XLSX"],
        },
    ]

    # Rotas reais do app utilizadas pelos botões de abertura.
    rotas_por_titulo = {
        "Início, Favoritos e Histórico": "Inicio",
        "Consulta de Auto de Infração": "SIOR_Consulta",
        "Consulta por Proprietário e Placa": "SIOR_Proprietario",
        "Consulta de Cobrança e Devedor": "SIOR_Consulta_Cobranca",
        "Acompanhamento Painel Supervisor": "SIOR_Consulta_Painel_Super",
        "Distribuição de Processos": "SIOR_Distribuicao_Processos",
        "Download de Relatórios": "SIOR_Download",
        "Download de Editais": "SIOR_Download_Editais",
        "Login Manual SIOR": "Login Manual SIOR",
        "Consulta de Créditos": "Sapiens_Consulta",
        "Relatórios de Tarefas": "ADMIN_Sapiens_Tarefas",
        "Extintos por Pagamento e Créditos Suspensos": "ADMIN_Sapiens_Extintos_Pagamento",
        "Download de Processo por NUP": "ADMIN_Sapiens_Download_Processo_NUP",
        "Cadastramento Sapiens — Dívida": "ADMIN_Sapiens_Divida_Cadastro",
        "Varredura de Cadastro — Administrativo": "ADMIN_Sapiens_Divida_Varredura",
        "Lançamento de Tarefas — Dívida": "ADMIN_Sapiens_Divida_Lancamento",
        "Redistribuição de Créditos": "ADMIN_Sapiens_Divida_Redistribuicao",
        "Cadastramento Integrado": "ADMIN_Sapiens_Cadastramento_Integrado",
        "Editais Ativos": "ADMIN_Sapiens_Integracao_Editais",
        "Banco de NUPs Cadastrados": "ADMIN_Sapiens_Integracao_Nups",
        "Base de Apoio AUTO → Editais": "ADMIN_Sapiens_Integracao_Base_Auto",
        "Varredura — Cadastro Dívida": "ADMIN_Varredura_SIOR",
        "Suspensão, Reativação e Extinção da Cobrança": "ADMIN_SIOR_Suspensao",
        "Registro de Pagamento": "ADMIN_SIOR_Registro_Pagamento",
        "Encaminhamento SIOR": "ADMIN_SIOR_Varredura_Encaminhamento",
        "Distribuição de Devedores": "ADMIN_SIOR_Distribuicao_Devedores",
        "Análise de Recuperação de Créditos PFE": "ADMIN_SIOR_Recuperacao_PFE",
        "Consulta CADIN": "CADIN_Consulta",
    }

    for modulo in modulos:
        modulo["destino"] = rotas_por_titulo.get(modulo["titulo"])

    categorias = ["Todos"] + sorted({item["categoria"] for item in modulos})

    # ==============================================================
    # Helpers visuais
    # ==============================================================
    def normalizar_texto(valor: Any) -> str:
        texto = str(valor or "").strip().lower()
        texto = unicodedata.normalize("NFKD", texto)
        return "".join(c for c in texto if not unicodedata.combining(c))

    def etiqueta(texto: str, cor: str, icone=None):
        controles = []
        if icone is not None:
            controles.append(ft.Icon(icone, size=14, color=cor))
        controles.append(
            ft.Text(
                texto,
                size=10,
                weight="bold",
                color=cor,
                no_wrap=True,
            )
        )
        return ft.Container(
            content=ft.Row(controles, spacing=5, tight=True),
            padding=ft.padding.symmetric(horizontal=9, vertical=5),
            border_radius=20,
            bgcolor=ft.Colors.with_opacity(0.09, cor),
            border=ft.border.all(1, ft.Colors.with_opacity(0.25, cor)),
        )

    def linha_bullet(texto: str, cor: str, icone=ft.Icons.CHECK_CIRCLE_OUTLINE):
        return ft.Row(
            [
                ft.Icon(icone, size=16, color=cor),
                ft.Text(
                    texto,
                    size=texto_auxiliar_size,
                    color=ft.Colors.GREY_700,
                    expand=True,
                ),
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )

    def card_indicador(icone, valor: str, rotulo: str, cor: str):
        return ft.Container(
            col={"xs": 12, "sm": 6, "md": 3},
            padding=16,
            border_radius=14,
            bgcolor=ft.Colors.with_opacity(0.045, ft.Colors.ON_SURFACE),
            border=ft.border.all(1, ft.Colors.with_opacity(0.12, ft.Colors.ON_SURFACE)),
            content=ft.Row(
                [
                    ft.Container(
                        width=44,
                        height=44,
                        border_radius=12,
                        bgcolor=ft.Colors.with_opacity(0.10, cor),
                        alignment=ft.alignment.center,
                        content=ft.Icon(icone, color=cor, size=24),
                    ),
                    ft.Column(
                        [
                            ft.Text(valor, size=19, weight="bold"),
                            ft.Text(
                                rotulo,
                                size=texto_auxiliar_size,
                                color=ft.Colors.GREY_600,
                            ),
                        ],
                        spacing=1,
                        tight=True,
                        expand=True,
                    ),
                ],
                spacing=12,
            ),
        )

    def modulo_permitido(modulo: dict[str, Any]) -> bool:
        destino = str(modulo.get("destino") or "").strip()
        if not destino:
            return False
        if callable(pode_acessar):
            try:
                return bool(pode_acessar(destino))
            except Exception:
                return False
        return True

    def abrir_modulo(modulo: dict[str, Any]):
        destino = str(modulo.get("destino") or "").strip()

        def executar(e=None):
            if not destino:
                return

            if not modulo_permitido(modulo):
                if page is not None:
                    page.snack_bar = ft.SnackBar(
                        ft.Text("🔒 Seu perfil não possui acesso a este módulo."),
                        bgcolor=ft.Colors.RED_400,
                    )
                    page.snack_bar.open = True
                    page.update()
                return

            if callable(navegar):
                navegar(destino)
                return

            if page is not None:
                page.snack_bar = ft.SnackBar(
                    ft.Text("A navegação da Central de Ajuda não foi vinculada ao app.py."),
                    bgcolor=ft.Colors.AMBER_700,
                )
                page.snack_bar.open = True
                page.update()

        return executar

    def botao_abrir_modulo(modulo: dict[str, Any], compacto: bool = False):
        permitido = modulo_permitido(modulo)
        destino_existe = bool(str(modulo.get("destino") or "").strip())
        habilitado = destino_existe and permitido

        if compacto:
            return ft.IconButton(
                icon=ft.Icons.OPEN_IN_NEW,
                tooltip=(
                    "Abrir módulo"
                    if habilitado
                    else "Módulo indisponível para o perfil atual"
                ),
                icon_color=modulo["cor"] if habilitado else ft.Colors.GREY_500,
                disabled=not habilitado,
                on_click=abrir_modulo(modulo),
            )

        return ft.ElevatedButton(
            "Abrir módulo" if habilitado else "Acesso restrito",
            icon=ft.Icons.OPEN_IN_NEW if habilitado else ft.Icons.LOCK_OUTLINE,
            disabled=not habilitado,
            on_click=abrir_modulo(modulo),
        )

    def card_modulo(modulo: dict[str, Any]):
        cor = modulo["cor"]
        detalhes = ft.Column(
            [
                ft.Divider(height=1, color=ft.Colors.with_opacity(0.12, ft.Colors.ON_SURFACE)),
                ft.Text(
                    "Como utilizar",
                    size=texto_size,
                    weight="bold",
                    color=cor,
                ),
                *[linha_bullet(item, cor) for item in modulo["passos"]],
                ft.Container(height=2),
                ft.Text(
                    "Principais resultados",
                    size=texto_size,
                    weight="bold",
                    color=cor,
                ),
                ft.Row(
                    [etiqueta(item, cor, ft.Icons.CHECK_OUTLINED) for item in modulo["resultados"]],
                    spacing=7,
                    run_spacing=7,
                    wrap=True,
                ),
                ft.Container(height=2),
                ft.Row(
                    [botao_abrir_modulo(modulo)],
                    alignment=ft.MainAxisAlignment.END,
                ),
            ],
            spacing=9,
        )

        tile = ft.ExpansionTile(
            leading=ft.Container(
                width=42,
                height=42,
                border_radius=12,
                bgcolor=ft.Colors.with_opacity(0.10, cor),
                alignment=ft.alignment.center,
                content=ft.Icon(modulo["icone"], color=cor, size=23),
            ),
            title=ft.Text(
                modulo["titulo"],
                size=texto_size + 1,
                weight="bold",
            ),
            subtitle=ft.Text(
                modulo["descricao"],
                size=texto_auxiliar_size,
                color=ft.Colors.GREY_600,
                max_lines=2,
                overflow=ft.TextOverflow.ELLIPSIS,
            ),
            trailing=botao_abrir_modulo(modulo, compacto=True),
            controls=[
                ft.Container(
                    padding=ft.padding.only(left=16, right=16, bottom=16),
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    etiqueta(
                                        modulo["categoria"],
                                        cor,
                                        ft.Icons.FOLDER_OUTLINED,
                                    ),
                                    etiqueta(
                                        modulo["perfil"],
                                        ft.Colors.BLUE_GREY_700,
                                        ft.Icons.LOCK_PERSON_OUTLINED,
                                    ),
                                ],
                                spacing=7,
                                run_spacing=7,
                                wrap=True,
                            ),
                            detalhes,
                        ],
                        spacing=12,
                    ),
                )
            ],
        )

        return ft.Container(
            key=f"modulo::{modulo['categoria']}::{modulo['titulo']}",
            border_radius=14,
            bgcolor=ft.Colors.with_opacity(0.025, ft.Colors.ON_SURFACE),
            border=ft.border.all(1, ft.Colors.with_opacity(0.12, ft.Colors.ON_SURFACE)),
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            content=tile,
        )

    # ==============================================================
    # Pesquisa e filtragem
    # ==============================================================
    lista_modulos = ft.Column(spacing=10)
    texto_resultado = ft.Text(
        "",
        size=texto_auxiliar_size,
        color=ft.Colors.GREY_600,
    )

    campo_busca = ft.TextField(
        label="Pesquisar módulo, funcionalidade ou resultado",
        hint_text="Ex.: distribuição, edital, NUP, relatório...",
        prefix_icon=ft.Icons.SEARCH,
        border_radius=12,
        dense=True,
        expand=True,
    )

    filtro_categoria = ft.Dropdown(
        label="Categoria",
        value="Todos",
        options=[ft.dropdown.Option(categoria) for categoria in categorias],
        border_radius=12,
        dense=True,
        width=290,
    )

    def aplicar_filtros(e=None):
        termo = normalizar_texto(campo_busca.value)
        categoria = filtro_categoria.value or "Todos"

        encontrados = []
        for modulo in modulos:
            if categoria != "Todos" and modulo["categoria"] != categoria:
                continue

            conteudo_pesquisa = " ".join(
                [
                    modulo["categoria"],
                    modulo["titulo"],
                    modulo["perfil"],
                    modulo["descricao"],
                    *modulo["passos"],
                    *modulo["resultados"],
                ]
            )
            if termo and termo not in normalizar_texto(conteudo_pesquisa):
                continue
            encontrados.append(modulo)

        if encontrados:
            lista_modulos.controls = [card_modulo(modulo) for modulo in encontrados]
        else:
            lista_modulos.controls = [
                ft.Container(
                    padding=28,
                    alignment=ft.alignment.center,
                    border_radius=14,
                    bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.ON_SURFACE),
                    border=ft.border.all(
                        1,
                        ft.Colors.with_opacity(0.12, ft.Colors.ON_SURFACE),
                    ),
                    content=ft.Column(
                        [
                            ft.Icon(
                                ft.Icons.SEARCH_OFF_OUTLINED,
                                size=38,
                                color=ft.Colors.GREY_500,
                            ),
                            ft.Text(
                                "Nenhum módulo encontrado",
                                size=texto_size + 1,
                                weight="bold",
                            ),
                            ft.Text(
                                "Altere o texto pesquisado ou selecione outra categoria.",
                                size=texto_auxiliar_size,
                                color=ft.Colors.GREY_600,
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ],
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=7,
                    ),
                )
            ]

        total = len(encontrados)
        texto_resultado.value = (
            f"{total} módulo encontrado" if total == 1 else f"{total} módulos encontrados"
        )

        if e is not None and getattr(e.control, "page", None) is not None:
            e.control.page.update()

    def limpar_filtros(e):
        campo_busca.value = ""
        filtro_categoria.value = "Todos"
        aplicar_filtros(e)

    campo_busca.on_change = aplicar_filtros
    filtro_categoria.on_change = aplicar_filtros

    # Preenche a listagem antes de retornar o controle.
    aplicar_filtros()

    # ==============================================================
    # Blocos auxiliares
    # ==============================================================
    requisitos = ft.Container(
        padding=18,
        border_radius=14,
        bgcolor=ft.Colors.with_opacity(0.055, ft.Colors.AMBER),
        border=ft.border.all(1, ft.Colors.AMBER_300),
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Icon(
                            ft.Icons.SETTINGS_SUGGEST_OUTLINED,
                            color=ft.Colors.AMBER_900,
                        ),
                        ft.Text(
                            "Boas práticas antes de executar",
                            size=texto_size + 1,
                            weight="bold",
                            color=ft.Colors.AMBER_900,
                        ),
                    ],
                    spacing=9,
                ),
                linha_bullet(
                    "Mantenha o Google Chrome atualizado e evite interações manuais durante as automações.",
                    ft.Colors.AMBER_900,
                    ft.Icons.CHECK_OUTLINED,
                ),
                linha_bullet(
                    "Confirme os formatos de AIT, CPF, CNPJ, NUP, datas e planilhas antes de iniciar.",
                    ft.Colors.AMBER_900,
                    ft.Icons.CHECK_OUTLINED,
                ),
                linha_bullet(
                    "Verifique as credenciais e a disponibilidade do SIOR, Sapiens ou CADIN.",
                    ft.Colors.AMBER_900,
                    ft.Icons.CHECK_OUTLINED,
                ),
                linha_bullet(
                    "Em operações sensíveis, revise o resumo e os limites antes de confirmar.",
                    ft.Colors.AMBER_900,
                    ft.Icons.CHECK_OUTLINED,
                ),
            ],
            spacing=8,
        ),
    )

    suporte = ft.Container(
        padding=18,
        border_radius=14,
        bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.RED),
        border=ft.border.all(1, ft.Colors.RED_200),
        content=ft.Column(
            [
                ft.Row(
                    [
                        ft.Icon(
                            ft.Icons.SUPPORT_AGENT_OUTLINED,
                            color=ft.Colors.RED_700,
                        ),
                        ft.Text(
                            "Em caso de falha",
                            size=texto_size + 1,
                            weight="bold",
                            color=ft.Colors.RED_700,
                        ),
                    ],
                    spacing=9,
                ),
                ft.Text(
                    "Consulte primeiro o log exibido na própria tela e o arquivo XLSX gerado. "
                    "Registre o módulo utilizado, o horário, a mensagem de erro e o identificador "
                    "do registro afetado. Essas informações tornam o diagnóstico mais rápido e seguro.",
                    size=texto_auxiliar_size,
                    color=ft.Colors.GREY_700,
                ),
            ],
            spacing=8,
        ),
    )

    # ==============================================================
    # Tela final
    # ==============================================================
    cabecalho = ft.Container(
        padding=ft.padding.symmetric(horizontal=24, vertical=22),
        border_radius=18,
        bgcolor=ft.Colors.INDIGO_700,
        content=ft.ResponsiveRow(
            [
                ft.Container(
                    col={"xs": 12, "md": 9},
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Icon(
                                        ft.Icons.AUTO_AWESOME_OUTLINED,
                                        color=ft.Colors.WHITE,
                                        size=28,
                                    ),
                                    ft.Text(
                                        "Central de Ajuda e Módulos",
                                        size=titulo_size,
                                        weight="bold",
                                        color=ft.Colors.WHITE,
                                    ),
                                ],
                                spacing=10,
                            ),
                            ft.Text(
                                "Conheça as funcionalidades do projeto, os perfis de acesso, "
                                "o fluxo básico de cada automação e os resultados produzidos.",
                                size=texto_size,
                                color=ft.Colors.with_opacity(0.88, ft.Colors.WHITE),
                            ),
                        ],
                        spacing=8,
                    ),
                ),
                ft.Container(
                    col={"xs": 12, "md": 3},
                    alignment=ft.alignment.center_right,
                    content=ft.Container(
                        padding=ft.padding.symmetric(horizontal=14, vertical=9),
                        border_radius=22,
                        bgcolor=ft.Colors.with_opacity(0.13, ft.Colors.WHITE),
                        border=ft.border.all(
                            1,
                            ft.Colors.with_opacity(0.30, ft.Colors.WHITE),
                        ),
                        content=ft.Row(
                            [
                                ft.Icon(
                                    ft.Icons.VERIFIED_USER_OUTLINED,
                                    color=ft.Colors.WHITE,
                                    size=18,
                                ),
                                ft.Text(
                                    "Acesso por perfil",
                                    size=texto_auxiliar_size,
                                    weight="bold",
                                    color=ft.Colors.WHITE,
                                ),
                            ],
                            spacing=7,
                            tight=True,
                        ),
                    ),
                ),
            ],
            spacing=16,
            run_spacing=14,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    )

    barra_pesquisa = ft.Container(
        padding=16,
        border_radius=14,
        bgcolor=ft.Colors.with_opacity(0.035, ft.Colors.ON_SURFACE),
        border=ft.border.all(1, ft.Colors.with_opacity(0.12, ft.Colors.ON_SURFACE)),
        content=ft.Column(
            [
                ft.ResponsiveRow(
                    [
                        ft.Container(
                            col={"xs": 12, "md": 7},
                            content=campo_busca,
                        ),
                        ft.Container(
                            col={"xs": 12, "sm": 8, "md": 3},
                            content=filtro_categoria,
                        ),
                        ft.Container(
                            col={"xs": 12, "sm": 4, "md": 2},
                            alignment=ft.alignment.center,
                            content=ft.OutlinedButton(
                                "Limpar",
                                icon=ft.Icons.FILTER_ALT_OFF_OUTLINED,
                                on_click=limpar_filtros,
                            ),
                        ),
                    ],
                    spacing=12,
                    run_spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                texto_resultado,
            ],
            spacing=8,
        ),
    )

    return ft.Column(
        [
            ft.Row(
                [
                    ft.Icon(
                        ft.Icons.INFO_OUTLINE,
                        size=14,
                        color=ft.Colors.GREY_600,
                    ),
                    ft.Text(
                        "Ajuda  ›  Sobre",
                        size=10,
                        weight="bold",
                        color=ft.Colors.GREY_600,
                    ),
                ],
                spacing=5,
            ),
            cabecalho,
            ft.ResponsiveRow(
                [
                    card_indicador(
                        ft.Icons.APPS_OUTLINED,
                        str(len(modulos)),
                        "módulos documentados",
                        ft.Colors.INDIGO_700,
                    ),
                    card_indicador(
                        ft.Icons.HUB_OUTLINED,
                        "3",
                        "sistemas integrados",
                        ft.Colors.BLUE_700,
                    ),
                    card_indicador(
                        ft.Icons.ADMIN_PANEL_SETTINGS_OUTLINED,
                        "3",
                        "níveis de acesso",
                        ft.Colors.ORANGE_800,
                    ),
                    card_indicador(
                        ft.Icons.HISTORY_TOGGLE_OFF_OUTLINED,
                        "Logs",
                        "acompanhamento e auditoria",
                        ft.Colors.GREEN_700,
                    ),
                ],
                spacing=12,
                run_spacing=12,
            ),
            ft.Container(
                padding=16,
                border_radius=14,
                bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.BLUE),
                border=ft.border.all(1, ft.Colors.BLUE_200),
                content=ft.Row(
                    [
                        ft.Icon(
                            ft.Icons.INFO_OUTLINE,
                            color=ft.Colors.BLUE_700,
                        ),
                        ft.Text(
                            "Os módulos exibidos nesta central representam o projeto como um todo. "
                            "A disponibilidade no menu depende do perfil autenticado e das permissões concedidas.",
                            size=texto_auxiliar_size,
                            color=ft.Colors.GREY_700,
                            expand=True,
                        ),
                    ],
                    spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.START,
                ),
            ),
            ft.Row(
                [
                    ft.Icon(
                        ft.Icons.VIEW_MODULE_OUTLINED,
                        color=ft.Colors.INDIGO_700,
                    ),
                    ft.Text(
                        "Explore os módulos",
                        size=titulo_size - 3,
                        weight="bold",
                    ),
                ],
                spacing=9,
            ),
            barra_pesquisa,
            lista_modulos,
            ft.ResponsiveRow(
                [
                    ft.Container(col={"xs": 12, "lg": 7}, content=requisitos),
                    ft.Container(col={"xs": 12, "lg": 5}, content=suporte),
                ],
                spacing=12,
                run_spacing=12,
            ),
            ft.Container(
                padding=ft.padding.only(top=8, bottom=4),
                alignment=ft.alignment.center,
                content=ft.Text(
                    "RPA • Automação, integração e apoio à gestão de créditos",
                    size=10,
                    color=ft.Colors.GREY_500,
                    text_align=ft.TextAlign.CENTER,
                ),
            ),
        ],
        spacing=16,
        scroll=ft.ScrollMode.AUTO,
        expand=True,
    )
