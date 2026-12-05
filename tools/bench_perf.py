"""Бенчмарки NFR продуктивності і ресурсів (VER-13): SRS-NFR-PERF-01…03, SRS-NFR-RES-01.

    python tools/bench_perf.py --perf01 --repeats 3   # 10^6 траєкторій M2, RK4 0,05 с, P = 2
    python tools/bench_perf.py --perf02               # прискорення P = 2 відносно P = 1
    python tools/bench_perf.py --perf03               # Соболь d = 8, n = 2^15 (327 680 оцінювань)
    python tools/bench_perf.py --all --json out.json

Вимірювання виконуються через ту саму CommandBus, що й CLI/RPC (процесний пул spawn).
Сумарний RSS дерева процесів (ядро + робочі процеси) вимірюється psutil кожні 0,2 с.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import statistics
import sys
import threading
import time
from pathlib import Path
from typing import Any

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ["PYTHONPATH"] = str(ROOT / "src")

from google.protobuf import json_format  # noqa: E402

from mcunc.application.context import AccessMode  # noqa: E402
from mcunc.bootstrap.composition import EngineConfig, build_engine  # noqa: E402
from mcunc.v1 import compute_engine_pb2 as pb  # noqa: E402


def _experiment() -> dict:
    cfg = json.loads((ROOT / "examples" / "m2_reference.json").read_text(encoding="utf-8"))
    return cfg["experiment"]


class RssSampler:
    def __init__(self) -> None:
        self.peak = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        me = psutil.Process()
        while not self._stop.is_set():
            total = 0
            for p in [me, *me.children(recursive=True)]:
                with contextlib.suppress(psutil.Error):
                    total += p.memory_info().rss
            self.peak = max(self.peak, total)
            self._stop.wait(0.2)

    def __enter__(self) -> RssSampler:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join()


def run_once(engine, run: dict, timeout: float = 900.0) -> tuple[float, pb.Run]:  # type: ignore[no-untyped-def]
    exp = engine.pipeline.call("CreateExperiment",
                               pb.CreateExperimentRequest(experiment=json_format.ParseDict(_experiment(),
                                                                                         pb.Experiment())))
    req = pb.CreateRunRequest(parent=exp.name)
    req.run.CopyFrom(json_format.ParseDict(run, pb.Run()))
    t0 = time.perf_counter()
    queued = engine.pipeline.call("CreateRun", req)
    while True:
        cur = engine.pipeline.call("GetRun", pb.GetRunRequest(name=queued.name))
        if cur.status in (pb.RUN_STATUS_SUCCEEDED, pb.RUN_STATUS_FAILED, pb.RUN_STATUS_CANCELLED):
            break
        if time.perf_counter() - t0 > timeout:
            raise TimeoutError
        time.sleep(0.02)
    elapsed = time.perf_counter() - t0
    engine.services.runs.wait(queued.name.rsplit("/", 1)[-1], 60)
    return elapsed, cur


def mc_run(n: int, k: int, p: int, store: bool = False) -> dict:
    return {"kind": "RUN_KIND_MONTE_CARLO", "chunkSize": k, "workers": p, "nMax": n, "rootSeed": "20261205",
            "analysis": {"quantileLevels": [0.025, 0.5, 0.975], "coverageProbability": 0.95,
                         "bootstrapResamples": 0, "validateAgainstGum": False, "storeSamples": store}}


def perf01(repeats: int, workers: int, chunk: int) -> dict:
    engine = build_engine(EngineConfig(access_mode=AccessMode.GUEST, max_workers=workers))
    try:
        engine.ctx.executor.configure(workers)
        engine.ctx.executor.warm_up()  # type: ignore[attr-defined]
        times, peaks = [], []
        for _ in range(repeats):
            with RssSampler() as rss:
                elapsed, run = run_once(engine, mc_run(1_000_000, chunk, workers, store=True))
            assert run.status == pb.RUN_STATUS_SUCCEEDED, run
            times.append(elapsed)
            peaks.append(rss.peak)
        p95 = sorted(times)[max(0, round(0.95 * len(times)) - 1)]
        return {"requirement": "SRS-NFR-PERF-01 / SRS-NFR-RES-01", "n": 1_000_000, "workers": workers,
                "chunk_size": chunk, "times_s": [round(t, 2) for t in times], "p95_s": round(p95, 2),
                "median_s": round(statistics.median(times), 2), "peak_rss_mib": round(max(peaks) / 2**20, 1),
                "target_s": 60.0, "target_rss_mib": 1024}
    finally:
        engine.close()


def perf02(n: int, chunk: int, repeats: int = 5) -> dict:
    """Прискорення P = 2 відносно P = 1: прогони чергуються (P1, P2, P1, …), щоб дрейф навантаження
    віртуальної машини впливав на обидві серії однаково; прискорення — відношення медіан."""
    times: dict[int, list[float]] = {1: [], 2: []}
    engine = build_engine(EngineConfig(access_mode=AccessMode.GUEST, max_workers=2))
    try:
        for _ in range(repeats):
            for p in (1, 2):
                engine.ctx.executor.configure(p)
                engine.ctx.executor.warm_up()  # type: ignore[attr-defined]
                times[p].append(run_once(engine, mc_run(n, chunk, p))[0])
    finally:
        engine.close()
    t1, t2 = statistics.median(times[1]), statistics.median(times[2])
    return {"requirement": "SRS-NFR-PERF-02", "n": n, "chunk_size": chunk, "repeats": repeats,
            "t_p1_s": [round(t, 2) for t in times[1]], "t_p2_s": [round(t, 2) for t in times[2]],
            "median_p1_s": round(t1, 2), "median_p2_s": round(t2, 2), "speedup": round(t1 / t2, 3), "target": 1.8}


def perf03(workers: int) -> dict:
    engine = build_engine(EngineConfig(access_mode=AccessMode.GUEST, max_workers=workers))
    try:
        engine.ctx.executor.configure(workers)
        engine.ctx.executor.warm_up()  # type: ignore[attr-defined]
        exp = _experiment()
        exp["correlations"] = []
        run = mc_run(327_680, 16_384, workers)
        run.update({"kind": "RUN_KIND_SOBOL", "sobolLog2N": 15})
        exp_msg = engine.pipeline.call("CreateExperiment", pb.CreateExperimentRequest(
            experiment=json_format.ParseDict(exp, pb.Experiment())))
        req = pb.CreateRunRequest(parent=exp_msg.name)
        req.run.CopyFrom(json_format.ParseDict(run, pb.Run()))
        t0 = time.perf_counter()
        queued = engine.pipeline.call("CreateRun", req)
        engine.services.runs.wait(queued.name.rsplit("/", 1)[-1], 900)
        elapsed = time.perf_counter() - t0
        final = engine.pipeline.call("GetRun", pb.GetRunRequest(name=queued.name))
        assert final.status == pb.RUN_STATUS_SUCCEEDED, final
        return {"requirement": "SRS-NFR-PERF-03", "evaluations": 327_680, "workers": workers,
                "time_s": round(elapsed, 2), "target_s": 60.0}
    finally:
        engine.close()


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--perf01", action="store_true")
    ap.add_argument("--perf02", action="store_true")
    ap.add_argument("--perf03", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--chunk", type=int, default=10_000)
    ap.add_argument("--json", type=Path)
    return ap.parse_args()


def verdict(results: dict[str, Any]) -> bool:
    """PERF-01: p95 ≤ 60 с і RES-01: пік RSS ≤ 1 ГіБ; PERF-03: ≤ 60 с."""
    ok = True
    if "perf01" in results:
        ok &= results["perf01"]["p95_s"] <= 60.0 and results["perf01"]["peak_rss_mib"] <= 1024
    if "perf03" in results:
        ok &= results["perf03"]["time_s"] <= 60.0
    if "perf02" in results:
        ok &= results["perf02"]["speedup"] >= 1.8
    return ok


def main() -> int:
    args = parse_args()
    env = {"python": platform.python_version(), "platform": platform.platform(), "cpu_logical": os.cpu_count(),
           "cpu_physical": psutil.cpu_count(logical=False), "ram_gib": round(psutil.virtual_memory().total / 2**30, 1)}
    results: dict[str, Any] = {"environment": env}
    benches = {"perf01": lambda: perf01(args.repeats, args.workers, args.chunk),
               "perf02": lambda: perf02(200_000, args.chunk), "perf03": lambda: perf03(args.workers)}
    for key, bench in benches.items():
        if getattr(args, key) or args.all:
            results[key] = bench()
            print(json.dumps(results[key], ensure_ascii=False))
    if args.json:
        args.json.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if verdict(results) else 1


if __name__ == "__main__":
    sys.exit(main())
