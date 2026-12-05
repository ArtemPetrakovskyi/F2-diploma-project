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


def main() -> int:
    dist = Path(sys.argv[1]).resolve()
    gui = dist / ("MCUncertainty.exe" if sys.platform == "win32" else "MCUncertainty")
    home = Path(tempfile.mkdtemp(prefix="mcunc-smoke-"))
    env = dict(os.environ, MCUNC_HOME=str(home), QT_QPA_PLATFORM="offscreen")
    # 1. Виконуваний файл GUI у ролі ядра (--engine): так його запускає GUI через QProcess
    info = run([str(gui), "--engine", "--access-mode", "guest", "info"], 120, env)
    print("engine info exit", info.returncode, info.stdout[:300], info.stderr[-2000:], flush=True)
    if info.returncode != 0 or '"engineVersion"' not in info.stdout:
        return 1
    # 2. Повний сценарій GUI: ядро дочірнім процесом, запуск Монте-Карло, сторінка результатів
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
    log = home / "logs" / "mcunc.jsonl"
    if log.exists():
        print("\n".join(log.read_text(encoding="utf-8").splitlines()[-40:]), flush=True)
    ok = report.exists() and json.loads(report.read_text(encoding="utf-8")).get("ok") is True
    return 0 if code == 0 and ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
