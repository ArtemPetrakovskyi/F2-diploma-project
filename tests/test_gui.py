"""VER-10: GUI у режимі offscreen (SRS-FUN-52…54, SRS-NFR-UI-01)."""

from __future__ import annotations

import os
import time
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytestqt = pytest.importorskip("pytestqt")

from PySide6.QtCore import QTimer  # noqa: E402

from mcunc.gui.app import EngineClient, MainWindow  # noqa: E402

pytestmark = pytest.mark.gui


def wait(qtbot, window, condition, timeout: int) -> None:  # type: ignore[no-untyped-def]
    """waitUntil з діагностикою: статус GUI, журнал ядра і stderr процесу ядра."""
    try:
        qtbot.waitUntil(condition, timeout=timeout)
    except Exception:
        log = Path(os.environ["MCUNC_HOME"]) / "logs" / "mcunc.jsonl"
        tail = log.read_text(encoding="utf-8")[-3000:] if log.exists() else "<немає журналу>"
        stderr = bytes(window.client._proc.readAllStandardError().data()).decode(errors="replace")[-3000:]
        pytest.fail(f"status={window.status.text()!r}\nlog:\n{tail}\nstderr:\n{stderr}")


@pytest.fixture
def window(qtbot):  # type: ignore[no-untyped-def]
    client = EngineClient("guest")
    win = MainWindow(client)
    qtbot.addWidget(win)
    win.show()
    client.start()
    wait(qtbot, win, lambda: win.run_btn.isEnabled(), 60_000)
    yield win
    win.close()


@pytest.mark.req("SRS-FUN-52")
@pytest.mark.req("SRS-FUN-53")
@pytest.mark.req("SRS-FUN-54")
@pytest.mark.req("SRS-NFR-UI-01")
def test_run_histogram_bundle_and_event_loop_latency(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    assert window.model_box.count() == 3
    assert window.inputs.rowCount() == 9  # входи моделі M2 (d = 8 + густина повітря)
    experiment = window.build_experiment()
    assert len(experiment["inputs"]) == 8 and experiment["model"]["code"] == "m2_drag"
    window.n_max.setValue(40_000)
    window.eps.setValue(0.0)
    window.seed.setText("17")
    lateness: list[float] = []
    expected = [time.perf_counter()]
    probe = QTimer()
    probe.setInterval(20)

    def tick() -> None:
        now = time.perf_counter()
        lateness.append(max(0.0, now - expected[0] - 0.020))
        expected[0] = now

    probe.timeout.connect(tick)
    probe.start()
    window.start_run()
    wait(qtbot, window, lambda: window.histogram.bar_count() > 0, 90_000)
    probe.stop()
    assert window.histogram.bar_count() == 40_000
    assert window.stats.rowCount() == 5 and window.stats.item(0, 1).text() != "nan"
    wait(qtbot, window, lambda: len(window.bundle._lines) == 30, 60_000)
    assert len(window.tornado.tornado_items()) == 8  # SRC для 8 джерел (SRS-FUN-56)
    assert window.convergence._lines and not window.convergence._from_zero
    assert len(lateness) > 20
    p95_ms = float(np.percentile(np.array(lateness) * 1000, 95))
    print(f"UI-01: p95 event-loop lateness = {p95_ms:.1f} ms over {len(lateness)} ticks")
    assert p95_ms <= 100.0


@pytest.mark.req("SRS-FUN-55")
@pytest.mark.req("SRS-FUN-56")
def test_comparison_window(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    window.n_max.setValue(10_000)
    window.eps.setValue(0.0)
    for seed in ("1", "2"):
        window.last_result = {}
        window.seed.setText(seed)
        window.start_run()
        wait(qtbot, window, lambda: bool(window.last_result), 60_000)
        window.add_to_comparison()
    assert window.compare.rowCount() == 2
    means = {window.compare.item(r, 4).text() for r in range(2)}
    assert len(means) == 2  # різні seed -> різні оцінки


@pytest.mark.req("SRS-FUN-24")
def test_cancel_from_gui(qtbot, window) -> None:  # type: ignore[no-untyped-def]
    window.n_max.setValue(5_000_000)
    window.eps.setValue(0.0)
    window.store.setChecked(False)
    window.start_run()
    wait(qtbot, window, lambda: window.cancel_btn.isEnabled(), 60_000)
    wait(qtbot, window, lambda: window.progress.value() >= 1, 45_000)
    window.cancel_run()
    wait(qtbot, window, lambda: "CANCELLED" in window.status.text(), 30_000)
    assert window.run_btn.isEnabled()
