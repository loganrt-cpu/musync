"""Runs the party on a background thread and reports to the UI."""

from __future__ import annotations

import asyncio
import threading
import time
import traceback
from dataclasses import dataclass, field

from PyQt6.QtCore import QObject, pyqtSignal

from .. import __version__
from ..config import Config
from ..sources import is_apple_app
from .browser import SITES, BrowserBridge, BrowserPlayer
from .follower import Follower, Player, PlayerError, PlayerState, Status, Target
from .matching import Song, score
from .protocol import Sealer
from .queue import HostState, LeaderQueue, QueueItem
from .session import PartySession
from .spotify import ADD_BEFORE_END, SpotifyAccount, SpotifyPlayer
from .transport import MqttTransport


@dataclass(frozen=True)
class MemberView:
    name: str
    host: bool
    status: str
    ok: bool = True
    me: bool = False
    other_version: bool = False


@dataclass(frozen=True)
class PartyView:
    """Everything the UI shows. `code` is empty outside a party."""

    code: str = ""
    host: bool = False
    online: bool = False
    members: list[MemberView] = field(default_factory=list)
    status: Status = Status("")
    extension: bool = False
    sites: list[str] = field(default_factory=list)
    spotify: bool = False
    message: str = ""
    now_playing: tuple[Song, str] | None = None  # song, who queued it
    playback: Target | None = None  # where that song is
    queue: list[QueueItem] = field(default_factory=list)


class PositionGuess:
    """Tracks the position for players that don't report one to Windows."""

    def __init__(self) -> None:
        self._key = None
        self._position = 0.0
        self._at = 0.0

    def update(self, key, playing: bool, now: float) -> float:
        if key != self._key:
            self._key, self._position = key, 0.0
        elif playing:
            self._position += now - self._at
        self._at = now
        return self._position


class PartyEngine(QObject):
    view_changed = pyqtSignal(object)  # PartyView
    command_received = pyqtSignal(str, str, bool)  # action, who asked, already done
    skip_player = pyqtSignal()  # press "next" on the host's own player
    search_done = pyqtSignal(list, str)  # songs, problem
    open_page = pyqtSignal(str)

    def __init__(self, config: Config, transport=MqttTransport) -> None:
        super().__init__()
        self._config = config
        self._make_transport = transport
        self._local = None  # latest media.Track, replaced from the UI thread
        self._guess = PositionGuess()
        self._session: PartySession | None = None
        self._party: asyncio.Task | None = None
        self._login: asyncio.Task | None = None
        self._search: asyncio.Task | None = None
        self._code = ""
        self._online = False
        self._message = ""
        self._follower: Follower | None = None
        self._service = ""
        self._leader: LeaderQueue | None = None  # when hosting
        self._host_site = ""  # whose tab the host is listening to
        self._tab: tuple[str, PlayerState | None, float] | None = None
        self._last_host = HostState(None, False, 0.0)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="party", daemon=True)

    # Called from the UI thread

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        if not self._thread.is_alive():
            return
        asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop)
        self._thread.join(timeout=4)

    def create(self, code: str) -> None:
        self._post(self._begin, code, True)

    def join(self, code: str) -> None:
        self._post(self._begin, code, False)

    def leave(self) -> None:
        self._post(self._end, "")

    def set_local_track(self, track) -> None:
        self._local = track

    def settings_changed(self) -> None:
        self._post(self._settings_changed)

    def connect_spotify(self) -> None:
        self._post(self._start_login)

    def disconnect_spotify(self) -> None:
        self._post(self._forget_spotify)

    def redirect(self, action: str) -> str | None:
        """Guests send a button press to the host.

        Returns None when this PC should handle it itself, otherwise a line to
        show the player.
        """
        session = self._session
        if session is None or session.host_id is None:
            return None
        if session.host:
            if action == "next" and self._leader and self._leader.holding:
                self._post(self._start_skip)
                return ""
            return None
        if not session.host_allows_control:
            return "Only the host can control the music"
        self._post(session.request, action)
        return "Sent to the host"

    def search(self, text: str) -> None:
        self._post(self._start_search, text)

    def add(self, song: Song) -> None:
        self._post(self._with_session, "add", song)

    def remove(self, item_id: str) -> None:
        self._post(self._with_session, "remove", item_id)

    def music_tabs(self):
        """A future with what open music tabs are playing."""
        return asyncio.run_coroutine_threadsafe(self._read_tabs(), self._loop)

    def _post(self, callback, *args) -> None:
        self._loop.call_soon_threadsafe(callback, *args)

    # Everything below runs on the party thread

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._bridge = BrowserBridge(self._publish)
        self._spotify = SpotifyAccount()
        self._player_lock = asyncio.Lock()  # one search or player command at a time
        self._loop.create_task(self._start_bridge())
        self._loop.run_forever()
        self._loop.close()

    async def _start_bridge(self) -> None:
        try:
            await self._bridge.start()
        except OSError:
            self._message = "Browser link unavailable: another program is using its port"
        self._publish()

    async def _shutdown(self) -> None:
        try:
            party = self._party
            self._end("")
            if party:
                await asyncio.wait([party], timeout=2)
            if self._login:
                self._login.cancel()
            await asyncio.wait_for(self._bridge.stop(), 1)
        except Exception:
            traceback.print_exc()
        finally:
            self._loop.stop()

    def _publish(self) -> None:
        session = self._session
        members = []
        if session:
            me = self._config.party_name or "Player"
            members = [
                MemberView(me, session.host, session.status.text, session.status.ok, me=True)
            ]
            others = sorted(session.members.values(), key=lambda m: (not m.host, m.name.lower()))
            members += [
                MemberView(
                    m.name, m.host, m.status, m.ok, other_version=m.version.split(".")[0] != __version__.split(".")[0]
                )
                for m in others
            ]
        self.view_changed.emit(
            PartyView(
                code=self._code,
                host=bool(session and session.host),
                online=self._online,
                members=members,
                status=session.status if session else Status(""),
                extension=self._bridge.connected,
                sites=self._bridge.sites,
                spotify=self._spotify.connected,
                message=self._message,
                now_playing=session.now_playing if session else None,
                playback=session.playback if session else None,
                queue=list(session.items) if session else [],
            )
        )

    def _settings_changed(self) -> None:
        if self._session:
            self._session.announce()
        self._publish()

    # Party

    def _begin(self, code: str, host: bool) -> None:
        self._end("")
        self._code, self._message = code, ""
        self._party = self._loop.create_task(self._run_party(code, host))

    def _end(self, message: str) -> None:
        if self._party:
            self._party.cancel()
        self._party = self._session = self._follower = self._leader = None
        self._code, self._online, self._message, self._service = "", False, message, ""
        self._publish()

    async def _run_party(self, code: str, host: bool) -> None:
        sealer = await asyncio.to_thread(Sealer, code)
        session = transport = None

        def connected(online: bool) -> None:
            if self._session is session:
                self._online = online
                if online:
                    session.announce()
                self._publish()

        session = PartySession(
            sealer,
            host,
            name=lambda: self._config.party_name,
            send=lambda payload: transport.send(payload),
            read_host=self._read_host,
            follow=self._follow,
            on_change=self._publish,
            on_command=self._on_command,
            open_control=lambda: self._config.party_open_control,
        )
        transport = self._make_transport(
            self._config.party_broker, sealer.topic, session.receive, connected
        )
        self._session = session
        self._publish()
        leading = self._loop.create_task(self._lead(session)) if host else None
        try:
            await session.run()
            self._party = None
            self._end("The host ended the party")
        except asyncio.CancelledError:
            pass
        except Exception:
            traceback.print_exc()
            self._party = None
            self._end("The party stopped because of an error")
        finally:
            if leading:
                leading.cancel()
            session.leave()
            await transport.close()

    def _with_session(self, method: str, value) -> None:
        if self._session:
            getattr(self._session, method)(value)

    def _on_command(self, action: str, name: str) -> None:
        """A guest pressed a button and we're the host."""
        done = self.redirect(action) is not None
        self.command_received.emit(action, name, done)

    # Adding songs

    def _start_search(self, text: str) -> None:
        if self._search:
            self._search.cancel()
        self._search = self._loop.create_task(self._do_search(text))

    async def _do_search(self, text: str) -> None:
        try:
            player = self._player(self._pick_service())
            async with self._player_lock:
                songs = await player.find(Song(text, ""))
        except PlayerError as error:
            self.search_done.emit([], str(error))
        except Exception:
            traceback.print_exc()
            self.search_done.emit([], "The search didn't work, try again")
        else:
            problem = "" if songs else f"Nothing found on {player.label}"
            self.search_done.emit(songs[:6], problem)

    # Hosting

    async def _read_host(self) -> HostState:
        track = self._local
        if track is None:
            return HostState(None, False, 0.0)
        now = time.monotonic()
        guess = self._guess.update(track.key, track.playing, now)

        if "spotify" not in track.app.lower():
            for site in self._bridge.sites:
                tab = await self._tab_state(site)
                if tab is None or not tab.playing:
                    continue
                if tab.ad:  # guests shouldn't go looking for the advert
                    last = self._last_host
                    return HostState(last.song, False, last.position)
                song = Song(tab.title, tab.artist, tab.duration)
                here = Song(track.title, track.artist)
                if track.title == tab.title or score(here, song) > 0.7:
                    self._host_site = site
                    position = tab.position + time.monotonic() - tab.at
                    return self._remember(HostState(song, True, position))

        song = Song(track.title, track.artist, track.duration)
        reports = track.duration > 0 or track.position > 0
        return self._remember(
            HostState(song, track.playing, track.position_now() if reports else guess)
        )

    def _remember(self, state: HostState) -> HostState:
        self._last_host = state
        return state

    def _start_skip(self) -> None:
        self._skip = self._loop.create_task(self._skip_to_queue())

    async def _skip_to_queue(self) -> None:
        """Hand over the song we were holding back, then go to it."""
        leader = self._leader
        async with self._player_lock:
            try:
                if leader and leader.holding:
                    await leader.step(leader.player, now=True)
                    await asyncio.sleep(0.5)  # Spotify needs a moment to take it in
            except PlayerError as error:
                if self._session:
                    self._session.problem = str(error)
            except Exception:
                traceback.print_exc()
            self.skip_player.emit()
            await asyncio.sleep(0.5)

    async def _lead(self, session: PartySession) -> None:
        """Keep the party's songs in our own music app's queue."""
        queue, leader, players = session.queue, LeaderQueue(session.queue), {}
        self._leader = leader
        due, revision, heard, notice_until = 0.0, -1, None, 0.0
        while True:
            now, track = time.monotonic(), self._local
            left = track.duration - track.position_now() if track and track.duration else 999
            key = track and (track.key, left < ADD_BEFORE_END)  # it may be moved near its end
            if leader.busy and (now >= due or queue.revision != revision or key != heard):
                changed, heard, revision = key != heard, key, queue.revision
                try:
                    service = self._service = self._pick_service()
                    if service not in players:
                        players[service] = self._player(service)
                    player = players[service]
                    async with self._player_lock:
                        problem = await leader.step(player, idle=track is None)
                    due = time.monotonic() + player.look_seconds
                    if leader.hurried:
                        due = 0.0
                    elif changed:  # the service itself may hear of the new song later
                        due = min(due, time.monotonic() + 1.5)
                    if problem:
                        session.problem, notice_until = problem, time.monotonic() + 8
                    elif time.monotonic() >= notice_until:
                        session.problem = ""
                except PlayerError as error:
                    session.problem, due = str(error), time.monotonic() + 3
                except Exception:
                    traceback.print_exc()
                    due = time.monotonic() + 3
            elif not leader.busy and now >= notice_until:
                session.problem = ""
            await asyncio.sleep(0.1)

    async def _read_tabs(self) -> list[PlayerState]:
        """Always asks afresh, so a song that has just started is recognised."""
        states = []
        for site in self._bridge.sites:
            try:
                states.append(await BrowserPlayer(self._bridge, site).state())
            except PlayerError:
                pass
        return [state for state in states if state]

    async def _tab_state(self, site: str) -> PlayerState | None:
        now = time.monotonic()
        if self._tab and self._tab[0] == site and now - self._tab[2] < 1:
            return self._tab[1]
        try:
            state = await BrowserPlayer(self._bridge, site).state()
        except PlayerError:
            state = None
        self._tab = (site, state, now)
        return state

    # Following

    def _pick_service(self) -> str:
        """The service to play on, or raises with what's missing."""
        ready = list(self._bridge.sites) + (["spotify"] if self._spotify.connected else [])
        if self._session and self._session.host and (playing := self._host_service()):
            if playing in ready:
                return playing
            raise PlayerError("Connect Spotify on the Connections page")
        wanted = self._config.party_service
        if wanted != "auto":
            if wanted in ready:
                return wanted
            if wanted == "spotify":
                raise PlayerError("Connect Spotify on the Connections page")
            if self._bridge.connected:
                raise PlayerError(f"Open {SITES[wanted]} in your browser")
            raise PlayerError("Set up a music service on the Connections page")
        if self._service in ready:
            return self._service
        if not ready:
            raise PlayerError("Open a music site in your browser, or connect Spotify")
        track = self._local
        if track and "spotify" in track.app.lower() and "spotify" in ready:
            return "spotify"
        return ready[0]

    def _host_service(self) -> str:
        """What the host is listening to; the queue belongs there."""
        track, sites = self._local, self._bridge.sites
        if track is None:
            return ""
        if "spotify" in track.app.lower():
            return "spotify"
        if is_apple_app(track.app):
            raise PlayerError("Play Apple Music in your browser to use the queue")
        return self._host_site if self._host_site in sites else (sites or [""])[0]

    async def _follow(self, target: Target) -> tuple[Status, float]:
        try:
            service = self._pick_service()
            if self._follower is None or service != self._service:
                old, self._service = self._follower, service
                self._follower = Follower(self._player(service))
                if old:
                    try:
                        await old.player.pause()
                    except PlayerError:
                        pass  # it's gone, which is as good as paused
            follower = self._follower
            async with self._player_lock:
                status = await follower.step(target)
            if target.song and follower.length:
                self._session.heard(target.song, follower.length)
            if status.ok and status.text == "In sync":
                status = Status(f"In sync on {follower.player.label}")
            return status, follower.wait
        except PlayerError as error:
            return Status(str(error), ok=False), 3.0

    def _player(self, service: str) -> Player:
        if service == "spotify":
            return SpotifyPlayer(self._spotify)
        return BrowserPlayer(self._bridge, service)

    # Spotify sign-in

    def _start_login(self) -> None:
        if self._login and not self._login.done():
            self._login.cancel()
        self._login = self._loop.create_task(self._do_login())

    async def _do_login(self) -> None:
        self._message = "Finish signing in to Spotify in your browser"
        self._publish()
        try:
            await self._spotify.login(self._config.spotify_client_id, self.open_page.emit)
            self._message = "Spotify connected"
        except PlayerError as error:
            self._message = str(error)
        self._publish()

    def _forget_spotify(self) -> None:
        self._spotify.disconnect()
        self._message = ""
        self._publish()
