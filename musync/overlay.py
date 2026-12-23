"""The now-playing card drawn over the game."""

from __future__ import annotations

from PyQt6.QtCore import QPoint, QPointF, QPropertyAnimation, QRect, QRectF, Qt, QTimer, pyqtSignal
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
from .games import game_name
from .media import Track
from .party.engine import PartyView
from .placement import to_fraction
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
    moved = pyqtSignal(float, float)  # dragged to here, as fractions (placement.py)
    game_seen = pyqtSignal(str)  # its name
    moving_ended = pyqtSignal()  # a game came to the front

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
        self._game_name = ""
        self._editing = ""  # the game whose position is being changed in the app
        self._moving = False
        self._grab: QPoint | None = None  # where on the card it's being held
        self._shown = False

        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(180)
        self._fade.finished.connect(self._fade_done)
        self._popup_timer = QTimer(self, singleShot=True, timeout=self._refresh)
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

    def set_editing(self, game: str) -> None:
        self._editing = game
        self._place()

    def set_moving(self, on: bool) -> None:
        """Keep the card on screen, and let the mouse drag it instead of the game."""
        if on == self._moving:
            return
        self._moving, self._grab = on, None
        self.setWindowFlag(Qt.WindowType.WindowTransparentForInput, not on)  # hides it
        self._shown = False
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self._refresh()
        self.update()

    def mousePressEvent(self, event) -> None:
        if self._moving and event.button() == Qt.MouseButton.LeftButton:
            self._grab = event.position().toPoint()

    def mouseMoveEvent(self, event) -> None:
        if self._grab is None:
            return
        room = self._room()
        corner = event.globalPosition().toPoint() - self._grab - room.topLeft()
        self.moved.emit(
            to_fraction(corner.x(), room.width()), to_fraction(corner.y(), room.height())
        )

    def mouseReleaseEvent(self, _event) -> None:
        self._grab = None

    # Visibility

    def _popup(self) -> None:
        self._popup_timer.start(self.config.popup_seconds * 1000)
        self._refresh()

    def _end_feedback(self) -> None:
        self._feedback = None
        self._notice = ""
        self.update()

    def _wanted(self) -> bool:
        if self._moving:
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
        game = win32.game_in_front(self.config.game_window_title)
        if game and self._moving:
            self.moving_ended.emit()  # don't catch clicks meant for the game
        # Titles can change while a game loads.
        name = game_name(win32.window_title(game)) if game else ""
        if (game, name) != (self._game, self._game_name):
            self._game, self._game_name = game, name
            if name:
                self.game_seen.emit(name)
            self._place()
            if self._shown:
                win32.keep_on_top(int(self.winId()))
        self._refresh()
        if self._shown:
            self.update()  # progress bar

    def _room(self) -> QRect:
        """Where the card's top-left corner may be, on the monitor the game is on."""
        screen = QGuiApplication.primaryScreen()
        if self._game:
            origin = win32.monitor_origin(self._game)
            for candidate in QGuiApplication.screens():
                corner = candidate.geometry().topLeft()
                if (corner.x(), corner.y()) == origin:
                    screen = candidate
        if screen is None:
            return QRect()
        area = screen.geometry()
        inset = SCREEN_MARGIN - round(SHADOW * self.config.scale / 100)
        return QRect(
            area.left() + inset,
            area.top() + inset,
            area.width() - self.width() - 2 * inset,
            area.height() - self.height() - 2 * inset,
        )

    def _place(self) -> None:
        room = self._room()
        x, y = self.config.position(self._editing if self._moving else self._game_name)
        self.move(
            room.left() + round(room.width() * x), room.top() + round(room.height() * y)
        )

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
        if self._moving:
            p.setPen(QPen(self._accent, 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(1, 1, CARD_W - 2, CARD_H - 2), 17, 17)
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
        artist = track.artist if track else "On YouTube Music, Spotify or SoundCloud"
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
