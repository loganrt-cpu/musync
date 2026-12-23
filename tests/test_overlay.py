"""Dragging the overlay, with made-up mouse events and nothing on screen."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QColor, QImage, QKeyEvent, QMouseEvent  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from musync import browsers, win32  # noqa: E402
from musync import covers as covers_module  # noqa: E402
from musync import overlay as overlay_module  # noqa: E402
from musync.config import Config  # noqa: E402
from musync.games import game_name  # noqa: E402
from musync.main_window import MainWindow  # noqa: E402
from musync.overlay import Overlay  # noqa: E402
from musync.pages import OverlayPage  # noqa: E402
from musync.party.engine import PartyView  # noqa: E402
from musync.party.matching import Song, cover_address  # noqa: E402
from musync.party.queue import QueueItem  # noqa: E402
from musync.party.session import _item, _pack  # noqa: E402
from musync.paths import EXTENSION_DIR  # noqa: E402
from musync.theme import Tile  # noqa: E402

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton


@pytest.fixture(scope="module")
def qt():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def parts(qt, monkeypatch):
    game = [None]
    monkeypatch.setattr(overlay_module.win32, "game_in_front", lambda title: game[0])
    monkeypatch.setattr(overlay_module.win32, "monitor_origin", lambda hwnd: (0, 0))
    monkeypatch.setattr(overlay_module.win32, "keep_on_top", lambda hwnd: None)
    config = Config()
    card, page = Overlay(config), OverlayPage(config)
    page.resize(900, 760)
    page.config_changed.connect(card.apply_config)
    page.moving_changed.connect(card.set_moving)
    card.moved.connect(page.move_to)
    card.moving_ended.connect(page.stop_moving)
    page.show()
    yield config, card, page, game
    page.close()
    card.close()


def mouse(widget, kind, x, y):
    at = QPointF(x, y)
    button = NONE if kind == QEvent.Type.MouseMove else LEFT
    held = NONE if kind == QEvent.Type.MouseButtonRelease else LEFT
    where = QPointF(widget.mapToGlobal(at.toPoint()))
    event = QMouseEvent(kind, at, where, button, held, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)


def test_drag_in_preview(parts):
    config, card, page, _ = parts
    preview = page.preview
    start = preview.card().center()
    mouse(preview, QEvent.Type.MouseButtonPress, start.x(), start.y())
    mouse(preview, QEvent.Type.MouseMove, start.x() - 150, start.y() + 60)
    assert 0 < config.overlay_x < 1 and 0 < config.overlay_y < 1
    assert page._spots.currentText() == "Custom"
    # The card stays under the pointer
    assert abs(preview.card().center().x() - (start.x() - 150)) < 1
    assert abs(preview.card().center().y() - (start.y() + 60)) < 1
    room = card._room()
    assert abs(card.x() - room.left() - room.width() * config.overlay_x) <= 1

    mouse(preview, QEvent.Type.MouseMove, -500, 900)  # past the corner
    assert (config.overlay_x, config.overlay_y) == (0, 1)
    assert page._spots.currentText() == "Bottom left"
    mouse(preview, QEvent.Type.MouseButtonRelease, 0, 0)
    mouse(preview, QEvent.Type.MouseMove, 300, 100)
    assert (config.overlay_x, config.overlay_y) == (0, 1)  # let go


def test_only_the_card_can_be_grabbed(parts):
    config, _, page, _ = parts
    mouse(page.preview, QEvent.Type.MouseButtonPress, 20, 300)
    mouse(page.preview, QEvent.Type.MouseMove, 200, 200)
    assert (config.overlay_x, config.overlay_y) == (1, 0)


def test_list_and_arrow_keys(parts):
    config, _, page, _ = parts
    page._spots.setCurrentIndex(page._spots.findText("Bottom center"))
    page._spots.activated.emit(page._spots.currentIndex())
    assert (config.overlay_x, config.overlay_y) == (0.5, 1)
    for _ in range(2):
        QApplication.sendEvent(
            page.preview,
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Left, Qt.KeyboardModifier.NoModifier),
        )
    assert config.overlay_x == pytest.approx(0.4) and page._spots.currentText() == "Custom"


def test_drag_on_screen(parts):
    config, card, page, game = parts
    through = Qt.WindowType.WindowTransparentForInput
    assert card.windowFlags() & through
    mouse(card, QEvent.Type.MouseButtonPress, 100, 50)
    mouse(card, QEvent.Type.MouseMove, 0, 200)
    assert (config.overlay_x, config.overlay_y) == (1, 0)  # not while playing

    page._place.click()
    assert card.isVisible() and not card.windowFlags() & through
    before = card.pos()
    mouse(card, QEvent.Type.MouseButtonPress, 100, 50)
    mouse(card, QEvent.Type.MouseMove, 40, 170)
    assert abs(card.x() - before.x() + 60) <= 1 and abs(card.y() - before.y() - 120) <= 1
    mouse(card, QEvent.Type.MouseButtonRelease, 100, 50)

    game[0] = 1  # back in a game: clicks must go through again
    card._on_tick()
    assert card.windowFlags() & through and not page._place.isChecked()
    game[0] = None
    page._place.click()
    page.hide()  # another page, or the window was closed
    assert card.windowFlags() & through and not page._place.isChecked()


def test_which_windows_count_as_games(monkeypatch):
    window = {"title": "Some Game", "class": "UnityWndClass", "fills": True, "process": 1}

    def owner(_hwnd, process):
        process._obj.value = window["process"]
        return 1

    monkeypatch.setattr(win32.user32, "GetForegroundWindow", lambda: 42)
    monkeypatch.setattr(win32.user32, "GetWindowThreadProcessId", owner)
    monkeypatch.setattr(win32, "foreground_title", lambda: window["title"])
    monkeypatch.setattr(win32, "_class_name", lambda _: window["class"])
    monkeypatch.setattr(win32, "_fills_monitor", lambda _: window["fills"])
    assert win32.game_in_front() == 42
    window["class"] = "Chrome_WidgetWin_1"  # a full-screen video
    assert win32.game_in_front() is None
    window.update({"class": "UnityWndClass", "fills": False})
    assert win32.game_in_front() is None and win32.game_in_front("some g") == 42
    window.update(fills=True, process=os.getpid())
    assert win32.game_in_front("some g") is None  # Musync itself


# Positions per game


def test_each_game_keeps_its_own_position(parts, monkeypatch):
    config, card, page, game = parts
    title = ["Rocket League (64-bit, DX11, Cooked)"]
    monkeypatch.setattr(overlay_module.win32, "window_title", lambda hwnd: title[0])
    card.game_seen.connect(page.see_game)
    page.editing_changed.connect(card.set_editing)

    def fractions():
        room = card._room()
        x, y = (card.x() - room.left()) / room.width(), (card.y() - room.top()) / room.height()
        return round(x, 2), round(y, 2)

    game[0] = 1
    card._on_tick()
    assert fractions() == (1, 0)  # the usual one
    game[0] = None
    card._on_tick()

    page._games.setCurrentIndex(page._games.findText("Rocket League"))
    assert page._reset.isHidden()
    page._spots.setCurrentIndex(page._spots.findText("Bottom left"))
    page._spots.activated.emit(page._spots.currentIndex())
    assert config.game_positions == {"Rocket League": [0, 1]}
    assert (config.overlay_x, config.overlay_y) == (1, 0) and not page._reset.isHidden()

    page._place.click()  # dragging the real card edits the same game
    assert fractions() == (0, 1)
    page._place.click()

    game[0] = 1
    card._on_tick()
    assert fractions() == (0, 1)
    title[0] = "Another Game"
    card._on_tick()
    assert fractions() == (1, 0) and page._games.findText("Another Game") > 0

    page._reset.click()
    assert config.game_positions == {} and page._spots.currentText() == "Top right"
    page._games.setCurrentIndex(0)
    page._pick_spot(0)


@pytest.mark.parametrize(
    "title, name",
    [
        ("Rocket League (64-bit, DX11, Cooked)", "Rocket League"),
        ("Minecraft 1.21.4 - Multiplayer (3rd-party Server)", "Minecraft"),
        ("Minecraft Dungeons", "Minecraft Dungeons"),
        ("Overwatch", "Overwatch"),
        ("Stardew Valley 1.6.15", "Stardew Valley"),
        ("Some Game - 144 FPS", "Some Game"),
        ("ELDEN RING\u2122", "ELDEN RING"),
        ("2048", "2048"),
        ("(untitled)", "(untitled)"),
        ("", ""),
    ],
)
def test_game_names(title, name):
    assert game_name(title) == name


def test_game_positions_are_saved_and_checked(tmp_path):
    path = tmp_path / "config.json"
    config = Config(game_positions={"Rocket League": [0.0, 0.5]}, offer_extension=False)
    config.save(path)
    assert Config.load(path) == config
    raw = {"game_positions": {"a": [2, -1], "b": [1], "c": "x", "d": [True, 0], "": [0, 0]}}
    assert Config.from_dict(raw).game_positions == {"a": [1, 0]}
    assert Config.from_dict({"game_positions": [1]}).game_positions == {}


# Covers and the extension's setup


def test_covers_only_come_from_the_music_services():
    good = "https://i.ytimg.com/vi/abc/mqdefault.jpg"
    assert cover_address(good) == good
    assert cover_address("https://i1.sndcdn.com/artworks-x-t200x200.jpg")
    for bad in (
        "http://i.ytimg.com/a.jpg", "https://evil.example/a.jpg", "https://i.ytimg.com.evil.example/a",
        "https://i.ytimg.com@evil.example/a", "https://i.ytimg.com:99/a", "file:///c:/a.jpg",
        "https://i.ytimg.com/" + "a" * 300, "https://[", "https://i.ytimg.com/a b", None, 5,
    ):  # fmt: skip
        assert cover_address(bad) == ""


def test_covers_travel_with_the_queue():
    song = Song("Shelter", "Porter Robinson", 219, cover="https://i.scdn.co/image/abc")
    raw = {"id": "1", "song": _pack(song), "by": "Ann"}
    assert _item(raw).song.cover == song.cover
    assert QueueItem.new(song, "Ann").song.cover == song.cover
    raw["song"]["cover"] = "https://evil.example/a.jpg"
    assert _item(raw).song.cover == ""
    del raw["song"]["cover"]  # from an older version
    assert _item(raw).song == song


def test_tile_shows_its_cover_once_loaded(qt, monkeypatch):
    monkeypatch.setattr(covers_module.Covers, "load", lambda self, url: None)
    address = "https://i.scdn.co/image/red"
    tile = Tile("Song", 40, cover=address)
    image = QImage(320, 180, QImage.Format.Format_RGB32)
    image.fill(QColor("red"))
    assert tile.grab().toImage().pixelColor(5, 20) != QColor("red")
    covers_module.covers().keep(address, image)
    assert tile.grab().toImage().pixelColor(5, 20) == QColor("red")


def test_setup_window(qt, monkeypatch):
    opened = []
    chrome = browsers.Browser("Chrome", "chrome.exe", "chrome://extensions")
    monkeypatch.setattr(browsers, "installed", lambda: [chrome])
    monkeypatch.setattr(browsers.os, "startfile", opened.append)
    window = MainWindow(Config())
    window.connections.install_requested.emit()
    dialog = window._setup
    assert dialog.isVisible() and dialog._never.isHidden()  # the player asked for it
    dialog._open.click()
    assert opened == ["chrome.exe"]
    assert QApplication.clipboard().text() == "chrome://extensions"
    dialog._copy.click()
    assert QApplication.clipboard().text() == str(EXTENSION_DIR)

    window.show_party(PartyView(extension=True))  # it linked
    assert dialog._steps.isHidden() and not window.connections.config.offer_extension
    dialog._close.click()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert window._setup is None
    window.open_setup(offered=True)._never.click()
    window.close()
