"""Обробники команд CommandBus: 13 RPC контракту ComputeEngineService (2.5.1, карта API-RPC-01…13)."""

from __future__ import annotations

import hashlib
import math
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from google.protobuf.message import Message

import mcunc
from mcunc.application.catalog import ExperimentCatalogService
from mcunc.application.context import EngineContext
from mcunc.application.mapping import (
    enum,
    experiment_from_proto,
    experiment_to_proto,
    run_config_from_proto,
    run_to_proto,
)
from mcunc.application.ports import RunResults
from mcunc.application.queries import (
    ExportReportUseCase,
    RunQueryService,
    ValidateAgainstGumUseCase,
)
from mcunc.application.runs import ReproduceExperimentUseCase, RunExperimentUseCase, parse_run_name
from mcunc.domain.errors import McuncError, StatusCode, not_found
from mcunc.domain.types import Quantity
from mcunc.v1 import compute_engine_pb2 as pb

API_VERSION = "mcunc.v1"
REPORT_FORMATS = {pb.REPORT_FORMAT_PDF: "PDF", pb.REPORT_FORMAT_HTML: "HTML", pb.REPORT_FORMAT_CSV: "CSV"}
INTERVAL_KINDS = {"COVERAGE_SHORTEST": 1, "CI_MEAN_STUDENT": 2, "CI_BOOTSTRAP_PERCENTILE": 3}
NORMALITY_TESTS = {"DAGOSTINO_PEARSON": 1, "SHAPIRO_WILK": 2}
SENSITIVITY_METHODS = {"SOBOL_FIRST": 1, "SOBOL_TOTAL": 2, "SRC": 3, "OAT": 4, "GUM_COEFFICIENT": 5}


class IdempotencyCache:
    """Idempotent Receiver: request_id -> (SHA-256 тіла без request_id, ім'я ресурсу); до 1024 ключів."""

    LIMIT = 1024

    def __init__(self) -> None:
        self._items: OrderedDict[str, tuple[str, str]] = OrderedDict()

    @staticmethod
    def body_hash(req: Message) -> str:
        copy = type(req)()
        copy.CopyFrom(req)
        copy.ClearField("request_id")  # type: ignore[arg-type]
        return hashlib.sha256(copy.SerializeToString(deterministic=True)).hexdigest()

    def lookup(self, req: Any) -> str | None:
        if not req.request_id:
            return None
        hit = self._items.get(req.request_id)
        if hit is None:
            return None
        if hit[0] != self.body_hash(req):
            raise McuncError(StatusCode.ALREADY_EXISTS, "REQUEST_ID_REUSED",
                             "request_id was already used with a different request body")
        return hit[1]

    def store(self, req: Any, resource: str) -> None:
        if not req.request_id:
            return
        self._items[req.request_id] = (self.body_hash(req), resource)
        while len(self._items) > self.LIMIT:
            self._items.popitem(last=False)


@dataclass
class Services:
    catalog: ExperimentCatalogService
    runs: RunExperimentUseCase
    reproduce: ReproduceExperimentUseCase
    queries: RunQueryService
    gum: ValidateAgainstGumUseCase
    export: ExportReportUseCase


def build_services(ctx: EngineContext) -> Services:
    runs = RunExperimentUseCase(ctx)
    queries = RunQueryService(ctx, runs)
    return Services(
        catalog=ExperimentCatalogService(ctx),
        runs=runs,
        reproduce=ReproduceExperimentUseCase(ctx, runs),
        queries=queries,
        gum=ValidateAgainstGumUseCase(ctx, queries),
        export=ExportReportUseCase(ctx, queries),
    )


def _finite_or_none(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None


def _statistics_to_proto(out: pb.RunResult, res: RunResults) -> None:
    for q, s in sorted(res.statistics.items()):
        st = out.statistics.add(quantity=int(q), sample_size=s.sample_size, mean=s.mean, median=s.median,
                                variance=s.variance, std=s.std, std_error_mean=s.std_error_mean)
        if math.isfinite(s.skewness):
            st.skewness = s.skewness
        if math.isfinite(s.kurtosis):
            st.kurtosis = s.kurtosis
        for level, value in s.quantiles:
            st.quantiles.add(level=level, value=value)


def _sensitivity_and_gum_to_proto(out: pb.RunResult, res: RunResults) -> None:
    for q, s in res.sensitivity:
        idx = out.sensitivity.add(input_ordinal=s.ordinal, input_code=s.code, quantity=int(q),
                                  method=SENSITIVITY_METHODS[s.method], value=s.value)
        if s.ci_lower is not None and s.ci_upper is not None:
            idx.ci_lower = s.ci_lower
            idx.ci_upper = s.ci_upper
    for g in res.gum:
        gv = out.gum_validations.add(quantity=int(g.quantity), y_at_estimate=g.y_at_estimate, u_gum=g.u_gum,
                                     u_mc=g.u_mc, model_evaluations=g.model_evaluations)
        for field_name in ("rel_deviation", "mean_shift", "reference_mean", "reference_std"):
            value = _finite_or_none(getattr(g, field_name))
            if value is not None:
                setattr(gv, field_name, value)


def result_to_proto(name: str, res: RunResults) -> pb.RunResult:
    out = pb.RunResult(run=name)
    _statistics_to_proto(out, res)
    for q, i in res.intervals:
        out.intervals.add(quantity=int(q), kind=INTERVAL_KINDS[i.kind], probability=i.probability, lower=i.lower,
                          upper=i.upper, bootstrap_resamples=i.bootstrap_resamples or 0)
    for q, t in res.normality:
        out.normality_tests.add(quantity=int(q), test=NORMALITY_TESTS[t.test], statistic=t.statistic,
                                p_value=t.p_value, sample_size=t.sample_size)
    for e in res.ellipses:
        out.ellipses.add(probability=e.probability, center_x=e.center_x, center_z=e.center_z,
                         semi_major=e.semi_major, semi_minor=e.semi_minor, angle_rad=e.angle_rad)
    _sensitivity_and_gum_to_proto(out, res)
    for q, c in res.convergence:
        out.convergence.add(quantity=int(q), n=c.n, mean=c.mean, std=c.std, std_error_mean=c.std_error_mean)
    return out


def build_handlers(ctx: EngineContext, services: Services) -> dict[str, Callable[[Any], Message | Any]]:  # noqa: C901
    s = services
    idem = IdempotencyCache()

    def get_engine_info(_: pb.GetEngineInfoRequest) -> pb.EngineInfo:
        info = pb.EngineInfo(engine_version=mcunc.__version__, api_version=API_VERSION,
                             access_mode=enum(ctx.access_mode), database_uri=ctx.database_uri,
                             profile_name=ctx.profile_name if ctx.access_mode == 2 else "",
                             max_workers=ctx.settings.max_workers)
        for entry in ctx.registry.models():
            d = info.models.add(is_plugin=entry.plugin_sha256 is not None)
            d.model.code = entry.model.code
            d.model.version = entry.model.version
            for inp in entry.model.inputs:
                d.inputs.add(code=inp.code, unit=inp.unit, description=inp.description)
        return info

    def create_experiment(req: pb.CreateExperimentRequest) -> pb.Experiment:
        existing = idem.lookup(req)
        if existing is not None:
            return experiment_to_proto(s.catalog.get_experiment(existing))
        rec = s.catalog.create_experiment(experiment_from_proto(req.experiment))
        idem.store(req, rec.name)
        return experiment_to_proto(rec)

    def get_experiment(req: pb.GetExperimentRequest) -> pb.Experiment:
        return experiment_to_proto(s.catalog.get_experiment(req.name))

    def list_experiments(req: pb.ListExperimentsRequest) -> pb.ListExperimentsResponse:
        records, token = s.catalog.list_experiments(req.page_size, req.page_token, req.show_deleted)
        out = pb.ListExperimentsResponse(next_page_token=token)
        for rec in records:
            out.experiments.add().CopyFrom(experiment_to_proto(rec))
        return out

    def delete_experiment(req: pb.DeleteExperimentRequest) -> pb.Experiment:
        return experiment_to_proto(s.catalog.delete_experiment(req.name, req.etag))

    def create_run(req: pb.CreateRunRequest) -> pb.Run:
        existing = idem.lookup(req)
        if existing is not None:
            view = s.queries.get_run(existing)
            return run_to_proto(view.record, view.progress)
        exp = s.catalog.get_experiment(req.parent)
        seed = int(req.run.root_seed) if req.run.HasField("root_seed") else -1
        rec = s.runs.create_run(exp, run_config_from_proto(req.run, seed))
        idem.store(req, rec.name)
        return run_to_proto(rec)

    def get_run(req: pb.GetRunRequest) -> pb.Run:
        view = s.queries.get_run(req.name)
        return run_to_proto(view.record, view.progress)

    def cancel_run(req: pb.CancelRunRequest) -> pb.Run:
        _, run_uuid = parse_run_name(req.name)
        s.queries.get_run(req.name)
        s.runs.cancel(run_uuid)
        s.runs.wait(run_uuid, 10.0)
        view = s.queries.get_run(req.name)
        return run_to_proto(view.record, view.progress)

    def watch_run(req: pb.WatchRunRequest) -> Any:
        return s.queries.watch(req.name)

    def reproduce_run(req: pb.ReproduceRunRequest) -> pb.Run:
        existing = idem.lookup(req)
        if existing is not None:
            view = s.queries.get_run(existing)
            return run_to_proto(view.record, view.progress)
        rec = s.reproduce.reproduce(req.name)
        idem.store(req, rec.name)
        return run_to_proto(rec)

    def get_run_result(req: pb.GetRunResultRequest) -> pb.RunResult:
        quantities = [Quantity(q) for q in req.quantities]
        return result_to_proto(req.name, s.queries.get_result(req.name, quantities))

    def get_trajectory_bundle(req: pb.GetTrajectoryBundleRequest) -> pb.TrajectoryBundle:
        out = pb.TrajectoryBundle(run=req.name)
        for index, traj in s.queries.trajectory_bundle(req.name, list(req.sample_indices), req.time_step_s):
            out.trajectories.add(sample_index=index, points_f64le=np.ascontiguousarray(traj.points, "<f8").tobytes(),
                                 point_count=int(traj.points.shape[0]), failed=traj.failed)
        return out

    def export_report(req: pb.ExportReportRequest) -> pb.ExportReportResponse:
        fmt = REPORT_FORMATS.get(req.format)
        if fmt is None:
            raise not_found("report format")
        path, sha, size = s.export.export(req.name, fmt, req.output_dir, req.file_name, req.overwrite)
        return pb.ExportReportResponse(path=path, sha256=sha, size_bytes=size)

    return {
        "GetEngineInfo": get_engine_info,
        "CreateExperiment": create_experiment,
        "GetExperiment": get_experiment,
        "ListExperiments": list_experiments,
        "DeleteExperiment": delete_experiment,
        "CreateRun": create_run,
        "GetRun": get_run,
        "CancelRun": cancel_run,
        "WatchRun": watch_run,
        "ReproduceRun": reproduce_run,
        "GetRunResult": get_run_result,
        "GetTrajectoryBundle": get_trajectory_bundle,
        "ExportReport": export_report,
    }
