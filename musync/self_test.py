"""`--self-test FILE`: checks that a packaged copy has everything it needs.

Shows nothing on screen, changes no settings and doesn't touch the music.
"""

from __future__ import annotations

import asyncio
import re
import threading
import traceback
from pathlib import Path
from urllib.parse import unquote


def _media() -> str:
    from .media import MediaController

    media, answers = MediaController(), []

    def read() -> None:
        asyncio.run(media._read_track())
        answers.append(True)

    # On a thread of its own, like the app: reading covers can hang on the window's.
    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    thread.join(20)
    assert answers, "no answer"
    return "Windows media controls answer"


def _controller() -> str:
    """Presses a button on a simulated controller, which only this program sees."""
    import ctypes

    from .controller import SDL_BUTTONS, ControllerReader, pygame, sdl_controller

    sdl = ctypes.CDLL(Path(pygame.__file__).with_name("SDL2.dll"))  # the copy pygame uses
    sdl.SDL_JoystickOpen.restype = ctypes.c_void_p
    sdl.SDL_JoystickSetVirtualButton.argtypes = ctypes.c_void_p, ctypes.c_int, ctypes.c_uint8

    pygame.display.init()
    sdl_controller.init()
    count = sdl_controller.get_count()
    index = sdl.SDL_JoystickAttachVirtual(1, 6, len(SDL_BUTTONS), 0)  # 1: a gamepad
    pad = sdl_controller.Controller(index)
    sdl.SDL_JoystickSetVirtualButton(sdl.SDL_JoystickOpen(index), SDL_BUTTONS.index("rb"), 1)
    pygame.event.pump()
    pressed = ControllerReader._read(pad)
    sdl_controller.quit()
    pygame.quit()
    assert pressed == {"rb"}, pressed
    version = ".".join(map(str, pygame.get_sdl_version()))
    return f"SDL {version} reads buttons, {count} real controller(s)"


def _party() -> str:
    import ssl

    import paho.mqtt.client  # noqa: F401

    from .party.protocol import Sealer, new_code

    sealer = Sealer(new_code())
    assert sealer.open(sealer.seal({"ok": 1})) == {"ok": 1}
    return f"encryption works, {len(ssl.create_default_context().get_ca_certs())} certificates"


def _browser_link() -> str:
    import json

    from websockets.asyncio.server import serve

    from .paths import EXTENSION_DIR

    async def listen():
        async with serve(lambda _: None, "127.0.0.1", 0):
            pass

    asyncio.run(listen())
    manifest = json.loads((EXTENSION_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert (EXTENSION_DIR / "background.js").is_file()
    return f"extension {manifest['version']} in {EXTENSION_DIR}"


def _secrets() -> str:
    from .win32 import protect, unprotect

    assert unprotect(protect(b"x")) == b"x"
    return "Windows encryption works"


def _typing() -> str:
    from .typing_guard import TypingGuard

    guard = TypingGuard()
    guard.start()
    guard.typing()
    guard.stop()
    return "answers"


def _covers() -> str:
    from PyQt6.QtNetwork import QSslSocket

    from . import covers  # noqa: F401

    assert QSslSocket.supportsSsl(), "covers can't be downloaded"
    return QSslSocket.activeBackend()


def _licenses() -> str:
    from .about import LIBRARIES, TABS
    from .paths import APP_DIR

    texts = {name: (APP_DIR / name).read_text(encoding="utf-8") for name in TABS.values()}
    libraries = re.findall(r"\]\(([^:)]+)\)", texts[LIBRARIES])
    for name in libraries:
        assert (APP_DIR / "licenses" / unquote(name)).stat().st_size, name
    assert "## Versions" in texts[LIBRARIES], "the build adds these"
    return f"for {len(libraries)} libraries, and the app's own"


def _window() -> str:
    from PyQt6.QtGui import QImageReader

    from . import icons
    from .about import AboutDialog, PolicyDialog
    from .config import Config
    from .main_window import PAGES, MainWindow
    from .setup_dialog import SetupDialog

    window = MainWindow(Config())
    for page in PAGES:
        window.open(page)
        assert not window.grab().isNull()
    assert not SetupDialog(window).grab().isNull()
    assert not AboutDialog(window).grab().isNull()
    policy = PolicyDialog()
    assert not policy.grab().isNull()
    assert "Last updated" in policy.text.toPlainText()
    image = icons.pixmap("home", "#ff0000").toImage()
    drawn = (image.pixelColor(x, y).alpha() for x in range(image.width()) for y in range(image.height()))
    assert any(drawn), "icons are blank"
    formats = {bytes(f).decode() for f in QImageReader.supportedImageFormats()}
    assert {"png", "jpg", "webp"} <= formats, formats
    return f"{len(PAGES)} pages draw"


def run(output: str) -> int:
    lines, failed = [], 0
    for check in (
        _media, _controller, _party, _browser_link, _secrets, _typing, _covers, _licenses, _window,
    ):  # fmt: skip
        name = check.__name__.strip("_")
        try:
            lines.append(f"ok    {name}: {check()}")
        except Exception:
            failed += 1
            lines.append(f"FAIL  {name}: {traceback.format_exc()}")
    Path(output).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if failed else 0
