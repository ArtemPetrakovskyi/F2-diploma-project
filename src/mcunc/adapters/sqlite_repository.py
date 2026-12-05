"""SqliteExperimentRepository: реалізація RepositoryPort поверх SQLite у режимі WAL.

Вимоги: SRS-FUN-46…51, SRS-NFR-SEC-01 (лише параметризовані запити), SRS-NFR-REL-01 (WAL,
транзакції), SRS-NFR-DATA-01 (міграції). Одне з'єднання на запис належить процесу Compute
Engine; доступ серіалізується блокуванням. Запис — ``BEGIN IMMEDIATE … COMMIT``; при
``SQLITE_BUSY`` транзакція повторюється до 3 разів з паузами 0,1 / 0,2 / 0,4 с (EF-02D).
"""

from __future__ import annotations

import hashlib
import math
import sqlite3
import threading
import time
import zlib
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib import resources
from typing import Any, TypeVar

import numpy as np

from mcunc.application.mapping import analysis_from_json, analysis_to_json
from mcunc.application.ports import (
    ExperimentRecord,
    PageKey,
    RunCounters,
    RunRecord,
    RunResults,
)
from mcunc.domain.errors import McuncError, StatusCode, failed_precondition, not_found, resource_exhausted
from mcunc.domain.gum import GumQuantityResult
from mcunc.domain.sensitivity import IndexEstimate
from mcunc.domain.statistics import ConvergencePoint, Ellipse, IntervalEstimate, NormalityResult, QuantityStatistics
from mcunc.domain.types import (
    AdaptiveStop,
    CorrelationSpec,
    DistributionSpec,
    Environment,
    ExperimentConfig,
    FailureReason,
    InputSpec,
    IntegratorSettings,
    Quantity,
    RunConfig,
    RunKind,
    RunStatus,
    SimulationSettings,
)

SUPPORTED_SCHEMA_VERSION = 2
BUSY_RETRIES = (0.1, 0.2, 0.4)
T = TypeVar("T")

STAT_METRICS = ("MEAN", "MEDIAN", "VARIANCE", "STD", "SKEWNESS", "KURTOSIS", "STD_ERROR_MEAN")


def utc_now() -> str:
    """Канонічний час схеми: ISO 8601 UTC з мілісекундами."""
    now = datetime.now(UTC)
    return f"{now:%Y-%m-%dT%H:%M:%S}.{now.microsecond // 1000:03d}Z"


def migrations() -> list[tuple[int, str, bytes]]:
    folder = resources.files("mcunc.data").joinpath("migrations")
    out = []
    for entry in folder.iterdir():
        name = entry.name
        if name.endswith(".sql") and name[:4].isdigit():
            out.append((int(name[:4]), name, entry.read_bytes()))
    return sorted(out)


def _finite(value: float | None) -> bool:
    return value is not None and math.isfinite(value)


class SqliteExperimentRepository:
    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=5.0)
        self._conn.row_factory = sqlite3.Row
        for pragma in ("PRAGMA foreign_keys = ON", "PRAGMA journal_mode = WAL", "PRAGMA synchronous = NORMAL",
                       "PRAGMA busy_timeout = 5000", "PRAGMA trusted_schema = OFF"):
            self._conn.execute(pragma)
        self.migrate()

    @property
    def database_path(self) -> str:
        return self._path

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------ транзакції та міграції

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
        except BaseException:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")

    def _write(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        with self._lock:
            for attempt, delay in enumerate((*BUSY_RETRIES, None)):
                try:
                    with self._tx() as conn:
                        return fn(conn)
                except sqlite3.OperationalError as exc:
                    if "locked" not in str(exc) or delay is None:
                        raise
                    time.sleep(delay)
                    _ = attempt
            raise AssertionError("unreachable")

    def schema_version(self) -> int:
        with self._lock:
            return int(self._conn.execute("PRAGMA user_version").fetchone()[0])

    def migrate(self) -> None:
        """Застосовує міграції під час старту; новішу схему відхиляє (SRS-FUN-50)."""
        with self._lock:
            current = self.schema_version()
            if current > SUPPORTED_SCHEMA_VERSION:
                raise McuncError(StatusCode.FAILED_PRECONDITION, "SCHEMA_TOO_NEW",
                                 f"database schema version {current} is newer than supported "
                                 f"{SUPPORTED_SCHEMA_VERSION}")
            for version, _name, data in migrations():
                if version <= current:
                    continue
                checksum = hashlib.sha256(data).hexdigest()
                try:
                    # DDL, рядок schema_migration і user_version — в одній транзакції
                    self._conn.executescript("BEGIN IMMEDIATE;\n" + data.decode("utf-8"))
                    self._conn.execute("INSERT INTO schema_migration (version, checksum) VALUES (?, ?)",
                                       (version, checksum))
                    self._conn.execute(f"PRAGMA user_version = {int(version)}")
                    self._conn.execute("COMMIT")
                except BaseException:
                    if self._conn.in_transaction:
                        self._conn.execute("ROLLBACK")
                    raise

    # ------------------------------------------------------------------ довідники

    def register_models(self, models: Sequence[tuple[str, str, str | None]]) -> None:
        def op(conn: sqlite3.Connection) -> None:
            for code, version, sha in models:
                conn.execute("INSERT OR IGNORE INTO physics_model (code, version, plugin_sha256) VALUES (?, ?, ?)",
                             (code, version, sha))
        self._write(op)

    def model_plugin_sha(self, code: str, version: str) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT plugin_sha256 FROM physics_model WHERE code = ? AND version = ?",
                                     (code, version)).fetchone()
        return None if row is None else row["plugin_sha256"]

    def ensure_profile(self, display_name: str) -> int:
        def op(conn: sqlite3.Connection) -> int:
            row = conn.execute("SELECT id FROM user_profile WHERE display_name = ? AND deleted_at IS NULL",
                               (display_name,)).fetchone()
            if row is not None:
                return int(row["id"])
            cur = conn.execute("INSERT INTO user_profile (display_name) VALUES (?)", (display_name,))
            return int(cur.lastrowid or 0)
        return self._write(op)

    # ------------------------------------------------------------------ експерименти

    def create_experiment(self, uuid: str, config: ExperimentConfig, owner_id: int | None) -> ExperimentRecord:
        now = utc_now()

        def op(conn: sqlite3.Connection) -> None:
            model = conn.execute("SELECT id FROM physics_model WHERE code = ? AND version = ?",
                                 (config.model_code, config.model_version)).fetchone()
            if model is None:
                raise failed_precondition("MODEL_NOT_REGISTERED",
                                          f"model {config.model_code} {config.model_version} is not registered")
            integ = config.settings.integrator
            cur = conn.execute(
                "INSERT INTO experiment (uuid, owner_id, model_id, title, integrator, step_s, rtol, atol, "
                "impact_height_m, max_steps, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (uuid, owner_id, model["id"], config.title, integ.method, integ.step_s, integ.rtol, integ.atol,
                 config.settings.impact_height_m, config.settings.max_steps, now, now),
            )
            exp_id = cur.lastrowid
            for q in config.ordered_inputs:
                dist = q.distribution
                empirical = None
                count = None
                if dist is not None and dist.empirical is not None:
                    empirical = np.asarray(dist.empirical, dtype="<f8").tobytes()
                    count = len(dist.empirical)
                cur = conn.execute(
                    "INSERT INTO input_quantity (experiment_id, ordinal, code, unit, distribution, fixed_value, "
                    "empirical_values, empirical_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (exp_id, q.ordinal, q.code, q.unit, dist.kind if dist else None,
                     q.fixed_value if dist is None else None, empirical, count),
                )
                if dist is not None:
                    conn.executemany("INSERT INTO distribution_parameter (input_id, name, value) VALUES (?, ?, ?)",
                                     [(cur.lastrowid, name, value) for name, value in dist.params])
            conn.executemany("INSERT INTO correlation_coefficient (experiment_id, i, j, rho) VALUES (?, ?, ?, ?)",
                             [(exp_id, c.i, c.j, c.rho) for c in config.correlations])

        self._write(op)
        rec = self.get_experiment(uuid)
        assert rec is not None
        return rec

    def _experiment_from_row(self, row: sqlite3.Row) -> ExperimentRecord:
        conn = self._conn
        inputs: list[InputSpec] = []
        for q in conn.execute("SELECT * FROM input_quantity WHERE experiment_id = ? ORDER BY ordinal", (row["id"],)):
            if q["distribution"] is None:
                inputs.append(InputSpec(q["ordinal"], q["code"], q["unit"], float(q["fixed_value"]), None))
                continue
            params = tuple((p["name"], float(p["value"])) for p in conn.execute(
                "SELECT name, value FROM distribution_parameter WHERE input_id = ? ORDER BY name", (q["id"],)))
            empirical = None
            if q["empirical_values"] is not None:
                empirical = tuple(float(v) for v in np.frombuffer(q["empirical_values"], dtype="<f8"))
            inputs.append(InputSpec(q["ordinal"], q["code"], q["unit"], None,
                                    DistributionSpec(q["distribution"], params, empirical)))
        correlations = tuple(CorrelationSpec(c["i"], c["j"], float(c["rho"])) for c in conn.execute(
            "SELECT i, j, rho FROM correlation_coefficient WHERE experiment_id = ? ORDER BY i, j", (row["id"],)))
        integ = IntegratorSettings(row["integrator"], row["step_s"], row["rtol"], row["atol"])
        config = ExperimentConfig(
            title=row["title"], model_code=row["model_code"], model_version=row["model_version"],
            settings=SimulationSettings(integ, float(row["impact_height_m"]), int(row["max_steps"])),
            inputs=tuple(inputs), correlations=correlations,
        )
        return ExperimentRecord(
            uuid=row["uuid"], config=config, frozen=row["frozen_at"] is not None, created_at=row["created_at"],
            updated_at=row["updated_at"], deleted_at=row["deleted_at"], row_version=int(row["row_version"]),
            plugin_sha256=row["plugin_sha256"], input_codes={q.ordinal: q.code for q in inputs},
        )

    _EXPERIMENT_SELECT = (
        "SELECT e.*, m.code AS model_code, m.version AS model_version, m.plugin_sha256 AS plugin_sha256 "
        "FROM experiment e JOIN physics_model m ON m.id = e.model_id "
    )

    def get_experiment(self, uuid: str) -> ExperimentRecord | None:
        with self._lock:
            row = self._conn.execute(self._EXPERIMENT_SELECT + "WHERE e.uuid = ?", (uuid,)).fetchone()
            return None if row is None else self._experiment_from_row(row)

    def list_experiments(
        self, page_size: int, after: PageKey | None, show_deleted: bool
    ) -> tuple[list[ExperimentRecord], PageKey | None]:
        params: list[Any] = [1 if show_deleted else 0]
        where = "WHERE (e.deleted_at IS NULL OR ? = 1) "
        if after is not None:
            where += "AND (e.created_at, e.id) < (?, ?) "
            params += [after.created_at, after.row_id]
        params.append(page_size + 1)
        with self._lock:
            rows = self._conn.execute(
                self._EXPERIMENT_SELECT + where + "ORDER BY e.created_at DESC, e.id DESC LIMIT ?", params
            ).fetchall()
            records = [self._experiment_from_row(r) for r in rows[:page_size]]
        next_key = None
        if len(rows) > page_size:
            last = rows[page_size - 1]
            next_key = PageKey(last["created_at"], int(last["id"]))
        return records, next_key

    def soft_delete_experiment(self, uuid: str, row_version: int) -> ExperimentRecord:
        now = utc_now()

        def op(conn: sqlite3.Connection) -> None:
            row = conn.execute("SELECT id, row_version, deleted_at FROM experiment WHERE uuid = ?", (uuid,)).fetchone()
            if row is None or row["deleted_at"] is not None:
                raise not_found(f"experiments/{uuid}")
            if int(row["row_version"]) != row_version:
                raise McuncError(StatusCode.ABORTED, "ETAG_MISMATCH", "etag does not match the current version",
                                 metadata={"currentEtag": str(row["row_version"])})
            active = conn.execute("SELECT 1 FROM simulation_run WHERE experiment_id = ? AND status IN "
                                  "('QUEUED', 'RUNNING') LIMIT 1", (row["id"],)).fetchone()
            if active is not None:
                raise failed_precondition("RUN_ACTIVE", "experiment has an active run")
            conn.execute("UPDATE experiment SET deleted_at = ?, updated_at = ?, row_version = row_version + 1 "
                         "WHERE id = ?", (now, now, row["id"]))

        self._write(op)
        rec = self.get_experiment(uuid)
        assert rec is not None
        return rec

    # ------------------------------------------------------------------ запуски

    _RUN_SELECT = (
        "SELECT r.*, e.uuid AS experiment_uuid, src.uuid AS reproduces_uuid, env.engine_version, env.python_version, "
        "env.numpy_version, env.scipy_version, env.platform FROM simulation_run r "
        "JOIN experiment e ON e.id = r.experiment_id JOIN environment env ON env.id = r.environment_id "
        "LEFT JOIN simulation_run src ON src.id = r.reproduces_run_id "
    )

    def _run_from_row(self, row: sqlite3.Row) -> RunRecord:
        adaptive = None
        if row["target_quantity"] is not None:
            adaptive = AdaptiveStop(Quantity[row["target_quantity"]], float(row["target_std_error"]))
        sobol_n = row["sobol_base_n"]
        config = RunConfig(
            kind=RunKind[row["kind"]], root_seed=int(row["root_seed"]), chunk_size=int(row["chunk_size"]),
            workers=int(row["workers"]), n_max=int(row["n_max"]),
            analysis=analysis_from_json(row["analysis_options"], bool(row["samples_stored"])),
            adaptive=adaptive, sobol_log2_n=int(sobol_n).bit_length() - 1 if sobol_n else 0,
        )
        env = Environment(row["engine_version"], row["python_version"], row["numpy_version"], row["scipy_version"],
                          row["platform"])
        return RunRecord(
            uuid=row["uuid"], experiment_uuid=row["experiment_uuid"], config=config, status=RunStatus[row["status"]],
            environment=env, created_at=row["created_at"],
            failure_reason=FailureReason[row["failure_reason"]] if row["failure_reason"] else None,
            n_planned=int(row["n_planned"]), n_completed=int(row["n_completed"]), n_failed=int(row["n_failed"]),
            target_reached=None if row["target_reached"] is None else bool(row["target_reached"]),
            samples_stored=bool(row["samples_stored"]), reproduces_run_uuid=row["reproduces_uuid"],
            reproduction_match=None if row["reproduction_match"] is None else bool(row["reproduction_match"]),
            started_at=row["started_at"], finished_at=row["finished_at"],
        )

    def create_run(
        self, run_uuid: str, experiment_uuid: str, config: RunConfig, environment: Environment,
        reproduces_run_uuid: str | None = None,
    ) -> RunRecord:
        now = utc_now()

        def op(conn: sqlite3.Connection) -> None:
            if conn.execute("SELECT 1 FROM simulation_run WHERE status IN ('QUEUED', 'RUNNING') LIMIT 1").fetchone():
                raise resource_exhausted("RUN_ACTIVE", "only one active run is allowed per session", 5.0)
            exp = conn.execute("SELECT id, deleted_at FROM experiment WHERE uuid = ?", (experiment_uuid,)).fetchone()
            if exp is None:
                raise not_found(f"experiments/{experiment_uuid}")
            if exp["deleted_at"] is not None:
                raise failed_precondition("EXPERIMENT_DELETED", "experiment has been deleted")
            env = (environment.engine_version, environment.python_version, environment.numpy_version,
                   environment.scipy_version, environment.platform)
            conn.execute("INSERT OR IGNORE INTO environment (engine_version, python_version, numpy_version, "
                         "scipy_version, platform) VALUES (?, ?, ?, ?, ?)", env)
            env_id = conn.execute("SELECT id FROM environment WHERE engine_version = ? AND python_version = ? AND "
                                  "numpy_version = ? AND scipy_version = ? AND platform = ?", env).fetchone()["id"]
            src_id = None
            if reproduces_run_uuid is not None:
                src = conn.execute("SELECT id FROM simulation_run WHERE uuid = ?", (reproduces_run_uuid,)).fetchone()
                src_id = src["id"] if src else None
            adaptive = config.adaptive
            conn.execute(
                "INSERT INTO simulation_run (uuid, experiment_id, environment_id, reproduces_run_id, kind, status, "
                "root_seed, chunk_size, workers, n_max, sobol_base_n, target_quantity, target_std_error, "
                "samples_stored, created_at, analysis_options) "
                "VALUES (?, ?, ?, ?, ?, 'QUEUED', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_uuid, exp["id"], env_id, src_id, config.kind.name, config.root_seed, config.chunk_size,
                 config.workers, config.n_max, 2**config.sobol_log2_n if config.kind == RunKind.SOBOL else None,
                 adaptive.quantity.name if adaptive else None, adaptive.target_std_error if adaptive else None,
                 1 if config.analysis.store_samples else 0, now, analysis_to_json(config.analysis)),
            )

        self._write(op)
        rec = self.get_run(run_uuid)
        assert rec is not None
        return rec

    def get_run(self, uuid: str) -> RunRecord | None:
        with self._lock:
            row = self._conn.execute(self._RUN_SELECT + "WHERE r.uuid = ?", (uuid,)).fetchone()
            return None if row is None else self._run_from_row(row)

    def active_run(self) -> RunRecord | None:
        with self._lock:
            row = self._conn.execute(self._RUN_SELECT + "WHERE r.status IN ('QUEUED', 'RUNNING') LIMIT 1").fetchone()
            return None if row is None else self._run_from_row(row)

    def list_runs(self, experiment_uuid: str) -> list[RunRecord]:
        with self._lock:
            rows = self._conn.execute(self._RUN_SELECT + "WHERE e.uuid = ? ORDER BY r.created_at DESC, r.id DESC",
                                      (experiment_uuid,)).fetchall()
            return [self._run_from_row(r) for r in rows]

    @staticmethod
    def _counters(conn: sqlite3.Connection, uuid: str, c: RunCounters) -> tuple[int, int, int]:
        n_max = int(conn.execute("SELECT n_max FROM simulation_run WHERE uuid = ?", (uuid,)).fetchone()[0])
        completed = min(c.n_completed, n_max)
        planned = min(max(c.n_planned, completed), n_max)
        return planned, completed, min(c.n_failed, completed)

    def mark_running(self, uuid: str, counters: RunCounters) -> None:
        now = utc_now()

        def op(conn: sqlite3.Connection) -> None:
            planned, completed, failed = self._counters(conn, uuid, counters)
            conn.execute("UPDATE simulation_run SET status = 'RUNNING', started_at = ?, n_planned = ?, "
                         "n_completed = ?, n_failed = ? WHERE uuid = ?", (now, planned, completed, failed, uuid))
        self._write(op)

    def finish_run(
        self, uuid: str, status: RunStatus, reason: FailureReason | None, counters: RunCounters
    ) -> None:
        now = utc_now()

        def op(conn: sqlite3.Connection) -> None:
            planned, completed, failed = self._counters(conn, uuid, counters)
            conn.execute("UPDATE simulation_run SET status = ?, failure_reason = ?, finished_at = ?, n_planned = ?, "
                         "n_completed = ?, n_failed = ? WHERE uuid = ?",
                         (status.name, reason.name if reason else None, now, planned, completed, failed, uuid))
        self._write(op)

    def save_run_results(
        self, uuid: str, results: RunResults, counters: RunCounters, target_reached: bool | None,
        reproduction_match: bool | None,
    ) -> None:
        """Результати, дайджести і статус SUCCEEDED — однією транзакцією (SRS-FUN-47)."""
        now = utc_now()

        def op(conn: sqlite3.Connection) -> None:
            row = conn.execute("SELECT id, experiment_id FROM simulation_run WHERE uuid = ?", (uuid,)).fetchone()
            run_id, exp_id = row["id"], row["experiment_id"]
            self._insert_results(conn, run_id, exp_id, results)
            planned, completed, failed = self._counters(conn, uuid, counters)
            conn.execute(
                "UPDATE simulation_run SET status = 'SUCCEEDED', finished_at = ?, n_planned = ?, n_completed = ?, "
                "n_failed = ?, target_reached = ?, reproduction_match = ? WHERE id = ?",
                (now, planned, completed, failed, None if target_reached is None else int(target_reached),
                 None if reproduction_match is None else int(reproduction_match), run_id),
            )
        self._write(op)

    def _insert_results(self, conn: sqlite3.Connection, run_id: int, exp_id: int, res: RunResults) -> None:
        conn.executemany(
            "INSERT INTO output_sample (run_id, quantity, chunk_index, n_values, codec, payload, sha256) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(run_id, s.quantity.name, s.chunk_index, s.n_values, "ZLIB_F64LE" if s.values is not None else None,
              _compress(s.values), s.sha256) for s in res.samples],
        )
        conn.executemany("INSERT INTO statistic_result (run_id, quantity, metric, level, value) VALUES (?, ?, ?, ?, ?)",
                         _statistic_rows(run_id, res.statistics))
        self._insert_distribution_tables(conn, run_id, res)
        self._insert_sensitivity(conn, run_id, exp_id, res.sensitivity)
        self._insert_gum(conn, run_id, res.gum)
        conn.executemany(
            "INSERT INTO convergence_point (run_id, quantity, n, mean, std, std_error_mean) VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, q.name, c.n, c.mean, c.std, c.std_error_mean) for q, c in res.convergence],
        )

    @staticmethod
    def _insert_distribution_tables(conn: sqlite3.Connection, run_id: int, res: RunResults) -> None:
        """Інтервали, тести нормальності, еліпси розсіювання; нескінченні значення не зберігаються (STRICT REAL)."""
        conn.executemany(
            "INSERT INTO interval_result (run_id, quantity, kind, probability, lower, upper, bootstrap_resamples) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(run_id, q.name, i.kind, i.probability, i.lower, i.upper, i.bootstrap_resamples)
             for q, i in res.intervals if _finite(i.lower) and _finite(i.upper)],
        )
        conn.executemany(
            "INSERT INTO normality_test (run_id, quantity, test, statistic, p_value, sample_size) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [(run_id, q.name, t.test, t.statistic, t.p_value, t.sample_size) for q, t in res.normality
             if _finite(t.statistic) and _finite(t.p_value)],
        )
        conn.executemany(
            "INSERT INTO dispersion_ellipse (run_id, probability, center_x, center_z, semi_major, semi_minor, "
            "angle_rad) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(run_id, e.probability, e.center_x, e.center_z, e.semi_major, e.semi_minor, e.angle_rad)
             for e in res.ellipses if all(_finite(v) for v in (e.center_x, e.center_z, e.semi_major))],
        )

    @staticmethod
    def _insert_sensitivity(conn: sqlite3.Connection, run_id: int, exp_id: int,
                            items: Sequence[tuple[Quantity, IndexEstimate]]) -> None:
        ids = {r["ordinal"]: r["id"] for r in conn.execute(
            "SELECT id, ordinal FROM input_quantity WHERE experiment_id = ?", (exp_id,))}
        conn.executemany(
            "INSERT INTO sensitivity_index (run_id, input_id, quantity, method, value, ci_lower, ci_upper) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(run_id, ids[s.ordinal], q.name, s.method, s.value,
              s.ci_lower if _finite(s.ci_lower) and _finite(s.ci_upper) else None,
              s.ci_upper if _finite(s.ci_lower) and _finite(s.ci_upper) else None)
             for q, s in items if _finite(s.value)],
        )

    @staticmethod
    def _insert_gum(conn: sqlite3.Connection, run_id: int, gum: Sequence[GumQuantityResult]) -> None:
        conn.executemany(
            "INSERT INTO gum_validation (run_id, quantity, y_at_estimate, u_gum, u_mc, rel_deviation, mean_shift, "
            "reference_mean, reference_std, model_evaluations) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(run_id, g.quantity.name, g.y_at_estimate, g.u_gum, g.u_mc, g.rel_deviation, g.mean_shift,
              g.reference_mean, g.reference_std, g.model_evaluations) for g in gum],
        )

    def replace_gum_results(self, uuid: str, gum: Sequence[GumQuantityResult],
                            coefficients: Sequence[tuple[Quantity, IndexEstimate]]) -> None:
        def op(conn: sqlite3.Connection) -> None:
            row = conn.execute("SELECT id, experiment_id FROM simulation_run WHERE uuid = ?", (uuid,)).fetchone()
            conn.execute("DELETE FROM gum_validation WHERE run_id = ?", (row["id"],))
            conn.execute("DELETE FROM sensitivity_index WHERE run_id = ? AND method = 'GUM_COEFFICIENT'", (row["id"],))
            self._insert_gum(conn, row["id"], gum)
            self._insert_sensitivity(conn, row["id"], row["experiment_id"], coefficients)
        self._write(op)

    # ------------------------------------------------------------------ читання результатів

    def load_results(self, uuid: str) -> RunResults:
        with self._lock:
            conn = self._conn
            row = conn.execute("SELECT id, experiment_id FROM simulation_run WHERE uuid = ?", (uuid,)).fetchone()
            if row is None:
                raise not_found(uuid)
            res = RunResults()
            res.statistics = self._load_statistics(conn, row["id"])
            self._load_tables(conn, row["id"], res)
        _sort_results(res)
        return res

    def _load_statistics(self, conn: sqlite3.Connection, run_id: int) -> dict[Quantity, QuantityStatistics]:
        raw: dict[Quantity, dict[str, Any]] = {}
        for r in conn.execute("SELECT quantity, metric, level, value FROM statistic_result WHERE run_id = ? "
                              "ORDER BY quantity, metric, level", (run_id,)):
            d = raw.setdefault(Quantity[r["quantity"]], {"quantiles": []})
            if r["metric"] == "QUANTILE":
                d["quantiles"].append((float(r["level"]), float(r["value"])))
            else:
                d[r["metric"]] = float(r["value"])
        sizes = self._sample_sizes(conn, run_id)
        return {q: QuantityStatistics(
            sample_size=sizes.get(q, 0), mean=d.get("MEAN", math.nan), median=d.get("MEDIAN", math.nan),
            variance=d.get("VARIANCE", math.nan), std=d.get("STD", math.nan), skewness=d.get("SKEWNESS", math.nan),
            kurtosis=d.get("KURTOSIS", math.nan), std_error_mean=d.get("STD_ERROR_MEAN", math.nan),
            quantiles=d["quantiles"]) for q, d in raw.items()}

    @staticmethod
    def _load_tables(conn: sqlite3.Connection, run_id: int, res: RunResults) -> None:
        def rows(sql: str) -> list[sqlite3.Row]:
            return conn.execute(sql, (run_id,)).fetchall()

        res.intervals = [(Quantity[r["quantity"]], IntervalEstimate(
            r["kind"], r["probability"], r["lower"], r["upper"], r["bootstrap_resamples"]))
            for r in rows("SELECT * FROM interval_result WHERE run_id = ?")]
        res.normality = [(Quantity[r["quantity"]], NormalityResult(
            r["test"], r["statistic"], r["p_value"], r["sample_size"]))
            for r in rows("SELECT * FROM normality_test WHERE run_id = ?")]
        res.ellipses = [Ellipse(r["probability"], r["center_x"], r["center_z"], r["semi_major"], r["semi_minor"],
                                r["angle_rad"]) for r in rows("SELECT * FROM dispersion_ellipse WHERE run_id = ? "
                                                              "ORDER BY probability")]
        res.sensitivity = [(Quantity[r["quantity"]], IndexEstimate(
            r["ordinal"], r["code"], r["method"], r["value"], r["ci_lower"], r["ci_upper"]))
            for r in rows("SELECT s.*, q.ordinal, q.code FROM sensitivity_index s JOIN input_quantity q "
                          "ON q.id = s.input_id WHERE s.run_id = ?")]
        res.gum = [GumQuantityResult(Quantity[r["quantity"]], r["y_at_estimate"], r["u_gum"], r["u_mc"],
                                     r["rel_deviation"], r["mean_shift"], r["reference_mean"], r["reference_std"],
                                     r["model_evaluations"])
                   for r in rows("SELECT * FROM gum_validation WHERE run_id = ?")]
        res.convergence = [(Quantity[r["quantity"]], ConvergencePoint(r["n"], r["mean"], r["std"], r["std_error_mean"]))
                           for r in rows("SELECT * FROM convergence_point WHERE run_id = ?")]

    @staticmethod
    def _sample_sizes(conn: sqlite3.Connection, run_id: int) -> dict[Quantity, int]:
        # Обсяг вибірки без невдалих траєкторій = n_completed − n_failed (однаковий для всіх величин)
        row = conn.execute("SELECT n_completed - n_failed FROM simulation_run WHERE id = ?", (run_id,)).fetchone()
        return dict.fromkeys(Quantity, int(row[0]))

    def load_digests(self, uuid: str) -> list[tuple[int, Quantity, str]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT o.chunk_index, o.quantity, o.sha256 FROM output_sample o JOIN simulation_run r "
                "ON r.id = o.run_id WHERE r.uuid = ? ORDER BY o.chunk_index, o.quantity", (uuid,)).fetchall()
        return [(int(r[0]), Quantity[r[1]], str(r[2])) for r in rows]

    def load_samples(self, uuid: str, quantity: Quantity) -> np.ndarray | None:
        with self._lock:
            rows = self._conn.execute(
                "SELECT o.codec, o.payload FROM output_sample o JOIN simulation_run r ON r.id = o.run_id "
                "WHERE r.uuid = ? AND o.quantity = ? ORDER BY o.chunk_index", (uuid, quantity.name)).fetchall()
        if not rows or any(r["payload"] is None for r in rows):
            return None
        parts = [np.frombuffer(zlib.decompress(r["payload"]) if r["codec"] == "ZLIB_F64LE" else r["payload"],
                               dtype="<f8") for r in rows]
        return np.concatenate(parts).astype(np.float64)

    # ------------------------------------------------------------------ звіти, відновлення

    def record_export(self, run_uuid: str, fmt: str, file_name: str, sha256: str, size_bytes: int) -> None:
        def op(conn: sqlite3.Connection) -> None:
            run_id = conn.execute("SELECT id FROM simulation_run WHERE uuid = ?", (run_uuid,)).fetchone()["id"]
            conn.execute("INSERT INTO report_export (run_id, format, file_name, sha256, size_bytes) "
                         "VALUES (?, ?, ?, ?, ?)", (run_id, fmt, file_name, sha256, size_bytes))
        self._write(op)

    def recover_orphan_runs(self) -> list[str]:
        """Запуски QUEUED/RUNNING після аварії ядра -> FAILED / INTERNAL (EF-02E)."""
        now = utc_now()

        def op(conn: sqlite3.Connection) -> list[str]:
            rows = conn.execute("SELECT uuid, started_at FROM simulation_run "
                                "WHERE status IN ('QUEUED', 'RUNNING')").fetchall()
            for r in rows:
                conn.execute("UPDATE simulation_run SET status = 'FAILED', failure_reason = 'INTERNAL', "
                             "finished_at = ? WHERE uuid = ?", (max(now, r["started_at"] or now), r["uuid"]))
            return [str(r["uuid"]) for r in rows]
        return self._write(op)

    def integrity_check(self) -> str:
        with self._lock:
            return str(self._conn.execute("PRAGMA integrity_check").fetchone()[0])


def _compress(values: np.ndarray | None) -> bytes | None:
    if values is None:
        return None
    return zlib.compress(np.ascontiguousarray(values, dtype="<f8").tobytes(), 6)


_INTERVAL_ORDER = {"COVERAGE_SHORTEST": 0, "CI_MEAN_STUDENT": 1, "CI_BOOTSTRAP_PERCENTILE": 2}
_METHOD_ORDER = {"SRC": 0, "SOBOL_FIRST": 1, "SOBOL_TOTAL": 2, "OAT": 3, "GUM_COEFFICIENT": 4}


def _sort_results(res: RunResults) -> None:
    """Порядок величин — як у контракті (RANGE, TIME_OF_FLIGHT, …), а не алфавітний порядок TEXT у БД."""
    res.statistics = dict(sorted(res.statistics.items()))
    res.intervals.sort(key=lambda it: (it[0], _INTERVAL_ORDER.get(it[1].kind, 9), it[1].probability))
    res.normality.sort(key=lambda it: (it[0], it[1].test))
    res.sensitivity.sort(key=lambda it: (_METHOD_ORDER.get(it[1].method, 9), it[0], it[1].ordinal))
    res.gum.sort(key=lambda g: g.quantity)
    res.convergence.sort(key=lambda it: (it[0], it[1].n))


def _statistic_rows(run_id: int, statistics: dict[Quantity, QuantityStatistics]) -> list[tuple[object, ...]]:
    rows: list[tuple[object, ...]] = []
    for q, st in statistics.items():
        values = (st.mean, st.median, st.variance, st.std, st.skewness, st.kurtosis, st.std_error_mean)
        rows += [(run_id, q.name, m, 0.0, v) for m, v in zip(STAT_METRICS, values, strict=True) if _finite(v)]
        rows += [(run_id, q.name, "QUANTILE", p, v) for p, v in st.quantiles if _finite(v)]
    return rows
