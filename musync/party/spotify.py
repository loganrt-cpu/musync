"""Plays songs in an already open Spotify app, through Spotify's official API."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .. import win32
from ..config import CONFIG_PATH
from .follower import Player, PlayerError, PlayerState, Queued
from .matching import Song, cover_address, score, search_text

TOKEN_PATH = CONFIG_PATH.with_name("spotify_token.bin")
CALLBACK_PORT = 47832
REDIRECT_URI = f"http://127.0.0.1:{CALLBACK_PORT}/callback"
SCOPES = "user-read-playback-state user-modify-playback-state"
LOGIN_SECONDS = 180
ADD_BEFORE_END = 20.0  # leaves room for crossfading, which is up to 12 s


class SpotifyAccount:
    """Sign-in (OAuth with PKCE, so no secret is needed) and API requests."""

    def __init__(self, token_path: Path = TOKEN_PATH) -> None:
        self._path = token_path
        self._token = self._load()
        self._lock = asyncio.Lock()
        self._blocked_until = 0.0

    @property
    def connected(self) -> bool:
        return self._token is not None

    # Token storage, encrypted for this Windows user

    def _load(self) -> dict | None:
        try:
            token = json.loads(win32.unprotect(self._path.read_bytes()))
            return token if token.get("refresh_token") and token.get("client_id") else None
        except (OSError, ValueError, AttributeError):
            return None

    def _store(self, client_id: str, raw: dict) -> None:
        old = self._token or {}
        self._token = {
            "client_id": client_id,
            "access_token": raw["access_token"],
            "refresh_token": raw.get("refresh_token") or old.get("refresh_token"),
            "expires": time.time() + raw.get("expires_in", 3600) - 60,
        }
        self._path.write_bytes(win32.protect(json.dumps(self._token).encode()))

    def disconnect(self) -> None:
        self._token = None
        self._path.unlink(missing_ok=True)

    # Sign-in

    async def login(self, client_id: str, open_page: Callable[[str], None]) -> None:
        if not re.fullmatch(r"[0-9a-f]{32}", client_id):
            raise PlayerError("That doesn't look like a Spotify Client ID (32 letters and digits)")
        verifier = secrets.token_urlsafe(64)
        state = secrets.token_urlsafe(16)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        answer = asyncio.get_running_loop().create_future()

        async def handle(reader, writer) -> None:
            try:
                line = await asyncio.wait_for(reader.readline(), 5)
                target = urllib.parse.urlsplit(line.decode("latin-1").split(" ")[1])
                query = dict(urllib.parse.parse_qsl(target.query))
                ours = target.path == "/callback" and query.get("state") == state
                text = "Done. You can close this tab." if ours else "Not found."
                writer.write(
                    f"HTTP/1.1 {'200 OK' if ours else '404 Not Found'}\r\n"
                    "Content-Type: text/plain; charset=utf-8\r\n"
                    f"Content-Length: {len(text)}\r\nConnection: close\r\n\r\n{text}".encode()
                )
                await writer.drain()
                if ours and not answer.done():
                    answer.set_result(query)
            except (IndexError, OSError, TimeoutError, ValueError):
                pass
            finally:
                writer.close()

        try:
            server = await asyncio.start_server(handle, "127.0.0.1", CALLBACK_PORT)
        except OSError:
            raise PlayerError("A Spotify sign-in is already in progress") from None
        async with server:
            open_page(
                "https://accounts.spotify.com/authorize?"
                + urllib.parse.urlencode(
                    {
                        "client_id": client_id,
                        "response_type": "code",
                        "redirect_uri": REDIRECT_URI,
                        "scope": SCOPES,
                        "state": state,
                        "code_challenge_method": "S256",
                        "code_challenge": challenge.decode().rstrip("="),
                    }
                )
            )
            try:
                query = await asyncio.wait_for(answer, LOGIN_SECONDS)
            except TimeoutError:
                raise PlayerError("Spotify sign-in timed out") from None
        if "code" not in query:
            raise PlayerError("Spotify sign-in was cancelled")
        raw = await self._token_request(
            {
                "grant_type": "authorization_code",
                "code": query["code"],
                "redirect_uri": REDIRECT_URI,
                "client_id": client_id,
                "code_verifier": verifier,
            }
        )
        self._store(client_id, raw)

    async def _token_request(self, form: dict) -> dict:
        request = urllib.request.Request(
            "https://accounts.spotify.com/api/token",
            data=urllib.parse.urlencode(form).encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        status, body, _ = await asyncio.to_thread(self._fetch, request)
        if status != 200:
            if status == 400 and form["grant_type"] == "refresh_token":
                self.disconnect()
            raise PlayerError("Spotify sign-in failed, connect it again")
        return body

    # Requests

    @staticmethod
    def _fetch(request: urllib.request.Request) -> tuple[int, dict, dict]:
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                status, data, headers = response.status, response.read(), response.headers
        except urllib.error.HTTPError as error:
            status, data, headers = error.code, error.read(), error.headers
        except OSError:
            raise PlayerError("Can't reach Spotify") from None
        try:
            body = json.loads(data) if data else {}
        except ValueError:
            body = {}
        return status, body if isinstance(body, dict) else {}, dict(headers)

    async def _access_token(self) -> str:
        async with self._lock:
            if self._token is None:
                raise PlayerError("Connect Spotify first")
            if time.time() >= self._token["expires"]:
                client_id = self._token["client_id"]
                raw = await self._token_request(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": self._token["refresh_token"],
                        "client_id": client_id,
                    }
                )
                self._store(client_id, raw)
            return self._token["access_token"]

    async def request(self, method: str, path: str, query: dict | None = None, body=None) -> dict:
        if time.monotonic() < self._blocked_until:
            raise PlayerError("Spotify asked us to slow down, retrying soon")
        url = f"https://api.spotify.com/v1{path}"
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = json.dumps(body or {}).encode() if method == "PUT" else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", "Bearer " + await self._access_token())
        if data:
            request.add_header("Content-Type", "application/json")
        status, answer, headers = await asyncio.to_thread(self._fetch, request)
        if status < 300:
            return answer

        error = answer.get("error")
        error = error if isinstance(error, dict) else {}
        reason = f"{error.get('reason', '')} {error.get('message', '')}".lower()
        if status == 429:
            retry = {k.lower(): v for k, v in headers.items()}.get("retry-after", "5")
            self._blocked_until = time.monotonic() + (int(retry) if retry.isdigit() else 5)
            raise PlayerError("Spotify asked us to slow down, retrying soon")
        if status == 401:
            if self._token:
                self._token["expires"] = 0  # refresh on the next try
            raise PlayerError("Reconnecting to Spotify")
        if "premium" in reason:
            raise PlayerError("Spotify only allows this with a Premium account")
        if status == 403 and "restriction" in reason:
            return {}  # already paused / already playing
        if status == 403:
            raise PlayerError("Spotify refused. Is this account added to your Spotify app?")
        if status == 404 and "device" in reason:
            raise PlayerError("Open Spotify on this PC")
        raise PlayerError(f"Spotify error {status}")


@dataclass
class _Entry:
    """A song we added to Spotify's queue."""

    tag: str
    song: Song
    wanted: bool = True
    seen: bool = False  # in the queue Spotify reports
    missed: int = 0


class SpotifyPlayer(Player):
    label = "Spotify"
    tolerance = 1.2
    poll_seconds = 3.0  # stay well inside the rate limit
    end_margin = 0.9  # commands go through Spotify's servers
    adds_late = True

    def __init__(self, account: SpotifyAccount) -> None:
        self._account = account
        self._wanted: Song | None = None
        self._entries: list[_Entry] = []  # in the order Spotify will play them
        self._playing: Song | None = None  # as of the last look
        self._tag = ""  # of the song playing now, if it's ours
        self._looks = 0
        self._position = 0.0
        self._left = 999.0  # seconds of the current song

    async def find(self, song: Song) -> list[Song]:
        result = await self._account.request(
            "GET", "/search", {"q": search_text(song), "type": "track", "limit": 10}
        )
        items = (result.get("tracks") or {}).get("items") or []
        return [self._song(item) for item in items if item]

    @staticmethod
    def _song(item: dict) -> Song:
        images = (item.get("album") or {}).get("images") or []
        images = sorted((i.get("width") or 0, i.get("url") or "") for i in images)
        big_enough = [url for width, url in images if width >= 100]
        return Song(
            item.get("name") or "",
            ", ".join(a.get("name") or "" for a in item.get("artists") or []),
            (item.get("duration_ms") or 0) / 1000,
            item.get("id") or "",
            cover_address(big_enough[0]) if big_enough else "",
        )

    async def play(self, song: Song, position: float) -> None:
        devices = (await self._account.request("GET", "/me/player/devices")).get("devices") or []
        devices = [d for d in devices if d.get("id") and not d.get("is_restricted")]
        if not devices:
            raise PlayerError("Open Spotify on this PC")
        devices.sort(key=lambda d: (not d.get("is_active"), d.get("type") != "Computer"))
        self._wanted = song
        await self._account.request(
            "PUT",
            "/me/player/play",
            {"device_id": devices[0]["id"]},
            {"uris": [f"spotify:track:{song.id}"], "position_ms": round(position * 1000)},
        )

    async def pause(self) -> None:
        await self._account.request("PUT", "/me/player/pause")

    async def resume(self) -> None:
        await self._account.request("PUT", "/me/player/play")

    async def seek(self, position: float) -> None:
        await self._account.request(
            "PUT", "/me/player/seek", {"position_ms": round(position * 1000)}
        )

    async def state(self) -> PlayerState | None:
        asked = time.monotonic()
        raw = await self._account.request("GET", "/me/player")
        if not raw:
            return None
        ad = raw.get("currently_playing_type") == "ad"
        item = raw.get("item")
        if not item and not ad:
            return None
        song = self._song(item or {})
        found = song.id
        # Spotify may swap in the same recording under a regional id.
        if self._wanted and found != self._wanted.id and score(self._wanted, song) > 0.9:
            found = self._wanted.id
        return PlayerState(
            id=found,
            duration=song.duration,
            position=(raw.get("progress_ms") or 0) / 1000,
            playing=raw.get("is_playing") is True,
            at=(asked + time.monotonic()) / 2,
            ad=ad,
            title=song.title,
            artist=song.artist,
        )

    # Spotify can add to its queue but not take anything out of it, nor say
    # which entries are ours. So it gets one song at a time, at the last moment.
    # If that one is removed after all, it's skipped when it comes up.

    @property
    def ending(self) -> bool:
        return self._left <= ADD_BEFORE_END

    @property
    def look_seconds(self) -> float:
        if self._entries:
            return self.poll_seconds
        return min(8.0, max(1.0, self._left - ADD_BEFORE_END))

    async def enqueue(self, song: Song, tag: str, idle: bool) -> None:
        state = await self.state()
        if state is None:
            if not idle:
                raise PlayerError("Press play in Spotify to add the queue to it")
            await self.play(song, 0.0)
            self._wanted, self._playing, self._tag = None, song, tag
            self._position, self._left = 0.0, song.duration or 999.0
            return
        await self._notice(state)
        for entry in self._entries:
            if not entry.wanted and entry.song.id == song.id:  # removed, but wanted again
                entry.tag, entry.wanted = tag, True
                return
        await self._account.request("POST", "/me/player/queue", {"uri": f"spotify:track:{song.id}"})
        self._entries.append(_Entry(tag, song))

    async def dequeue(self, tag: str) -> None:
        for entry in self._entries:
            if entry.tag == tag:
                entry.wanted = False

    @property
    def skipping(self) -> bool:
        return any(not entry.wanted for entry in self._entries)

    async def queued(self) -> Queued | None:
        state = await self.state()
        if state is None:
            self._left = 0.0  # nothing to wait for
            return None
        await self._notice(state)
        self._looks += 1
        if self._entries and self._looks % 3 == 0:
            await self._drop_missing()
        return Queued(self._tag, tuple(e.tag for e in self._entries if e.wanted))

    @staticmethod
    def _same(a: Song, b: Song) -> bool:
        return a.id == b.id or score(a, b) > 0.9  # ids differ between countries

    async def _notice(self, state: PlayerState) -> None:
        """Work out whether a new song is one of ours."""
        song = Song(state.title, state.artist, state.duration, state.id)
        if state.ad:
            self._left = 999.0
            return
        restarted = state.position < min(15.0, self._position - 10)
        self._position = state.position
        self._left = state.duration - state.position if state.duration else 999.0
        if self._playing is None:  # it was playing before we queued anything
            self._playing = song
            return
        number = next((n for n, e in enumerate(self._entries) if self._same(e.song, song)), None)
        if self._same(self._playing, song) and not (restarted and number is not None):
            return  # the same song twice in a row only counts if it began again
        if number is not None and not self._entries[number].wanted:
            await self._account.request("POST", "/me/player/next")  # retried if this fails
        self._playing, self._tag = song, ""
        if number is not None:
            if self._entries[number].wanted:
                self._tag = self._entries[number].tag
            del self._entries[: number + 1]  # it plays them in order

    async def _drop_missing(self) -> None:
        """Forget songs that were taken out of the queue in Spotify itself."""
        try:
            raw = await self._account.request("GET", "/me/player/queue")
        except PlayerError:
            return  # nice to have, not needed
        ahead = [self._song(item) for item in raw.get("queue") or [] if item]
        for entry in list(self._entries):
            if any(self._same(entry.song, song) for song in ahead):
                entry.seen, entry.missed = True, 0
            elif entry.seen:  # it only lists the first 20
                entry.missed += 1
                if entry.missed >= 2:
                    self._entries.remove(entry)
