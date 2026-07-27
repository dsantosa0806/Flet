from __future__ import annotations

import getpass
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from .favorites import FavoritesStore
from .history import HistoryStore
from .paths import DATA_DIR, FAVORITES_FILE, HISTORY_FILE, PREFERENCES_FILE
from .preferences import PreferencesStore
from .route_catalog import get_route


@dataclass
class ExecutionToken:
    destination: str
    title: str
    started_monotonic: float


class UserDataService:
    def __init__(self, profile: str, username: str | None = None) -> None:
        self.profile = str(profile or "TECNICO").upper()
        self.username = (username or getpass.getuser() or "usuario").strip().lower()
        self.session_id = str(uuid.uuid4())
        self.preferences_store = PreferencesStore()
        self.favorites_store = FavoritesStore()
        self.history_store = HistoryStore()

    @property
    def data_dir(self) -> str:
        return str(DATA_DIR)

    def preferences(self) -> dict[str, Any]:
        return self.preferences_store.get(self.username, self.profile)

    def update_preferences(self, **changes: Any) -> dict[str, Any]:
        result = self.preferences_store.update(self.username, self.profile, **changes)
        self.record(
            "preferencia_alterada",
            destination="Home_Configuracoes",
            status="sucesso",
            details={"campos": sorted(changes)},
        )
        return result

    def reset_preferences(self) -> dict[str, Any]:
        return self.preferences_store.reset_profile(self.username, self.profile)

    def favorites(self, allowed: Callable[[str], bool] | None = None) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for item in self.favorites_store.list(self.username, self.profile):
            destination = str(item.get("destino", ""))
            if allowed and not allowed(destination):
                continue
            route = get_route(destination)
            result.append({
                **item,
                "destino": destination,
                "titulo": route.title,
                "grupo": route.group,
                "icone": route.icon,
            })
        return result

    def toggle_favorite(self, destination: str) -> bool:
        destination = str(destination or "").strip()
        route = get_route(destination)
        # Permite favoritar telas institucionais adicionadas por patches mesmo
        # quando o catálogo de rotas instalado ainda não conhece a nova rota.
        if not route.favorite_allowed and destination not in {"Sobre", "ADMIN_Backlog"}:
            return False
        enabled = self.favorites_store.toggle(self.username, self.profile, destination)
        self.record(
            "favorito_adicionado" if enabled else "favorito_removido",
            destination=destination,
            status="sucesso",
        )
        return enabled

    def remove_favorite(self, destination: str) -> bool:
        removed = self.favorites_store.remove(self.username, self.profile, destination)
        if removed:
            self.record("favorito_removido", destination=destination, status="sucesso")
        return removed

    def is_favorite(self, destination: str) -> bool:
        return self.favorites_store.is_favorite(self.username, self.profile, destination)

    def record(
        self,
        event_type: str,
        *,
        destination: str | None = None,
        status: str | None = None,
        quantity: int | None = None,
        duration_ms: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        try:
            route = get_route(destination)
            self.history_store.record(
                session_id=self.session_id,
                username=self.username,
                profile=self.profile,
                event_type=event_type,
                destination=destination,
                title=route.title if destination else None,
                status=status,
                quantity=quantity,
                duration_ms=duration_ms,
                details=details,
            )
        except Exception as ex:
            # O histórico jamais pode impedir o funcionamento do RPA.
            print(f"Falha ao registrar histórico local: {ex}")

    def navigate(self, destination: str) -> None:
        self.record("navegacao", destination=destination, status="sucesso")
        try:
            self.preferences_store.update(
                self.username,
                self.profile,
                ultima_tela=destination,
            )
        except Exception:
            pass

    def begin_execution(self, destination: str) -> ExecutionToken:
        route = get_route(destination)
        self.record("execucao_iniciada", destination=destination, status="processando")
        return ExecutionToken(
            destination=destination,
            title=route.title,
            started_monotonic=time.monotonic(),
        )

    def end_execution(
        self,
        token: ExecutionToken | None,
        *,
        status: str = "sucesso",
        quantity: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        if not token:
            return
        duration_ms = int(max(0, time.monotonic() - token.started_monotonic) * 1000)
        self.record(
            "execucao_concluida",
            destination=token.destination,
            status=status,
            quantity=quantity,
            duration_ms=duration_ms,
            details=details,
        )

    def recent_destinations(self, limit: int | None = None, allowed: Callable[[str], bool] | None = None) -> list[dict[str, Any]]:
        preferences = self.preferences()
        limit = int(limit or preferences.get("quantidade_recentes", 8))
        result = []
        for item in self.history_store.recent_destinations(self.username, self.profile, limit=limit * 2):
            destination = str(item.get("destino", ""))
            if allowed and not allowed(destination):
                continue
            route = get_route(destination)
            result.append({
                **item,
                "destino": destination,
                "titulo": route.title,
                "grupo": route.group,
                "icone": route.icon,
            })
            if len(result) >= limit:
                break
        return result

    def events(self, limit: int = 100) -> list[dict[str, Any]]:
        return self.history_store.list_events(self.username, self.profile, limit=limit)

    def summary(self) -> dict[str, Any]:
        return self.history_store.summary_today(self.username, self.profile)

    def cleanup(self) -> None:
        preferences = self.preferences()
        self.history_store.cleanup(
            self.username,
            self.profile,
            retention_days=int(preferences.get("periodo_historico_dias", 90)),
            max_events=int(preferences.get("limite_eventos", 20000)),
        )

    def clear_history(self) -> None:
        self.history_store.clear_profile(self.username, self.profile)

    def clear_favorites(self) -> None:
        self.favorites_store.clear_profile(self.username, self.profile)

    def delete_preferences_file(self) -> None:
        self.preferences_store.delete_file()
        self.preferences_store.get(self.username, self.profile)

    def delete_favorites_file(self) -> None:
        self.favorites_store.delete_file()
        self.favorites_store.list(self.username, self.profile)

    def delete_history_file(self) -> None:
        self.history_store.delete_file()

    def delete_all_files(self) -> None:
        self.preferences_store.delete_file()
        self.favorites_store.delete_file()
        self.history_store.delete_file()
        self.preferences_store.get(self.username, self.profile)
        self.favorites_store.list(self.username, self.profile)

    def storage_info(self) -> dict[str, Any]:
        def size(path: str) -> int:
            try:
                return os.path.getsize(path)
            except Exception:
                return 0

        return {
            "diretorio": str(DATA_DIR),
            "preferencias_arquivo": str(PREFERENCES_FILE),
            "favoritos_arquivo": str(FAVORITES_FILE),
            "historico_arquivo": str(HISTORY_FILE),
            "preferencias_bytes": size(str(PREFERENCES_FILE)),
            "favoritos_bytes": size(str(FAVORITES_FILE)),
            "historico_bytes": self.history_store.file_size(),
            "favoritos_quantidade": len(self.favorites()),
        }
