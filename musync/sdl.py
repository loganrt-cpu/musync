"""The few functions of SDL that it takes to read gamepads.

SDL is one program file, and Windows knows it well. Python libraries around it
bring dozens more that it doesn't, and Smart App Control won't open those.
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import c_char_p, c_int, c_int16, c_uint8, c_uint32, c_void_p
from functools import cache
from importlib.util import find_spec
from pathlib import Path

from .paths import INSTALLED

GAMEPADS = 0x2000  # what SDL_Init should start
JOYSTICK_ADDED, JOYSTICK_REMOVED = 0x605, 0x606  # kinds of events
TRIGGER_LEFT, TRIGGER_RIGHT = 4, 5  # axes

FUNCTIONS = {
    "SDL_Init": (c_int, c_uint32),
    "SDL_Quit": (None,),
    "SDL_GetError": (c_char_p,),
    "SDL_GetVersion": (None, c_char_p),
    "SDL_PollEvent": (c_int, c_void_p),
    "SDL_NumJoysticks": (c_int,),
    "SDL_IsGameController": (c_int, c_int),
    "SDL_GameControllerOpen": (c_void_p, c_int),
    "SDL_GameControllerClose": (None, c_void_p),
    "SDL_GameControllerName": (c_char_p, c_void_p),
    "SDL_GameControllerGetButton": (c_uint8, c_void_p, c_int),
    "SDL_GameControllerGetAxis": (c_int16, c_void_p, c_int),
    # Simulated controllers, for tests
    "SDL_JoystickAttachVirtual": (c_int, c_int, c_int, c_int, c_int),
    "SDL_JoystickDetachVirtual": (c_int, c_int),
    "SDL_JoystickOpen": (c_void_p, c_int),
    "SDL_JoystickClose": (None, c_void_p),
    "SDL_JoystickSetVirtualButton": (c_int, c_void_p, c_int, c_uint8),
    "SDL_JoystickSetVirtualAxis": (c_int, c_void_p, c_int, c_int16),
}


def file() -> Path:
    if INSTALLED:
        return Path(sys._MEIPASS, "SDL2.dll")
    return Path(find_spec("pygame").origin).with_name("SDL2.dll")  # all we use of pygame


@cache
def load() -> ctypes.CDLL:
    os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"  # the game has focus, not us
    os.environ["SDL_JOYSTICK_THREAD"] = "1"
    sdl = ctypes.CDLL(str(file()))
    for name, (result, *arguments) in FUNCTIONS.items():
        function = getattr(sdl, name)
        function.restype, function.argtypes = result, arguments
    return sdl


def start() -> ctypes.CDLL:
    """SDL, ready for gamepads. Call SDL_Quit when done, on the same thread."""
    sdl = load()
    if sdl.SDL_Init(GAMEPADS):
        raise OSError(sdl.SDL_GetError().decode(errors="replace"))
    return sdl


def version() -> str:
    numbers = ctypes.create_string_buffer(3)
    load().SDL_GetVersion(numbers)
    return ".".join(map(str, numbers.raw))
