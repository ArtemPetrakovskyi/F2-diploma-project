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

from mcunc.application.ports import ReportContext, RunResults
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
        w.writerow(["section", "key", "quantity", "param", "value", "lower", "upper"])
        for cells in (*_csv_meta(ctx), *_csv_statistics(ctx.results), *_csv_analysis(ctx.results)):
            w.writerow([self._safe(c) for c in cells])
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
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate

        ps = _PdfStyle(self._pdf_font())
        story = [*_pdf_meta(ctx, ps), *_pdf_tables(ctx, ps), *_pdf_histograms(ctx, ps)]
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


# ---------------------------------------------------------------------------------------------- CSV-розділи

def _opt(value: float | None) -> Any:
    return value if value is not None else ""


def _csv_meta(ctx: ReportContext) -> list[tuple[Any, ...]]:
    run, exp = ctx.run, ctx.experiment
    return [("meta", key, "", "", value, "", "") for key, value in (
        ("experiment", exp.name), ("title", exp.config.title), ("model", exp.config.model_code),
        ("model_version", exp.config.model_version), ("run", run.name), ("root_seed", str(run.config.root_seed)),
        ("n_completed", run.n_completed), ("n_failed", run.n_failed), ("chunk_size", run.config.chunk_size))]


def _csv_statistics(res: RunResults) -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    for q, s in sorted(res.statistics.items()):
        rows += [("statistic", key, q.name, "", value, "", "") for key, value in (
            ("sample_size", s.sample_size), ("mean", s.mean), ("median", s.median), ("variance", s.variance),
            ("std", s.std), ("skewness", s.skewness), ("kurtosis", s.kurtosis), ("std_error_mean", s.std_error_mean))]
        rows += [("statistic", "quantile", q.name, p, v, "", "") for p, v in s.quantiles]
    return rows


def _csv_analysis(res: RunResults) -> list[tuple[Any, ...]]:
    return [
        *[("interval", i.kind, q.name, i.probability, "", i.lower, i.upper) for q, i in res.intervals],
        *[("normality", t.test, q.name, t.sample_size, t.p_value, t.statistic, "") for q, t in res.normality],
        *[("ellipse", "semi_axes", "IMPACT", e.probability, e.angle_rad, e.semi_minor, e.semi_major)
          for e in res.ellipses],
        *[("sensitivity", s.method, q.name, s.code, s.value, _opt(s.ci_lower), _opt(s.ci_upper))
          for q, s in res.sensitivity],
        *[("gum", "u_gum/u_mc", g.quantity.name, g.y_at_estimate, _opt(g.rel_deviation), g.u_gum, g.u_mc)
          for g in res.gum],
    ]


# ---------------------------------------------------------------------------------------------- PDF-розділи

class _PdfStyle:
    """Шрифт і стилі звіту; без шрифту з кирилицею підписи англійською (Helvetica)."""

    def __init__(self, font: str) -> None:
        from reportlab.lib import colors
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import TableStyle

        self.font = font
        self.cyr = font != "Helvetica"
        self.title = ParagraphStyle("t", fontName=font, fontSize=15, leading=19, spaceAfter=6)
        self.h2 = ParagraphStyle("h", fontName=font, fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4)
        self.body = ParagraphStyle("b", fontName=font, fontSize=9, leading=12)
        self.cell = ParagraphStyle("c", fontName=font, fontSize=8, leading=10, wordWrap="CJK")
        grid = [("FONTNAME", (0, 0), (-1, -1), font), ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#9fb3c8"))]
        self.table = TableStyle([*grid, ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6eef6")),
                                 ("ALIGN", (1, 1), (-1, -1), "RIGHT")])
        self.meta = TableStyle([*grid, ("VALIGN", (0, 0), (-1, -1), "TOP")])

    def t(self, uk: str, en: str) -> str:
        return uk if self.cyr else en

    def q(self, q: Quantity) -> str:
        return label(q) if self.cyr else q.name

    @staticmethod
    def esc(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _pdf_meta(ctx: ReportContext, ps: _PdfStyle) -> list[Any]:
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Table

    run, exp = ctx.run, ctx.experiment
    meta = [
        (ps.t("Запуск", "Run"), run.name),
        (ps.t("Модель", "Model"), f"{exp.config.model_code} {exp.config.model_version}"),
        ("Seed / N / K / P", f"{run.config.root_seed} / {run.n_completed} / {run.config.chunk_size} / "
                             f"{run.config.workers}"),
        (ps.t("Невдалі траєкторії", "Failed trajectories"), str(run.n_failed)),
        (ps.t("Середовище", "Environment"), f"Python {run.environment.python_version}, "
                                            f"NumPy {run.environment.numpy_version}"),
    ]
    return [Paragraph(ps.esc(exp.config.title if ps.cyr else "Monte Carlo run report"), ps.title),
            Table([[k, Paragraph(ps.esc(v), ps.cell)] for k, v in meta], colWidths=[40 * mm, 134 * mm],
                  style=ps.meta)]


def _pdf_tables(ctx: ReportContext, ps: _PdfStyle) -> list[Any]:
    from reportlab.platypus import Paragraph, Table

    res, q = ctx.results, ps.q
    sections = [
        (ps.t("Статистики", "Statistics"), ["", "n", ps.t("Середнє", "Mean"), ps.t("Медіана", "Median"), "σ", "SE"],
         [[q(k), str(s.sample_size), fmt(s.mean), fmt(s.median), fmt(s.std), fmt(s.std_error_mean)]
          for k, s in sorted(res.statistics.items())]),
        (ps.t("Інтервали", "Intervals"),
         ["", ps.t("Тип", "Kind"), "p", ps.t("Нижня", "Lower"), ps.t("Верхня", "Upper")],
         [[q(k), i.kind, fmt(i.probability), fmt(i.lower), fmt(i.upper)] for k, i in res.intervals]),
        (ps.t("Монте-Карло проти GUM", "Monte Carlo vs GUM"), ["", "f(x)", "u_GUM", "u_MC", "δ"],
         [[q(g.quantity), fmt(g.y_at_estimate), fmt(g.u_gum), fmt(g.u_mc), fmt(g.rel_deviation, 4)]
          for g in res.gum]),
        (ps.t("Чутливість", "Sensitivity"), ["", ps.t("Метод", "Method"), ps.t("Вхід", "Input"),
                                             ps.t("Значення", "Value")],
         [[q(k), s.method, s.code, fmt(s.value, 5)] for k, s in res.sensitivity]),
    ]
    story: list[Any] = []
    for heading, header, rows in sections:
        if rows:
            story += [Paragraph(heading, ps.h2), Table([header, *rows], style=ps.table)]
    return story


def _pdf_histograms(ctx: ReportContext, ps: _PdfStyle) -> list[Any]:
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, Spacer

    story: list[Any] = []
    for q, (_, counts) in sorted(ctx.histograms.items()):
        drawing = Drawing(170 * mm, 45 * mm)
        chart = VerticalBarChart()
        chart.x, chart.y, chart.width, chart.height = 10 * mm, 5 * mm, 155 * mm, 36 * mm
        chart.data = [counts]
        chart.bars[0].fillColor = colors.HexColor("#3e7cb1")
        chart.categoryAxis.visibleLabels = False
        chart.valueAxis.labels.fontName = ps.font
        chart.valueAxis.labels.fontSize = 6
        drawing.add(chart)
        story += [Paragraph(ps.q(q), ps.body), drawing, Spacer(1, 2 * mm)]
    return story
