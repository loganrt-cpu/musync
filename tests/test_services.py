import asyncio
import base64
import hashlib
import json
import time
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from musync.party.browser import EXTENSION_ORIGIN, BrowserBridge, BrowserPlayer
from musync.party.engine import PositionGuess
from musync.party.follower import PlayerError, Queued
from musync.party.matching import Song, cover_address
from musync.party.queue import LeaderQueue, PartyQueue, QueueItem
from musync.party.spotify import SpotifyAccount, SpotifyPlayer

EXTENSION = Path(__file__).parent.parent / "browser_extension"


def test_extension_id_matches_manifest_key():
    key = json.loads((EXTENSION / "manifest.json").read_text())["key"]
    digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    assert EXTENSION_ORIGIN.endswith("".join(chr(97 + int(c, 16)) for c in digest))


def test_bridge_only_accepts_our_extension():
    async def scenario():
        bridge = BrowserBridge(lambda: None)
        await bridge.start(port=0)
        port = bridge._server.sockets[0].getsockname()[1]
        url = f"ws://127.0.0.1:{port}"
        for origin in ("https://evil.example", None):
            with pytest.raises(InvalidStatus):
                await connect(url, origin=origin)

        async with connect(url, origin=EXTENSION_ORIGIN) as link:
            await link.send(json.dumps({"event": "tabs", "sites": ["ytmusic", "other"]}))
            while not bridge.sites:
                await asyncio.sleep(0.01)
            assert bridge.sites == ["ytmusic"]

            finding = asyncio.create_task(BrowserPlayer(bridge, "ytmusic").find(Song("T", "A")))
            asked = json.loads(await link.recv())
            assert (asked["command"], asked["args"]) == ("search", {"query": "A T"})
            song = {"id": "x", "title": "T", "artist": "A", "duration": 9}
            await link.send(json.dumps({"id": asked["id"], "result": {"songs": [song]}}))
            assert await finding == [Song("T", "A", 9.0, "x")]
            with pytest.raises(PlayerError, match="Open SoundCloud"):
                await bridge.call("soundcloud", "state")
        await bridge.stop()

    asyncio.run(scenario())


class FakeAccount(SpotifyAccount):
    def __init__(self, tmp_path, answers):
        super().__init__(tmp_path / "token")
        self.answers, self.sent = answers, []
        self._store("c" * 32, {"access_token": "secret-a", "refresh_token": "secret-r"})

    def _fetch(self, request):
        path = request.full_url.removeprefix("https://api.spotify.com/v1")
        self.sent.append((request.method, path, request.data and json.loads(request.data)))
        return self.answers[path.split("?")[0]]


TRACK = {"id": "t1", "name": "T", "artists": [{"name": "A"}], "duration_ms": 200000}


def test_spotify_token_is_encrypted_and_survives_restart(tmp_path):
    account = FakeAccount(tmp_path, {})
    assert b"secret" not in account._path.read_bytes()
    assert SpotifyAccount(account._path).connected
    account.disconnect()
    assert not SpotifyAccount(account._path).connected


def test_spotify_plays_on_an_open_device_only(tmp_path):
    answers = {
        "/me/player/devices": (200, {"devices": []}, {}),
        "/me/player/play": (204, {}, {}),
        "/me/player": (
            200,
            {"item": {**TRACK, "id": "regional"}, "progress_ms": 5000, "is_playing": True},
            {},
        ),
        "/search": (200, {"tracks": {"items": [TRACK]}}, {}),
    }
    account = FakeAccount(tmp_path, answers)
    player = SpotifyPlayer(account)

    async def scenario():
        [song] = await player.find(Song("T", "A", 200))
        assert song == Song("T", "A", 200.0, "t1")
        with pytest.raises(PlayerError, match="Open Spotify"):
            await player.play(song, 12.5)
        phone = {"id": "phone", "type": "Smartphone"}
        pc = {"id": "pc", "type": "Computer"}
        answers["/me/player/devices"] = (200, {"devices": [phone, pc]}, {})
        await player.play(song, 12.5)
        assert account.sent[-1] == (
            "PUT",
            "/me/player/play?device_id=pc",
            {"uris": ["spotify:track:t1"], "position_ms": 12500},
        )
        state = await player.state()
        assert (state.id, state.position, state.playing) == ("t1", 5.0, True)

    asyncio.run(scenario())


def test_spotify_errors_are_explained(tmp_path):
    def fails(status, headers=None, **error):
        account = FakeAccount(tmp_path, {"/me/player": (status, {"error": error}, headers or {})})
        with pytest.raises(PlayerError) as caught:
            asyncio.run(account.request("GET", "/me/player"))
        return account, str(caught.value)

    assert "Premium" in fails(403, reason="PREMIUM_REQUIRED")[1]
    assert "Open Spotify" in fails(404, message="Player command failed: No active device found")[1]
    account, _ = fails(429, {"Retry-After": "30"})
    assert account._blocked_until > time.monotonic() + 25
    with pytest.raises(PlayerError, match="slow down"):
        asyncio.run(account.request("GET", "/me/player"))
    assert len(account.sent) == 1  # no request while blocked


def test_position_guess():
    guess = PositionGuess()
    assert guess.update("a", True, 10) == 0
    assert guess.update("a", True, 14) == 4
    assert guess.update("a", False, 20) == 4
    assert guess.update("b", True, 21) == 0


def test_spotify_queue(tmp_path):
    def now(track):
        answers["/me/player"] = (200, {"item": track, "progress_ms": 0, "is_playing": True}, {})

    def track(name):
        return {**TRACK, "id": name, "name": f"Song {name}"}

    def song(name):
        return Song(f"Song {name}", "A", 200, name)

    answers = {"/me/player/queue": (200, {"queue": []}, {}), "/me/player/next": (204, {}, {})}
    now(track("mine"))
    account = FakeAccount(tmp_path, answers)
    player = SpotifyPlayer(account)

    def posts():
        return [path for method, path, _ in account.sent if method != "GET"]

    async def scenario():
        for name in "xyz":
            await player.enqueue(song(name), name, False)
        assert posts() == [f"/me/player/queue?uri=spotify%3Atrack%3A{n}" for n in "xyz"]
        await player.dequeue("y")
        assert (await player.queued()).upcoming == ("x", "z")
        now(track("x"))
        assert await player.queued() == Queued("x", ("z",))
        now(track("y"))  # was removed, so it's skipped
        assert (await player.queued()).current == ""
        assert posts()[-1] == "/me/player/next" and len(posts()) == 4
        now(track("z"))
        assert await player.queued() == Queued("z", ())
        now(track("y"))  # from the playlist this time
        assert await player.queued() == Queued("", ())
        assert len(posts()) == 4

        await player.enqueue(song("w"), "w", False)
        answers["/me/player/queue"] = (200, {"queue": [track("w")]}, {})
        for _ in range(3):
            assert (await player.queued()).upcoming == ("w",)
        answers["/me/player/queue"] = (200, {"queue": [track("mine")]}, {})  # removed in Spotify
        for _ in range(6):
            left = (await player.queued()).upcoming
        assert left == ()

    asyncio.run(scenario())


def test_songs_are_held_back_from_spotify_until_needed(tmp_path):
    mine = {**TRACK, "id": "mine", "name": "Mine"}
    current = {"item": mine, "progress_ms": 5000, "is_playing": True}
    answers = {
        "/me/player": (200, current, {}),
        "/me/player/queue": (200, {"queue": [TRACK]}, {}),
        "/me/player/next": (204, {}, {}),
        "/search": (200, {"tracks": {"items": [TRACK]}}, {}),
    }
    account = FakeAccount(tmp_path, answers)
    player, queue = SpotifyPlayer(account), PartyQueue()
    leader = LeaderQueue(queue)

    def step(**how):
        asyncio.run(leader.step(player, **how))
        return [path.split("?")[0][11:] for method, path, _ in account.sent if method == "POST"]

    def add():
        item = QueueItem.new(Song("T", "A", 200), "Ann")
        queue.add(item)
        return item

    for _ in range(3):  # added and removed: Spotify never hears of it
        item = add()
        assert step() == [] and leader.holding
        queue.remove(item.id)
        assert step() == [] and not leader.busy

    item = add()
    assert step(now=True) == ["queue"] and not leader.holding  # someone pressed skip
    queue.remove(item.id)  # too late to take it back, so it's skipped
    step()
    assert not queue.busy and leader.busy
    current.update(item=TRACK, progress_ms=0)
    assert step() == ["queue", "next"] and not leader.busy

    current.update(item=mine, progress_ms=100000)
    add()
    assert step() == ["queue", "next"]
    current.update(progress_ms=185000)
    assert step() == ["queue", "next", "queue"]
    current.update(item=TRACK, progress_ms=0)
    step()
    assert queue.current and queue.items == []


def test_spotify_queue_with_nothing_playing(tmp_path):
    answers = {
        "/me/player": (204, {}, {}),
        "/me/player/devices": (200, {"devices": [{"id": "pc", "type": "Computer"}]}, {}),
        "/me/player/play": (204, {}, {}),
    }
    player = SpotifyPlayer(FakeAccount(tmp_path, answers))
    with pytest.raises(PlayerError, match="Press play"):  # its playlist is only paused
        asyncio.run(player.enqueue(Song("T", "A", 200, "t1"), "tag", False))
    asyncio.run(player.enqueue(Song("T", "A", 200, "t1"), "tag", True))
    answers["/me/player"] = (200, {"item": TRACK, "progress_ms": 0, "is_playing": True}, {})
    assert asyncio.run(player.queued()) == Queued("tag", ())


def test_apple_music_app_can_share_but_not_queue():
    from types import SimpleNamespace

    from musync.config import Config
    from musync.media import Track
    from musync.party.engine import PartyEngine

    engine = PartyEngine(Config())
    engine._bridge = SimpleNamespace(sites=["ytmusic", "applemusic"], connected=True)
    engine._spotify = SimpleNamespace(connected=False)
    engine._session = SimpleNamespace(host=True)
    engine.set_local_track(Track("T", "A", "AppleInc.AppleMusicWin_x!App", True, 5, 200, 0))
    with pytest.raises(PlayerError, match="in your browser"):
        engine._pick_service()  # not into a tab nobody listens to
    engine.set_local_track(Track("T", "A", "Chrome", True, 5, 200, 0))
    engine._host_site = "applemusic"
    assert engine._pick_service() == "applemusic"


def test_apple_music_covers():
    art = "https://is1-ssl.mzstatic.com/image/thumb/Music221/v4/7f/7e/e5/7f7ee593-6ce6-254a-3325-789f95c3c5fb/653738346720.png/120x120bb.jpg"
    assert cover_address(art) == art
    assert not cover_address(art.replace("mzstatic.com", "mzstatic.com.evil.net"))
