"""Nothing runs until the privacy policy is accepted, and it's only asked once."""

import hashlib
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
import shiboken6
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QScreen
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from musync import app
from musync.about import POLICY, PRIVACY, PolicyDialog
from musync.config import Config

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / PRIVACY).read_text(encoding="utf-8")
# What a second copy does. It has to be another program: one can't talk to itself.
TELL = """import sys
from musync.app import _tell_running_copy
sys.exit(not _tell_running_copy(sys.argv[1].encode()))"""


def test_a_changed_policy_is_asked_again():
    """If you changed PRIVACY.md: give it a new date, there and as POLICY, and put both here."""
    date = re.search(r"^Last updated: (.+)$", TEXT, re.M)[1]
    assert datetime.strptime(date, "%B %d, %Y").strftime("%Y-%m-%d") == POLICY
    digest = hashlib.sha256(TEXT.encode()).hexdigest()[:12]
    assert (POLICY, digest) == ("2026-12-26", "d1ae87bdf8d1")


class Application(QApplication):
    """The app makes its own, but a test run can only have one."""

    def __new__(cls, *_):
        return QApplication.instance()


class Musync:
    """The real start of the app, up to where its parts would start."""

    def __init__(self, monkeypatch, tmp_path):
        self.file = tmp_path / "config.json"
        self.started = []  # whether each start showed the window
        self.asked = []  # each question's title
        self._monkeypatch = monkeypatch
        save = Config.save
        for name, value in {
            "App": self._make_app,
            "QApplication": Application,
            "INSTANCE_NAME": f"musync-test-{os.getpid()}",  # not the one that may be running
        }.items():
            monkeypatch.setattr(app, name, value)
        monkeypatch.setattr(Config, "load", lambda load=Config.load: load(self.file))
        monkeypatch.setattr(Config, "save", lambda config: save(config, self.file))

    def _make_app(self, config):
        outer = self

        class Parts:
            def start(self, show):
                outer.started.append(show)
                QTimer.singleShot(0, QApplication.exit)

            def shutdown(self):
                pass

            show_window = shutdown

        assert config.accepted_policy == POLICY
        return Parts()

    def open(self, answer, *options):
        """Open it. If it asks, `answer` gets that window and gives its result."""
        before = len(self.started)

        def wait(dialog):
            self.asked.append(dialog.findChild(QLabel, "title").text())
            assert len(self.started) == before, "something ran before it was accepted"
            return answer(dialog)

        self._monkeypatch.setattr(sys, "argv", ["musync", *options])
        self._monkeypatch.setattr(PolicyDialog, "exec", wait)
        try:
            return app.main()
        finally:  # normally the program ends here
            for listener in QApplication.instance().findChildren(app.Listener):
                shiboken6.delete(listener)


@pytest.fixture
def musync(qt, monkeypatch, tmp_path):
    return Musync(monkeypatch, tmp_path)


def press(text):
    def answer(dialog):
        next(b for b in dialog.findChildren(QPushButton) if b.text() == text).click()
        return dialog.result()

    return answer


def nobody_asks(_dialog):
    raise AssertionError("it was accepted already")


def test_accepting_starts_it_and_is_remembered(musync):
    Config(scale=120).save()  # someone updating, with settings of their own
    assert musync.open(press("Accept")) == 0
    assert musync.asked == ["Before you start"] and musync.started == [True]
    assert Config.load() == Config(scale=120, accepted_policy=POLICY)
    musync.open(nobody_asks)
    musync.open(nobody_asks, "--background")
    assert musync.started == [True, True, False]


def test_declining_quits_and_asks_again(musync):
    for answer in (press("Quit"), lambda dialog: dialog.close() and dialog.result()):
        assert musync.open(answer) == 0
        assert not musync.started and not musync.file.exists()
    assert len(musync.asked) == 2


def test_a_new_policy_says_that_it_changed(musync):
    Config(accepted_policy="2026-01-01").save()
    musync.open(press("Accept"))
    assert musync.asked == ["The privacy policy has changed"] and musync.started == [True]
    assert Config.load().accepted_policy == POLICY


def test_it_runs_even_if_the_answer_cant_be_saved(musync, monkeypatch):
    def full(_config):
        raise OSError("disk full")

    monkeypatch.setattr(Config, "save", full)
    musync.open(press("Accept"))
    assert musync.started == [True]


def test_starting_with_windows_doesnt_take_the_keyboard(musync, monkeypatch):
    def answer(dialog):
        quiet = dialog.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        seen.append("quiet" if quiet else "normal")
        QApplication.processEvents()  # it's open for a moment
        return press("Accept")(dialog)

    seen = []
    monkeypatch.setattr(PolicyDialog, "come_forward", lambda _: seen.append("in front"))
    musync.open(answer, "--background")
    assert seen == ["quiet"] and musync.started == [True]  # then it shows that it's running
    Config().save()
    musync.open(answer)
    assert seen == ["quiet", "normal", "in front"]


@pytest.mark.parametrize("message", ["show", "quit"])
def test_it_can_be_reached_while_it_asks(musync, monkeypatch, message):
    """By opening it once more, and by the installer, which has to close it."""
    seen = []
    monkeypatch.setattr(
        PolicyDialog, "come_forward", lambda dialog: (seen.append("shown"), dialog.reject())
    )
    ask, late, others = PolicyDialog.exec, [], []

    def answer(dialog):
        # Or it would wait forever
        QTimer.singleShot(30000, dialog, lambda: (late.append(True), dialog.reject()))
        environment = os.environ | {"RL_MUSIC_OVERLAY_INSTANCE": app.INSTANCE_NAME}
        other = [sys.executable, "-c", TELL, message]
        others.append(subprocess.Popen(other, cwd=ROOT, env=environment))
        return ask(dialog)

    assert musync.open(answer, "--background") == 0
    assert seen == (["shown"] if message == "show" else [])
    assert not late and others[0].wait(30) == 0, "it didn't react"
    assert not musync.started and not musync.file.exists()


@pytest.fixture
def dialog(qt):
    dialog = PolicyDialog()
    dialog.show()
    yield dialog
    dialog.close()


def test_the_whole_policy_is_there(dialog):
    shown = dialog.text.toPlainText()
    assert shown.startswith("Privacy policy\nLast updated: ")
    assert shown.rstrip().endswith("stay public.")


def test_only_pressing_a_button_answers(dialog):
    accept = next(b for b in dialog.findChildren(QPushButton) if b.text() == "Accept")
    QTest.keyClick(dialog.focusWidget(), Qt.Key.Key_Return)
    assert dialog.isVisible()  # a stray Enter
    accept.setFocus()
    QTest.keyClick(accept, Qt.Key.Key_Return)
    assert not dialog.isVisible() and dialog.result() == PolicyDialog.DialogCode.Accepted


def test_the_buttons_fit_on_a_small_screen(qt, monkeypatch):
    monkeypatch.setattr(QScreen, "availableSize", lambda _: QSize(1092, 566))  # 1366x768 at 125%
    dialog = PolicyDialog()
    assert dialog.height() < 566 - 40 and dialog.width() == 700  # 40: the title bar
