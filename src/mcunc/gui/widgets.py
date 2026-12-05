"""Базові віджети інтерфейсу: картки, KPI, бейджі статусу, сегментований перемикач, банер."""

from __future__ import annotations

import math
from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpacerItem,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from mcunc.gui.theme import Palette


class Card(QFrame):
    """Картка з заголовком і довільним вмістом."""

    def __init__(self, title: str = "", hint: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(18, 16, 18, 18)
        self.body.setSpacing(10)
        if title:
            head = QLabel(title)
            head.setObjectName("CardTitle")
            self.body.addWidget(head)
        if hint:
            sub = QLabel(hint)
            sub.setObjectName("CardHint")
            sub.setWordWrap(True)
            self.body.addWidget(sub)
        self._tail: QSpacerItem | None = QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        self.body.addItem(self._tail)

    def add(self, item: QWidget | QLayout, stretch: int = 0) -> None:
        """Додає вміст над хвостовим розпірником; елемент з stretch > 0 забирає вільне місце сам."""
        if stretch > 0 and self._tail is not None:
            self.body.removeItem(self._tail)
            self._tail = None
        at = self.body.count() - (1 if self._tail is not None else 0)
        if isinstance(item, QLayout):
            self.body.insertLayout(at, item, stretch)
        else:
            self.body.insertWidget(at, item, stretch)


class KpiCard(QFrame):
    def __init__(self, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(2)
        self.label = QLabel(label)
        self.label.setObjectName("KpiLabel")
        self.value = QLabel("—")
        self.value.setObjectName("KpiValue")
        self.value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.hint = QLabel("")
        self.hint.setObjectName("KpiHint")
        self.hint.setWordWrap(True)
        for w in (self.label, self.value, self.hint):
            lay.addWidget(w)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, value: str, hint: str = "") -> None:
        self.value.setText(value)
        self.hint.setText(hint)


STATUS_LABELS = {
    "RUN_STATUS_QUEUED": "У черзі",
    "RUN_STATUS_RUNNING": "Виконується",
    "RUN_STATUS_SUCCEEDED": "Завершено",
    "RUN_STATUS_FAILED": "Помилка",
    "RUN_STATUS_CANCELLED": "Скасовано",
    "QUEUED": "У черзі",
    "RUNNING": "Виконується",
    "SUCCEEDED": "Завершено",
    "FAILED": "Помилка",
    "CANCELLED": "Скасовано",
}


class Badge(QLabel):
    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setObjectName("Badge")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._palette: Palette | None = None
        self._kind = "neutral"

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._apply()

    def show_status(self, text: str, kind: str = "neutral") -> None:
        self.setText(text)
        self._kind = kind
        self._apply()

    def _apply(self) -> None:
        p = self._palette
        if p is None:
            return
        color = {"success": p.success, "warning": p.warning, "danger": p.danger, "accent": p.accent}.get(
            self._kind, p.text_muted)
        self.setStyleSheet(f"QLabel#Badge {{ color: {color}; border: 1px solid {color}; background: transparent; }}")


def status_kind(status: str) -> str:
    if status.endswith("SUCCEEDED"):
        return "success"
    if status.endswith("FAILED"):
        return "danger"
    if status.endswith("CANCELLED"):
        return "warning"
    if status.endswith("RUNNING") or status.endswith("QUEUED"):
        return "accent"
    return "neutral"


class Segmented(QWidget):
    """Сегментований перемикач (взаємовиключні кнопки)."""

    changed = Signal(int)

    def __init__(self, labels: Sequence[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[QPushButton] = []
        for i, text in enumerate(labels):
            b = QPushButton(text)
            b.setCheckable(True)
            name = "SegmentFirst" if i == 0 else "SegmentLast" if i == len(labels) - 1 else "Segment"
            b.setObjectName(name)
            self.group.addButton(b, i)
            lay.addWidget(b)
            self.buttons.append(b)
        self.buttons[0].setChecked(True)
        self.group.idClicked.connect(self.changed.emit)
        lay.addStretch(1)

    def index(self) -> int:
        return self.group.checkedId()

    def set_index(self, i: int) -> None:
        self.buttons[i].setChecked(True)
        self.changed.emit(i)


class Banner(QFrame):
    """Інформаційний рядок (попередження, помилка, успіх) над вмістом сторінки."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Banner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        lay.addWidget(self.text, 1)
        self.hide()
        self._palette: Palette | None = None

    def set_palette(self, palette: Palette) -> None:
        self._palette = palette

    def show_message(self, text: str, kind: str = "accent") -> None:
        p = self._palette
        if p is not None:
            color = {"success": p.success, "warning": p.warning, "danger": p.danger}.get(kind, p.accent)
            self.setStyleSheet(f"QFrame#Banner {{ border: 1px solid {color}; background: {p.surface}; }}"
                               f"QFrame#Banner QLabel {{ color: {color}; }}")
        self.text.setText(text)
        self.show()


def page_header(title: str, subtitle: str) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 4)
    lay.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("PageTitle")
    s = QLabel(subtitle)
    s.setObjectName("PageSubtitle")
    s.setWordWrap(True)
    lay.addWidget(t)
    lay.addWidget(s)
    return w


def scroll_page(content: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(content)
    return area


def page_container() -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    w.setObjectName("Page")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(28, 22, 28, 22)
    lay.setSpacing(16)
    return w, lay


def spin(minimum: int, maximum: int, value: int, step: int = 1, suffix: str = "") -> QSpinBox:
    s = IntSpin()
    s.setRange(minimum, maximum)
    s.setValue(value)
    s.setSingleStep(step)
    if suffix:
        s.setSuffix(suffix)
    return s


def dspin(minimum: float, maximum: float, value: float, decimals: int = 4, step: float = 0.1,
          suffix: str = "") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setDecimals(decimals)
    s.setRange(minimum, maximum)
    s.setValue(value)
    s.setSingleStep(step)
    if suffix:
        s.setSuffix(suffix)
    return s


def fmt(value: float | None, digits: int = 6) -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "—"
    return f"{value:.{digits}g}".replace("e+0", "e+").replace("e-0", "e-")


class SciSpin(QDoubleSpinBox):
    """Поле для малих додатних величин (rtol, atol, ε) у науковому записі; крок — множення на 10."""

    def __init__(self, minimum: float, maximum: float, value: float) -> None:
        super().__init__()
        self.setDecimals(323)
        self.setRange(minimum, maximum)
        self.setValue(value)

    def textFromValue(self, value: float) -> str:
        return f"{value:.3g}"

    def valueFromText(self, text: str) -> float:
        try:
            return float(text.replace(",", "."))
        except ValueError:
            return self.value()

    def validate(self, text: str, pos: int) -> object:
        from PySide6.QtGui import QValidator

        try:
            v = float(text.replace(",", "."))
        except ValueError:
            return QValidator.State.Intermediate, text, pos
        ok = self.minimum() <= v <= self.maximum()
        return (QValidator.State.Acceptable if ok else QValidator.State.Intermediate), text, pos

    def stepBy(self, steps: int) -> None:
        self.setValue(min(self.maximum(), max(self.minimum(), self.value() * 10.0 ** steps)))


class IntSpin(QSpinBox):
    """Ціле поле з розділенням розрядів пробілом (1 000 000) незалежно від локалі системи."""

    def textFromValue(self, value: int) -> str:
        return f"{value:,}".replace(",", "\u202f")

    def valueFromText(self, text: str) -> int:
        digits = "".join(ch for ch in text.removesuffix(self.suffix()) if ch.isdigit() or ch == "-")
        try:
            return int(digits)
        except ValueError:
            return self.value()

    def validate(self, text: str, pos: int) -> object:
        from PySide6.QtGui import QValidator

        body = text.removesuffix(self.suffix()).replace("\u202f", "").replace(" ", "").replace(",", "")
        if body in ("", "-"):
            return QValidator.State.Intermediate, text, pos
        if not body.lstrip("-").isdigit():
            return QValidator.State.Invalid, text, pos
        ok = self.minimum() <= int(body) <= self.maximum()
        return (QValidator.State.Acceptable if ok else QValidator.State.Intermediate), text, pos
