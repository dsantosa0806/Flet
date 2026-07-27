from __future__ import annotations

import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .paths import ARQUIVO_EDITAIS_PATH, BANCO_EDITAIS_PATH, garantir_estrutura


CABECALHOS_PLANILHA = [
    "EDITAL NA",
    "DATA PUBLIC. NA",
    "DATA VENCIMENTO NA",
    "PROVIDÊNCIA A SER ADOTADA",
    "EDITAL NP",
    "DATA PUBLIC. NP",
    "DATA VENCIMENTO NP",
    "PROVIDÊNCIA A SER ADOTADA",
]


def valor_vazio(valor: Any) -> bool:
    if valor is None:
        return True
    try:
        if pd.isna(valor):
            return True
    except Exception:
        pass
    return str(valor).strip().lower() in {"", "nan", "nat", "none"}


def normalizar_numero_edital(valor: Any) -> str:
    texto = str(valor or "").strip().upper()
    match = re.search(r"(\d{1,4})\s*/\s*(\d{4})", texto)
    if not match:
        return ""
    return f"{int(match.group(1))}/{match.group(2)}"


def formatar_data_banco(valor: Any) -> Optional[str]:
    if valor_vazio(valor) or str(valor).strip() == "-":
        return None
    data = pd.to_datetime(valor, dayfirst=True, errors="coerce")
    if pd.isna(data):
        return None
    return pd.Timestamp(data).strftime("%Y-%m-%d")


def data_br(valor: Any) -> str:
    if valor_vazio(valor):
        return ""
    data = pd.to_datetime(valor, errors="coerce")
    return "" if pd.isna(data) else pd.Timestamp(data).strftime("%d/%m/%Y")


class RepositorioEditaisAjustes:
    def __init__(
        self,
        db_path: Optional[Path | str] = None,
        workbook_path: Optional[Path | str] = None,
    ) -> None:
        garantir_estrutura()
        self.db_path = Path(db_path or BANCO_EDITAIS_PATH)
        self.workbook_path = Path(workbook_path or ARQUIVO_EDITAIS_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._inicializar()
        if self.quantidade_total() == 0:
            self.sincronizar_da_planilha(substituir=True)

    def _conectar(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _inicializar(self) -> None:
        with self._conectar() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS editais_ajustes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tipo TEXT NOT NULL CHECK(tipo IN ('NA','NP')),
                    numero TEXT NOT NULL,
                    numero_normalizado TEXT NOT NULL,
                    data_publicacao TEXT,
                    data_vencimento TEXT,
                    orientacao TEXT,
                    ativo INTEGER NOT NULL DEFAULT 1,
                    atualizado_em TEXT NOT NULL,
                    UNIQUE(tipo, numero_normalizado)
                );
                CREATE INDEX IF NOT EXISTS idx_editais_numero
                    ON editais_ajustes(tipo, numero_normalizado, ativo);
                """
            )

    def quantidade_total(self) -> int:
        with self._conectar() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM editais_ajustes").fetchone()[0])

    @staticmethod
    def _filtros_listagem(busca: str = "", tipo: str = "") -> tuple[List[str], List[Any]]:
        filtros = ["ativo=1"]
        params: List[Any] = []
        if str(tipo or "").upper() in {"NA", "NP"}:
            filtros.append("tipo=?")
            params.append(str(tipo).upper())
        if str(busca or "").strip():
            filtros.append("(numero LIKE ? OR numero_normalizado LIKE ? OR orientacao LIKE ?)")
            termo = f"%{str(busca).strip()}%"
            params.extend([termo, termo, termo])
        return filtros, params

    def quantidade(self, busca: str = "", tipo: str = "") -> int:
        filtros, params = self._filtros_listagem(busca=busca, tipo=tipo)
        with self._conectar() as conn:
            return int(
                conn.execute(
                    f"SELECT COUNT(*) FROM editais_ajustes WHERE {' AND '.join(filtros)}",
                    params,
                ).fetchone()[0]
            )

    def sincronizar_da_planilha(self, substituir: bool = False) -> int:
        if not self.workbook_path.exists():
            raise FileNotFoundError(f"Base de editais não localizada: {self.workbook_path}")
        df = pd.read_excel(
            self.workbook_path,
            sheet_name="Editais com ajustes",
            dtype=object,
        )
        registros: List[Dict[str, Any]] = []
        for _, row in df.iterrows():
            for tipo, col_num, col_pub, col_venc, col_ori in (
                ("NA", 0, 1, 2, 3),
                ("NP", 4, 5, 6, 7),
            ):
                numero = row.iloc[col_num] if len(row) > col_num else None
                numero_norm = normalizar_numero_edital(numero)
                if not numero_norm:
                    continue
                registros.append(
                    {
                        "tipo": tipo,
                        "numero": str(numero).strip(),
                        "numero_normalizado": numero_norm,
                        "data_publicacao": formatar_data_banco(row.iloc[col_pub]),
                        "data_vencimento": formatar_data_banco(row.iloc[col_venc]),
                        "orientacao": str(row.iloc[col_ori] or "").strip(),
                    }
                )

        agora = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._conectar() as conn:
            if substituir:
                conn.execute("DELETE FROM editais_ajustes")
            conn.executemany(
                """
                INSERT INTO editais_ajustes (
                    tipo, numero, numero_normalizado, data_publicacao,
                    data_vencimento, orientacao, ativo, atualizado_em
                ) VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                ON CONFLICT(tipo, numero_normalizado) DO UPDATE SET
                    numero=excluded.numero,
                    data_publicacao=excluded.data_publicacao,
                    data_vencimento=excluded.data_vencimento,
                    orientacao=excluded.orientacao,
                    ativo=1,
                    atualizado_em=excluded.atualizado_em
                """,
                [
                    (
                        r["tipo"], r["numero"], r["numero_normalizado"],
                        r["data_publicacao"], r["data_vencimento"],
                        r["orientacao"], agora,
                    )
                    for r in registros
                ],
            )
        return len(registros)

    def buscar(self, tipo: str, numero: Any) -> Optional[Dict[str, Any]]:
        tipo = str(tipo or "").strip().upper()
        numero_norm = normalizar_numero_edital(numero)
        if tipo not in {"NA", "NP"} or not numero_norm:
            return None
        with self._conectar() as conn:
            row = conn.execute(
                """
                SELECT id, tipo, numero, numero_normalizado, data_publicacao,
                       data_vencimento, orientacao, ativo, atualizado_em
                FROM editais_ajustes
                WHERE tipo=? AND numero_normalizado=? AND ativo=1
                """,
                (tipo, numero_norm),
            ).fetchone()
        return dict(row) if row else None

    def listar(
        self,
        busca: str = "",
        tipo: str = "",
        limite: int = 200,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        limite = max(1, min(int(limite), 5000))
        offset = max(0, int(offset))
        filtros, params = self._filtros_listagem(busca=busca, tipo=tipo)
        params.extend([limite, offset])
        with self._conectar() as conn:
            rows = conn.execute(
                f"""
                SELECT id, tipo, numero, data_publicacao, data_vencimento,
                       orientacao, atualizado_em
                FROM editais_ajustes
                WHERE {' AND '.join(filtros)}
                ORDER BY tipo, numero_normalizado
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
        return [dict(row) for row in rows]

    def salvar(
        self,
        tipo: str,
        numero: str,
        data_publicacao: Any,
        data_vencimento: Any,
        orientacao: str,
        edital_id: Optional[int] = None,
    ) -> int:
        tipo = str(tipo or "").strip().upper()
        numero_norm = normalizar_numero_edital(numero)
        if tipo not in {"NA", "NP"}:
            raise ValueError("Tipo do edital deve ser NA ou NP.")
        if not numero_norm:
            raise ValueError("Número do edital inválido. Use o formato 000/2024.")
        agora = datetime.now().isoformat(timespec="seconds")
        pub = formatar_data_banco(data_publicacao)
        venc = formatar_data_banco(data_vencimento)
        with self._lock, self._conectar() as conn:
            if edital_id:
                conn.execute(
                    """
                    UPDATE editais_ajustes SET tipo=?, numero=?, numero_normalizado=?,
                        data_publicacao=?, data_vencimento=?, orientacao=?, ativo=1,
                        atualizado_em=? WHERE id=?
                    """,
                    (tipo, numero, numero_norm, pub, venc, orientacao, agora, int(edital_id)),
                )
                novo_id = int(edital_id)
            else:
                cursor = conn.execute(
                    """
                    INSERT INTO editais_ajustes (
                        tipo, numero, numero_normalizado, data_publicacao,
                        data_vencimento, orientacao, ativo, atualizado_em
                    ) VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                    ON CONFLICT(tipo, numero_normalizado) DO UPDATE SET
                        numero=excluded.numero,
                        data_publicacao=excluded.data_publicacao,
                        data_vencimento=excluded.data_vencimento,
                        orientacao=excluded.orientacao,
                        ativo=1,
                        atualizado_em=excluded.atualizado_em
                    """,
                    (tipo, numero, numero_norm, pub, venc, orientacao, agora),
                )
                row = conn.execute(
                    "SELECT id FROM editais_ajustes WHERE tipo=? AND numero_normalizado=?",
                    (tipo, numero_norm),
                ).fetchone()
                novo_id = int(row[0])
        self.exportar_para_planilha()
        return novo_id

    def excluir(self, edital_id: int) -> None:
        with self._lock, self._conectar() as conn:
            conn.execute(
                "UPDATE editais_ajustes SET ativo=0, atualizado_em=? WHERE id=?",
                (datetime.now().isoformat(timespec="seconds"), int(edital_id)),
            )
        self.exportar_para_planilha()

    def exportar_para_planilha(self) -> str:
        itens = self.listar(limite=10000)
        na = [item for item in itens if item["tipo"] == "NA"]
        np_ = [item for item in itens if item["tipo"] == "NP"]
        total = max(len(na), len(np_), 1)
        linhas = []
        for i in range(total):
            item_na = na[i] if i < len(na) else {}
            item_np = np_[i] if i < len(np_) else {}
            linhas.append(
                [
                    item_na.get("numero", ""),
                    pd.to_datetime(item_na.get("data_publicacao"), errors="coerce"),
                    pd.to_datetime(item_na.get("data_vencimento"), errors="coerce"),
                    item_na.get("orientacao", ""),
                    item_np.get("numero", ""),
                    pd.to_datetime(item_np.get("data_publicacao"), errors="coerce"),
                    pd.to_datetime(item_np.get("data_vencimento"), errors="coerce"),
                    item_np.get("orientacao", ""),
                ]
            )

        if self.workbook_path.exists():
            wb = load_workbook(self.workbook_path)
        else:
            wb = Workbook()
            wb.active.title = "Comparação"
        if "Editais com ajustes" in wb.sheetnames:
            ws = wb["Editais com ajustes"]
            ws.delete_rows(1, ws.max_row)
        else:
            ws = wb.create_sheet("Editais com ajustes")
        ws.append(CABECALHOS_PLANILHA)
        for linha in linhas:
            ws.append([None if pd.isna(v) else v for v in linha])

        fill = PatternFill("solid", fgColor="1F4E78")
        font = Font(color="FFFFFF", bold=True)
        for cell in ws[1]:
            cell.fill = fill
            cell.font = font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        larguras = [16, 18, 20, 70, 16, 18, 20, 70]
        for idx, largura in enumerate(larguras, start=1):
            ws.column_dimensions[chr(64 + idx)].width = largura
        for row in ws.iter_rows(min_row=2):
            for idx in (2, 3, 6, 7):
                row[idx - 1].number_format = "dd/mm/yyyy"
            row[3].alignment = Alignment(wrap_text=True, vertical="top")
            row[7].alignment = Alignment(wrap_text=True, vertical="top")

        self.workbook_path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(self.workbook_path)
        return str(self.workbook_path)
