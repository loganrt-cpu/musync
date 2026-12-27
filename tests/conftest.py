"""One Qt application for all tests, which shows nothing on screen."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shiboken6  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from musync.config import Config  # noqa: E402
from musync.main_window import MainWindow  # noqa: E402

APP = QApplication([])  # there can only be one, and it has to outlive every window


@pytest.fixture
def qt():
    return APP


@pytest.fixture
def window(qt):
    """The app's window. It sees all events, so it mustn't linger until Python cleans up."""
    window = MainWindow(Config())
    yield window
    shiboken6.delete(window)
