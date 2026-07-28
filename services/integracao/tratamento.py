from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd

from .database import RepositorioNupsCadastrados, normalizar_nup
from .autos_editais_repository import RepositorioAutosEditais, normalizar_auto
from .editais_repository import RepositorioEditaisAjustes, normalizar_numero_edital
from .paths import ARQUIVO_DICIONARIO_PATH, garantir_estrutura


ABA_APTO = "Apto Cadastro Sapiens Div"
ABA_CORRECAO = "Realizar Correção"
ABA_PENDENTE = "Pendente para Cadastro"
COLUNA_OBSERVACAO = "Observação Integração"
COLUNA_CLASSIFICACAO = "Classificação Integração"
COLUNA_EDITAL_NA_BASE = "Edital NA Base Apoio"
COLUNA_EDITAL_NP_BASE = "Edital NP Base Apoio"
COLUNA_ANALISE_EDITAIS = "Análise Editais"


COLUNAS_MOLDE_CADASTRO = [
    "NUP",
    "CREDOR",
    "COMPLEMENTO1",
    "COMPLEMENTO2",
    "NUMERO1",
    "DEVEDOR",
    "VENCIMENTO",
    "MORA",
    "SELIC",
    "VALOR",
    "MODALIDADE",
    "NUMERO2",
    "INFRACAO",
    "NOTIFICACAO",
    "CONSTITUICAO",
    "DECURSO",
    "REGIONAL",
    "UNIDADE",
    "ETIQUETA",
    "POSTAGEM_NA",
    "POSTAGEM_NP",
    "DEFESA_PROTOCOLO",
    "DEFESA_JULGAMENTO",
    "DEFESA_CIENCIA",
]


MAPEAMENTO_MOLDE = {
    "NUP": ["NUP Sapiens", "NUP"],
    "CREDOR": ["Credor", "CREDOR"],
    "COMPLEMENTO1": ["Complemento1", "COMPLEMENTO1"],
    "COMPLEMENTO2": ["Complemento2", "COMPLEMENTO2"],
    "NUMERO1": ["Número do Auto - Auto de Infração", "NUMERO1"],
    "DEVEDOR": ["Devedor", "DEVEDOR"],
    "VENCIMENTO": [
        "Data do Vencimento do Último Boleto - Análise e Conferência Sapiens",
        "VENCIMENTO",
    ],
    "MORA": [
        "Data de Início da Multa de Mora - Análise e Conferência Sapiens",
        "MORA",
    ],
    "SELIC": [
        "Data de Início da Taxa SELIC - Análise e Conferência Sapiens",
        "SELIC",
    ],
    "VALOR": ["Valor Original - Financeiro", "VALOR"],
    "MODALIDADE": ["Modalidade", "MODALIDADE"],
    "NUMERO2": ["Número do Auto2", "NUMERO2", "Número do Auto - Auto de Infração"],
    "INFRACAO": ["Data da Infração", "INFRACAO"],
    "NOTIFICACAO": ["Data da Notificação Inicial", "NOTIFICACAO"],
    "CONSTITUICAO": ["Const. Def. Cred", "CONSTITUICAO"],
    "DECURSO": ["Decurso do prazo da defesa", "DECURSO"],
    "REGIONAL": ["Regional", "REGIONAL"],
    "UNIDADE": ["Unidade", "UNIDADE"],
    "ETIQUETA": ["Etiqueta", "ETIQUETA"],
    "POSTAGEM_NA": ["Postagem NA Analise", "Postagem NA Analise *(Duplicada)", "POSTAGEM_NA"],
    "POSTAGEM_NP": ["Postagem NP Analise", "POSTAGEM_NP"],
    "DEFESA_PROTOCOLO": ["Defesa Data Protocolo", "DEFESA_PROTOCOLO"],
    "DEFESA_JULGAMENTO": ["Defesa Data Julgamento", "DEFESA_JULGAMENTO"],
    "DEFESA_CIENCIA": ["Data Ciência Decisão Defesa", "DEFESA_CIENCIA"],
}


ALIASES_AUTO = [
    "Número do Auto - Auto de Infração",
    "NUMERO1",
    "Número do Auto2",
    "AUTO",
    "Auto",
    "AIT",
]


ALIASES_EDITAIS = {
    "numero_na": [
        "Edital NA",
        "Número do Edital NA",
        "Número do Edital - Notificação de Autuação",
        "Numero do Edital - Notificacao de Autuacao",
    ],
    "numero_np": [
        "Edital NP",
        "Número do Edital NP",
        "Número do Edital - Notificação de Penalidade",
        "Numero do Edital - Notificacao de Penalidade",
    ],
    "publicacao_na": [
        "Data Publicação Edital NA",
        "Data de Publicação no DOU - Notificação de Autuação [2]",
    ],
    "vencimento_na": [
        "Data Vencimento Edital NA",
        "Data de Vencimento do Edital - Notificação de Autuação [2]",
        "Data analise Vencimento NA 2 (Edital)",
    ],
    "publicacao_np": [
        "Data Publicação Edital NP",
        "Data de Publicação no DOU - Notificação de Penalidade [2]",
    ],
    "vencimento_np": [
        "Data Vencimento Edital NP",
        "Data de Vencimento do Edital - Notificação de Penalidade [2]",
        "Data analise Vencimento NP 2 (Edital)",
    ],
}


@dataclass
class ResultadoTratamento:
    aptos: pd.DataFrame
    correcoes: pd.DataFrame
    pendentes: pd.DataFrame
    todos: pd.DataFrame
    resumo: Dict[str, int]


@dataclass(frozen=True)
class RegraClassificacao:
    """Regra negativa compilada a partir do dicionário de dados.

    O registro permanece apto por padrão. A regra somente produz uma ocorrência
    quando a condição de disparo é satisfeita, encaminhando o registro para a
    aba definida em ``aba_destino``.
    """

    campo: str
    condicao: str
    valor_esperado: Optional[str]
    aba_destino: str
    mensagem_reprovacao: str
    prioridade: int = 100
    interromper_avaliacao_campo: bool = False
    texto_origem: str = ""


def _normalizar_texto(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or "").strip())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", texto).strip().upper()


def _normalizar_coluna(valor: Any) -> str:
    texto = _normalizar_texto(valor)
    return re.sub(r"[^A-Z0-9]+", "_", texto).strip("_")


def _valor_vazio(valor: Any) -> bool:
    if valor is None:
        return True
    try:
        if pd.isna(valor):
            return True
    except Exception:
        pass
    return _normalizar_texto(valor) in {"", "NAN", "NAT", "NONE", "NAO INFORMADO", "-"}


def _data_valida(valor: Any) -> bool:
    if _valor_vazio(valor):
        return False
    data = pd.to_datetime(valor, dayfirst=True, errors="coerce")
    return not pd.isna(data)


def _data_normalizada(valor: Any) -> Optional[pd.Timestamp]:
    if _valor_vazio(valor):
        return None
    texto = str(valor).strip()
    # Datas da base SQLite são persistidas em ISO (aaaa-mm-dd). Aplicar
    # dayfirst=True nesse formato inverteria mês e dia em datas ambíguas.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", texto):
        data = pd.to_datetime(texto, format="%Y-%m-%d", errors="coerce")
    else:
        data = pd.to_datetime(valor, dayfirst=True, errors="coerce")
    if pd.isna(data):
        return None
    return pd.Timestamp(data).normalize()


def _encontrar_coluna(df: pd.DataFrame, aliases: Sequence[str]) -> Optional[str]:
    mapa = {_normalizar_coluna(col): col for col in df.columns}
    for alias in aliases:
        chave = _normalizar_coluna(alias)
        if chave in mapa:
            return mapa[chave]
    return None


def _obter_valor(row: pd.Series, aliases: Sequence[str], padrao: Any = "") -> Any:
    mapa = {_normalizar_coluna(col): col for col in row.index}
    for alias in aliases:
        original = mapa.get(_normalizar_coluna(alias))
        if original is not None:
            return row.get(original, padrao)
    return padrao


def carregar_regras_dicionario(
    caminho: Optional[Path | str] = None,
) -> pd.DataFrame:
    garantir_estrutura()
    caminho = Path(caminho or ARQUIVO_DICIONARIO_PATH)
    if not caminho.exists():
        raise FileNotFoundError(f"Dicionário de dados não localizado: {caminho}")
    df = pd.read_excel(caminho, sheet_name="Dicionário de Dados", dtype=object)
    colunas = {_normalizar_coluna(c): c for c in df.columns}
    campo = colunas.get("CAMPO")
    analise = next(
        (
            original
            for chave, original in colunas.items()
            if "ANALISE_CADASTRO" in chave or "ANALISE" in chave and "RESULTADO" in chave
        ),
        None,
    )
    if not campo or not analise:
        raise ValueError("A planilha do dicionário não possui as colunas Campo e Análise.")
    regras = df[[campo, analise]].copy()
    regras.columns = ["Campo", "Analise"]
    regras = regras.dropna(subset=["Campo"]).reset_index(drop=True)
    return regras


def _extrair_valor_entre_aspas(texto: str) -> Optional[str]:
    correspondencia = re.search(r'["“”\']\s*([^"“”\']+?)\s*["“”\']', str(texto or ""))
    if not correspondencia:
        return None
    return correspondencia.group(1).strip()


def _detectar_aba_destino(texto: str) -> Optional[str]:
    normalizado = _normalizar_texto(texto)
    if "PENDENTE PARA CADASTRO" in normalizado:
        return ABA_PENDENTE
    if "REALIZAR CORRECAO" in normalizado:
        return ABA_CORRECAO
    return None


def _mensagem_regra(
    campo: str,
    condicao: str,
    valor_esperado: Optional[str],
    aba_destino: str,
) -> str:
    esperado = str(valor_esperado or "").strip()
    if campo == "Situacao Débito":
        if aba_destino == ABA_PENDENTE:
            return "Situação do débito: Quitado."
        return "Situação do débito deve ser 'Em Aberto'; valor recebido: {valor}."
    if campo in {"Complemento1", "Complemento2"}:
        return f"{campo}: valor ausente ou não mapeado."
    if campo == "Supervisor":
        return "Supervisor não identificado para a equipe."
    if condicao == "DATA_INVALIDA":
        return f"{campo}: data obrigatória ausente ou inválida."
    if condicao == "DIFERENTE":
        return f"{campo}: esperado '{esperado}', recebido '{{valor}}'."
    if condicao == "IGUAL":
        return f"{campo}: o valor '{{valor}}' direciona o registro para '{aba_destino}'."
    return f"{campo}: regra do dicionário não atendida; valor recebido '{{valor}}'."


def _compilar_regras_campo(campo: str, analise: str) -> List[RegraClassificacao]:
    """Converte o texto do dicionário em regras explícitas e auditáveis.

    Cada regra registra campo, condição, valor esperado, aba de destino e
    mensagem de reprovação. Regras positivas que apenas confirmam a aba Apto
    não são necessárias, pois Apto é o resultado padrão quando nenhuma regra
    negativa é disparada.
    """
    campo = str(campo or "").strip()
    analise = str(analise or "").strip()
    analise_norm = _normalizar_texto(analise)
    if not campo or not analise_norm or "SEM ANALISE" in analise_norm:
        return []

    # Esta instrução é uma transformação anterior à classificação, não uma
    # regra de destino. A limpeza é executada por _aplicar_limpeza_defesa().
    if "APAGAR VALOR" in analise_norm and "DEFESA DATA PROTOCOLO" in analise_norm:
        return []

    # Regra especial porque o dicionário possui dois destinos e Quitado deve
    # prevalecer sobre a regra genérica "diferente de Em Aberto".
    if _normalizar_coluna(campo) == _normalizar_coluna("Situacao Débito"):
        return [
            RegraClassificacao(
                campo=campo,
                condicao="IGUAL",
                valor_esperado="Quitado",
                aba_destino=ABA_PENDENTE,
                mensagem_reprovacao="Situação do débito: Quitado.",
                prioridade=10,
                interromper_avaliacao_campo=True,
                texto_origem=analise,
            ),
            RegraClassificacao(
                campo=campo,
                condicao="DIFERENTE",
                valor_esperado="Em Aberto",
                aba_destino=ABA_CORRECAO,
                mensagem_reprovacao="Situação do débito deve ser 'Em Aberto'; valor recebido: {valor}.",
                prioridade=20,
                texto_origem=analise,
            ),
        ]

    # O texto do Supervisor descreve a condição positiva e usa "do contrário"
    # para a correção, por isso a regra negativa precisa ser explicitada.
    if _normalizar_coluna(campo) == _normalizar_coluna("Supervisor"):
        return [
            RegraClassificacao(
                campo=campo,
                condicao="SUPERVISOR_INVALIDO",
                valor_esperado="Supervisor preenchido e mapeado",
                aba_destino=ABA_CORRECAO,
                mensagem_reprovacao="Supervisor não identificado para a equipe.",
                prioridade=100,
                texto_origem=analise,
            )
        ]

    regras: List[RegraClassificacao] = []
    linhas = [linha.strip() for linha in re.split(r"[\r\n]+", analise) if linha.strip()]
    for linha in linhas:
        aba_destino = _detectar_aba_destino(linha)
        if aba_destino not in {ABA_CORRECAO, ABA_PENDENTE}:
            continue

        linha_norm = _normalizar_texto(linha)
        valor_esperado = _extrair_valor_entre_aspas(linha)
        if not valor_esperado:
            continue

        if _normalizar_texto(valor_esperado) == "DD/MM/AAAA":
            condicao = "DATA_INVALIDA"
        elif "DIFERENTE DE" in linha_norm:
            condicao = "DIFERENTE"
        elif "IGUAL A" in linha_norm:
            condicao = "IGUAL"
        else:
            continue

        # Complementos vazios também não podem avançar, mesmo que o texto do
        # dicionário cite nominalmente apenas NÃO MAPEADO.
        if campo in {"Complemento1", "Complemento2"} and condicao == "IGUAL":
            condicao = "VAZIO_OU_IGUAL"

        regras.append(
            RegraClassificacao(
                campo=campo,
                condicao=condicao,
                valor_esperado=valor_esperado,
                aba_destino=aba_destino,
                mensagem_reprovacao=_mensagem_regra(
                    campo,
                    condicao,
                    valor_esperado,
                    aba_destino,
                ),
                prioridade=50 if aba_destino == ABA_PENDENTE else 100,
                interromper_avaliacao_campo=aba_destino == ABA_PENDENTE,
                texto_origem=analise,
            )
        )

    return sorted(regras, key=lambda item: item.prioridade)


def compilar_regras_dicionario(
    caminho: Optional[Path | str] = None,
) -> List[RegraClassificacao]:
    """Carrega e compila todas as regras classificatórias do XLSX."""
    regras_df = carregar_regras_dicionario(caminho)
    compiladas: List[RegraClassificacao] = []
    for _, item in regras_df.iterrows():
        compiladas.extend(
            _compilar_regras_campo(
                str(item.get("Campo") or "").strip(),
                str(item.get("Analise") or "").strip(),
            )
        )
    return sorted(compiladas, key=lambda item: (item.campo, item.prioridade))


def _regra_dispara(regra: RegraClassificacao, valor: Any) -> bool:
    valor_norm = _normalizar_texto(valor)
    esperado_norm = _normalizar_texto(regra.valor_esperado)

    if regra.condicao == "DATA_INVALIDA":
        return not _data_valida(valor)
    if regra.condicao == "DIFERENTE":
        return valor_norm != esperado_norm
    if regra.condicao == "IGUAL":
        return valor_norm == esperado_norm
    if regra.condicao == "VAZIO_OU_IGUAL":
        # Regra específica do projeto: o caractere "-" é um valor válido
        # exclusivamente para Complemento2. Não alteramos _valor_vazio(), pois
        # o hífen deve continuar sendo considerado vazio nos demais campos.
        if (
            _normalizar_coluna(regra.campo) == _normalizar_coluna("Complemento2")
            and str(valor or "").strip() == "-"
        ):
            return False
        return _valor_vazio(valor) or valor_norm == esperado_norm
    if regra.condicao == "SUPERVISOR_INVALIDO":
        return (
            _valor_vazio(valor)
            or "VAZIO" in valor_norm
            or "NAO MAPEADO" in valor_norm
            or valor_norm == "NAN"
        )
    return False


def _formatar_mensagem_regra(regra: RegraClassificacao, valor: Any) -> str:
    valor_exibicao = "vazio" if _valor_vazio(valor) else str(valor).strip()
    try:
        return regra.mensagem_reprovacao.format(valor=valor_exibicao)
    except (KeyError, IndexError, ValueError):
        return regra.mensagem_reprovacao


def _avaliar_regras_campo(
    valor: Any,
    regras: Sequence[RegraClassificacao],
) -> List[Tuple[str, str]]:
    ocorrencias: List[Tuple[str, str]] = []
    for regra in sorted(regras, key=lambda item: item.prioridade):
        if not _regra_dispara(regra, valor):
            continue
        ocorrencias.append((regra.aba_destino, _formatar_mensagem_regra(regra, valor)))
        if regra.interromper_avaliacao_campo:
            break
    return ocorrencias


def _avaliar_regra_dicionario(campo: str, valor: Any, regra: str) -> Optional[str]:
    """Compatibilidade com chamadas antigas: retorna a primeira ocorrência."""
    compiladas = _compilar_regras_campo(campo, regra)
    ocorrencias = _avaliar_regras_campo(valor, compiladas)
    return ocorrencias[0][1] if ocorrencias else None


def _aplicar_limpeza_defesa(df: pd.DataFrame) -> pd.DataFrame:
    """Limpa os três campos de defesa antes de qualquer classificação.

    A transformação ocorre na cópia de trabalho e, portanto, reflete tanto a
    aba Apto quanto Correção, Pendente e Dados Tratados. Isso impede que valores
    residuais de julgamento/ciência influenciem etapas posteriores.
    """
    resultado = df.copy()
    protocolo = _encontrar_coluna(
        resultado,
        ["Defesa Data Protocolo", "DEFESA_PROTOCOLO"],
    )
    if not protocolo:
        return resultado

    julgamento = _encontrar_coluna(
        resultado,
        ["Defesa Data Julgamento", "DEFESA_JULGAMENTO"],
    )
    ciencia = _encontrar_coluna(
        resultado,
        ["Data Ciência Decisão Defesa", "DEFESA_CIENCIA"],
    )
    mascara_sem_protocolo = resultado[protocolo].map(_valor_vazio)
    for coluna in (protocolo, julgamento, ciencia):
        if coluna:
            resultado.loc[mascara_sem_protocolo, coluna] = ""
    return resultado


def _orientacao_pendente(texto: Any) -> bool:
    normalizado = _normalizar_texto(texto)
    indicadores = (
        "NAO CADASTRAR",
        "PRESCRITO",
        "PENDENTE",
    )
    return any(item in normalizado for item in indicadores)


def _validar_edital_por_numero(
    row: pd.Series,
    tipo: str,
    numero_edital: Any,
    repositorio: RepositorioEditaisAjustes,
) -> Tuple[List[str], str]:
    """Reproduz as fórmulas da planilha de validação de editais.

    O número do edital não é mais obtido do resultado do SIOR. Ele chega da
    base AUTO → EDITAL. A base ``Editais com ajustes`` só cria correção quando
    possui uma data esperada e ela diverge da data observada no registro.
    Edital inexistente na base de ajustes equivale a ``Ok - Sem Vício``.
    """
    tipo = str(tipo or "").upper()
    sufixo = "na" if tipo == "NA" else "np"
    numero_norm = normalizar_numero_edital(numero_edital)
    if not numero_norm:
        return [], f"Edital {tipo} não informado na base AUTO/Editais."

    base = repositorio.buscar(tipo, numero_norm)
    if not base:
        return [], f"Edital {tipo} {numero_norm}: Ok - Sem Vício (sem ajuste cadastrado)."

    publicacao = _obter_valor(row, ALIASES_EDITAIS[f"publicacao_{sufixo}"])
    vencimento = _obter_valor(row, ALIASES_EDITAIS[f"vencimento_{sufixo}"])
    esperado_publicacao = _data_normalizada(base.get("data_publicacao"))
    esperado_vencimento = _data_normalizada(base.get("data_vencimento"))
    atual_publicacao = _data_normalizada(publicacao)
    atual_vencimento = _data_normalizada(vencimento)

    correcoes: List[str] = []
    analises: List[str] = []

    if esperado_publicacao is None:
        analises.append("publicação: Ok - Sem Vício")
    elif esperado_publicacao == atual_publicacao:
        analises.append("publicação: Ok - Datas Iguais")
    else:
        analises.append("publicação: Datas Divergentes")
        correcoes.append(
            f"Edital {tipo} {numero_norm}: publicação divergente "
            f"(esperado {esperado_publicacao.strftime('%d/%m/%Y')}; "
            f"encontrado {atual_publicacao.strftime('%d/%m/%Y') if atual_publicacao is not None else 'vazio/inválido'})."
        )

    if esperado_vencimento is None:
        analises.append("vencimento: Ok - Sem Vício")
    elif esperado_vencimento == atual_vencimento:
        analises.append("vencimento: Ok - Datas Iguais")
    else:
        analises.append("vencimento: Datas Divergentes")
        correcoes.append(
            f"Edital {tipo} {numero_norm}: vencimento divergente "
            f"(esperado {esperado_vencimento.strftime('%d/%m/%Y')}; "
            f"encontrado {atual_vencimento.strftime('%d/%m/%Y') if atual_vencimento is not None else 'vazio/inválido'})."
        )

    orientacao = str(base.get("orientacao") or "").strip()
    if correcoes and orientacao:
        correcoes.append(f"Orientação do edital {tipo}: {orientacao}")

    return correcoes, f"Edital {tipo} {numero_norm}: " + "; ".join(analises)


def particionar_dados_cadastro(
    df: pd.DataFrame,
    repositorio_nups: Optional[RepositorioNupsCadastrados] = None,
    repositorio_editais: Optional[RepositorioEditaisAjustes] = None,
    repositorio_autos_editais: Optional[RepositorioAutosEditais] = None,
    caminho_dicionario: Optional[Path | str] = None,
) -> ResultadoTratamento:
    if df is None or df.empty:
        vazio = pd.DataFrame(columns=list(df.columns) if isinstance(df, pd.DataFrame) else [])
        return ResultadoTratamento(vazio, vazio.copy(), vazio.copy(), vazio.copy(), {
            "total": 0,
            "total_exportados": 0,
            "aptos": 0,
            "correcoes": 0,
            "pendentes": 0,
            "ignorados_nup_existente": 0,
        })

    repositorio_nups = repositorio_nups or RepositorioNupsCadastrados()
    repositorio_editais = repositorio_editais or RepositorioEditaisAjustes()
    repositorio_autos_editais = repositorio_autos_editais or RepositorioAutosEditais()

    # A limpeza prevista no dicionário deve anteceder toda validação e a
    # separação das abas. Assim, todas as saídas refletem exatamente os valores
    # que serão utilizados no cadastro.
    df_trabalho = _aplicar_limpeza_defesa(df)

    regras_compiladas = compilar_regras_dicionario(caminho_dicionario)
    regras_por_campo: Dict[str, List[RegraClassificacao]] = {}
    for regra in regras_compiladas:
        regras_por_campo.setdefault(regra.campo, []).append(regra)

    nup_col = _encontrar_coluna(df_trabalho, ["NUP Sapiens", "NUP"])
    nups_existentes = (
        repositorio_nups.existentes(df_trabalho[nup_col].tolist())
        if nup_col
        else set()
    )

    auto_col = _encontrar_coluna(df_trabalho, ALIASES_AUTO)
    autos_mapeados = (
        repositorio_autos_editais.buscar_varios(df_trabalho[auto_col].tolist())
        if auto_col
        else {}
    )

    classificados: List[Dict[str, Any]] = []
    ignorados_nup_existente = 0

    for _, row in df_trabalho.iterrows():
        registro = row.to_dict()
        correcoes: List[str] = []
        pendentes: List[str] = []

        nup = _obter_valor(row, ["NUP Sapiens", "NUP"])
        nup_norm = normalizar_nup(nup)

        # NUPs já cadastrados são descartados antes das regras do dicionário e
        # das consultas de editais. Eles não devem aparecer em Apto, Correção,
        # Pendente ou Dados Tratados, mas permanecem contabilizados no resumo.
        if nup_norm and nup_norm in nups_existentes:
            ignorados_nup_existente += 1
            continue

        if not nup_norm:
            pendentes.append("NUP ausente ou inválido; cadastro não pode ser executado.")

        # Todas as regras classificatórias são oriundas da coluna
        # "Analise Cadastro Resultado após preenchimento dos campos".
        for campo, regras_campo in regras_por_campo.items():
            valor = _obter_valor(row, [campo])
            for aba_destino, mensagem in _avaliar_regras_campo(valor, regras_campo):
                if aba_destino == ABA_PENDENTE:
                    pendentes.append(mensagem)
                elif aba_destino == ABA_CORRECAO:
                    correcoes.append(mensagem)

        auto = _obter_valor(row, ALIASES_AUTO)
        auto_norm = normalizar_auto(auto)
        mapeamento_edital = autos_mapeados.get(auto_norm) if auto_norm else None
        analises_editais: List[str] = []

        if not mapeamento_edital:
            registro[COLUNA_EDITAL_NA_BASE] = ""
            registro[COLUNA_EDITAL_NP_BASE] = ""
            registro[COLUNA_ANALISE_EDITAIS] = (
                "AUTO não localizado na base de apoio — sem restrição de edital."
            )
        else:
            numero_na = mapeamento_edital.get("edital_na") or ""
            numero_np = mapeamento_edital.get("edital_np") or ""
            registro[COLUNA_EDITAL_NA_BASE] = numero_na
            registro[COLUNA_EDITAL_NP_BASE] = numero_np

            for tipo, numero_edital in (("NA", numero_na), ("NP", numero_np)):
                if not normalizar_numero_edital(numero_edital):
                    analises_editais.append(
                        f"Edital {tipo} não informado para o AUTO {auto_norm}."
                    )
                    continue
                cor_edital, analise_edital = _validar_edital_por_numero(
                    row,
                    tipo,
                    numero_edital,
                    repositorio_editais,
                )
                correcoes.extend(cor_edital)
                analises_editais.append(analise_edital)

            registro[COLUNA_ANALISE_EDITAIS] = (
                " | ".join(analises_editais)
                if analises_editais
                else "AUTO localizado, sem edital NA/NP informado."
            )

        # Evita observações repetidas, mantendo a ordem de detecção.
        correcoes = list(dict.fromkeys(m for m in correcoes if m))
        pendentes = list(dict.fromkeys(m for m in pendentes if m))

        # Pendente tem precedência sobre Correção porque representa impedimento
        # de cadastro. Na ausência de qualquer ocorrência, o registro é Apto.
        if pendentes:
            classificacao = ABA_PENDENTE
            motivos = pendentes + correcoes
        elif correcoes:
            classificacao = ABA_CORRECAO
            motivos = correcoes
        else:
            classificacao = ABA_APTO
            motivos = []

        registro[COLUNA_CLASSIFICACAO] = classificacao
        registro[COLUNA_OBSERVACAO] = " | ".join(motivos)
        classificados.append(registro)

    if classificados:
        todos = pd.DataFrame(classificados)
        aptos = todos[todos[COLUNA_CLASSIFICACAO] == ABA_APTO].copy()
        correcoes = todos[todos[COLUNA_CLASSIFICACAO] == ABA_CORRECAO].copy()
        pendentes = todos[todos[COLUNA_CLASSIFICACAO] == ABA_PENDENTE].copy()
    else:
        # Garante um retorno estável quando todos os registros foram ignorados
        # por já existirem no banco local de NUPs.
        colunas_saida = list(df_trabalho.columns)
        for coluna_extra in (
            COLUNA_EDITAL_NA_BASE,
            COLUNA_EDITAL_NP_BASE,
            COLUNA_ANALISE_EDITAIS,
            COLUNA_CLASSIFICACAO,
            COLUNA_OBSERVACAO,
        ):
            if coluna_extra not in colunas_saida:
                colunas_saida.append(coluna_extra)
        todos = pd.DataFrame(columns=colunas_saida)
        aptos = todos.copy()
        correcoes = todos.copy()
        pendentes = todos.copy()

    return ResultadoTratamento(
        aptos=aptos.reset_index(drop=True),
        correcoes=correcoes.reset_index(drop=True),
        pendentes=pendentes.reset_index(drop=True),
        todos=todos.reset_index(drop=True),
        resumo={
            # Total efetivamente analisado inclui também os NUPs descartados.
            "total": len(df_trabalho),
            "total_exportados": len(todos),
            "aptos": len(aptos),
            "correcoes": len(correcoes),
            "pendentes": len(pendentes),
            "ignorados_nup_existente": ignorados_nup_existente,
        },
    )

def converter_aptos_para_molde(aptos: pd.DataFrame) -> pd.DataFrame:
    if aptos is None or aptos.empty:
        return pd.DataFrame(columns=COLUNAS_MOLDE_CADASTRO)
    saida: Dict[str, pd.Series] = {}
    for destino, aliases in MAPEAMENTO_MOLDE.items():
        coluna = _encontrar_coluna(aptos, aliases)
        if coluna:
            saida[destino] = aptos[coluna]
        else:
            padroes = {
                "CREDOR": "DNIT",
                "MODALIDADE": "AUTO DE INFRAÇÃO",
                "REGIONAL": "DNIT",
                "UNIDADE": "INFRA",
            }
            saida[destino] = pd.Series(
                [padroes.get(destino, "")] * len(aptos),
                index=aptos.index,
            )
    df = pd.DataFrame(saida, columns=COLUNAS_MOLDE_CADASTRO)

    # Normaliza datas para dd/mm/aaaa sem destruir valores inválidos que o validador deve apontar.
    colunas_data = [
        "VENCIMENTO", "MORA", "SELIC", "INFRACAO", "NOTIFICACAO",
        "CONSTITUICAO", "DECURSO", "POSTAGEM_NA", "POSTAGEM_NP",
        "DEFESA_PROTOCOLO", "DEFESA_JULGAMENTO", "DEFESA_CIENCIA",
    ]
    for coluna in colunas_data:
        if coluna in df.columns:
            def formatar(valor: Any) -> Any:
                if _valor_vazio(valor):
                    return ""
                data = pd.to_datetime(valor, dayfirst=True, errors="coerce")
                return pd.Timestamp(data).strftime("%d/%m/%Y") if not pd.isna(data) else valor
            df[coluna] = df[coluna].map(formatar)

    mascara_sem_protocolo = df["DEFESA_PROTOCOLO"].map(_valor_vazio)
    df.loc[mascara_sem_protocolo, ["DEFESA_PROTOCOLO", "DEFESA_JULGAMENTO", "DEFESA_CIENCIA"]] = ""
    return df.reset_index(drop=True)
