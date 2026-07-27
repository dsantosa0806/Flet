from __future__ import annotations

import os
import re
import shutil
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from .paths import BANCO_NUPS_PATH, garantir_estrutura


def normalizar_nup(valor: Any) -> str:
    digitos = re.sub(r"\D", "", str(valor or ""))
    return digitos if len(digitos) == 17 else ""


def formatar_nup(valor: Any) -> str:
    digitos = normalizar_nup(valor)
    if not digitos:
        return str(valor or "").strip()
    return f"{digitos[:5]}.{digitos[5:11]}/{digitos[11:15]}-{digitos[15:]}"


class RepositorioNupsCadastrados:
    """SQLite preparado para milhões de NUPs, com chave primária indexada."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        garantir_estrutura()
        self.db_path = Path(db_path or BANCO_NUPS_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._inicializar()

    def _conectar(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _inicializar(self) -> None:
        with self._lock, self._conectar() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS nups_cadastrados (
                    nup_normalizado TEXT PRIMARY KEY,
                    nup_formatado TEXT NOT NULL,
                    credito_id INTEGER,
                    numero_credito TEXT,
                    numero_auto TEXT,
                    execucao_id TEXT,
                    origem TEXT NOT NULL DEFAULT 'CADASTRAMENTO_INTEGRADO',
                    cadastrado_em TEXT NOT NULL
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS idx_nups_cadastrado_em
                    ON nups_cadastrados(cadastrado_em);
                CREATE INDEX IF NOT EXISTS idx_nups_credito_id
                    ON nups_cadastrados(credito_id);
                """
            )

    def quantidade(self) -> int:
        with self._conectar() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM nups_cadastrados").fetchone()[0])

    def existentes(self, nups: Iterable[Any]) -> Set[str]:
        normalizados = sorted({normalizar_nup(n) for n in nups if normalizar_nup(n)})
        if not normalizados:
            return set()
        encontrados: Set[str] = set()
        with self._conectar() as conn:
            for inicio in range(0, len(normalizados), 800):
                lote = normalizados[inicio : inicio + 800]
                placeholders = ",".join("?" for _ in lote)
                sql = (
                    "SELECT nup_normalizado FROM nups_cadastrados "
                    f"WHERE nup_normalizado IN ({placeholders})"
                )
                encontrados.update(
                    row[0] for row in conn.execute(sql, lote).fetchall()
                )
        return encontrados

    def inserir_sucessos(
        self,
        registros: Iterable[Dict[str, Any]],
        execucao_id: str,
    ) -> Dict[str, int]:
        agora = datetime.now().isoformat(timespec="seconds")
        linhas: List[tuple] = []
        for item in registros:
            nup_normalizado = normalizar_nup(item.get("NUP"))
            if not nup_normalizado:
                continue
            linhas.append(
                (
                    nup_normalizado,
                    formatar_nup(nup_normalizado),
                    item.get("CreditoID"),
                    str(item.get("NumeroCredito") or ""),
                    str(item.get("NUMERO2") or item.get("NUMERO1") or ""),
                    execucao_id,
                    "CADASTRAMENTO_INTEGRADO",
                    agora,
                )
            )

        if not linhas:
            return {"recebidos": 0, "inseridos": 0, "ignorados": 0}

        with self._lock, self._conectar() as conn:
            antes = conn.total_changes
            conn.executemany(
                """
                INSERT OR IGNORE INTO nups_cadastrados (
                    nup_normalizado, nup_formatado, credito_id, numero_credito,
                    numero_auto, execucao_id, origem, cadastrado_em
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                linhas,
            )
            inseridos = conn.total_changes - antes

        return {
            "recebidos": len(linhas),
            "inseridos": int(inseridos),
            "ignorados": len(linhas) - int(inseridos),
        }

    def inserir_nups_importados(
        self,
        nups: Iterable[Any],
        origem: str = "IMPORTACAO_XLSX",
        execucao_id: str = "",
        cadastrado_em: Optional[str] = None,
    ) -> Dict[str, int]:
        """Insere uma base histórica de NUPs sem duplicar registros existentes.

        O método foi separado de ``inserir_sucessos`` porque a base histórica
        normalmente possui somente a coluna NUP. Metadados que não existem no
        arquivo são gravados em branco e podem permanecer assim.
        """
        agora = cadastrado_em or datetime.now().isoformat(timespec="seconds")
        origem_limpa = str(origem or "IMPORTACAO_XLSX").strip()[:80] or "IMPORTACAO_XLSX"
        execucao_limpa = str(execucao_id or "").strip()[:120]
        recebidos = 0
        invalidos = 0
        linhas: List[tuple] = []

        for valor in nups:
            recebidos += 1
            nup_normalizado = normalizar_nup(valor)
            if not nup_normalizado:
                invalidos += 1
                continue
            linhas.append(
                (
                    nup_normalizado,
                    formatar_nup(nup_normalizado),
                    None,
                    "",
                    "",
                    execucao_limpa,
                    origem_limpa,
                    agora,
                )
            )

        if not linhas:
            return {
                "recebidos": recebidos,
                "validos": 0,
                "invalidos": invalidos,
                "inseridos": 0,
                "ignorados": 0,
            }

        with self._lock, self._conectar() as conn:
            antes = conn.total_changes
            conn.executemany(
                """
                INSERT OR IGNORE INTO nups_cadastrados (
                    nup_normalizado, nup_formatado, credito_id, numero_credito,
                    numero_auto, execucao_id, origem, cadastrado_em
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                linhas,
            )
            inseridos = int(conn.total_changes - antes)

        validos = len(linhas)
        return {
            "recebidos": recebidos,
            "validos": validos,
            "invalidos": invalidos,
            "inseridos": inseridos,
            "ignorados": validos - inseridos,
        }

    def listar(self, limite: int = 100, busca: str = "") -> List[Dict[str, Any]]:
        limite = max(1, min(int(limite), 5000))
        params: List[Any] = []
        where = ""
        if str(busca or "").strip():
            termo = f"%{normalizar_nup(busca) or str(busca).strip()}%"
            where = "WHERE nup_normalizado LIKE ? OR nup_formatado LIKE ? OR numero_auto LIKE ?"
            params.extend([termo, termo, termo])
        params.append(limite)
        with self._conectar() as conn:
            rows = conn.execute(
                f"""
                SELECT nup_formatado, credito_id, numero_credito, numero_auto,
                       execucao_id, cadastrado_em
                FROM nups_cadastrados
                {where}
                ORDER BY cadastrado_em DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def backup(self, destino: Path | str) -> str:
        destino = Path(destino)
        destino.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            with self._conectar() as origem, sqlite3.connect(str(destino)) as alvo:
                origem.backup(alvo)
        return str(destino)

    def limpar(self) -> int:
        with self._lock, self._conectar() as conn:
            quantidade = int(conn.execute("SELECT COUNT(*) FROM nups_cadastrados").fetchone()[0])
            conn.execute("DELETE FROM nups_cadastrados")
            conn.commit()
            conn.execute("VACUUM")
        return quantidade
