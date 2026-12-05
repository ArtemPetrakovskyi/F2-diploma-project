"""VER-11, VER-12: CLI, звіти, журнал (SRS-FUN-57…61, SRS-NFR-OBS-01; 2.4.2 пп. 2, 6, 13)."""

from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest
from conftest import EXAMPLE, SRC, example_config

from mcunc.inbound.cli import main

QUIET = ["--executor", "sequential"]


def cli(*args: str, tmp: Path, mode: str = "user") -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, MCUNC_HOME=str(tmp / "home"))
    cmd = [sys.executable, "-m", "mcunc", "--access-mode", mode, "--db", str(tmp / "p.db"), *QUIET, *args]
    return subprocess.run(cmd, capture_output=True, text=True, cwd=str(SRC), env=env, timeout=300)


def small_config(tmp: Path, **run: object) -> Path:
    cfg = example_config()
    cfg["run"].update({"nMax": 4000, "chunkSize": 1000, "workers": 1, **run})
    cfg["run"].pop("adaptive", None)
    path = tmp / "exp.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path


@pytest.mark.req("SRS-FUN-57")
@pytest.mark.req("SRS-FUN-58")
@pytest.mark.req("SRS-FUN-59")
@pytest.mark.req("SRS-FUN-60")
def test_cli_run_reproduce_validate_export(tmp_path: Path) -> None:
    res = cli("run", "--experiment", str(small_config(tmp_path)), "--quiet", "--seed", "5", tmp=tmp_path)
    assert res.returncode == 0, res.stderr
    run = json.loads(res.stdout.splitlines()[0])
    assert run["status"] == "RUN_STATUS_SUCCEEDED" and run["rootSeed"] == "5"
    name = run["name"]
    rep = cli("reproduce", name, "--quiet", tmp=tmp_path)
    assert rep.returncode == 0 and json.loads(rep.stdout)["reproductionMatch"] is True
    val = cli("validate", name, tmp=tmp_path)
    assert val.returncode == 0 and "RANGE" in val.stdout
    out = tmp_path / "reports"
    out.mkdir()
    files = {}
    for fmt in ("pdf", "html", "csv"):
        r = cli("export", name, "--format", fmt, "--out", str(out), tmp=tmp_path)
        assert r.returncode == 0, r.stderr
        files[fmt] = Path(json.loads(r.stdout)["path"])
    assert files["pdf"].read_bytes().startswith(b"%PDF")
    HTMLParser().feed(files["html"].read_text(encoding="utf-8"))
    rows = list(csv.reader(io.StringIO(files["csv"].read_text(encoding="utf-8"))))
    assert rows[0][0] == "section" and any(r[0] == "statistic" for r in rows)
    if os.name == "posix":
        assert (files["pdf"].stat().st_mode & 0o777) == 0o600


@pytest.mark.req("SRS-FUN-57")
def test_cli_exit_codes(tmp_path: Path) -> None:
    bad = cli("run", "--experiment", str(small_config(tmp_path, nMax=0)), "--quiet", tmp=tmp_path)
    assert bad.returncode == 2 and "run.n_max" in bad.stderr
    assert cli("bogus-command", tmp=tmp_path).returncode == 2
    missing = "experiments/9b2e6f3a-4c1d-4e8b-a7f2-3d5c8e1b0a94/runs/5e8a1c2d-3b4f-4d6e-8a9b-0c1d2e3f4a5b"
    assert cli("validate", missing, tmp=tmp_path).returncode == 4
    guest = cli("reproduce", missing, tmp=tmp_path, mode="guest")
    assert guest.returncode == 4 and "PERMISSION_DENIED" in guest.stderr
    # FAILED -> 3: площина падіння вище вершини для всіх траєкторій
    cfg = example_config()
    cfg["experiment"]["impactHeightM"] = 1e6
    cfg["run"].update({"nMax": 2000, "chunkSize": 1000, "workers": 1})
    cfg["run"].pop("adaptive")
    path = tmp_path / "fail.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    failed = cli("run", "--experiment", str(path), "--quiet", tmp=tmp_path)
    assert failed.returncode == 3 and json.loads(failed.stdout)["status"] == "RUN_STATUS_FAILED"


def test_cli_in_process_info(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--access-mode", "guest", "--executor", "sequential", "info"]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["apiVersion"] == "mcunc.v1" and len(info["models"]) == 3


def test_report_injection_safe(tmp_path: Path) -> None:
    cfg = example_config()
    cfg["experiment"]["title"] = "=HYPERLINK(\"http://x\")<script>alert(1)</script>"
    cfg["run"].update({"nMax": 2000, "chunkSize": 1000, "workers": 1})
    cfg["run"].pop("adaptive")
    path = tmp_path / "inj.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    run = json.loads(cli("run", "--experiment", str(path), "--quiet", tmp=tmp_path).stdout)
    out = tmp_path / "r"
    out.mkdir()
    html = Path(json.loads(cli("export", run["name"], "--format", "html", "--out", str(out), tmp=tmp_path)
                           .stdout)["path"]).read_text(encoding="utf-8")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "default-src 'none'" in html
    csv_text = Path(json.loads(cli("export", run["name"], "--format", "csv", "--out", str(out), tmp=tmp_path)
                               .stdout)["path"]).read_text(encoding="utf-8")
    title_row = next(r for r in csv.reader(io.StringIO(csv_text)) if r[1] == "title")
    assert title_row[4].startswith("'=")


def test_export_path_checks(tmp_path: Path) -> None:
    run = json.loads(cli("run", "--experiment", str(small_config(tmp_path)), "--quiet", tmp=tmp_path).stdout)
    out = tmp_path / "rep"
    out.mkdir()
    assert cli("export", run["name"], "--format", "csv", "--out", "relative", tmp=tmp_path).returncode == 2
    assert cli("export", run["name"], "--format", "csv", "--out", str(out / "missing"), tmp=tmp_path).returncode == 2
    assert cli("export", run["name"], "--format", "csv", "--out", str(out), "--file-name", "../x.csv",
               tmp=tmp_path).returncode == 2
    if os.name == "posix":
        (out / "link.csv").symlink_to(tmp_path / "target.csv")
        assert cli("export", run["name"], "--format", "csv", "--out", str(out), "--file-name", "link.csv",
                   "--overwrite", tmp=tmp_path).returncode == 2
    assert cli("export", run["name"], "--format", "csv", "--out", str(out), "--file-name", "a.csv",
               tmp=tmp_path).returncode == 0
    assert cli("export", run["name"], "--format", "csv", "--out", str(out), "--file-name", "a.csv",
               tmp=tmp_path).returncode == 4  # ALREADY_EXISTS


@pytest.mark.req("SRS-FUN-61")
@pytest.mark.req("SRS-NFR-OBS-01")
def test_json_lines_log_fields(tmp_path: Path) -> None:
    log = tmp_path / "run.jsonl"
    env = dict(os.environ, MCUNC_HOME=str(tmp_path / "home"))
    cfg = small_config(tmp_path)
    for fail in (False, True):
        if fail:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            data["experiment"]["impactHeightM"] = 1e6
            cfg.write_text(json.dumps(data), encoding="utf-8")
        subprocess.run([sys.executable, "-m", "mcunc", "--access-mode", "guest", *QUIET, "--log-file", str(log),
                        "run", "--experiment", str(cfg), "--quiet"], cwd=str(SRC), env=env, capture_output=True,
                       timeout=300)
    records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    run_records = [r for r in records if r["event"].startswith("RUN_")]
    assert {r["event"] for r in run_records} == {"RUN_SUCCEEDED", "RUN_FAILED"}
    for r in run_records:
        for key in ("timestamp", "level", "run_id", "seed", "N", "model", "duration"):
            assert key in r
        assert r["timestamp"].endswith("Z")
    for r in records:
        assert "\n" not in json.dumps(r)
        assert {"timestamp", "level", "event"} <= set(r)


def test_example_file_is_valid_protojson() -> None:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    from google.protobuf import json_format

    from mcunc.v1 import compute_engine_pb2 as pb

    json_format.ParseDict(data["experiment"], pb.Experiment())
    json_format.ParseDict(data["run"], pb.Run())


@pytest.mark.req("SRS-NFR-PORT-01")
def test_cli_output_is_utf8_with_legacy_pipe_encoding(tmp_path: Path) -> None:
    """Регресія Windows: stdout у pipe з кодуванням локалі (cp1252) — вивід усе одно UTF-8."""
    env = dict(os.environ, MCUNC_HOME=str(tmp_path / "home"), PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
    cmd = [sys.executable, "-m", "mcunc", "--access-mode", "guest", "info"]
    res = subprocess.run(cmd, capture_output=True, cwd=str(SRC), env=env, timeout=120, check=False)
    assert res.returncode == 0, res.stderr.decode("utf-8", "replace")
    info = json.loads(res.stdout.decode("utf-8"))
    assert any("Початкова швидкість" in q["description"] for m in info["models"] for q in m["inputs"])
