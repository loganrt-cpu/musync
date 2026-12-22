"""Reads gamepads in the background through SDL (Xbox, PlayStation, Switch...)."""

from __future__ import annotations

import os
import threading
import time
import traceback

# Must be set before pygame is imported.
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
os.environ["SDL_VIDEODRIVER"] = "dummy"  # we never open an SDL window
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"  # the game has focus, not us
os.environ["SDL_JOYSTICK_THREAD"] = "1"

import pygame  # noqa: E402
from pygame._sdl2 import controller as sdl_controller  # noqa: E402
from PyQt6.QtCore import QObject, pyqtSignal  # noqa: E402

# Position = SDL_GameControllerButton value.
SDL_BUTTONS = (
    "a", "b", "x", "y", "back", "guide", "start", "ls", "rs", "lb", "rb",
    "dpad_up", "dpad_down", "dpad_left", "dpad_right",
    "misc", "paddle1", "paddle2", "paddle3", "paddle4", "touchpad",
)  # fmt: skip
TRIGGERS = {"lt": pygame.CONTROLLER_AXIS_TRIGGERLEFT, "rt": pygame.CONTROLLER_AXIS_TRIGGERRIGHT}
TRIGGER_THRESHOLD = 16000  # of 32767
POLL_SECONDS = 0.008


class ControllerReader(QObject):
    """Polls every connected gamepad on its own thread."""

    pressed_changed = pyqtSignal(frozenset)
    devices_changed = pyqtSignal(list)  # controller names
    failed = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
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
            pygame.display.init()  # SDL's event queue needs the video subsystem
            pygame.joystick.init()
            sdl_controller.init()
            self._loop()
        except Exception as exc:
            traceback.print_exc()
            self.failed.emit(str(exc))
        finally:
            sdl_controller.quit()
            pygame.quit()

    def _loop(self) -> None:
        pads = self._open_all()
        last: frozenset[str] = frozenset()
        while not self._stop.is_set():
            events = pygame.event.get()
            if any(e.type in (pygame.JOYDEVICEADDED, pygame.JOYDEVICEREMOVED) for e in events):
                pads = self._open_all()
            # Steam Input can show one pad twice, so merge all pads into one set.
            pressed = frozenset().union(*(self._read(pad) for pad in pads))
            if pressed != last:
                last = pressed
                self.pressed_changed.emit(pressed)
            time.sleep(POLL_SECONDS)

    def _open_all(self) -> list:
        pads, names = [], []
        for index in range(sdl_controller.get_count()):
            if not sdl_controller.is_controller(index):
                continue
            try:
                pad = sdl_controller.Controller(index)
            except pygame.error:
                continue  # unplugged in the meantime
            pads.append(pad)
            names.append(pad.name or "Controller")
        self.devices_changed.emit(names)
        return pads

    @staticmethod
    def _read(pad) -> set[str]:
        try:
            pressed = {name for i, name in enumerate(SDL_BUTTONS) if pad.get_button(i)}
            pressed |= {n for n, axis in TRIGGERS.items() if pad.get_axis(axis) > TRIGGER_THRESHOLD}
            return pressed
        except pygame.error:
            return set()  # unplugged; the removal event follows
