"""The current song with cover and progress, as shown on Home and in the party."""

from __future__ import annotations

import time

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import theme
from .media import Track
from .overlay import draw_icon
from .party.engine import PartyView
from .party.matching import Song, same_song
from .theme import OneLine


class Cover(QWidget):
    def __init__(self, size: int) -> None:
        super().__init__()
        self.setFixedSize(size, size)
        self.pixmap: QPixmap | None = None

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        theme.paint_cover(p, QRectF(self.rect()), self.pixmap, theme.accent_of(self))


class Progress(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(24)
        self.position = self.length = 0.0

    def paintEvent(self, _event) -> None:
        if self.length:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            theme.paint_progress(
                p, 0, 1, self.width(), self.position, self.length, theme.accent_of(self)
            )


class TransportButton(QAbstractButton):
    """Round previous / play / next button."""

    NAMES = {"previous": "Previous song", "play_pause": "Play or pause", "next": "Skip song"}

    def __init__(self, action: str) -> None:
        super().__init__()
        self.action, self.playing = action, False
        size = 50 if action == "play_pause" else 40
        self.setFixedSize(size, size)
        self.setAccessibleName(self.NAMES[action])
        self.setToolTip(self.NAMES[action])
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect, main = QRectF(self.rect()).adjusted(2, 2, -2, -2), self.action == "play_pause"
        color = QColor("white")
        if main:
            fill = QColor("white") if not self.underMouse() else QColor(225, 230, 240)
            color = QColor("#0b0d15")
        else:
            fill = QColor(255, 255, 255, 40 if self.underMouse() else 0)
        if self.isDown():
            rect.adjust(1, 1, -1, -1)
        p.setPen(theme.accent_of(self) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawEllipse(rect)
        name = ("pause" if self.playing else "play") if main else self.action
        center = QRectF(self.rect()).center()
        if name == "play":
            center += QPointF(1, 0)
        draw_icon(p, name, center, 17 if main else 14, color)


class NowPlaying(QWidget):
    action_requested = pyqtSignal(str)

    def __init__(self, cover: int, title_style: str, controls: bool = False) -> None:
        super().__init__()
        self._view = PartyView()
        self._track: Track | None = None
        self._art: QPixmap | None = None
        self._cover = Cover(cover)
        self._label = QLabel(objectName="label")
        self._title = OneLine(objectName=title_style)
        self._artist = OneLine(objectName="heroArtist" if controls else "muted")
        self._progress = Progress()
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(24 if controls else 16)
        line.addWidget(self._cover)
        texts = QVBoxLayout()
        texts.setSpacing(4 if controls else 1)
        texts.addStretch(1)
        texts.addWidget(self._label)
        texts.addWidget(self._title)
        texts.addWidget(self._artist)
        texts.addSpacing(8 if controls else 4)
        texts.addWidget(self._progress)
        self._buttons: dict[str, TransportButton] = {}
        if controls:
            row = QHBoxLayout()
            row.setSpacing(8)
            for action in TransportButton.NAMES:
                button = self._buttons[action] = TransportButton(action)
                button.clicked.connect(lambda _=False, a=action: self.action_requested.emit(a))
                row.addWidget(button)
            row.addStretch(1)
            self.button_row = row
            texts.addLayout(row)
        texts.addStretch(1)
        line.addLayout(texts, 1)
        self._timer = QTimer(self, interval=250, timeout=self._refresh)
        self._refresh()

    def showEvent(self, event) -> None:
        self._timer.start()
        self._refresh()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def show_view(self, view: PartyView) -> None:
        self._view = view
        self._refresh()

    def set_track(self, track: Track | None, cover: QPixmap | None) -> None:
        self._track, self._art = track, cover
        self._refresh()

    def _refresh(self) -> None:
        track, view = self._track, self._view
        cover, position, length = self._art, 0.0, 0.0
        if view.now_playing:
            song, by = view.now_playing
            title, artist, playing = song.title, song.artist, True
            source = f"Added by {by}" if by else "From the host"
            if view.playback:
                playing, length = view.playback.playing, song.duration
                position = min(length, max(0.0, view.playback.position_at(time.monotonic())))
            # Only our own player has the picture, and only if it's on this song.
            if not track or not same_song(Song(track.title, track.artist), song):
                cover = None
        elif track:
            title, artist, playing, source = track.title, track.artist, track.playing, ""
            position, length = track.position_now(), track.duration
        else:
            title, playing, source, cover = "Nothing playing", False, "", None
            artist = "Add a song to start" if view.code else "Start a song on YouTube Music, Spotify or SoundCloud"

        active = bool(view.now_playing or track)
        label = ("NOW PLAYING" if playing else "PAUSED") if active else "READY"
        self._label.setText(f"{label}  ·  {source.upper()}" if source else label)
        self._title.set_text(title)
        self._artist.set_text(artist or "Unknown artist")
        if cover is not self._cover.pixmap:
            self._cover.pixmap = cover
            self._cover.update()
        self._progress.position, self._progress.length = position, length
        self._progress.setVisible(length > 0)
        self._progress.update()
        button = self._buttons.get("play_pause")
        if button and button.playing != playing:
            button.playing = playing
            button.update()
