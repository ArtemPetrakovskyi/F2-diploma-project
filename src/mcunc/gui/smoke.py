"""Димовий тест зібраного застосунку: ``MCUncertainty.exe --smoke-test звіт.json``.

Сценарій повторює дії користувача: запуск ядра, еталонний експеримент, запуск Монте-Карло
(N = 20 000, P = 2), очікування результатів і вихід. Підсумок записується у файл, бо виконуваний
файл GUI у Windows не має консолі. Код завершення 0 — успіх, 1 — помилка або тайм-аут.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from mcunc.gui.main_window import MainWindow

TIMEOUT_MS = 180_000


class SmokeTest:
    def __init__(self, app: QApplication, window: MainWindow, report: Path) -> None:
        self.app, self.window, self.report = app, window, report
        self.started = time.monotonic()
        self.summary: dict[str, Any] = {"ok": False, "stages": []}
        window.ctx.headless = True
        window.client.ready.connect(self._on_ready)
        window.client.crashed.connect(lambda err: self._stage("engine crashed", err[-2000:]))
        window.client.failed.connect(lambda err: self._stage("rpc failed", err))
        window.results.result_loaded.connect(self._on_result)
        QTimer.singleShot(TIMEOUT_MS, lambda: self._finish("timeout"))
        self._stage("window shown")

    def _stage(self, name: str, detail: str = "") -> None:
        """Етапи пишуться у звіт одразу: при зависанні видно, на якому кроці воно сталося."""
        self.summary["stages"].append({"t": round(time.monotonic() - self.started, 2), "stage": name, "detail": detail})
        self.report.write_text(json.dumps(self.summary, ensure_ascii=False, indent=2), encoding="utf-8")

    def _on_ready(self, info: dict[str, Any]) -> None:
        self.summary["engine"] = info.get("engineVersion")
        self._stage("engine ready", str(info.get("databaseUri", "")))
        page = self.window.run_page
        self.window.experiment.apply_reference()
        page.n_max.setValue(20_000)
        page.chunk.setValue(5_000)
        page.workers.setValue(2)
        page.seed.setText("20260611")
        page.start()
        self._stage("run started", page.banner.text.text())

    def _on_result(self, result: dict[str, Any]) -> None:
        stats = {s["quantity"]: s for s in result.get("statistics", [])}
        rng = stats.get("QUANTITY_RANGE", {})
        self.summary.update(ok=int(rng.get("sampleSize", 0)) == 20_000, range_mean=rng.get("mean"),
                            range_std=rng.get("std"), histogram=self.window.results.hist.total)
        self._finish("")

    def _finish(self, error: str) -> None:
        if error:
            log = [self.window.run_page.log.item(i).text() for i in range(self.window.run_page.log.count())]
            self.summary.update(ok=False, error=error, stderr=self.window.client.stderr_tail(), run_log=log,
                                banner=self.window.run_page.banner.text.text())
        self.summary["seconds"] = round(time.monotonic() - self.started, 2)
        self.report.write_text(json.dumps(self.summary, ensure_ascii=False, indent=2), encoding="utf-8")
        self.window.close()
        self.app.exit(0 if self.summary["ok"] else 1)
