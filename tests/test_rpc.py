"""IF-A: JSON-RPC 2.0, middleware, модель помилок і безпека контракту (2.5.1, 2.5.6, 2.4.2;
SRS-IF-03, SRS-NFR-ROB-01, SRS-FUN-24, SRS-FUN-25, SRS-FUN-51)."""

from __future__ import annotations

import itertools
import json
import subprocess
import sys
import time
from typing import Any

import pytest
from conftest import SRC, example_config
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from mcunc.application.context import AccessMode
from mcunc.inbound.rpc_server import MAX_FRAME, RpcServer
from mcunc.middleware.pipeline import SERVICE, AccessPolicyGuard


class _Sink:
    def __init__(self) -> None:
        self.frames: list[dict[str, Any]] = []

    def __call__(self, data: bytes) -> None:
        self.frames.append(json.loads(data))


def rpc(server: RpcServer, method: str, params: dict[str, Any], id_: int = 1) -> dict[str, Any]:
    line = json.dumps({"jsonrpc": "2.0", "id": id_, "method": method, "params": params}).encode()
    out = server.handle_line(line)
    assert out is not None
    return out


@pytest.fixture
def server(make_engine) -> RpcServer:
    return RpcServer(make_engine(), _Sink())


def _reason(resp: dict[str, Any]) -> str:
    return next(d["reason"] for d in resp["error"]["data"]["details"] if d["@type"].endswith("ErrorInfo"))


def test_all_13_methods_have_access_option_and_handler(make_engine) -> None:
    engine = make_engine()
    guard = AccessPolicyGuard(AccessMode.GUEST, engine.ctx.logger)
    assert len(guard.methods) == 13 == len(SERVICE.methods)


def test_protocol_errors(server: RpcServer) -> None:
    assert server.handle_line(b"{not json")["error"]["code"] == -32700
    assert server.handle_line(b'{"jsonrpc":"2.0","id":1,"method":"X","params":{},"params":{}}')["error"]["code"] == \
        -32700  # дублікат ключа
    assert server.handle_line(b'{"jsonrpc":"2.0","id":1,"method":"GetRun","params":{"name":NaN}}')["error"][
        "code"] == -32700
    assert server.handle_line(b'[1,2]')["error"]["code"] == -32600
    assert server.handle_line(b'{"jsonrpc":"1.0","id":1,"method":"GetRun"}')["error"]["code"] == -32600
    assert rpc(server, "Nope", {})["error"]["code"] == -32601
    deep = b'{"jsonrpc":"2.0","id":1,"method":"GetRun","params":' + b'{"a":' * 40 + b"1" + b"}" * 40 + b"}"
    assert server.handle_line(deep)["error"]["code"] == -32700
    big = server.handle_line(b"x" * (MAX_FRAME + 1))
    assert big["error"]["code"] == -32600 and big["error"]["data"]["details"][0]["reason"] == "MESSAGE_TOO_LARGE"
    assert server.handle_line(b'{"jsonrpc":"2.0","method":"GetEngineInfo","params":{}}') is None  # нотифікація


def test_unknown_fields_and_output_only_fields_rejected(server: RpcServer) -> None:
    resp = rpc(server, "GetRun", {"nam": "x"})
    assert resp["error"]["code"] == -32602
    exp = rpc(server, "CreateExperiment", {"experiment": example_config()["experiment"]})["result"]
    run = dict(example_config()["run"], status="RUN_STATUS_SUCCEEDED")
    resp = rpc(server, "CreateRun", {"parent": exp["name"], "run": run})
    assert resp["error"]["code"] == -32602
    fields = resp["error"]["data"]["details"][0]["fieldViolations"]
    assert {"field": "run.status", "description": "output-only field"} in fields
    bad_exp = dict(example_config()["experiment"], etag="5")
    assert rpc(server, "CreateExperiment", {"experiment": bad_exp})["error"]["code"] == -32602


@pytest.mark.req("SRS-FUN-17")
def test_correlation_not_positive_definite(server: RpcServer) -> None:
    exp = example_config()["experiment"]
    exp["correlations"] = [{"i": 0, "j": 1, "rho": 0.9}, {"i": 0, "j": 2, "rho": 0.9}, {"i": 1, "j": 2, "rho": -0.9}]
    resp = rpc(server, "CreateExperiment", {"experiment": exp})
    assert resp["error"]["code"] == -32602 and _reason(resp) == "CORRELATION_NOT_POSITIVE_DEFINITE"


def test_model_and_input_checks(server: RpcServer) -> None:
    exp = example_config()["experiment"]
    exp["model"] = {"code": "m9_unknown", "version": "1.0.0"}
    resp = rpc(server, "CreateExperiment", {"experiment": exp})
    assert resp["error"]["data"]["code"] == 9 and _reason(resp) == "MODEL_NOT_REGISTERED"
    exp = example_config()["experiment"]
    exp["inputs"][0]["code"] = "speed"
    assert _reason(rpc(server, "CreateExperiment", {"experiment": exp})) == "UNKNOWN_MODEL_INPUT"


def test_run_limits(server: RpcServer) -> None:
    exp = rpc(server, "CreateExperiment", {"experiment": example_config()["experiment"]})["result"]
    run = dict(example_config()["run"], workers=256)
    assert _reason(rpc(server, "CreateRun", {"parent": exp["name"], "run": run})) == "WORKERS_EXCEED_LIMIT"
    run = dict(example_config()["run"], kind="RUN_KIND_SOBOL", sobolLog2N=18, nMax=100_000)
    run.pop("adaptive")
    assert _reason(rpc(server, "CreateRun", {"parent": exp["name"], "run": run})) in (
        "SOBOL_BUDGET_EXCEEDS_N_MAX", "SOBOL_REQUIRES_INDEPENDENT_INPUTS")
    run = dict(example_config()["run"], workers=4, chunkSize=1_000_000)
    resp = rpc(server, "CreateRun", {"parent": exp["name"], "run": run})
    assert resp["error"]["code"] == -32602  # CEL run.in_flight_memory: workers × chunk_size ≤ 3 355 443
    assert any("3355443" in v["description"] for v in resp["error"]["data"]["details"][0]["fieldViolations"])


def test_idempotent_create(server: RpcServer) -> None:
    params = {"experiment": example_config()["experiment"], "requestId": "c1d7e2a4-5b6f-4a3c-9d8e-7f6a5b4c3d2e"}
    a = rpc(server, "CreateExperiment", params)["result"]
    b = rpc(server, "CreateExperiment", params)["result"]
    assert a["name"] == b["name"]
    other = dict(params, experiment=dict(params["experiment"], title="інший"))
    resp = rpc(server, "CreateExperiment", other)
    assert resp["error"]["data"]["code"] == 6  # ALREADY_EXISTS


@pytest.mark.req("SRS-FUN-51")
def test_reproduce_denied_in_guest_mode(server: RpcServer) -> None:
    resp = rpc(server, "ReproduceRun", {"name": "experiments/9b2e6f3a-4c1d-4e8b-a7f2-3d5c8e1b0a94/runs/"
                                                "5e8a1c2d-3b4f-4d6e-8a9b-0c1d2e3f4a5b"})
    assert resp["error"]["data"]["code"] == 7 and _reason(resp) == "ACCESS_MODE_INSUFFICIENT"


def test_one_active_run_and_run_terminal(server: RpcServer) -> None:
    exp = rpc(server, "CreateExperiment", {"experiment": example_config()["experiment"]})["result"]
    run = dict(example_config()["run"], workers=1, nMax=5_000_000, chunkSize=2_000)
    run.pop("adaptive")
    first = rpc(server, "CreateRun", {"parent": exp["name"], "run": run})["result"]
    second = rpc(server, "CreateRun", {"parent": exp["name"], "run": run})
    assert second["error"]["data"]["code"] == 8 and _reason(second) == "RUN_ACTIVE"
    assert any(d.get("retryDelay") == "5s" for d in second["error"]["data"]["details"])
    cancelled = rpc(server, "CancelRun", {"name": first["name"]})["result"]
    assert cancelled["status"] == "RUN_STATUS_CANCELLED"
    again = rpc(server, "CancelRun", {"name": first["name"]})
    assert _reason(again) == "RUN_TERMINAL"
    assert _reason(rpc(server, "GetRunResult", {"name": first["name"]})) == "RUN_NOT_SUCCEEDED"


def test_trajectory_bundle_limits(server: RpcServer) -> None:
    exp = rpc(server, "CreateExperiment", {"experiment": example_config()["experiment"]})["result"]
    run = dict(example_config()["run"], workers=1, nMax=2000, chunkSize=1000)
    run.pop("adaptive")
    name = rpc(server, "CreateRun", {"parent": exp["name"], "run": run})["result"]["name"]
    for _ in range(200):
        if rpc(server, "GetRun", {"name": name})["result"]["status"] == "RUN_STATUS_SUCCEEDED":
            break
        time.sleep(0.05)
    ok = rpc(server, "GetTrajectoryBundle", {"name": name, "sampleIndices": ["0", "1999"], "timeStepS": 0.5})
    assert [t.get("sampleIndex", "0") for t in ok["result"]["trajectories"]] == ["0", "1999"]
    out = rpc(server, "GetTrajectoryBundle", {"name": name, "sampleIndices": ["2000"], "timeStepS": 0.5})
    assert _reason(out) == "SAMPLE_INDEX_OUT_OF_RANGE"
    huge = rpc(server, "GetTrajectoryBundle", {"name": name, "sampleIndices": [str(i) for i in range(200)],
                                               "timeStepS": 0.0001})
    assert _reason(huge) == "BUNDLE_TOO_LARGE"


JSON_SCALARS = st.one_of(st.none(), st.booleans(), st.integers(-2**70, 2**70), st.floats(allow_nan=False),
                         st.text(max_size=20))
JSON_VALUES = st.recursive(JSON_SCALARS, lambda c: st.lists(c, max_size=4) | st.dictionaries(st.text(max_size=8), c,
                                                                                               max_size=4),
                           max_leaves=12)
FIELD_NAMES = st.sampled_from(["name", "parent", "run", "experiment", "kind", "nMax", "chunkSize", "workers",
                               "sampleIndices", "timeStepS", "format", "outputDir", "fileName", "etag", "pageSize",
                               "pageToken", "requestId", "quantities", "analysis", "inputs", "model", "integrator"])
PARAMS = st.dictionaries(FIELD_NAMES, JSON_VALUES, max_size=5)
METHODS = st.sampled_from([m.name for m in SERVICE.methods] + ["Bogus"])


@pytest.mark.req("SRS-NFR-ROB-01")
@settings(max_examples=10_000, deadline=None, suppress_health_check=list(HealthCheck), derandomize=True)
@given(method=METHODS, params=PARAMS, raw=st.binary(max_size=64), use_raw=st.integers(0, 9))
def test_fuzz_no_unhandled_exceptions(make_engine, method: str, params: dict[str, Any], raw: bytes,
                                      use_raw: int) -> None:
    """≥ 10^4 згенерованих Hypothesis запитів: кожен дає коректну відповідь JSON-RPC, без винятків."""
    server = _fuzz_server(make_engine)
    if method in ("CreateRun", "ReproduceRun", "CancelRun", "ExportReport"):
        params = {k: v for k, v in params.items() if k not in ("run",)}
    if use_raw == 0:
        line = raw
    else:
        try:
            line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        except (ValueError, OverflowError):
            line = raw
    out = server.handle_line(line)
    if out is not None:
        assert out["jsonrpc"] == "2.0" and ("result" in out or "error" in out)
        if "error" in out:
            assert out["error"]["code"] in (-32700, -32600, -32601, -32602, -32000)
            json.dumps(out)


_FUZZ: dict[str, RpcServer] = {}


def _fuzz_server(make_engine) -> RpcServer:
    if "server" not in _FUZZ:
        _FUZZ["server"] = RpcServer(make_engine(), _Sink())
    return _FUZZ["server"]


@pytest.mark.req("SRS-FUN-25")
def test_serve_over_stdio_with_notifications(tmp_path) -> None:
    proc = subprocess.Popen([sys.executable, "-m", "mcunc", "--access-mode", "guest", "--executor", "sequential",
                             "--log-file", str(tmp_path / "l.jsonl"), "serve"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, cwd=str(SRC))

    def send(obj: dict[str, Any]) -> None:
        assert proc.stdin is not None
        proc.stdin.write((json.dumps(obj) + "\n").encode())
        proc.stdin.flush()

    def recv() -> dict[str, Any]:
        assert proc.stdout is not None
        return json.loads(proc.stdout.readline())

    try:
        cfg = example_config()
        send({"jsonrpc": "2.0", "id": 1, "method": "CreateExperiment", "params": {"experiment": cfg["experiment"]}})
        exp = recv()["result"]
        run_cfg = dict(cfg["run"], workers=1, nMax=20_000)
        run_cfg.pop("adaptive")
        send({"jsonrpc": "2.0", "id": 2, "method": "CreateRun", "params": {"parent": exp["name"], "run": run_cfg}})
        run = recv()["result"]
        send({"jsonrpc": "2.0", "id": 3, "method": "WatchRun", "params": {"name": run["name"]}})
        events, times = [], []
        while True:
            msg = recv()
            if msg.get("method") == "RunEvent":
                events.append(msg["params"])
                times.append(time.monotonic())
                if msg["params"]["status"] in ("RUN_STATUS_SUCCEEDED", "RUN_STATUS_FAILED"):
                    break
        assert events[-1]["status"] == "RUN_STATUS_SUCCEEDED"
        assert all("eventTime" in e for e in events)
        gaps = [b - a for a, b in itertools.pairwise(times)]
        assert all(g >= 0.05 for g in gaps[:-1])  # ≤ 10 подій/с (з допуском на планувальник ОС)
    finally:
        assert proc.stdin is not None
        proc.stdin.close()
        assert proc.wait(30) == 0


def test_serve_refuses_non_pipe_stdin(tmp_path) -> None:
    f = tmp_path / "in.txt"
    f.write_text("")
    with f.open("rb") as fh:
        res = subprocess.run([sys.executable, "-m", "mcunc", "--access-mode", "guest", "serve"], stdin=fh,
                             capture_output=True, cwd=str(SRC), timeout=60)
    assert res.returncode == 64


@pytest.mark.req("SRS-FUN-21")
def test_serve_with_process_pool_survives_runs(tmp_path) -> None:
    """Ядро в режимі serve з пулом процесів (як у GUI): три запуски зі зміною P, ядро не завершується."""
    log = tmp_path / "engine.jsonl"
    proc = subprocess.Popen([sys.executable, "-m", "mcunc", "--access-mode", "guest", "--max-workers", "2",
                             "--log-file", str(log), "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, cwd=str(SRC))
    assert proc.stdin is not None and proc.stdout is not None
    ids = itertools.count(1)

    def call(method: str, params: dict[str, Any]) -> dict[str, Any]:
        rid = next(ids)
        proc.stdin.write((json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}) + "\n")
                         .encode())
        proc.stdin.flush()
        while True:
            line = proc.stdout.readline()
            if not line:
                err = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
                log_text = log.read_text(encoding="utf-8") if log.exists() else ""
                pytest.fail(f"engine exited (code {proc.poll()})\nstderr:\n{err}\nlog:\n{log_text}")
            msg = json.loads(line)
            if msg.get("id") == rid:
                return msg

    try:
        cfg = example_config()
        exp = call("CreateExperiment", {"experiment": cfg["experiment"]})["result"]
        run_cfg = dict(cfg["run"], nMax=10_000, chunkSize=2_500)
        run_cfg.pop("adaptive")
        # зміна P між запусками перестворює пул під час сеансу (породження процесів під час читання stdin)
        for workers in (2, 1, 2):
            run = call("CreateRun", {"parent": exp["name"], "run": dict(run_cfg, workers=workers)})["result"]
            deadline = time.monotonic() + 120
            status = run["status"]
            while status not in ("RUN_STATUS_SUCCEEDED", "RUN_STATUS_FAILED", "RUN_STATUS_CANCELLED"):
                assert time.monotonic() < deadline
                time.sleep(0.2)
                status = call("GetRun", {"name": run["name"]})["result"]["status"]
            assert status == "RUN_STATUS_SUCCEEDED"
        assert proc.poll() is None
    finally:
        proc.stdin.close()
        proc.wait(60)
