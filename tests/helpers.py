"""Допоміжні функції тестів: виклики через ланцюг middleware так само, як це роблять CLI і RPC."""

from __future__ import annotations

import copy
import hashlib
import os
import time
from pathlib import Path
from typing import Any

from google.protobuf import json_format

from mcunc.bootstrap.composition import Engine
from mcunc.bootstrap.plugins import ALLOW_LIST_NAME
from mcunc.v1 import compute_engine_pb2 as pb

TERMINAL = (pb.RUN_STATUS_SUCCEEDED, pb.RUN_STATUS_FAILED, pb.RUN_STATUS_CANCELLED)


def create_experiment(engine: Engine, experiment: dict[str, Any]) -> pb.Experiment:
    msg = json_format.ParseDict(experiment, pb.Experiment())
    return engine.pipeline.call("CreateExperiment", pb.CreateExperimentRequest(experiment=msg))


def create_run(engine: Engine, parent: str, run: dict[str, Any]) -> pb.Run:
    req = pb.CreateRunRequest(parent=parent)
    req.run.CopyFrom(json_format.ParseDict(run, pb.Run()))
    return engine.pipeline.call("CreateRun", req)


def wait_terminal(engine: Engine, name: str, timeout: float = 120.0) -> pb.Run:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        run = engine.pipeline.call("GetRun", pb.GetRunRequest(name=name))
        if run.status in TERMINAL:
            _, run_uuid = name.rsplit("/runs/", 1)
            engine.services.runs.wait(run_uuid, 10)
            return engine.pipeline.call("GetRun", pb.GetRunRequest(name=name))
        time.sleep(0.05)
    raise TimeoutError(name)


def run_to_end(engine: Engine, experiment: dict[str, Any], run: dict[str, Any], timeout: float = 120.0
               ) -> tuple[pb.Run, pb.RunResult | None]:
    exp = create_experiment(engine, experiment)
    queued = create_run(engine, exp.name, run)
    final = wait_terminal(engine, queued.name, timeout)
    result = None
    if final.status == pb.RUN_STATUS_SUCCEEDED:
        result = engine.pipeline.call("GetRunResult", pb.GetRunResultRequest(name=final.name))
    return final, result


def small_run(n_max: int = 20_000, chunk: int = 2_000, workers: int = 1, **extra: Any) -> dict[str, Any]:
    run = {"kind": "RUN_KIND_MONTE_CARLO", "chunkSize": chunk, "workers": workers, "nMax": n_max,
           "analysis": {"quantileLevels": [0.025, 0.5, 0.975], "coverageProbability": 0.95,
                        "bootstrapResamples": 0, "validateAgainstGum": False, "storeSamples": True}}
    for key, value in extra.items():
        if key == "analysis":
            run["analysis"].update(value)
        else:
            run[key] = value
    return run


def with_model(experiment: dict[str, Any], code: str, inputs: list[dict[str, Any]] | None = None,
               **fields: Any) -> dict[str, Any]:
    exp = copy.deepcopy(experiment)
    exp["model"] = {"code": code, "version": "1.0.0"}
    if inputs is not None:
        exp["inputs"] = inputs
        exp["correlations"] = []
    exp.update(fields)
    return exp


def install_plugin(directory: Path, name: str, source: str, trusted: bool = True) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    path = directory / f"{name}.py"
    path.write_text(source, encoding="utf-8")
    if trusted:
        allow = directory / ALLOW_LIST_NAME
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with allow.open("a", encoding="utf-8") as fh:
            fh.write(f"{digest} {path.name}\n")
        os.chmod(allow, 0o600)
    return path


def plugin_model_source(code: str, evaluate_body: str, extra: str = "") -> str:
    """Вихідний код плагіна-моделі з одним входом ``x`` і довільним тілом ``evaluate``."""
    return f'''
import os, time
import numpy as np
from mcunc.domain.models import InputDescriptor, ModelOutputs, TrajectoryModel, TrajectoryPoints
from mcunc.domain.types import Quantity
{extra}

class Model(TrajectoryModel):
    plugin_kind = "model"
    code = "{code}"
    version = "1.0.0"
    description = "test plugin"
    inputs = (InputDescriptor("x1", "1", "x1", 0.0), InputDescriptor("x2", "1", "x2", 0.0))

    def evaluate(self, x, settings):
{evaluate_body}

    def trajectories(self, x, settings, time_step_s, max_points):
        return [TrajectoryPoints(np.zeros((1, 4)), False) for _ in range(x.shape[0])]

MCUNC_PLUGINS = [Model()]
'''


LINEAR_BODY = '''        y = 2.0 * x[:, 0] - 3.0 * x[:, 1]
        return ModelOutputs({q: y.copy() for q in Quantity}, np.zeros(x.shape[0], dtype=bool))'''

LINEAR_INPUTS = [
    {"ordinal": 0, "code": "x1", "unit": "1", "distribution": {"normal": {"mean": 1.0, "std": 0.5}}},
    {"ordinal": 1, "code": "x2", "unit": "1", "distribution": {"normal": {"mean": -2.0, "std": 0.3}}},
]
