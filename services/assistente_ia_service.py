# ==========================================================
# SERVICE - ASSISTENTE IA GEMINI
# ==========================================================

import os
from dataclasses import dataclass

import config

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass


@dataclass
class RespostaIA:
    sucesso: bool
    texto: str
    erro: str = ""


def _obter_api_key() -> str:
    """
    Busca a chave da Gemini API por variável de ambiente.

    Prioridade:
    1. GEMINI_API_KEY
    2. GOOGLE_API_KEY
    """

    return (
        os.getenv("GEMINI_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or ""
    ).strip()


def ia_configurada() -> bool:
    """
    Retorna True se a IA estiver ativa e com chave configurada.
    """

    if not getattr(config, "RPA_IA_ATIVA", True):
        return False

    return bool(_obter_api_key())


def obter_status_ia() -> str:
    """
    Texto curto para exibir na interface.
    """

    if not getattr(config, "RPA_IA_ATIVA", True):
        return "IA desativada no config/.env."

    if not _obter_api_key():
        return "Chave GEMINI_API_KEY não configurada."

    return f"IA configurada | Modelo: {getattr(config, 'GEMINI_MODEL', 'gemini-2.5-flash')}"


def _montar_prompt(
    pergunta: str,
    contexto: str = "",
    tipo_acao: str = "Pergunta livre",
) -> str:
    """
    Monta um prompt padronizado para o contexto do RPA Search Data.
    """

    pergunta = str(pergunta or "").strip()
    contexto = str(contexto or "").strip()
    tipo_acao = str(tipo_acao or "Pergunta livre").strip()

    return f"""
Você é um assistente técnico integrado ao sistema RPA Search Data, desenvolvido em Python/Flet.

Contexto do sistema:
- Aplicação Flet para automações e consultas em SIOR, Sapiens, CADIN e relatórios XLSX.
- Usuários: Técnico, Supervisão e Admin.
- O usuário pode pedir análise de erro, sugestão de código, explicação de logs, fórmulas, SQL, Power BI ou apoio operacional.
- Responda em português do Brasil.
- Seja objetivo, prático e didático.
- Quando houver código, gere código copiável.
- Quando houver erro/log, explique causa provável, impacto e correção sugerida.
- Não solicite cookies, senhas, tokens ou dados sensíveis.
- Oriente o usuário a mascarar CPF, CNPJ, cookies e credenciais antes de enviar logs.

Tipo de ação selecionada:
{tipo_acao}

Contexto informado pela aplicação:
{contexto if contexto else "Nenhum contexto adicional informado."}

Pergunta do usuário:
{pergunta}
""".strip()


def perguntar_ia(
    pergunta: str,
    contexto: str = "",
    tipo_acao: str = "Pergunta livre",
) -> RespostaIA:
    """
    Envia uma pergunta para a Gemini API e retorna resposta textual.
    """

    pergunta = str(pergunta or "").strip()

    if not pergunta:
        return RespostaIA(
            sucesso=False,
            texto="",
            erro="Informe uma pergunta antes de enviar."
        )

    if not getattr(config, "RPA_IA_ATIVA", True):
        return RespostaIA(
            sucesso=False,
            texto="",
            erro="A IA está desativada. Verifique RPA_IA_ATIVA no .env/config.py."
        )

    api_key = _obter_api_key()

    if not api_key:
        return RespostaIA(
            sucesso=False,
            texto="",
            erro=(
                "A variável GEMINI_API_KEY não foi configurada.\n\n"
                "Crie um arquivo .env na raiz do projeto com:\n"
                "GEMINI_API_KEY=sua_chave_aqui"
            )
        )

    try:
        from google import genai

        client = genai.Client(
            api_key=api_key
        )

        prompt = _montar_prompt(
            pergunta=pergunta,
            contexto=contexto,
            tipo_acao=tipo_acao,
        )

        modelo = getattr(
            config,
            "GEMINI_MODEL",
            "gemini-2.5-flash"
        )

        response = client.models.generate_content(
            model=modelo,
            contents=prompt,
        )

        texto = getattr(response, "text", "") or ""

        if not texto.strip():
            return RespostaIA(
                sucesso=False,
                texto="",
                erro="A IA retornou uma resposta vazia."
            )

        return RespostaIA(
            sucesso=True,
            texto=texto.strip()
        )

    except ImportError:
        return RespostaIA(
            sucesso=False,
            texto="",
            erro=(
                "Biblioteca google-genai não encontrada.\n\n"
                "Instale com:\n"
                "pip install google-genai"
            )
        )

    except Exception as ex:
        return RespostaIA(
            sucesso=False,
            texto="",
            erro=f"Erro ao consultar Gemini API: {ex}"
        )