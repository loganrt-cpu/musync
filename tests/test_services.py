import asyncio
import base64
import hashlib
import json
import time
from pathlib import Path

import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

from rl_music_overlay.party.browser import EXTENSION_ORIGIN, BrowserBridge, BrowserPlayer
from rl_music_overlay.party.engine import PositionGuess
from rl_music_overlay.party.follower import PlayerError
from rl_music_overlay.party.matching import Song
from rl_music_overlay.party.spotify import SpotifyAccount, SpotifyPlayer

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
