"""The app's window: a sidebar and one page at a time."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import __version__, icons, theme, win32
from .about import AboutDialog
from .config import Config
from .media import Track
from .pages import ConnectionsPage, ControlsPage, HomePage, OverlayPage
from .party.engine import PartyView
from .party_panel import PartyPage
from .setup_dialog import SetupDialog
from .theme import OneLine

PAGES = {
    "home": "Home",
    "party": "Party",
    "controls": "Controls",
    "overlay": "Overlay",
    "connections": "Connections",
}


class NavButton(QAbstractButton):
    def __init__(self, name: str, text: str) -> None:
        super().__init__()
        self._icon = name
        self.badge = ""
        self.setText(text)
        self.setCheckable(True)
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        accent, on = theme.accent_of(self), self.isChecked()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(theme.faded(accent, 160) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 22 if on else 12 if self.underMouse() else 0))
        p.drawRoundedRect(rect, 9, 9)
        middle = self.height() / 2
        p.setPen(Qt.PenStyle.NoPen)
        if on:
            p.setBrush(accent)
            p.drawRoundedRect(QRectF(0, middle - 9, 3, 18), 1.5, 1.5)
        color = QColor("#ffffff") if on else QColor("#9aa0ad")
        p.drawPixmap(14, round(middle - 9), icons.pixmap(self._icon, accent if on else color, 18))
        p.setFont(theme.font(13, QFont.Weight.DemiBold))
        p.setPen(color)
        p.drawText(rect.adjusted(44, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())
        if self.badge:
            spot = QRectF(rect.right() - 32, middle - 9, 24, 18)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.faded(accent, 70))
            p.drawRoundedRect(spot, 9, 9)
            p.setFont(theme.font(11, QFont.Weight.Bold))
            p.setPen(QColor("white"))
            p.drawText(spot, Qt.AlignmentFlag.AlignCenter, self.badge)


class Dot(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.color = QColor("#6b7280")
        self.setFixedSize(8, 8)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.color)
        p.drawEllipse(self.rect())


class MainWindow(QWidget):
    config_changed = pyqtSignal()
    action_requested = pyqtSignal(str)  # previous, play_pause, next or clear
    update_requested = pyqtSignal()
    keyboard_capture = pyqtSignal(bool)  # on while a keyboard bind is recorded

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.accent = theme.DEFAULT_ACCENT
        self._controller = False
        self._playstation: bool | None = None
        self.setWindowTitle("Musync")
        self.setStyleSheet(theme.stylesheet(self.accent))
        self.setMinimumSize(960, 600)
        self.resize(1080, 760)

        self.home = HomePage(config)
        self.party = PartyPage(config)
        self.controls = ControlsPage(config)
        self.overlay = OverlayPage(config)
        self.connections = ConnectionsPage(config)
        self._pages = QStackedWidget()
        self._nav: dict[str, NavButton] = {}

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_sidebar())
        layout.addWidget(self._pages, 1)
        for name in PAGES:
            page = getattr(self, name)
            self._pages.addWidget(page)
            page.config_changed.connect(self._on_config_changed)

        self._setup: SetupDialog | None = None
        self._linked = False
        self.connections.install_requested.connect(self.open_setup)
        self.home.open_page.connect(self.open)
        self.home.action_requested.connect(self.action_requested)
        self.party.open_page.connect(self.open)
        self.controls.keyboard_capture.connect(self.keyboard_capture)
        self.open("home")
        self._show_binds()
        QApplication.instance().installEventFilter(self)

    def _build_sidebar(self) -> QWidget:
        side = QWidget(objectName="sidebar")
        side.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        side.setFixedWidth(216)
        box = QVBoxLayout(side)
        box.setContentsMargins(14, 22, 14, 18)
        box.setSpacing(4)
        brand = QHBoxLayout()
        brand.setContentsMargins(6, 0, 0, 0)
        brand.setSpacing(10)
        logo = QLabel()
        picture = icons.app_pixmap(60)
        picture.setDevicePixelRatio(2)
        logo.setPixmap(picture)
        brand.addWidget(logo)
        brand.addWidget(QLabel("Musync", objectName="brand"), 1)
        box.addLayout(brand)
        box.addSpacing(20)
        group = QButtonGroup(self)
        for name, text in PAGES.items():
            button = self._nav[name] = NavButton(name, text)
            button.clicked.connect(lambda _=False, n=name: self.open(n))
            group.addButton(button)
            box.addWidget(button)
        box.addStretch(1)
        self._update = QPushButton(objectName="primary", visible=False)
        self._update.clicked.connect(self.update_requested)
        box.addWidget(self._update)
        box.addSpacing(10)
        status = QHBoxLayout()
        status.setContentsMargins(8, 0, 0, 0)
        status.setSpacing(8)
        self._dot = Dot()
        self._status = OneLine("Looking for a controller", objectName="small")
        status.addWidget(self._dot)
        status.addWidget(self._status, 1)
        box.addLayout(status)
        about = QPushButton(f"Version {__version__}  ·  About", objectName="link")
        about.setCursor(Qt.CursorShape.PointingHandCursor)
        about.clicked.connect(lambda: AboutDialog(self).open())
        line = QHBoxLayout()
        line.setContentsMargins(24, 0, 0, 0)
        line.addWidget(about)
        line.addStretch(1)
        box.addLayout(line)
        return side

    # Look

    def set_accent(self, accent: QColor) -> None:
        """Follow the current cover's colour, like the overlay."""
        if accent != self.accent:
            self.accent = QColor(accent)
            self.setStyleSheet(theme.stylesheet(self.accent))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), theme.WINDOW)
        glow = QLinearGradient(216, 0, 216, 260)
        glow.setColorAt(0, theme.faded(self.accent, 24))
        glow.setColorAt(1, theme.faded(self.accent, 0))
        p.fillRect(self.rect(), glow)

    def showEvent(self, event) -> None:
        side = theme.SIDEBAR
        win32.dark_title_bar(int(self.winId()), side.red(), side.green(), side.blue())
        super().showEvent(event)

    def show_update(self, version: str) -> None:
        self._update.setText("Restart to update")
        self._update.setToolTip(f"Version {version} is ready")
        self._update.show()

    # Pages

    def open(self, name: str) -> None:
        self._nav[name].setChecked(True)
        self._pages.setCurrentWidget(getattr(self, name))

    def _on_config_changed(self) -> None:
        self._show_binds()
        self.config_changed.emit()

    def set_track(self, track: Track | None, cover: QPixmap | None) -> None:
        self.home.now.set_track(track, cover)
        self.party.set_track(track, cover)
        self.overlay.set_track(track, cover)

    def open_setup(self, offered: bool = False) -> SetupDialog:
        """Help with adding the browser extension."""
        if self._setup is None:
            self._setup = SetupDialog(self, offered)
            self._setup.never_again.connect(self._stop_offering)
            self._setup.destroyed.connect(self._forget_setup)
            self._setup.set_linked(self._linked)
        self._setup.open()
        return self._setup

    def _forget_setup(self) -> None:
        self._setup = None

    def _stop_offering(self) -> None:
        self.connections.set_option("offer_extension", False)

    def show_party(self, view: PartyView) -> None:
        self._linked = view.extension
        if view.extension:
            self._stop_offering()
            if self._setup:
                self._setup.set_linked(True)
        self.home.show_party(view)
        self.party.show_view(view)
        self.connections.show_view(view)
        badge = str(len(view.members)) if view.code else ""
        if badge != self._nav["party"].badge:
            self._nav["party"].badge = badge
            self._nav["party"].update()

    # Controller and keyboard

    def _show_binds(self) -> None:
        self.controls.playstation = self._playstation
        if not self.controls.recording:
            self.controls.show_binds()
        self.home.show_binds(self._controller, self._playstation)

    def _show_status(self, text: str, color: str) -> None:
        self._status.set_text(text)
        self._dot.color = QColor(color)
        self._dot.update()

    def set_devices(self, names: list[str]) -> None:
        self._controller = bool(names)
        self._playstation = None
        if names:
            text = names[0].lower()
            sony = ("ps3", "ps4", "ps5", "playstation", "dualshock", "dualsense")
            self._playstation = any(word in text for word in sony)
        self._show_status(
            ", ".join(names) if names else "No controller", "#34c77b" if names else "#6b7280"
        )
        self._show_binds()

    def set_controller_error(self, message: str) -> None:
        self._show_status("Controller stopped, restart app", "#ffc46b")
        self._status.setToolTip(message)

    def eventFilter(self, watched, event) -> bool:
        """While recording, keep key presses from also working the window."""
        if self.controls.recording and event.type() in (
            QEvent.Type.KeyPress,
            QEvent.Type.KeyRelease,
            QEvent.Type.ShortcutOverride,
        ):
            if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.controls.stop_recording()
            return True
        return super().eventFilter(watched, event)

    def changeEvent(self, event) -> None:
        # Never record what is typed into another program.
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow():
            if self.controls.recording and self.controls.recording[0] == "keyboard":
                self.controls.stop_recording()
        super().changeEvent(event)
