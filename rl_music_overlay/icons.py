"""The app's icons, drawn from vector paths so they're sharp at any size."""

from __future__ import annotations

from functools import lru_cache

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QIcon, QLinearGradient, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer

# 24 x 24, drawn as 1.8 px lines.
_LINES = {
    "home": '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
    "party": '<circle cx="9" cy="8" r="3.6"/><path d="M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6"/>'
    '<path d="M16 4.7a3.6 3.6 0 0 1 0 6.6M18.2 14.6c2 .9 3.3 2.8 3.3 5.4"/>',
    "controls": '<path d="M7 6.5h10a5 5 0 0 1 5 5.4l-.4 3.8a2.6 2.6 0 0 1-4.8 1.1L15.6 15H8.4'
    'l-1.2 1.8a2.6 2.6 0 0 1-4.8-1.1L2 11.9a5 5 0 0 1 5-5.4z"/>'
    '<path d="M8 9.3v3M6.5 10.8h3M15 10.8h.01M17.8 10.8h.01"/>',
    "overlay": '<rect x="2.5" y="4" width="19" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>'
    '<path d="M13 8h5M15 11h3"/>',
    "connections": '<path d="M9 2.5V7M15 2.5V7M6 7h12v4a6 6 0 0 1-12 0zM12 17v4.5"/>',
    "search": '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
    "copy": '<rect x="8.5" y="8.5" width="12" height="12" rx="2"/>'
    '<path d="M15.5 8.5v-3a2 2 0 0 0-2-2h-8a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h3"/>',
    "check": '<path d="m4.5 12.5 5 5 10-11"/>',
    "close": '<path d="m6 6 12 12M18 6 6 18"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "leave": '<path d="M9.5 3.5h-5a1 1 0 0 0-1 1v15a1 1 0 0 0 1 1h5M15 8l4.5 4-4.5 4M19 12H9.5"/>',
    "music": '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>',
    "eye": '<path d="M2 12s3.5-6.5 10-6.5S22 12 22 12s-3.5 6.5-10 6.5S2 12 2 12z"/>'
    '<circle cx="12" cy="12" r="2.8"/>',
}


@lru_cache(maxsize=256)
def _pixmap(name: str, color: str, size: int, ratio: float) -> QPixmap:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{_LINES[name]}</svg>"
    )
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(p)
    p.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def pixmap(name: str, color: QColor | str = "#ffffff", size: int = 18) -> QPixmap:
    screen = QGuiApplication.primaryScreen()
    ratio = max(2.0, screen.devicePixelRatio() if screen else 1.0)
    return _pixmap(name, QColor(color).name(), size, ratio)


def icon(name: str, color: QColor | str = "#ffffff", size: int = 18) -> QIcon:
    return QIcon(pixmap(name, color, size))


def app_pixmap(size: int) -> QPixmap:
    """The app's logo: an equalizer on a blue tile."""
    result = QPixmap(size, size)
    result.fill(Qt.GlobalColor.transparent)
    p = QPainter(result)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 64, size / 64)
    p.setPen(Qt.PenStyle.NoPen)
    fill = QLinearGradient(0, 0, 64, 64)
    fill.setColorAt(0, QColor("#4db2ff"))
    fill.setColorAt(1, QColor("#1456d8"))
    p.setBrush(fill)
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 16, 16)
    p.setBrush(QColor("white"))
    for x, height in ((14, 16), (24, 32), (34, 22), (44, 12)):
        p.drawRoundedRect(QRectF(x, 32 - height / 2, 6, height), 3, 3)
    p.end()
    return result


def app_icon() -> QIcon:
    result = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        result.addPixmap(app_pixmap(size))
    return result
