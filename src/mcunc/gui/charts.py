"""Графіки результатів на Qt Charts: гістограма з нормальною апроксимацією, розсіювання точки
падіння з еліпсами, збіжність, tornado, пучок траєкторій, порівняння розподілів."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
import shiboken6
from PySide6.QtCharts import (
    QAbstractBarSeries,
    QAreaSeries,
    QBarCategoryAxis,
    QBarSet,
    QChart,
    QChartView,
    QHorizontalBarSeries,
    QLineSeries,
    QLogValueAxis,
    QScatterSeries,
    QValueAxis,
)
from PySide6.QtCore import QMargins, QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen

from mcunc.gui.theme import LIGHT, Palette

MAX_SCATTER = 4000


def _alpha(color: str, a: int) -> QColor:
    c = QColor(color)
    c.setAlpha(a)
    return c


class ThemedChart(QChartView):
    """QChartView зі стилем поточної теми; підкласи будують серії в ``redraw``."""

    def __init__(self, title: str = "") -> None:
        self._chart = self._new_chart()
        super().__init__(self._chart)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._palette = LIGHT
        self._title = title
        self.setMinimumHeight(280)
        self._style()

    @property
    def chart_obj(self) -> QChart:
        return self._chart

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._style()
        self.redraw()

    def redraw(self) -> None:
        self._reset()
        self._draw()
        self._polish()

    def _draw(self) -> None:  # перевизначається підкласами
        return None

    def _polish(self) -> None:
        """«Круглі» поділки осей: 0, 500, 1000 замість 588.036."""
        for ax in self._chart.axes():
            if isinstance(ax, QValueAxis) and not ax.property("fixed"):
                ax.applyNiceNumbers()

    def _style(self) -> None:
        p = self._palette
        self._chart.setBackgroundBrush(QBrush(QColor(p.surface)))
        self._chart.setBackgroundRoundness(10)
        self._chart.setPlotAreaBackgroundVisible(False)
        self._chart.setTitleBrush(QBrush(QColor(p.text)))
        f = QFont(self.font())
        f.setPointSizeF(10.5)
        f.setBold(True)
        self._chart.setTitleFont(f)
        self._chart.setTitle(self._title)
        self._chart.legend().setLabelColor(QColor(p.text_muted))
        self.setBackgroundBrush(QBrush(QColor(p.surface)))

    @staticmethod
    def _new_chart() -> QChart:
        chart = QChart()
        chart.setMargins(QMargins(6, 6, 6, 6))
        chart.legend().setAlignment(Qt.AlignmentFlag.AlignBottom)
        chart.setAnimationOptions(QChart.AnimationOption.NoAnimation)
        return chart

    def _reset(self) -> None:
        """Кожне перемальовування — новий QChart: QtCharts лишає на сцені «привиди» знятих осей."""
        old = self._chart
        self._chart = self._new_chart()
        self.setChart(self._chart)
        shiboken6.delete(old)
        self._style()

    def _style_axis(self, ax: QValueAxis | QLogValueAxis, title: str) -> None:
        p = self._palette
        ax.setTitleText(title)
        ax.setTitleBrush(QBrush(QColor(p.text_muted)))
        ax.setLabelsColor(QColor(p.text_muted))
        ax.setGridLineColor(QColor(p.border))
        ax.setLinePenColor(QColor(p.border))
        ax.setMinorGridLineColor(_alpha(p.border, 90))

    def _axis(self, title: str) -> QValueAxis:
        ax = QValueAxis()
        ax.setLabelFormat("%.6g")
        ax.setTickCount(6)
        self._style_axis(ax, title)
        return ax

    def _log_axis(self, title: str) -> QLogValueAxis:
        ax = QLogValueAxis()
        ax.setBase(10)
        ax.setLabelFormat("%g")
        ax.setMinorTickCount(-1)
        self._style_axis(ax, title)
        return ax

    def _attach(self, series: object, ax_x: object, ax_y: object) -> None:
        self._chart.addSeries(series)  # type: ignore[arg-type]
        series.attachAxis(ax_x)  # type: ignore[attr-defined]
        series.attachAxis(ax_y)  # type: ignore[attr-defined]

    def _line(self, points: Sequence[tuple[float, float]], color: str, width: float = 2.0, name: str = "",
              dash: bool = False) -> QLineSeries:
        s = QLineSeries()
        s.setName(name)
        pen = QPen(QColor(color))
        pen.setWidthF(width)
        if dash:
            pen.setStyle(Qt.PenStyle.DashLine)
        s.setPen(pen)
        s.replace([QPointF(float(x), float(y)) for x, y in points])
        return s

    def _empty(self, text: str) -> None:
        self._reset()
        self._chart.setTitle(f"{self._title}\n{text}" if self._title else text)


def _area(upper: QLineSeries, lower: QLineSeries) -> QAreaSeries:
    """QAreaSeries не володіє межовими серіями: без батька Python видалить їх раніше за графік (segfault)."""
    area = QAreaSeries(upper, lower)
    upper.setParent(area)
    lower.setParent(area)
    return area


class HistogramChart(ThemedChart):
    def __init__(self) -> None:
        super().__init__("")
        self._values: np.ndarray | None = None
        self._label = ""
        self._interval: tuple[float, float] | None = None
        self._message = "Дані відсутні"

    def set_data(self, values: np.ndarray | None, label: str, interval: tuple[float, float] | None = None,
                 message: str = "Вибірки не збережено") -> None:
        self._values = None if values is None else values[np.isfinite(values)]
        self._label = label
        self._interval = interval
        self._message = message
        self.redraw()

    @property
    def total(self) -> int:
        return 0 if self._values is None else int(self._values.size)

    def _draw(self) -> None:
        y = self._values
        if y is None or y.size < 2:
            self._empty(self._message)
            return
        p = self._palette
        bins = int(np.clip(math.ceil(math.sqrt(y.size)), 10, 60))
        counts, edges = np.histogram(y, bins=bins)
        upper = QLineSeries()
        lower = QLineSeries()
        pts: list[QPointF] = []
        for c, a, b in zip(counts, edges[:-1], edges[1:], strict=True):
            pts += [QPointF(a, float(c)), QPointF(b, float(c))]
        upper.replace(pts)
        lower.replace([QPointF(edges[0], 0.0), QPointF(edges[-1], 0.0)])
        area = _area(upper, lower)
        area.setName(f"Гістограма, n = {y.size:,}".replace(",", " "))
        area.setBrush(QBrush(_alpha(p.series[0], 150)))
        pen = QPen(QColor(p.series[0]))
        pen.setWidthF(1.0)
        area.setPen(pen)
        ax_x = self._axis(self._label)
        ax_y = self._axis("Кількість")
        ax_y.setLabelFormat("%.0f")
        self._chart.addAxis(ax_x, Qt.AlignmentFlag.AlignBottom)
        self._chart.addAxis(ax_y, Qt.AlignmentFlag.AlignLeft)
        self._attach(area, ax_x, ax_y)
        mean, sd = float(y.mean()), float(y.std(ddof=1))
        peak = float(counts.max())
        if sd > 0:
            xs = np.linspace(edges[0], edges[-1], 200)
            pdf = np.exp(-0.5 * ((xs - mean) / sd) ** 2) / (sd * math.sqrt(2 * math.pi))
            scale = y.size * (edges[1] - edges[0])
            self._attach(self._line(list(zip(xs, pdf * scale, strict=True)), p.series[1], 2.2, "Нормальний закон"),
                         ax_x, ax_y)
            peak = max(peak, float((pdf * scale).max()))
        top = peak * 1.08
        self._attach(self._line([(mean, 0), (mean, top)], p.text, 1.5, "Середнє"), ax_x, ax_y)
        if self._interval is not None:
            lo, hi = self._interval
            self._attach(self._line([(lo, 0), (lo, top)], p.series[2], 1.8, "Інтервал охоплення 95 %", dash=True),
                         ax_x, ax_y)
            hi_line = self._line([(hi, 0), (hi, top)], p.series[2], 1.8, dash=True)
            self._attach(hi_line, ax_x, ax_y)
            self._chart.legend().markers(hi_line)[0].setVisible(False)
        ax_x.setRange(float(edges[0]), float(edges[-1]))
        ax_y.setRange(0.0, top)


class ScatterChart(ThemedChart):
    """Точки падіння (x, z) і еліпси розсіювання."""

    def __init__(self) -> None:
        super().__init__("")
        self._x: np.ndarray | None = None
        self._z: np.ndarray | None = None
        self._ellipses: list[dict[str, float]] = []

    def set_data(self, x: np.ndarray | None, z: np.ndarray | None, ellipses: list[dict[str, float]]) -> None:
        self._x, self._z, self._ellipses = x, z, ellipses
        self.redraw()

    def _draw(self) -> None:
        if (self._x is None or self._z is None) and not self._ellipses:
            self._empty("Вибірки не збережено")
            return
        ax_x = self._axis("Дальність x, м")
        ax_y = self._axis("Бічне відхилення z, м")
        self._chart.addAxis(ax_x, Qt.AlignmentFlag.AlignBottom)
        self._chart.addAxis(ax_y, Qt.AlignmentFlag.AlignLeft)
        clouds = [*self._points(ax_x, ax_y), *self._ellipse_lines(ax_x, ax_y)]
        if clouds:
            _fit(ax_x, np.concatenate([c[0] for c in clouds]))
            _fit(ax_y, np.concatenate([c[1] for c in clouds]))

    def _points(self, ax_x: QValueAxis, ax_y: QValueAxis) -> list[tuple[np.ndarray, np.ndarray]]:
        """Точки падіння; понад MAX_SCATTER — рівномірне проріджування для швидкості відмальовування."""
        if self._x is None or self._z is None:
            return []
        ok = np.isfinite(self._x) & np.isfinite(self._z)
        x, z = self._x[ok], self._z[ok]
        if x.size == 0:
            return []
        if x.size > MAX_SCATTER:
            idx = np.linspace(0, x.size - 1, MAX_SCATTER).astype(int)
            x, z = x[idx], z[idx]
        sc = QScatterSeries()
        sc.setName(f"Точки падіння ({x.size} з {int(ok.sum())})")
        sc.setMarkerSize(4.5)
        sc.setColor(_alpha(self._palette.series[0], 110))
        sc.setBorderColor(Qt.GlobalColor.transparent)
        sc.replace([QPointF(float(a), float(b)) for a, b in zip(x, z, strict=True)])
        self._attach(sc, ax_x, ax_y)
        return [(x, z)]

    def _ellipse_lines(self, ax_x: QValueAxis, ax_y: QValueAxis) -> list[tuple[np.ndarray, np.ndarray]]:
        p, out = self._palette, []
        t = np.linspace(0, 2 * math.pi, 120)
        for i, e in enumerate(self._ellipses):
            c, s = math.cos(e["angleRad"]), math.sin(e["angleRad"])
            a, b = e["semiMajor"], e["semiMinor"]
            ex = e["centerX"] + a * np.cos(t) * c - b * np.sin(t) * s
            ez = e["centerZ"] + a * np.cos(t) * s + b * np.sin(t) * c
            self._attach(self._line(list(zip(ex, ez, strict=True)), p.series[(i + 1) % len(p.series)], 2.2,
                                    f"Еліпс p = {e['probability']:g}"), ax_x, ax_y)
            out.append((ex, ez))
        return out


def _fit(ax: QValueAxis, values: np.ndarray, pad: float = 0.05) -> None:
    lo, hi = float(values.min()), float(values.max())
    margin = (hi - lo) * pad or 1.0
    ax.setRange(lo - margin, hi + margin)


class ConvergenceChart(ThemedChart):
    def __init__(self) -> None:
        super().__init__("")
        self._points: list[dict[str, float]] = []
        self._label = ""

    def set_data(self, points: list[dict[str, float]], label: str) -> None:
        self._points, self._label = points, label
        self.redraw()

    def _draw(self) -> None:
        pts = [q for q in self._points if float(q["n"]) >= 2]
        if len(pts) < 2:
            self._empty("Немає даних збіжності")
            return
        p = self._palette
        n = np.array([float(q["n"]) for q in pts])
        mean = np.array([float(q["mean"]) for q in pts])
        se = np.array([float(q.get("stdErrorMean", 0.0)) for q in pts])
        ax_x = self._log_axis("Обсяг вибірки n (логарифмічна шкала)")
        ax_y = self._axis(self._label)
        self._chart.addAxis(ax_x, Qt.AlignmentFlag.AlignBottom)
        self._chart.addAxis(ax_y, Qt.AlignmentFlag.AlignLeft)
        up = self._line(list(zip(n, mean + 2 * se, strict=True)), p.series[0], 0.5)
        lo = self._line(list(zip(n, mean - 2 * se, strict=True)), p.series[0], 0.5)
        band = _area(up, lo)
        band.setName("Середнє ± 2·SE")
        band.setBrush(QBrush(_alpha(p.series[0], 55)))
        band.setPen(QPen(Qt.PenStyle.NoPen))
        self._attach(band, ax_x, ax_y)
        self._attach(self._line(list(zip(n, mean, strict=True)), p.series[0], 2.2, "Середнє"), ax_x, ax_y)
        ax_x.setRange(float(n.min()), float(n.max()))
        lo_v, hi_v = float((mean - 2 * se).min()), float((mean + 2 * se).max())
        pad = (hi_v - lo_v) * 0.05 or 1.0
        ax_y.setRange(lo_v - pad, hi_v + pad)


class TornadoChart(ThemedChart):
    """Діаграма tornado: впорядковані за модулем значення індексів (SRS-FUN-56)."""

    def __init__(self) -> None:
        super().__init__("")
        self._items: list[tuple[str, float]] = []
        self._label = ""

    def set_data(self, items: list[tuple[str, float]], label: str) -> None:
        self._items = sorted(items, key=lambda it: abs(it[1]))
        self._label = label
        self.redraw()

    def entries(self) -> list[tuple[str, float]]:
        return list(self._items)

    def _draw(self) -> None:
        if not self._items:
            self._empty("Немає індексів чутливості для вибраного методу")
            return
        p = self._palette
        bars = QBarSet(self._label)
        bars.setColor(QColor(p.series[0]))
        bars.setPen(QPen(Qt.PenStyle.NoPen))
        # Від'ємні значення (SRC, OAT) — іншим кольором через «вибрані» стовпці QBarSet (Qt ≥ 6.2).
        bars.setSelectedColor(QColor(p.series[1]))
        for _, v in self._items:
            bars.append(v)
        bars.selectBars([i for i, (_, v) in enumerate(self._items) if v < 0])
        bars.setLabelColor(QColor(p.text))
        series = QHorizontalBarSeries()
        series.append(bars)
        series.setBarWidth(0.62)
        series.setLabelsVisible(True)
        series.setLabelsPosition(QAbstractBarSeries.LabelsPosition.LabelsOutsideEnd)
        series.setLabelsFormat("@value")
        series.setLabelsPrecision(3)
        self._chart.addSeries(series)
        self._chart.legend().setVisible(False)
        cats = QBarCategoryAxis()
        cats.append([name for name, _ in self._items])
        cats.setLabelsColor(QColor(p.text))
        cats.setGridLineVisible(False)
        cats.setLinePenColor(QColor(p.border))
        ax_v = self._axis(self._label)
        peak = max(abs(v) for _, v in self._items) or 1.0
        lo = -peak * 1.25 if any(v < 0 for _, v in self._items) else 0.0
        ax_v.setRange(lo, peak * 1.25)
        self._chart.addAxis(cats, Qt.AlignmentFlag.AlignLeft)
        self._chart.addAxis(ax_v, Qt.AlignmentFlag.AlignBottom)
        series.attachAxis(cats)
        series.attachAxis(ax_v)


class TrajectoryChart(ThemedChart):
    def __init__(self, x_label: str, y_label: str, title: str = "") -> None:
        super().__init__(title)
        self._lines: list[np.ndarray] = []
        self._labels = (x_label, y_label)
        self._failed = 0

    def set_data(self, lines: list[np.ndarray], failed: int = 0) -> None:
        self._lines, self._failed = lines, failed
        self.redraw()

    @property
    def count(self) -> int:
        return len(self._lines)

    def _draw(self) -> None:
        if not self._lines:
            self._empty("Побудуйте пучок траєкторій")
            return
        p = self._palette
        self._chart.legend().setVisible(False)
        ax_x = self._axis(self._labels[0])
        ax_y = self._axis(self._labels[1])
        self._chart.addAxis(ax_x, Qt.AlignmentFlag.AlignBottom)
        self._chart.addAxis(ax_y, Qt.AlignmentFlag.AlignLeft)
        alpha = int(np.clip(255 * 6 / max(len(self._lines), 6), 40, 230))
        for ln in self._lines:
            s = QLineSeries()
            pen = QPen(_alpha(p.series[0], alpha))
            pen.setWidthF(1.3)
            s.setPen(pen)
            s.replace([QPointF(float(a), float(b)) for a, b in ln])
            self._attach(s, ax_x, ax_y)
        allp = np.vstack(self._lines)
        pad_y = (allp[:, 1].max() - allp[:, 1].min()) * 0.06 or 1.0
        ax_x.setRange(float(allp[:, 0].min()), float(allp[:, 0].max()) or 1.0)
        ax_y.setRange(float(min(allp[:, 1].min(), 0.0)) - pad_y * 0.2, float(allp[:, 1].max()) + pad_y)


class CompareChart(ThemedChart):
    """Накладені щільності розподілу вибраної величини для кількох запусків (SRS-FUN-55)."""

    def __init__(self) -> None:
        super().__init__("")
        self._series: list[tuple[str, np.ndarray]] = []
        self._label = ""

    def set_data(self, series: list[tuple[str, np.ndarray]], label: str) -> None:
        self._series, self._label = series, label
        self.redraw()

    @property
    def count(self) -> int:
        return len(self._series)

    def _draw(self) -> None:
        data = [(n, v[np.isfinite(v)]) for n, v in self._series if v is not None and np.isfinite(v).sum() > 1]
        if not data:
            self._empty("Додайте запуски зі збереженими вибірками")
            return
        p = self._palette
        lo = min(float(v.min()) for _, v in data)
        hi = max(float(v.max()) for _, v in data)
        edges = np.linspace(lo, hi if hi > lo else lo + 1.0, 50)
        ax_x = self._axis(self._label)
        ax_y = self._axis("Щільність")
        self._chart.addAxis(ax_x, Qt.AlignmentFlag.AlignBottom)
        self._chart.addAxis(ax_y, Qt.AlignmentFlag.AlignLeft)
        top = 0.0
        for i, (name, v) in enumerate(data):
            dens, _ = np.histogram(v, bins=edges, density=True)
            self._attach(self._line(_steps(dens, edges), p.series[i % len(p.series)], 2.0, name), ax_x, ax_y)
            top = max(top, float(dens.max()))
        ax_x.setRange(float(edges[0]), float(edges[-1]))
        ax_y.setRange(0.0, top * 1.1 or 1.0)


def _steps(dens: np.ndarray, edges: np.ndarray) -> list[tuple[float, float]]:
    """Ступінчаста лінія гістограми щільності (контур без заливки — кілька запусків не перекриваються)."""
    pts: list[tuple[float, float]] = [(float(edges[0]), 0.0)]
    for d, a, b in zip(dens, edges[:-1], edges[1:], strict=True):
        pts += [(float(a), float(d)), (float(b), float(d))]
    pts.append((float(edges[-1]), 0.0))
    return pts
