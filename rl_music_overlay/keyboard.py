"""Reads keyboard binds while the game has focus.

There is no keyboard hook. We ask Windows whether particular keys are down, and
only about keys that are bound, plus the few that open and close Rocket
League's chat (see typing_guard.py); all keys are checked only while the player is
recording a new bind in the settings window.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterable, Mapping

from PyQt6.QtCore import QObject, pyqtSignal

from . import win32
from .chords import KEYS
from .typing_guard import CHAT_KEYS, ChatTracker

POLL_SECONDS = 0.008


def read_keys(keys: Iterable[str] = KEYS) -> frozenset[str]:
    return frozenset(key for key in keys if win32.key_down(KEYS[key][0]))


class KeyboardReader(QObject):
    pressed_changed = pyqtSignal(frozenset, bool)  # keys, game chat was already open

    def __init__(
        self, bindings: Mapping[str, Iterable[str]], game_focused: Callable[[], bool]
    ) -> None:
        super().__init__()
        self.watch_chat = True
        self._chat = ChatTracker(game_focused)
        self.capturing = False  # True while a new bind is being recorded
        self.set_bindings(bindings)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="keyboard", daemon=True)

    def set_bindings(self, bindings: Mapping[str, Iterable[str]]) -> None:
        self._bound = tuple({key for chord in bindings.values() for key in chord})

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)

    def _run(self) -> None:
        last: frozenset[str] = frozenset()
        while not self._stop.is_set():
            pressed = read_keys(KEYS if self.capturing else self._bound)
            in_chat = self.watch_chat and self._chat.open
            if self.watch_chat and self._bound:
                self._chat.update(frozenset(key for key in CHAT_KEYS if win32.key_down(key)))
            if pressed != last:
                last = pressed
                self.pressed_changed.emit(pressed, in_chat)
            time.sleep(POLL_SECONDS)
