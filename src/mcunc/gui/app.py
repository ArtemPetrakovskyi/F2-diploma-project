"""Desktop GUI (PySide6): мінімальний клієнт Compute Engine (SRS-IF-01; SRS-FUN-52, -53, -54).

GUI запускає Compute Engine дочірнім процесом (``mcunc serve``) і спілкується з ним JSON-RPC 2.0
через stdio (QProcess, анонімні pipe). Обчислення не виконуються в потоці Qt, тож event loop
лишається вільним (SRS-NFR-UI-01). Вибірки для гістограм GUI читає напряму з БД через
``mcunc.readmodel`` (``mode=ro``).
"""

from __future__ import annotations

import json
import math
import sys
import uuid
from collections.abc import Callable
from typing import Any

import numpy as np
from PySide6.QtCore import QObject, QPointF, QProcess, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mcunc.readmodel import ReadModel

CALL_TIMEOUT_MS = 10_000
QUANTITIES = [
    ("QUANTITY_RANGE", "RANGE", "Дальність R, м"),
    ("QUANTITY_TIME_OF_FLIGHT", "TIME_OF_FLIGHT", "Час польоту T, с"),
    ("QUANTITY_MAX_HEIGHT", "MAX_HEIGHT", "Максимальна висота H, м"),
    ("QUANTITY_IMPACT_X", "IMPACT_X", "Точка падіння x, м"),
    ("QUANTITY_IMPACT_Z", "IMPACT_Z", "Точка падіння z (бічне), м"),
]
DISTRIBUTIONS = {
    "фіксоване": [],
    "normal": ["mean", "std"],
    "uniform": ["lower", "upper"],
    "triangular": ["lower", "mode", "upper"],
    "lognormal": ["logMean", "logStd"],
}
# Еталонний набір джерел невизначеності d = 8 (SRS, розділ 0)
REFERENCE_INPUTS: dict[str, tuple[str, list[float]]] = {
    "v0": ("normal", [250.0, 2.0]),
    "elevation": ("normal", [45.0, 0.5]),
    "azimuth": ("normal", [0.0, 0.3]),
    "mass": ("uniform", [0.98, 1.02]),
    "cd": ("triangular", [0.23, 0.25, 0.27]),
    "diameter": ("normal", [0.05, 0.0002]),
    "wind_x": ("normal", [0.0, 2.0]),
    "wind_z": ("normal", [0.0, 2.0]),
}
TERMINAL = {"RUN_STATUS_SUCCEEDED", "RUN_STATUS_FAILED", "RUN_STATUS_CANCELLED"}


class EngineClient(QObject):
    """JSON-RPC 2.0 клієнт процесу Compute Engine (IF-A)."""

    event = Signal(dict)
    failed = Signal(str)
    ready = Signal(dict)

    def __init__(self, access_mode: str = "guest", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self._proc.readyReadStandardOutput.connect(self._on_stdout)
        self._proc.finished.connect(lambda *_: self.failed.emit("Обчислювальне ядро завершилося"))
        self._buffer = b""
        self._next_id = 1
        self._pending: dict[int, tuple[Callable[[dict[str, Any]], None], QTimer]] = {}
        self._mode = access_mode

    def start(self) -> None:
        self._proc.start(sys.executable, ["-m", "mcunc", "--access-mode", self._mode, "serve"])
        self.call("GetEngineInfo", {}, self.ready.emit)

    def stop(self) -> None:
        if self._proc.state() != QProcess.ProcessState.NotRunning:
            self._proc.closeWriteChannel()
            if not self._proc.waitForFinished(15_000):
                self._proc.kill()
                self._proc.waitForFinished(2_000)

    def call(self, method: str, params: dict[str, Any], on_result: Callable[[dict[str, Any]], None]) -> None:
        rid = self._next_id
        self._next_id += 1
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: self._timeout(rid, method))
        timer.start(CALL_TIMEOUT_MS)
        self._pending[rid] = (on_result, timer)
        frame = json.dumps({"jsonrpc": "2.0", "id": rid, "method": method, "params": params}, ensure_ascii=False)
        self._proc.write(frame.encode("utf-8") + b"\n")

    def _timeout(self, rid: int, method: str) -> None:
        if self._pending.pop(rid, None) is not None:
            self.failed.emit(f"{method}: немає відповіді за 10 с")

    def _on_stdout(self) -> None:
        self._buffer += bytes(self._proc.readAllStandardOutput().data())
        while b"\n" in self._buffer:
            line, self._buffer = self._buffer.split(b"\n", 1)
            if not line.strip():
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                self.failed.emit(f"Некоректний кадр від ядра: {line[:120]!r}")
                continue
            if isinstance(msg, dict):
                self._dispatch(msg)

    def _dispatch(self, msg: dict[str, Any]) -> None:
        if msg.get("method") == "RunEvent":
            self.event.emit(msg["params"])
            return
        entry = self._pending.pop(msg.get("id"), None) if isinstance(msg.get("id"), int) else None
        if entry is None:
            return
        callback, timer = entry
        timer.stop()
        if "error" in msg:
            err = msg["error"]
            details = "; ".join(f"{v['field']}: {v['description']}" for d in err.get("data", {}).get("details", [])
                                for v in d.get("fieldViolations", []))
            self.failed.emit(f"{err.get('message', 'error')}{' — ' + details if details else ''}")
        else:
            callback(msg.get("result", {}))


class PlotWidget(QWidget):
    """Гістограма (стовпчики) або пучок траєкторій (ламані) без зовнішніх бібліотек графіки."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(260)
        self._bars: tuple[np.ndarray, np.ndarray] | None = None
        self._lines: list[np.ndarray] = []
        self._tornado: list[tuple[str, float]] = []
        self._from_zero = True
        self._xlabel = "x, м"
        self._title = ""

    def show_histogram(self, values: np.ndarray, title: str, bins: int = 40) -> None:
        counts, edges = np.histogram(values[np.isfinite(values)], bins=bins)
        self._bars, self._lines, self._tornado, self._title = (counts, edges), [], [], title
        self.update()

    def show_lines(self, lines: list[np.ndarray], title: str, logx: bool = False, from_zero: bool = True,
                   xlabel: str = "x, м") -> None:
        if logx:
            lines = [np.column_stack([np.log10(np.maximum(ln[:, 0], 1.0)), ln[:, 1]]) for ln in lines]
        self._bars, self._lines, self._tornado, self._title = None, lines, [], title
        self._from_zero, self._xlabel = from_zero, xlabel
        self.update()

    def show_tornado(self, items: list[tuple[str, float]], title: str) -> None:
        """Діаграма tornado: горизонтальні стовпчики, впорядковані за |значенням| (SRS-FUN-56)."""
        self._bars, self._lines, self._title = None, [], title
        self._tornado = sorted(items, key=lambda it: -abs(it[1]))
        self.update()

    def tornado_items(self) -> list[tuple[str, float]]:
        return list(self._tornado)

    def bar_count(self) -> int:
        return 0 if self._bars is None else int(self._bars[0].sum())

    def paintEvent(self, _: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#ffffff"))
        area = QRectF(55, 25, max(self.width() - 75, 10), max(self.height() - 60, 10))
        p.setPen(QColor("#1f2933"))
        p.drawText(QRectF(0, 2, self.width(), 20), Qt.AlignmentFlag.AlignCenter, self._title)
        p.setPen(QPen(QColor("#52606d"), 1))
        p.drawLine(area.bottomLeft(), area.bottomRight())
        p.drawLine(area.bottomLeft(), area.topLeft())
        if self._bars is not None:
            counts, edges = self._bars
            peak = max(int(counts.max()), 1)
            width = area.width() / len(counts)
            p.setBrush(QColor("#3e7cb1"))
            p.setPen(Qt.PenStyle.NoPen)
            for i, c in enumerate(counts):
                h = area.height() * c / peak
                p.drawRect(QRectF(area.left() + i * width, area.bottom() - h, max(width - 1, 0.5), h))
            p.setPen(QColor("#1f2933"))
            p.drawText(QPointF(area.left(), area.bottom() + 16), f"{edges[0]:.6g}")
            p.drawText(QRectF(area.right() - 120, area.bottom() + 4, 120, 16), Qt.AlignmentFlag.AlignRight,
                       f"{edges[-1]:.6g}")
            p.drawText(QRectF(0, area.top() - 6, 50, 16), Qt.AlignmentFlag.AlignRight, str(peak))
        elif self._tornado:
            self._paint_tornado(p, area)
        elif self._lines:
            pts = np.vstack(self._lines)
            xmin, xmax = float(pts[:, 0].min()), float(pts[:, 0].max()) or 1.0
            ymin = 0.0 if self._from_zero else float(pts[:, 1].min())
            ymax = float(pts[:, 1].max())
            span = (ymax - ymin) or 1.0
            p.setPen(QPen(QColor(62, 124, 177, 140), 1.2))
            for line in self._lines:
                path = QPainterPath()
                for k, (x, y) in enumerate(line):
                    px = area.left() + (x - xmin) / ((xmax - xmin) or 1.0) * area.width()
                    py = area.bottom() - (max(y, ymin) - ymin) / span * area.height()
                    path.moveTo(px, py) if k == 0 else path.lineTo(px, py)
                p.drawPath(path)
            p.setPen(QColor("#1f2933"))
            p.drawText(QPointF(area.left(), area.bottom() + 16), f"{self._xlabel}: {xmin:.4g} … {xmax:.4g}")
            p.drawText(QRectF(0, area.top() - 6, 50, 16), Qt.AlignmentFlag.AlignRight, f"{ymax:.5g}")
            p.drawText(QRectF(0, area.bottom() - 10, 50, 16), Qt.AlignmentFlag.AlignRight, f"{ymin:.5g}")
        p.end()

    def _paint_tornado(self, p: QPainter, area: QRectF) -> None:
        peak = max(abs(v) for _, v in self._tornado) or 1.0
        bars = QRectF(area.left() + 90, area.top(), area.width() - 90, area.height())
        mid = bars.left() + bars.width() / 2
        row = bars.height() / len(self._tornado)
        for i, (label, value) in enumerate(self._tornado):
            w = (bars.width() / 2 - 50) * abs(value) / peak
            y = bars.top() + i * row
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#3e7cb1") if value >= 0 else QColor("#d9822b"))
            p.drawRect(QRectF(mid if value >= 0 else mid - w, y + row * 0.15, w, row * 0.7))
            p.setPen(QColor("#1f2933"))
            p.drawText(QRectF(area.left() - 50, y, 130, row), Qt.AlignmentFlag.AlignVCenter
                       | Qt.AlignmentFlag.AlignRight, label)
            tx = mid + w + 4 if value >= 0 else mid - w - 54
            p.drawText(QRectF(tx, y, 50, row), Qt.AlignmentFlag.AlignVCenter, f"{value:+.3f}")
        p.setPen(QPen(QColor("#52606d"), 1))
        p.drawLine(QPointF(mid, bars.top()), QPointF(mid, bars.bottom()))


class MainWindow(QMainWindow):
    def __init__(self, client: EngineClient) -> None:
        super().__init__()
        self.setWindowTitle("Monte Carlo Uncertainty System")
        self.resize(1200, 760)
        self.client = client
        self.engine_info: dict[str, Any] = {}
        self.read_model: ReadModel | None = None
        self.run_name = ""
        self.last_result: dict[str, Any] = {}
        client.ready.connect(self._on_ready)
        client.event.connect(self._on_event)
        client.failed.connect(self._on_failed)
        self._build()

    # ------------------------------------------------------------------ побудова вікна

    def _build(self) -> None:
        editor = QWidget()
        form = QFormLayout()
        self.model_box = QComboBox()
        self.model_box.currentIndexChanged.connect(self._fill_inputs)
        form.addRow("Модель", self.model_box)
        self.step = QDoubleSpinBox(decimals=3, minimum=0.001, maximum=1.0, value=0.05, singleStep=0.01)
        form.addRow("Крок RK4, с", self.step)
        self.n_max = QSpinBox(minimum=1, maximum=10_000_000, value=100_000, singleStep=10_000)
        form.addRow("N_max", self.n_max)
        self.chunk = QSpinBox(minimum=1, maximum=1_000_000, value=5_000, singleStep=1000)
        form.addRow("Розмір чанка K", self.chunk)
        self.workers = QSpinBox(minimum=1, maximum=256, value=1)
        form.addRow("Процеси P", self.workers)
        self.seed = QLineEdit(placeholderText="порожньо — згенерувати")
        form.addRow("Seed", self.seed)
        self.eps = QDoubleSpinBox(decimals=3, minimum=0.0, maximum=1e6, value=1.0)
        form.addRow("ε для SE(R), м (0 — вимк.)", self.eps)
        self.store = QCheckBox("Зберігати вибірки (гістограми)", checked=True)
        self.gum = QCheckBox("Валідація проти GUM", checked=True)
        form.addRow(self.store)
        form.addRow(self.gum)
        self.inputs = QTableWidget(0, 5)
        self.inputs.setHorizontalHeaderLabels(["Вхід", "Розподіл", "p1", "p2", "p3"])
        self.inputs.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        buttons = QHBoxLayout()
        self.run_btn = QPushButton("Запустити")
        self.run_btn.clicked.connect(self.start_run)
        self.cancel_btn = QPushButton("Скасувати", enabled=False)
        self.cancel_btn.clicked.connect(self.cancel_run)
        buttons.addWidget(self.run_btn)
        buttons.addWidget(self.cancel_btn)
        self.progress = QProgressBar()
        self.status = QLabel("Запуск обчислювального ядра…")
        self.status.setWordWrap(True)
        left = QVBoxLayout(editor)
        left.addLayout(form)
        left.addWidget(QLabel("Джерела невизначеності"))
        left.addWidget(self.inputs, 1)
        left.addLayout(buttons)
        left.addWidget(self.progress)
        left.addWidget(self.status)

        self.tabs = QTabWidget()
        self.stats = QTableWidget(0, 6)
        self.stats.setHorizontalHeaderLabels(["Величина", "Середнє", "σ", "SE", "Інтервал охоплення", "u_GUM / δ"])
        self.stats.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabs.addTab(self.stats, "Статистики")
        hist_page = QWidget()
        hist_layout = QVBoxLayout(hist_page)
        self.hist_quantity = QComboBox()
        for _, db, label in QUANTITIES:
            self.hist_quantity.addItem(label, db)
        self.hist_quantity.currentIndexChanged.connect(self._show_histogram)
        self.histogram = PlotWidget()
        hist_layout.addWidget(self.hist_quantity)
        hist_layout.addWidget(self.histogram, 1)
        self.tabs.addTab(hist_page, "Гістограма")
        self.bundle = PlotWidget()
        self.tabs.addTab(self.bundle, "Пучок траєкторій")
        self.tornado = PlotWidget()
        self.tabs.addTab(self.tornado, "Tornado (SRC)")
        self.convergence = PlotWidget()
        self.tabs.addTab(self.convergence, "Збіжність")
        compare_page = QWidget()
        compare_layout = QVBoxLayout(compare_page)
        self.compare_btn = QPushButton("Додати поточний запуск до порівняння", enabled=False)
        self.compare_btn.clicked.connect(self.add_to_comparison)
        self.compare = QTableWidget(0, 7)
        self.compare.setHorizontalHeaderLabels(["Запуск", "Модель", "Seed", "N", "R̄, м", "σ(R), м", "u_GUM(R) / δ"])
        self.compare.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        compare_layout.addWidget(self.compare_btn)
        compare_layout.addWidget(self.compare, 1)
        self.tabs.addTab(compare_page, "Порівняння")
        splitter = QSplitter()
        splitter.addWidget(editor)
        splitter.addWidget(self.tabs)
        splitter.setSizes([460, 740])
        self.setCentralWidget(splitter)
        self.run_btn.setEnabled(False)

    # ------------------------------------------------------------------ ядро

    def _on_ready(self, info: dict[str, Any]) -> None:
        self.engine_info = info
        self.workers.setMaximum(int(info.get("maxWorkers", 1)))
        self.workers.setValue(int(info.get("maxWorkers", 1)))
        self.model_box.blockSignals(True)
        for m in info.get("models", []):
            self.model_box.addItem(f"{m['model']['code']} {m['model']['version']}", m)
        self.model_box.blockSignals(False)
        idx = self.model_box.findText("m2_drag", Qt.MatchFlag.MatchStartsWith)
        self.model_box.setCurrentIndex(max(idx, 0))
        self._fill_inputs()
        try:
            self.read_model = ReadModel(info["databaseUri"])
        except Exception as exc:  # несумісна схема -> без гістограм
            self.status.setText(f"Read model недоступна: {exc}")
        self.status.setText(f"Ядро {info.get('engineVersion')} ({info.get('accessMode')}) готове")
        self.run_btn.setEnabled(True)

    def _fill_inputs(self) -> None:
        model = self.model_box.currentData() or {}
        inputs = model.get("inputs", [])
        self.inputs.setRowCount(len(inputs))
        for r, inp in enumerate(inputs):
            item = QTableWidgetItem(f"{inp['code']}, {inp['unit']}")
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setData(Qt.ItemDataRole.UserRole, inp)
            self.inputs.setItem(r, 0, item)
            combo = QComboBox()
            combo.addItems(list(DISTRIBUTIONS))
            kind, params = REFERENCE_INPUTS.get(inp["code"], ("фіксоване", []))
            combo.setCurrentText(kind)
            self.inputs.setCellWidget(r, 1, combo)
            for c in range(3):
                self.inputs.setItem(r, 2 + c, QTableWidgetItem(f"{params[c]:g}" if c < len(params) else ""))

    def build_experiment(self) -> dict[str, Any]:
        model = self.model_box.currentData()["model"]
        inputs = []
        ordinal = 0
        for r in range(self.inputs.rowCount()):
            desc = self.inputs.item(r, 0).data(Qt.ItemDataRole.UserRole)
            kind = self.inputs.cellWidget(r, 1).currentText()
            values = [float(self.inputs.item(r, 2 + c).text()) for c in range(3)
                      if self.inputs.item(r, 2 + c) and self.inputs.item(r, 2 + c).text().strip()]
            if kind == "фіксоване":
                if not values:
                    continue
                entry: dict[str, Any] = {"fixedValue": values[0]}
            else:
                names = DISTRIBUTIONS[kind]
                if len(values) < len(names):
                    raise ValueError(f"{desc['code']}: потрібно параметрів: {len(names)}")
                entry = {"distribution": {kind: dict(zip(names, values, strict=False))}}
            inputs.append({"ordinal": ordinal, "code": desc["code"], "unit": desc["unit"], **entry})
            ordinal += 1
        return {"title": f"GUI: {model['code']}", "model": model, "integrator": {"rk4": {"stepS": self.step.value()}},
                "maxSteps": 100000, "inputs": inputs}

    def build_run(self) -> dict[str, Any]:
        run: dict[str, Any] = {
            "kind": "RUN_KIND_MONTE_CARLO", "chunkSize": self.chunk.value(), "workers": self.workers.value(),
            "nMax": self.n_max.value(),
            "analysis": {"quantileLevels": [0.025, 0.5, 0.975], "coverageProbability": 0.95,
                         "bootstrapResamples": 0, "validateAgainstGum": self.gum.isChecked(),
                         "storeSamples": self.store.isChecked(), "ellipseProbabilities": [0.95]},
        }
        if self.eps.value() > 0:
            run["adaptive"] = {"quantity": "QUANTITY_RANGE", "targetStdError": self.eps.value()}
        if self.seed.text().strip():
            run["rootSeed"] = self.seed.text().strip()
        return run

    def start_run(self) -> None:
        try:
            experiment = self.build_experiment()
        except (ValueError, TypeError) as exc:
            QMessageBox.warning(self, "Параметри", str(exc))
            return
        self.run_btn.setEnabled(False)
        self.status.setText("Створення експерименту…")
        self.client.call("CreateExperiment", {"experiment": experiment, "requestId": str(uuid.uuid4())},
                         self._on_experiment)

    def _on_experiment(self, exp: dict[str, Any]) -> None:
        self.client.call("CreateRun", {"parent": exp["name"], "run": self.build_run(), "requestId": str(uuid.uuid4())},
                         self._on_run_created)

    def _on_run_created(self, run: dict[str, Any]) -> None:
        self.run_name = run["name"]
        self.seed.setPlaceholderText(f"останній: {run.get('rootSeed', '')}")
        self.cancel_btn.setEnabled(True)
        self.status.setText(f"Запуск {run['name'].rsplit('/', 1)[-1][:8]} у черзі (seed {run.get('rootSeed')})")
        self.client.call("WatchRun", {"name": run["name"]}, lambda _: None)

    def cancel_run(self) -> None:
        if self.run_name:
            self.client.call("CancelRun", {"name": self.run_name}, lambda _: None)

    def _on_event(self, ev: dict[str, Any]) -> None:
        if ev.get("run") != self.run_name:
            return
        p = ev.get("progress", {})
        planned = int(p.get("plannedChunks", 0)) or 1
        self.progress.setMaximum(planned)
        self.progress.setValue(int(p.get("completedChunks", 0)))
        status = ev.get("status", "")
        self.status.setText(f"{status.replace('RUN_STATUS_', '')}: чанків {p.get('completedChunks', 0)}/{planned}, "
                            f"N = {p.get('nCompleted', 0)}, невдалих {p.get('nFailed', 0)}")
        if status in TERMINAL:
            self.cancel_btn.setEnabled(False)
            self.run_btn.setEnabled(True)
            if status == "RUN_STATUS_SUCCEEDED":
                self.client.call("GetRunResult", {"name": self.run_name}, self._on_result)
                self.client.call("GetTrajectoryBundle", {"name": self.run_name, "sampleIndices": list(range(30)),
                                                         "timeStepS": 0.25}, self._on_bundle)

    def _on_result(self, res: dict[str, Any]) -> None:
        self.last_result = res
        gum = {g["quantity"]: g for g in res.get("gumValidations", [])}
        cov = {i["quantity"]: i for i in res.get("intervals", []) if i["kind"] == "INTERVAL_KIND_COVERAGE_SHORTEST"}
        stats = {s["quantity"]: s for s in res.get("statistics", [])}
        self.stats.setRowCount(len(QUANTITIES))
        for r, (q, _, label) in enumerate(QUANTITIES):
            s = stats.get(q, {})
            g = gum.get(q)
            c = cov.get(q)
            cells = [label, f"{s.get('mean', math.nan):.6g}", f"{s.get('std', math.nan):.4g}",
                     f"{s.get('stdErrorMean', math.nan):.3g}",
                     f"[{c['lower']:.6g}; {c['upper']:.6g}]" if c else "—",
                     f"{g['uGum']:.4g} / {100 * g.get('relDeviation', 0):.2f} %" if g else "—"]
            for col, text in enumerate(cells):
                self.stats.setItem(r, col, QTableWidgetItem(text))
        self._show_histogram()
        src = [(s["inputCode"], float(s.get("value", 0.0))) for s in res.get("sensitivity", [])
               if s.get("method") == "SENSITIVITY_METHOD_SRC" and s.get("quantity") == "QUANTITY_RANGE"]
        if src:
            self.tornado.show_tornado(src, "SRC для дальності R (знак — напрям впливу)")
        conv = [c for c in res.get("convergence", []) if c.get("quantity") == "QUANTITY_RANGE"]
        if conv:
            n = np.array([float(c["n"]) for c in conv])
            mean = np.array([c["mean"] for c in conv])
            se = np.array([c.get("stdErrorMean", 0.0) for c in conv])
            self.convergence.show_lines([np.column_stack([n, mean]), np.column_stack([n, mean + 2 * se]),
                                         np.column_stack([n, mean - 2 * se])],
                                        "Збіжність R̄ ± 2·SE, м", logx=True, from_zero=False, xlabel="lg n")
        self.compare_btn.setEnabled(True)

    def add_to_comparison(self) -> None:
        """Вікно порівняння двох і більше збережених запусків (SRS-FUN-55)."""
        res = self.last_result
        stats = {s["quantity"]: s for s in res.get("statistics", [])}.get("QUANTITY_RANGE", {})
        gum = {g["quantity"]: g for g in res.get("gumValidations", [])}.get("QUANTITY_RANGE")
        row = self.compare.rowCount()
        self.compare.insertRow(row)
        cells = [self.run_name.rsplit("/", 1)[-1][:8], self.model_box.currentText(),
                 self.seed.placeholderText().replace("останній: ", ""), str(stats.get("sampleSize", "")),
                 f"{stats.get('mean', math.nan):.6g}", f"{stats.get('std', math.nan):.4g}",
                 f"{gum['uGum']:.4g} / {100 * gum.get('relDeviation', 0):.2f} %" if gum else "—"]
        for col, text in enumerate(cells):
            self.compare.setItem(row, col, QTableWidgetItem(text))

    def _show_histogram(self) -> None:
        if not self.run_name or self.read_model is None:
            return
        db_name = self.hist_quantity.currentData()
        values = self.read_model.samples(self.run_name.rsplit("/", 1)[-1], db_name)
        if values is None:
            self.histogram.show_lines([], "Вибірки не збережено (увімкніть «Зберігати вибірки»)")
            return
        self.histogram.show_histogram(values, f"{self.hist_quantity.currentText()}, n = {values.size}")

    def _on_bundle(self, bundle: dict[str, Any]) -> None:
        import base64

        lines = []
        for t in bundle.get("trajectories", []):
            pts = np.frombuffer(base64.b64decode(t.get("pointsF64le", "")), dtype="<f8").reshape(-1, 4)
            if pts.size:
                lines.append(pts[:, [1, 2]])
        self.bundle.show_lines(lines, f"Пучок траєкторій (x, y), {len(lines)} елементів вибірки")

    def _on_failed(self, message: str) -> None:
        self.status.setText(f"Помилка: {message}")
        self.run_btn.setEnabled(bool(self.engine_info))
        self.cancel_btn.setEnabled(False)

    def closeEvent(self, event: Any) -> None:
        if self.read_model is not None:
            self.read_model.close()
        self.client.stop()
        super().closeEvent(event)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    mode = "user" if "--user" in args else "guest"
    app = QApplication.instance() or QApplication(sys.argv[:1])
    client = EngineClient(mode)
    window = MainWindow(client)
    window.show()
    client.start()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
