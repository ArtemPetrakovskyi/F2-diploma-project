"""Генерує піктограму застосунку packaging/mcunc.ico з векторної піктограми «trajectory» GUI.

    QT_QPA_PLATFORM=offscreen python tools/make_icon.py
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QBuffer, QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath
from PySide6.QtSvg import QSvgRenderer

from mcunc.gui.icons import svg

ROOT = Path(__file__).resolve().parents[1]


def render(size: int = 256) -> Image.Image:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), size * 0.22, size * 0.22)
    p.fillPath(path, QColor("#2f6fed"))
    QSvgRenderer(QByteArray(svg("trajectory", "#ffffff", 2.0))).render(
        p, QRectF(size * 0.14, size * 0.12, size * 0.72, size * 0.72))
    p.end()
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return Image.open(io.BytesIO(bytes(buf.data().data())))


def main() -> None:
    _app = QGuiApplication([])
    target = ROOT / "packaging" / "mcunc.ico"
    render().save(target, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    render().save(ROOT / "packaging" / "mcunc.png")
    print(target)


if __name__ == "__main__":
    main()
