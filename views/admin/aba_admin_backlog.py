"""Backlog técnico e guia de continuidade do projeto.

Tela exclusiva do perfil ADMIN. A documentação é orientada por dados para
facilitar a manutenção: acrescente um novo dicionário em ``topicos`` para
publicar uma nova orientação sem reconstruir a interface.
"""

from __future__ import annotations

import unicodedata
from typing import Any


def aba_admin_backlog(
    ft,
    HEADING_FONT_SIZE,
    DEFAULT_FONT_SIZE,
    page=None,
):
    titulo_size = max(int(HEADING_FONT_SIZE or 22), 22)
    texto_size = max(int(DEFAULT_FONT_SIZE or 12), 12)
    texto_auxiliar_size = max(texto_size - 1, 11)

    def icon(nome: str, fallback: str = "INFO_OUTLINE"):
        return getattr(
            ft.Icons,
            nome,
            getattr(ft.Icons, fallback, None),
        )

    # ==============================================================
    # Catálogo técnico
    # ==============================================================
    # Campos:
    # - categoria: agrupamento exibido no filtro.
    # - criticidade: Crítico, Obrigatório ou Recomendado.
    # - objetivo: resumo do assunto.
    # - componentes: arquivos, camadas ou recursos relacionados.
    # - procedimento: sequência recomendada.
    # - atencoes: erros que devem ser evitados.
    # - evidencias: itens mínimos para considerar a entrega concluída.
    topicos: list[dict[str, Any]] = [
        {
            "categoria": "Arquitetura",
            "titulo": "Visão geral e separação de responsabilidades",
            "icone": icon("ARCHITECTURE", "ACCOUNT_TREE_OUTLINED"),
            "cor": ft.Colors.INDIGO_700,
            "criticidade": "Crítico",
            "objetivo": (
                "Manter a aplicação organizada por camadas, evitando que interface, "
                "requisições, autenticação, persistência e regras de negócio sejam "
                "misturadas no mesmo arquivo."
            ),
            "componentes": [
                "app.py — composição, menu, rotas e ciclo da aplicação",
                "views/ — telas e componentes visuais",
                "views/admin/ — funcionalidades administrativas",
                "requests_data/ — regras de requisição e processamento remoto",
                "navegador/ — Selenium, sessões, cookies e tokens",
                "services/ — orquestração e regras reutilizáveis",
                "core/ — autenticação, permissões e dados locais",
                "utils/ — funções transversais e componentes auxiliares",
                "resources/ — planilhas, imagens e arquivos empacotados",
                "config.py — caminhos, perfis e parâmetros globais",
            ],
            "procedimento": [
                "Defina primeiro o contrato de entrada, saída e erros do novo módulo.",
                "Implemente a regra de negócio em serviço ou arquivo de requisição independente.",
                "Deixe a view responsável por interação, confirmação, progresso e apresentação.",
                "Registre a rota, a permissão e o item de menu apenas depois da tela funcionar isoladamente.",
                "Evite importar uma view dentro de outra quando a reutilização puder ocorrer em services/.",
            ],
            "atencoes": [
                "Não concentrar autenticação, HTTP, Excel e UI em uma única função extensa.",
                "Não criar dependência circular entre app.py, views e services.",
                "Não alterar módulos produtivos quando um adaptador puder preservar o fluxo existente.",
            ],
            "evidencias": [
                "Responsabilidades separadas",
                "Importações sem ciclo",
                "Fluxo documentado",
            ],
        },
        {
            "categoria": "Arquitetura",
            "titulo": "Como adicionar uma nova tela e rota",
            "icone": icon("ADD_TO_PHOTOS_OUTLINED", "ADD_BOX_OUTLINED"),
            "cor": ft.Colors.INDIGO_700,
            "criticidade": "Obrigatório",
            "objetivo": (
                "Padronizar a inclusão de telas, menus, permissões, favoritos e histórico "
                "sem gerar rotas órfãs ou acessos indevidos."
            ),
            "componentes": [
                "views/ ou views/admin/",
                "app.py",
                "core/permissoes.py",
                "core/user_data/route_catalog.py",
                "core/user_data/service.py quando houver exceção de favorito",
            ],
            "procedimento": [
                "Crie a função da view com assinatura compatível com as telas do mesmo grupo.",
                "Importe a view no app.py.",
                "Inclua a rota no match de atualizar_conteudo().",
                "Inclua o item no MenuBar ou SubmenuButton correspondente.",
                "Registre o recurso no enum de permissões e no catálogo de rotas.",
                "Teste a abertura com ADMIN, SUPERVISAO e TECNICO.",
                "Confirme título, ícone, favorito, histórico e restauração da última tela.",
            ],
            "atencoes": [
                "Uma rota no menu sem case correspondente deixa a navegação sem conteúdo.",
                "Uma rota sem catálogo pode aparecer com nome técnico nos favoritos.",
                "Não use apenas ocultação visual: valide a permissão antes de montar a tela.",
            ],
            "evidencias": [
                "Menu abre a rota",
                "Perfil correto",
                "Favorito e histórico",
            ],
        },
        {
            "categoria": "Arquitetura",
            "titulo": "Padrão visual, responsividade e rolagem",
            "icone": icon("DASHBOARD_CUSTOMIZE_OUTLINED", "DASHBOARD_OUTLINED"),
            "cor": ft.Colors.INDIGO_700,
            "criticidade": "Obrigatório",
            "objetivo": (
                "Preservar a identidade visual e impedir telas vazias, áreas cinzas, "
                "rolagem infinita ou atualizações que travem o Flet."
            ),
            "componentes": [
                "ResponsiveRow",
                "Container e Column",
                "ExpansionTile",
                "ProgressBar e cartões de acompanhamento",
                "Deque para logs visíveis",
            ],
            "procedimento": [
                "Use ResponsiveRow para distribuir controles em diferentes larguras.",
                "Deixe a altura acompanhar o conteúdo; use expand=True somente onde existe limite real do pai.",
                "Aplique ScrollMode.AUTO em um único nível de conteúdo, evitando rolagens aninhadas.",
                "Mantenha poucos logs na tela e grave o detalhamento completo em arquivo.",
                "Atualize progresso, previsão, sucessos e falhas em componentes dedicados.",
            ],
            "atencoes": [
                "Column expandida dentro de pai sem altura concreta pode gerar viewport infinito.",
                "Tabs, Containers e Columns com expand=True em cadeia podem deixar a tela branca.",
                "Milhares de Text adicionados continuamente degradam a interface.",
            ],
            "evidencias": [
                "Sem rolagem infinita",
                "Layout adaptável",
                "Logs limitados",
            ],
        },
        {
            "categoria": "Acesso e segurança",
            "titulo": "Perfis, permissões e operações administrativas",
            "icone": icon("ADMIN_PANEL_SETTINGS_OUTLINED", "SECURITY_OUTLINED"),
            "cor": ft.Colors.RED_700,
            "criticidade": "Crítico",
            "objetivo": (
                "Garantir que ADMIN, SUPERVISAO e TECNICO visualizem e executem apenas "
                "as funcionalidades autorizadas."
            ),
            "componentes": [
                "config.APP_PROFILE",
                "core.auth",
                "core.permissoes.Recurso",
                "tem_permissao()",
                "pode_acessar() no app.py",
            ],
            "procedimento": [
                "Classifique a nova funcionalidade antes de criar o menu.",
                "Cadastre a rota no Recurso e associe aos perfis permitidos.",
                "Mantenha uma segunda validação no callback da rota administrativa.",
                "Desabilite ações internas quando o perfil não puder executá-las.",
                "Teste o executável de cada perfil, não apenas o modo ADMIN.",
            ],
            "atencoes": [
                "Ocultar o botão não substitui a validação da rota.",
                "Não reutilize credenciais entre perfis ou máquinas sem autorização.",
                "Operações irreversíveis devem ser exclusivas de perfil e exigir confirmação.",
            ],
            "evidencias": [
                "Matriz de acesso testada",
                "Rota protegida",
                "Ação confirmada",
            ],
        },
        {
            "categoria": "Acesso e segurança",
            "titulo": "Geração e renovação das senhas de licença",
            "icone": icon("KEY_OUTLINED", "VPN_KEY_OUTLINED"),
            "cor": ft.Colors.RED_700,
            "criticidade": "Crítico",
            "objetivo": (
                "Manter o licenciamento bimestral consistente entre os executáveis ADMIN, "
                "SUPERVISAO e TECNICO, com validação online e tolerância offline controlada."
            ),
            "componentes": [
                "config.py — URLs por perfil, cache, SALT e tolerância offline",
                "tools/gerar_hash_licenca.py",
                "licenca_admin.json",
                "licenca_supervisao.json",
                "licenca_tecnico.json",
                "views/tela_renovacao_app.py",
            ],
            "procedimento": [
                "Defina o novo período bimestral e a data final de validade.",
                "Mantenha o mesmo LICENCA_SALT no aplicativo e no gerador de hash.",
                "Execute o gerador para produzir o hash de cada senha/perfil.",
                "Atualize somente o JSON remoto correspondente ao perfil.",
                "Publique os arquivos e valide a URL configurada antes de distribuir o executável.",
                "Teste senha correta, senha incorreta, perfil divergente e cache offline.",
                "Distribua a senha por canal autorizado; nunca grave a senha em texto no repositório.",
            ],
            "atencoes": [
                "Alterar o SALT invalida hashes já publicados.",
                "Não registrar senha, hash completo ou segredo em logs e prints.",
                "A tolerância offline não deve renovar uma licença já expirada.",
                "Confirme que o executável foi compilado com o perfil correto.",
            ],
            "evidencias": [
                "JSON publicado",
                "Três perfis testados",
                "Cache offline validado",
            ],
        },
        {
            "categoria": "Integrações",
            "titulo": "SIOR — sessão, Selenium, cookies e requisições",
            "icone": icon("HUB_OUTLINED", "LANGUAGE_OUTLINED"),
            "cor": ft.Colors.BLUE_700,
            "criticidade": "Crítico",
            "objetivo": (
                "Preservar a sessão autenticada do SIOR e reutilizá-la com segurança nas "
                "consultas, downloads e operações administrativas."
            ),
            "componentes": [
                "navegador/sior_selenium_execution.py",
                "requests_data/requisicoes_sior*.py",
                "popup_login_manual_sior_global.py",
                "C:\\Cookies-Selenium\\cookies.json",
                "ASP.NET_SessionId e .SIOR_AUTH_prod_v2",
            ],
            "procedimento": [
                "Reutilize a rotina central de login e criação da sessão requests.",
                "Quando a autenticação automática falhar, ofereça o login manual por cookies.",
                "Valide expiração e domínio antes de persistir cookies.",
                "Mantenha User-Agent, headers, parâmetros e ordem das chamadas do fluxo funcional.",
                "Finalize apenas os navegadores registrados pelo módulo ao parar ou fechar a aplicação.",
            ],
            "atencoes": [
                "HTTP 401 pode indicar cookie expirado ou sessão diferente daquela usada na request.",
                "Downloads que dependem de clique não devem ser substituídos cegamente por GET.",
                "Evite abrir múltiplas sessões concorrentes para a mesma automação.",
                "Nunca exponha os valores dos cookies nos logs.",
            ],
            "evidencias": [
                "Login reaproveitado",
                "401 tratado",
                "Navegador encerrado",
            ],
        },
        {
            "categoria": "Integrações",
            "titulo": "Super Sapiens — token, refresh e identificadores",
            "icone": icon("TOKEN_OUTLINED", "VIGILANCE_OUTLINED"),
            "cor": ft.Colors.GREEN_700,
            "criticidade": "Crítico",
            "objetivo": (
                "Usar o token do Super Sapiens sem exigir novos logins durante processos longos "
                "e preservar IDs retornados entre as etapas."
            ),
            "componentes": [
                "navegador/login_super_sapiens.py",
                "token.json e cookies do Super Sapiens",
                "requests_data/requisicao_sapiens_*.py",
                "refresh_token periódico",
                "processo.id, CreditoID, UUIDs e IDs de fase",
            ],
            "procedimento": [
                "Obtenha um token válido antes de iniciar qualquer etapa dependente do Sapiens.",
                "Em fluxos longos, inicie o refresh periódico e encerre a thread no finally.",
                "Reaproveite o NUP e o CreditoID retornados pelo cadastro nas etapas seguintes.",
                "Diferencie claramente IDs numéricos, UUIDs e números exibidos ao usuário.",
                "Faça retry somente em falhas transitórias e preserve o erro original no log.",
            ],
            "atencoes": [
                "Não abrir novo navegador quando o refresh_token conseguir renovar a sessão.",
                "Não executar varredura ou lançamento para registros cujo cadastro falhou.",
                "Não assumir que NumeroCredito e CreditoID representam o mesmo identificador.",
            ],
            "evidencias": [
                "Refresh encerrado",
                "IDs encadeados",
                "Falhas isoladas",
            ],
        },
        {
            "categoria": "Integrações",
            "titulo": "CADIN — autenticação JWT e proteção de dados",
            "icone": icon("FACT_CHECK_OUTLINED", "VERIFIED_USER_OUTLINED"),
            "cor": ft.Colors.TEAL_700,
            "criticidade": "Obrigatório",
            "objetivo": (
                "Consultar o CADIN utilizando o token informado pelo operador sem persistir "
                "conteúdo sensível de forma desnecessária."
            ),
            "componentes": [
                "views/aba_consulta_cadin.py",
                "Token JWT",
                "CPF/CNPJ normalizado",
                "exportação XLSX",
            ],
            "procedimento": [
                "Solicite o JWT somente na tela de consulta.",
                "Normalize CPF/CNPJ antes da chamada.",
                "Não inclua o token em mensagens, planilhas ou histórico.",
                "Trate expiração e acesso negado com orientação objetiva ao usuário.",
            ],
            "atencoes": [
                "JWT é credencial temporária e não deve ser compartilhado.",
                "Mascarar documentos quando aparecerem em mensagens de suporte.",
            ],
            "evidencias": [
                "JWT não persistido",
                "Documento validado",
                "Erro de acesso tratado",
            ],
        },
        {
            "categoria": "Dados e validações",
            "titulo": "Planilhas, moldes e contratos de dados",
            "icone": icon("TABLE_VIEW_OUTLINED", "GRID_ON_OUTLINED"),
            "cor": ft.Colors.ORANGE_800,
            "criticidade": "Crítico",
            "objetivo": (
                "Evitar que mudanças em colunas, formatos ou nomes de abas causem cadastros "
                "incorretos ou falhas silenciosas."
            ),
            "componentes": [
                "pandas e openpyxl",
                "COLUNAS_MOLDE_*",
                "planilhas de entrada e saída",
                "dicionários de dados",
                "logs em XLSX",
            ],
            "procedimento": [
                "Declare a lista oficial de colunas e valide antes de iniciar requests.",
                "Normalize cabeçalhos apenas para localizar campos; preserve os nomes oficiais na saída.",
                "Converta datas, documentos, números e valores de maneira determinística.",
                "Registre linha do Excel, campo, valor recebido e motivo da inconsistência.",
                "Gere arquivo parcial quando houver parada ou exceção após o processamento começar.",
            ],
            "atencoes": [
                "Não confiar apenas na aparência da célula: leia o valor efetivo.",
                "Valores como vazio, hífen, NaN e NÃO MAPEADO precisam de regras específicas por campo.",
                "Mudanças no molde devem atualizar validação, exportação e documentação juntas.",
            ],
            "evidencias": [
                "Molde validado",
                "Erros por linha",
                "Saída parcial",
            ],
        },
        {
            "categoria": "Dados e validações",
            "titulo": "Cadastramento Integrado — regras e bases de apoio",
            "icone": icon("ACCOUNT_TREE_OUTLINED", "SCHEMA_OUTLINED"),
            "cor": ft.Colors.ORANGE_800,
            "criticidade": "Crítico",
            "objetivo": (
                "Preservar o encadeamento SIOR → classificação → Sapiens Dívida → varredura "
                "administrativa → lançamento de tarefas."
            ),
            "componentes": [
                "services/integracao/orchestrator.py",
                "services/integracao/tratamento.py",
                "dicionario_dados_analisys_Apos_dados_cadastro_SD.xlsx",
                "Verificacoes_Datas_dos_Editais_Copia.xlsx",
                "nups_cadastrados.sqlite3",
                "autos_editais.sqlite3",
                "auditoria_integrada.sqlite3",
            ],
            "procedimento": [
                "Execute a varredura SIOR e gere o arquivo classificado antes do cadastro.",
                "Leia explicitamente a aba Apto Cadastro Sapiens Div.",
                "Aplique as regras descritas no dicionário antes de separar as três abas.",
                "Use AUTO para localizar Edital NA/NP na base de apoio e comparar as datas esperadas.",
                "AUTO ausente na base não bloqueia o registro, desde que as demais regras sejam aprovadas.",
                "Insira o NUP no banco somente após cadastro bem-sucedido.",
                "Use NUP no Administrativo e CreditoID válido no lançamento de tarefas.",
            ],
            "atencoes": [
                "Não cadastrar diretamente o DataFrame anterior à classificação.",
                "NUP existente deve ser idempotente e não retornar à aba de aptos.",
                "Regras de Complemento1 e Complemento2 não devem compartilhar exceções automaticamente.",
                "Atualizações dos XLSX de referência devem ser empacotadas no PyInstaller.",
            ],
            "evidencias": [
                "Três abas coerentes",
                "NUP idempotente",
                "Editais por AUTO",
            ],
        },
        {
            "categoria": "Dados e validações",
            "titulo": "Persistência local, SQLite e backups",
            "icone": icon("STORAGE_OUTLINED", "SAVE_OUTLINED"),
            "cor": ft.Colors.ORANGE_800,
            "criticidade": "Obrigatório",
            "objetivo": (
                "Manter preferências, histórico, favoritos e bases operacionais com leitura rápida, "
                "integridade e possibilidade de recuperação."
            ),
            "componentes": [
                "C:\\RPA_data",
                "core/user_data",
                "SQLite em WAL",
                "arquivos JSON leves",
                "backups com timestamp",
            ],
            "procedimento": [
                "Centralize dados persistentes em C:\\RPA_data ou fallback autorizado.",
                "Use chave primária normalizada para bases de deduplicação.",
                "Execute inserções grandes em lote e transação.",
                "Crie backup antes de limpeza, substituição ou migração de banco.",
                "Separe banco operacional, auditoria e preferências do usuário.",
            ],
            "atencoes": [
                "Não gravar banco mutável dentro da pasta temporária do executável onefile.",
                "VACUUM deve ocorrer fora de transação pendente.",
                "Não apagar todos os dados sem confirmação textual explícita.",
            ],
            "evidencias": [
                "Backup criado",
                "Inserção idempotente",
                "Limpeza confirmada",
            ],
        },
        {
            "categoria": "Execução e auditoria",
            "titulo": "Threads, parada segura e recuperação parcial",
            "icone": icon("SYNC_LOCK_OUTLINED", "SYNC_OUTLINED"),
            "cor": ft.Colors.PURPLE_700,
            "criticidade": "Crítico",
            "objetivo": (
                "Evitar travamento da UI e assegurar que o operador consiga interromper uma "
                "execução sem perder todo o trabalho realizado."
            ),
            "componentes": [
                "threading.Thread",
                "threading.Event / stop_event",
                "bloquear() e desbloquear()",
                "finally",
                "exportação parcial",
            ],
            "procedimento": [
                "Execute tarefas longas fora da thread principal do Flet.",
                "Use um stop_event compartilhado e verifique-o entre registros e etapas.",
                "Desabilite ações incompatíveis enquanto a execução estiver ativa.",
                "No finally, encerre refresh, navegador, sessão e estado visual.",
                "Salve os registros já processados em arquivo parcial.",
            ],
            "atencoes": [
                "Não matar thread à força.",
                "Não chamar desbloquear antes de salvar o estado final.",
                "Callbacks tardios não devem atualizar controles já desmontados.",
            ],
            "evidencias": [
                "Parada testada",
                "Arquivo parcial",
                "Recursos encerrados",
            ],
        },
        {
            "categoria": "Execução e auditoria",
            "titulo": "Logs, progresso, previsão e rastreabilidade",
            "icone": icon("MONITOR_HEART_OUTLINED", "ASSESSMENT_OUTLINED"),
            "cor": ft.Colors.PURPLE_700,
            "criticidade": "Obrigatório",
            "objetivo": (
                "Permitir acompanhamento em tempo real sem comprometer desempenho e manter "
                "evidência completa de cada tentativa."
            ),
            "componentes": [
                "painel de progresso",
                "deque de mensagens",
                "logs XLSX",
                "SQLite de auditoria",
                "UUID de execução",
            ],
            "procedimento": [
                "Exiba somente mensagens relevantes e os últimos eventos na interface.",
                "Registre tentativa, identificador, horário, status, HTTP e mensagem na saída.",
                "Calcule velocidade e previsão com janela móvel, não apenas média total.",
                "Associe os eventos de um fluxo integrado a um identificador único.",
                "Diferencie validação, falha remota, interrupção e não processado.",
            ],
            "atencoes": [
                "Não registrar tokens, cookies, senhas ou respostas sensíveis.",
                "Não considerar apenas HTTP 200: valide a resposta funcional.",
                "Logs detalhados não devem ser renderizados integralmente na tela.",
            ],
            "evidencias": [
                "Progresso responsivo",
                "XLSX completo",
                "Auditoria correlacionada",
            ],
        },
        {
            "categoria": "Atualização e entrega",
            "titulo": "Versionamento e distribuição de atualizações",
            "icone": icon("SYSTEM_UPDATE_ALT_OUTLINED", "UPDATE_OUTLINED"),
            "cor": ft.Colors.CYAN_800,
            "criticidade": "Crítico",
            "objetivo": (
                "Publicar versões rastreáveis e impedir que executáveis, changelog, arquivos de "
                "licença e recursos fiquem incompatíveis."
            ),
            "componentes": [
                "config.current_version",
                "requests_data/requisicoes_version.py",
                "metadado remoto de versão",
                "changelog",
                "link do instalador ou ZIP",
            ],
            "procedimento": [
                "Atualize a versão local seguindo o padrão adotado pelo projeto.",
                "Registre alterações funcionais, correções e riscos no changelog.",
                "Gere o executável do perfil correto em ambiente limpo.",
                "Publique o instalador/ZIP e depois atualize o metadado remoto.",
                "Teste a detecção de nova versão a partir de uma instalação anterior.",
                "Mantenha cópia da versão estável anterior para rollback.",
            ],
            "atencoes": [
                "Não publicar o metadado antes de o arquivo final estar disponível.",
                "Não reutilizar o mesmo número para binários diferentes.",
                "Atualização de banco deve ser compatível ou possuir migração e backup.",
            ],
            "evidencias": [
                "Versão incrementada",
                "Changelog publicado",
                "Rollback disponível",
            ],
        },
        {
            "categoria": "Atualização e entrega",
            "titulo": "PyInstaller, recursos e arquivos externos",
            "icone": icon("INVENTORY_2_OUTLINED", "ARCHIVE_OUTLINED"),
            "cor": ft.Colors.CYAN_800,
            "criticidade": "Obrigatório",
            "objetivo": (
                "Garantir que imagens, XLSX de referência, ícones e demais recursos acompanhem "
                "o executável em outra máquina."
            ),
            "componentes": [
                "arquivo .spec",
                "Analysis(datas=...)",
                "resources/",
                "utils/locate_files_instalador.py",
                "modo onefile ou onedir",
            ],
            "procedimento": [
                "Liste no datas todos os arquivos não Python necessários em produção.",
                "Preserve a estrutura de destino esperada pelo caminho_recurso().",
                "Em onefile, copie arquivos mutáveis para C:\\RPA_data antes de alterá-los.",
                "Teste o executável em máquina sem o código-fonte e sem cache anterior.",
                "Verifique imagens, planilhas de referência, bancos iniciais e downloads.",
            ],
            "atencoes": [
                "PyInstaller não inclui XLSX e imagens automaticamente.",
                "Arquivos extraídos na pasta temporária do onefile não persistem alterações.",
                "Evite caminhos absolutos do computador de desenvolvimento.",
            ],
            "evidencias": [
                "Recursos no .spec",
                "Teste em máquina limpa",
                "Dados mutáveis fora do bundle",
            ],
        },
        {
            "categoria": "Qualidade",
            "titulo": "Validação técnica antes do teste em larga escala",
            "icone": icon("FACT_CHECK_OUTLINED", "CHECK_CIRCLE_OUTLINE"),
            "cor": ft.Colors.GREEN_800,
            "criticidade": "Crítico",
            "objetivo": (
                "Reduzir o risco de perda de processos, duplicidade de cadastro, alteração indevida "
                "de dados ou bloqueio dos sistemas integrados."
            ),
            "componentes": [
                "py_compile",
                "smoke tests",
                "mocks/dry run",
                "lote piloto",
                "comparação manual de amostra",
            ],
            "procedimento": [
                "Compile todos os arquivos alterados e valide importações.",
                "Teste regras puras com dados sintéticos e casos de fronteira.",
                "Execute o fluxo com requests simuladas quando possível.",
                "Faça lote piloto pequeno com registros conhecidos.",
                "Compare manualmente entradas, requests e saídas do piloto.",
                "Teste interrupção, retomada, erro de autenticação e arquivo parcial.",
                "Somente depois amplie gradualmente o volume.",
            ],
            "atencoes": [
                "Operação irreversível nunca deve estrear em lote grande.",
                "Sucesso HTTP não comprova efeito correto no sistema.",
                "Não ignorar duplicidades, bloqueios, rate limit e expiração de sessão.",
            ],
            "evidencias": [
                "Sintaxe aprovada",
                "Piloto conferido",
                "Cenários de falha",
            ],
        },
        {
            "categoria": "Qualidade",
            "titulo": "Checklist de desenvolvimento de um novo módulo",
            "icone": icon("CHECKLIST_RTL_OUTLINED", "CHECKLIST_OUTLINED"),
            "cor": ft.Colors.GREEN_800,
            "criticidade": "Obrigatório",
            "objetivo": (
                "Oferecer uma sequência comum para planejar, desenvolver, testar e entregar "
                "novas automações com menor risco."
            ),
            "componentes": [
                "Requisito e exemplo funcional",
                "Contrato de dados",
                "Serviço/requisição",
                "View",
                "Rota e permissão",
                "Logs e saída",
                "Testes",
                "Pacote de entrega",
            ],
            "procedimento": [
                "1. Registrar objetivo, usuário, sistema, entrada, saída e risco.",
                "2. Capturar a sequência real de requests ou Selenium já funcional.",
                "3. Definir validações, idempotência, retries e condição de parada.",
                "4. Implementar a camada de serviço sem dependência da UI.",
                "5. Criar a tela usando o padrão visual do projeto.",
                "6. Adicionar rota, perfil, menu, favorito e histórico.",
                "7. Gerar logs detalhados e saída parcial.",
                "8. Testar regra, integração, UI, parada e recuperação.",
                "9. Atualizar Sobre, Backlog técnico e changelog.",
                "10. Gerar ZIP ou executável com backup e instruções de instalação.",
            ],
            "atencoes": [
                "Não iniciar pela UI sem compreender o fluxo funcional.",
                "Não alterar comportamento produtivo sem registrar a diferença.",
                "Não considerar entregue sem instruções de implantação e rollback.",
            ],
            "evidencias": [
                "Checklist concluído",
                "Documentação atualizada",
                "Entrega reproduzível",
            ],
        },
        {
            "categoria": "Qualidade",
            "titulo": "Operações sensíveis e idempotência",
            "icone": icon("WARNING_AMBER_OUTLINED", "WARNING_OUTLINED"),
            "cor": ft.Colors.AMBER_900,
            "criticidade": "Crítico",
            "objetivo": (
                "Evitar repetição de ações que redistribuem, cadastram, encerram, suspendem ou "
                "alteram processos de forma irreversível."
            ),
            "componentes": [
                "modal de confirmação",
                "banco de deduplicação",
                "chave de idempotência lógica",
                "logs por tentativa",
                "limite de lote",
            ],
            "procedimento": [
                "Faça primeiro uma fase de varredura e armazenamento, sem executar alterações.",
                "Mostre quantidade, agrupamento e impacto antes da confirmação.",
                "Permita seleção explícita do que será processado.",
                "Registre cada tentativa antes e depois da request sensível.",
                "Marque sucesso persistente para impedir nova execução acidental.",
                "Use lote pequeno e pausa controlada quando o sistema for instável.",
            ],
            "atencoes": [
                "Não repetir automaticamente request cujo efeito remoto seja incerto.",
                "Não apagar o registro local de sucesso sem backup.",
                "Não permitir execução se a soma ou o impacto exceder o limite informado.",
            ],
            "evidencias": [
                "Confirmação detalhada",
                "Deduplicação persistente",
                "Tentativas auditadas",
            ],
        },
        {
            "categoria": "Manutenção",
            "titulo": "Como manter este Backlog técnico atualizado",
            "icone": icon("EDIT_NOTE_OUTLINED", "EDIT_OUTLINED"),
            "cor": ft.Colors.BLUE_GREY_700,
            "criticidade": "Recomendado",
            "objetivo": (
                "Transformar esta tela em fonte viva de continuidade, evitando que decisões "
                "importantes permaneçam apenas em conversas ou na memória do desenvolvedor."
            ),
            "componentes": [
                "views/admin/aba_admin_backlog.py",
                "lista topicos",
                "changelog da versão",
                "documentação da nova funcionalidade",
            ],
            "procedimento": [
                "Ao criar uma nova integração, registre autenticação, endpoints, IDs e riscos.",
                "Ao alterar uma regra, documente origem, condição, destino e exemplo.",
                "Ao mudar arquitetura ou diretórios, atualize o mapa de camadas.",
                "Ao mudar licença ou atualização, revise os respectivos cards.",
                "Mantenha caminhos e nomes de arquivos coerentes com a versão distribuída.",
            ],
            "atencoes": [
                "Não inserir senhas, tokens, cookies ou dados pessoais reais na documentação.",
                "Diferencie regra vigente, proposta futura e item ainda pendente.",
            ],
            "evidencias": [
                "Card atualizado",
                "Sem segredos expostos",
                "Versão coerente",
            ],
        },
    ]

    categorias = ["Todos"] + sorted({item["categoria"] for item in topicos})
    criticidades = ["Todas", "Crítico", "Obrigatório", "Recomendado"]

    def normalizar_texto(valor: Any) -> str:
        texto = str(valor or "").strip().lower()
        return "".join(
            caractere
            for caractere in unicodedata.normalize("NFD", texto)
            if unicodedata.category(caractere) != "Mn"
        )

    def cor_criticidade(valor: str):
        return {
            "Crítico": ft.Colors.RED_700,
            "Obrigatório": ft.Colors.ORANGE_800,
            "Recomendado": ft.Colors.BLUE_700,
        }.get(valor, ft.Colors.BLUE_GREY_700)

    def etiqueta(texto: str, cor, icone=None):
        controles = []
        if icone is not None:
            controles.append(ft.Icon(icone, size=14, color=cor))
        controles.append(ft.Text(texto, size=10, weight="bold", color=cor))
        return ft.Container(
            padding=ft.padding.symmetric(horizontal=9, vertical=5),
            border_radius=20,
            bgcolor=ft.Colors.with_opacity(0.08, cor),
            border=ft.border.all(1, ft.Colors.with_opacity(0.30, cor)),
            content=ft.Row(controles, spacing=5, tight=True),
        )

    def linha_item(texto: str, cor, icone_nome="CHEVRON_RIGHT"):
        return ft.Row(
            [
                ft.Icon(icon(icone_nome), size=16, color=cor),
                ft.Text(
                    texto,
                    size=texto_auxiliar_size,
                    expand=True,
                    selectable=True,
                ),
            ],
            spacing=7,
            vertical_alignment=ft.CrossAxisAlignment.START,
        )

    def bloco_detalhe(titulo: str, itens: list[str], cor, icone_nome: str):
        return ft.Container(
            padding=12,
            border_radius=12,
            bgcolor=ft.Colors.with_opacity(0.025, ft.Colors.ON_SURFACE),
            border=ft.border.all(
                1,
                ft.Colors.with_opacity(0.10, ft.Colors.ON_SURFACE),
            ),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(icon(icone_nome), size=18, color=cor),
                            ft.Text(
                                titulo,
                                size=texto_size,
                                weight="bold",
                                color=cor,
                            ),
                        ],
                        spacing=7,
                    ),
                    *[linha_item(item, cor) for item in itens],
                ],
                spacing=7,
            ),
        )

    def card_topico(topico: dict[str, Any]):
        cor = topico["cor"]
        cor_nivel = cor_criticidade(topico["criticidade"])

        return ft.Container(
            key=f"backlog::{topico['categoria']}::{topico['titulo']}",
            border_radius=14,
            bgcolor=ft.Colors.with_opacity(0.025, ft.Colors.ON_SURFACE),
            border=ft.border.all(
                1,
                ft.Colors.with_opacity(0.12, ft.Colors.ON_SURFACE),
            ),
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
            content=ft.ExpansionTile(
                leading=ft.Container(
                    width=42,
                    height=42,
                    border_radius=12,
                    bgcolor=ft.Colors.with_opacity(0.10, cor),
                    alignment=ft.alignment.center,
                    content=ft.Icon(topico["icone"], color=cor, size=23),
                ),
                title=ft.Text(
                    topico["titulo"],
                    size=texto_size + 1,
                    weight="bold",
                ),
                subtitle=ft.Text(
                    topico["objetivo"],
                    size=texto_auxiliar_size,
                    color=ft.Colors.GREY_600,
                    max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                trailing=etiqueta(
                    topico["criticidade"],
                    cor_nivel,
                    icon("PRIORITY_HIGH"),
                ),
                controls=[
                    ft.Container(
                        padding=ft.padding.only(left=16, right=16, bottom=16),
                        content=ft.Column(
                            [
                                ft.Row(
                                    [
                                        etiqueta(
                                            topico["categoria"],
                                            cor,
                                            icon("FOLDER_OUTLINED"),
                                        ),
                                        etiqueta(
                                            topico["criticidade"],
                                            cor_nivel,
                                            icon("SHIELD_OUTLINED"),
                                        ),
                                    ],
                                    spacing=7,
                                    run_spacing=7,
                                    wrap=True,
                                ),
                                ft.Text(
                                    topico["objetivo"],
                                    size=texto_size,
                                    selectable=True,
                                ),
                                ft.ResponsiveRow(
                                    [
                                        ft.Container(
                                            col={"xs": 12, "lg": 6},
                                            content=bloco_detalhe(
                                                "Componentes relacionados",
                                                topico["componentes"],
                                                cor,
                                                "ACCOUNT_TREE_OUTLINED",
                                            ),
                                        ),
                                        ft.Container(
                                            col={"xs": 12, "lg": 6},
                                            content=bloco_detalhe(
                                                "Procedimento recomendado",
                                                topico["procedimento"],
                                                cor,
                                                "FORMAT_LIST_NUMBERED",
                                            ),
                                        ),
                                    ],
                                    spacing=12,
                                    run_spacing=12,
                                ),
                                bloco_detalhe(
                                    "Pontos de atenção",
                                    topico["atencoes"],
                                    ft.Colors.AMBER_900,
                                    "WARNING_AMBER_OUTLINED",
                                ),
                                ft.Text(
                                    "Evidências mínimas da entrega",
                                    size=texto_size,
                                    weight="bold",
                                    color=ft.Colors.GREEN_800,
                                ),
                                ft.Row(
                                    [
                                        etiqueta(
                                            item,
                                            ft.Colors.GREEN_800,
                                            icon("CHECK_CIRCLE_OUTLINE"),
                                        )
                                        for item in topico["evidencias"]
                                    ],
                                    spacing=7,
                                    run_spacing=7,
                                    wrap=True,
                                ),
                            ],
                            spacing=12,
                        ),
                    )
                ],
            ),
        )

    def card_indicador(icone, valor: str, legenda: str, cor):
        return ft.Container(
            col={"xs": 12, "sm": 6, "lg": 3},
            padding=15,
            border_radius=14,
            bgcolor=ft.Colors.with_opacity(0.05, cor),
            border=ft.border.all(1, ft.Colors.with_opacity(0.20, cor)),
            content=ft.Row(
                [
                    ft.Container(
                        width=42,
                        height=42,
                        border_radius=12,
                        bgcolor=ft.Colors.with_opacity(0.12, cor),
                        alignment=ft.alignment.center,
                        content=ft.Icon(icone, color=cor, size=22),
                    ),
                    ft.Column(
                        [
                            ft.Text(valor, size=20, weight="bold", color=cor),
                            ft.Text(
                                legenda,
                                size=texto_auxiliar_size,
                                color=ft.Colors.GREY_600,
                            ),
                        ],
                        spacing=1,
                        expand=True,
                    ),
                ],
                spacing=10,
            ),
        )

    # ==============================================================
    # Pesquisa e filtros
    # ==============================================================
    lista_topicos = ft.Column(spacing=10)
    texto_resultado = ft.Text(
        "",
        size=texto_auxiliar_size,
        color=ft.Colors.GREY_600,
    )

    campo_busca = ft.TextField(
        label="Pesquisar arquitetura, integração, regra ou arquivo",
        hint_text="Ex.: PyInstaller, token, NUP, licença, SQLite...",
        prefix_icon=icon("SEARCH"),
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
        width=260,
    )

    filtro_criticidade = ft.Dropdown(
        label="Criticidade",
        value="Todas",
        options=[ft.dropdown.Option(nivel) for nivel in criticidades],
        border_radius=12,
        dense=True,
        width=190,
    )

    def aplicar_filtros(e=None):
        termo = normalizar_texto(campo_busca.value)
        categoria = filtro_categoria.value or "Todos"
        criticidade = filtro_criticidade.value or "Todas"

        encontrados = []
        for topico in topicos:
            if categoria != "Todos" and topico["categoria"] != categoria:
                continue
            if criticidade != "Todas" and topico["criticidade"] != criticidade:
                continue

            conteudo = " ".join(
                [
                    topico["categoria"],
                    topico["titulo"],
                    topico["criticidade"],
                    topico["objetivo"],
                    *topico["componentes"],
                    *topico["procedimento"],
                    *topico["atencoes"],
                    *topico["evidencias"],
                ]
            )
            if termo and termo not in normalizar_texto(conteudo):
                continue
            encontrados.append(topico)

        if encontrados:
            lista_topicos.controls = [card_topico(item) for item in encontrados]
        else:
            lista_topicos.controls = [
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
                                icon("SEARCH_OFF_OUTLINED"),
                                size=38,
                                color=ft.Colors.GREY_500,
                            ),
                            ft.Text(
                                "Nenhuma orientação encontrada",
                                size=texto_size + 1,
                                weight="bold",
                            ),
                            ft.Text(
                                "Altere a pesquisa, a categoria ou a criticidade.",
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
            f"{total} orientação encontrada"
            if total == 1
            else f"{total} orientações encontradas"
        )

        if e is not None and getattr(e.control, "page", None) is not None:
            e.control.page.update()

    def limpar_filtros(e=None):
        campo_busca.value = ""
        filtro_categoria.value = "Todos"
        filtro_criticidade.value = "Todas"
        aplicar_filtros(e)

    campo_busca.on_change = aplicar_filtros
    filtro_categoria.on_change = aplicar_filtros
    filtro_criticidade.on_change = aplicar_filtros
    aplicar_filtros()

    # ==============================================================
    # Cabeçalho e blocos finais
    # ==============================================================
    cabecalho = ft.Container(
        padding=ft.padding.symmetric(horizontal=24, vertical=22),
        border_radius=18,
        bgcolor=ft.Colors.BLUE_GREY_900,
        content=ft.ResponsiveRow(
            [
                ft.Container(
                    col={"xs": 12, "md": 9},
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Icon(
                                        icon("DEVELOPER_BOARD_OUTLINED", "CODE"),
                                        color=ft.Colors.WHITE,
                                        size=28,
                                    ),
                                    ft.Text(
                                        "Backlog Técnico e Guia de Desenvolvimento",
                                        size=titulo_size,
                                        weight="bold",
                                        color=ft.Colors.WHITE,
                                    ),
                                ],
                                spacing=10,
                            ),
                            ft.Text(
                                "Referência para arquitetura, segurança, integrações, validações, "
                                "manutenção e entrega de novas funcionalidades do projeto.",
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
                                    icon("LOCK_PERSON_OUTLINED", "LOCK_OUTLINE"),
                                    color=ft.Colors.WHITE,
                                    size=18,
                                ),
                                ft.Text(
                                    "Exclusivo ADMIN",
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
        border=ft.border.all(
            1,
            ft.Colors.with_opacity(0.12, ft.Colors.ON_SURFACE),
        ),
        content=ft.Column(
            [
                ft.ResponsiveRow(
                    [
                        ft.Container(
                            col={"xs": 12, "lg": 5},
                            content=campo_busca,
                        ),
                        ft.Container(
                            col={"xs": 12, "sm": 5, "lg": 3},
                            content=filtro_categoria,
                        ),
                        ft.Container(
                            col={"xs": 12, "sm": 4, "lg": 2},
                            content=filtro_criticidade,
                        ),
                        ft.Container(
                            col={"xs": 12, "sm": 3, "lg": 2},
                            alignment=ft.alignment.center,
                            content=ft.OutlinedButton(
                                "Limpar",
                                icon=icon("FILTER_ALT_OFF_OUTLINED"),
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

    aviso_seguranca = ft.Container(
        padding=17,
        border_radius=14,
        bgcolor=ft.Colors.with_opacity(0.06, ft.Colors.RED),
        border=ft.border.all(1, ft.Colors.RED_200),
        content=ft.Row(
            [
                ft.Icon(
                    icon("SECURITY_OUTLINED"),
                    color=ft.Colors.RED_700,
                    size=24,
                ),
                ft.Column(
                    [
                        ft.Text(
                            "Documentação sem segredos",
                            size=texto_size + 1,
                            weight="bold",
                            color=ft.Colors.RED_700,
                        ),
                        ft.Text(
                            "Esta central deve explicar procedimentos e riscos, mas nunca conter "
                            "senhas reais, tokens, cookies, JWTs, chaves, dados pessoais ou respostas "
                            "sensíveis dos sistemas integrados.",
                            size=texto_auxiliar_size,
                            color=ft.Colors.GREY_700,
                        ),
                    ],
                    spacing=4,
                    expand=True,
                ),
            ],
            spacing=11,
            vertical_alignment=ft.CrossAxisAlignment.START,
        ),
    )

    total_criticos = sum(1 for item in topicos if item["criticidade"] == "Crítico")

    return ft.Column(
        [
            ft.Row(
                [
                    ft.Icon(
                        icon("ADMIN_PANEL_SETTINGS_OUTLINED"),
                        size=14,
                        color=ft.Colors.GREY_600,
                    ),
                    ft.Text(
                        "Admin  ›  Backlog",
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
                        icon("ARTICLE_OUTLINED", "DESCRIPTION_OUTLINED"),
                        str(len(topicos)),
                        "orientações documentadas",
                        ft.Colors.BLUE_GREY_800,
                    ),
                    card_indicador(
                        icon("CATEGORY_OUTLINED", "FOLDER_OUTLINED"),
                        str(len(categorias) - 1),
                        "categorias técnicas",
                        ft.Colors.INDIGO_700,
                    ),
                    card_indicador(
                        icon("PRIORITY_HIGH"),
                        str(total_criticos),
                        "tópicos críticos",
                        ft.Colors.RED_700,
                    ),
                    card_indicador(
                        icon("HUB_OUTLINED"),
                        "3",
                        "sistemas integrados",
                        ft.Colors.TEAL_700,
                    ),
                ],
                spacing=12,
                run_spacing=12,
            ),
            aviso_seguranca,
            barra_pesquisa,
            lista_topicos,
            ft.Container(height=8),
        ],
        spacing=14,
        expand=True,
        scroll=ft.ScrollMode.AUTO,
    )
