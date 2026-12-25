"""Plays songs in an already open browser tab, through our browser extension."""

from __future__ import annotations

import asyncio
import itertools
import json
import time
from collections.abc import Callable

from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

from .follower import Player, PlayerError, PlayerState, Queued, Unavailable
from .matching import Song, cover_address, search_text

PORT = 47831
# Follows from the "key" in browser_extension/manifest.json. Browsers don't let
# web pages fake their origin, so no website can talk to the bridge.
EXTENSION_ORIGIN = "chrome-extension://okadfedbbbkbcmiocdegbgamjlmbemhn"
SITES = {"ytmusic": "YouTube Music", "soundcloud": "SoundCloud", "applemusic": "Apple Music"}


class BrowserBridge:
    def __init__(self, on_change: Callable[[], None]) -> None:
        self._on_change = on_change
        self._server = None
        self._links: dict = {}  # connection -> sites open in that browser
        self._pending: dict[int, asyncio.Future] = {}
        self._ids = itertools.count(1)

    @property
    def connected(self) -> bool:
        return bool(self._links)

    @property
    def sites(self) -> list[str]:
        return [s for s in SITES if any(s in sites for sites in self._links.values())]

    async def start(self, port: int = PORT) -> None:
        self._server = await serve(
            self._serve, "127.0.0.1", port, origins=[EXTENSION_ORIGIN], max_size=2**20
        )

    async def stop(self) -> None:
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    async def _serve(self, link) -> None:
        self._links[link] = []
        self._on_change()
        try:
            async for text in link:
                self._receive(link, json.loads(text))
        except (ConnectionClosed, ValueError):
            pass
        finally:
            del self._links[link]
            self._on_change()

    def _receive(self, link, message: dict) -> None:
        if message.get("event") == "tabs":
            sites = [s for s in message.get("sites", []) if s in SITES]
            if sites != self._links[link]:
                self._links[link] = sites
                self._on_change()
            return
        waiting = self._pending.get(message.get("id"))
        if waiting and not waiting.done():
            if "is not a function" in str(message.get("error")):
                waiting.set_exception(PlayerError("Restart your browser to update the extension"))
            elif "error" in message:
                waiting.set_exception(PlayerError(str(message["error"])[:200]))
            else:
                waiting.set_result(message.get("result") or {})

    async def call(self, site: str, command: str, **args) -> dict:
        link = next((k for k, sites in self._links.items() if site in sites), None)
        if link is None:
            raise PlayerError(f"Open {SITES[site]} in your browser")
        number = next(self._ids)
        future = self._pending[number] = asyncio.get_running_loop().create_future()
        try:
            await link.send(
                json.dumps({"id": number, "site": site, "command": command, "args": args})
            )
            return await asyncio.wait_for(future, 20)
        except (TimeoutError, ConnectionClosed):
            raise PlayerError(f"{SITES[site]} stopped answering") from None
        finally:
            del self._pending[number]


class BrowserPlayer(Player):
    def __init__(self, bridge: BrowserBridge, site: str) -> None:
        self.site = site
        self.label = SITES[site]
        # SoundCloud can only be moved along its seek bar, about 1 s per pixel.
        self.tolerance = 1.3 if site == "soundcloud" else 0.6
        self._bridge = bridge

    async def find(self, song: Song) -> list[Song]:
        result = await self._bridge.call(self.site, "search", query=search_text(song))
        return [
            Song(
                str(s["title"]),
                str(s["artist"]),
                float(s["duration"] or 0),
                str(s["id"]),
                self._cover(s),
            )
            for s in result.get("songs", [])
        ]

    def _cover(self, found: dict) -> str:
        if self.site == "ytmusic":  # a wide picture with the square cover in its middle
            return cover_address(f"https://i.ytimg.com/vi/{found['id']}/mqdefault.jpg")
        return cover_address(found.get("cover"))

    async def play(self, song: Song, position: float) -> None:
        await self._bridge.call(self.site, "play", id=song.id, position=position)

    async def pause(self) -> None:
        await self._bridge.call(self.site, "control", action="pause")

    async def resume(self) -> None:
        await self._bridge.call(self.site, "control", action="resume")

    async def seek(self, position: float) -> None:
        await self._bridge.call(self.site, "control", action="seek", position=position)

    async def state(self) -> PlayerState | None:
        asked = time.monotonic()
        raw = (await self._bridge.call(self.site, "state")).get("state")
        if not raw:
            return None
        return PlayerState(
            id=str(raw["id"]),
            duration=float(raw["duration"] or 0),
            position=float(raw["position"] or 0),
            playing=raw["playing"] is True,
            at=(asked + time.monotonic()) / 2,
            ad=raw["ad"] is True,
            title=str(raw["title"]),
            artist=str(raw["artist"]),
            reported=str(raw.get("reported") or ""),
        )

    async def enqueue(self, song: Song, tag: str, idle: bool) -> None:
        result = await self._bridge.call(self.site, "queue", action="add", tag=tag, id=song.id)
        if result.get("unavailable"):
            raise Unavailable(f"{self.label} can't play this song")

    async def dequeue(self, tag: str) -> None:
        await self._bridge.call(self.site, "queue", action="remove", tag=tag)

    async def queued(self) -> Queued | None:
        raw = await self._bridge.call(self.site, "queue", action="list")
        if raw.get("loading"):
            return None
        upcoming = tuple(str(tag) for tag in raw["upcoming"])
        return Queued(str(raw["current"]), upcoming, raw["replaced"] is True)
