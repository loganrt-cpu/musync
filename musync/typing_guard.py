"""Works out whether the player is typing, so keyboard binds can stay quiet.

Other programs: Windows' accessibility interfaces say whether the focused
control is an editable text field. Its contents are never requested.

Games draw their own chat, which Windows can't see, and we never query a game.
For the games in GAME_CHATS, ChatTracker follows the default chat keys instead.
"""

from __future__ import annotations

import ctypes
import os
import queue
import threading
import time
import traceback
from collections.abc import Callable
from ctypes import wintypes

from .win32 import foreground_title, user32

T, Y, U, SLASH, ENTER, ESC = 0x54, 0x59, 0x55, 0xBF, 0x0D, 0x1B
# How a game's window title starts, and the keys that open its chat by default.
# Guessing for other games would block binds whenever T or Enter does something else.
GAME_CHATS = {
    "rocket league": {T, Y, U},
    "minecraft": {T, SLASH},
    "counter-strike 2": {Y, U},
    "roblox": {SLASH},
    "league of legends": {ENTER},
    "valorant": {ENTER},
    "overwatch": {ENTER},
    "dota 2": {ENTER},
}
CHAT_CLOSE = {ENTER, ESC}
CHAT_KEYS = frozenset({T, Y, U, SLASH, ENTER, ESC})
CHAT_SECONDS = 30.0  # in case the chat never opened, or closed some other way

ANSWER_SECONDS = 1.0
WAKE_SECONDS = 0.3  # browsers only describe their pages once somebody has asked
TERMINALS = {"CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass", "mintty"}


class ChatTracker:
    """Guesses whether the chat box of the game in front is open."""

    def __init__(
        self,
        title: Callable[[], str] = foreground_title,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._title = title
        self._clock = clock
        self._down: frozenset[int] = frozenset()
        self._opened: float | None = None

    @property
    def open(self) -> bool:
        return self._opened is not None and self._clock() - self._opened < CHAT_SECONDS

    def update(self, down: frozenset[int]) -> None:
        new, self._down = down - self._down, down
        if not new:
            return
        title = self._title().lower()
        keys = next((keys for game, keys in GAME_CHATS.items() if title.startswith(game)), None)
        if keys is None:
            return
        if self.open:
            if new & CHAT_CLOSE:
                self._opened = None
        elif new & keys:
            self._opened = self._clock()


# Raw COM, to avoid another dependency. Methods are called by their fixed
# position in the interface.


class GUID(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    def __init__(self, text: str) -> None:
        super().__init__()
        ctypes.WinDLL("ole32").CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(self))


class VARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("reserved", ctypes.c_ushort * 3),
        ("value", ctypes.c_longlong),
        ("more", ctypes.c_void_p),
    ]


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


user32.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(GUITHREADINFO))

RELEASE = 2
GET_FOCUSED_ELEMENT = 8  # IUIAutomation
GET_PROPERTY, GET_CONTROL_TYPE = 10, 21  # IUIAutomationElement
ACC_LOCATION = 22  # IAccessible
EDIT, DOCUMENT = 50004, 50030
VALUE_IS_READ_ONLY = 30046
VT_BOOL = 11
OBJID_CARET = 0xFFFFFFF8


def _call(pointer: ctypes.c_void_p, index: int, types: tuple, *args) -> int:
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    method = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)(table[index])
    return method(pointer, *args)


def _focus() -> tuple[int, int, bool]:
    """Process and window with keyboard focus, and whether it shows a classic caret."""
    window = user32.GetForegroundWindow()
    process = wintypes.DWORD()
    thread = user32.GetWindowThreadProcessId(window, ctypes.byref(process))
    info = GUITHREADINFO(cbSize=ctypes.sizeof(GUITHREADINFO))
    if not window or not user32.GetGUIThreadInfo(thread, ctypes.byref(info)):
        return process.value, window or 0, False
    return process.value, info.hwndFocus or window, bool(info.hwndCaret)


def _is_terminal() -> bool:
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(user32.GetForegroundWindow(), name, len(name))
    return name.value in TERMINALS


class TypingGuard:
    """Answers "is the player typing in another program right now?"

    The program in front has to answer, and it may be frozen, so the question
    is asked on a separate thread and only waited for briefly.
    """

    def __init__(self) -> None:
        self._questions: queue.Queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="typing", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._questions.put(None)

    def typing(self) -> bool:
        process, _, caret = _focus()
        if process == os.getpid():
            return False  # the app knows its own text boxes
        if caret or _is_terminal():
            return True
        answer: queue.Queue = queue.Queue()
        self._questions.put(answer)
        try:
            return answer.get(timeout=ANSWER_SECONDS)
        except queue.Empty:
            return True  # can't tell: a missed skip beats an unwanted one

    def _run(self) -> None:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx(None, 0)
        self._oleacc = ctypes.WinDLL("oleacc")
        self._iaccessible = GUID("{618736E0-3C3D-11CF-810C-00AA00389B71}")
        self._automation = ctypes.c_void_p()
        ole32.CoCreateInstance(
            ctypes.byref(GUID("{FF48DBA4-60EF-4201-AA87-54103EEF594E}")),
            None,
            1,  # in-process
            ctypes.byref(GUID("{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}")),
            ctypes.byref(self._automation),
        )
        asked: set[int] = set()
        while (answer := self._questions.get()) is not None:
            try:
                typing = self._has_caret() or self._in_text_field()
                window = _focus()[1]
                if not typing and window not in asked:
                    asked.add(window)
                    time.sleep(WAKE_SECONDS)
                    typing = self._has_caret() or self._in_text_field()
                answer.put(typing)
            except Exception:
                traceback.print_exc()
                answer.put(False)

    def _has_caret(self) -> bool:
        """Browsers and apps built on them (Discord, Slack...) report a caret here."""
        caret = ctypes.c_void_p()
        self._oleacc.AccessibleObjectFromWindow(
            wintypes.HWND(_focus()[1]),
            wintypes.DWORD(OBJID_CARET),
            ctypes.byref(self._iaccessible),
            ctypes.byref(caret),
        )
        if not caret:
            return False
        try:
            box = [ctypes.c_long() for _ in range(4)]
            itself = VARIANT(vt=3)
            types = (ctypes.POINTER(ctypes.c_long),) * 4 + (VARIANT,)
            failed = _call(caret, ACC_LOCATION, types, *map(ctypes.byref, box), itself)
            return not failed and box[3].value > 0
        finally:
            _call(caret, RELEASE, ())

    def _in_text_field(self) -> bool:
        if not self._automation:
            return False
        element = ctypes.c_void_p()
        out = ctypes.POINTER(ctypes.c_void_p)
        _call(self._automation, GET_FOCUSED_ELEMENT, (out,), ctypes.byref(element))
        if not element:
            return False
        try:
            return self._editable(element)
        finally:
            _call(element, RELEASE, ())

    @staticmethod
    def _editable(element: ctypes.c_void_p) -> bool:
        kind = ctypes.c_int()
        _call(element, GET_CONTROL_TYPE, (ctypes.POINTER(ctypes.c_int),), ctypes.byref(kind))
        if kind.value not in (EDIT, DOCUMENT):
            return False
        value = VARIANT()
        types = (ctypes.c_int, ctypes.POINTER(VARIANT))
        _call(element, GET_PROPERTY, types, VALUE_IS_READ_ONLY, ctypes.byref(value))
        read_only = value.vt == VT_BOOL and value.value & 0xFFFF
        return not read_only  # web pages are read-only documents
