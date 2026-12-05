"""Димові тести зібраного застосунку в CI (Windows): процеси з тайм-аутами, діагностика при збої.

    python packaging/smoke_test.py dist/MCUncertainty
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

TIMEOUT_S = 240


def run(cmd: list[str], timeout: float, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    print("$", " ".join(cmd), flush=True)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env, stdin=subprocess.DEVNULL,
                          check=False)


def kill_tree(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, check=False)


def dump_logs(home: Path) -> None:
    logs = home / "logs"
    for path in sorted(logs.glob("*")) if logs.exists() else []:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        print(f"--- {path.name} ({len(lines)} lines)", "\n".join(lines[-60:]), sep="\n", flush=True)


def serve_roundtrip(cmd: list[str], env: dict[str, str], home: Path, label: str) -> bool:
    """Запит GetEngineInfo у режимі serve; відповідь має прийти за 60 с (пул створюється до читання stdin)."""
    print("$", " ".join(cmd), flush=True)
    proc = subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    request = b'{"jsonrpc": "2.0", "id": 1, "method": "GetEngineInfo", "params": {}}\n'
    try:
        out, err = proc.communicate(request, timeout=60)
        ok = b'"engineVersion"' in out
    except subprocess.TimeoutExpired:
        kill_tree(proc.pid)
        out, err = proc.communicate()
        ok = False
    print(f"serve {label}: ok={ok} exit={proc.returncode}", out[:200], err[-2000:], flush=True)
    if not ok:
        dump_logs(home)
    return ok


def main() -> int:
    dist = Path(sys.argv[1]).resolve()
    gui = dist / ("MCUncertainty.exe" if sys.platform == "win32" else "MCUncertainty")
    home = Path(tempfile.mkdtemp(prefix="mcunc-smoke-"))
    env = dict(os.environ, MCUNC_HOME=str(home), QT_QPA_PLATFORM="offscreen", MCUNC_TRACE_HANG="40")
    # 1. Виконуваний файл GUI у ролі ядра (--engine): так його запускає GUI через QProcess
    info = run([str(gui), "--engine", "--access-mode", "guest", "info"], 120, env)
    print("engine info exit", info.returncode, info.stdout[:300], info.stderr[-2000:], flush=True)
    if info.returncode != 0 or '"engineVersion"' not in info.stdout:
        return 1
    # 2. Ядро в режимі serve, як його запускає GUI (консольний mcunc.exe): GetEngineInfo через pipe
    cli = dist / ("mcunc.exe" if sys.platform == "win32" else "mcunc")
    if not serve_roundtrip([str(cli), "--access-mode", "guest", "serve"], env, home, "cli-exe"):
        return 1
    # Запасний шлях (віконний exe з --engine): лише діагностика, на результат не впливає
    serve_roundtrip([str(gui), "--engine", "--access-mode", "guest", "serve"], env, home, "gui-exe")
    # 3. Повний сценарій GUI: ядро дочірнім процесом, запуск Монте-Карло, сторінка результатів
    report = home / "smoke.json"
    proc = subprocess.Popen([str(gui), "--smoke-test", str(report)], env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        code = proc.wait(TIMEOUT_S)
    except subprocess.TimeoutExpired:
        kill_tree(proc.pid)
        code = -1
    print("gui exit", code, flush=True)
    print(report.read_text(encoding="utf-8") if report.exists() else "no report", flush=True)
    dump_logs(home)
    ok = report.exists() and json.loads(report.read_text(encoding="utf-8")).get("ok") is True
    return 0 if code == 0 and ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
