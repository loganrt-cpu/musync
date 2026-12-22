"""Where things live: next to the source, or in the user's profile once installed."""

from __future__ import annotations

import os
import sys
from pathlib import Path

INSTALLED = bool(getattr(sys, "frozen", False))  # set by PyInstaller

if INSTALLED:
    APP_DIR = Path(sys.executable).resolve().parent
    DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "RL Music Overlay"
else:
    APP_DIR = DATA_DIR = Path(__file__).resolve().parent.parent

EXTENSION_DIR = APP_DIR / "browser_extension"


def prepare() -> None:
    """Make the data folder, and keep errors from this run in a file there."""
    if not INSTALLED:
        return
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if sys.stderr is None:  # windowed programs have nowhere to print
            log = open(DATA_DIR / "log.txt", "w", encoding="utf-8", buffering=1)
            sys.stderr = sys.stdout = log
    except OSError:
        pass  # another copy has it open; run without a log
