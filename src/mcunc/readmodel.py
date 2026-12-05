"""mcunc.readmodel: фіксований набір запитів читання для Desktop GUI (API-DB-01; 2.1.2, «CQRS»).

GUI відкриває файл БД як ``file:<path>?mode=ro`` з ``PRAGMA query_only = ON`` і перед читанням
звіряє версію схеми з очікуваною; за розбіжності БД не відкривається. Великі масиви вибірок
GUI читає звідси, а не через JSON-RPC (SRS-NFR-UI-01).
"""

from __future__ import annotations

import sqlite3
import zlib
from dataclasses import dataclass, fields

import numpy as np

EXPECTED_SCHEMA_VERSION = 2
PAGE_SIZE = 50


class SchemaMismatchError(RuntimeError):
    pass


@dataclass(frozen=True)
class RunOverview:
    """Рядок історії запусків для GUI (UC-05, крок 1; UC-06)."""

    uuid: str
    experiment_uuid: str
    title: str
    model: str
    kind: str
    status: str
    failure_reason: str | None
    root_seed: int
    n_completed: int
    n_failed: int
    workers: int
    created_at: str
    reproduces: str | None
    reproduction_match: bool | None
    row_id: int

    @property
    def name(self) -> str:
        return f"experiments/{self.experiment_uuid}/runs/{self.uuid}"


@dataclass(frozen=True)
class RunRow:
    uuid: str
    experiment_uuid: str
    kind: str
    status: str
    root_seed: int
    n_completed: int
    created_at: str
    row_id: int


class ReadModel:
    def __init__(self, database_uri: str) -> None:
        if "mode=ro" not in database_uri:
            raise ValueError("read model requires a read-only URI (mode=ro)")
        self._conn = sqlite3.connect(database_uri, uri=True, check_same_thread=False)
        self._conn.execute("PRAGMA query_only = ON")
        version = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
        if version != EXPECTED_SCHEMA_VERSION:
            self._conn.close()
            raise SchemaMismatchError(f"database schema {version}, expected {EXPECTED_SCHEMA_VERSION}")

    def close(self) -> None:
        self._conn.close()

    def runs(self, experiment_uuid: str | None = None, after: tuple[str, int] | None = None) -> list[RunRow]:
        """Історія запусків з keyset-пагінацією за (created_at DESC, id DESC), 50 рядків."""
        sql = ("SELECT r.uuid, e.uuid, r.kind, r.status, r.root_seed, r.n_completed, r.created_at, r.id "
               "FROM simulation_run r JOIN experiment e ON e.id = r.experiment_id WHERE (? IS NULL OR e.uuid = ?) ")
        params: list[object] = [experiment_uuid, experiment_uuid]
        if after is not None:
            sql += "AND (r.created_at, r.id) < (?, ?) "
            params += [after[0], after[1]]
        sql += "ORDER BY r.created_at DESC, r.id DESC LIMIT ?"
        params.append(PAGE_SIZE)
        return [RunRow(*row) for row in self._conn.execute(sql, params).fetchall()]

    def overview(self, after: tuple[str, int] | None = None, limit: int = PAGE_SIZE) -> list[RunOverview]:
        """Історія запусків з назвою експерименту і моделлю; keyset за (created_at DESC, id DESC)."""
        sql = ("SELECT r.uuid, e.uuid, e.title, m.code || ' ' || m.version, r.kind, r.status, r.failure_reason, "
               "r.root_seed, r.n_completed, r.n_failed, r.workers, r.created_at, src.uuid, r.reproduction_match, r.id "
               "FROM simulation_run r JOIN experiment e ON e.id = r.experiment_id "
               "JOIN physics_model m ON m.id = e.model_id LEFT JOIN simulation_run src ON src.id = r.reproduces_run_id "
               "WHERE e.deleted_at IS NULL ")
        params: list[object] = []
        if after is not None:
            sql += "AND (r.created_at, r.id) < (?, ?) "
            params += [after[0], after[1]]
        sql += "ORDER BY r.created_at DESC, r.id DESC LIMIT ?"
        params.append(limit)
        rows = self._conn.execute(sql, params).fetchall()
        names = [f.name for f in fields(RunOverview)]
        return [RunOverview(**dict(zip(names, (*row[:13], None if row[13] is None else bool(row[13]), row[14]),
                                       strict=True))) for row in rows]

    def samples(self, run_uuid: str, quantity: str) -> np.ndarray | None:
        rows = self._conn.execute(
            "SELECT o.codec, o.payload FROM output_sample o JOIN simulation_run r ON r.id = o.run_id "
            "WHERE r.uuid = ? AND o.quantity = ? ORDER BY o.chunk_index", (run_uuid, quantity)).fetchall()
        if not rows or any(payload is None for _, payload in rows):
            return None
        parts = [np.frombuffer(zlib.decompress(p) if codec == "ZLIB_F64LE" else p, dtype="<f8") for codec, p in rows]
        return np.concatenate(parts).astype(np.float64)
