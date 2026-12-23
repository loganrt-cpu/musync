"""Finds browsers our extension works in, and opens them."""

from __future__ import annotations

import os
import winreg
from dataclasses import dataclass

APP_PATHS = r"Software\Microsoft\Windows\CurrentVersion\App Paths"
DEFAULT = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
# Name, program, extensions page, how Windows names it as the default browser
KNOWN = (
    ("Chrome", "chrome.exe", "chrome://extensions", "ChromeHTML"),
    ("Edge", "msedge.exe", "edge://extensions", "MSEdgeHTM"),
    ("Brave", "brave.exe", "brave://extensions", "BraveHTML"),
    ("Opera", "opera.exe", "opera://extensions", "Opera"),
    ("Vivaldi", "vivaldi.exe", "vivaldi://extensions", "VivaldiHTM"),
)


@dataclass(frozen=True)
class Browser:
    name: str
    program: str
    page: str  # address of its extensions page

    def open(self) -> bool:
        """Open a window. Browsers refuse to be sent to their extensions page."""
        try:
            os.startfile(self.program)
        except OSError:
            return False
        return True


def _read(root, key: str, value: str = "") -> str:
    try:
        with winreg.OpenKey(root, key) as opened:
            return str(winreg.QueryValueEx(opened, value)[0])
    except OSError:
        return ""


def installed() -> list[Browser]:
    """Installed browsers, the default one first."""
    default = _read(winreg.HKEY_CURRENT_USER, DEFAULT, "ProgId")
    found = []
    for name, exe, page, prog_id in KNOWN:
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            program = _read(root, rf"{APP_PATHS}\{exe}").strip('"')
            if program and os.path.isfile(program):
                found.append((not default.startswith(prog_id), Browser(name, program, page)))
                break
    return [browser for _, browser in sorted(found, key=lambda pair: pair[0])]
