"""Векторні піктограми інтерфейсу (власні контурні SVG 24×24), перефарбовуються під тему."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_PATHS: dict[str, str] = {
    "experiment": '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/>'
                  '<circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
    "run": '<path d="M7 4.5v15l12-7.5z"/>',
    "results": '<path d="M4 20h16"/><rect x="6" y="11" width="3" height="7" rx="1"/>'
               '<rect x="11" y="6" width="3" height="12" rx="1"/><rect x="16" y="13" width="3" height="5" rx="1"/>',
    "sensitivity": '<path d="M12 4v16"/><rect x="12" y="5" width="8" height="3" rx="1"/>'
                   '<rect x="6" y="10.5" width="6" height="3" rx="1"/>'
                   '<rect x="12" y="16" width="4" height="3" rx="1"/>',
    "trajectory": '<path d="M2.5 19.5C5.5 6 13 3.5 19 16.5"/><ellipse cx="19.3" cy="19.2" rx="3" ry="1.2"/>'
                  '<circle cx="11" cy="7.3" r="1.3"/>',
    "history": '<circle cx="12" cy="12" r="8"/><path d="M12 7.5V12l3 2"/>',
    "compare": '<rect x="4" y="5" width="6" height="14" rx="1.5"/><rect x="14" y="5" width="6" height="14" rx="1.5"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4'
           'M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
    "moon": '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
    "settings": '<circle cx="12" cy="12" r="2.8"/><path d="M18.47 10.69 L21.12 10.81 L21.12 13.19 L18.47 13.31 '
                'L17.50 15.65 L19.29 17.61 L17.61 19.29 L15.65 17.50 L13.31 18.47 L13.19 21.12 L10.81 21.12 '
                'L10.69 18.47 L8.35 17.50 L6.39 19.29 L4.71 17.61 L6.50 15.65 L5.53 13.31 L2.88 13.19 L2.88 10.81 '
                'L5.53 10.69 L6.50 8.35 L4.71 6.39 L6.39 4.71 L8.35 6.50 L10.69 5.53 L10.81 2.88 L13.19 2.88 '
                'L13.31 5.53 L15.65 6.50 L17.61 4.71 L19.29 6.39 L17.50 8.35Z"/>',
    "info": '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5.5M12 7.6v.1"/>',
    "export": '<path d="M12 4v11M7.5 8.5 12 4l4.5 4.5"/><path d="M5 14v5h14v-5"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "dice": '<rect x="4" y="4" width="16" height="16" rx="3"/><circle cx="9" cy="9" r=".8"/>'
            '<circle cx="15" cy="15" r=".8"/><circle cx="12" cy="12" r=".8"/>',
    "open": '<path d="M4 7h6l2 2h8v9H4z"/>',
    "save": '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4M8 20v-6h8v6"/>',
    "refresh": '<path d="M19 12a7 7 0 1 1-2.1-5"/><path d="M19 4v4h-4"/>',
    "reproduce": '<path d="M5 12a7 7 0 0 1 12-5l2 2"/><path d="M19 4v5h-5"/><path d="M19 12a7 7 0 0 1-12 5l-2-2"/>'
                 '<path d="M5 20v-5h5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M5 7h14M9 7V5h6v2M7 7l1 13h8l1-13"/>',
    "check": '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
    "warning": '<path d="M12 4 2.8 19.5h18.4z"/><path d="M12 10v4.5M12 17v.1"/>',
    "chevron-down": '<path d="M6 9.5l6 6 6-6"/>',
    "chevron-up": '<path d="M6 14.5l6-6 6 6"/>',
    "preset": '<path d="M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.4 6.7 19.4l1.2-6L3.4 9.3l6-.7z"/>',
}


def svg(name: str, color: str, stroke: float = 1.8) -> bytes:
    fill = color if name in ("run",) else "none"
    body = _PATHS[name]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="{fill}" stroke="{color}" '
            f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{body}</svg>').encode()


def icon(name: str, color: str, size: int = 20) -> QIcon:
    renderer = QSvgRenderer(QByteArray(svg(name, color)))
    result = QIcon()
    for scale in (1, 2):
        pix = QPixmap(size * scale, size * scale)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
        painter.end()
        pix.setDevicePixelRatio(scale)
        result.addPixmap(pix)
    return result


def names() -> list[str]:
    return sorted(_PATHS)
