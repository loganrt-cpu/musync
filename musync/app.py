"""Connects controller, media, overlay and settings."""

from __future__ import annotations

import os
import sys
import time
import traceback
from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QSystemTrayIcon

from . import icons, paths, win32
from .about import POLICY, PolicyDialog
from .chords import ChordDetector
from .config import CONFIG_PATH, Config
from .controller import ControllerReader
from .keyboard import KeyboardReader
from .main_window import MainWindow
from .media import MediaController, Track
from .overlay import Overlay
from .party.engine import PartyEngine, PartyView
from .typing_guard import TypingGuard
from .updates import Updater, install_at_start

# The name predates "Musync" and stays, so that older copies notice newer ones.
# The override lets a test run beside the real app.
OFFER_AFTER_MS = 6000  # time for an extension that's there already to link
LAUNCH_SECONDS = 90.0  # an update found this soon after opening installs itself
INSTANCE_NAME = os.environ.get("RL_MUSIC_OVERLAY_INSTANCE", "rl-music-overlay")


class App(QObject):
    update_ready = Signal(str, bool)  # its version, not tried yet

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        if CONFIG_PATH.exists():
            self.config.back_up()
        self._opened = time.monotonic()
        self._in_party = False
        self._has_service = False  # something here can play a party's songs
        self._offered = False
        self.detectors = {
            "controller": ChordDetector(self.config.bindings),
            "keyboard": ChordDetector(self.config.keyboard_bindings),
        }
        self.controller = ControllerReader()
        self.keyboard = KeyboardReader(self.config.keyboard_bindings)
        self.keyboard.watch_chat = self.config.ignore_while_typing
        self.typing = TypingGuard()
        self.updater = Updater(self.config.auto_update, self.update_ready.emit)
        self.media = MediaController(self.config.preferred_player, self.config.force_previous)
        self.party = PartyEngine(self.config)
        self.media.music_tabs = self.party.music_tabs
        self.overlay = Overlay(self.config)
        self.window = MainWindow(self.config)
        self.window.overlay.preview.draw_overlay = self.overlay.draw
        # Dragging a slider changes the config many times; write it once.
        self._save_timer = QTimer(self, singleShot=True, interval=400, timeout=self.config.save)

        self.controller.pressed_changed.connect(lambda p: self._on_pressed("controller", p))
        self.keyboard.pressed_changed.connect(
            lambda p, in_chat: self._on_pressed("keyboard", p, in_chat)
        )
        self.window.keyboard_capture.connect(self._capture_keyboard)
        self.controller.devices_changed.connect(self.window.set_devices)
        self.controller.failed.connect(self.window.set_controller_error)
        self.media.track_changed.connect(self._on_track)
        self.media.track_changed.connect(self.party.set_local_track)
        self.party.view_changed.connect(self._on_party)
        self.party.command_received.connect(self._on_party_command)
        self.party.skip_player.connect(lambda: self.media.send("next"))
        self.party.open_page.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        panel = self.window.party
        panel.create_requested.connect(self.party.create)
        panel.join_requested.connect(self.party.join)
        panel.leave_requested.connect(self.party.leave)
        panel.search_requested.connect(self.party.search)
        panel.add_requested.connect(self.party.add)
        panel.remove_requested.connect(self.party.remove)
        self.party.search_done.connect(panel.show_results)
        connections = self.window.connections
        connections.spotify_connect.connect(self.party.connect_spotify)
        connections.spotify_disconnect.connect(self.party.disconnect_spotify)
        self.window.config_changed.connect(self._on_config_changed)
        self.window.action_requested.connect(self._run)
        self.window.update_requested.connect(self._update)
        self.update_ready.connect(self._on_update)
        self.media.cleared.connect(self.window.home.show_cleared)
        placing = self.window.overlay
        placing.moving_changed.connect(self.overlay.set_moving)
        placing.editing_changed.connect(self.overlay.set_editing)
        self.overlay.game_seen.connect(placing.see_game)
        self.overlay.moved.connect(placing.move_to)
        self.overlay.moving_ended.connect(placing.stop_moving)

        self.tray = QSystemTrayIcon(icons.app_icon(), self)
        self.tray.setToolTip("Musync")
        self._menu = QMenu()
        for text, slot in (
            ("Open", self.show_window),
            ("Clear song", self.media.clear),
            ("Quit", QApplication.quit),
        ):
            action = QAction(text, self._menu)
            action.triggered.connect(slot)
            self._menu.addAction(action)
        self.tray.setContextMenu(self._menu)
        self.tray.activated.connect(self._on_tray)

    def start(self, show: bool = True) -> None:
        self.controller.start()
        self.keyboard.start()
        self.typing.start()
        self.updater.start()
        self.media.start()
        self.party.start()
        self.tray.show()
        if show:
            self.show_window()

    def shutdown(self) -> None:
        if self._save_timer.isActive():
            self._save_timer.stop()
            self.config.save()
        self.controller.stop()
        self.keyboard.stop()
        self.typing.stop()
        self.updater.stop()
        self.party.stop()
        self.media.stop()
        self.tray.hide()

    def show_window(self) -> None:
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()
        if self.config.offer_extension and not self._offered:
            QTimer.singleShot(OFFER_AFTER_MS, self._offer_extension)

    def _offer_extension(self) -> None:
        """Once per launch, and only while the player is looking at the app."""
        wanted = self.config.offer_extension and not (self._has_service or self._in_party)
        if self._offered or not wanted or not self.window.isActiveWindow():
            return
        self._offered = True
        self.window.open_setup(offered=True)

    def _update(self) -> None:
        if self.updater.install(background=not self.window.isVisible()):
            QApplication.quit()

    def _on_update(self, version: str, untried: bool) -> None:
        self.window.show_update(version)
        just_opened = time.monotonic() - self._opened < LAUNCH_SECONDS
        busy = self._in_party or self._in_game() or self.window.controls.recording
        # Only once: an update that fails mustn't restart the app at every launch.
        if untried and just_opened and self.config.auto_update and not busy:
            self._update()

    def _on_tray(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.show_window()

    def _capture_keyboard(self, on: bool) -> None:
        self.keyboard.capturing = on

    def _in_game(self) -> bool:
        return bool(win32.game_in_front(self.config.game_window_title))

    def _is_typing(self, in_game: bool, in_chat: bool) -> bool:
        if not self.config.ignore_while_typing:
            return False
        if in_game:
            return in_chat  # never ask the game itself anything
        return isinstance(QApplication.focusWidget(), QLineEdit) or self.typing.typing()

    def _on_pressed(self, device: str, pressed: frozenset[str], in_chat: bool = False) -> None:
        controls = self.window.controls
        was_recording = controls.recording
        controls.handle_pressed(device, pressed)
        action = self.detectors[device].update(pressed)
        if action is None or was_recording:
            return
        controls.flash(device, action)
        in_game = self._in_game()
        if self.config.only_in_game and not in_game:
            return
        if device == "keyboard" and self._is_typing(in_game, in_chat):
            return
        self._run(action)

    def _run(self, action: str) -> None:
        """Do what a bind or a button in the window asks for."""
        if action == "clear":
            self.media.clear()
            self.overlay.show_feedback(action, "Waiting for the next song")
            return
        notice = self.party.redirect(action)  # guests ask the host instead
        if notice is None:
            self.media.send(action)
        if notice is None and self.media.waiting:
            notice = "Waiting for the next song"
        self.overlay.show_feedback(action, notice or "")

    def _on_track(self, track: Track | None) -> None:
        self.overlay.set_track(track)
        self.window.set_accent(self.overlay.accent)
        self.window.set_track(track, self.overlay.cover)

    def _on_party(self, view: PartyView) -> None:
        self._in_party = bool(view.code)
        self._has_service = view.extension or view.spotify
        self.window.show_party(view)
        self.overlay.set_party(view)

    def _on_party_command(self, action: str, name: str, done: bool) -> None:
        if not done:
            self.media.send(action)
        self.overlay.show_feedback(action, f"From {name}")

    def _on_config_changed(self) -> None:
        self.detectors["controller"].set_bindings(self.config.bindings)
        self.detectors["keyboard"].set_bindings(self.config.keyboard_bindings)
        self.keyboard.set_bindings(self.config.keyboard_bindings)
        self.keyboard.watch_chat = self.config.ignore_while_typing
        self.media.preferred_player = self.config.preferred_player
        self.media.force_previous = self.config.force_previous
        self.party.settings_changed()
        self.updater.set_enabled(self.config.auto_update)
        self.overlay.apply_config()
        self._save_timer.start()


def _tell_running_copy(message: bytes) -> bool:
    """Send "show" or "quit" to a copy that's already running, if there is one."""
    socket = QLocalSocket()
    socket.connectToServer(INSTANCE_NAME)
    if not socket.waitForConnected(300):
        return False
    socket.write(message)
    socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    return True


class Listener(QLocalServer):
    """Hears when Musync is opened again, or when the installer wants it closed."""

    def __init__(self) -> None:
        super().__init__(QApplication.instance())
        self.show: Callable[[], None] = lambda: None  # brings what's open to the front
        self.newConnection.connect(self._on_connection)
        self.listen(INSTANCE_NAME)

    def _on_connection(self) -> None:
        socket = self.nextPendingConnection()

        def finished() -> None:
            if bytes(socket.readAll()) == b"quit":
                QApplication.exit()  # quit() does nothing while _ask_to_accept waits
            else:
                self.show()
            socket.deleteLater()

        if socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            finished()
        else:
            socket.disconnected.connect(finished)


def _ask_to_accept(config: Config, listener: Listener, quietly: bool) -> bool:
    """Whether they accept the privacy policy. If they do, that's saved."""
    dialog = PolicyDialog(changed=bool(config.accepted_policy))
    listener.show = dialog.come_forward
    if quietly:  # they didn't open it just now, so it mustn't catch what they're typing
        dialog.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        QTimer.singleShot(0, lambda: QApplication.alert(dialog))
    else:
        QTimer.singleShot(0, dialog.come_forward)  # after an update it can open behind others
    if not dialog.exec():
        return False
    config.accepted_policy = POLICY
    try:
        config.save()
    except OSError:
        traceback.print_exc()  # it runs all the same, and asks again next time
    return True


def _quit_running_copy() -> int:
    """Used by the installer, which can't replace files that are in use."""
    for _ in range(40):
        if not _tell_running_copy(b"quit"):
            return 0
        time.sleep(0.25)
    return 1


def main() -> int:
    options = sys.argv[1:]
    qt = QApplication(sys.argv)
    qt.setApplicationName("Musync")
    qt.setWindowIcon(icons.app_icon())
    qt.setQuitOnLastWindowClosed(False)
    if options[:1] == ["--self-test"] and len(options) == 2:
        from .self_test import run

        return run(options[1])
    if "--quit" in options:
        return _quit_running_copy()

    # A second copy would skip two songs per press, so just show the first one.
    if _tell_running_copy(b"show"):
        return 0

    # Not any earlier: the self-test and --quit mustn't touch the player's files.
    paths.prepare()
    background = "--background" in options
    config = Config.load()
    if install_at_start(config.auto_update, background):
        return 0  # the installer opens the new version

    listener = Listener()
    if config.accepted_policy != POLICY:
        # None of the app exists yet, so it can't look at anything or send anything.
        if not _ask_to_accept(config, listener, quietly=background):
            return 0
        background = False  # show that it's running now
    app = App(config)
    listener.show = app.show_window
    qt.aboutToQuit.connect(app.shutdown)
    app.start(show=not background)
    return qt.exec()
