"""Перетворення DTO контракту mcunc.v1 ↔ доменні об'єкти (явне, поле за полем; 2.4.2, п. 7)."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
from google.protobuf import timestamp_pb2

from mcunc.application.ports import ExperimentRecord, RunRecord
from mcunc.domain.chunks import ChunkTask
from mcunc.domain.types import (
    AdaptiveStop,
    AnalysisOptions,
    ChunkOutcome,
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
    RunProgress,
    RunStatus,
    SimulationSettings,
)
from mcunc.v1 import chunk_executor_pb2 as cpb
from mcunc.v1 import compute_engine_pb2 as pb
from mcunc.v1 import types_pb2 as tpb

# Поля oneof Distribution -> (ім'я в БД, [(поле proto, параметр БД)])
DISTRIBUTION_FIELDS: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "normal": ("NORMAL", (("mean", "MEAN"), ("std", "STD"))),
    "uniform": ("UNIFORM", (("lower", "LOWER"), ("upper", "UPPER"))),
    "triangular": ("TRIANGULAR", (("lower", "LOWER"), ("mode", "MODE"), ("upper", "UPPER"))),
    "truncated_normal": ("TRUNCATED_NORMAL", (("mean", "MEAN"), ("std", "STD"), ("lower", "LOWER"),
                                              ("upper", "UPPER"))),
    "lognormal": ("LOGNORMAL", (("log_mean", "LOG_MEAN"), ("log_std", "LOG_STD"))),
    "weibull": ("WEIBULL", (("shape", "SHAPE"), ("scale", "SCALE"), ("location", "LOCATION"))),
    "empirical": ("EMPIRICAL", ()),
}
DB_TO_FIELD = {db: name for name, (db, _) in DISTRIBUTION_FIELDS.items()}


def enum(value: int) -> Any:
    """Значення enum proto3 як int: згенеровані .pyi типізують enum окремими класами, а runtime приймає int."""
    return int(value)


def timestamp(iso: str | None) -> timestamp_pb2.Timestamp | None:
    if not iso:
        return None
    ts = timestamp_pb2.Timestamp()
    ts.FromJsonString(iso)
    return ts


# ---------------------------------------------------------------------------------------------
# Розподіли та вхідні величини
# ---------------------------------------------------------------------------------------------

def distribution_from_proto(msg: tpb.Distribution) -> DistributionSpec:
    which = msg.WhichOneof("kind")
    if which is None:
        raise ValueError("distribution kind is not set")
    db_name, fields = DISTRIBUTION_FIELDS[which]
    sub = getattr(msg, which)
    if which == "empirical":
        values = np.frombuffer(sub.values_f64le, dtype="<f8")
        return DistributionSpec(db_name, (), tuple(float(v) for v in values))
    return DistributionSpec(db_name, tuple((db, float(getattr(sub, f))) for f, db in fields))


def distribution_to_proto(spec: DistributionSpec, out: tpb.Distribution) -> None:
    name = DB_TO_FIELD[spec.kind]
    sub = getattr(out, name)
    if spec.kind == "EMPIRICAL":
        sub.values_f64le = np.asarray(spec.empirical, dtype="<f8").tobytes()
        return
    params = spec.param_dict
    for field_name, db in DISTRIBUTION_FIELDS[name][1]:
        setattr(sub, field_name, params[db])


def input_from_proto(msg: tpb.InputQuantity) -> InputSpec:
    if msg.WhichOneof("value") == "fixed_value":
        return InputSpec(msg.ordinal, msg.code, msg.unit, float(msg.fixed_value), None)
    return InputSpec(msg.ordinal, msg.code, msg.unit, None, distribution_from_proto(msg.distribution))


def input_to_proto(spec: InputSpec, out: tpb.InputQuantity) -> None:
    out.ordinal = spec.ordinal
    out.code = spec.code
    out.unit = spec.unit
    if spec.distribution is None:
        out.fixed_value = float(spec.fixed_value if spec.fixed_value is not None else 0.0)
    else:
        distribution_to_proto(spec.distribution, out.distribution)


# ---------------------------------------------------------------------------------------------
# Експеримент
# ---------------------------------------------------------------------------------------------

def integrator_from_proto(msg: tpb.IntegratorSettings) -> IntegratorSettings:
    if msg.WhichOneof("method") == "rk4":
        return IntegratorSettings("RK4", step_s=msg.rk4.step_s)
    return IntegratorSettings("DOPRI5", rtol=msg.dopri5.rtol, atol=msg.dopri5.atol)


def experiment_from_proto(msg: pb.Experiment) -> ExperimentConfig:
    return ExperimentConfig(
        title=msg.title,
        model_code=msg.model.code,
        model_version=msg.model.version,
        settings=SimulationSettings(integrator_from_proto(msg.integrator), float(msg.impact_height_m),
                                    int(msg.max_steps)),
        inputs=tuple(input_from_proto(q) for q in msg.inputs),
        correlations=tuple(CorrelationSpec(c.i, c.j, c.rho) for c in msg.correlations),
    )


def experiment_to_proto(rec: ExperimentRecord) -> pb.Experiment:
    cfg = rec.config
    msg = pb.Experiment(name=rec.name, title=cfg.title, impact_height_m=cfg.settings.impact_height_m,
                        max_steps=cfg.settings.max_steps, frozen=rec.frozen, etag=str(rec.row_version))
    msg.model.code = cfg.model_code
    msg.model.version = cfg.model_version
    integ = cfg.settings.integrator
    if integ.method == "RK4":
        msg.integrator.rk4.step_s = float(integ.step_s or 0.0)
    else:
        msg.integrator.dopri5.rtol = float(integ.rtol or 0.0)
        msg.integrator.dopri5.atol = float(integ.atol or 0.0)
    for q in cfg.ordered_inputs:
        input_to_proto(q, msg.inputs.add())
    for c in cfg.correlations:
        msg.correlations.add(i=c.i, j=c.j, rho=c.rho)
    for field_name, value in (("create_time", rec.created_at), ("update_time", rec.updated_at),
                              ("delete_time", rec.deleted_at)):
        ts = timestamp(value)
        if ts is not None:
            getattr(msg, field_name).CopyFrom(ts)
    return msg


# ---------------------------------------------------------------------------------------------
# Запуск
# ---------------------------------------------------------------------------------------------

def analysis_from_proto(msg: pb.AnalysisOptions) -> AnalysisOptions:
    return AnalysisOptions(
        quantile_levels=tuple(sorted(float(p) for p in msg.quantile_levels)),
        coverage_probability=float(msg.coverage_probability),
        bootstrap_resamples=int(msg.bootstrap_resamples),
        validate_against_gum=bool(msg.validate_against_gum),
        store_samples=bool(msg.store_samples),
        ellipse_probabilities=tuple(sorted(float(p) for p in msg.ellipse_probabilities)),
    )


def analysis_to_proto(opts: AnalysisOptions, out: pb.AnalysisOptions) -> None:
    out.quantile_levels.extend(opts.quantile_levels)
    out.coverage_probability = opts.coverage_probability
    out.bootstrap_resamples = opts.bootstrap_resamples
    out.validate_against_gum = opts.validate_against_gum
    out.store_samples = opts.store_samples
    out.ellipse_probabilities.extend(opts.ellipse_probabilities)


def analysis_to_json(opts: AnalysisOptions) -> str:
    return json.dumps({
        "quantileLevels": list(opts.quantile_levels),
        "coverageProbability": opts.coverage_probability,
        "bootstrapResamples": opts.bootstrap_resamples,
        "validateAgainstGum": opts.validate_against_gum,
        "storeSamples": opts.store_samples,
        "ellipseProbabilities": list(opts.ellipse_probabilities),
    }, separators=(",", ":"))


def analysis_from_json(text: str | None, store_samples: bool) -> AnalysisOptions:
    if not text:
        return AnalysisOptions(store_samples=store_samples)
    data = json.loads(text)
    return AnalysisOptions(
        quantile_levels=tuple(float(v) for v in data.get("quantileLevels", [])),
        coverage_probability=float(data.get("coverageProbability", 0.95)),
        bootstrap_resamples=int(data.get("bootstrapResamples", 0)),
        validate_against_gum=bool(data.get("validateAgainstGum", False)),
        store_samples=bool(data.get("storeSamples", store_samples)),
        ellipse_probabilities=tuple(float(v) for v in data.get("ellipseProbabilities", [])),
    )


def run_config_from_proto(msg: pb.Run, root_seed: int) -> RunConfig:
    adaptive = None
    if msg.HasField("adaptive"):
        adaptive = AdaptiveStop(Quantity(msg.adaptive.quantity), float(msg.adaptive.target_std_error))
    return RunConfig(
        kind=RunKind(msg.kind),
        root_seed=root_seed,
        chunk_size=int(msg.chunk_size),
        workers=int(msg.workers),
        n_max=int(msg.n_max),
        analysis=analysis_from_proto(msg.analysis),
        adaptive=adaptive,
        sobol_log2_n=int(msg.sobol_log2_n),
    )


def environment_to_proto(env: Environment, out: tpb.Environment) -> None:
    out.engine_version = env.engine_version
    out.python_version = env.python_version
    out.numpy_version = env.numpy_version
    out.scipy_version = env.scipy_version
    out.platform = env.platform


def progress_to_proto(progress: RunProgress, out: pb.RunProgress) -> None:
    out.completed_chunks = progress.completed_chunks
    out.planned_chunks = progress.planned_chunks
    out.max_chunks = progress.max_chunks
    out.n_completed = progress.n_completed
    out.n_failed = progress.n_failed
    out.fraction = progress.fraction


def stored_progress(rec: RunRecord) -> RunProgress:
    """Прогрес завершеного або збереженого запуску з лічильників БД (без активного координатора)."""
    k = rec.config.chunk_size
    chunks = -(-rec.n_planned // k) if k else 0
    done = -(-rec.n_completed // k) if rec.status == RunStatus.SUCCEEDED else 0
    return RunProgress(done, chunks, -(-rec.config.n_max // k), rec.n_completed, rec.n_failed)


def _run_outcome_to_proto(rec: RunRecord, msg: pb.Run) -> None:
    if rec.failure_reason is not None:
        msg.failure_reason = enum(rec.failure_reason)
    if rec.target_reached is not None:
        msg.target_reached = rec.target_reached
    if rec.reproduces_run_uuid:
        msg.reproduces_run = f"experiments/{rec.experiment_uuid}/runs/{rec.reproduces_run_uuid}"
    if rec.reproduction_match is not None:
        msg.reproduction_match = rec.reproduction_match


def run_to_proto(rec: RunRecord, progress: RunProgress | None = None) -> pb.Run:
    cfg = rec.config
    msg = pb.Run(name=rec.name, kind=enum(cfg.kind), root_seed=cfg.root_seed, chunk_size=cfg.chunk_size,
                 workers=cfg.workers, n_max=cfg.n_max, sobol_log2_n=cfg.sobol_log2_n, status=enum(rec.status))
    if cfg.adaptive is not None:
        msg.adaptive.quantity = enum(cfg.adaptive.quantity)
        msg.adaptive.target_std_error = cfg.adaptive.target_std_error
    analysis_to_proto(cfg.analysis, msg.analysis)
    progress_to_proto(progress if progress is not None else stored_progress(rec), msg.progress)
    _run_outcome_to_proto(rec, msg)
    environment_to_proto(rec.environment, msg.environment)
    for field_name, value in (("create_time", rec.created_at), ("start_time", rec.started_at),
                              ("end_time", rec.finished_at)):
        ts = timestamp(value)
        if ts is not None:
            getattr(msg, field_name).CopyFrom(ts)
    return msg


def status_name(status: RunStatus) -> str:
    return f"RUN_STATUS_{status.name}"


def failure_from_proto(value: int) -> FailureReason | None:
    return FailureReason(value) if value else None


# ---------------------------------------------------------------------------------------------
# IF-B: ExecuteChunk
# ---------------------------------------------------------------------------------------------

def task_to_proto(task: ChunkTask) -> cpb.ExecuteChunkRequest:
    msg = cpb.ExecuteChunkRequest(
        run_id=task.run_id,
        chunk_index=task.chunk_index,
        root_seed=task.root_seed,
        chunk_length=task.chunk_length,
        plugin_sha256=task.plugin_sha256,
        impact_height_m=task.settings.impact_height_m,
        max_steps=task.settings.max_steps,
        quantities=[enum(q) for q in task.quantities],
        timeout_s=task.timeout_s,
    )
    msg.model.code = task.model_code
    msg.model.version = task.model_version
    integ = task.settings.integrator
    if integ.method == "RK4":
        msg.integrator.rk4.step_s = float(integ.step_s or 0.0)
    else:
        msg.integrator.dopri5.rtol = float(integ.rtol or 0.0)
        msg.integrator.dopri5.atol = float(integ.atol or 0.0)
    if task.design is not None:
        msg.design_matrix_f64le = np.ascontiguousarray(task.design, dtype="<f8").tobytes()
    else:
        for q in task.inputs:
            input_to_proto(q, msg.random.inputs.add())
        if task.cholesky_lower is not None:
            msg.random.cholesky_lower_f64le = np.ascontiguousarray(task.cholesky_lower, dtype="<f8").tobytes()
    return msg


def task_from_proto(msg: cpb.ExecuteChunkRequest) -> ChunkTask:
    settings = SimulationSettings(integrator_from_proto(msg.integrator), float(msg.impact_height_m),
                                  int(msg.max_steps))
    common: dict[str, Any] = {
        "run_id": msg.run_id,
        "chunk_index": int(msg.chunk_index),
        "root_seed": int(msg.root_seed),
        "chunk_length": int(msg.chunk_length),
        "model_code": msg.model.code,
        "model_version": msg.model.version,
        "plugin_sha256": msg.plugin_sha256,
        "settings": settings,
        "quantities": tuple(Quantity(q) for q in msg.quantities),
        "timeout_s": float(msg.timeout_s),
    }
    if msg.WhichOneof("sampling") == "design_matrix_f64le":
        # Стовпці плану — входи моделі в порядку ModelDescriptor.inputs; m = chunk_length
        design = np.frombuffer(msg.design_matrix_f64le, dtype="<f8").reshape(int(msg.chunk_length), -1)
        design = design.astype(np.float64)
        return ChunkTask(**common, design=design)
    inputs = tuple(input_from_proto(q) for q in msg.random.inputs)
    chol = None
    if msg.random.cholesky_lower_f64le:
        d_r = sum(1 for q in inputs if q.is_random)
        chol = np.frombuffer(msg.random.cholesky_lower_f64le, dtype="<f8").reshape(d_r, d_r).astype(np.float64)
    return ChunkTask(**common, inputs=inputs, cholesky_lower=chol)


def outcome_to_proto(outcome: ChunkOutcome) -> cpb.ExecuteChunkResponse:
    msg = cpb.ExecuteChunkResponse(chunk_index=outcome.chunk_index, n_values=outcome.n_values,
                                   n_failed=outcome.n_failed, wall_time_s=outcome.wall_time_s)
    for q, values in outcome.outputs.items():
        msg.outputs.add(quantity=int(q), values_f64le=np.ascontiguousarray(values, dtype="<f8").tobytes())
    return msg


def outcome_from_proto(msg: cpb.ExecuteChunkResponse) -> ChunkOutcome:
    outputs = {Quantity(o.quantity): np.frombuffer(o.values_f64le, dtype="<f8").astype(np.float64)
               for o in msg.outputs}
    return ChunkOutcome(int(msg.chunk_index), int(msg.n_values), int(msg.n_failed), outputs,
                        float(msg.wall_time_s))
