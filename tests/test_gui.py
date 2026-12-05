"""VER-10: Desktop GUI у режимі offscreen (SRS-FUN-52…56, SRS-FUN-24, SRS-NFR-UI-01).

Тести керують справжнім вікном: GUI запускає Compute Engine дочірнім процесом і спілкується з ним
JSON-RPC через stdio, як у робочому режимі.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QSettings, QTimer

from mcunc.gui import theme
from mcunc.gui.client import EngineClient
from mcunc.gui.main_window import MainWindow
from mcunc.gui.state import REFERENCE

pytestmark = pytest.mark.gui


def wait(qtbot: Any, window: MainWindow, condition: Callable[[], object], timeout: int) -> None:
    """waitUntil з діагностикою: журнал сторінки «Запуск», банер і stderr процесу ядра."""
    try:
        qtbot.waitUntil(lambda: bool(condition()), timeout=timeout)
    except Exception:
        page = window.run_page
        log = [page.log.item(i).text() for i in range(page.log.count())]
        pytest.fail(f"log={log}\nbanner={page.banner.text.text()!r}\nstderr:\n{window.client.stderr_tail()}")


def start_window(qtbot: Any, tmp_path: Path, mode: str) -> MainWindow:
    settings = QSettings(str(tmp_path / "gui.ini"), QSettings.Format.IniFormat)
    client = EngineClient(mode, profile="test")
    win = MainWindow(client, settings)
    qtbot.addWidget(win)
    win.show()
    client.start()
    wait(qtbot, win, lambda: win.ctx.info, 60_000)
    win.experiment.apply_reference()
    return win


@pytest.fixture
def window(qtbot: Any, tmp_path: Path) -> Iterator[MainWindow]:
    win = start_window(qtbot, tmp_path, "guest")
    yield win
    win.close()


@pytest.fixture
def user_window(qtbot: Any, tmp_path: Path) -> Iterator[MainWindow]:
    win = start_window(qtbot, tmp_path, "user")
    yield win
    win.close()


def run_mc(qtbot: Any, win: MainWindow, n: int, seed: str, store: bool = True) -> None:
    page = win.run_page
    page.kind.set_index(0)
    page.n_max.setValue(n)
    page.chunk.setValue(10_000)
    page.seed.setText(seed)
    page.store.setChecked(store)
    win.results.result = {}
    page.start()
    wait(qtbot, win, lambda: win.results.result and win.results.run and win.results.run.seed == seed, 120_000)


@pytest.mark.req("SRS-FUN-52")
def test_experiment_editor_builds_reference_experiment(window: MainWindow, tmp_path: Path) -> None:
    page = window.experiment
    assert page.model.count() == 3
    exp = page.build()
    assert exp["model"]["code"] == "m2_drag" and len(exp["inputs"]) == len(REFERENCE) == 8
    assert exp["correlations"] == [{"i": 0, "j": 1, "rho": 0.3}]
    assert page.correlation_ok()
    # некоректна (не додатно визначена) матриця блокує запуск ще в редакторі
    page.corr.item(0, 1).setText("0.999")
    page.corr.item(0, 2).setText("0.999")
    page.corr.item(1, 2).setText("-0.999")
    assert not page.correlation_ok()
    page.apply_reference()
    # збереження і відкриття експерименту разом з параметрами запуску
    run = window.run_page.build()
    path = tmp_path / "exp.json"
    page.save_file(path, run)
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["experiment"]["inputs"] == exp["inputs"] and saved["run"]["nMax"] == run["nMax"]
    window.run_page.n_max.setValue(123_000)
    page.open_file(path)
    assert window.run_page.n_max.value() == run["nMax"]
    assert page.build() == exp


@pytest.mark.req("SRS-FUN-53")
@pytest.mark.req("SRS-FUN-54")
@pytest.mark.req("SRS-FUN-56")
@pytest.mark.req("SRS-NFR-UI-01")
def test_run_results_sensitivity_bundle_and_event_loop_latency(qtbot: Any, window: MainWindow) -> None:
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
    run_mc(qtbot, window, 40_000, "17")
    probe.stop()
    res = window.results
    assert res.hist.total == 40_000
    assert res.stats.rowCount() == 5 and res.stats.item(0, 2).text() not in ("nan", "—")
    assert res.gum.rowCount() == 5 and res.normal.rowCount() >= 5
    assert res.k_interval.value.text().startswith("[")
    assert len(res.conv._points) > 10  # крива збіжності на лог-сітці
    sens = window.sensitivity
    wait(qtbot, window, lambda: len(sens.chart.entries()) == 8, 10_000)  # tornado SRC для 8 джерел
    sens.method.set_index(4)  # внесок c_i·u_i за GUM
    wait(qtbot, window, lambda: sens.uncertainties and sens.chart.entries(), 10_000)
    window.go("trajectories")
    window.trajectories.count.setValue(30)
    window.trajectories.build()
    wait(qtbot, window, lambda: window.trajectories.side.count == 30, 60_000)
    assert len(lateness) > 20
    p95_ms = float(np.percentile(np.array(lateness) * 1000, 95))
    print(f"UI-01: p95 event-loop lateness = {p95_ms:.1f} ms over {len(lateness)} ticks")
    assert p95_ms <= 100.0


@pytest.mark.req("SRS-FUN-55")
@pytest.mark.req("SRS-FUN-49")
def test_compare_reproduce_and_history(qtbot: Any, user_window: MainWindow) -> None:
    win = user_window
    run_mc(qtbot, win, 10_000, "1")
    first = win.results.run
    run_mc(qtbot, win, 10_000, "2")
    second = win.results.run
    assert first is not None and second is not None
    win.ctx.compare_added.emit(first)
    win.ctx.compare_added.emit(second)
    cmp = win.compare
    wait(qtbot, win, lambda: cmp.table.rowCount() == 2 and cmp.chart.count == 2, 20_000)
    means = {cmp.table.item(r, 4).text() for r in range(2)}
    assert len(means) == 2  # різні seed → різні оцінки
    win.reproduce(first.name)
    wait(qtbot, win, lambda: "бітовий збіг" in win.results.run_label.text(), 120_000)
    win.go("history")
    wait(qtbot, win, lambda: win.history.table.rowCount() == 3, 10_000)


@pytest.mark.req("SRS-FUN-39")
def test_sobol_run_from_gui(qtbot: Any, window: MainWindow) -> None:
    window.experiment.corr_clear.click()
    page = window.run_page
    page.kind.set_index(1)
    page.sobol_m.setValue(8)
    page.seed.setText("5")
    page.start()
    sens = window.sensitivity
    wait(qtbot, window, lambda: any(s["method"] == "SENSITIVITY_METHOD_SOBOL_FIRST"
                                    for s in sens.result.get("sensitivity", [])), 120_000)
    assert sens.method.index() == 1 and len(sens.chart.entries()) == 8


def test_sobol_requires_independent_inputs(window: MainWindow) -> None:
    window.run_page.kind.set_index(1)
    window.run_page.start()  # еталонний набір має кореляцію ρ(v0, elevation) = 0.3
    assert "незалежних" in window.run_page.banner.text.text()
    assert window.run_page.start_btn.isEnabled()


@pytest.mark.req("SRS-FUN-24")
def test_cancel_from_gui(qtbot: Any, window: MainWindow) -> None:
    page = window.run_page
    page.n_max.setValue(5_000_000)
    page.store.setChecked(False)
    page.start()
    wait(qtbot, window, lambda: page.cancel_btn.isEnabled(), 60_000)
    wait(qtbot, window, lambda: page.bar.value() >= 1, 45_000)
    page.cancel()
    wait(qtbot, window, lambda: page.run is not None and page.run.status == "RUN_STATUS_CANCELLED", 30_000)
    assert page.start_btn.isEnabled() and "скасовано" in page.banner.text.text()


@pytest.mark.req("SRS-FUN-58")
def test_export_report_and_theme(qtbot: Any, window: MainWindow, tmp_path: Path) -> None:
    run_mc(qtbot, window, 10_000, "3")
    window.ctx.headless = True
    window.results.export("PDF", str(tmp_path))
    wait(qtbot, window, lambda: window.results.last_export, 60_000)
    assert Path(window.results.last_export).read_bytes()[:5] == b"%PDF-"
    assert window.ctx.palette is theme.LIGHT
    window.toggle_theme()
    assert window.ctx.palette is theme.DARK and window.settings is not None
    assert window.settings.value("theme") == "dark"


def test_engine_crash_is_restarted(qtbot: Any, window: MainWindow) -> None:
    """EF-02E: аварійне завершення ядра → повідомлення і автоматичний перезапуск."""
    window.ctx.info = {}
    window.client._proc.kill()
    wait(qtbot, window, lambda: not window.run_page.start_btn.isEnabled(), 10_000)  # заблоковано до GetEngineInfo
    wait(qtbot, window, lambda: window.ctx.info, 60_000)
    assert window.client.running and window.run_page.start_btn.isEnabled()


def test_engine_command_uses_console_executable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Зібраний GUI запускає ядро консольним mcunc(.exe) з того самого каталогу, а не собою (--engine)."""
    from mcunc.gui.client import engine_command

    gui_exe = tmp_path / ("MCUncertainty.exe" if os.name == "nt" else "MCUncertainty")
    cli_exe = tmp_path / ("mcunc.exe" if os.name == "nt" else "mcunc")
    gui_exe.write_bytes(b"")
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys.executable", str(gui_exe))
    assert engine_command("guest", "default", None)[1][0] == "--engine"  # без mcunc(.exe) — запасний шлях
    cli_exe.write_bytes(b"")
    program, args = engine_command("user", "p1", None)
    assert program == str(cli_exe) and args == ["--access-mode", "user", "--profile", "p1", "serve"]
