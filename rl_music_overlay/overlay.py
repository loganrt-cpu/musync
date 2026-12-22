"""The now-playing card drawn over the game."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QPropertyAnimation, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QImage,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtWidgets import QWidget

from . import theme, win32
from .config import Config
from .media import Track
from .party.engine import PartyView
from .theme import DEFAULT_ACCENT, accent_from_art

CARD_W, CARD_H = 380, 104
SHADOW = 14  # transparent border that holds the soft shadow
SCREEN_MARGIN = 28
FEEDBACK_MS = 900


def draw_icon(p: QPainter, action: str, center: QPointF, size: float, color: QColor) -> None:
    """Draw a "next", "previous", "play", "pause" or "clear" symbol."""
    p.save()
    p.translate(center)
    if action == "previous":
        p.scale(-1, 1)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    h = size / 2

    def triangle(x: float, width: float) -> None:
        p.drawPolygon(QPolygonF([QPointF(x, -h), QPointF(x, h), QPointF(x + width, 0)]))

    if action == "pause":
        for x in (-h * 0.75, h * 0.2):
            p.drawRoundedRect(QRectF(x, -h, h * 0.55, size), 1.5, 1.5)
    elif action == "clear":
        p.setPen(QPen(color, size * 0.16, cap=Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(-h * 0.7, -h * 0.7), QPointF(h * 0.7, h * 0.7))
        p.drawLine(QPointF(-h * 0.7, h * 0.7), QPointF(h * 0.7, -h * 0.7))
    elif action == "play":
        triangle(-h * 0.7, size * 0.85)
    else:
        triangle(-h, h * 0.9)
        triangle(-h * 0.1, h * 0.9)
        p.drawRoundedRect(QRectF(h * 0.8, -h, h * 0.28, size), 1, 1)
    p.restore()


class Overlay(QWidget):
    def __init__(self, config: Config) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool  # no taskbar button
            | Qt.WindowType.WindowTransparentForInput  # clicks go to the game
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.config = config
        self.track: Track | None = None
        self._cover: QPixmap | None = None
        self._cover_bytes: bytes | None = None
        self._accent = DEFAULT_ACCENT
        self._feedback: str | None = None
        self._notice = ""  # shown with the feedback symbol
        self._party_size = 0
        self._party_problem = ""
        self._game: int | None = None
        self._previewing = False
        self._shown = False

        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(180)
        self._fade.finished.connect(self._fade_done)
        self._popup_timer = QTimer(self, singleShot=True, timeout=self._refresh)
        self._preview_timer = QTimer(self, singleShot=True, timeout=self._end_preview)
        self._feedback_timer = QTimer(self, singleShot=True, timeout=self._end_feedback)
        self._tick = QTimer(self, interval=250, timeout=self._on_tick)
        self._tick.start()

        self.setWindowOpacity(0)
        self.apply_config()

    @property
    def accent(self) -> QColor:
        return self._accent

    @property
    def cover(self) -> QPixmap | None:
        return self._cover

    # Inputs

    def apply_config(self) -> None:
        scale = self.config.scale / 100
        self.setFixedSize(
            round((CARD_W + 2 * SHADOW) * scale), round((CARD_H + 2 * SHADOW) * scale)
        )
        self._place()
        self._refresh(animate_opacity=True)
        self.update()

    def set_track(self, track: Track | None) -> None:
        old_key = self.track.key if self.track else None
        self.track = track
        art = track.art if track else None
        if art != self._cover_bytes:
            self._cover_bytes = art
            image = QImage.fromData(art) if art else QImage()
            self._cover = None if image.isNull() else QPixmap.fromImage(image)
            self._accent = DEFAULT_ACCENT if image.isNull() else accent_from_art(image)
        if track and track.key != old_key:
            self._popup()
        self.update()

    def set_party(self, view: PartyView) -> None:
        self._party_size = len(view.members) if view.code else 0
        problem = "" if view.status.ok or not view.code else view.status.text
        if problem != self._party_problem:
            self._party_problem = problem
            if problem:
                self._popup()
        self.update()

    def show_feedback(self, action: str, notice: str = "") -> None:
        """Flash the symbol of the button that was just pressed."""
        self._notice = notice
        if action == "play_pause":
            action = "pause" if self.track and self.track.playing else "play"
        self._feedback = action
        self._feedback_timer.start(FEEDBACK_MS)
        self._popup()
        self.update()

    def preview(self) -> None:
        """Show the card for a few seconds even when the game isn't focused."""
        self._previewing = True
        self._preview_timer.start(4000)
        self._refresh()

    # Visibility

    def _popup(self) -> None:
        self._popup_timer.start(self.config.popup_seconds * 1000)
        self._refresh()

    def _end_preview(self) -> None:
        self._previewing = False
        self._refresh()

    def _end_feedback(self) -> None:
        self._feedback = None
        self._notice = ""
        self.update()

    def _wanted(self) -> bool:
        if self._previewing:
            return True
        if self.config.only_in_game and not self._game:
            return False
        if self.track is None and self._feedback is None and not self._party_problem:
            return False
        return self.config.mode == "always" or self._popup_timer.isActive()

    def _refresh(self, animate_opacity: bool = False) -> None:
        wanted = self._wanted()
        if wanted == self._shown and not (animate_opacity and wanted):
            return
        self._shown = wanted
        if wanted:
            self._place()
            self.show()
            win32.keep_on_top(int(self.winId()))
        self._fade.stop()
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(self.config.opacity / 100 if wanted else 0.0)
        self._fade.start()

    def _fade_done(self) -> None:
        if not self._shown:
            self.hide()

    def _on_tick(self) -> None:
        game = win32.focused_window(self.config.game_window_title)
        if game != self._game:
            self._game = game
            self._place()
            if self._shown:
                win32.keep_on_top(int(self.winId()))
        self._refresh()
        if self._shown:
            self.update()  # progress bar

    def _place(self) -> None:
        """Move to the chosen corner of the monitor the game is on."""
        screen = QGuiApplication.primaryScreen()
        if self._game:
            origin = win32.monitor_origin(self._game)
            for candidate in QGuiApplication.screens():
                corner = candidate.geometry().topLeft()
                if (corner.x(), corner.y()) == origin:
                    screen = candidate
        if screen is None:
            return
        area = screen.geometry()
        inset = SCREEN_MARGIN - round(SHADOW * self.config.scale / 100)
        vertical, horizontal = self.config.position.split("_")
        x = {
            "left": area.left() + inset,
            "center": area.left() + (area.width() - self.width()) // 2,
            "right": area.left() + area.width() - self.width() - inset,
        }[horizontal]
        y = (
            area.top() + inset
            if vertical == "top"
            else area.top() + area.height() - self.height() - inset
        )
        self.move(x, y)

    # Drawing

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        p.scale(self.config.scale / 100, self.config.scale / 100)
        self.draw(p)
        p.end()

    def draw(self, p: QPainter) -> None:
        """Paint the card at 100 %. The app's preview uses this too."""
        p.translate(SHADOW, SHADOW)
        card = QRectF(0, 0, CARD_W, CARD_H)
        self._paint_card(p, card)
        art = QRectF(14, 14, 76, 76)
        self._paint_art(p, art)
        self._paint_text(p, art.right() + 16, CARD_W - 18)

    def _paint_card(self, p: QPainter, card: QRectF) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(SHADOW, 0, -2):
            p.setBrush(QColor(0, 0, 0, 9))
            p.drawRoundedRect(card.adjusted(-i, -i + 3, i, i), 18 + i, 18 + i)

        theme.paint_card(p, card, self._accent)

    def _paint_art(self, p: QPainter, rect: QRectF) -> None:
        paused = self.track is not None and not self.track.playing
        icon = self._feedback or ("pause" if paused else None)
        theme.paint_cover(p, rect, self._cover, self._accent, note=not icon)
        if icon:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 140))
            p.drawRoundedRect(rect, 12, 12)
            draw_icon(p, icon, rect.center(), 28, QColor("white"))

    def _paint_text(self, p: QPainter, left: float, right: float) -> None:
        track = self.track
        title = track.title if track else "Nothing playing"
        artist = track.artist if track else "Start a song in any player"
        width = right - left

        def line(
            text: str, top: float, height: float, font: QFont, color: QColor, width: float = width
        ) -> None:
            p.setFont(font)
            p.setPen(color)
            text = QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, width)
            p.drawText(QRectF(left, top, width, height), Qt.AlignmentFlag.AlignVCenter, text)

        has_bar = bool(track and track.duration)
        top = 14 if has_bar else 26
        line(title, top, 26, theme.font(17, QFont.Weight.DemiBold), QColor("white"))
        badge = self._paint_party_badge(p, right, top + 27) if self._party_size else 0
        second, color = artist, theme.SECONDARY
        if self._party_problem:
            second, color = self._party_problem, theme.WARNING
        if self._notice:
            second, color = self._notice, QColor(255, 255, 255, 220)
        line(second, top + 26, 20, theme.font(13), color, width - badge)
        if not has_bar:
            return

        theme.paint_progress(
            p, left, 70, width, track.position_now(), track.duration, self._accent
        )

    def _paint_party_badge(self, p: QPainter, right: float, top: float) -> float:
        """Draw "PARTY 3" and return the width it takes up."""
        font = theme.font(10, QFont.Weight.Bold)
        text = f"PARTY {self._party_size}"
        width = QFontMetricsF(font).horizontalAdvance(text) + 14
        pill = QRectF(right - width, top, width, 18)
        fill = QColor(self._accent)
        fill.setAlpha(60)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(pill, 9, 9)
        p.setFont(font)
        p.setPen(QColor(255, 255, 255, 220))
        p.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)
        return width + 8
