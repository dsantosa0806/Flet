from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable


DEFAULT_WINDOWS_DATA_DIR = r"C:\RPA_data"


def _candidate_directories() -> Iterable[Path]:
    configured = os.getenv("RPA_DATA_DIR", "").strip()
    if not configured:
        try:
            import config
            configured = str(getattr(config, "RPA_DATA_DIR", "") or "").strip()
        except Exception:
            configured = ""
    if configured:
        yield Path(configured)

    if os.name == "nt":
        yield Path(DEFAULT_WINDOWS_DATA_DIR)
        local_app_data = os.getenv("LOCALAPPDATA", "").strip()
        if local_app_data:
            yield Path(local_app_data) / "RPA_Search_Data"
    else:
        # Facilita testes e execução fora do Windows sem criar um caminho
        # literal chamado C:\RPA_data dentro do diretório atual.
        yield Path.home() / ".rpa_search_data"


def resolve_data_dir() -> Path:
    last_error: Exception | None = None

    for candidate in _candidate_directories():
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return candidate
        except Exception as ex:  # pragma: no cover - depende do ambiente Windows
            last_error = ex

    raise OSError(
        "Não foi possível criar a pasta de dados locais da aplicação."
    ) from last_error


DATA_DIR = resolve_data_dir()
PREFERENCES_FILE = DATA_DIR / "preferencias.json"
FAVORITES_FILE = DATA_DIR / "favoritos.json"
HISTORY_FILE = DATA_DIR / "historico.db"


def history_sidecar_files() -> list[Path]:
    return [
        HISTORY_FILE,
        Path(str(HISTORY_FILE) + "-wal"),
        Path(str(HISTORY_FILE) + "-shm"),
    ]
