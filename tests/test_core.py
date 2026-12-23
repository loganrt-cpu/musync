import json
import asyncio
import time
from types import SimpleNamespace

import pytest

from musync.chords import (
    BUTTONS,
    KEYS,
    ChordDetector,
    ChordRecorder,
    chord_label,
    find_conflict,
)
from musync.config import Config, default_bindings, default_keyboard_bindings
from musync.media import MediaController, PlaybackStatus, Track


def test_combo_fires_once_until_pressed_again():
    d = ChordDetector(default_bindings())
    assert d.update({"back"}) is None
    assert d.update({"back", "rb"}) == "next"
    assert d.update({"back", "rb", "a"}) is None
    assert d.update({"back"}) is None
    assert d.update({"back", "rb"}) == "next"


def test_combo_works_while_driving():
    d = ChordDetector(default_bindings())
    d.update({"rt", "b"})
    d.update({"rt", "b", "back"})
    assert d.update({"rt", "b", "back", "lb"}) == "previous"


def test_empty_binding_never_fires():
    d = ChordDetector({"next": []})
    assert d.update({"a"}) is None
    assert d.update(set()) is None


def test_recorder_collects_combo_and_ignores_held_buttons():
    r = ChordRecorder(already_down={"rt"})
    assert r.update({"rt", "back"}) is None
    assert r.update({"rt", "back", "x"}) is None
    assert r.update({"rt", "x"}) is None
    assert r.update({"rt"}) == {"back", "x"}


def test_overlapping_combos_are_conflicts():
    bindings = default_bindings()
    assert find_conflict("next", ["back"], bindings) == "previous"
    assert find_conflict("next", ["back", "lb", "a"], bindings) == "previous"
    assert find_conflict("next", ["back", "a"], bindings) is None
    assert find_conflict("next", [], bindings) is None


def test_chord_label():
    assert chord_label(["rb", "back"]) == "View / Share  +  RB / R1"
    assert chord_label([]) == "Not set"


def test_config_round_trip(tmp_path):
    path = tmp_path / "config.json"
    cfg = Config(overlay_x=0.25, overlay_y=1.0, bindings={**default_bindings(), "next": ["paddle1"]})
    cfg.save(path)
    assert Config.load(path) == cfg


# What version 2.1 saved, with nothing left at its default. Never change this:
# it stands for the files people already have.
SAVED_BY_2_1 = {
    "bindings": {"previous": ["dpad_left", "ls"], "play_pause": ["a"], "next": ["rb"], "clear": ["y"]},
    "keyboard_bindings": {"previous": ["key_a"], "play_pause": [], "next": ["key_f9"], "clear": ["key_f7"]},
    "mode": "always", "popup_seconds": 9, "position": "bottom_left", "opacity": 60, "scale": 140,
    "only_in_game": False, "ignore_while_typing": False, "auto_update": False,
    "preferred_player": "spotify", "force_previous": False, "game_window_title": "My Game",
    "party_name": "Someone", "party_service": "ytmusic", "party_open_control": False,
    "party_broker": "example.org:8883", "spotify_client_id": "abc",
}  # fmt: skip


def test_updates_keep_every_setting(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(SAVED_BY_2_1))
    Config.load(path).save(path)  # the new version opens it, then saves
    now = json.loads(path.read_text())
    wanted = {k: v for k, v in SAVED_BY_2_1.items() if k != "position"}
    assert {k: now.get(k) for k in wanted} == wanted
    assert (now["overlay_x"], now["overlay_y"]) == (0.0, 1.0)  # bottom left


def test_settings_survive_a_lost_or_damaged_file(tmp_path):
    path = tmp_path / "config.json"
    mine = Config(scale=140, party_name="Someone")
    mine.save(path)
    mine.back_up(path)
    for damage in (b"", b"\x00" * 40, b'{"scale": 1', b"[]", b"\xff\xfe\xfa", None):
        path.write_bytes(damage) if damage is not None else path.unlink()
        assert Config.load(path) == mine
        assert json.loads(path.read_text())["scale"] == 140  # and put back
    path.write_text("broken")
    (tmp_path / "config.backup.json").write_text("broken too")
    assert Config.load(path) == Config()


def test_keyboard_binds_are_separate():
    old = Config.from_dict({"bindings": {"next": ["a"]}})  # saved before keyboard support
    assert old.bindings["next"] == ["a"]
    assert old.keyboard_bindings == default_keyboard_bindings()
    mixed = Config.from_dict(
        {"bindings": {"next": ["key_a"]}, "keyboard_bindings": {"next": ["a"], "previous": ["key_a"]}}
    )
    assert mixed.bindings == default_bindings()
    assert mixed.keyboard_bindings == {**default_keyboard_bindings(), "previous": ["key_a"]}
    assert not set(BUTTONS) & set(KEYS)
    assert chord_label(["key_f9", "key_ctrl"]) == "Ctrl  +  F9"


def test_bad_config_falls_back_to_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{oops")
    assert Config.load(path) == Config()
    assert (tmp_path / "config.broken.json").read_text() == "{oops"

    cfg = Config.from_dict(
        {"bindings": {"next": ["nope"]}, "mode": [], "scale": 9999, "opacity": "x"}
    )
    assert cfg == Config(scale=200)


class FakeMedia(MediaController):
    """Player that restarts the song on the first "previous"."""

    def __init__(self, position):
        super().__init__()
        self.song, self.position, self.presses = 5, position, 0

    async def _read_track(self, with_art=True):
        return Track(f"song {self.song}", "", "app", True, self.position, 200, time.monotonic())

    async def _command(self, action):
        self.presses += 1
        if self.position > 3:
            self.position = 0
        else:
            self.song -= 1
        return True


@pytest.mark.parametrize("position, presses", [(60, 2), (1, 1)])
def test_previous_goes_back_exactly_one_song(position, presses):
    media = FakeMedia(position)
    asyncio.run(media._send("previous"))
    assert (media.song, media.presses) == (4, presses)


def test_previous_only_restarts_when_option_is_off():
    media = FakeMedia(60)
    media.force_previous = False
    asyncio.run(media._send("previous"))
    assert (media.song, media.presses) == (5, 1)


class FakeSession:
    """Stands in for one player in Windows' media controls."""

    album = "An album"

    def __init__(self, app, title, playing=True):
        self.source_app_user_model_id, self.title, self.playing = app, title, playing
        self.skips = 0

    async def try_get_media_properties_async(self):
        return SimpleNamespace(
            title=self.title, artist="", album_title=self.album, thumbnail=None
        )

    def get_playback_info(self):
        status = PlaybackStatus.PLAYING if self.playing else PlaybackStatus.PAUSED
        return SimpleNamespace(playback_status=status)

    def get_timeline_properties(self):
        return None

    async def try_skip_next_async(self):
        self.skips += 1
        return True


def test_clear_waits_for_the_next_song_that_starts():
    browser, spotify = FakeSession("chrome", "Old video"), FakeSession("spotify", "Song", False)
    media, sessions = MediaController(), [browser, spotify]
    media._manager = SimpleNamespace(
        get_sessions=lambda: sessions, get_current_session=lambda: sessions[0]
    )

    async def title():
        track = await media._read_track()
        return track and track.title

    async def scenario():
        assert await title() == "Old video"
        await media._clear()
        for _ in range(10):  # still playing, still hidden
            assert await title() is None
        assert media.waiting
        await media._send("next")
        assert browser.skips == 0  # cleared songs aren't touched

        spotify.playing = True  # a cleared, paused song is started
        assert await title() == "Song" and not media.waiting
        await media._send("next")
        assert (browser.skips, spotify.skips) == (0, 1)

        await media._clear()
        browser.title = "New video"  # the next song in the same player
        assert await title() == "New video"

        await media._clear()
        sessions.remove(browser)  # closed, then the same song opened again
        for _ in range(5):
            assert await title() is None
        sessions.append(browser)
        assert await title() == "New video"

    asyncio.run(scenario())


def test_game_chat_blocks_until_closed():
    from musync.typing_guard import CHAT_SECONDS, ChatTracker

    now, title = [0.0], ["Rocket League (64-bit, DX11, Cooked)"]
    chat = ChatTracker(lambda: title[0], lambda: now[0])
    T, ENTER, ESC = 0x54, 0x0D, 0x1B

    def tap(key):
        chat.update(frozenset({key}))
        chat.update(frozenset())

    for close in (ENTER, ESC):
        tap(T)
        assert chat.open
        now[0] += 10
        tap(T)  # a "t" in the message
        assert chat.open
        tap(close)
        assert not chat.open
    title[0] = "Notepad"
    tap(T)
    assert not chat.open  # some other program, or a game whose keys we don't know
    title[0] = "VALORANT  "
    tap(T)
    assert not chat.open
    tap(ENTER)
    assert chat.open  # Enter both opens and sends
    tap(ENTER)
    assert not chat.open
    title[0] = "Minecraft 1.21"
    tap(T)
    now[0] += CHAT_SECONDS + 1
    assert not chat.open  # never stuck


def test_overlay_position_from_older_settings():
    from musync.placement import PRESETS, preset_at, to_fraction

    for name, spot in PRESETS.items():
        old = Config.from_dict({"position": name, "game_window_title": "Rocket League"})
        assert (old.overlay_x, old.overlay_y) == spot and preset_at(*spot) == name
        assert old.game_window_title == "Rocket League"
    assert Config.from_dict({"game_window_title": ""}).game_window_title == ""
    odd = Config.from_dict({"overlay_x": 7, "overlay_y": float("nan")})
    assert (odd.overlay_x, odd.overlay_y) == (1.0, 0.0)
    assert to_fraction(-50, 1000) == 0 and to_fraction(480, 1000) == 0.5
    assert to_fraction(300, 1000) == 0.3 and to_fraction(5, 0) == 0


def test_settings_follow_the_new_name(tmp_path):
    from musync.paths import adopt

    old, new = tmp_path / "RL Music Overlay", tmp_path / "Musync"
    (old / "updates").mkdir(parents=True)
    new.mkdir()
    for name in ("config.json", "spotify_token.bin", "log.txt", "updates/update.json"):
        (old / name).write_text("mine")
    adopt(old, new)
    assert sorted(f.name for f in new.iterdir()) == ["config.json", "spotify_token.bin"]
    assert not old.exists()
    old.mkdir()
    (old / "config.json").write_text("stale")
    adopt(old, new)  # never replaces newer settings, or deletes what it didn't move
    assert (new / "config.json").read_text() == "mine" and (old / "config.json").exists()


def test_typing_only_blocks_keyboard():
    from types import SimpleNamespace

    from musync.app import App

    def typing(in_game, in_chat, elsewhere, enabled=True):
        app = SimpleNamespace(
            config=SimpleNamespace(ignore_while_typing=enabled),
            typing=SimpleNamespace(typing=lambda: elsewhere),
        )
        return App._is_typing(app, in_game, in_chat)

    assert typing(True, True, False) and typing(False, False, True)
    assert not typing(True, False, True)  # the game itself is never asked
    assert not typing(True, True, True, enabled=False)
