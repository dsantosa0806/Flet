from __future__ import annotations

import re
import sqlite3
import threading
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence

from openpyxl import load_workbook

from .editais_repository import normalizar_numero_edital
from .paths import BANCO_AUTOS_EDITAIS_PATH, garantir_estrutura


ProgressCallback = Callable[[Dict[str, Any]], None]


@dataclass(frozen=True)
class ResultadoImportacaoAutosEditais:
    arquivo: str
    aba: str
    linhas_lidas: int
    registros_validos: int
    autos_unicos: int
    novos: int
    atualizados: int
    sem_alteracao: int
    invalidos: int

    @property
    def gravados(self) -> int:
        return self.novos + self.atualizados

    def como_dict(self) -> Dict[str, Any]:
        return {
            "arquivo": self.arquivo,
            "aba": self.aba,
            "linhas_lidas": self.linhas_lidas,
            "registros_validos": self.registros_validos,
            "autos_unicos": self.autos_unicos,
            "novos": self.novos,
            "atualizados": self.atualizados,
            "sem_alteracao": self.sem_alteracao,
            "invalidos": self.invalidos,
            "gravados": self.gravados,
        }


def _normalizar_texto(valor: Any) -> str:
    if valor is None:
        return ""
    texto = unicodedata.normalize("NFKD", str(valor).strip())
    texto = "".join(ch for ch in texto if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", texto).strip().upper()


def _normalizar_cabecalho(valor: Any) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", _normalizar_texto(valor)).strip("_")


def normalizar_auto(valor: Any) -> str:
    """Normaliza o auto para uma chave estável de consulta.

    Mantém apenas letras e números, converte para maiúsculas e remove o sufixo
    ``.0`` criado por planilhas quando o auto foi tratado como número.
    """
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        valor = int(valor)
    texto = str(valor).strip().upper()
    if texto.endswith(".0") and texto[:-2].isdigit():
        texto = texto[:-2]
    texto = re.sub(r"[^A-Z0-9]", "", texto)
    if len(texto) < 5 or not any(ch.isdigit() for ch in texto):
        return ""
    return texto


def _selecionar_aba(workbook) -> Any:
    for nome in workbook.sheetnames:
        if _normalizar_cabecalho(nome) == "AUTOS_LEVA":
            return workbook[nome]
    return workbook[workbook.sheetnames[0]]


def _localizar_cabecalhos(worksheet, limite: int = 20) -> tuple[int, Dict[str, int]]:
    aliases = {
        "AUTO": {"AUTO", "NUMERO_DO_AUTO", "NUMERO_AUTO", "AIT"},
        "EDITAL_NA": {"EDITAL_NA", "NUMERO_EDITAL_NA"},
        "EDITAL_NP": {"EDITAL_NP", "NUMERO_EDITAL_NP"},
    }
    for numero_linha, valores in enumerate(
        worksheet.iter_rows(min_row=1, max_row=limite, values_only=True),
        start=1,
    ):
        encontrados: Dict[str, int] = {}
        for indice, valor in enumerate(valores):
            chave = _normalizar_cabecalho(valor)
            for destino, opcoes in aliases.items():
                if chave in opcoes and destino not in encontrados:
                    encontrados[destino] = indice
        if "AUTO" in encontrados and (
            "EDITAL_NA" in encontrados or "EDITAL_NP" in encontrados
        ):
            return numero_linha, encontrados
    raise ValueError(
        "A planilha deve possuir as colunas AUTO, EDITAL NA e EDITAL NP. "
        "A aba recomendada é 'Autos Leva'."
    )


class RepositorioAutosEditais:
    """Base de apoio AUTO → EDITAL NA/NP, preparada para milhões de registros."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        garantir_estrutura()
        self.db_path = Path(db_path or BANCO_AUTOS_EDITAIS_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._inicializar()

    def _conectar(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=60)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA busy_timeout=60000")
        conn.execute("PRAGMA cache_size=-65536")
        return conn

    def _inicializar(self) -> None:
        with self._conectar() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS autos_editais (
                    auto_normalizado TEXT PRIMARY KEY,
                    auto TEXT NOT NULL,
                    edital_na TEXT,
                    edital_np TEXT,
                    origem TEXT,
                    atualizado_em TEXT NOT NULL
                ) WITHOUT ROWID;

                CREATE INDEX IF NOT EXISTS idx_autos_editais_na
                    ON autos_editais(edital_na);
                CREATE INDEX IF NOT EXISTS idx_autos_editais_np
                    ON autos_editais(edital_np);
                """
            )

    def quantidade(self) -> int:
        with self._conectar() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM autos_editais").fetchone()[0])

    def buscar(self, auto: Any) -> Optional[Dict[str, Any]]:
        chave = normalizar_auto(auto)
        if not chave:
            return None
        with self._conectar() as conn:
            row = conn.execute(
                """
                SELECT auto_normalizado, auto, edital_na, edital_np,
                       origem, atualizado_em
                  FROM autos_editais
                 WHERE auto_normalizado=?
                """,
                (chave,),
            ).fetchone()
        return dict(row) if row else None

    def buscar_varios(self, autos: Iterable[Any]) -> Dict[str, Dict[str, Any]]:
        chaves = list(dict.fromkeys(
            chave for chave in (normalizar_auto(auto) for auto in autos) if chave
        ))
        if not chaves:
            return {}
        encontrados: Dict[str, Dict[str, Any]] = {}
        with self._conectar() as conn:
            for inicio in range(0, len(chaves), 800):
                lote = chaves[inicio:inicio + 800]
                marcadores = ",".join("?" for _ in lote)
                rows = conn.execute(
                    f"""
                    SELECT auto_normalizado, auto, edital_na, edital_np,
                           origem, atualizado_em
                      FROM autos_editais
                     WHERE auto_normalizado IN ({marcadores})
                    """,
                    lote,
                ).fetchall()
                encontrados.update({row["auto_normalizado"]: dict(row) for row in rows})
        return encontrados

    @staticmethod
    def _emitir_progresso(
        callback: Optional[ProgressCallback],
        *,
        processados: int,
        total: int,
        status: str,
    ) -> None:
        if not callback:
            return
        percentual = (processados / total * 100) if total else 0.0
        callback({
            "processados": processados,
            "total": total,
            "percentual": min(100.0, percentual),
            "status": status,
        })

    def importar_planilha(
        self,
        caminho: Path | str,
        *,
        origem: Optional[str] = None,
        progress_callback: Optional[ProgressCallback] = None,
        tamanho_lote: int = 10000,
    ) -> ResultadoImportacaoAutosEditais:
        """Importa a aba ``Autos Leva`` em modo streaming e executa UPSERT.

        O uso de uma tabela temporária evita consultas linha a linha e permite
        calcular quantos autos são novos, atualizados ou permaneceram iguais.
        """
        caminho = Path(caminho)
        if not caminho.exists():
            raise FileNotFoundError(f"Planilha não localizada: {caminho}")
        if caminho.suffix.lower() != ".xlsx":
            raise ValueError("A base AUTO/Editais deve estar no formato .xlsx.")

        workbook = load_workbook(
            filename=str(caminho),
            read_only=True,
            data_only=True,
        )
        try:
            worksheet = _selecionar_aba(workbook)
            linha_cabecalho, colunas = _localizar_cabecalhos(worksheet)
            total_estimado = max(0, int(worksheet.max_row or 0) - linha_cabecalho)
            origem_final = str(origem or caminho.name)
            agora = datetime.now().isoformat(timespec="seconds")
            linhas_lidas = 0
            registros_validos = 0
            invalidos = 0
            lote: List[Sequence[Optional[str]]] = []

            with self._lock, self._conectar() as conn:
                conn.execute("DROP TABLE IF EXISTS temp.import_autos_editais")
                conn.execute(
                    """
                    CREATE TEMP TABLE import_autos_editais (
                        auto_normalizado TEXT PRIMARY KEY,
                        auto TEXT NOT NULL,
                        edital_na TEXT,
                        edital_np TEXT
                    ) WITHOUT ROWID
                    """
                )

                sql_temp = """
                    INSERT INTO import_autos_editais (
                        auto_normalizado, auto, edital_na, edital_np
                    ) VALUES (?, ?, ?, ?)
                    ON CONFLICT(auto_normalizado) DO UPDATE SET
                        auto=excluded.auto,
                        edital_na=excluded.edital_na,
                        edital_np=excluded.edital_np
                """

                for valores in worksheet.iter_rows(
                    min_row=linha_cabecalho + 1,
                    values_only=True,
                ):
                    linhas_lidas += 1
                    auto_bruto = valores[colunas["AUTO"]] if colunas["AUTO"] < len(valores) else None
                    edital_na_bruto = (
                        valores[colunas["EDITAL_NA"]]
                        if "EDITAL_NA" in colunas and colunas["EDITAL_NA"] < len(valores)
                        else None
                    )
                    edital_np_bruto = (
                        valores[colunas["EDITAL_NP"]]
                        if "EDITAL_NP" in colunas and colunas["EDITAL_NP"] < len(valores)
                        else None
                    )

                    auto_norm = normalizar_auto(auto_bruto)
                    edital_na = normalizar_numero_edital(edital_na_bruto) or None
                    edital_np = normalizar_numero_edital(edital_np_bruto) or None
                    if not auto_norm or (not edital_na and not edital_np):
                        invalidos += 1
                        continue

                    registros_validos += 1
                    lote.append((auto_norm, auto_norm, edital_na, edital_np))
                    if len(lote) >= tamanho_lote:
                        conn.executemany(sql_temp, lote)
                        lote.clear()
                        self._emitir_progresso(
                            progress_callback,
                            processados=linhas_lidas,
                            total=total_estimado,
                            status="Lendo e consolidando a planilha...",
                        )

                if lote:
                    conn.executemany(sql_temp, lote)

                autos_unicos = int(
                    conn.execute("SELECT COUNT(*) FROM import_autos_editais").fetchone()[0]
                )
                novos = int(
                    conn.execute(
                        """
                        SELECT COUNT(*)
                          FROM import_autos_editais i
                          LEFT JOIN autos_editais a
                            ON a.auto_normalizado=i.auto_normalizado
                         WHERE a.auto_normalizado IS NULL
                        """
                    ).fetchone()[0]
                )
                atualizados = int(
                    conn.execute(
                        """
                        SELECT COUNT(*)
                          FROM import_autos_editais i
                          JOIN autos_editais a
                            ON a.auto_normalizado=i.auto_normalizado
                         WHERE COALESCE(a.edital_na,'') <> COALESCE(i.edital_na,'')
                            OR COALESCE(a.edital_np,'') <> COALESCE(i.edital_np,'')
                        """
                    ).fetchone()[0]
                )
                sem_alteracao = autos_unicos - novos - atualizados

                self._emitir_progresso(
                    progress_callback,
                    processados=linhas_lidas,
                    total=total_estimado,
                    status="Gravando a base SQLite...",
                )
                conn.execute(
                    """
                    INSERT INTO autos_editais (
                        auto_normalizado, auto, edital_na, edital_np,
                        origem, atualizado_em
                    )
                    SELECT auto_normalizado, auto, edital_na, edital_np, ?, ?
                      FROM import_autos_editais
                     WHERE 1=1
                    ON CONFLICT(auto_normalizado) DO UPDATE SET
                        auto=excluded.auto,
                        edital_na=excluded.edital_na,
                        edital_np=excluded.edital_np,
                        origem=excluded.origem,
                        atualizado_em=excluded.atualizado_em
                    """,
                    (origem_final, agora),
                )
                conn.commit()

            self._emitir_progresso(
                progress_callback,
                processados=max(linhas_lidas, total_estimado),
                total=max(linhas_lidas, total_estimado),
                status="Importação concluída.",
            )
            return ResultadoImportacaoAutosEditais(
                arquivo=str(caminho),
                aba=worksheet.title,
                linhas_lidas=linhas_lidas,
                registros_validos=registros_validos,
                autos_unicos=autos_unicos,
                novos=novos,
                atualizados=atualizados,
                sem_alteracao=sem_alteracao,
                invalidos=invalidos,
            )
        finally:
            workbook.close()
