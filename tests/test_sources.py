"""Only the supported music services count; everything else is left alone."""

import asyncio
from concurrent.futures import Future
from types import SimpleNamespace

import pytest

from musync import media as media_module
from musync.media import MediaController, PlaybackStatus
from musync.party.follower import PlayerState
from musync.sources import artist_only, is_browser, is_service_app, on_music_page


def test_apps():
    for app in (
        "Spotify.exe", "SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify", "app.ytmd",
        "com.github.th-ch.youtube-music", "music.youtube.com-5929F3A1_pd8mbgmqs65xy!App",
        "AppleInc.AppleMusicWin_nzyj5cx40ttqa!App", "music.apple.com-4C1A_x!App",
    ):  # fmt: skip
        assert is_service_app(app)
    for app in (
        "Chrome", "MSEdge", "308046B0AF4A39CB", "vlc.exe", "AppleInc.iTunes_x!iTunes", "Discord",
        "Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic", "www.youtube.com-54E21B02_x!App",
    ):  # fmt: skip
        assert not is_service_app(app)
    assert is_browser("Chrome") and is_browser("308046B0AF4A39CB") and not is_browser("vlc.exe")


@pytest.mark.parametrize(
    "artist, window, expected",
    [
        ("Rick", "Song | YouTube Music - Google Chrome", True),
        ("Rick", "Song - YouTube Music", True),
        ("Rick", "Stream Song by Rick | Listen online for free on SoundCloud - Opera", True),
        ("Rick", "Song - YouTube - Google Chrome", False),
        ("Rick", "Another | YouTube Music - Google Chrome", False),
        ("Rick", "Song by Rick - YouTube", False),
        ("Rick", "Song on SoundCloud - YouTube", False),
        ("music.youtube.com", "", True),
        ("soundcloud.com", "", True),
        ("music.apple.com", "", True),
        ("www.youtube.com", "", False),
        ("open.spotify.com", "", False),
    ],
)
def test_pages(artist, window, expected):
    assert on_music_page("Song", artist, [window]) is expected


class Session:
    def __init__(self, app, title, playing=True):
        self.source_app_user_model_id, self.title, self.playing = app, title, playing
        self.presses = 0

    async def try_get_media_properties_async(self):
        return SimpleNamespace(title=self.title, artist="Someone", thumbnail=None)

    def get_playback_info(self):
        status = PlaybackStatus.PLAYING if self.playing else PlaybackStatus.PAUSED
        return SimpleNamespace(playback_status=status)

    def get_timeline_properties(self):
        return None

    async def press(self):
        self.presses += 1
        return True

    try_skip_next_async = try_skip_previous_async = press
    try_pause_async = try_toggle_play_pause_async = press


class World:
    def __init__(self, monkeypatch):
        self.now, self.keys, self.windows, self.sessions, self.tabs = 100.0, [], [], [], []
        monkeypatch.setattr(media_module, "music_windows", lambda: self.windows)
        monkeypatch.setattr(media_module, "press_media_key", self.keys.append)
        monkeypatch.setattr(media_module.time, "monotonic", lambda: self.now)
        self.media = MediaController()
        self.media.music_tabs = self.ask
        self.media._manager = SimpleNamespace(
            get_sessions=lambda: list(self.sessions),
            get_current_session=lambda: self.sessions[0] if self.sessions else None,
        )

    def ask(self):
        answer = Future()
        answer.set_result(self.tabs)
        return answer

    async def title(self):
        track = await self.media._read_track()
        return track and track.title


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


def tab(title, playing=True, reported="", ad=False):
    return PlayerState("id", 200, 5, playing, 0, ad, title, "Someone", reported)


@pytest.mark.parametrize("app", ["vlc.exe", "AppleInc.iTunes", "Chrome", "firefox"])
def test_everything_else_is_left_alone(world, app):
    async def scenario():
        other = Session(app, "Something")
        world.sessions.append(other)
        assert await world.title() is None
        for action in ("next", "play_pause", "previous", "pause"):
            await world.media._send(action)
        assert other.presses == 0 and world.keys == []

        world.sessions.append(Session("Spotify.exe", "Song"))
        assert await world.title() == "Song"  # though Windows prefers the other one
        await world.media._send("next")
        assert (other.presses, world.sessions[1].presses) == (0, 1)
        world.media.preferred_player = app
        assert await world.title() == "Song"
        await world.media._clear()
        assert await world.title() is None

    asyncio.run(scenario())


def test_nothing_open_presses_nothing(world):
    asyncio.run(world.media._send("play_pause"))
    assert world.keys == []


def test_browser_songs_are_checked_with_the_extension(world):
    async def scenario():
        browser = Session("Chrome", "One")
        world.sessions.append(browser)
        world.tabs = [tab("One (Official Video)", reported="One")]
        assert await world.title() == "One"
        world.tabs = []  # the extension may go away; it's settled
        assert await world.title() == "One"

        browser.title = "Two"  # the tab is a moment behind
        world.tabs = [tab("One", reported="One")]
        assert await world.title() is None
        world.now += 0.5
        world.tabs = [tab("Two", reported="Two")]
        assert await world.title() == "Two"

        browser.title = "A video"  # music paused in its tab, a video in another
        world.tabs = [tab("A video", playing=False)]
        assert await world.title() is None
        browser.title = "Three"  # an extension that doesn't report titles yet
        world.tabs = [tab("Someone - Three (Official Video)")]
        assert await world.title() == "Three"
        browser.title = "Buy this"
        world.tabs = [tab("Four", ad=True)]
        assert await world.title() == "Buy this"
        world.tabs = [tab("Four")]
        assert await world.title() is None

        world.media.music_tabs = lambda: 1 / 0  # the party thread isn't up yet
        browser.title = "Five"
        assert await world.title() is None

    asyncio.run(scenario())


def test_browser_songs_are_checked_by_page_title(world):
    async def scenario():
        world.sessions.append(Session("Opera", "One"))
        assert await world.title() is None
        world.now += 60
        assert await world.title() is None
        world.windows = ["One | YouTube Music - Opera"]
        world.now += 4
        assert await world.title() == "One"
        world.windows = []  # a game is in front now
        assert await world.title() == "One"

    asyncio.run(scenario())


def test_apple_music_app_names_the_album_too():
    app = "AppleInc.AppleMusicWin_nzyj5cx40ttqa!App"
    assert artist_only(app, "Daft Punk — Discovery") == artist_only(app, "Daft Punk") == "Daft Punk"
    assert artist_only("Spotify.exe", "A — B") == "A — B"
