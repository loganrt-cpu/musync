"""Reads simulated controllers, which only this program can see."""

import ctypes
import time

import pytest
from PySide6.QtCore import Qt

from musync import sdl
from musync.controller import SDL_BUTTONS, ControllerReader


def wait(check):
    for _ in range(500):
        if check():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def reader():
    """Running on its own thread, as in the app. What it says is kept in lists."""
    reader = ControllerReader()
    reader.held, reader.names, reader.errors = [], [], []
    for signal, seen in (
        (reader.pressed_changed, reader.held),
        (reader.devices_changed, reader.names),
        (reader.failed, reader.errors),
    ):
        signal.connect(seen.append, Qt.ConnectionType.DirectConnection)
    reader.start()
    assert wait(lambda: reader.names or reader.errors) and not reader.errors
    yield reader
    reader.stop()
    assert not reader._thread.is_alive() and not reader.errors


class Pad:
    """A simulated controller that's plugged in."""

    def __init__(self):
        self.sdl = sdl.load()
        self.index = self.sdl.SDL_JoystickAttachVirtual(1, 6, len(SDL_BUTTONS), 0)
        assert self.index >= 0
        self._joystick = self.sdl.SDL_JoystickOpen(self.index)

    def press(self, name, down=True):
        assert not self.sdl.SDL_JoystickSetVirtualButton(
            self._joystick, SDL_BUTTONS.index(name), down
        )

    def pull(self, trigger, how_far):
        axis, value = {"lt": 4, "rt": 5}[trigger], round(how_far * 65535) - 32768
        assert not self.sdl.SDL_JoystickSetVirtualAxis(self._joystick, axis, value)

    def unplug(self):
        self.sdl.SDL_JoystickDetachVirtual(self.index)


def test_a_controller_is_noticed_and_read(reader):
    before = len(reader.names[-1])  # a real one may be plugged in
    pad = Pad()
    assert wait(lambda: len(reader.names[-1]) == before + 1), reader.names
    assert all(isinstance(name, str) and name for name in reader.names[-1])

    pad.press("back")
    assert wait(lambda: reader.held and "back" in reader.held[-1])
    pad.press("rb")
    assert wait(lambda: {"back", "rb"} <= reader.held[-1])
    pad.press("back", False)
    assert wait(lambda: "back" not in reader.held[-1]) and "rb" in reader.held[-1]
    pad.pull("rt", 1)
    assert wait(lambda: "rt" in reader.held[-1]) and "lt" not in reader.held[-1]
    pad.pull("rt", 0.4)
    assert wait(lambda: "rt" not in reader.held[-1])

    pad.unplug()  # with a button still down
    assert wait(lambda: len(reader.names[-1]) == before), reader.names
    assert wait(lambda: "rb" not in reader.held[-1])


def test_the_buttons_are_named_right():
    name_of = sdl.load().SDL_GameControllerGetStringForButton
    name_of.restype = ctypes.c_char_p
    ours = {
        "leftstick": "ls", "rightstick": "rs", "leftshoulder": "lb", "rightshoulder": "rb",
        "dpup": "dpad_up", "dpdown": "dpad_down", "dpleft": "dpad_left", "dpright": "dpad_right",
        "misc1": "misc",
    }  # fmt: skip
    theirs = [name_of(number).decode() for number in range(len(SDL_BUTTONS))]
    assert [ours.get(name, name) for name in theirs] == list(SDL_BUTTONS)
    assert name_of(len(SDL_BUTTONS)) is None  # there are no more


def test_two_controllers_count_as_one(reader):
    before = len(reader.names[-1])
    one, two = Pad(), Pad()
    assert wait(lambda: len(reader.names[-1]) == before + 2)
    one.press("back")
    two.press("rb")
    assert wait(lambda: reader.held and {"back", "rb"} <= reader.held[-1])
    two.unplug()
    assert wait(lambda: "rb" not in reader.held[-1]) and "back" in reader.held[-1]
    one.unplug()


def test_without_sdl_the_app_hears_about_it(monkeypatch):
    def blocked():
        raise OSError("blocked")

    monkeypatch.setattr(sdl, "load", blocked)
    reader, errors = ControllerReader(), []
    reader.failed.connect(errors.append, Qt.ConnectionType.DirectConnection)
    reader.start()
    assert wait(lambda: errors == ["blocked"])
    reader.stop()
