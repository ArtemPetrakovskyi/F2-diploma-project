"""Сторінки «Чутливість», «Траєкторії», «Історія», «Порівняння» (UC-04, UC-05, UC-06, UC-07;
SRS-FUN-54…56)."""

from __future__ import annotations

import base64
from typing import Any

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QWidget,
)

from mcunc.gui import icons
from mcunc.gui.charts import CompareChart, TornadoChart, TrajectoryChart
from mcunc.gui.client import RpcError
from mcunc.gui.page_results import fill, table
from mcunc.gui.state import METHODS, Q_LABEL, QUANTITIES, AppContext, RunRef
from mcunc.gui.widgets import (
    STATUS_LABELS,
    Banner,
    Card,
    Segmented,
    dspin,
    fmt,
    page_container,
    page_header,
    scroll_page,
    spin,
)


def quantity_combo() -> QComboBox:
    c = QComboBox()
    for q, _, name, unit in QUANTITIES:
        c.addItem(f"{name}, {unit}", q)
    return c


class SensitivityPage(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.result: dict[str, Any] = {}
        self.uncertainties: dict[str, float] = {}  # u_i вхідних величин для внеску c_i·u_i
        content, lay = page_container()
        lay.addWidget(page_header("Чутливість", "Внесок кожного джерела невизначеності: SRC, індекси Соболя, "
                                                "one-at-a-time, коефіцієнти GUM (SRS-FUN-39…41, -56)."))
        head = QHBoxLayout()
        self.method = Segmented([label for _, label, _ in METHODS])
        self.method.changed.connect(lambda _i: self.refresh())
        self.quantity = quantity_combo()
        self.quantity.currentIndexChanged.connect(self.refresh)
        head.addWidget(self.method, 1)
        head.addWidget(QLabel("Величина"))
        head.addWidget(self.quantity)
        lay.addLayout(head)
        self.hint = QLabel("")
        self.hint.setObjectName("Muted")
        lay.addWidget(self.hint)
        self.chart = TornadoChart()
        self.chart.setMinimumHeight(380)
        lay.addWidget(self.chart, 1)
        self.table = table(["Вхідна величина", "Значення", "Нижня межа ДІ", "Верхня межа ДІ"])
        self.table.setMinimumHeight(220)
        lay.addWidget(self.table)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(content))

    def set_palette(self) -> None:
        self.chart.set_palette(self.ctx.palette)

    def set_result(self, result: dict[str, Any]) -> None:
        self.result = result
        methods = {s["method"] for s in result.get("sensitivity", [])}
        for i, (m, _, _) in enumerate(METHODS):
            if m in methods:
                self.method.set_index(i)
                break
        self.refresh()

    def refresh(self) -> None:
        method, label, hint = METHODS[self.method.index()]
        q = self.quantity.currentData()
        rows = [s for s in self.result.get("sensitivity", []) if s["method"] == method and s["quantity"] == q]
        if method == "SENSITIVITY_METHOD_GUM_COEFFICIENT":
            u = self.uncertainties
            items = [(s["inputCode"], float(s.get("value", 0.0)) * u.get(s["inputCode"], 0.0)) for s in rows]
        else:
            items = [(s["inputCode"], float(s.get("value", 0.0))) for s in rows]
        self.hint.setText(hint if rows else f"{hint}. Для вибраного запуску значень немає.")
        self.chart.set_data(items, f"{label} · {Q_LABEL[q]}")
        fill(self.table, [[s["inputCode"], fmt(s.get("value"), 5), fmt(s.get("ciLower"), 4), fmt(s.get("ciUpper"), 4)]
                          for s in sorted(rows, key=lambda s: -abs(float(s.get("value", 0.0))))])


class TrajectoriesPage(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.run: RunRef | None = None
        content, lay = page_container()
        lay.addWidget(page_header("Пучок траєкторій", "Траєкторії вибраних елементів вибірки перераховуються за "
                                                      "збереженим seed без запису в БД (SRS-FUN-54)."))
        self.banner = Banner()
        lay.addWidget(self.banner)
        controls = Card()
        row = QHBoxLayout()
        self.count = spin(1, 200, 40)
        self.dt = dspin(0.01, 1.0, 0.1, 2, 0.05, " с")
        self.build_btn = QPushButton("Побудувати")
        self.build_btn.setObjectName("Primary")
        self.build_btn.clicked.connect(self.build)
        row.addWidget(QLabel("Кількість траєкторій"))
        row.addWidget(self.count)
        row.addSpacing(12)
        row.addWidget(QLabel("Крок дискретизації"))
        row.addWidget(self.dt)
        row.addSpacing(12)
        row.addWidget(self.build_btn)
        row.addStretch(1)
        controls.add(row)
        lay.addWidget(controls)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.side = TrajectoryChart("Дальність x, м", "Висота y, м", "Вигляд збоку (x–y)")
        self.top = TrajectoryChart("Дальність x, м", "Бічне відхилення z, м", "Вигляд згори (x–z)")
        split.addWidget(self.side)
        split.addWidget(self.top)
        split.setMinimumHeight(430)
        lay.addWidget(split, 1)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(content))

    def set_palette(self) -> None:
        p = self.ctx.palette
        self.banner.set_palette(p)
        self.side.set_palette(p)
        self.top.set_palette(p)
        self.build_btn.setIcon(icons.icon("trajectory", p.accent_text))

    def set_run(self, run: RunRef) -> None:
        self.run = run

    def build(self) -> None:
        if self.run is None:
            self.banner.show_message("Спочатку виконайте або відкрийте запуск.", "warning")
            return
        total = int(self.ctx.results.get(self.run.name, {}).get("statistics", [{}])[0].get("sampleSize", 0) or 0)
        n = self.count.value()
        indices = list(range(n)) if total == 0 else [int(i) for i in np.linspace(0, max(total - 1, 0), n)]
        indices = sorted(set(indices))
        self.build_btn.setEnabled(False)
        self.ctx.client.call("GetTrajectoryBundle", {"name": self.run.name, "sampleIndices": [str(i) for i in indices],
                                                     "timeStepS": self.dt.value()}, self._on_bundle, self._on_error)

    def _on_error(self, err: RpcError) -> None:
        self.build_btn.setEnabled(True)
        hint = " Зменште кількість траєкторій або збільште крок." if err.reason == "BUNDLE_TOO_LARGE" else ""
        self.banner.show_message(f"{err.text()}.{hint}", "danger")

    def _on_bundle(self, bundle: dict[str, Any]) -> None:
        self.build_btn.setEnabled(True)
        self.banner.hide()
        side, top, failed = [], [], 0
        for t in bundle.get("trajectories", []):
            raw = base64.b64decode(t.get("pointsF64le", ""))
            pts = np.frombuffer(raw, dtype="<f8").reshape(-1, 4) if raw else np.zeros((0, 4))
            if t.get("failed"):
                failed += 1
            if pts.shape[0] > 1:
                side.append(pts[:, [1, 2]])
                top.append(pts[:, [1, 3]])
        self.side.set_data(side, failed)
        self.top.set_data(top, failed)
        if failed:
            self.banner.show_message(f"Невдалих траєкторій у пучку: {failed}", "warning")


class HistoryPage(QWidget):
    """Історія запусків з read model (mode=ro), keyset-пагінація по 50 рядків (UC-05, крок 1)."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.rows: list[Any] = []
        content, lay = page_container()
        lay.addWidget(page_header("Історія запусків", "Запуски поточної бази даних. У режимі «Гість» — лише цього "
                                                      "сеансу; у режимі «Користувач» — профілю."))
        self.banner = Banner()
        lay.addWidget(self.banner)
        bar = QHBoxLayout()
        self.refresh_btn = QPushButton("Оновити")
        self.open_btn = QPushButton("Відкрити результати")
        self.repro_btn = QPushButton("Відтворити за seed")
        self.cmp_btn = QPushButton("До порівняння")
        self.more_btn = QPushButton("Ще 50")
        for b in (self.refresh_btn, self.open_btn, self.repro_btn, self.cmp_btn, self.more_btn):
            bar.addWidget(b)
        bar.addStretch(1)
        lay.addLayout(bar)
        self.table = table(["Створено (UTC)", "Експеримент", "Модель", "Тип", "Статус", "Seed", "N", "Невдалих"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setMinimumHeight(460)
        self.table.doubleClicked.connect(lambda _i: self._open())
        lay.addWidget(self.table, 1)
        self.refresh_btn.clicked.connect(self.reload)
        self.more_btn.clicked.connect(self.more)
        self.open_btn.clicked.connect(self._open)
        self.repro_btn.clicked.connect(self._reproduce)
        self.cmp_btn.clicked.connect(self._compare)
        self.reproduce_handler: Any = None
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(content))

    def set_palette(self) -> None:
        p = self.ctx.palette
        self.banner.set_palette(p)
        self.refresh_btn.setIcon(icons.icon("refresh", p.text))
        self.repro_btn.setIcon(icons.icon("reproduce", p.text))
        self.cmp_btn.setIcon(icons.icon("compare", p.text))
        self.open_btn.setIcon(icons.icon("results", p.text))

    def reload(self) -> None:
        self.rows = []
        self.more()

    def more(self) -> None:
        rm = self.ctx.read_model
        if rm is None:
            self.banner.show_message("База даних недоступна для читання.", "warning")
            return
        after = (self.rows[-1].created_at, self.rows[-1].row_id) if self.rows else None
        page = rm.overview(after)
        self.rows += page
        self.more_btn.setEnabled(len(page) == 50)
        kinds = {"MONTE_CARLO": "Монте-Карло", "SOBOL": "Соболь", "OAT": "OAT"}
        fill(self.table, [[r.created_at.replace("T", " ")[:19], r.title, r.model, kinds.get(r.kind, r.kind),
                           STATUS_LABELS.get(r.status, r.status) + (" ↻" if r.reproduces else ""), str(r.root_seed),
                           f"{r.n_completed:,}".replace(",", " "), str(r.n_failed)] for r in self.rows])
        self.repro_btn.setEnabled(self.ctx.user_mode)
        self.repro_btn.setToolTip("" if self.ctx.user_mode else "Доступно в режимі «Користувач»")

    def selected(self) -> RunRef | None:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        r = self.rows[rows[0].row()]
        return RunRef(r.name, str(r.root_seed), r.status, r.kind, r.title, r.model)

    def _open(self) -> None:
        run = self.selected()
        if run is not None:
            self.ctx.run_selected.emit(run)
            self.ctx.navigate.emit("results")

    def _reproduce(self) -> None:
        run = self.selected()
        if run is not None and self.reproduce_handler is not None:
            self.reproduce_handler(run.name)

    def _compare(self) -> None:
        run = self.selected()
        if run is not None:
            self.ctx.compare_added.emit(run)


class ComparePage(QWidget):
    """Порівняння двох і більше збережених запусків в одному вікні (UC-07, SRS-FUN-55)."""

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.runs: list[RunRef] = []
        content, lay = page_container()
        lay.addWidget(page_header("Порівняння", "Статистики та розподіли вибраної величини для кількох запусків."))
        bar = QHBoxLayout()
        self.quantity = quantity_combo()
        self.quantity.currentIndexChanged.connect(self.refresh)
        self.clear_btn = QPushButton("Очистити")
        self.clear_btn.clicked.connect(self.clear)
        bar.addWidget(QLabel("Величина"))
        bar.addWidget(self.quantity)
        bar.addStretch(1)
        bar.addWidget(self.clear_btn)
        lay.addLayout(bar)
        self.table = table(["Запуск", "Експеримент", "Seed", "n", "Середнє", "σ", "Інтервал охоплення", "δ GUM"])
        self.table.setMinimumHeight(200)
        lay.addWidget(self.table)
        self.chart = CompareChart()
        self.chart.setMinimumHeight(380)
        lay.addWidget(self.chart, 1)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(content))
        ctx.compare_added.connect(self.add)

    def set_palette(self) -> None:
        self.chart.set_palette(self.ctx.palette)
        self.clear_btn.setIcon(icons.icon("trash", self.ctx.palette.text))

    def add(self, run: RunRef) -> None:
        if any(r.name == run.name for r in self.runs):
            return
        self.runs.append(run)
        if run.name in self.ctx.results:
            self.refresh()
        else:
            name = run.name
            self.ctx.client.call("GetRunResult", {"name": name}, lambda res: self._loaded(name, res),
                                 lambda _e: self.refresh())

    def _loaded(self, name: str, result: dict[str, Any]) -> None:
        self.ctx.results[name] = result
        self.refresh()

    def clear(self) -> None:
        self.runs.clear()
        self.refresh()

    def refresh(self) -> None:
        q = self.quantity.currentData()
        rows = [compare_row(run, self.ctx.results.get(run.name, {}), q) for run in self.runs]
        series = [(series_name(run), v) for run in self.runs if (v := self.ctx.samples(run, q)) is not None]
        fill(self.table, rows)
        self.chart.set_data(series, Q_LABEL[q])


def _first(items: list[dict[str, Any]], **match: str) -> dict[str, Any] | None:
    return next((x for x in items if all(x.get(k) == v for k, v in match.items())), None)


def compare_row(run: RunRef, res: dict[str, Any], q: str) -> list[str]:
    """Рядок таблиці порівняння: n, середнє, σ, найкоротший інтервал охоплення, δ GUM для величини q."""
    s = _first(res.get("statistics", []), quantity=q) or {}
    cov = _first(res.get("intervals", []), quantity=q, kind="INTERVAL_KIND_COVERAGE_SHORTEST")
    rel = (_first(res.get("gumValidations", []), quantity=q) or {}).get("relDeviation")
    return [run.short, run.title or "—", run.seed, f"{int(s.get('sampleSize', 0)):,}".replace(",", " "),
            fmt(s.get("mean")), fmt(s.get("std"), 5), f"[{fmt(cov['lower'])}; {fmt(cov['upper'])}]" if cov else "—",
            f"{100 * rel:.2f} %" if rel is not None else "—"]


def series_name(run: RunRef) -> str:
    return f"{run.short} (seed {run.seed[:6]}…)" if len(run.seed) > 6 else f"{run.short} (seed {run.seed})"
