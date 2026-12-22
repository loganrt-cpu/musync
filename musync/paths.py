"""Where things live: next to the source, or in the user's profile once installed."""

from __future__ import annotations

import os
import sys
from pathlib import Path

INSTALLED = bool(getattr(sys, "frozen", False))  # set by PyInstaller

if INSTALLED:
    APP_DIR = Path(sys.executable).resolve().parent
    _PROFILE = Path(os.environ.get("APPDATA") or Path.home())
    DATA_DIR = _PROFILE / "Musync"
    OLD_DATA_DIR = _PROFILE / "RL Music Overlay"  # the app's name up to 2.1
else:
    APP_DIR = DATA_DIR = Path(__file__).resolve().parent.parent

EXTENSION_DIR = APP_DIR / "browser_extension"


def adopt(old: Path, new: Path) -> None:
    """Bring settings along from the folder used under the app's old name."""
    if not old.is_dir():
        return
    for name in ("config.json", "spotify_token.bin"):
        if (old / name).is_file() and not (new / name).exists():
            os.replace(old / name, new / name)
    # The rest was made by the app and is of no use any more. The installer that
    # is updating us may still be running from here; then the next start does it.
    for leftover in (old / "log.txt", *(old / "updates").glob("*")):
        leftover.unlink(missing_ok=True)
    for folder in (old / "updates", old):
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()


def prepare() -> None:
    """Make the data folder, and keep errors from this run in a file there."""
    if not INSTALLED:
        return
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        try:
            adopt(OLD_DATA_DIR, DATA_DIR)
        except OSError:
            pass  # still in use; try again next time
        if sys.stderr is None:  # windowed programs have nowhere to print
            log = open(DATA_DIR / "log.txt", "w", encoding="utf-8", buffering=1)
            sys.stderr = sys.stdout = log
    except OSError:
        pass  # another copy has it open; run without a log
