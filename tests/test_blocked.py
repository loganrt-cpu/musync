"""When Windows won't open a part of Musync, it says so, and it can still update."""

import ctypes
import hashlib
import io
import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from musync import blocked, updates
from musync.blocked import OK, RETRY, RETRY_CANCEL, YES, YES_NO

ROOT = Path(__file__).resolve().parent.parent
NO = CANCEL = 0
UNKNOWN, HARMFUL, OFFLINE = 4551, 4556, 4559
SETUP = b"the newer version's installer"


def refused(number: int) -> ImportError:
    """What Python raises, in whatever language this Windows speaks."""
    reason = ctypes.FormatError(number)
    if reason == "<no description>":
        pytest.skip("this Windows is older than Smart App Control")
    return ImportError(
        f"DLL load failed while importing QtWidgets: {reason}",
        name="QtWidgets",
        path=r"C:\Musync\_internal\PySide6\QtWidgets.pyd",
    )


@pytest.fixture
def boxes(monkeypatch, tmp_path):
    """The message boxes that were shown, and what to answer the next ones."""

    class Boxes(list):
        answers = []

        def say(self, text, buttons):
            self.append((text, buttons))
            return self.answers.pop(0)

    boxes = Boxes()
    monkeypatch.setattr(blocked, "_say", boxes.say)
    monkeypatch.setattr(sys, "argv", ["Musync.exe"])
    monkeypatch.setattr(updates.Pending.__init__, "__defaults__", (tmp_path / "updates",))
    monkeypatch.setattr(updates, "SOURCE_FILE", tmp_path / "update_source.txt")
    updates.SOURCE_FILE.write_text("someone/app\n")
    return boxes


@pytest.fixture
def github(monkeypatch):
    """The newest version there, and the installers that were started."""

    def offer(version):
        url = f"https://github.com/someone/app/releases/download/v{version}/{updates.ASSET}"
        digest = f"sha256:{hashlib.sha256(SETUP).hexdigest()}"
        asset = {"name": updates.ASSET, "browser_download_url": url, "digest": digest}
        answers = {
            "https://api.github.com/repos/someone/app/releases/latest": json.dumps(
                {"tag_name": f"v{version}", "assets": [asset]}
            ).encode(),
            url: SETUP,
        }
        monkeypatch.setattr(updates, "_open", lambda address: io.BytesIO(answers[address]))

    offer.started = []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda args, **_: offer.started.append(args))
    return offer


@pytest.mark.parametrize("reason", [UNKNOWN, HARMFUL])
def test_it_names_the_file_and_updates_if_asked_to(boxes, github, reason):
    github("99.0.0")
    boxes.answers = [NO]
    assert not blocked.handle(refused(reason)) and not github.started
    boxes.answers = [YES]
    assert not blocked.handle(refused(reason))
    ((installer, *options),) = github.started
    assert Path(installer).read_bytes() == SETUP and "/REOPEN=window" in options
    assert len(boxes) == 2 and boxes[0] == boxes[1] and boxes[0][1] == YES_NO
    assert "QtWidgets.pyd" in boxes[0][0] and "Smart App Control" in boxes[0][0]


def test_there_may_be_nothing_newer(boxes, github):
    github("0.0.1")
    updates.Pending().write({"version": "0.0.1", "sha256": "", "tried": True})  # left over
    boxes.answers = [YES, None]
    assert not blocked.handle(refused(UNKNOWN)) and not github.started
    assert "already the newest" in boxes[1][0] and boxes[1][1] == OK


def test_updating_can_fail(boxes, github, monkeypatch):
    def fails(*_, **__):
        raise OSError("no internet")

    boxes.answers = [YES, None, YES, None]
    monkeypatch.setattr(updates, "_open", fails)
    assert not blocked.handle(refused(UNKNOWN))
    github("99.0.0")
    monkeypatch.setattr(updates.subprocess, "Popen", fails)  # Windows blocks that as well
    assert not blocked.handle(refused(UNKNOWN))
    assert all("no internet" in text for text, _ in boxes[1::2])


def test_offline_it_can_be_tried_again(boxes, github):
    boxes.answers = [RETRY, CANCEL]
    assert blocked.handle(refused(OFFLINE)) and not blocked.handle(refused(OFFLINE))
    assert boxes[0][1] == RETRY_CANCEL and "internet" in boxes[0][0]


def test_the_installer_is_not_kept_waiting(boxes, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["Musync.exe", "--quit"])
    assert not blocked.handle(refused(UNKNOWN)) and not boxes


def test_other_errors_are_not_hidden(boxes):
    for error in (ImportError("No module named 'x'"), ImportError("DLL load failed: gone")):
        with pytest.raises(ImportError) as raised:
            blocked.handle(error)
        assert raised.value is error and not boxes


class Launch:
    """Runs what Musync.exe runs. Windows refuses `app.py` as often as `errors` says."""

    def __init__(self, monkeypatch):
        self.errors, self.opened = [], 0
        monkeypatch.setitem(sys.modules, "musync.app", None)  # comes back afterwards
        del sys.modules["musync.app"]
        monkeypatch.delattr("musync.app", raising=False)
        monkeypatch.setattr(sys, "meta_path", [self, *sys.meta_path])

    def find_spec(self, name, *_):
        if name == "musync.app":
            if self.errors:
                raise self.errors.pop(0)
            from importlib.machinery import ModuleSpec

            return ModuleSpec(name, self)

    def create_module(self, _):
        return None

    def exec_module(self, module):
        def main():
            self.opened += 1
            return 7

        module.main = main

    def __call__(self):
        with pytest.raises(SystemExit) as end:
            runpy.run_path(str(ROOT / "packaging/launcher.py"))
        return end.value.code


@pytest.fixture
def launch(monkeypatch):
    return Launch(monkeypatch)


def test_the_program_opens_if_nothing_is_blocked(launch, boxes):
    assert launch() == 7 and launch.opened == 1 and not boxes


def test_a_blocked_program_says_so_instead_of_crashing(launch, boxes):
    launch.errors, boxes.answers = [refused(UNKNOWN)], [NO]
    assert launch() == 1 and not launch.opened and len(boxes) == 1


def test_the_program_opens_once_windows_could_check_it(launch, boxes):
    launch.errors, boxes.answers = [refused(OFFLINE)] * 2, [RETRY, RETRY]
    assert launch() == 7 and launch.opened == 1 and len(boxes) == 2


def test_saying_so_takes_nothing_that_could_be_blocked():
    """Without the libraries that are installed, so only Python's own signed files."""
    code = "import musync.blocked, sys; print(*{m.split('.')[0] for m in sys.modules})"
    program = [sys.executable, "-S", "-c", code]
    done = subprocess.run(program, cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert set(done.stdout.split()) - sys.stdlib_module_names == {"musync", "__main__"}
