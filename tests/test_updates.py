import hashlib
import io
import json
import time
from dataclasses import replace
from pathlib import Path

import pytest

from musync import __version__, updates
from musync.config import Config

DATA = b"new version"
SHA = hashlib.sha256(DATA).hexdigest()
URL = f"https://github.com/someone/app/releases/download/v99.0.0/{updates.ASSET}"


def release(**changes):
    asset = {"name": updates.ASSET, "browser_download_url": URL, "digest": f"sha256:{SHA}"}
    return {"tag_name": "v99.0.0", "assets": [asset | changes.pop("asset", {})], **changes}


def test_older_copies_can_still_update():
    """2.1 looks for the installer under the app's old name."""
    workflow = (Path(__file__).parent.parent / ".github/workflows/release.yml").read_text()
    publish = next(line for line in workflow.splitlines() if "gh release create" in line)
    assert "RL-Music-Overlay-Setup.exe" in publish and updates.ASSET in publish


def test_the_installer_can_turn_updates_off():
    settings = Path(__file__).parent.parent / "packaging/no_updates.json"
    config = Config.from_dict(json.loads(settings.read_text()))
    assert config == replace(Config(), auto_update=False)


def test_versions_compare_as_numbers():
    assert updates.is_newer("v2.10.0", "2.9.9") and not updates.is_newer("2.1.0", "2.1.0")
    assert not updates.is_newer("2.0.9", "2.1.0") and not updates.is_newer("latest", "2.1.0")


def test_only_complete_newer_releases_are_used():
    assert updates.pick(release()) == ("99.0.0", URL, SHA)
    for bad in (
        release(tag_name="v" + __version__),
        release(prerelease=True),
        release(draft=True),
        release(assets=[]),
        release(asset={"digest": None}),
        release(asset={"name": "other.exe"}),
        release(asset={"browser_download_url": "https://example.com/x.exe"}),
    ):
        assert updates.pick(bad) is None


def test_download_is_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "_open", lambda url: io.BytesIO(DATA))
    pending = updates.Pending(tmp_path)
    with pytest.raises(ValueError):
        pending.download("99.0.0", URL, "0" * 64)
    assert pending.ready() is None and not list(tmp_path.glob("*.part"))
    pending.download("99.0.0", URL, SHA)
    assert pending.ready()["version"] == "99.0.0"
    (tmp_path / updates.ASSET).write_bytes(b"tampered")
    assert pending.ready() is None


def test_update_at_launch():
    from types import SimpleNamespace

    from musync.app import LAUNCH_SECONDS, App

    def installs(untried=True, age=5.0, party=False, game=False, recording=None, auto=True):
        done = []
        app = SimpleNamespace(
            _opened=time.monotonic() - age, _in_party=party, _in_game=lambda: game,
            _update=lambda: done.append(True), config=SimpleNamespace(auto_update=auto),
            window=SimpleNamespace(
                show_update=lambda version: None, controls=SimpleNamespace(recording=recording)
            ),
        )  # fmt: skip
        App._on_update(app, "99.0.0", untried)
        return bool(done)

    assert installs()
    assert not installs(untried=False)  # it failed before
    assert not installs(age=LAUNCH_SECONDS + 1)
    assert not installs(party=True) and not installs(game=True) and not installs(auto=False)


def test_check_tells_whether_it_was_tried(tmp_path, monkeypatch):
    answer = json.dumps(release()).encode()
    monkeypatch.setattr(updates, "_open", lambda url: io.BytesIO(answer if "api." in url else DATA))
    monkeypatch.setattr(updates.subprocess, "Popen", lambda args, **_: None)
    seen = []
    updater = updates.Updater(True, lambda version, untried: seen.append((version, untried)))
    updater._pending = updates.Pending(tmp_path)
    updater.check("someone/app")
    assert updater.install()
    updater.check("someone/app")
    assert seen == [("99.0.0", True), ("99.0.0", False)]


def test_update_is_tried_once_then_cleaned_up(tmp_path, monkeypatch):
    monkeypatch.setattr(updates, "_open", lambda url: io.BytesIO(DATA))
    monkeypatch.setattr(updates, "INSTALLED", True)
    monkeypatch.setattr(updates, "FOLDER", tmp_path)
    monkeypatch.setattr(updates.Pending.__init__, "__defaults__", (tmp_path,))
    started = []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda args, **_: started.append(args))
    updates.Pending().download("99.0.0", URL, SHA)
    assert not updates.install_at_start(enabled=False, background=False)
    assert updates.install_at_start(enabled=True, background=True)
    assert started[0][0].endswith(updates.ASSET) and "/REOPEN=background" in started[0]
    assert not updates.install_at_start(enabled=True, background=False)  # it failed: don't loop
    updates.Pending().write({"version": __version__, "sha256": SHA, "tried": True})
    updates.install_at_start(enabled=True, background=False)
    assert not list(tmp_path.iterdir()) and len(started) == 1
