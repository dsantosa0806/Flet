from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

from .paths import BANCO_AUDITORIA_PATH, garantir_estrutura


COLUNAS_AUDITORIA = [
    "DataHora",
    "ExecucaoID",
    "Etapa",
    "Evento",
    "Status",
    "Mensagem",
    "Quantidade",
    "DetalhesJSON",
]


class TrilhaAuditoriaIntegrada:
    def __init__(
        self,
        execucao_id: Optional[str] = None,
        db_path: Optional[Path | str] = None,
    ) -> None:
        garantir_estrutura()
        self.execucao_id = execucao_id or str(uuid.uuid4())
        self.db_path = Path(db_path or BANCO_AUDITORIA_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._eventos: List[Dict[str, Any]] = []
        self._inicializar()

    def _conectar(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _inicializar(self) -> None:
        with self._conectar() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS auditoria_integrada (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    data_hora TEXT NOT NULL,
                    execucao_id TEXT NOT NULL,
                    etapa TEXT NOT NULL,
                    evento TEXT NOT NULL,
                    status TEXT NOT NULL,
                    mensagem TEXT,
                    quantidade INTEGER,
                    detalhes_json TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_auditoria_execucao
                    ON auditoria_integrada(execucao_id, id);
                CREATE INDEX IF NOT EXISTS idx_auditoria_data
                    ON auditoria_integrada(data_hora);
                """
            )

    def registrar(
        self,
        etapa: str,
        evento: str,
        status: str,
        mensagem: str = "",
        quantidade: Optional[int] = None,
        detalhes: Optional[Dict[str, Any]] = None,
    ) -> None:
        data_hora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        detalhes_json = json.dumps(detalhes or {}, ensure_ascii=False, default=str)
        item = {
            "DataHora": data_hora,
            "ExecucaoID": self.execucao_id,
            "Etapa": str(etapa),
            "Evento": str(evento),
            "Status": str(status),
            "Mensagem": str(mensagem or ""),
            "Quantidade": quantidade if quantidade is not None else "",
            "DetalhesJSON": detalhes_json,
        }
        with self._lock:
            self._eventos.append(item)
            try:
                with self._conectar() as conn:
                    conn.execute(
                        """
                        INSERT INTO auditoria_integrada (
                            data_hora, execucao_id, etapa, evento, status,
                            mensagem, quantidade, detalhes_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            data_hora,
                            self.execucao_id,
                            etapa,
                            evento,
                            status,
                            mensagem,
                            quantidade,
                            detalhes_json,
                        ),
                    )
            except Exception:
                # A auditoria em disco não pode derrubar a automação.
                pass

    def dataframe(self) -> pd.DataFrame:
        with self._lock:
            return pd.DataFrame(list(self._eventos), columns=COLUNAS_AUDITORIA)
