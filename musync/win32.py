"""The few Win32 calls we need.

Only window titles and positions are read. The game's process is never opened,
read, hooked or injected into.
"""

from __future__ import annotations

import ctypes
import os
import weakref
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.SetWindowPos.argtypes = (
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT,
)  # fmt: skip
user32.keybd_event.argtypes = (wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t)


user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
user32.GetAsyncKeyState.restype = ctypes.c_short


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(MONITORINFO))

MONITOR_DEFAULTTONEAREST = 2
GWL_STYLE, WS_CAPTION = -16, 0xC00000
# Things that fill the screen without being a game: the desktop, the Alt+Tab
# view, slide shows, and browsers (and apps built on them) in full screen.
NOT_GAMES = {
    "Progman", "WorkerW", "XamlExplorerHostIslandWindow", "MultitaskingViewFrame",
    "ForegroundStaging", "screenClass", "Chrome_WidgetWin_1", "MozillaWindowClass",
}  # fmt: skip
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x1, 0x2, 0x10
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP = 0x1, 0x2
MEDIA_KEYS = {"next": 0xB0, "previous": 0xB1, "play_pause": 0xB3}


def window_title(hwnd: int | None) -> str:
    title = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, title, len(title))
    return title.value


def foreground_title() -> str:
    return window_title(user32.GetForegroundWindow())


def music_windows() -> list[str]:
    """Titles of open windows that mention YouTube Music or SoundCloud."""
    titles: list[str] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            title = window_title(hwnd)
            if "YouTube Music" in title or "SoundCloud" in title:
                titles.append(title)
        return True

    user32.EnumWindows(look, 0)
    return titles


def game_in_front(windowed_title: str = "") -> int | None:
    """Handle of the foreground window if it looks like a game.

    That's one that fills its monitor without a title bar, or whose title
    starts with `windowed_title`.
    """
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    process = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process))
    if process.value == os.getpid():
        return None
    if windowed_title and foreground_title().lower().startswith(windowed_title.lower()):
        return hwnd
    return hwnd if _fills_monitor(hwnd) and _class_name(hwnd) not in NOT_GAMES else None


def _class_name(hwnd: int) -> str:
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, name, len(name))
    return name.value


def _fills_monitor(hwnd: int) -> bool:
    if user32.GetWindowLongW(hwnd, GWL_STYLE) & WS_CAPTION == WS_CAPTION:
        return False
    window, screen = wintypes.RECT(), _monitor_rect(hwnd)
    if screen is None or not user32.GetWindowRect(hwnd, ctypes.byref(window)):
        return False
    return (
        window.left <= screen.left
        and window.top <= screen.top
        and window.right >= screen.right
        and window.bottom >= screen.bottom
    )


def key_down(virtual_key: int) -> bool:
    return user32.GetAsyncKeyState(virtual_key) < 0  # top bit: down right now


def dark_title_bar(hwnd: int, red: int, green: int, blue: int) -> None:
    """Colour a window's title bar. Older Windows versions just ignore this."""
    dwm = ctypes.WinDLL("dwmapi")
    for attribute, value in ((20, 1), (35, red | green << 8 | blue << 16)):
        data = ctypes.c_int(value)
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attribute, ctypes.byref(data), 4)


def _monitor_rect(hwnd: int) -> wintypes.RECT | None:
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    monitor = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    return info.rcMonitor if user32.GetMonitorInfoW(monitor, ctypes.byref(info)) else None


def monitor_origin(hwnd: int) -> tuple[int, int] | None:
    """Top-left corner, in physical pixels, of the monitor showing `hwnd`."""
    screen = _monitor_rect(hwnd)
    return (screen.left, screen.top) if screen else None


def keep_on_top(hwnd: int) -> None:
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _crypt(function: str, data: bytes) -> bytes:
    source = DATA_BLOB(len(data), ctypes.cast(ctypes.c_char_p(data), ctypes.POINTER(ctypes.c_char)))
    result = DATA_BLOB()
    call = getattr(ctypes.WinDLL("crypt32", use_last_error=True), function)
    if not call(ctypes.byref(source), None, None, None, None, 0, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        ctypes.WinDLL("kernel32").LocalFree(ctypes.cast(result.pbData, ctypes.c_void_p))


def protect(data: bytes) -> bytes:
    """Encrypt so that only this Windows user can read it back."""
    return _crypt("CryptProtectData", data)


def unprotect(data: bytes) -> bytes:
    return _crypt("CryptUnprotectData", data)


class Aes:
    """AES in CBC mode with padding, as Windows does it."""

    CBC = ctypes.c_void_p(0x1A1)  # BCRYPT_AES_CBC_ALG_HANDLE
    PADDING = 1

    def __init__(self, key: bytes) -> None:
        self._bcrypt = ctypes.WinDLL("bcrypt")
        self._key = ctypes.c_void_p()
        self._check(
            self._bcrypt.BCryptGenerateSymmetricKey(
                self.CBC, ctypes.byref(self._key), None, 0, key, len(key), 0
            )
        )
        weakref.finalize(self, self._bcrypt.BCryptDestroyKey, self._key)

    def encrypt(self, data: bytes, start: bytes) -> bytes:
        return self._run(self._bcrypt.BCryptEncrypt, data, start)

    def decrypt(self, data: bytes, start: bytes) -> bytes:
        return self._run(self._bcrypt.BCryptDecrypt, data, start)

    def _run(self, function, data: bytes, start: bytes) -> bytes:
        start = ctypes.create_string_buffer(start, 16)  # Windows writes into it
        result, size = ctypes.create_string_buffer(len(data) + 16), wintypes.ULONG()
        self._check(
            function(
                self._key, data, len(data), None, start, 16,
                result, len(result), ctypes.byref(size), self.PADDING,
            )  # fmt: skip
        )
        return result.raw[: size.value]

    @staticmethod
    def _check(status: int) -> None:
        if status:
            raise OSError(f"Windows' encryption failed (0x{status & 0xFFFFFFFF:08X})")


def press_media_key(action: str) -> None:
    key = MEDIA_KEYS[action]
    user32.keybd_event(key, 0, KEYEVENTF_EXTENDEDKEY, 0)
    user32.keybd_event(key, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
