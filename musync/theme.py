"""The look shared by the overlay and the settings window."""

from __future__ import annotations

import zlib

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .covers import covers

DEFAULT_ACCENT = QColor("#9a7bff")
WINDOW = QColor("#0e1016")
SIDEBAR = QColor("#0a0c11")
CARD_TOP = QColor(24, 28, 40)
CARD_BOTTOM = QColor(11, 13, 21)
SECONDARY = QColor(255, 255, 255, 170)
WARNING = QColor("#ffc46b")


def font(pixels: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    result = QFont()
    result.setFamilies(["Segoe UI Variable Display", "Segoe UI"])
    result.setPixelSize(pixels)
    result.setWeight(weight)
    return result


def accent_from_art(image: QImage) -> QColor:
    """Pick the cover's most vivid colour, brightened enough to read on dark."""
    small = image.scaled(16, 16).convertToFormat(QImage.Format.Format_RGB32)
    colors = [small.pixelColor(x, y) for x in range(16) for y in range(16)]
    best = max(colors, key=lambda c: c.hsvSaturationF() * c.valueF())
    if best.hsvSaturationF() < 0.2:
        return QColor("#d5dbe6")  # greyscale cover
    return QColor.fromHsvF(
        max(0.0, best.hsvHueF()), min(0.75, best.hsvSaturationF()), max(0.9, best.valueF())
    )


def faded(color: QColor, alpha: int) -> QColor:
    result = QColor(color)
    result.setAlpha(alpha)
    return result


def format_time(seconds: float) -> str:
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes}:{secs:02d}"


def paint_card(
    p: QPainter, card: QRectF, accent: QColor, alpha: int = 242, glow: int = 80
) -> None:
    """Dark glass, lit from the left in the cover's colour."""
    p.setPen(Qt.PenStyle.NoPen)
    base = QLinearGradient(card.topLeft(), card.bottomRight())
    base.setColorAt(0, faded(CARD_TOP, alpha))
    base.setColorAt(1, faded(CARD_BOTTOM, alpha))
    p.setBrush(base)
    p.drawRoundedRect(card, 18, 18)
    light = QLinearGradient(card.topLeft(), card.topRight())
    light.setColorAt(0, faded(accent, glow))
    light.setColorAt(0.75, faded(accent, 0))
    p.setBrush(light)
    p.setPen(QPen(QColor(255, 255, 255, 28), 1))
    p.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), 18, 18)


def paint_cover(
    p: QPainter, rect: QRectF, cover: QPixmap | None, accent: QColor, note: bool = True
) -> None:
    """The song's cover, or a coloured tile with a note."""
    radius = min(14.0, rect.width() * 0.16)
    clip = QPainterPath()
    clip.addRoundedRect(rect, radius, radius)
    p.save()
    p.setClipPath(clip, Qt.ClipOperation.IntersectClip)
    if cover:
        side = min(cover.width(), cover.height())
        source = QRectF((cover.width() - side) / 2, (cover.height() - side) / 2, side, side)
        p.drawPixmap(rect, cover, source)
    else:
        fill = QLinearGradient(rect.topLeft(), rect.bottomRight())
        fill.setColorAt(0, accent)
        fill.setColorAt(1, accent.darker(260))
        p.fillRect(rect, fill)
        if note:
            p.setFont(font(round(rect.width() * 0.45), QFont.Weight.Bold))
            p.setPen(QColor(255, 255, 255, 220))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "♪")
    p.restore()


def paint_progress(
    p: QPainter, left: float, top: float, width: float, position: float, length: float,
    accent: QColor,
) -> None:  # fmt: skip
    bar = QRectF(left, top, width, 4)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 45))
    p.drawRoundedRect(bar, 2, 2)
    bar.setWidth(max(4.0, width * min(1.0, position / length)))
    p.setBrush(accent)
    p.drawRoundedRect(bar, 2, 2)
    times = QRectF(left, top + 6, width, 16)
    p.setFont(font(11))
    p.setPen(QColor(255, 255, 255, 130))
    p.drawText(times, Qt.AlignmentFlag.AlignLeft, format_time(position))
    p.drawText(times, Qt.AlignmentFlag.AlignRight, format_time(length))


def tile_color(text: str) -> QColor:
    """A steady colour for a song or person without a picture."""
    return QColor.fromHsvF((zlib.crc32(text.casefold().encode()) % 360) / 360, 0.55, 0.85)


# Widgets. Their window provides the current `accent`.


def accent_of(widget: QWidget) -> QColor:
    return getattr(widget.window(), "accent", DEFAULT_ACCENT)


def ink_on(color: QColor) -> str:
    """Text colour that stays readable on `color`."""
    light = 0.299 * color.redF() + 0.587 * color.greenF() + 0.114 * color.blueF()
    return "#0b0d15" if light > 0.5 else "#ffffff"


def set_property(widget: QWidget, name: str, value) -> None:
    """Change a property the stylesheet looks at."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class Card(QFrame):
    def __init__(self) -> None:
        super().__init__(objectName="card")


class Hero(QFrame):
    """A card in the overlay's own look."""

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_card(p, QRectF(self.rect()), accent_of(self), alpha=255, glow=70)


class OneLine(QLabel):
    """Plain text cut off with "..." instead of stretching the window."""

    def __init__(self, text: str = "", **options) -> None:
        super().__init__(textFormat=Qt.TextFormat.PlainText, **options)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.set_text(text)

    def set_text(self, text: str) -> None:
        if text != self._full:
            self._full = text
            self.setAccessibleName(text)
            self._cut()

    def _cut(self) -> None:
        width = self.contentsRect().width()
        mode = Qt.TextElideMode.ElideRight
        self.setText(self.fontMetrics().elidedText(self._full, mode, width))
        self.setToolTip(self._full if self.text() != self._full else "")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._cut()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._cut()


class Tile(QWidget):
    """Small square picture: a cover or a note for songs, an initial for people."""

    def __init__(self, text: str, size: int, initial: bool = False, cover: str = "") -> None:
        super().__init__()
        self._cover = cover
        if cover:
            covers().loaded.connect(self._on_loaded)
            covers().load(cover)
        self._color = tile_color(text)
        self._initial = text.strip()[:1].upper() if initial else ""
        self.setFixedSize(size, size)

    def _on_loaded(self, address: str) -> None:
        if address == self._cover:
            self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        rect = QRectF(self.rect())
        cover = covers().get(self._cover) if self._cover else None
        paint_cover(p, rect, cover, self._color, note=not self._initial)
        if self._initial:
            p.setFont(font(round(self.width() * 0.45), QFont.Weight.DemiBold))
            p.setPen(QColor("white"))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._initial)


class Dropdown(QComboBox):
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(SECONDARY, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        x, y = self.width() - 18.0, self.height() / 2
        p.drawLine(QPointF(x - 4, y - 2), QPointF(x, y + 2))
        p.drawLine(QPointF(x, y + 2), QPointF(x + 4, y - 2))

    def wheelEvent(self, event) -> None:
        event.ignore()  # scroll the page, don't change the setting


class Slider(QSlider):
    def wheelEvent(self, event) -> None:
        event.ignore()


class Switch(QCheckBox):
    def __init__(self, name: str, checked: bool) -> None:
        super().__init__(checked=checked)
        self.setAccessibleName(name)
        self.setFixedSize(42, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent, on = accent_of(self), self.isChecked()
        track = QRectF(2, 3, 38, 20)
        p.setPen(QPen(QColor("white"), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(accent if on else QColor(255, 255, 255, 45))
        p.drawRoundedRect(track, 10, 10)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ink_on(accent)) if on else QColor("white"))
        p.drawEllipse(QPointF(track.right() - 10 if on else track.left() + 10, 13), 7, 7)


class SettingRow(QWidget):
    """A setting's name and explanation, with its control on the right."""

    def __init__(self, title: str, detail: str, control: QWidget) -> None:
        super().__init__()
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 4, 0, 4)
        line.setSpacing(24)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(QLabel(title, objectName="setting"))
        texts.addWidget(QLabel(detail, objectName="small", wordWrap=True))
        line.addLayout(texts, 1)
        line.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        control.setAccessibleName(title)


def divider() -> QFrame:
    line = QFrame(objectName="divider")
    line.setFixedHeight(1)
    return line


def stylesheet(accent: QColor) -> str:
    a, bright = accent.name(), accent.lighter(112).name()
    tint = f"{accent.red()}, {accent.green()}, {accent.blue()}"
    return f"""
QWidget {{
    background: transparent; color: #f1f3f7; font-size: 13px;
    font-family: "Segoe UI Variable Text", "Segoe UI";
}}
QWidget#sidebar {{ background: #0a0c11; border-right: 1px solid rgba(255, 255, 255, 14); }}
QLabel#brand {{ font-size: 14px; font-weight: 700; }}
QLabel#title {{ font-size: 26px; font-weight: 700; }}
QLabel#subtitle {{ font-size: 13px; color: rgba(255, 255, 255, 150); }}
QLabel#heading {{ font-size: 15px; font-weight: 600; }}
QLabel#setting {{ font-size: 13px; font-weight: 600; }}
QLabel#section {{ font-size: 11px; font-weight: 700; color: rgba(255, 255, 255, 140); }}
QLabel#label {{ font-size: 11px; font-weight: 700; color: {a}; }}
QLabel#muted {{ color: rgba(255, 255, 255, 165); }}
QLabel#small {{ font-size: 12px; color: rgba(255, 255, 255, 145); }}
QLabel#warning {{ font-size: 12px; color: {WARNING.name()}; }}
QLabel#song {{ font-size: 13px; font-weight: 600; }}
QLabel#nowTitle {{ font-size: 17px; font-weight: 700; }}
QLabel#heroTitle {{ font-size: 28px; font-weight: 700; }}
QLabel#heroArtist {{ font-size: 15px; color: rgba(255, 255, 255, 180); }}
QLabel#code {{ font-family: "Cascadia Mono", "Consolas"; font-size: 21px; font-weight: 600; }}
QLabel#step {{
    background: rgba(255, 255, 255, 20); border-radius: 11px; font-size: 11px; font-weight: 700;
}}
QLabel#pill {{
    border-radius: 10px; padding: 3px 10px; font-size: 11px; font-weight: 700;
    background: rgba(255, 255, 255, 18); color: rgba(255, 255, 255, 175);
}}
QLabel#pill[kind="good"] {{ background: rgba(52, 199, 123, 40); color: #6fe0a5; }}
QLabel#pill[kind="warn"] {{ background: rgba(255, 196, 107, 36); color: {WARNING.name()}; }}
QLabel#pill[kind="accent"] {{ background: rgba({tint}, 50); color: #ffffff; }}
QFrame#divider {{ background: rgba(255, 255, 255, 14); }}
QFrame#card {{
    background: #13161e; border: 1px solid rgba(255, 255, 255, 14); border-radius: 14px;
}}

QPushButton {{
    background: rgba(255, 255, 255, 18); border: 1px solid rgba(255, 255, 255, 18);
    border-radius: 8px; padding: 8px 14px; font-weight: 600;
}}
QPushButton:hover {{ background: rgba(255, 255, 255, 32); }}
QPushButton:pressed {{ background: rgba(255, 255, 255, 12); }}
QPushButton:focus {{ border-color: {a}; }}
QPushButton:disabled {{ color: rgba(255, 255, 255, 90); }}
QPushButton#primary {{ background: {a}; color: {ink_on(accent)}; border: 1px solid {a}; }}
QPushButton#primary:hover {{ background: {bright}; }}
QPushButton#primary:focus {{ border-color: #ffffff; }}
QPushButton#primary:disabled {{ background: rgba({tint}, 90); }}
QPushButton#quiet {{ background: transparent; border-color: transparent; padding: 7px; }}
QPushButton#quiet:hover {{ background: rgba(255, 255, 255, 26); }}
QPushButton#quiet:focus {{ border-color: {a}; }}
QPushButton#danger:hover {{ background: rgba(255, 95, 95, 70); }}
QPushButton#tab {{ background: transparent; border-color: transparent; }}
QPushButton#tab:hover {{ background: rgba(255, 255, 255, 14); }}
QPushButton#tab:checked {{ background: rgba({tint}, 50); }}
QPushButton#tab:focus {{ border-color: {a}; }}
QPushButton#link {{
    background: transparent; border: none; padding: 2px 0; font-size: 12px; font-weight: 400;
    color: rgba(255, 255, 255, 145);
}}
QPushButton#link:hover, QPushButton#link:focus {{ color: #ffffff; text-decoration: underline; }}

QComboBox, QLineEdit {{
    background: #0c0e14; border: 1px solid rgba(255, 255, 255, 26); border-radius: 8px;
    padding: 8px 11px; selection-background-color: {a}; selection-color: {ink_on(accent)};
}}
QTextBrowser {{
    background: #0c0e14; border: 1px solid rgba(255, 255, 255, 26); border-radius: 10px;
    padding: 10px 6px 10px 14px; font-size: 10pt;  /* in points, or paragraphs get no space */
    selection-background-color: {a}; selection-color: {ink_on(accent)};
}}
QTextBrowser[kind="code"] {{ font-family: "Cascadia Mono", "Consolas"; font-size: 12px; }}
QComboBox:hover, QLineEdit:hover {{ border-color: rgba(255, 255, 255, 55); }}
QComboBox:focus, QLineEdit:focus {{ border-color: {a}; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox::down-arrow {{ image: none; }}
QComboBox QAbstractItemView {{
    background: #171b25; border: 1px solid #323848; padding: 4px; outline: none;
    selection-background-color: {a}; selection-color: {ink_on(accent)};
}}
QSlider {{ min-height: 22px; }}
QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: rgba(255, 255, 255, 40); }}
QSlider::sub-page:horizontal {{ height: 4px; border-radius: 2px; background: {a}; }}
QSlider::handle:horizontal {{
    width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; background: #ffffff;
}}
QSlider::handle:horizontal:focus {{ background: {bright}; }}

QFrame#row {{ background: transparent; border-radius: 9px; }}
QFrame#row:hover {{ background: rgba(255, 255, 255, 14); }}
QToolTip {{ background: #171b25; color: #f1f3f7; border: 1px solid #323848; padding: 4px; }}
QScrollBar:vertical {{ width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{
    background: rgba(255, 255, 255, 40); border-radius: 3px; min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{ background: rgba(255, 255, 255, 75); }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
"""
