"""Reads and controls the current song through Windows' own media controls.

This is the same system behind the media flyout in Windows, so it needs no login.
Only the services in sources.py are used; everything else is left alone.
"""

from __future__ import annotations

import asyncio
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone

from PyQt6.QtCore import QObject, pyqtSignal
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager as SessionManager,
)
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
)
from winrt.windows.storage.streams import Buffer, InputStreamOptions

from . import sources
from .party.follower import PlayerState
from .party.matching import Song, score
from .win32 import music_windows, press_media_key

POLL_SECONDS = 0.5
RESTART_AFTER = 2.5  # past this many seconds, "previous" usually restarts the song
ART_ATTEMPTS = 8  # players often publish the cover a moment after the title
MAX_ART_BYTES = 10_000_000
FORGET_AFTER = 4  # polls a cleared song must be gone before it counts as new
SETTLE_SECONDS = 5.0  # how long to keep asking whether a browser's song is music
RECHECK_SECONDS = 3.0  # and how often after that
NOT_PLAYING = (PlaybackStatus.PAUSED, PlaybackStatus.STOPPED, PlaybackStatus.CLOSED)


@dataclass
class Cleared:
    """A song the player dismissed. It stays hidden until it starts afresh."""

    playing: bool
    missing: int = 0


@dataclass(frozen=True)
class Track:
    title: str
    artist: str
    app: str
    playing: bool
    position: float  # seconds, at `sampled_at`
    duration: float  # 0 when the player doesn't report it
    sampled_at: float  # time.monotonic()
    art: bytes | None = None

    @property
    def key(self) -> tuple[str, str, str]:
        return self.app, self.title, self.artist

    def position_now(self) -> float:
        moved = time.monotonic() - self.sampled_at if self.playing else 0
        position = max(0.0, self.position + moved)
        return min(position, self.duration) if self.duration else position


class MediaController(QObject):
    track_changed = pyqtSignal(object)  # Track | None, sent on every poll
    cleared = pyqtSignal(bool)  # False if there was nothing to clear

    def __init__(self, preferred_player: str = "", force_previous: bool = True) -> None:
        super().__init__()
        self.preferred_player = preferred_player
        self.force_previous = force_previous
        self.waiting = False  # cleared, and no new song has started yet
        self._cleared: dict[tuple[str, str, str], Cleared] = {}
        # Asks the browser extension for the state of music tabs, as a future.
        self.music_tabs = None
        self._ignored: set[str] = set()  # apps playing something else now
        self._confirmed: set[tuple] = set()  # browser songs from a music site
        self._refused: dict[tuple, tuple[float, float]] = {}  # first seen, when to ask again
        self._manager = None
        self._art_key: tuple | None = None
        self._art: bytes | None = None
        self._art_tries = 0
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="media", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        if self._thread.is_alive():
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=2)

    def send(self, action: str) -> None:
        """Run "next", "previous", "play_pause" or "pause". Safe to call from any thread."""
        asyncio.run_coroutine_threadsafe(self._send(action), self._loop)

    def clear(self) -> None:
        """Forget every current song and pick up the next one that starts."""
        asyncio.run_coroutine_threadsafe(self._clear(), self._loop)

    # Everything below runs on the media thread.

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        poller = self._loop.create_task(self._poll_forever())
        self._loop.run_forever()
        poller.cancel()
        self._loop.run_until_complete(asyncio.gather(poller, return_exceptions=True))
        self._loop.close()

    async def _poll_forever(self) -> None:
        last_error = None
        while True:
            try:
                self.track_changed.emit(await self._read_track())
                last_error = None
            except Exception as exc:  # a player closing mid-read lands here
                self._manager = None
                if repr(exc) != last_error:
                    last_error = repr(exc)
                    traceback.print_exc()
            await asyncio.sleep(POLL_SECONDS)

    async def _session(self):
        if self._manager is None:
            self._manager = await SessionManager.request_async()
        wanted = self.preferred_player.lower()
        sessions = await (self._fresh_sessions() if self._cleared else self._sessions())
        self.waiting = bool(self._cleared) and not sessions
        if wanted:
            for session in sessions:
                if wanted in session.source_app_user_model_id.lower():
                    return session
        current = self._manager.get_current_session()
        if self._cleared or (current and current.source_app_user_model_id in self._ignored):
            # Windows' "current" one may be something we ignore, or a song that was cleared.
            playing = (s for s in sessions if self._status(s) == PlaybackStatus.PLAYING)
            return next(playing, sessions[0] if sessions else None)
        return current

    # Only the music services are our business

    async def _sessions(self) -> list:
        """The players that are on one of the music services."""
        sessions, ignored = [], set()
        for session in self._manager.get_sessions():
            app = session.source_app_user_model_id
            if sources.is_service_app(app) or (
                sources.is_browser(app) and await self._on_music_site(session)
            ):
                sessions.append(session)
            else:
                ignored.add(app)
        self._ignored = ignored
        return sessions

    async def _on_music_site(self, session) -> bool:
        try:
            props = await session.try_get_media_properties_async()
        except OSError:
            return False  # closing
        if not props or not props.title:
            return False
        key, now = (session.source_app_user_model_id, props.title, props.artist), time.monotonic()
        if key in self._confirmed:  # its tab may be out of sight by now
            return True
        if key not in self._refused:
            self._refused = {key: (now, now)}  # only the latest matters
        first, again = self._refused[key]
        if now < again:
            return False
        certain = sources.on_music_page(props.title, props.artist, music_windows())
        if not certain:
            playing = self._status(session) == PlaybackStatus.PLAYING
            certain, advert = await self._in_music_tab(Song(props.title, props.artist), playing)
            if advert:
                return True  # for now; the song comes back after it
        if certain:
            if len(self._confirmed) > 500:
                self._confirmed.clear()
            self._confirmed.add(key)
            return True
        # The page can be a moment behind when a song has just started.
        self._refused[key] = (first, now if now - first < SETTLE_SECONDS else now + RECHECK_SECONDS)
        return False

    async def _in_music_tab(self, song: Song, playing: bool) -> tuple[bool, bool]:
        """Whether the extension sees this song in a music tab, or an advert there."""
        if self.music_tabs is None:
            return False, False
        try:
            tabs = await asyncio.wait_for(asyncio.wrap_future(self.music_tabs()), 1.5)
        except Exception:  # no answer is as good as no tab
            return False, False
        # A paused tab isn't where the sound comes from.
        tabs = [tab for tab in tabs if tab.playing or not playing]
        return any(_same(song, tab) for tab in tabs), any(tab.ad for tab in tabs)

    @staticmethod
    def _status(session) -> PlaybackStatus | None:
        playback = session.get_playback_info()
        return playback.playback_status if playback else None

    async def _songs(self) -> list[tuple]:
        """Every (session, song key) Windows knows about."""
        songs = []
        for session in await self._sessions():
            try:
                props = await session.try_get_media_properties_async()
            except OSError:
                continue  # closing
            if props and props.title:
                key = (session.source_app_user_model_id, props.title, props.artist)
                songs.append((session, key))
        return songs

    async def _clear(self) -> None:
        try:
            if self._manager is None:
                self._manager = await SessionManager.request_async()
            songs = await self._songs()
            self._cleared = {
                key: Cleared(self._status(session) not in NOT_PLAYING) for session, key in songs
            }
            self.waiting = bool(songs)
            self.track_changed.emit(None)
            self.cleared.emit(bool(songs))
        except Exception:
            traceback.print_exc()
            self._manager = None

    async def _fresh_sessions(self) -> list:
        """Sessions with a song that started after the last clear."""
        fresh, seen = [], set()
        for session, key in await self._songs():
            seen.add(key)
            old = self._cleared.get(key)
            if old:
                old.missing = 0
                status = self._status(session)
                if status in NOT_PLAYING:
                    old.playing = False
                    continue
                if old.playing or status != PlaybackStatus.PLAYING:
                    continue
                del self._cleared[key]  # it was started again
            fresh.append(session)
        for key in set(self._cleared) - seen:
            self._cleared[key].missing += 1
            if self._cleared[key].missing >= FORGET_AFTER:
                del self._cleared[key]
        return fresh

    async def _read_track(self, with_art: bool = True) -> Track | None:
        session = await self._session()
        if session is None:
            return None
        props = await session.try_get_media_properties_async()
        if props is None or not props.title:
            return None
        playback = session.get_playback_info()
        playing = playback is not None and playback.playback_status == PlaybackStatus.PLAYING
        position, duration = self._timeline(session, playing)
        app = session.source_app_user_model_id
        key = (app, props.title, props.artist)
        if with_art:
            await self._update_art(key, props.thumbnail)
        return Track(
            title=props.title,
            artist=sources.artist_only(app, props.artist),
            app=app,
            playing=playing,
            position=position,
            duration=duration,
            sampled_at=time.monotonic(),
            art=self._art if key == self._art_key else None,
        )

    @staticmethod
    def _timeline(session, playing: bool) -> tuple[float, float]:
        timeline = session.get_timeline_properties()
        if timeline is None:
            return 0.0, 0.0
        position = timeline.position.total_seconds()
        duration = max(0.0, timeline.end_time.total_seconds())
        if playing and duration:
            # Players only report now and then; add the time passed since.
            age = (datetime.now(timezone.utc) - timeline.last_updated_time).total_seconds()
            if 0 < age < duration:
                position += age
        return position, duration

    async def _update_art(self, key: tuple, thumbnail) -> None:
        if key != self._art_key:
            self._art_key, self._art, self._art_tries = key, None, 0
        if self._art is not None or self._art_tries >= ART_ATTEMPTS:
            return
        self._art_tries += 1
        self._art = await _read_picture(thumbnail)  # not ready yet? tried again next poll

    async def _send(self, action: str) -> None:
        try:
            before = await self._read_track(with_art=False)
            if before is None:
                return  # don't touch songs that were cleared, or other apps
            # A media key goes to whatever Windows picks, which could be another app.
            if not await self._command(action) and action != "pause" and not self._ignored:
                press_media_key(action)
            if action == "previous" and self.force_previous and before:
                await self._ensure_previous(before)
        except Exception:
            traceback.print_exc()
            self._manager = None

    async def _command(self, action: str) -> bool:
        session = await self._session()
        if session is None:
            return False
        if action == "next":
            return await session.try_skip_next_async()
        if action == "previous":
            return await session.try_skip_previous_async()
        if action == "pause":
            return await session.try_pause_async()
        return await session.try_toggle_play_pause_async()

    async def _ensure_previous(self, before: Track) -> None:
        """Press "previous" again if the first press only restarted the song."""
        if before.position_now() < RESTART_AFTER:
            return
        for _ in range(4):
            await asyncio.sleep(0.25)
            now = await self._read_track(with_art=False)
            if now is None or now.key != before.key:
                return
        await self._command("previous")


async def _read_picture(thumbnail) -> bytes | None:
    if thumbnail is None:
        return None
    try:
        stream = await thumbnail.open_read_async()
        try:
            if not 0 < stream.size <= MAX_ART_BYTES:
                return None
            buffer = Buffer(stream.size)
            await stream.read_async(buffer, stream.size, InputStreamOptions.READ_AHEAD)
            return bytes(buffer) or None
        finally:
            stream.close()
    except OSError:
        return None


def _same(song: Song, tab: PlayerState) -> bool:
    if tab.reported:  # what the page itself told the browser
        return song.title.split() == tab.reported.split()
    there = Song(tab.title, tab.artist)  # from an extension before 1.2
    return song.title == tab.title or score(song, there) > 0.7
