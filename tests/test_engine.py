"""VER-04: паралельний рушій Монте-Карло (SRS-FUN-19…29, SRS-NFR-REPR-01, SRS-NFR-PERF-04,
SRS-NFR-RES-02, SRS-NFR-REL-02). Інжекція збоїв — через тестові плагіни в робочих процесах."""

from __future__ import annotations

import math
import threading
import time
from pathlib import Path

import numpy as np
import psutil
import pytest
from conftest import example_config
from helpers import (
    create_experiment,
    create_run,
    install_plugin,
    plugin_model_source,
    run_to_end,
    small_run,
    wait_terminal,
    with_model,
)

from mcunc.adapters.executor import SequentialExecutor
from mcunc.application.context import AccessMode
from mcunc.domain.chunks import ChunkTask
from mcunc.domain.coordinator import CoordinatorPlan, MonteCarloCoordinator
from mcunc.domain.registry import PluginRegistry
from mcunc.domain.types import AdaptiveStop, Quantity, RunStatus
from mcunc.v1 import compute_engine_pb2 as pb
from mcunc.v1 import types_pb2 as tpb

RUN_ID = "9b2e6f3a-4c1d-4e8b-a7f2-3d5c8e1b0a94"


def _children() -> list[psutil.Process]:
    return [p for p in psutil.Process().children(recursive=True) if p.is_running()]


def _digests(engine, name: str) -> list[tuple[int, Quantity, str]]:
    return engine.ctx.repository.load_digests(name.rsplit("/", 1)[-1])


@pytest.mark.req("SRS-NFR-REPR-01")
@pytest.mark.req("SRS-FUN-20")
@pytest.mark.req("SRS-FUN-21")
@pytest.mark.req("SRS-FUN-22")
def test_bitwise_identical_for_p_1_2_4(make_engine) -> None:
    engine = make_engine(executor="process", max_workers=4)
    exp = example_config()["experiment"]
    digests, samples = [], []
    for p in (1, 2, 4):
        final, _ = run_to_end(engine, exp, small_run(n_max=24_000, chunk=3_000, workers=p, rootSeed="123456789"))
        assert final.status == pb.RUN_STATUS_SUCCEEDED and final.workers == p
        digests.append(_digests(engine, final.name))
        samples.append(engine.ctx.repository.load_samples(final.name.rsplit("/", 1)[-1], Quantity.RANGE))
    assert len(digests[0]) == 8 * 5
    assert digests[0] == digests[1] == digests[2]
    assert np.array_equal(samples[0], samples[1]) and np.array_equal(samples[1], samples[2])


@pytest.mark.req("SRS-NFR-REPR-01")
def test_sequential_and_process_pool_agree(make_engine) -> None:
    exp = example_config()["experiment"]
    run = small_run(n_max=6_000, chunk=1_500, workers=2, rootSeed="99")
    a = make_engine(executor="sequential", max_workers=2)
    b = make_engine(executor="process", max_workers=2)
    fa, _ = run_to_end(a, exp, run)
    fb, _ = run_to_end(b, exp, run)
    assert _digests(a, fa.name) == _digests(b, fb.name)


@pytest.mark.req("SRS-FUN-19")
@pytest.mark.req("SRS-FUN-23")
def test_n_range_and_seed_returned(make_engine) -> None:
    engine = make_engine()
    exp = create_experiment(engine, example_config()["experiment"])
    from mcunc.domain.errors import McuncError

    for bad in (0, 10_000_001):
        with pytest.raises(McuncError) as err:
            create_run(engine, exp.name, small_run(n_max=bad))
        assert err.value.field_violations[0].field == "run.n_max"
    run = create_run(engine, exp.name, small_run(n_max=1, chunk=1))
    assert 0 <= run.root_seed <= 2**63 - 1
    final = wait_terminal(engine, run.name)
    assert final.status == pb.RUN_STATUS_SUCCEEDED and final.progress.n_completed == 1


@pytest.mark.req("SRS-FUN-26")
@pytest.mark.req("SRS-FUN-25")
def test_adaptive_n_grows_planned_chunks(make_engine) -> None:
    engine = make_engine()
    seen: list[tuple[int, int]] = []
    exp = create_experiment(engine, example_config()["experiment"])
    run = create_run(engine, exp.name, small_run(n_max=200_000, chunk=5_000, rootSeed="5",
                                                 adaptive={"quantity": "QUANTITY_RANGE", "targetStdError": 0.3}))
    sub = engine.services.queries.watch(run.name)
    while True:
        ev = sub.take(timeout=1.0)
        if ev is None:
            continue
        seen.append((ev.progress.completed_chunks, ev.progress.planned_chunks))
        if ev.terminal:
            break
    final = wait_terminal(engine, run.name)
    assert final.status == pb.RUN_STATUS_SUCCEEDED and final.target_reached
    planned = [p for _, p in seen]
    assert planned[0] == 4 and max(planned) > 4  # пілот 2·10^4, далі N зростає (A1.1)
    result = engine.pipeline.call("GetRunResult", pb.GetRunResultRequest(name=final.name))
    stats_range = next(s for s in result.statistics if s.quantity == tpb.QUANTITY_RANGE)
    assert stats_range.std_error_mean <= 0.3


@pytest.mark.req("SRS-FUN-26")
def test_adaptive_target_unreachable_stops_at_n_max(make_engine) -> None:
    engine = make_engine()
    final, _ = run_to_end(engine, example_config()["experiment"],
                          small_run(n_max=6_000, chunk=2_000,
                                    adaptive={"quantity": "QUANTITY_RANGE", "targetStdError": 1e-6}))
    assert final.status == pb.RUN_STATUS_SUCCEEDED
    assert final.HasField("target_reached") and not final.target_reached
    assert final.progress.n_completed == 6_000


@pytest.mark.req("SRS-FUN-27")
@pytest.mark.req("SRS-FUN-28")
def test_failure_rate_exceeded(make_engine) -> None:
    """Площина падіння біля вершини: частина траєкторій невдала → FAILED / FAILURE_RATE_EXCEEDED."""
    engine = make_engine()
    exp = with_model(example_config()["experiment"], "m1_vacuum", inputs=[
        {"ordinal": 0, "code": "v0", "unit": "m/s", "distribution": {"normal": {"mean": 100, "std": 3}}},
        {"ordinal": 1, "code": "elevation", "unit": "deg", "fixedValue": 45},
    ], impactHeightM=250.0)
    final, _ = run_to_end(engine, exp, small_run(n_max=20_000, chunk=2_000))
    assert final.status == pb.RUN_STATUS_FAILED
    assert final.failure_reason == pb.FAILURE_REASON_FAILURE_RATE_EXCEEDED
    assert final.progress.n_failed > 0


@pytest.mark.req("SRS-FUN-27")
def test_small_failure_fraction_is_excluded_and_reported(make_engine) -> None:
    engine = make_engine()
    exp = with_model(example_config()["experiment"], "m1_vacuum", inputs=[
        {"ordinal": 0, "code": "v0", "unit": "m/s", "distribution": {"normal": {"mean": 100, "std": 3}}},
        {"ordinal": 1, "code": "elevation", "unit": "deg", "fixedValue": 45},
    ], impactHeightM=214.0)
    final, result = run_to_end(engine, exp, small_run(n_max=20_000, chunk=2_000, rootSeed="3"))
    assert final.status == pb.RUN_STATUS_SUCCEEDED
    assert 0 < final.progress.n_failed <= 200
    assert result is not None
    assert result.statistics[0].sample_size == 20_000 - final.progress.n_failed


@pytest.mark.req("SRS-FUN-24")
@pytest.mark.req("SRS-NFR-PERF-04")
@pytest.mark.req("SRS-NFR-RES-02")
def test_cancel_within_two_seconds_without_orphans(make_engine) -> None:
    engine = make_engine(executor="process", max_workers=2)
    exp = create_experiment(engine, example_config()["experiment"])
    run = create_run(engine, exp.name, small_run(n_max=2_000_000, chunk=5_000, workers=2))
    deadline = time.monotonic() + 60
    while engine.pipeline.call("GetRun", pb.GetRunRequest(name=run.name)).progress.completed_chunks < 1:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    pids = engine.ctx.executor.worker_pids()
    assert pids
    t0 = time.monotonic()
    cancelled = engine.pipeline.call("CancelRun", pb.CancelRunRequest(name=run.name))
    elapsed = time.monotonic() - t0
    assert cancelled.status == pb.RUN_STATUS_CANCELLED
    assert elapsed <= 2.0
    assert not any(psutil.pid_exists(p) and psutil.Process(p).status() != psutil.STATUS_ZOMBIE for p in pids)
    assert engine.ctx.repository.load_results(run.name.rsplit("/", 1)[-1]).statistics == {}


CRASH_BODY = '''        os._exit(13)'''
HANG_BODY = '''        time.sleep(120)
        return None'''


@pytest.mark.req("SRS-FUN-29")
@pytest.mark.req("SRS-NFR-REL-02")
@pytest.mark.req("SRS-NFR-RES-02")
def test_worker_crash_fails_run_within_five_seconds(make_engine, tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    install_plugin(plugins, "crasher", plugin_model_source("t_crash", CRASH_BODY))
    engine = make_engine(executor="process", max_workers=2, plugins_dir=str(plugins))
    exp = with_model(example_config()["experiment"], "t_crash", inputs=[
        {"ordinal": 0, "code": "x1", "unit": "1", "distribution": {"normal": {"mean": 0, "std": 1}}}])
    exp_msg = create_experiment(engine, exp)
    engine.ctx.executor.configure(2)
    engine.ctx.executor.warm_up()
    t0 = time.monotonic()
    run = create_run(engine, exp_msg.name, small_run(n_max=10_000, chunk=1_000, workers=2))
    final = wait_terminal(engine, run.name, timeout=30)
    assert time.monotonic() - t0 <= 5.0
    assert final.status == pb.RUN_STATUS_FAILED and final.failure_reason == pb.FAILURE_REASON_WORKER_CRASHED
    assert engine.ctx.repository.load_digests(run.name.rsplit("/", 1)[-1]) == []
    time.sleep(0.5)
    assert engine.ctx.executor.worker_pids() == []
    # пул відновлюється для наступного запуску
    ok, _ = run_to_end(engine, example_config()["experiment"], small_run(n_max=2_000, chunk=1_000, workers=2))
    assert ok.status == pb.RUN_STATUS_SUCCEEDED


@pytest.mark.req("SRS-FUN-29")
def test_chunk_timeout(make_engine, tmp_path: Path) -> None:
    plugins = tmp_path / "plugins"
    install_plugin(plugins, "hanger", plugin_model_source("t_hang", HANG_BODY))
    engine = make_engine(executor="process", max_workers=1, plugins_dir=str(plugins), chunk_timeout_s=1.5)
    exp = with_model(example_config()["experiment"], "t_hang", inputs=[
        {"ordinal": 0, "code": "x1", "unit": "1", "distribution": {"normal": {"mean": 0, "std": 1}}}])
    final, _ = run_to_end(engine, exp, small_run(n_max=1_000, chunk=1_000, workers=1), timeout=60)
    assert final.status == pb.RUN_STATUS_FAILED and final.failure_reason == pb.FAILURE_REASON_CHUNK_TIMEOUT


@pytest.mark.req("SRS-NFR-RES-02")
def test_no_orphan_processes_after_engine_close(make_engine) -> None:
    before = {p.pid for p in _children()}
    engine = make_engine(executor="process", max_workers=2)
    final, _ = run_to_end(engine, example_config()["experiment"], small_run(n_max=4_000, chunk=1_000, workers=2))
    assert final.status == pb.RUN_STATUS_SUCCEEDED
    engine.close()
    time.sleep(0.5)
    leftover = [p for p in _children() if p.pid not in before and p.status() != psutil.STATUS_ZOMBIE]
    assert leftover == []


@pytest.mark.req("SRS-FUN-25")
def test_coordinator_progress_events_monotonic(reference_inputs, rk4) -> None:
    registry = PluginRegistry.with_builtins()
    events = []

    def factory(k: int, m: int) -> ChunkTask:
        return ChunkTask(RUN_ID, k, 11, m, "m2_drag", "1.0.0", "", rk4, tuple(Quantity), 60.0, reference_inputs)

    coord = MonteCarloCoordinator(SequentialExecutor(registry), events.append)
    res = coord.run(CoordinatorPlan(10_000, 1_000, 1, factory), threading.Event())
    assert res.status == RunStatus.SUCCEEDED
    done = [e.completed_chunks for e in events]
    assert done == sorted(done) and done[-1] == 10
    assert all(e.planned_chunks == 10 and e.max_chunks == 10 for e in events)
    assert math.isclose(events[-1].fraction, 1.0)


@pytest.mark.req("SRS-FUN-26")
def test_coordinator_adaptive_rule(reference_inputs, rk4) -> None:
    registry = PluginRegistry.with_builtins()

    def factory(k: int, m: int) -> ChunkTask:
        return ChunkTask(RUN_ID, k, 42, m, "m2_drag", "1.0.0", "", rk4, tuple(Quantity), 60.0, reference_inputs)

    plan = CoordinatorPlan(200_000, 5_000, 1, factory, AdaptiveStop(Quantity.RANGE, 0.3))
    res = MonteCarloCoordinator(SequentialExecutor(registry)).run(plan, threading.Event())
    y = res.values(Quantity.RANGE)
    assert res.target_reached and np.std(y, ddof=1) / math.sqrt(y.size) <= 0.3
    assert res.planned_chunks > 4


def test_guest_mode_access(make_engine) -> None:
    engine = make_engine(mode=AccessMode.GUEST)
    assert engine.ctx.access_mode == AccessMode.GUEST


@pytest.mark.req("SRS-FUN-21")
def test_pool_reused_between_runs_same_workers(make_engine) -> None:
    """Регресія: пул, створений у потоці першого запуску, має пережити завершення цього потоку."""
    engine = make_engine(executor="process", max_workers=2)
    exp = example_config()["experiment"]
    first, _ = run_to_end(engine, exp, small_run(n_max=4_000, chunk=1_000, workers=2))
    pids = set(engine.ctx.executor.worker_pids())
    time.sleep(1.5)
    second, _ = run_to_end(engine, exp, small_run(n_max=4_000, chunk=1_000, workers=2))
    assert first.status == second.status == pb.RUN_STATUS_SUCCEEDED
    assert pids and pids == set(engine.ctx.executor.worker_pids())  # ті самі процеси (ADR-001, рішення 6)


@pytest.mark.req("SRS-NFR-RES-02")
def test_workers_exit_when_engine_killed(tmp_path: Path) -> None:
    """EF-02E: аварія Compute Engine (SIGKILL) — робочі процеси завершуються самі."""
    import json
    import os
    import signal
    import subprocess
    import sys

    if sys.platform == "win32":
        pytest.skip("SIGKILL недоступний у Windows")
    from conftest import SRC

    proc = subprocess.Popen([sys.executable, "-m", "mcunc", "--access-mode", "guest", "--log-file",
                             str(tmp_path / "l.jsonl"), "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            cwd=str(SRC))
    assert proc.stdin is not None and proc.stdout is not None
    cfg = example_config()
    run_cfg = dict(cfg["run"], workers=2, nMax=5_000_000, chunkSize=20_000)
    run_cfg.pop("adaptive")
    for i, (method, params) in enumerate([("CreateExperiment", {"experiment": cfg["experiment"]})]):
        proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n").encode())
    proc.stdin.flush()
    exp = json.loads(proc.stdout.readline())["result"]
    proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": 9, "method": "CreateRun",
                                  "params": {"parent": exp["name"], "run": run_cfg}}) + "\n").encode())
    proc.stdin.flush()
    json.loads(proc.stdout.readline())
    deadline = time.monotonic() + 60
    workers: list[psutil.Process] = []
    while time.monotonic() < deadline and len(workers) < 2:
        workers = psutil.Process(proc.pid).children(recursive=True)
        time.sleep(0.2)
    assert workers
    os.kill(proc.pid, signal.SIGKILL)
    proc.wait()
    _, alive = psutil.wait_procs(workers, timeout=5)
    assert alive == []
