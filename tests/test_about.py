"""The licenses and the privacy policy: complete, true, and readable in the app."""

import hashlib
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import packages_distributions
from pathlib import Path
from threading import Thread

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QPushButton

from musync import about
from musync.config import Config
from musync.party.matching import COVER_HOSTS

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packaging"))

from add_licenses import PACKAGES, covered, dead, plain, uncovered  # noqa: E402

POLICY = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")


def test_the_license_is_the_gpl_word_for_word():
    text = (ROOT / "LICENSE.txt").read_text(encoding="utf-8")
    official = "3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986"
    assert hashlib.sha256(text.encode()).hexdigest() == official


def libraries(file):
    names = re.findall(r"^[\w.-]+", (ROOT / file).read_text(), re.M)
    return {name.lower().replace("_", "-") for name in names}


def test_every_library_we_use_has_a_license():
    needed = libraries("requirements.txt")
    assert len(needed) >= 5
    modules = {
        module
        for module, owners in packages_distributions().items()
        if needed & {owner.lower().replace("_", "-") for owner in owners}
    }
    assert {"PySide6", "pygame", "winrt"} <= modules
    # Of pygame, only SDL2.dll is in the app. Shiboken is shiboken6, which PySide6 brings.
    assert not uncovered(modules - {"pygame", "Shiboken"}, covered())
    # The build says where to get each one's source; some come in several packages.
    listed = {name.lower().split("-")[0] for name in ("PySide6", *PACKAGES)}
    assert {name.split("-")[0] for name in needed} - listed == {"pygame"}


def test_the_installer_never_gets_a_version_nobody_tried():
    file = "packaging/constraints.txt"
    assert libraries("requirements.txt") <= libraries(file)
    exact = re.findall(r"^[\w.-]+==[\d.]+$", (ROOT / file).read_text(), re.M)
    assert len(exact) == len(libraries(file))
    build = (ROOT / "packaging/build.ps1").read_text()
    tests = (ROOT / ".github/workflows/release.yml").read_text()
    for commands in (build, tests):
        lines = [line for line in commands.splitlines() if "-r requirements.txt" in line]
        assert lines and all("constraints.txt" in line for line in lines)


def test_a_library_without_a_license_is_noticed():
    fine = {"json", "_ssl.pyd", "musync", "PySide6/plugins/tls/qschannelbackend.dll", "SDL2.dll"}
    new = {"requests", "libnew-1.dll", "_new.cp314-win_amd64.pyd", "numpy/core.pyd"}
    # app.spec leaves these out, so their licenses aren't here either.
    left_out = {"SDL2_mixer.dll", "pygame/freetype.dll", "libcrypto-3-x64.dll"}
    assert uncovered(fine | new | left_out, covered()) == sorted(new | left_out)


def test_a_dead_link_is_noticed():
    class Site(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(int(self.path[1:]))
            self.end_headers()

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Site) as site:
        Thread(target=site.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{site.server_port}"
        links = [f"{address}/{status}" for status in (200, 404, 403, 503)]
        assert dead(links) == [f"{address}/404"]
        site.shutdown()
    assert dead(links) == []  # nobody answers now, which doesn't say they're wrong


def test_the_list_of_libraries_matches_the_texts():
    linked = re.findall(r"\]\((.+?)\)", (ROOT / about.LIBRARIES).read_text(encoding="utf-8"))
    texts = {file.name.replace(" ", "%20") for file in (ROOT / "licenses").glob("*.txt")}
    assert set(linked) == texts and len(linked) == len(texts)


def test_the_policy_names_everyone_we_contact():
    """If this fails, PRIVACY.md has to say what the new address is for."""
    contacted = {
        "api.github.com": "GitHub",
        "github.com": "GitHub",
        "broker.hivemq.com": "HiveMQ",
        "accounts.spotify.com": "Spotify",
        "api.spotify.com": "Spotify",
        "i.ytimg.com": "YouTube",
        "music.youtube.com": "music.youtube.com",
        "soundcloud.com": "soundcloud.com",
        "music.apple.com": "music.apple.com",
    }
    files = [*(ROOT / "musync").rglob("*.py"), *(ROOT / "browser_extension").glob("*.js*")]
    code = "\n".join(file.read_text(encoding="utf-8") for file in files)
    found = set(re.findall(r"(?:https?|wss?)://([\w.-]+\.\w+)", code)) - {"127.0.0.1", "www.w3.org"}
    found.add(Config().party_broker.partition(":")[0])
    assert found == set(contacted)
    assert all(name in POLICY for name in contacted.values())
    # YouTube, Spotify, SoundCloud and Apple
    assert COVER_HOSTS.pattern.count("|") == 3


def test_the_installer_shows_the_policy_without_markup():
    text = plain(POLICY)
    assert text.startswith("Privacy policy\n\nLast updated: ")
    assert not re.search(r"\*\*|`|\]\(|^#|^ ", text, re.M)
    assert "loganrt-cpu (https://github.com/loganrt-cpu), receives" in text
    assert "- What's playing: Windows tells it" in text


@pytest.fixture
def dialog(window, monkeypatch):
    opened = []
    monkeypatch.setattr(
        about.QDesktopServices, "openUrl", lambda url: opened.append(url.toString())
    )
    dialog = about.AboutDialog(window)
    dialog.opened = opened
    return dialog


def click(dialog, text):
    next(b for b in dialog.findChildren(QPushButton) if b.text() == text).click()


def test_about_shows_every_text(dialog):
    assert "GNU GENERAL PUBLIC LICENSE" in dialog.text.toPlainText()
    click(dialog, "Privacy policy")
    assert dialog.text.toPlainText().startswith("Privacy policy")
    for file in (ROOT / "licenses").glob("*.txt"):
        click(dialog, "Libraries")
        assert "Musync is built with these" in dialog.text.toPlainText()
        assert dialog._back.isHidden()
        dialog.text.anchorClicked.emit(QUrl(file.name.replace(" ", "%20")))
        assert dialog.text.toPlainText().startswith(file.stem)
        assert not dialog._back.isHidden()
    click(dialog, "Back to the list")
    assert "Musync is built with these" in dialog.text.toPlainText()
    assert not dialog.opened


def test_about_opens_web_pages_in_the_browser(dialog):
    dialog.text.anchorClicked.emit(QUrl("https://www.qt.io/"))
    click(dialog, "Source code on GitHub")
    assert dialog.opened == ["https://www.qt.io/", about.PROJECT]


def test_about_survives_a_missing_file(dialog, monkeypatch, tmp_path):
    monkeypatch.setattr(about, "APP_DIR", tmp_path)
    click(dialog, "Privacy policy")
    assert about.PROJECT in dialog.text.toPlainText()
