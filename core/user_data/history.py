from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from .paths import HISTORY_FILE, history_sidecar_files


class HistoryStore:
    def __init__(self, path: Path = HISTORY_FILE) -> None:
        self.path = Path(path)
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

    def _ensure_schema(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS eventos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    data_hora TEXT NOT NULL,
                    session_id TEXT,
                    usuario TEXT NOT NULL,
                    perfil TEXT NOT NULL,
                    tipo TEXT NOT NULL,
                    destino TEXT,
                    titulo TEXT,
                    status TEXT,
                    quantidade INTEGER,
                    duracao_ms INTEGER,
                    detalhes_json TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_eventos_usuario_data
                    ON eventos(usuario, perfil, data_hora DESC);

                CREATE INDEX IF NOT EXISTS idx_eventos_destino
                    ON eventos(usuario, perfil, destino, data_hora DESC);

                CREATE INDEX IF NOT EXISTS idx_eventos_tipo
                    ON eventos(usuario, perfil, tipo, data_hora DESC);
                """
            )

    def record(
        self,
        *,
        session_id: str,
        username: str,
        profile: str,
        event_type: str,
        destination: str | None = None,
        title: str | None = None,
        status: str | None = None,
        quantity: int | None = None,
        duration_ms: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> int:
        payload = json.dumps(details or {}, ensure_ascii=False, separators=(",", ":"))
        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO eventos (
                    data_hora, session_id, usuario, perfil, tipo,
                    destino, titulo, status, quantidade, duracao_ms, detalhes_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    session_id,
                    username,
                    profile,
                    event_type,
                    destination,
                    title,
                    status,
                    quantity,
                    duration_ms,
                    payload,
                ),
            )
            return int(cursor.lastrowid)

    def list_events(
        self,
        username: str,
        profile: str,
        *,
        limit: int = 100,
        event_types: Iterable[str] | None = None,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 1000))
        params: list[Any] = [username, profile]
        where = "usuario = ? AND perfil = ?"

        event_types = list(event_types or [])
        if event_types:
            placeholders = ",".join("?" for _ in event_types)
            where += f" AND tipo IN ({placeholders})"
            params.extend(event_types)

        params.append(limit)
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT id, data_hora, tipo, destino, titulo, status,
                       quantidade, duracao_ms, detalhes_json
                FROM eventos
                WHERE {where}
                ORDER BY id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()

        return [self._row_to_dict(row) for row in rows]

    def recent_destinations(
        self,
        username: str,
        profile: str,
        *,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 30))
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT destino,
                       COALESCE(MAX(titulo), destino) AS titulo,
                       MAX(data_hora) AS ultima_data,
                       COUNT(*) AS acessos
                FROM eventos
                WHERE usuario = ?
                  AND perfil = ?
                  AND destino IS NOT NULL
                  AND destino <> ''
                  AND tipo IN ('navegacao', 'execucao_concluida')
                GROUP BY destino
                ORDER BY MAX(id) DESC
                LIMIT ?
                """,
                (username, profile, limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def summary_today(self, username: str, profile: str) -> dict[str, Any]:
        today = datetime.now().date().isoformat()
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT
                    COUNT(*) AS acoes,
                    SUM(CASE WHEN tipo = 'execucao_concluida' AND status = 'sucesso' THEN 1 ELSE 0 END) AS concluidas,
                    SUM(CASE WHEN status = 'erro' THEN 1 ELSE 0 END) AS erros,
                    SUM(CASE WHEN tipo = 'navegacao' THEN 1 ELSE 0 END) AS navegacoes
                FROM eventos
                WHERE usuario = ? AND perfil = ? AND substr(data_hora, 1, 10) = ?
                """,
                (username, profile, today),
            ).fetchone()

            most_used = connection.execute(
                """
                SELECT destino, COALESCE(MAX(titulo), destino) AS titulo, COUNT(*) AS total
                FROM eventos
                WHERE usuario = ? AND perfil = ? AND tipo = 'navegacao'
                  AND destino IS NOT NULL AND destino <> ''
                GROUP BY destino
                ORDER BY total DESC, MAX(id) DESC
                LIMIT 1
                """,
                (username, profile),
            ).fetchone()

        result = dict(row or {})
        result.update({
            "acoes": int(result.get("acoes") or 0),
            "concluidas": int(result.get("concluidas") or 0),
            "erros": int(result.get("erros") or 0),
            "navegacoes": int(result.get("navegacoes") or 0),
            "mais_usada_destino": most_used["destino"] if most_used else None,
            "mais_usada_titulo": most_used["titulo"] if most_used else None,
            "mais_usada_total": int(most_used["total"]) if most_used else 0,
        })
        return result

    def cleanup(self, username: str, profile: str, *, retention_days: int, max_events: int) -> None:
        retention_days = max(1, int(retention_days))
        max_events = max(500, int(max_events))
        cutoff = (datetime.now() - timedelta(days=retention_days)).isoformat(timespec="seconds")

        with self._connect() as connection:
            connection.execute(
                "DELETE FROM eventos WHERE usuario = ? AND perfil = ? AND data_hora < ?",
                (username, profile, cutoff),
            )
            connection.execute(
                """
                DELETE FROM eventos
                WHERE usuario = ? AND perfil = ?
                  AND id NOT IN (
                      SELECT id FROM eventos
                      WHERE usuario = ? AND perfil = ?
                      ORDER BY id DESC
                      LIMIT ?
                  )
                """,
                (username, profile, username, profile, max_events),
            )

    def clear_profile(self, username: str, profile: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM eventos WHERE usuario = ? AND perfil = ?",
                (username, profile),
            )

    def delete_file(self) -> None:
        for file_path in history_sidecar_files():
            try:
                file_path.unlink(missing_ok=True)
            except Exception:
                pass
        self._ensure_schema()

    def file_size(self) -> int:
        total = 0
        for file_path in history_sidecar_files():
            try:
                total += file_path.stat().st_size
            except Exception:
                pass
        return total

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        try:
            data["detalhes"] = json.loads(data.pop("detalhes_json") or "{}")
        except Exception:
            data["detalhes"] = {}
            data.pop("detalhes_json", None)
        return data
