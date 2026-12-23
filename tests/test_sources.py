"""Ordinary YouTube videos stay out; music in a browser gets in."""

import asyncio
from concurrent.futures import Future
from types import SimpleNamespace

import pytest

from musync import media as media_module
from musync.media import MediaController, PlaybackStatus
from musync.party.matching import Song
from musync.sources import LIKELY_MUSIC, MUSIC, UNSURE, VIDEO, WIDE_ART, is_browser, judge

SQUARE, WIDE = (150, 150), (150, 84)


@pytest.mark.parametrize(
    "artist, album, art, windows, verdict",
    [
        ("Rick Astley", "", WIDE, ["Song - YouTube - Google Chrome"], VIDEO),
        ("Rick Astley", "", SQUARE, ["(3) Song - YouTube"], VIDEO),
        ("Rick Astley", "", WIDE, ["Song | YouTube Music - Google Chrome"], MUSIC),
        ("Rick Astley", "", WIDE, ["Song - YouTube Music"], MUSIC),
        ("Rick Astley", "", WIDE, ["Another - YouTube"], WIDE_ART),
        ("Rick Astley", "", SQUARE, [], LIKELY_MUSIC),
        ("Rick Astley", "Album", WIDE, [], MUSIC),
        ("Rick Astley", "", None, [], UNSURE),
        ("www.youtube.com", "", SQUARE, [], VIDEO),
        ("music.youtube.com", "", None, [], MUSIC),
    ],
)
def test_judge(artist, album, art, windows, verdict):
    assert judge("Song", artist, album, art, windows) == verdict


def test_browsers():
    assert is_browser("Chrome") and is_browser("308046B0AF4A39CB")
    assert not is_browser("Spotify.exe") and not is_browser("AppleInc.AppleMusicWin")


class Session:
    def __init__(self, app, title, art=SQUARE):
        self.source_app_user_model_id, self.title, self.art, self.skips = app, title, art, 0

    async def try_get_media_properties_async(self):
        return SimpleNamespace(
            title=self.title, artist="Someone", album_title="", thumbnail=self.art
        )

    def get_playback_info(self):
        return SimpleNamespace(playback_status=PlaybackStatus.PLAYING)

    def get_timeline_properties(self):
        return None

    async def try_skip_next_async(self):
        self.skips += 1
        return True


@pytest.fixture
def world(monkeypatch):
    clock, keys = [100.0], []

    async def picture(art):
        return art

    monkeypatch.setattr(media_module, "_read_picture", picture)
    monkeypatch.setattr(media_module, "_picture_size", lambda art: art)
    monkeypatch.setattr(media_module, "youtube_windows", lambda: [])
    monkeypatch.setattr(media_module, "press_media_key", keys.append)
    monkeypatch.setattr(media_module.time, "monotonic", lambda: clock[0])
    sessions = []
    media = MediaController()
    media._manager = SimpleNamespace(
        get_sessions=lambda: list(sessions),
        get_current_session=lambda: sessions[0] if sessions else None,
    )

    async def title():
        track = await media._read_track()
        return track and track.title

    return media, sessions, clock, keys, title


def test_videos_are_left_alone(world):
    media, sessions, clock, keys, title = world
    browser, spotify = Session("Chrome", "Funny video", WIDE), Session("Spotify.exe", "Song")

    async def scenario():
        sessions.append(browser)
        assert await title() is None
        for action in ("next", "play_pause", "previous"):
            await media._send(action)
        assert browser.skips == 0 and keys == []  # nor through the media keys

        sessions.append(spotify)  # Windows still says the browser is current
        assert await title() == "Song"
        await media._send("next")
        assert (browser.skips, spotify.skips) == (0, 1)

        media.preferred_player = "chrome"
        assert await title() == "Song"
        browser.title, browser.art = "A song", SQUARE  # back to YouTube Music
        assert await title() == "A song"
        browser.title, browser.art = "Funny video", WIDE
        await media._clear()
        assert await title() is None  # clearing doesn't bring it back either

    asyncio.run(scenario())


def test_music_videos_are_found_through_the_extension(world):
    media, sessions, clock, _, title = world
    playing = []

    def tabs():
        answer = Future()
        answer.set_result([Song(t, "Someone") for t in playing])
        return answer

    media.music_tabs = tabs
    sessions.append(Session("Chrome", "Music video", WIDE))

    async def scenario():
        assert await title() is None
        playing.append("Music video")
        clock[0] += 4  # asked again after a while
        assert await title() == "Music video"
        playing.clear()
        clock[0] += 60  # and then it's settled
        assert await title() == "Music video"
        media.music_tabs = lambda: 1 / 0  # the party thread isn't up yet
        sessions[0].title = "Other video"
        assert await title() is None

    asyncio.run(scenario())


def test_waits_a_moment_for_the_cover(world):
    _, sessions, clock, _, title = world
    sessions.append(Session("Chrome", "New", None))

    async def scenario():
        assert await title() is None
        sessions[0].art = SQUARE
        assert await title() == "New"
        sessions[0].title, sessions[0].art = "Never has one", None
        assert await title() is None
        clock[0] += 4
        assert await title() == "Never has one"
        # The last song's cover was still there when a video began
        sessions[0].title, sessions[0].art = "Video", SQUARE
        assert await title() == "Video"
        sessions[0].art = WIDE
        clock[0] += 4
        assert await title() is None

    asyncio.run(scenario())
