from __future__ import annotations

from copy import deepcopy
from datetime import datetime
from typing import Any

from .json_store import AtomicJsonStore
from .paths import PREFERENCES_FILE


SCHEMA_VERSION = 1

DEFAULT_PROFILE_PREFERENCES: dict[str, Any] = {
    "tema": "light",
    "abrir_ultima_tela": False,
    "ultima_tela": "Inicio",
    "quantidade_recentes": 8,
    "mostrar_estatisticas": True,
    "periodo_historico_dias": 90,
    "limite_eventos": 20000,
    "pagina_inicial": "Inicio",
}


def _default_document() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "atualizado_em": datetime.now().isoformat(timespec="seconds"),
        "usuarios": {},
    }


class PreferencesStore:
    def __init__(self) -> None:
        self._store = AtomicJsonStore(PREFERENCES_FILE, _default_document)

    @staticmethod
    def _keys(username: str, profile: str) -> tuple[str, str]:
        return (
            str(username or "usuario").strip().lower() or "usuario",
            str(profile or "TECNICO").strip().upper() or "TECNICO",
        )

    def get(self, username: str, profile: str) -> dict[str, Any]:
        username, profile = self._keys(username, profile)
        document = self._store.read()
        users = document.setdefault("usuarios", {})
        profile_data = users.setdefault(username, {}).setdefault(profile, {})

        merged = deepcopy(DEFAULT_PROFILE_PREFERENCES)
        if isinstance(profile_data, dict):
            merged.update(profile_data)

        # Corrige automaticamente preferências fora da faixa esperada.
        def safe_int(value, default, minimum, maximum):
            try:
                parsed = int(value)
            except (TypeError, ValueError):
                parsed = default
            return max(minimum, min(parsed, maximum))

        merged["tema"] = "dark" if merged.get("tema") == "dark" else "light"
        merged["quantidade_recentes"] = safe_int(merged.get("quantidade_recentes"), 8, 3, 30)
        merged["periodo_historico_dias"] = safe_int(merged.get("periodo_historico_dias"), 90, 1, 3650)
        merged["limite_eventos"] = safe_int(merged.get("limite_eventos"), 20000, 500, 500000)
        return merged

    def update(self, username: str, profile: str, **changes: Any) -> dict[str, Any]:
        username, profile = self._keys(username, profile)
        document = self._store.read()
        users = document.setdefault("usuarios", {})
        current = users.setdefault(username, {}).setdefault(profile, {})
        if not isinstance(current, dict):
            current = {}
            users[username][profile] = current

        allowed = set(DEFAULT_PROFILE_PREFERENCES)
        for key, value in changes.items():
            if key in allowed:
                current[key] = value

        document["schema_version"] = SCHEMA_VERSION
        document["atualizado_em"] = datetime.now().isoformat(timespec="seconds")
        self._store.write(document)
        return self.get(username, profile)

    def reset_profile(self, username: str, profile: str) -> dict[str, Any]:
        username, profile = self._keys(username, profile)
        document = self._store.read()
        users = document.setdefault("usuarios", {})
        users.setdefault(username, {})[profile] = deepcopy(DEFAULT_PROFILE_PREFERENCES)
        document["atualizado_em"] = datetime.now().isoformat(timespec="seconds")
        self._store.write(document)
        return self.get(username, profile)

    def delete_file(self) -> None:
        self._store.delete()
