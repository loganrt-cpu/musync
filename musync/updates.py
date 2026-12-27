"""Keeps an installed copy up to date from the project's GitHub releases.

The app looks for a new version as it opens and installs it right away. One
found later is installed at the next start, or when the player clicks "Restart
to update". It never interrupts a match or a party. Copies run from source don't update themselves.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import traceback
import urllib.request
from collections.abc import Callable
from pathlib import Path

from . import __version__
from .paths import APP_DIR, DATA_DIR, INSTALLED

ASSET = "Musync-Setup.exe"
SOURCE_FILE = APP_DIR / "update_source.txt"  # "owner/repo", written by the build
FOLDER = DATA_DIR / "updates"
CHECK_SECONDS = 6 * 60 * 60
MAX_BYTES = 300_000_000


def parse_version(text: str) -> tuple[int, int, int] | None:
    match = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})", text.strip())
    return tuple(int(n) for n in match.groups()) if match else None


def is_newer(version: str, than: str = __version__) -> bool:
    new, old = parse_version(version), parse_version(than)
    return bool(new and old and new > old)


def pick(release: dict) -> tuple[str, str, str] | None:
    """(version, address, sha256) of a release's installer, if it's usable."""
    version = str(release.get("tag_name", ""))
    if release.get("draft") or release.get("prerelease") or not is_newer(version):
        return None
    for asset in release.get("assets") or []:
        digest = str(asset.get("digest") or "")
        url = str(asset.get("browser_download_url") or "")
        if asset.get("name") == ASSET and url.startswith("https://github.com/"):
            if re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                return version.removeprefix("v"), url, digest.removeprefix("sha256:")
    return None


def _open(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "Musync"})
    return urllib.request.urlopen(request, timeout=30)


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


class Pending:
    """The downloaded update, remembered between runs."""

    def __init__(self, folder: Path = FOLDER) -> None:
        self.folder = folder
        self._note = folder / "update.json"

    def read(self) -> dict | None:
        try:
            note = json.loads(self._note.read_text(encoding="utf-8"))
            return note if isinstance(note, dict) else None
        except (OSError, ValueError):
            return None

    def write(self, note: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = self._note.with_suffix(".tmp")
        temporary.write_text(json.dumps(note), encoding="utf-8")
        os.replace(temporary, self._note)

    def ready(self) -> dict | None:
        """The update, if it's newer than this copy and intact."""
        note = self.read()
        if not note or not is_newer(str(note.get("version", ""))):
            return None
        path = self.folder / ASSET
        return note if path.is_file() and _sha256(path) == note.get("sha256") else None

    def download(self, version: str, url: str, sha256: str) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        part, size = self.folder / "download.part", 0
        with _open(url) as response, part.open("wb") as file:
            while chunk := response.read(1 << 18):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("update is too large")
                file.write(chunk)
        if _sha256(part) != sha256:
            part.unlink()
            raise ValueError("update was damaged on the way")
        os.replace(part, self.folder / ASSET)
        self.write({"version": version, "sha256": sha256, "tried": False})

    def clean(self) -> None:
        """Remove what's left of an update that has been installed."""
        note = self.read()
        if note and not is_newer(str(note.get("version", ""))):
            for name in (ASSET, "download.part", "update.json"):
                (self.folder / name).unlink(missing_ok=True)

    def install(self, background: bool) -> bool:
        """Start the installer. It closes this app and opens the new version."""
        note = self.ready()
        if note is None:
            return False
        # Noted first: if installing fails, the next start mustn't try again.
        self.write({**note, "tried": True})
        reopen = "background" if background else "window"
        subprocess.Popen(
            [
                str(self.folder / ASSET), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                f"/REOPEN={reopen}",
            ],
            close_fds=True,
            env=_clean_environment(),
        )  # fmt: skip
        return True


def _clean_environment() -> dict[str, str]:
    """Without PyInstaller's own variables, which would confuse the new copy."""
    return {k: v for k, v in os.environ.items() if not k.startswith(("_PYI", "_MEI"))}


def install_at_start(enabled: bool, background: bool) -> bool:
    """Install a waiting update before the app opens. True if it's under way."""
    if not INSTALLED:
        return False
    try:
        pending = Pending()
        pending.clean()
        note = pending.read()
        return bool(enabled and note and not note.get("tried") and pending.install(background))
    except Exception:
        traceback.print_exc()
        return False


def look(repository: str, pending: Pending) -> dict | None:
    """Download what's newer than this copy. Returns the update that can be installed."""
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository):
        return None
    with _open(f"https://api.github.com/repos/{repository}/releases/latest") as response:
        found = pick(json.loads(response.read(2_000_000)))
    if found:
        have = pending.ready()
        if not have or have["version"] != found[0]:
            pending.download(*found)
    return pending.ready()


class Updater:
    def __init__(self, enabled: bool, ready: Callable[[str, bool], None]) -> None:
        """`ready` is told, on another thread, which version can be installed now, and
        whether that hasn't been tried yet."""
        self._enabled = enabled
        self._ready = ready
        self._pending = Pending()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, name="updates", daemon=True)

    def start(self) -> None:
        if INSTALLED and SOURCE_FILE.is_file():
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def set_enabled(self, enabled: bool) -> None:
        if enabled != self._enabled:
            self._enabled = enabled
            self._wake.set()

    def install(self, background: bool = False) -> bool:
        try:
            return self._pending.install(background)
        except OSError:
            traceback.print_exc()
            return False

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            if self._enabled:
                try:
                    self.check(SOURCE_FILE.read_text(encoding="utf-8").strip())
                except Exception as error:  # offline, GitHub down...
                    print(f"Update check failed: {error}")
            self._wake.wait(CHECK_SECONDS)

    def check(self, repository: str) -> None:
        if note := look(repository, self._pending):
            self._ready(note["version"], not note.get("tried"))
