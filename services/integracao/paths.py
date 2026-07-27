from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Dict

import config


def _path_config(nome: str, padrao: Path) -> Path:
    valor = os.getenv(nome) or getattr(config, nome, None)
    return Path(str(valor)) if valor else Path(padrao)


RPA_DATA_DIR = _path_config("RPA_DATA_DIR", Path(r"C:\RPA_data"))
INTEGRACAO_DATA_DIR = _path_config(
    "RPA_INTEGRACAO_DIR",
    RPA_DATA_DIR / "integracao_cadastramento",
)
REFERENCIAS_DIR = _path_config(
    "RPA_INTEGRACAO_REFERENCIAS_DIR",
    INTEGRACAO_DATA_DIR / "referencias",
)
BANCO_NUPS_PATH = _path_config(
    "RPA_INTEGRACAO_NUPS_DB",
    INTEGRACAO_DATA_DIR / "nups_cadastrados.sqlite3",
)
BANCO_EDITAIS_PATH = _path_config(
    "RPA_INTEGRACAO_EDITAIS_DB",
    INTEGRACAO_DATA_DIR / "editais_ajustes.sqlite3",
)
BANCO_AUTOS_EDITAIS_PATH = _path_config(
    "RPA_INTEGRACAO_AUTOS_EDITAIS_DB",
    INTEGRACAO_DATA_DIR / "autos_editais.sqlite3",
)
BANCO_AUDITORIA_PATH = _path_config(
    "RPA_INTEGRACAO_AUDITORIA_DB",
    INTEGRACAO_DATA_DIR / "auditoria_integrada.sqlite3",
)
ARQUIVO_DICIONARIO_PATH = _path_config(
    "RPA_INTEGRACAO_DICIONARIO_XLSX",
    REFERENCIAS_DIR / "dicionario_dados_analisys_Apos_dados_cadastro_SD.xlsx",
)
ARQUIVO_EDITAIS_PATH = _path_config(
    "RPA_INTEGRACAO_EDITAIS_XLSX",
    REFERENCIAS_DIR / "Verificacoes_Datas_dos_Editais_Copia.xlsx",
)


def resources_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "resources" / "integracao"


def garantir_estrutura() -> Dict[str, str]:
    INTEGRACAO_DATA_DIR.mkdir(parents=True, exist_ok=True)
    REFERENCIAS_DIR.mkdir(parents=True, exist_ok=True)

    origens = {
        ARQUIVO_DICIONARIO_PATH: resources_dir()
        / "dicionario_dados_analisys_Apos_dados_cadastro_SD.xlsx",
        ARQUIVO_EDITAIS_PATH: resources_dir()
        / "Verificacoes_Datas_dos_Editais_Copia.xlsx",
    }

    for destino, origem in origens.items():
        if not destino.exists():
            if not origem.exists():
                raise FileNotFoundError(
                    f"Arquivo de referência não localizado: {origem}"
                )
            destino.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origem, destino)

    return {
        "diretorio": str(INTEGRACAO_DATA_DIR),
        "referencias": str(REFERENCIAS_DIR),
        "banco_nups": str(BANCO_NUPS_PATH),
        "banco_editais": str(BANCO_EDITAIS_PATH),
        "banco_autos_editais": str(BANCO_AUTOS_EDITAIS_PATH),
        "banco_auditoria": str(BANCO_AUDITORIA_PATH),
        "dicionario": str(ARQUIVO_DICIONARIO_PATH),
        "editais_xlsx": str(ARQUIVO_EDITAIS_PATH),
    }
