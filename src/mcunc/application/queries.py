"""RunQueryService (GetRun, WatchRun, GetRunResult, GetTrajectoryBundle), ValidateAgainstGumUseCase
і ExportReportUseCase (API-RPC-07, -09, -11…13; SRS-FUN-25, SRS-FUN-30…45, SRS-FUN-54, SRS-FUN-58…60)."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from mcunc.application.analysis import gum_results
from mcunc.application.context import EngineContext
from mcunc.application.ports import ReportContext, RunRecord, RunResults
from mcunc.application.progress import Subscription
from mcunc.application.runs import RunExperimentUseCase, now_iso, parse_run_name
from mcunc.domain.chunks import ChunkTask, chunk_inputs
from mcunc.domain.distributions import cholesky_for
from mcunc.domain.errors import McuncError, StatusCode, failed_precondition, invalid_argument, not_found
from mcunc.domain.gum import GumQuantityResult
from mcunc.domain.models import TrajectoryPoints
from mcunc.domain.seeds import AuxStream, aux_generator
from mcunc.domain.sensitivity import make_sobol_design, oat_design
from mcunc.domain.types import FloatArray, Quantity, RunKind, RunProgress, RunStatus

# Відповідь ≤ 16 МіБ у ProtoJSON: bytes кодуються base64 (×4/3), 32 Б на точку (t, x, y, z)
MAX_BUNDLE_POINTS = (16 * 1024 * 1024 * 3 // 4 - 64 * 1024) // 32
HISTOGRAM_BINS = 40


@dataclass
class RunView:
    record: RunRecord
    progress: RunProgress | None


class RunQueryService:
    def __init__(self, ctx: EngineContext, runs: RunExperimentUseCase) -> None:
        self._ctx = ctx
        self._runs = runs

    def get_run(self, name: str) -> RunView:
        exp_uuid, run_uuid = parse_run_name(name)
        rec = self._ctx.repository.get_run(run_uuid)
        if rec is None or rec.experiment_uuid != exp_uuid:
            raise not_found(name)
        live = self._runs.live_progress(run_uuid) if not rec.status.terminal else None
        return RunView(rec, live)

    def watch(self, name: str) -> Subscription:
        view = self.get_run(name)
        sub = self._ctx.publisher.subscribe(view.record.name)
        if view.record.status.terminal and self._ctx.publisher.last(view.record.name) is None:
            from mcunc.application.progress import RunEvent

            rec = view.record
            sub.offer(RunEvent(rec.name, rec.status, RunProgress(0, 0, 0, rec.n_completed, rec.n_failed), now_iso()))
        return sub

    def succeeded_run(self, name: str) -> RunRecord:
        rec = self.get_run(name).record
        if rec.status != RunStatus.SUCCEEDED:
            raise failed_precondition("RUN_NOT_SUCCEEDED", f"run is {rec.status.name}")
        return rec

    def get_result(self, name: str, quantities: Sequence[Quantity]) -> RunResults:
        rec = self.succeeded_run(name)
        res = self._ctx.repository.load_results(rec.uuid)
        if quantities:
            keep = set(quantities)
            res.statistics = {q: s for q, s in res.statistics.items() if q in keep}
            res.intervals = [(q, i) for q, i in res.intervals if q in keep]
            res.normality = [(q, t) for q, t in res.normality if q in keep]
            res.sensitivity = [(q, s) for q, s in res.sensitivity if q in keep]
            res.gum = [g for g in res.gum if g.quantity in keep]
            res.convergence = [(q, c) for q, c in res.convergence if q in keep]
            if not keep & {Quantity.IMPACT_X, Quantity.IMPACT_Z}:
                res.ellipses = []
        return res

    def trajectory_bundle(self, name: str, indices: Sequence[int], time_step_s: float) -> list[tuple[int,
                                                                                                    TrajectoryPoints]]:
        """Перерахунок траєкторій вибраних елементів вибірки за seed, без запису в БД (SRS-FUN-54)."""
        rec = self.succeeded_run(name)
        exp = self._ctx.repository.get_experiment(rec.experiment_uuid)
        assert exp is not None
        total = rec.n_completed
        bad = [i for i in indices if i >= total]
        if bad:
            raise invalid_argument("sample_indices", f"index {bad[0]} is out of range [0; {total - 1}]",
                                   reason="SAMPLE_INDEX_OUT_OF_RANGE")
        cfg, ec = rec.config, exp.config
        entry = self._ctx.registry.model(ec.model_code)
        k_size = cfg.chunk_size
        rows: dict[int, FloatArray] = {}
        if cfg.kind == RunKind.MONTE_CARLO:
            chol = cholesky_for(ec.inputs, ec.correlations)
            by_chunk: dict[int, list[int]] = {}
            for j in indices:
                by_chunk.setdefault(j // k_size, []).append(j)
            for k, js in by_chunk.items():
                m = min(k_size, total - k * k_size)
                task = ChunkTask(rec.uuid, k, cfg.root_seed, m, ec.model_code, ec.model_version,
                                 entry.plugin_sha256 or "", ec.settings, tuple(Quantity), 1.0, ec.ordered_inputs, chol)
                x = chunk_inputs(task, self._ctx.registry)
                for j in js:
                    rows[j] = x[j - k * k_size]
        elif cfg.kind == RunKind.SOBOL:
            design = make_sobol_design(entry.model, ec.inputs, 2**cfg.sobol_log2_n,
                                       aux_generator(cfg.root_seed, AuxStream.SOBOL_DESIGN),
                                       self._ctx.registry.distributions)
            for j in indices:
                rows[j] = design.rows(j, j + 1)[0]
        else:
            matrix = oat_design(entry.model, ec.inputs, self._ctx.registry.distributions)
            for j in indices:
                rows[j] = matrix[j]
        x_sel = np.vstack([rows[j] for j in indices])
        trajectories = entry.model.trajectories(x_sel, ec.settings, time_step_s, MAX_BUNDLE_POINTS)
        return list(zip(indices, trajectories, strict=True))


class ValidateAgainstGumUseCase:
    """Окрема валідація проти GUM для збереженого запуску (API-CLI-03, SRS-FUN-43…45)."""

    def __init__(self, ctx: EngineContext, queries: RunQueryService) -> None:
        self._ctx = ctx
        self._queries = queries

    def validate(self, name: str) -> list[GumQuantityResult]:
        rec = self._queries.succeeded_run(name)
        exp = self._ctx.repository.get_experiment(rec.experiment_uuid)
        assert exp is not None
        res = self._ctx.repository.load_results(rec.uuid)
        if not res.statistics:
            raise failed_precondition("RUN_HAS_NO_STATISTICS", "GUM validation requires MONTE_CARLO or SOBOL run")
        model = self._ctx.registry.model(exp.config.model_code).model
        gum, coefficients = gum_results(exp.config, model, self._ctx.registry, res)
        self._ctx.repository.replace_gum_results(rec.uuid, gum, coefficients)
        self._ctx.logger.info("GUM_VALIDATED", run_id=rec.uuid, seed=rec.config.root_seed, N=rec.n_completed,
                              model=exp.config.model_code, duration=0.0)
        return gum


class ExportReportUseCase:
    """Експорт PDF, HTML, CSV з перевіркою шляху (DF-03, 2.4.2 п. 6)."""

    def __init__(self, ctx: EngineContext, queries: RunQueryService) -> None:
        self._ctx = ctx
        self._queries = queries

    def _target(self, output_dir: str, file_name: str) -> str:
        def deny(detail: str) -> McuncError:
            self._ctx.logger.security("PATH_NOT_ALLOWED", detail=detail)
            return invalid_argument("output_dir", detail, reason="PATH_NOT_ALLOWED")

        if not os.path.isabs(output_dir):
            raise deny("output_dir must be an absolute path")
        if file_name in (".", "..") or any(sep in file_name for sep in ("/", "\\", "\0")):
            raise deny("file_name must not contain path separators")
        real_dir = os.path.realpath(output_dir)
        if not os.path.isdir(real_dir):
            raise deny("output_dir does not exist or is not a directory")
        target = os.path.join(real_dir, file_name)
        if os.path.islink(target) or os.path.dirname(os.path.realpath(target)) != real_dir:
            raise deny("target path leaves output_dir or is a symbolic link")
        if not os.access(real_dir, os.W_OK):
            raise failed_precondition("OUTPUT_DIR_NOT_WRITABLE", "output directory is not writable")
        return target

    def export(self, name: str, fmt: str, output_dir: str, file_name: str, overwrite: bool) -> tuple[str, str, int]:
        rec = self._queries.succeeded_run(name)
        target = self._target(output_dir, file_name)
        if os.path.exists(target) and not overwrite:
            raise McuncError(StatusCode.ALREADY_EXISTS, "FILE_EXISTS", "file already exists; set overwrite")
        exp = self._ctx.repository.get_experiment(rec.experiment_uuid)
        assert exp is not None
        results = self._ctx.repository.load_results(rec.uuid)
        histograms: dict[Quantity, tuple[list[float], list[int]]] = {}
        for q in Quantity:
            values = self._ctx.repository.load_samples(rec.uuid, q)
            if values is None:
                continue
            values = values[np.isfinite(values)]
            if values.size:
                counts, edges = np.histogram(values, bins=HISTOGRAM_BINS)
                histograms[q] = ([float(e) for e in edges], [int(c) for c in counts])
        context = ReportContext(exp, rec, results, histograms, now_iso())
        data = self._ctx.renderer.render(fmt, context)
        sha, size = self._ctx.renderer.write_atomic(target, data, overwrite)
        self._ctx.repository.record_export(rec.uuid, fmt, file_name, sha, size)
        self._ctx.logger.security("EXPORT_WRITTEN", run_id=rec.uuid, path=target, sha256=sha)
        return target, sha, size
