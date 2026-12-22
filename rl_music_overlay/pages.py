"""The Home, Controls, Overlay and Connections pages."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PyQt6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import icons, theme
from .chords import BUTTONS, KEYS, ChordRecorder, find_conflict
from .config import (
    ACTIONS,
    MODES,
    PARTY_SERVICES,
    POSITIONS,
    Config,
    default_bindings,
    default_keyboard_bindings,
)
from .keyboard import read_keys
from .media import Track
from .now_playing import NowPlaying
from .party.browser import SITES
from .party.engine import PartyView
from .party.spotify import REDIRECT_URI
from .paths import EXTENSION_DIR
from .theme import Card, Dropdown, Hero, SettingRow, Slider, Switch, divider, set_property

RECORD_TIMEOUT_MS = 8000
DEVICES = {"controller": "Controller", "keyboard": "Keyboard"}


class Page(QWidget):
    """A title and a scrolling column of cards."""

    config_changed = pyqtSignal()

    def __init__(self, config: Config, title: str, subtitle: str) -> None:
        super().__init__()
        self.config = config
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(widgetResizable=True, frameShape=QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        content = QWidget()
        scroll.setWidget(content)
        self.body = QVBoxLayout(content)
        self.body.setContentsMargins(36, 30, 36, 30)
        self.body.setSpacing(16)
        self.header = QHBoxLayout()
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(QLabel(title, objectName="title"))
        texts.addWidget(QLabel(subtitle, objectName="subtitle", wordWrap=True))
        self.header.addLayout(texts, 1)
        self.body.addLayout(self.header)
        self.body.addSpacing(4)

    def set_option(self, option: str, value) -> None:
        if getattr(self.config, option) != value:
            setattr(self.config, option, value)
            self.config_changed.emit()

    def switch(self, title: str, detail: str, option: str) -> SettingRow:
        box = Switch(title, getattr(self.config, option))
        box.toggled.connect(lambda v: self.set_option(option, v))
        return SettingRow(title, detail, box)

    def combo(self, choices: dict[str, str], option: str) -> Dropdown:
        box = Dropdown()
        for key, label in choices.items():
            box.addItem(label, key)
        box.setCurrentIndex(box.findData(getattr(self.config, option)))
        box.currentIndexChanged.connect(lambda _: self.set_option(option, box.currentData()))
        box.setFixedWidth(250)
        return box

    def slider(
        self, title: str, option: str, low: int, high: int, unit: str = "%", step: int = 10
    ) -> QWidget:
        value = getattr(self.config, option)
        slider = Slider(Qt.Orientation.Horizontal, minimum=low, maximum=high, value=value)
        slider.setPageStep(step)
        slider.setAccessibleName(title)
        label = QLabel(f"{value}{unit}", objectName="muted")
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        label.setFixedWidth(44)
        slider.valueChanged.connect(lambda v: label.setText(f"{v}{unit}"))
        slider.valueChanged.connect(lambda v: self.set_option(option, v))
        holder = QWidget()
        holder.setFixedWidth(250)
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(slider, 1)
        row.addWidget(label)
        return holder


def card_box(card: QFrame, spacing: int = 10) -> QVBoxLayout:
    box = QVBoxLayout(card)
    box.setContentsMargins(22, 18, 22, 20)
    box.setSpacing(spacing)
    return box


def settings_card(title: str, rows: list[QWidget]) -> Card:
    card = Card()
    box = card_box(card, 8)
    box.addWidget(QLabel(title, objectName="heading"))
    box.addSpacing(4)
    for i, row in enumerate(rows):
        if i:
            box.addWidget(divider())
        box.addWidget(row)
    return card


def copy_text(button: QPushButton, text: str) -> None:
    QGuiApplication.clipboard().setText(text)
    label = button.text()
    if label != "Copied":
        button.setText("Copied")
        QTimer.singleShot(1200, lambda: button.setText(label))


def pill(text: str = "", kind: str = "") -> QLabel:
    label = QLabel(text, objectName="pill")
    label.setProperty("kind", kind)
    label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)
    return label


# Key caps


def key_names(chord: list[str] | set[str], playstation: bool | None) -> list[str]:
    """Labels of a combo's keys, in the connected controller's own words."""
    names = [label for key, label in BUTTONS.items() if key in chord]
    if playstation is not None:
        names = [n.split(" / ")[-1 if playstation else 0] for n in names]
    return names + [label for key, (_, label) in KEYS.items() if key in chord]


def paint_keys(p: QPainter, rect: QRectF, names: list[str], color: QColor) -> float:
    """Draw key caps from the left; returns the width used."""
    font = theme.font(12, QFont.Weight.DemiBold)
    metrics, x = QFontMetricsF(font), rect.left()
    p.setFont(font)
    for i, name in enumerate(names):
        if i:
            p.setPen(QColor(255, 255, 255, 120))
            p.drawText(QRectF(x, rect.top(), 18, rect.height()), Qt.AlignmentFlag.AlignCenter, "+")
            x += 18
        width = max(28.0, metrics.horizontalAdvance(name) + 18)
        cap = QRectF(x, rect.center().y() - 13, width, 26)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(QColor(255, 255, 255, 24))
        p.drawRoundedRect(cap, 6, 6)
        p.setPen(color)
        p.drawText(cap, Qt.AlignmentFlag.AlignCenter, name)
        x += width
    return x - rect.left()


class Keys(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.names: list[str] = []
        self.setFixedHeight(28)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.names:
            paint_keys(p, QRectF(self.rect()), self.names, QColor("white"))
        else:
            p.setPen(QColor(255, 255, 255, 110))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, "Not set")


class BindButton(QAbstractButton):
    """Shows one bind; click to record a new one."""

    def __init__(self) -> None:
        super().__init__()
        self.names: list[str] = []
        self.state = ""  # "", "recording" or "hit"
        self.setFixedHeight(42)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to change")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def sizeHint(self) -> QSize:
        return QSize(190, 42)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = theme.accent_of(self)
        fill, edge = QColor("#0c0e14"), QColor(255, 255, 255, 26)
        if self.state == "recording":
            fill, edge = theme.faded(accent, 36), accent
        elif self.state == "hit":
            fill, edge = QColor(52, 199, 123, 60), QColor("#34c77b")
        elif self.hasFocus():
            edge = accent
        elif self.underMouse():
            edge = QColor(255, 255, 255, 70)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(edge, 1))
        p.setBrush(fill)
        p.drawRoundedRect(rect, 8, 8)
        if self.names:
            paint_keys(p, rect.adjusted(9, 0, -9, 0), self.names, QColor("white"))
            return
        p.setFont(theme.font(13))
        p.setPen(QColor(255, 255, 255, 200 if self.state else 110))
        text = "Listening..." if self.state == "recording" else "Not set"
        p.drawText(rect.adjusted(12, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, text)


# Pages


class HomePage(Page):
    action_requested = pyqtSignal(str)
    open_page = pyqtSignal(str)

    def __init__(self, config: Config) -> None:
        super().__init__(config, "Home", "Your music, ready for kickoff.")
        hero = Hero()
        box = QVBoxLayout(hero)
        box.setContentsMargins(24, 24, 24, 24)
        self.now = NowPlaying(188, "heroTitle", controls=True)
        self.now.action_requested.connect(self.action_requested)
        box.addWidget(self.now)
        self._clear = QPushButton("Clear song")
        self._clear.setToolTip(
            "Forget everything playing now and pick up the next song that starts.\n"
            "Doesn't stop your music."
        )
        self._clear.clicked.connect(lambda: self.action_requested.emit("clear"))
        self.now.button_row.addWidget(self._clear)
        self.body.addWidget(hero)

        row = QHBoxLayout()
        row.setSpacing(16)
        row.addWidget(self._build_party(), 1)
        row.addWidget(self._build_shortcuts(), 1)
        self.body.addLayout(row)
        self.body.addStretch(1)
        self.show_party(PartyView())

    def _build_party(self) -> Card:
        card = Card()
        box = card_box(card)
        top = QHBoxLayout()
        top.addWidget(QLabel("Party", objectName="heading"), 1)
        self._party_pill = pill()
        top.addWidget(self._party_pill)
        box.addLayout(top)
        self._party_text = QLabel(objectName="muted", wordWrap=True)
        box.addWidget(self._party_text)
        box.addStretch(1)
        self._party_button = QPushButton(objectName="primary")
        self._party_button.clicked.connect(lambda: self.open_page.emit("party"))
        box.addWidget(self._party_button, 0, Qt.AlignmentFlag.AlignLeft)
        return card

    def _build_shortcuts(self) -> Card:
        card = Card()
        box = card_box(card, 6)
        top = QHBoxLayout()
        top.addWidget(QLabel("Shortcuts", objectName="heading"), 1)
        edit = QPushButton("Edit", objectName="quiet")
        edit.setAccessibleName("Edit shortcuts")
        edit.setStyleSheet("padding: 1px 8px;")
        edit.clicked.connect(lambda: self.open_page.emit("controls"))
        top.addWidget(edit)
        box.addLayout(top)
        self._keys: dict[str, Keys] = {}
        for action in ("previous", "play_pause", "next"):
            line = QHBoxLayout()
            label = QLabel(ACTIONS[action], objectName="muted")
            label.setFixedWidth(100)
            line.addWidget(label)
            self._keys[action] = Keys()
            line.addWidget(self._keys[action], 1)
            box.addLayout(line)
        return card

    def show_binds(self, controller: bool, playstation: bool | None) -> None:
        """Show controller binds while one is connected, else the keyboard's."""
        binds = self.config.bindings if controller else self.config.keyboard_bindings
        for action, keys in self._keys.items():
            keys.names = key_names(binds.get(action, []), playstation)
            keys.update()

    def show_party(self, view: PartyView) -> None:
        self.now.show_view(view)
        if view.code:
            count = len(view.members)
            self._party_pill.setText(f"{count} LISTENING" if view.online else "CONNECTING")
            set_property(self._party_pill, "kind", "good" if view.online else "")
            up_next = f"Up next: {view.queue[0].song.title}" if view.queue else "The queue is empty."
            self._party_text.setText(up_next)
            self._party_button.setText("Open party")
        else:
            self._party_pill.setText("OFFLINE")
            set_property(self._party_pill, "kind", "")
            self._party_text.setText(
                "Listen in sync with friends on Spotify, YouTube Music and SoundCloud, "
                "from one shared queue."
            )
            self._party_button.setText("Start or join a party")

    def show_cleared(self, had_songs: bool) -> None:
        self._clear.setText("Cleared" if had_songs else "Nothing playing")
        QTimer.singleShot(1500, lambda: self._clear.setText("Clear song"))


class ControlsPage(Page):
    keyboard_capture = pyqtSignal(bool)  # on while a keyboard bind is recorded

    def __init__(self, config: Config) -> None:
        super().__init__(config, "Controls", "Control your music without leaving the pitch.")
        self.playstation: bool | None = None
        self._pressed: frozenset[str] = frozenset()
        self._recorder: ChordRecorder | None = None
        self._recording: tuple[str, str] | None = None  # device, action
        self._binds: dict[tuple[str, str], BindButton] = {}
        self._timeout = QTimer(self, singleShot=True, timeout=self.stop_recording)
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self._reset)
        self.header.addWidget(reset, 0, Qt.AlignmentFlag.AlignBottom)
        self.body.addWidget(self._build_binds())

        player = QLineEdit(config.preferred_player, placeholderText="Any app")
        player.setFixedWidth(250)
        player.editingFinished.connect(
            lambda: self.set_option("preferred_player", player.text().strip())
        )
        self.body.addWidget(
            settings_card(
                "Behavior",
                [
                    self.switch(
                        "Only in Rocket League",
                        "Ignore every bind unless the game is in front.",
                        "only_in_game",
                    ),
                    self.switch(
                        "Ignore keyboard binds while typing",
                        "In text boxes and in Rocket League's chat.",
                        "ignore_while_typing",
                    ),
                    self.switch(
                        "Previous always goes back",
                        "Skip to the song before instead of restarting this one.",
                        "force_previous",
                    ),
                    SettingRow(
                        "Preferred music app",
                        "Type part of its name, such as spotify, if another app takes over.",
                        player,
                    ),
                    self.switch(
                        "Update automatically",
                        "New versions install when the app starts, never during a match.",
                        "auto_update",
                    ),
                ],
            )
        )
        self.body.addStretch(1)
        self.show_binds()

    def _build_binds(self) -> Card:
        card = Card()
        grid = QGridLayout(card)
        grid.setContentsMargins(22, 18, 22, 18)
        grid.setVerticalSpacing(10)
        grid.setHorizontalSpacing(6)
        grid.setColumnMinimumWidth(0, 130)
        grid.setColumnStretch(1, 3)
        grid.setColumnStretch(3, 2)
        for column, name in enumerate(("ACTION", "CONTROLLER", "KEYBOARD")):
            place = 0 if column == 0 else 2 * column - 1
            grid.addWidget(QLabel(name, objectName="section"), 0, place)
        for row, (action, name) in enumerate(ACTIONS.items(), start=1):
            grid.addWidget(QLabel(name, objectName="setting"), row, 0)
            for column, (device, device_name) in enumerate(DEVICES.items()):
                slot = (device, action)
                bind = self._binds[slot] = BindButton()
                bind.clicked.connect(lambda _=False, s=slot: self._toggle_recording(s))
                remove = QPushButton(icons.icon("close", "#9aa0ad", 14), "", objectName="quiet")
                remove.setToolTip("Remove")
                remove.setAccessibleName(f"Remove {device_name} bind for {name}")
                remove.clicked.connect(lambda _=False, s=slot: self._set_bind(s, []))
                grid.addWidget(bind, row, 1 + 2 * column)
                grid.addWidget(remove, row, 2 + 2 * column)
        self._message = QLabel(objectName="small", wordWrap=True)
        grid.addWidget(self._message, len(ACTIONS) + 1, 0, 1, 5)
        self._default_message()
        return card

    # Input from the controller and keyboard

    @property
    def recording(self) -> tuple[str, str] | None:
        return self._recording

    def handle_pressed(self, device: str, pressed: frozenset[str]) -> None:
        if device == "controller":
            self._pressed = pressed
        if self._recording is None or self._recording[0] != device:
            return
        slot = self._recording
        done = self._recorder.update(pressed)
        if self._recorder.buttons:
            self._binds[slot].names = key_names(self._recorder.buttons, self.playstation)
            self._binds[slot].update()
        if done:
            self._set_bind(slot, sorted(done))

    def flash(self, device: str, action: str) -> None:
        """Light up a bind so it can be checked without opening the game."""
        self._mark((device, action), "hit")
        QTimer.singleShot(500, lambda: self._mark((device, action), ""))

    # Rebinding

    def _bindings(self, device: str) -> dict[str, list[str]]:
        return self.config.keyboard_bindings if device == "keyboard" else self.config.bindings

    def _toggle_recording(self, slot: tuple[str, str]) -> None:
        was = self._recording
        self.stop_recording()
        if was == slot:
            return
        keyboard = slot[0] == "keyboard"
        self._recording = slot
        self._recorder = ChordRecorder(read_keys() if keyboard else self._pressed)
        self._binds[slot].names = []
        self._mark(slot, "recording")
        self._message.setText(
            f"Hold one or more {'keys' if keyboard else 'controller buttons'} together, "
            "then let go. Press Esc or click again to cancel."
        )
        self._timeout.start(RECORD_TIMEOUT_MS)
        self.keyboard_capture.emit(keyboard)

    def stop_recording(self) -> None:
        self._timeout.stop()
        slot, self._recording, self._recorder = self._recording, None, None
        if slot:
            self.keyboard_capture.emit(False)
            self._mark(slot, "")
            self._default_message()
            self.show_binds()

    def _set_bind(self, slot: tuple[str, str], chord: list[str]) -> None:
        self.stop_recording()
        device, action = slot
        other = find_conflict(action, chord, self._bindings(device))
        if other:
            self._message.setText(
                f"{' + '.join(key_names(chord, self.playstation))} overlaps with "
                f"“{ACTIONS[other]}”, so both would trigger. Pick something else, or remove "
                "the other one first."
            )
            return
        self._bindings(device)[action] = chord
        self._default_message()
        self.show_binds()
        self.config_changed.emit()

    def _reset(self) -> None:
        self.stop_recording()
        self.config.bindings = default_bindings()
        self.config.keyboard_bindings = default_keyboard_bindings()
        self._default_message()
        self.show_binds()
        self.config_changed.emit()

    def show_binds(self) -> None:
        for (device, action), button in self._binds.items():
            names = key_names(self._bindings(device).get(action, []), self.playstation)
            button.names = names
            text = " + ".join(names) or "Not set"
            button.setAccessibleName(f"{DEVICES[device]} bind for {ACTIONS[action]}: {text}")
            button.update()

    def _default_message(self) -> None:
        self._message.setText(
            "Click a bind to change it, or press one now to test it: it lights up green. "
            "Rocket League receives these presses too, so pick ones it doesn't use."
        )

    def _mark(self, slot: tuple[str, str], state: str) -> None:
        if state != "recording" and slot == self._recording:
            return
        self._binds[slot].state = state
        self._binds[slot].update()

    def hideEvent(self, event) -> None:
        self.stop_recording()
        super().hideEvent(event)


class ScreenPreview(QWidget):
    """The real overlay on a stylised arena, enlarged so it can be read."""

    ZOOM = 1.55

    def __init__(self, config: Config) -> None:
        super().__init__()
        self._config = config
        self.draw_overlay: Callable[[QPainter], None] | None = None
        self.setFixedHeight(320)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        screen = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(screen, 10, 10)
        p.setClipPath(clip)
        self._paint_arena(p, screen)
        p.setFont(theme.font(11))
        p.setPen(QColor(255, 255, 255, 110))
        p.drawText(screen.adjusted(0, 0, 0, -8), self._caption_side(), "Preview, enlarged")
        if self.draw_overlay is None:
            return
        factor = 0.5 * self.ZOOM * self._config.scale / 100
        w, h, margin = 408 * factor, 132 * factor, 6.0
        vertical, horizontal = self._config.position.split("_")
        x = {
            "left": margin,
            "center": (screen.width() - w) / 2,
            "right": screen.width() - w - margin,
        }[horizontal]
        p.translate(x, margin if vertical == "top" else screen.height() - h - margin)
        p.scale(factor, factor)
        p.setOpacity(self._config.opacity / 100)
        self.draw_overlay(p)

    def _caption_side(self) -> Qt.AlignmentFlag:
        """Bottom middle, or the top when the overlay is down there."""
        bottom = self._config.position == "bottom_center"
        edge = Qt.AlignmentFlag.AlignTop if bottom else Qt.AlignmentFlag.AlignBottom
        return Qt.AlignmentFlag.AlignHCenter | edge

    @staticmethod
    def _paint_arena(p: QPainter, screen: QRectF) -> None:
        width, height = screen.width(), screen.height()
        horizon, middle = height * 0.5, width / 2
        sky = QLinearGradient(0, 0, 0, horizon)
        sky.setColorAt(0, QColor("#0b1020"))
        sky.setColorAt(1, QColor("#25365f"))
        p.fillRect(screen, sky)
        floor = QLinearGradient(0, horizon, 0, height)
        floor.setColorAt(0, QColor("#1b2a4a"))
        floor.setColorAt(1, QColor("#0a0f1c"))
        p.fillRect(QRectF(0, horizon, width, height - horizon), floor)
        # Stadium lights, blue on one side and orange on the other
        for x, color in ((0.0, QColor("#2f8bff")), (width, QColor("#ff8a3d"))):
            glow = QRadialGradient(QPointF(x, horizon), width * 0.42)
            glow.setColorAt(0, theme.faded(color, 110))
            glow.setColorAt(1, theme.faded(color, 0))
            p.fillRect(screen, glow)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        for i in range(-14, 15):  # pitch lines running to the horizon
            p.drawLine(QPointF(middle + i * width * 0.035, horizon), QPointF(middle + i * width * 0.16, height))
        for step in (0.05, 0.13, 0.26, 0.46, 0.75):
            y = horizon + (height - horizon) * step
            p.drawLine(QPointF(0, y), QPointF(width, y))
        goal = QRectF(middle - 62, horizon - 44, 124, 44)
        p.setBrush(QColor(255, 255, 255, 14))
        p.setPen(QPen(QColor(255, 255, 255, 120), 2))
        p.drawRoundedRect(goal, 5, 5)
        ball = QRadialGradient(QPointF(middle - 7, height * 0.66 - 9), 34)
        ball.setColorAt(0, QColor("#e8edf7"))
        ball.setColorAt(1, QColor("#4b556b"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 90))
        p.drawEllipse(QPointF(middle, height * 0.66 + 25), 24, 5)
        p.setBrush(ball)
        p.drawEllipse(QPointF(middle, height * 0.66), 22, 22)


class OverlayPage(Page):
    preview_requested = pyqtSignal()

    def __init__(self, config: Config) -> None:
        super().__init__(config, "Overlay", "How your music appears over the game.")
        show = QPushButton(icons.icon("eye"), " Show on my screen")
        show.clicked.connect(self.preview_requested)
        self.header.addWidget(show, 0, Qt.AlignmentFlag.AlignBottom)
        card = Card()
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 16, 16, 16)
        self.preview = ScreenPreview(config)
        box.addWidget(self.preview)
        self.body.addWidget(card)
        self.body.addWidget(
            settings_card(
                "Appearance",
                [
                    SettingRow(
                        "Show",
                        "Appear when something changes, or stay on screen.",
                        self.combo({"popup": "When something changes", "always": "Always"}, "mode"),
                    ),
                    SettingRow(
                        "Pop-up time",
                        "How long it stays when something changes.",
                        self.slider("Pop-up time", "popup_seconds", 1, 30, " s", 1),
                    ),
                    SettingRow(
                        "Position", "Where it sits on the screen.", self.combo(POSITIONS, "position")
                    ),
                    SettingRow(
                        "Size", "Relative to a 1080p screen.", self.slider("Size", "scale", 60, 200)
                    ),
                    SettingRow(
                        "Opacity",
                        "Lower it to see more of the game behind.",
                        self.slider("Opacity", "opacity", 20, 100),
                    ),
                ],
            )
        )
        assert set(MODES) == {"popup", "always"}
        self.config_changed.connect(self.preview.update)
        self.body.addStretch(1)

    def set_track(self, _track: Track | None, _cover: QPixmap | None) -> None:
        if self.isVisible():
            self.preview.update()


class ConnectionsPage(Page):
    spotify_connect = pyqtSignal()
    spotify_disconnect = pyqtSignal()

    def __init__(self, config: Config) -> None:
        super().__init__(
            config, "Connections", "Link a music service to hear parties. One is enough."
        )
        self._view = PartyView()
        self.body.addWidget(
            settings_card(
                "Party playback",
                [
                    SettingRow(
                        "Play parties on",
                        "Automatic uses whichever linked service is ready.",
                        self.combo(PARTY_SERVICES, "party_service"),
                    )
                ],
            )
        )
        self.body.addWidget(self._build_browser())
        self.body.addWidget(self._build_spotify())
        self.body.addStretch(1)
        self.show_view(self._view)

    def _service_card(self, name: str, detail: str) -> tuple[Card, QVBoxLayout, QLabel]:
        card = Card()
        box = card_box(card)
        top = QHBoxLayout()
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(QLabel(name, objectName="heading"))
        texts.addWidget(QLabel(detail, objectName="small", wordWrap=True))
        top.addLayout(texts, 1)
        state = pill()
        top.addWidget(state, 0, Qt.AlignmentFlag.AlignTop)
        box.addLayout(top)
        return card, box, state

    @staticmethod
    def _steps(steps: list[str]) -> QWidget:
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 6, 0, 2)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)
        for i, text in enumerate(steps):
            number = QLabel(
                str(i + 1), objectName="step", alignment=Qt.AlignmentFlag.AlignCenter
            )
            number.setFixedSize(22, 22)
            grid.addWidget(number, i, 0, Qt.AlignmentFlag.AlignTop)
            label = QLabel(text, objectName="muted", wordWrap=True)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(label, i, 1)
        return holder

    def _build_browser(self) -> Card:
        card, box, self._browser_pill = self._service_card(
            "YouTube Music and SoundCloud", "Through a small extension for Chrome, Edge or Brave."
        )
        self._browser_note = QLabel(objectName="muted", wordWrap=True)
        box.addWidget(self._browser_note)
        self._browser_setup = QWidget()
        setup = QVBoxLayout(self._browser_setup)
        setup.setContentsMargins(0, 0, 0, 0)
        setup.addWidget(
            self._steps(
                [
                    "Open your browser's extensions page (chrome://extensions) and turn on "
                    "Developer mode.",
                    "Click Load unpacked and choose this app's browser_extension folder.",
                    "Open YouTube Music or SoundCloud in a tab and press play once.",
                ]
            )
        )
        copy = QPushButton(icons.icon("copy", size=16), " Copy folder path")
        copy.clicked.connect(lambda: copy_text(copy, str(EXTENSION_DIR)))
        setup.addWidget(copy, 0, Qt.AlignmentFlag.AlignLeft)
        box.addWidget(self._browser_setup)
        return card

    def _build_spotify(self) -> Card:
        card, box, self._spotify_pill = self._service_card(
            "Spotify", "Needs Premium, and the Spotify app open on this PC."
        )
        self._spotify_setup = QWidget()
        setup = QVBoxLayout(self._spotify_setup)
        setup.setContentsMargins(0, 0, 0, 0)
        setup.addWidget(
            self._steps(
                [
                    "Create an app with the Web API at developer.spotify.com/dashboard.",
                    f"Set its redirect URI to {REDIRECT_URI}",
                    "Paste its Client ID here and connect. A friend can share theirs if they "
                    "add you under User Management.",
                ]
            )
        )
        self._client_id = QLineEdit(self.config.spotify_client_id, placeholderText="Client ID")
        self._client_id.editingFinished.connect(self._save_client_id)
        setup.addWidget(self._client_id)
        box.addWidget(self._spotify_setup)
        self._message = QLabel(objectName="warning", wordWrap=True)
        box.addWidget(self._message)
        self._spotify_button = QPushButton()
        self._spotify_button.clicked.connect(self._toggle_spotify)
        box.addWidget(self._spotify_button, 0, Qt.AlignmentFlag.AlignLeft)
        return card

    def _save_client_id(self) -> None:
        self.set_option("spotify_client_id", self._client_id.text().strip())

    def _toggle_spotify(self) -> None:
        if self._view.spotify:
            self.spotify_disconnect.emit()
        else:
            self._save_client_id()
            self.spotify_connect.emit()

    def show_view(self, view: PartyView) -> None:
        self._view = view
        ready = ", ".join(SITES[site] for site in view.sites)
        self._browser_pill.setText(
            "READY" if ready else "LINKED" if view.extension else "NOT LINKED"
        )
        set_property(
            self._browser_pill, "kind", "good" if ready else "warn" if view.extension else ""
        )
        self._browser_note.setText(
            f"Open now: {ready}." if ready else "Open YouTube Music or SoundCloud in a tab."
        )
        self._browser_note.setVisible(view.extension)
        self._browser_setup.setVisible(not view.extension)

        self._spotify_pill.setText("CONNECTED" if view.spotify else "NOT CONNECTED")
        set_property(self._spotify_pill, "kind", "good" if view.spotify else "")
        self._spotify_setup.setVisible(not view.spotify)
        self._spotify_button.setText("Disconnect" if view.spotify else "Connect Spotify")
        self._message.setText(view.message)
        self._message.setVisible("Spotify" in view.message and not view.spotify)
