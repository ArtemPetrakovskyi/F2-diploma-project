"""ReportRenderers: звіти PDF (ReportLab), HTML (Jinja2), CSV (SRS-FUN-58…60; 2.4.2 пп. 2, 6).

HTML: ``autoescape=True``, без JavaScript, Content-Security-Policy у ``<meta>``; гістограми —
вбудований SVG, побудований лише з чисел. CSV: текстові значення, що починаються з ``=``, ``+``,
``-``, ``@``, табуляції або CR, отримують префікс ``'`` (захист від CSV formula injection).
Запис файлу атомарний: тимчасовий файл 0600 → fsync → ``os.replace``.
"""

from __future__ import annotations

import csv
import hashlib
import io
import math
import os
import uuid
from importlib import resources
from pathlib import Path
from typing import Any

from jinja2 import Environment as JinjaEnvironment
from markupsafe import Markup

from mcunc.application.ports import ReportContext
from mcunc.domain.errors import McuncError, StatusCode
from mcunc.domain.types import Quantity

QUANTITY_LABELS = {
    Quantity.RANGE: ("Дальність R", "м"),
    Quantity.TIME_OF_FLIGHT: ("Час польоту T", "с"),
    Quantity.MAX_HEIGHT: ("Максимальна висота H", "м"),
    Quantity.IMPACT_X: ("Точка падіння x", "м"),
    Quantity.IMPACT_Z: ("Точка падіння z", "м"),
}
CSV_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")
FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:\\Windows\\Fonts\\arial.ttf",
    "C:\\Windows\\Fonts\\segoeui.ttf",
)



def fmt(value: Any, digits: int = 6) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        if not math.isfinite(value):
            return "—"
        return f"{value:.{digits}g}"
    return str(value)


def label(q: Quantity) -> str:
    name, unit = QUANTITY_LABELS[q]
    return f"{name}, {unit}"


def histogram_svg(edges: list[float], counts: list[int], width: int = 640, height: int = 220) -> Markup:
    """SVG гістограми лише з чисел (безпечний для вставки без екранування)."""
    peak = max(counts) or 1
    bar_w = (width - 60) / len(counts)
    bars = []
    for i, c in enumerate(counts):
        h = (height - 40) * c / peak
        x = 50 + i * bar_w
        bars.append(f'<rect x="{x:.2f}" y="{height - 25 - h:.2f}" width="{max(bar_w - 1, 0.5):.2f}" '
                    f'height="{h:.2f}" fill="#3e7cb1"/>')
    axis = (f'<line x1="50" y1="{height - 25}" x2="{width - 10}" y2="{height - 25}" stroke="#52606d"/>'
            f'<text x="50" y="{height - 8}" font-size="11">{edges[0]:.6g}</text>'
            f'<text x="{width - 10}" y="{height - 8}" font-size="11" text-anchor="end">{edges[-1]:.6g}</text>'
            f'<text x="45" y="20" font-size="11" text-anchor="end">{peak}</text>')
    # Розмітка складається лише з чисел, сформованих тут; даних користувача немає
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" role="img">'
    return Markup(svg + "".join(bars) + axis + "</svg>")  # noqa: S704  # nosec B704


def _rows(ctx: ReportContext) -> dict[str, Any]:
    res = ctx.results
    stats = [{"label": label(q), "n": s.sample_size, "mean": fmt(s.mean), "median": fmt(s.median), "std": fmt(s.std),
              "se": fmt(s.std_error_mean), "skew": fmt(s.skewness, 4), "kurt": fmt(s.kurtosis, 4)}
             for q, s in sorted(res.statistics.items())]
    intervals = [{"label": label(q), "kind": i.kind, "p": fmt(i.probability), "lo": fmt(i.lower), "hi": fmt(i.upper)}
                 for q, i in res.intervals]
    gum = [{"label": label(g.quantity), "y": fmt(g.y_at_estimate), "u_gum": fmt(g.u_gum), "u_mc": fmt(g.u_mc),
            "rel": fmt(g.rel_deviation, 4), "shift": fmt(g.mean_shift, 4),
            "ref": (f"{fmt(g.reference_mean)} ± {fmt(g.reference_std)}" if g.reference_mean is not None else "—")}
           for g in res.gum]
    sensitivity = [{"label": label(q), "method": s.method, "code": s.code, "value": fmt(s.value, 5),
                    "ci": f"[{fmt(s.ci_lower, 4)}; {fmt(s.ci_upper, 4)}]" if s.ci_lower is not None else "—"}
                   for q, s in res.sensitivity]
    ellipses = [tuple(fmt(v) for v in (e.probability, e.center_x, e.center_z, e.semi_major, e.semi_minor,
                                       e.angle_rad)) for e in res.ellipses]
    return {"stats": stats, "intervals": intervals, "gum": gum, "sensitivity": sensitivity, "ellipses": ellipses}


class ReportRenderers:
    def __init__(self) -> None:
        self._jinja = JinjaEnvironment(autoescape=True)
        source = resources.files("mcunc.adapters").joinpath("templates/report.html.j2").read_text(encoding="utf-8")
        self._template = self._jinja.from_string(source)
        self._font: str | None = None

    def render(self, fmt_name: str, context: ReportContext) -> bytes:
        if fmt_name == "HTML":
            return self.render_html(context)
        if fmt_name == "CSV":
            return self.render_csv(context)
        if fmt_name == "PDF":
            return self.render_pdf(context)
        raise McuncError(StatusCode.INVALID_ARGUMENT, "UNKNOWN_FORMAT", f"unsupported format {fmt_name}")

    # ------------------------------------------------------------------ HTML

    def render_html(self, ctx: ReportContext) -> bytes:
        histograms = [{"label": label(q), "svg": histogram_svg(*h)} for q, h in sorted(ctx.histograms.items())]
        html = self._template.render(experiment=ctx.experiment, run=ctx.run, generated_at=ctx.generated_at,
                                     histograms=histograms, **_rows(ctx))
        return html.encode("utf-8")

    # ------------------------------------------------------------------ CSV

    @staticmethod
    def _safe(cell: Any) -> Any:
        if isinstance(cell, str) and cell.startswith(CSV_DANGEROUS):
            return "'" + cell
        if isinstance(cell, float):
            return repr(cell) if math.isfinite(cell) else ""
        return cell

    def render_csv(self, ctx: ReportContext) -> bytes:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")

        def row(*cells: Any) -> None:
            w.writerow([self._safe(c) for c in cells])

        run, exp, res = ctx.run, ctx.experiment, ctx.results
        row("section", "key", "quantity", "param", "value", "lower", "upper")
        for key, value in (("experiment", exp.name), ("title", exp.config.title), ("model", exp.config.model_code),
                           ("model_version", exp.config.model_version), ("run", run.name),
                           ("root_seed", str(run.config.root_seed)), ("n_completed", run.n_completed),
                           ("n_failed", run.n_failed), ("chunk_size", run.config.chunk_size)):
            row("meta", key, "", "", value, "", "")
        for q, s in sorted(res.statistics.items()):
            for key, value in (("sample_size", s.sample_size), ("mean", s.mean), ("median", s.median),
                               ("variance", s.variance), ("std", s.std), ("skewness", s.skewness),
                               ("kurtosis", s.kurtosis), ("std_error_mean", s.std_error_mean)):
                row("statistic", key, q.name, "", value, "", "")
            for p, v in s.quantiles:
                row("statistic", "quantile", q.name, p, v, "", "")
        for q, i in res.intervals:
            row("interval", i.kind, q.name, i.probability, "", i.lower, i.upper)
        for q, t in res.normality:
            row("normality", t.test, q.name, t.sample_size, t.p_value, t.statistic, "")
        for e in res.ellipses:
            row("ellipse", "semi_axes", "IMPACT", e.probability, e.angle_rad, e.semi_minor, e.semi_major)
        for q, s in res.sensitivity:
            row("sensitivity", s.method, q.name, s.code, s.value, s.ci_lower if s.ci_lower is not None else "",
                s.ci_upper if s.ci_upper is not None else "")
        for g in res.gum:
            row("gum", "u_gum/u_mc", g.quantity.name, g.y_at_estimate, g.rel_deviation if g.rel_deviation is not None
                else "", g.u_gum, g.u_mc)
        return buf.getvalue().encode("utf-8")

    # ------------------------------------------------------------------ PDF

    def _pdf_font(self) -> str:
        if self._font is not None:
            return self._font
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont

        candidates = list(FONT_CANDIDATES)
        try:
            import matplotlib

            candidates.append(str(Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"))
        except ImportError:
            pass
        for path in candidates:
            if os.path.exists(path):
                pdfmetrics.registerFont(TTFont("McuncSans", path))
                self._font = "McuncSans"
                return self._font
        self._font = "Helvetica"
        return self._font

    def render_pdf(self, ctx: ReportContext) -> bytes:
        from reportlab.graphics.charts.barcharts import VerticalBarChart
        from reportlab.graphics.shapes import Drawing
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        font = self._pdf_font()
        cyr = font != "Helvetica"

        def t(uk: str, en: str) -> str:
            return uk if cyr else en

        title = ParagraphStyle("t", fontName=font, fontSize=15, leading=19, spaceAfter=6)
        h2 = ParagraphStyle("h", fontName=font, fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4)
        body = ParagraphStyle("b", fontName=font, fontSize=9, leading=12)
        style = TableStyle([("FONTNAME", (0, 0), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), 8),
                            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#9fb3c8")),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6eef6")),
                            ("ALIGN", (1, 1), (-1, -1), "RIGHT")])

        def esc(text: str) -> str:
            return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        def qlabel(q: Quantity) -> str:
            return label(q) if cyr else q.name

        run, exp, rows = ctx.run, ctx.experiment, _rows(ctx)
        story: list[Any] = [Paragraph(esc(exp.config.title if cyr else "Monte Carlo run report"), title)]
        meta = [
            (t("Запуск", "Run"), run.name),
            (t("Модель", "Model"), f"{exp.config.model_code} {exp.config.model_version}"),
            ("Seed / N / K / P", f"{run.config.root_seed} / {run.n_completed} / {run.config.chunk_size} / "
                                 f"{run.config.workers}"),
            (t("Невдалі траєкторії", "Failed trajectories"), str(run.n_failed)),
            (t("Середовище", "Environment"), f"Python {run.environment.python_version}, "
                                             f"NumPy {run.environment.numpy_version}"),
        ]
        meta_style = TableStyle([("FONTNAME", (0, 0), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), 8),
                                 ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#9fb3c8")),
                                 ("VALIGN", (0, 0), (-1, -1), "TOP")])
        cell = ParagraphStyle("c", fontName=font, fontSize=8, leading=10, wordWrap="CJK")
        story.append(Table([[k, Paragraph(esc(v), cell)] for k, v in meta], colWidths=[40 * mm, 134 * mm],
                           style=meta_style))
        if rows["stats"]:
            story.append(Paragraph(t("Статистики", "Statistics"), h2))
            data = [["", "n", t("Середнє", "Mean"), t("Медіана", "Median"), "σ", "SE"]]
            data += [[qlabel(q), str(s.sample_size), fmt(s.mean), fmt(s.median), fmt(s.std), fmt(s.std_error_mean)]
                     for q, s in sorted(ctx.results.statistics.items())]
            story.append(Table(data, style=style))
        if ctx.results.intervals:
            story.append(Paragraph(t("Інтервали", "Intervals"), h2))
            data = [["", t("Тип", "Kind"), "p", t("Нижня", "Lower"), t("Верхня", "Upper")]]
            data += [[qlabel(q), i.kind, fmt(i.probability), fmt(i.lower), fmt(i.upper)] for q, i in
                     ctx.results.intervals]
            story.append(Table(data, style=style))
        if ctx.results.gum:
            story.append(Paragraph(t("Монте-Карло проти GUM", "Monte Carlo vs GUM"), h2))
            data = [["", "f(x)", "u_GUM", "u_MC", "δ"]]
            data += [[qlabel(g.quantity), fmt(g.y_at_estimate), fmt(g.u_gum), fmt(g.u_mc), fmt(g.rel_deviation, 4)]
                     for g in ctx.results.gum]
            story.append(Table(data, style=style))
        if ctx.results.sensitivity:
            story.append(Paragraph(t("Чутливість", "Sensitivity"), h2))
            data = [["", t("Метод", "Method"), t("Вхід", "Input"), t("Значення", "Value")]]
            data += [[qlabel(q), s.method, s.code, fmt(s.value, 5)] for q, s in ctx.results.sensitivity]
            story.append(Table(data, style=style))
        for q, (_, counts) in sorted(ctx.histograms.items()):
            story.append(Paragraph(qlabel(q), body))
            drawing = Drawing(170 * mm, 45 * mm)
            chart = VerticalBarChart()
            chart.x, chart.y, chart.width, chart.height = 10 * mm, 5 * mm, 155 * mm, 36 * mm
            chart.data = [counts]
            chart.bars[0].fillColor = colors.HexColor("#3e7cb1")
            chart.categoryAxis.visibleLabels = False
            chart.valueAxis.labels.fontName = font
            chart.valueAxis.labels.fontSize = 6
            drawing.add(chart)
            story += [drawing, Spacer(1, 2 * mm)]
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                                bottomMargin=16 * mm, title="mcunc report", author="mcunc", invariant=1)
        doc.build(story)
        return buf.getvalue()

    # ------------------------------------------------------------------ атомарний запис

    def write_atomic(self, path: str, data: bytes, overwrite: bool) -> tuple[str, int]:
        directory, name = os.path.split(path)
        tmp = os.path.join(directory, f".{name}.{uuid.uuid4().hex}.tmp")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(tmp, flags, 0o600)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            if not overwrite and os.path.exists(path):
                raise McuncError(StatusCode.ALREADY_EXISTS, "FILE_EXISTS", "file already exists")
            os.replace(tmp, path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
        return hashlib.sha256(data).hexdigest(), len(data)
