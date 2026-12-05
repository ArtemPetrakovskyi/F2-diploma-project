"""Сторінка «Результати»: KPI, графіки розподілу, розсіювання, збіжності, таблиці (UC-06, SRS-FUN-53)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QWidget,
)

from mcunc.gui import icons
from mcunc.gui.charts import ConvergenceChart, HistogramChart, ScatterChart
from mcunc.gui.client import RpcError
from mcunc.gui.state import Q_LABEL, QUANTITIES, AppContext, RunRef
from mcunc.gui.widgets import (
    STATUS_LABELS,
    Badge,
    Banner,
    KpiCard,
    fmt,
    page_container,
    page_header,
    scroll_page,
    status_kind,
)

INTERVALS = {"INTERVAL_KIND_COVERAGE_SHORTEST": "Найкоротший інтервал охоплення (JCGM 101)",
             "INTERVAL_KIND_CI_MEAN_STUDENT": "ДІ середнього (Стьюдент)",
             "INTERVAL_KIND_CI_BOOTSTRAP_PERCENTILE": "ДІ середнього (bootstrap percentile)"}
TESTS = {"NORMALITY_TEST_KIND_DAGOSTINO_PEARSON": "D'Agostino–Pearson",
         "NORMALITY_TEST_KIND_SHAPIRO_WILK": "Шапіро–Вілк"}


def table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setAlternatingRowColors(True)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return t


def _numeric(text: str) -> bool:
    if text.startswith("["):  # інтервал [a; b]
        return True
    try:
        float(text.replace("\u202f", "").replace(" ", "").replace("%", "").replace("—", "nan"))
    except ValueError:
        return False
    return True


def fill(t: QTableWidget, rows: list[list[str]]) -> None:
    """Заповнення таблиці: числа вирівнюються праворуч, текст — ліворуч."""
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            item = QTableWidgetItem(text)
            if c > 0 and _numeric(text):
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            t.setItem(r, c, item)


class ResultsPage(QWidget):
    result_loaded = Signal(dict)

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.run: RunRef | None = None
        self.result: dict[str, Any] = {}
        self.meta: dict[str, Any] = {}
        self.last_export: str = ""
        content, lay = page_container()
        lay.addWidget(page_header("Результати", "Статистики вихідних величин, розподіли, еліпси розсіювання точки "
                                                "падіння та порівняння з GUM."))
        self.banner = Banner()
        lay.addWidget(self.banner)
        head = QHBoxLayout()
        self.run_label = QLabel("Запуск не вибрано")
        self.run_label.setObjectName("CardTitle")
        self.run_status = Badge()
        head.addWidget(self.run_label)
        head.addWidget(self.run_status)
        head.addStretch(1)
        self.quantity = QComboBox()
        for q, _, name, unit in QUANTITIES:
            self.quantity.addItem(f"{name}, {unit}", q)
        self.quantity.currentIndexChanged.connect(self.refresh)
        head.addWidget(QLabel("Величина"))
        head.addWidget(self.quantity)
        lay.addLayout(head)
        actions = QHBoxLayout()
        self.export_btns: dict[str, QPushButton] = {}
        for fmt_name in ("PDF", "HTML", "CSV"):
            b = QPushButton(f"Звіт {fmt_name}")
            b.clicked.connect(lambda _=False, f=fmt_name: self.export_dialog(f))
            self.export_btns[fmt_name] = b
            actions.addWidget(b)
        self.reproduce_btn = QPushButton("Відтворити за seed")
        self.compare_btn = QPushButton("До порівняння")
        actions.addSpacing(10)
        actions.addWidget(self.reproduce_btn)
        actions.addWidget(self.compare_btn)
        actions.addStretch(1)
        self.compare_btn.clicked.connect(lambda: self.run and self.ctx.compare_added.emit(self.run))
        lay.addLayout(actions)
        kpis = QHBoxLayout()
        self.k_mean = KpiCard("Середнє ± σ")
        self.k_interval = KpiCard("Інтервал охоплення")
        self.k_se = KpiCard("Стандартна похибка середнього")
        self.k_gum = KpiCard("MC проти GUM")
        for k in (self.k_mean, self.k_interval, self.k_se, self.k_gum):
            kpis.addWidget(k)
        lay.addLayout(kpis)
        self.tabs = QTabWidget()
        self.hist = HistogramChart()
        self.scatter = ScatterChart()
        self.conv = ConvergenceChart()
        self.stats = table(["Величина", "n", "Середнє", "Медіана", "σ", "SE", "Асиметрія", "Ексцес", "Квантилі"])
        self.intervals = table(["Величина", "Тип", "p", "Нижня межа", "Верхня межа"])
        self.gum = table(["Величина", "f(x̂)", "u_GUM", "u_MC", "δ, %", "Зсув", "Еталон M1"])
        self.normal = table(["Величина", "Тест", "Статистика", "p-значення", "n"])
        self.tabs.addTab(self.hist, "Розподіл")
        self.tabs.addTab(self.scatter, "Розсіювання точки падіння")
        self.tabs.addTab(self.conv, "Збіжність")
        self.tabs.addTab(self.stats, "Статистики")
        self.tabs.addTab(self.intervals, "Інтервали")
        self.tabs.addTab(self.gum, "MC проти GUM")
        self.tabs.addTab(self.normal, "Нормальність")
        self.tabs.setMinimumHeight(470)
        lay.addWidget(self.tabs, 1)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll_page(content))
        self._set_enabled(False)

    def set_palette(self) -> None:
        p = self.ctx.palette
        for w in (self.run_status, self.banner):
            w.set_palette(p)
        for chart in (self.hist, self.scatter, self.conv):
            chart.set_palette(p)
        for b in self.export_btns.values():
            b.setIcon(icons.icon("export", p.text))
        self.reproduce_btn.setIcon(icons.icon("reproduce", p.text))
        self.compare_btn.setIcon(icons.icon("compare", p.text))

    def _set_enabled(self, on: bool) -> None:
        for b in (*self.export_btns.values(), self.compare_btn):
            b.setEnabled(on)
        self.reproduce_btn.setEnabled(on and self.ctx.user_mode)
        self.reproduce_btn.setToolTip("" if self.ctx.user_mode else "Відтворення доступне в режимі «Користувач»")

    # ------------------------------------------------------------------ завантаження

    def show_run(self, run: RunRef) -> None:
        self.run = run
        self.banner.hide()
        self.run_label.setText(f"Запуск {run.short}")
        self.ctx.client.call("GetRun", {"name": run.name}, self._on_meta, lambda e: None)
        self.ctx.client.call("GetRunResult", {"name": run.name}, self._on_result, self._on_error)

    def _on_meta(self, meta: dict[str, Any]) -> None:
        self.meta = meta
        if self.run is None:
            return
        self.run.seed = meta.get("rootSeed", self.run.seed)
        p = meta.get("progress", {})
        n = int(p.get("nCompleted", 0))
        kind = {"RUN_KIND_MONTE_CARLO": "Монте-Карло", "RUN_KIND_SOBOL": "Соболь", "RUN_KIND_OAT": "OAT"}.get(
            meta.get("kind", ""), "")
        extra = ""
        if meta.get("reproducesRun"):
            match = meta.get("reproductionMatch")
            extra = " · відтворення: " + ("бітовий збіг ✓" if match else "розбіжність ✗" if match is False else "—")
        self.run_label.setText(f"Запуск {self.run.short} · {kind} · seed {self.run.seed} · N = {n:,}".replace(",", " ")
                               + extra)
        status = meta.get("status", "")
        self.run_status.show_status(STATUS_LABELS.get(status, status), status_kind(status))

    def _on_error(self, err: RpcError) -> None:
        self.result = {}
        self._set_enabled(False)
        msg = "Результати доступні лише для успішно завершених запусків." if err.reason == "RUN_NOT_SUCCEEDED" \
            else err.text()
        self.banner.show_message(msg, "warning")
        self.refresh()

    def _on_result(self, result: dict[str, Any]) -> None:
        self.result = result
        if self.run is not None:
            self.ctx.results[self.run.name] = result
        self._set_enabled(True)
        self.refresh()
        self.result_loaded.emit(result)

    # ------------------------------------------------------------------ відображення

    def refresh(self) -> None:
        q = self.quantity.currentData()
        res = self.result
        cov = next((i for i in res.get("intervals", []) if i["quantity"] == q
                    and i["kind"] == "INTERVAL_KIND_COVERAGE_SHORTEST"), None)
        self._update_kpis(res, q, cov)
        self._update_charts(res, q, cov)
        self._fill_tables(res)

    def _update_kpis(self, res: dict[str, Any], q: str, cov: dict[str, Any] | None) -> None:
        s = next((x for x in res.get("statistics", []) if x["quantity"] == q), None)
        if s:
            self.k_mean.set(f"{fmt(s['mean'], 6)}", f"σ = {fmt(s['std'], 4)} · медіана {fmt(s.get('median'), 6)}")
            self.k_se.set(fmt(s.get("stdErrorMean"), 3), f"n = {int(s.get('sampleSize', 0)):,}".replace(",", " "))
        else:
            self.k_mean.set("—", "статистики відсутні для цього типу запуску")
            self.k_se.set("—")
        if cov:
            self.k_interval.set(f"[{fmt(cov['lower'], 6)}; {fmt(cov['upper'], 6)}]",
                                f"p = {cov['probability']:g}, найкоротший (JCGM 101)")
        else:
            self.k_interval.set("—")
        g = next((x for x in res.get("gumValidations", []) if x["quantity"] == q), None)
        rel = g.get("relDeviation") if g else None
        if g and rel is not None:
            self.k_gum.set(f"δ = {100 * rel:.2f} %", f"u_GUM = {fmt(g.get('uGum'), 4)}, u_MC = {fmt(g.get('uMc'), 4)}")
        else:
            self.k_gum.set("—", "валідацію проти GUM не виконано")

    def _update_charts(self, res: dict[str, Any], q: str, cov: dict[str, Any] | None) -> None:
        run = self.run if res else None
        if run is None:
            self.hist.set_data(None, Q_LABEL[q], None, "Запуск не вибрано")
            self.scatter.set_data(None, None, [])
        else:
            self.hist.set_data(self.ctx.samples(run, q), Q_LABEL[q], (cov["lower"], cov["upper"]) if cov else None,
                               "Вибірки не збережено (увімкніть «Зберігати вибірки»)")
            x, z = self.ctx.samples(run, "QUANTITY_IMPACT_X"), self.ctx.samples(run, "QUANTITY_IMPACT_Z")
            self.scatter.set_data(x, z, res.get("ellipses", []))
        self.conv.set_data([c for c in res.get("convergence", []) if c["quantity"] == q], Q_LABEL[q])

    def _fill_tables(self, res: dict[str, Any]) -> None:
        fill(self.stats, [[Q_LABEL[s["quantity"]], f"{int(s.get('sampleSize', 0)):,}".replace(",", " "),
                           fmt(s.get("mean")), fmt(s.get("median")), fmt(s.get("std"), 5),
                           fmt(s.get("stdErrorMean"), 3),
                           fmt(s.get("skewness"), 3), fmt(s.get("kurtosis"), 3),
                           "; ".join(f"{q['level']:g}: {fmt(q['value'])}" for q in s.get("quantiles", []))]
                          for s in res.get("statistics", [])])
        fill(self.intervals, [[Q_LABEL[i["quantity"]], INTERVALS.get(i["kind"], i["kind"]), f"{i['probability']:g}",
                               fmt(i["lower"]), fmt(i["upper"])] for i in res.get("intervals", [])])
        fill(self.gum, [[Q_LABEL[g["quantity"]], fmt(g.get("yAtEstimate")), fmt(g.get("uGum"), 5),
                         fmt(g.get("uMc"), 5),
                         f"{100 * g['relDeviation']:.3f}" if g.get("relDeviation") is not None else "—",
                         fmt(g.get("meanShift"), 3),
                         f"{fmt(g['referenceMean'])} ± {fmt(g.get('referenceStd'), 4)}" if "referenceMean" in g
                         else "—"] for g in res.get("gumValidations", [])])
        fill(self.normal, [[Q_LABEL[t["quantity"]], TESTS.get(t["test"], t["test"]), fmt(t.get("statistic"), 5),
                            fmt(t.get("pValue"), 3), str(t.get("sampleSize", ""))]
                           for t in res.get("normalityTests", [])])

    # ------------------------------------------------------------------ експорт

    def export_dialog(self, fmt_name: str) -> None:
        directory = QFileDialog.getExistingDirectory(self, "Каталог для звіту", str(Path.home()))
        if directory:
            self.export(fmt_name, directory)

    def export(self, fmt_name: str, directory: str) -> None:
        if self.run is None:
            return
        name = f"mcunc_{self.run.short}_{time.strftime('%Y%m%d_%H%M%S')}.{fmt_name.lower()}"
        params = {"name": self.run.name, "format": f"REPORT_FORMAT_{fmt_name}", "outputDir": str(Path(directory)),
                  "fileName": name, "overwrite": False}
        self.ctx.client.call("ExportReport", params, self._on_exported,
                             lambda e: self.banner.show_message(f"Звіт не збережено: {e.text()}", "danger"))

    def _on_exported(self, resp: dict[str, Any]) -> None:
        self.last_export = resp.get("path", "")
        self.banner.show_message(f"Звіт збережено: {self.last_export} (SHA-256 {resp.get('sha256', '')[:12]}…)",
                                 "success")
        if self.isVisible() and not self.ctx.headless:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.last_export))
