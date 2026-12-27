"""Says so when Windows won't open a part of Musync, and can still update it.

Smart App Control only opens program files that are signed, or that Microsoft
knows well. All of ours are, but Microsoft can change its mind about one. So
this uses nothing except Python itself, which is signed.
"""

from __future__ import annotations

import ctypes
import sys
import traceback
from pathlib import Path

from . import paths, updates

# Windows' error numbers. It words them in the player's own language.
REFUSED = (4551, 4556, 4557, 4558, 4580, 4582)
COULD_NOT_CHECK = (4559, 4581)  # that takes the internet

# Message boxes
OK, YES_NO, RETRY_CANCEL, WARNING, IN_FRONT = 0x0, 0x4, 0x5, 0x30, 0x10000
RETRY, YES = 4, 6


def handle(error: ImportError) -> bool:
    """Tell the player what's wrong. True if Musync should try to open once more."""
    offline = _is_one_of(COULD_NOT_CHECK, error)
    if not offline and not _is_one_of(REFUSED, error):
        raise error
    if "--quit" in sys.argv:
        return False  # the installer is waiting, and there's nothing to close
    paths.prepare()
    traceback.print_exception(error)
    part = Path(error.path or "").name or error.name
    if offline:
        return RETRY == _say(
            "Windows didn't let Musync open.\n\n"
            "Smart App Control, a part of Windows Security, wants to check one of its files "
            f"first and needs the internet for that: {part}\n\nConnect, then try again.",
            RETRY_CANCEL,
        )
    if YES == _say(
        "Windows didn't let Musync open.\n\n"
        "Smart App Control, a part of Windows Security, doesn't trust one of its files: "
        f"{part}\n\n"
        "Look for a newer version of Musync? If there is one, it installs and opens by "
        "itself, which can take a minute.",
        YES_NO,
    ):
        _update()
    return False


def _is_one_of(numbers: tuple[int, ...], error: ImportError) -> bool:
    return any(ctypes.FormatError(number) in str(error) for number in numbers)


def _update() -> None:
    try:
        pending = updates.Pending()
        if updates.look(updates.SOURCE_FILE.read_text(encoding="utf-8").strip(), pending):
            pending.install(background=False)
        else:
            _say(
                "This is already the newest version.\n\n"
                "Windows may still let it open in a few days, once Microsoft knows it better.",
                OK,
            )
    except Exception as problem:  # offline, GitHub down, or the installer is blocked too
        traceback.print_exc()
        _say(f"Musync couldn't be updated.\n\n{problem}", OK)


def _say(text: str, buttons: int) -> int:
    """Windows' own message box. Returns the button that was pressed."""
    front = 0 if "--background" in sys.argv else IN_FRONT
    return ctypes.WinDLL("user32").MessageBoxW(None, text, "Musync", buttons | WARNING | front)
