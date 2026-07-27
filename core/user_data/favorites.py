from __future__ import annotations

from datetime import datetime
from typing import Any

from .json_store import AtomicJsonStore
from .paths import FAVORITES_FILE


SCHEMA_VERSION = 1


def _default_document() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "atualizado_em": datetime.now().isoformat(timespec="seconds"),
        "usuarios": {},
    }


class FavoritesStore:
    def __init__(self) -> None:
        self._store = AtomicJsonStore(FAVORITES_FILE, _default_document)

    @staticmethod
    def _keys(username: str, profile: str) -> tuple[str, str]:
        return (
            str(username or "usuario").strip().lower() or "usuario",
            str(profile or "TECNICO").strip().upper() or "TECNICO",
        )

    def list(self, username: str, profile: str) -> list[dict[str, Any]]:
        username, profile = self._keys(username, profile)
        document = self._store.read()
        items = (
            document.get("usuarios", {})
            .get(username, {})
            .get(profile, [])
        )
        if not isinstance(items, list):
            return []

        valid: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            destination = str(item.get("destino", "")).strip()
            if destination and destination not in seen:
                seen.add(destination)
                valid.append(item)
        return valid

    def is_favorite(self, username: str, profile: str, destination: str) -> bool:
        destination = str(destination or "").strip()
        return any(
            item.get("destino") == destination
            for item in self.list(username, profile)
        )

    def add(self, username: str, profile: str, destination: str) -> bool:
        username, profile = self._keys(username, profile)
        destination = str(destination or "").strip()
        if not destination:
            return False

        document = self._store.read()
        users = document.setdefault("usuarios", {})
        items = users.setdefault(username, {}).setdefault(profile, [])
        if not isinstance(items, list):
            items = []
            users[username][profile] = items

        if any(item.get("destino") == destination for item in items if isinstance(item, dict)):
            return False

        items.append({
            "destino": destination,
            "adicionado_em": datetime.now().isoformat(timespec="seconds"),
        })
        document["atualizado_em"] = datetime.now().isoformat(timespec="seconds")
        self._store.write(document)
        return True

    def remove(self, username: str, profile: str, destination: str) -> bool:
        username, profile = self._keys(username, profile)
        destination = str(destination or "").strip()
        document = self._store.read()
        users = document.setdefault("usuarios", {})
        items = users.setdefault(username, {}).setdefault(profile, [])
        if not isinstance(items, list):
            return False

        filtered = [
            item for item in items
            if not isinstance(item, dict) or item.get("destino") != destination
        ]
        changed = len(filtered) != len(items)
        if changed:
            users[username][profile] = filtered
            document["atualizado_em"] = datetime.now().isoformat(timespec="seconds")
            self._store.write(document)
        return changed

    def toggle(self, username: str, profile: str, destination: str) -> bool:
        if self.is_favorite(username, profile, destination):
            self.remove(username, profile, destination)
            return False
        self.add(username, profile, destination)
        return True

    def clear_profile(self, username: str, profile: str) -> None:
        username, profile = self._keys(username, profile)
        document = self._store.read()
        users = document.setdefault("usuarios", {})
        users.setdefault(username, {})[profile] = []
        document["atualizado_em"] = datetime.now().isoformat(timespec="seconds")
        self._store.write(document)

    def delete_file(self) -> None:
        self._store.delete()
