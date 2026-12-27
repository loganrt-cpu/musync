"""Reads gamepads in the background through SDL (Xbox, PlayStation, Switch...)."""

from __future__ import annotations

import ctypes
import threading
import time
import traceback

from PySide6.QtCore import QObject, Signal

from . import sdl

# Position = SDL_GameControllerButton value.
SDL_BUTTONS = (
    "a", "b", "x", "y", "back", "guide", "start", "ls", "rs", "lb", "rb",
    "dpad_up", "dpad_down", "dpad_left", "dpad_right",
    "misc", "paddle1", "paddle2", "paddle3", "paddle4", "touchpad",
)  # fmt: skip
TRIGGERS = {"lt": sdl.TRIGGER_LEFT, "rt": sdl.TRIGGER_RIGHT}
TRIGGER_THRESHOLD = 16000  # of 32767
POLL_SECONDS = 0.008


class ControllerReader(QObject):
    """Polls every connected gamepad on its own thread."""

    pressed_changed = Signal(frozenset)
    devices_changed = Signal(list)  # controller names
    failed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._sdl: ctypes.CDLL | None = None
        self._pads: list[int] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="controller", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)

    def _run(self) -> None:
        try:
            self._sdl = sdl.start()
            self._loop()
        except Exception as exc:
            traceback.print_exc()
            self.failed.emit(str(exc))
        finally:
            if self._sdl:
                self._sdl.SDL_Quit()

    def _loop(self) -> None:
        self._open_all()
        last: frozenset[str] = frozenset()
        while not self._stop.is_set():
            if self._devices_changed():
                self._open_all()
            # Steam Input can show one pad twice, so merge all pads into one set.
            pressed = frozenset().union(*map(self._read, self._pads))
            if pressed != last:
                last = pressed
                self.pressed_changed.emit(pressed)
            time.sleep(POLL_SECONDS)

    def _devices_changed(self) -> bool:
        """Go through what happened since the last time, which also updates the buttons."""
        event, changed = (ctypes.c_uint32 * 16)(), False
        while self._sdl.SDL_PollEvent(event):
            changed |= event[0] in (sdl.JOYSTICK_ADDED, sdl.JOYSTICK_REMOVED)
        return changed

    def _open_all(self) -> None:
        old, self._pads = self._pads, []
        for index in range(self._sdl.SDL_NumJoysticks()):
            if self._sdl.SDL_IsGameController(index):
                if pad := self._sdl.SDL_GameControllerOpen(index):  # else it was just unplugged
                    self._pads.append(pad)
        for pad in old:
            self._sdl.SDL_GameControllerClose(pad)
        names = (self._sdl.SDL_GameControllerName(pad) or b"Controller" for pad in self._pads)
        self.devices_changed.emit([name.decode(errors="replace") for name in names])

    def _read(self, pad: int) -> set[str]:
        """What's held down. Nothing, once it's unplugged."""
        button, axis = self._sdl.SDL_GameControllerGetButton, self._sdl.SDL_GameControllerGetAxis
        pressed = {name for i, name in enumerate(SDL_BUTTONS) if button(pad, i)}
        return pressed | {n for n, a in TRIGGERS.items() if axis(pad, a) > TRIGGER_THRESHOLD}
