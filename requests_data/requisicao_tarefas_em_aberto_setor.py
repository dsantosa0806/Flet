# ==========================================================
# REQUISIÇÕES - SUPER SAPIENS
# TAREFAS EM ABERTO EM UM SETOR ATUALMENTE - DETALHADO
# ==========================================================
from __future__ import annotations

import base64
import json
import os
import re
import time
import unicodedata
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

import pandas as pd
import requests
from openpyxl import load_workbook


# ==========================================================
# CONFIGURAÇÕES
# ==========================================================
BACKEND = "https://supersapiensbackend.agu.gov.br"

URL_RELATORIO = (
    f"{BACKEND}/v1/administrativo/relatorio"
    "?populate=%5B%5D&context=%7B%7D"
)

TIPO_RELATORIO_TAREFAS_ABERTO_SETOR = 427

# Setores disponíveis na tela. Novos setores podem ser incluídos aqui.
SETORES_DISPONIVEIS: Dict[int, str] = {
    34430: "NÚCLEO DE COBRANÇA E RECUPERAÇÃO DE CRÉDITOS (COB)",
    54391: "MULTAS DE TRÂNSITO - SAPIENS DÍVIDA",
}

SETOR_ID_PADRAO = 34430
SETOR_NOME_PADRAO = SETORES_DISPONIVEIS[SETOR_ID_PADRAO]

UNIDADE_ID_PADRAO = 3541
UNIDADE_NOME_PADRAO = (
    "PROCURADORIA FEDERAL ESPECIALIZADA JUNTO AO "
    "DEPARTAMENTO NACIONAL DE INFRAESTRUTURA DE TRANSPORTES"
)

TIMEOUT_REQUEST = 60
TIMEOUT_DOWNLOAD = 180

TENTATIVAS_DOCUMENTO = 24
PAUSA_DOCUMENTO_SEGUNDOS = 5

LogFn = Optional[Callable[[str], None]]


# ==========================================================
# HELPERS
# ==========================================================
def _log(log: LogFn, mensagem: str) -> None:
    if log:
        log(mensagem)
    else:
        print(mensagem)


def _headers(token: str, content_type: Optional[str] = None) -> dict:
    headers = {
        "Accept": "application/json, text/plain, */*",
        "Authorization": f"Bearer {token}",
        "Origin": "https://supersapiens.agu.gov.br",
        "Referer": "https://supersapiens.agu.gov.br/",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/150.0.0.0 Safari/537.36"
        ),
    }

    if content_type:
        headers["Content-Type"] = content_type

    return headers


def criar_pasta_downloads(diretorio_downloads: str) -> None:
    os.makedirs(diretorio_downloads, exist_ok=True)


def obter_nome_setor(setor_id: int) -> str:
    return SETORES_DISPONIVEIS.get(int(setor_id), f"SETOR {int(setor_id)}")


def _sanitizar_nome_arquivo(nome: str) -> str:
    nome = str(nome or "").strip() or "relatorio.xlsx"
    nome = re.sub(r'[\\/:*?"<>|]+', "_", nome)
    nome = re.sub(r"\s+", " ", nome).strip()
    return nome


def _slug(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^A-Za-z0-9]+", "_", texto).strip("_")
    return texto[:90] or "SETOR"


def _extrair_usuario_id_do_token(token: str) -> Optional[int]:
    """Extrai o campo id do payload JWT somente para o fallback de consulta."""
    try:
        payload_b64 = token.split(".")[1]
        padding = "=" * (-len(payload_b64) % 4)
        payload_json = base64.urlsafe_b64decode(
            payload_b64 + padding
        ).decode("utf-8")
        payload = json.loads(payload_json)
        valor = payload.get("id")
        return int(valor) if valor is not None else None
    except Exception:
        return None


def _detalhe_resposta(resp: requests.Response) -> str:
    try:
        return json.dumps(resp.json(), ensure_ascii=False)
    except Exception:
        return (resp.text or "").strip()


def _fmt_numero(valor: int) -> str:
    return f"{int(valor):,}".replace(",", ".")


# ==========================================================
# GERAÇÃO DO RELATÓRIO
# ==========================================================
def montar_payload_tarefas_em_aberto_setor(
    setor_id: int = SETOR_ID_PADRAO,
) -> dict:
    """Monta o payload do relatório 427 para o setor selecionado."""
    return {
        "formato": "xlsx",
        "nomeRelatorio": None,
        "documento": None,
        "observacao": None,
        "tipoRelatorio": TIPO_RELATORIO_TAREFAS_ABERTO_SETOR,
        "parametros": json.dumps({
            "setor": {
                "name": "setor",
                "value": int(setor_id),
                "type": "entity",
                "class": "SuppCore\\AdministrativoBackend\\Entity\\Setor",
                "getter": "getNome",
            }
        }),
        "status": None,
        "generoRelatorio": {
            "nome": "OPERACIONAL",
            "descricao": "OPERACIONAL",
            "especiesRelatorios": None,
            "@type": "GeneroRelatorio",
            "@id": "/v1/administrativo/genero_relatorio/3",
            "@context": "/api/doc/#model-GeneroRelatorio",
            "ativo": True,
            "criadoEm": "2013-10-18T15:00:17",
            "atualizadoEm": "2013-10-18T15:00:17",
        },
        "especieRelatorio": {
            "nome": "TAREFAS",
            "ativo": True,
            "descricao": "TAREFA",
            "generoRelatorio": None,
            "@type": "EspecieRelatorio",
            "@id": "/v1/administrativo/especie_relatorio/2",
            "@context": "/api/doc/#model-EspecieRelatorio",
            "uuid": "94717970-fdf0-4494-b3ca-bfe3894e4f28",
            "criadoEm": "2013-11-05T11:33:23",
            "atualizadoEm": "2022-07-18T16:48:10",
        },
        "unidade": {
            "ativo": True,
            "sigla": "PFE-DNIT",
            "prefixoNUP": "00784",
            "sequenciaInicialNUP": 1,
            "apenasProtocolo": True,
            "numeracaoDocumentoUnidade": False,
            "apenasDistribuidor": False,
            "distribuicaoCentena": False,
            "prazoEqualizacao": 7,
            "divergenciaMaxima": 10,
            "apenasDistribuicaoAutomatica": True,
            "comPrevencaoRelativa": True,
            "hasChild": True,
            "@type": "setor",
            "@id": f"/v1/administrativo/setor/{UNIDADE_ID_PADRAO}",
            "@context": "/api/doc/#model-setor",
            "expansable": True,
            "nome": UNIDADE_NOME_PADRAO,
        },
    }


def gerar_relatorio_tarefas_em_aberto_setor(
    token: str,
    setor_id: int = SETOR_ID_PADRAO,
    setor_nome: Optional[str] = None,
    log: LogFn = None,
) -> Dict[str, Any]:
    setor_id = int(setor_id)
    setor_nome = setor_nome or obter_nome_setor(setor_id)

    _log(log, f"📤 Solicitando relatório do setor {setor_nome} ({setor_id})...")

    resp = requests.post(
        URL_RELATORIO,
        headers=_headers(token, content_type="text/plain"),
        data=json.dumps(montar_payload_tarefas_em_aberto_setor(setor_id)),
        timeout=TIMEOUT_REQUEST,
    )

    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Falha ao gerar relatório do setor {setor_id}. "
            f"HTTP {resp.status_code}: {_detalhe_resposta(resp)}"
        )

    dados = resp.json()
    id_relatorio = dados.get("id")

    if not id_relatorio:
        raise RuntimeError(f"Relatório criado sem ID na resposta: {dados}")

    _log(log, f"✅ Relatório solicitado. ID: {id_relatorio}")

    return {
        "id_relatorio": int(id_relatorio),
        "uuid": dados.get("uuid"),
        "criado_em": dados.get("criadoEm"),
        "setor_id": setor_id,
        "setor_nome": setor_nome,
        "resposta": dados,
    }


# ==========================================================
# CONSULTA DO RELATÓRIO / DOCUMENTO
# ==========================================================
def consultar_relatorio_por_id(
    token: str,
    id_relatorio: int,
    log: LogFn = None,
) -> Optional[dict]:
    url = (
        f"{BACKEND}/v1/administrativo/relatorio/{int(id_relatorio)}"
        "?populate=%5B%22documento%22,%22tipoRelatorio%22,"
        "%22vinculacoesEtiquetas%22,%22vinculacoesEtiquetas.etiqueta%22%5D"
        "&context=%7B%7D&order=%7B%7D"
    )

    try:
        resp = requests.get(
            url,
            headers=_headers(token),
            timeout=TIMEOUT_REQUEST,
        )
    except Exception as ex:
        _log(log, f"⚠️ Falha de conexão ao consultar relatório {id_relatorio}: {ex}")
        return None

    if resp.status_code != 200:
        _log(
            log,
            f"⚠️ Falha ao consultar relatório {id_relatorio}. HTTP {resp.status_code}",
        )
        return None

    try:
        return resp.json()
    except Exception as ex:
        _log(log, f"⚠️ JSON inválido no relatório {id_relatorio}: {ex}")
        return None


def listar_relatorios_recentes_usuario(
    token: str,
    usuario_id: int,
    limite: int = 20,
    log: LogFn = None,
) -> List[dict]:
    params = {
        "where": json.dumps({"criadoPor.id": f"eq:{int(usuario_id)}"}),
        "limit": int(limite),
        "offset": 0,
        "order": json.dumps({"id": "DESC"}),
        "populate": json.dumps([
            "documento",
            "tipoRelatorio",
            "vinculacoesEtiquetas",
            "vinculacoesEtiquetas.etiqueta",
        ]),
        "context": "{}",
    }

    try:
        resp = requests.get(
            f"{BACKEND}/v1/administrativo/relatorio",
            headers=_headers(token),
            params=params,
            timeout=TIMEOUT_REQUEST,
        )
    except Exception as ex:
        _log(log, f"⚠️ Falha de conexão ao listar relatórios recentes: {ex}")
        return []

    if resp.status_code != 200:
        _log(log, f"⚠️ Falha ao listar relatórios recentes. HTTP {resp.status_code}")
        return []

    try:
        dados = resp.json()
    except Exception:
        return []

    entidades = dados.get("entities") if isinstance(dados, dict) else dados
    return entidades if isinstance(entidades, list) else []


def aguardar_documento_relatorio(
    token: str,
    id_relatorio: int,
    log: LogFn = None,
    tentativas: int = TENTATIVAS_DOCUMENTO,
    espera_segundos: int = PAUSA_DOCUMENTO_SEGUNDOS,
) -> Optional[int]:
    usuario_id = _extrair_usuario_id_do_token(token)

    for tentativa in range(1, tentativas + 1):
        dados = consultar_relatorio_por_id(token, id_relatorio, log=log)

        if dados:
            documento = dados.get("documento")
            if isinstance(documento, dict) and documento.get("id"):
                doc_id = int(documento["id"])
                _log(log, f"✅ Documento vinculado encontrado. ID: {doc_id}")
                return doc_id

        if usuario_id:
            for item in listar_relatorios_recentes_usuario(
                token,
                usuario_id,
                limite=20,
                log=log,
            ):
                if int(item.get("id") or 0) != int(id_relatorio):
                    continue
                documento = item.get("documento")
                if isinstance(documento, dict) and documento.get("id"):
                    doc_id = int(documento["id"])
                    _log(log, f"✅ Documento localizado pela listagem recente. ID: {doc_id}")
                    return doc_id

        _log(
            log,
            f"⏳ Relatório {id_relatorio} ainda em processamento "
            f"({tentativa}/{tentativas}). Aguardando {espera_segundos}s...",
        )
        time.sleep(espera_segundos)

    return None


# ==========================================================
# COMPONENTE DIGITAL
# ==========================================================
def obter_componente_digital_do_documento(
    token: str,
    id_documento: int,
    log: LogFn = None,
    tentativas: int = TENTATIVAS_DOCUMENTO,
    espera_segundos: int = PAUSA_DOCUMENTO_SEGUNDOS,
) -> Optional[int]:
    url = (
        f"{BACKEND}/v1/administrativo/documento/{int(id_documento)}"
        "?populate=%5B%22componentesDigitais%22%5D&context=%7B%7D"
    )

    for tentativa in range(1, tentativas + 1):
        try:
            resp = requests.get(
                url,
                headers=_headers(token),
                timeout=TIMEOUT_REQUEST,
            )
        except Exception as ex:
            _log(log, f"⚠️ Falha de conexão no documento {id_documento}: {ex}")
            time.sleep(espera_segundos)
            continue

        if resp.status_code == 200:
            try:
                dados = resp.json()
                componentes = dados.get("componentesDigitais") or []
                if isinstance(componentes, list) and componentes:
                    comp_id = componentes[0].get("id")
                    if comp_id:
                        comp_id = int(comp_id)
                        _log(log, f"✅ Componente digital localizado. ID: {comp_id}")
                        return comp_id
            except Exception as ex:
                _log(log, f"⚠️ Erro ao interpretar documento {id_documento}: {ex}")
        else:
            _log(log, f"⚠️ Documento {id_documento}: HTTP {resp.status_code}")

        _log(
            log,
            f"⏳ Documento {id_documento} ainda sem componente digital "
            f"({tentativa}/{tentativas}). Aguardando {espera_segundos}s...",
        )
        time.sleep(espera_segundos)

    return None


# ==========================================================
# DOWNLOAD
# ==========================================================
def baixar_componente_digital(
    token: str,
    comp_id: int,
    diretorio_downloads: str,
    setor_id: int,
    setor_nome: str,
    id_relatorio: int,
    log: LogFn = None,
) -> str:
    criar_pasta_downloads(diretorio_downloads)

    url = (
        f"{BACKEND}/v1/administrativo/componente_digital/{int(comp_id)}/download"
        "?context=%7B%7D&populate=%5B%5D"
    )

    _log(log, f"📥 Baixando componente digital {comp_id}...")

    resp = requests.get(
        url,
        headers=_headers(token),
        timeout=TIMEOUT_DOWNLOAD,
    )

    if resp.status_code != 200:
        raise RuntimeError(
            f"Erro ao baixar componente {comp_id}. "
            f"HTTP {resp.status_code}: {_detalhe_resposta(resp)}"
        )

    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    base_nome = (
        f"Tarefas_Em_Aberto_{_slug(setor_nome)}_{int(setor_id)}_"
        f"R{int(id_relatorio)}_C{int(comp_id)}_{timestamp}"
    )

    content_type = (resp.headers.get("Content-Type") or "").lower()

    if "json" in content_type:
        dados = resp.json()
        conteudo = dados.get("conteudo") or ""

        if not conteudo:
            raise RuntimeError(f"Componente {comp_id} retornou JSON sem conteúdo.")

        if "base64," in conteudo:
            prefixo, conteudo = conteudo.split("base64,", 1)
        else:
            prefixo = ""

        nome_original = _sanitizar_nome_arquivo(dados.get("fileName") or "")
        extensao = os.path.splitext(nome_original)[1].lower() or ".xlsx"

        if "spreadsheet" in prefixo or "excel" in prefixo:
            extensao = ".xlsx"

        caminho = os.path.join(diretorio_downloads, base_nome + extensao)

        try:
            bytes_arquivo = base64.b64decode(conteudo, validate=True)
        except Exception as ex:
            raise RuntimeError(f"Base64 inválido no componente {comp_id}: {ex}") from ex

        with open(caminho, "wb") as arquivo:
            arquivo.write(bytes_arquivo)
    else:
        extensao = ".xlsx"
        content_disposition = resp.headers.get("Content-Disposition") or ""
        encontrado = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';]+)', content_disposition)
        if encontrado:
            extensao_cd = os.path.splitext(encontrado.group(1))[1].lower()
            if extensao_cd:
                extensao = extensao_cd

        caminho = os.path.join(diretorio_downloads, base_nome + extensao)
        with open(caminho, "wb") as arquivo:
            arquivo.write(resp.content)

    if not os.path.exists(caminho) or os.path.getsize(caminho) == 0:
        raise RuntimeError(f"O arquivo baixado do componente {comp_id} ficou vazio.")

    _log(log, f"✅ XLSX salvo em: {caminho}")
    return caminho


# ==========================================================
# EXTRAÇÃO INTEGRAL DO XLSX PARA CSV
# ==========================================================
def _normalizar_cabecalho(valor: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(valor or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = texto.strip().lower()
    texto = re.sub(r"[^a-z0-9]+", "_", texto).strip("_")
    return texto


def _texto_celula(valor: Any) -> str:
    if valor is None:
        return ""
    if isinstance(valor, datetime):
        return valor.strftime("%d/%m/%Y %H:%M:%S")
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


def _normalizar_id(valor: Any) -> str:
    texto = _texto_celula(valor)
    return texto[:-2] if texto.endswith(".0") and texto[:-2].isdigit() else texto


def _normalizar_nup(valor: Any) -> str:
    texto = _texto_celula(valor)
    if texto.endswith(".0") and texto[:-2].isdigit():
        texto = texto[:-2]
    digitos = re.sub(r"\D", "", texto)
    if digitos:
        return digitos.zfill(17) if len(digitos) <= 17 else digitos
    return texto


def _formatar_nup(nup: str) -> str:
    digitos = re.sub(r"\D", "", str(nup or ""))
    if len(digitos) == 17:
        return f"{digitos[:5]}.{digitos[5:11]}/{digitos[11:15]}-{digitos[15:]}"
    return str(nup or "")


def _localizar_linha_cabecalho(ws) -> tuple[int, Dict[str, int]]:
    aliases = {
        "id": "Id",
        "nup": "NUP",
        "nome": "Nome",
        "inicio_prazo": "Inicio_prazo",
        "inicio_do_prazo": "Inicio_prazo",
        "final_prazo": "Final_prazo",
        "fim_prazo": "Final_prazo",
        "final_do_prazo": "Final_prazo",
        "especie": "Especie",
    }

    limite = min(ws.max_row, 40)
    for numero_linha, linha in enumerate(
        ws.iter_rows(min_row=1, max_row=limite, values_only=True),
        start=1,
    ):
        mapa: Dict[str, int] = {}
        for indice, valor in enumerate(linha):
            nome = aliases.get(_normalizar_cabecalho(valor))
            if nome and nome not in mapa:
                mapa[nome] = indice

        if {"Id", "NUP", "Nome", "Especie"}.issubset(mapa):
            return numero_linha, mapa

    raise RuntimeError(
        "Não foi possível localizar o cabeçalho do relatório. "
        "Esperado: Id, NUP, Nome, Inicio_prazo, Final_prazo e Especie."
    )


def _ler_setor_do_xlsx(ws) -> str:
    for linha in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 20), values_only=True):
        for valor in linha:
            texto = _texto_celula(valor)
            if texto.lower().startswith("setor:"):
                return texto.split(":", 1)[1].strip()
    return ""


def extrair_relatorio_tarefas_para_csv(
    caminho_xlsx: str,
    caminho_csv: str,
    setor_id: int,
    setor_nome: str,
    id_relatorio: int,
    id_documento: int,
    id_componente: int,
    log: LogFn = None,
) -> Dict[str, Any]:
    """
    Lê todas as linhas úteis do XLSX, sem paginação e sem deduplicação.

    A validação final relê o CSV e compara a quantidade, o primeiro registro e
    o último registro com a extração realizada em memória.
    """
    if not os.path.exists(caminho_xlsx):
        raise FileNotFoundError(f"XLSX não encontrado: {caminho_xlsx}")

    os.makedirs(os.path.dirname(caminho_csv) or ".", exist_ok=True)

    _log(log, f"🔎 Lendo integralmente o XLSX: {os.path.basename(caminho_xlsx)}")

    workbook = load_workbook(
        caminho_xlsx,
        read_only=True,
        data_only=True,
    )

    try:
        ws = workbook[workbook.sheetnames[0]]
        linha_cabecalho, mapa = _localizar_linha_cabecalho(ws)
        setor_detectado = _ler_setor_do_xlsx(ws)

        registros: List[dict] = []
        linhas_fonte_validas = 0

        for numero_linha, linha in enumerate(
            ws.iter_rows(min_row=linha_cabecalho + 1, values_only=True),
            start=linha_cabecalho + 1,
        ):
            def valor_coluna(nome: str) -> Any:
                indice = mapa.get(nome)
                if indice is None or indice >= len(linha):
                    return None
                return linha[indice]

            id_tarefa = _normalizar_id(valor_coluna("Id"))
            nup = _normalizar_nup(valor_coluna("NUP"))
            nome = _texto_celula(valor_coluna("Nome"))
            inicio = _texto_celula(valor_coluna("Inicio_prazo"))
            final = _texto_celula(valor_coluna("Final_prazo"))
            especie = _texto_celula(valor_coluna("Especie"))

            # Rodapés e linhas totalmente vazias não são registros de tarefa.
            if not any((id_tarefa, nup, nome, inicio, final, especie)):
                continue

            # Uma tarefa válida precisa conter ao menos o ID ou o NUP.
            if not id_tarefa and not nup:
                continue

            linhas_fonte_validas += 1
            registros.append({
                "Id": id_tarefa,
                "NUP": nup,
                "NUP_Formatado": _formatar_nup(nup),
                "Nome": nome,
                "Inicio_prazo": inicio,
                "Final_prazo": final,
                "Especie": especie,
                "SetorId": str(int(setor_id)),
                "Setor": setor_nome or setor_detectado,
                "RelatorioId": str(int(id_relatorio)),
                "DocumentoId": str(int(id_documento)),
                "ComponenteDigitalId": str(int(id_componente)),
                "LinhaOrigemXLSX": str(numero_linha),
                "ArquivoOrigem": os.path.basename(caminho_xlsx),
            })
    finally:
        workbook.close()

    if not registros:
        raise RuntimeError("O XLSX foi baixado, mas nenhuma tarefa válida foi encontrada.")

    if len(registros) != linhas_fonte_validas:
        raise RuntimeError(
            "Falha de integridade na extração: a quantidade de registros lidos "
            "não coincide com as linhas válidas do XLSX."
        )

    df = pd.DataFrame(registros)
    df.to_csv(
        caminho_csv,
        index=False,
        sep=";",
        encoding="utf-8-sig",
    )

    # Validação física do arquivo salvo.
    df_validacao = pd.read_csv(
        caminho_csv,
        sep=";",
        dtype=str,
        encoding="utf-8-sig",
        keep_default_na=False,
    )

    if len(df_validacao) != len(df):
        raise RuntimeError(
            f"CSV incompleto: extraídos {len(df)} registros, "
            f"mas o arquivo salvo contém {len(df_validacao)}."
        )

    for indice in (0, len(df) - 1):
        if (
            str(df_validacao.iloc[indice]["Id"]) != str(df.iloc[indice]["Id"])
            or str(df_validacao.iloc[indice]["NUP"]) != str(df.iloc[indice]["NUP"])
        ):
            raise RuntimeError(
                "Falha de integridade: o primeiro ou o último registro do CSV "
                "não coincide com o XLSX."
            )

    _log(
        log,
        f"✅ CSV validado com {_fmt_numero(len(df))} tarefas, sem limitação de linhas.",
    )
    _log(log, f"📁 CSV salvo em: {caminho_csv}")

    return {
        "arquivo_csv": caminho_csv,
        "quantidade_registros": len(df),
        "linha_cabecalho": linha_cabecalho,
        "setor_detectado": setor_detectado,
        "primeiro_id": str(df.iloc[0]["Id"]),
        "ultimo_id": str(df.iloc[-1]["Id"]),
    }


def listar_especies_tarefas_csv(
    caminho_csv: str,
    log: LogFn = None,
) -> List[Dict[str, Any]]:
    """
    Retorna as espécies existentes no CSV e a quantidade de tarefas de cada uma.

    O valor original da coluna ``Especie`` é preservado para que o filtro da
    varredura use exatamente os dados extraídos do relatório.
    """
    if not caminho_csv or not os.path.exists(caminho_csv):
        raise FileNotFoundError(f"CSV de tarefas não encontrado: {caminho_csv}")

    df = pd.read_csv(
        caminho_csv,
        sep=";",
        dtype=str,
        encoding="utf-8-sig",
        keep_default_na=False,
        usecols=lambda coluna: str(coluna).strip() == "Especie",
    )

    if "Especie" not in df.columns:
        raise ValueError("O CSV não possui a coluna obrigatória 'Especie'.")

    especies = df["Especie"].astype(str).str.strip()
    contagens = especies.value_counts(dropna=False).to_dict()

    itens = [
        {
            "especie": especie,
            "descricao": especie or "(SEM ESPÉCIE INFORMADA)",
            "quantidade": int(quantidade),
        }
        for especie, quantidade in contagens.items()
    ]
    itens.sort(key=lambda item: item["descricao"].casefold())

    _log(
        log,
        f"📋 {len(itens)} espécies identificadas em {_fmt_numero(len(df))} tarefas.",
    )
    return itens


def consolidar_csvs_tarefas(
    arquivos_csv: List[str],
    caminho_saida: str,
    log: LogFn = None,
) -> Dict[str, Any]:
    arquivos_validos = [c for c in arquivos_csv if c and os.path.exists(c)]
    if not arquivos_validos:
        raise RuntimeError("Nenhum CSV válido foi informado para consolidação.")

    partes: List[pd.DataFrame] = []
    total_esperado = 0

    for caminho in arquivos_validos:
        parte = pd.read_csv(
            caminho,
            sep=";",
            dtype=str,
            encoding="utf-8-sig",
            keep_default_na=False,
        )
        total_esperado += len(parte)
        partes.append(parte)

    consolidado = pd.concat(partes, ignore_index=True)
    os.makedirs(os.path.dirname(caminho_saida) or ".", exist_ok=True)
    consolidado.to_csv(
        caminho_saida,
        index=False,
        sep=";",
        encoding="utf-8-sig",
    )

    validacao = pd.read_csv(
        caminho_saida,
        sep=";",
        dtype=str,
        encoding="utf-8-sig",
        keep_default_na=False,
    )

    if len(validacao) != total_esperado:
        raise RuntimeError(
            f"Consolidação incompleta: esperado {total_esperado}, "
            f"salvo {len(validacao)}."
        )

    _log(
        log,
        f"✅ CSV consolidado validado com {_fmt_numero(len(validacao))} tarefas.",
    )

    return {
        "arquivo_csv": caminho_saida,
        "quantidade_registros": len(validacao),
        "quantidade_arquivos": len(arquivos_validos),
    }


# ==========================================================
# FLUXO COMPLETO
# ==========================================================
def executar_fluxo_tarefas_em_aberto_setor(
    token: str,
    diretorio_downloads: str,
    setor_id: int = SETOR_ID_PADRAO,
    setor_nome: Optional[str] = None,
    diretorio_csv: Optional[str] = None,
    gerar_csv: bool = True,
    log: LogFn = None,
) -> Dict[str, Any]:
    """
    Fluxo completo:
    1. Gera o relatório 427;
    2. Aguarda documento e componente digital;
    3. Baixa o XLSX;
    4. Lê todas as linhas e gera CSV validado.
    """
    setor_id = int(setor_id)
    setor_nome = setor_nome or obter_nome_setor(setor_id)
    diretorio_csv = diretorio_csv or diretorio_downloads

    criar_pasta_downloads(diretorio_downloads)
    os.makedirs(diretorio_csv, exist_ok=True)

    relatorio = gerar_relatorio_tarefas_em_aberto_setor(
        token=token,
        setor_id=setor_id,
        setor_nome=setor_nome,
        log=log,
    )
    id_relatorio = int(relatorio["id_relatorio"])

    doc_id = aguardar_documento_relatorio(
        token=token,
        id_relatorio=id_relatorio,
        log=log,
    )
    if not doc_id:
        raise RuntimeError(
            f"Relatório {id_relatorio} não gerou documento dentro do tempo limite."
        )

    comp_id = obter_componente_digital_do_documento(
        token=token,
        id_documento=doc_id,
        log=log,
    )
    if not comp_id:
        raise RuntimeError(
            f"Documento {doc_id} não gerou componente digital dentro do tempo limite."
        )

    arquivo_xlsx = baixar_componente_digital(
        token=token,
        comp_id=comp_id,
        diretorio_downloads=diretorio_downloads,
        setor_id=setor_id,
        setor_nome=setor_nome,
        id_relatorio=id_relatorio,
        log=log,
    )

    resultado: Dict[str, Any] = {
        "setor_id": setor_id,
        "setor_nome": setor_nome,
        "id_relatorio": id_relatorio,
        "id_documento": int(doc_id),
        "id_componente": int(comp_id),
        "arquivo": arquivo_xlsx,  # compatibilidade com a aba anterior
        "arquivo_xlsx": arquivo_xlsx,
        "arquivo_csv": None,
        "quantidade_registros": 0,
    }

    if gerar_csv:
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        caminho_csv = os.path.join(
            diretorio_csv,
            f"Tarefas_Em_Aberto_{_slug(setor_nome)}_{setor_id}_{timestamp}.csv",
        )
        extracao = extrair_relatorio_tarefas_para_csv(
            caminho_xlsx=arquivo_xlsx,
            caminho_csv=caminho_csv,
            setor_id=setor_id,
            setor_nome=setor_nome,
            id_relatorio=id_relatorio,
            id_documento=doc_id,
            id_componente=comp_id,
            log=log,
        )
        resultado.update(extracao)

    return resultado
