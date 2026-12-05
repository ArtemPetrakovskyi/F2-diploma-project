"""Процес-записувач для перевірки SRS-NFR-REL-01: безперервно створює експерименти і запуски
та записує результати, доки не отримає SIGKILL."""

from __future__ import annotations

import sys
import uuid

import numpy as np

from mcunc.adapters.sqlite_repository import SqliteExperimentRepository
from mcunc.application.ports import RunCounters, RunResults, SampleChunk
from mcunc.domain.statistics import summarize
from mcunc.domain.types import (
    AnalysisOptions,
    DistributionSpec,
    Environment,
    ExperimentConfig,
    InputSpec,
    IntegratorSettings,
    Quantity,
    RunConfig,
    RunKind,
    SimulationSettings,
)


def main(path: str) -> None:
    repo = SqliteExperimentRepository(path)
    repo.register_models([("m2_drag", "1.0.0", None)])
    repo.recover_orphan_runs()  # як під час старту ядра: запуск, перерваний попереднім SIGKILL, → FAILED (EF-02E)
    env = Environment("0.1.0", "3.13.0", "2.5.0", "1.18.0", "test")
    config = ExperimentConfig("kill", "m2_drag", "1.0.0", SimulationSettings(IntegratorSettings("RK4", 0.05)),
                              (InputSpec(0, "v0", "m/s", None, DistributionSpec("NORMAL", (("MEAN", 1.0),
                                                                                          ("STD", 1.0)))),))
    rng = np.random.default_rng()
    print("READY", flush=True)
    while True:
        exp = repo.create_experiment(str(uuid.uuid4()), config, None)
        run_id = str(uuid.uuid4())
        repo.create_run(run_id, exp.uuid, RunConfig(RunKind.MONTE_CARLO, 1, 1000, 1, 5000, AnalysisOptions()), env)
        repo.mark_running(run_id, RunCounters(5000, 0, 0))
        values = rng.normal(size=1000)
        res = RunResults(statistics={q: summarize(values, [0.5]) for q in Quantity},
                         samples=[SampleChunk(q, k, 1000, "a" * 64, values) for q in Quantity for k in range(5)])
        repo.save_run_results(run_id, res, RunCounters(5000, 5000, 0), None, None)


if __name__ == "__main__":
    main(sys.argv[1])
