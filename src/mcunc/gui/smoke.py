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
        self.summary: dict[str, Any] = {"ok": False}
        window.client.ready.connect(self._on_ready)
        window.results.result_loaded.connect(self._on_result)
        QTimer.singleShot(TIMEOUT_MS, lambda: self._finish("timeout"))

    def _on_ready(self, info: dict[str, Any]) -> None:
        self.summary["engine"] = info.get("engineVersion")
        page = self.window.run_page
        self.window.experiment.apply_reference()
        page.n_max.setValue(20_000)
        page.chunk.setValue(5_000)
        page.workers.setValue(2)
        page.seed.setText("20260611")
        page.start()

    def _on_result(self, result: dict[str, Any]) -> None:
        stats = {s["quantity"]: s for s in result.get("statistics", [])}
        rng = stats.get("QUANTITY_RANGE", {})
        self.summary.update(ok=int(rng.get("sampleSize", 0)) == 20_000, range_mean=rng.get("mean"),
                            range_std=rng.get("std"), histogram=self.window.results.hist.total)
        self._finish("")

    def _finish(self, error: str) -> None:
        if error:
            self.summary.update(ok=False, error=error, stderr=self.window.client.stderr_tail())
        self.summary["seconds"] = round(time.monotonic() - self.started, 2)
        self.report.write_text(json.dumps(self.summary, ensure_ascii=False, indent=2), encoding="utf-8")
        self.window.close()
        self.app.exit(0 if self.summary["ok"] else 1)
