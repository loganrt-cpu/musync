"""One party, as seen by one member. Knows nothing about Qt or MQTT."""

from __future__ import annotations

import asyncio
import secrets
import time
import traceback
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace

from .. import __version__
from .follower import Status, Target
from .matching import Song, cover_address, same_song, score
from .protocol import ClockSync, Sealer
from .queue import MAX_ITEMS, HostState, PartyQueue, QueueItem
from .steady import Steady

PRESENCE_SECONDS = 5.0
MEMBER_TIMEOUT = 17.0
STATE_SECONDS = 2.0
QUEUE_SECONDS = 6.0
TICK_SECONDS = 0.25
COVER_ROOM = 4500  # characters of cover addresses in one message
ACTIONS = ("previous", "play_pause", "next")
MESSAGES = {
    "here", "state", "ping", "pong", "command", "bye",
    "queue", "queue_add", "queue_remove",
}  # fmt: skip


@dataclass
class Member:
    id: str
    name: str
    host: bool
    status: str
    seen: float
    ok: bool = True
    version: str = ""


def _text(value, limit: int) -> str:
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def _number(value) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and abs(value) < 1e12:
        return float(value)
    return 0.0


def _pack(song: Song) -> dict:
    packed = {"title": song.title, "artist": song.artist, "duration": song.duration}
    return {**packed, "cover": song.cover} if song.cover else packed


def _pack_queue(items: list[QueueItem]) -> list[dict]:
    """A full queue has to fit in one message, so the last songs may lose their cover."""
    packed, room = [], COVER_ROOM
    for item in items:
        song = _pack(item.song)
        room -= len(item.song.cover)
        if room < 0:
            song.pop("cover", None)
        packed.append({"id": item.id, "song": song, "by": item.by})
    return packed


def _song(raw) -> Song | None:
    if not isinstance(raw, dict) or not _text(raw.get("title"), 200):
        return None
    return Song(
        _text(raw["title"], 200),
        _text(raw.get("artist"), 200),
        max(0.0, _number(raw.get("duration"))),
        cover=cover_address(raw.get("cover")),
    )


def _item(raw) -> QueueItem | None:
    song = _song(raw.get("song")) if isinstance(raw, dict) else None
    if song is None or not _text(raw.get("id"), 32):
        return None
    return QueueItem(_text(raw["id"], 32), song, _text(raw.get("by"), 24) or "Player")


class PartySession:
    def __init__(
        self,
        sealer: Sealer,
        host: bool,
        name: Callable[[], str],
        send: Callable[[bytes], None],
        read_host: Callable[[], Awaitable[HostState]],
        follow: Callable[[Target], Awaitable[tuple[Status, float]]],
        on_change: Callable[[], None],
        on_command: Callable[[str, str], None],
        open_control: Callable[[], bool] = lambda: True,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.id = secrets.token_hex(6)
        self.host = host
        self.members: dict[str, Member] = {}
        self.host_id: str | None = self.id if host else None
        self.host_allows_control = True
        self.ended = False
        self.status = Status("Hosting" if host else "Looking for the host")
        self._sealer = sealer
        self._name = name
        self._send_bytes = send
        self._read_host = read_host
        self._follow = follow
        self._on_change = on_change
        self._on_command = on_command
        self._open_control = open_control
        self._clock = clock
        self.queue = PartyQueue()  # only the host's is used
        self.problem = ""  # what keeps the host's queue from working
        self._steady = Steady(clock)
        self.items: list[QueueItem] = []  # what everyone sees as "up next"
        self.now_playing: tuple[Song, str] | None = None  # song, who queued it
        self.playback: Target | None = None  # where that song is, by our clock
        self._queue_sent = (-1, 0.0)  # revision, when
        self._sync = ClockSync()
        self._seq = 0
        self._last_seq: dict[str, int] = {}
        self._remote: dict | None = None  # host's last "state", with our arrival time
        self._sent: tuple[HostState, float] | None = None
        self._last_command = float("-inf")
        self._next_presence = 0.0
        self._next_ping = 0.0

    # Sending

    def _send(self, kind: str, **fields) -> None:
        self._seq += 1
        self._send_bytes(
            self._sealer.seal({"type": kind, "from": self.id, "seq": self._seq, **fields})
        )

    def announce(self) -> None:
        self._next_presence = self._clock() + PRESENCE_SECONDS
        self._send(
            "here",
            name=_text(self._name(), 24) or "Player",
            host=self.host,
            status=self.status.text,
            ok=self.status.ok,
            version=__version__,
            open=self._open_control(),
        )

    def request(self, action: str) -> bool:
        """Ask the host to skip, pause, etc. False if the host doesn't allow it."""
        if self.host_id is None or not self.host_allows_control:
            return False
        self._send("command", action=action)
        return True

    def add(self, song: Song) -> None:
        item = QueueItem.new(song, _text(self._name(), 24) or "Player")
        if self.host:
            self._change_queue(self.queue.add(item))
        else:
            self._send("queue_add", id=item.id, song=_pack(item.song), by=item.by)

    def remove(self, item_id: str) -> None:
        if self.host:
            self._change_queue(self.queue.remove(item_id))
        else:
            self._send("queue_remove", id=item_id)

    def heard(self, song: Song, length: float) -> None:
        """This player knows how long the song is; tell the host if it doesn't."""
        if song.duration:
            return
        if not self.host:  # hosts up to 2.4 run the queue by it
            self._send("length", song=_pack(song), length=length)

    def leave(self) -> None:
        self._send("bye")

    # Running

    async def run(self) -> None:
        loops = [self._follow_loop()] + ([self._host_loop()] if self.host else [])
        workers = [asyncio.create_task(loop) for loop in loops]
        try:
            while not self.ended:
                self._tick()
                await asyncio.sleep(TICK_SECONDS)
        finally:
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)

    def _tick(self) -> None:
        now = self._clock()
        if now >= self._next_presence:
            self.announce()
        gone = [m for m in self.members.values() if now - m.seen > MEMBER_TIMEOUT]
        for member in gone:
            self._drop(member.id)
        if not self.host and self.host_id and now >= self._next_ping:
            self._next_ping = now + (1.0 if self._sync.count < 5 else 10.0)
            self._send("ping", to=self.host_id, t=now)

    async def _host_loop(self) -> None:
        while True:
            try:
                own = self._steady.update(await self._read_host())
                self._broadcast(self._credit(own))
                self._share_queue()
            except Exception:
                traceback.print_exc()
            await asyncio.sleep(TICK_SECONDS)

    def _credit(self, state: HostState) -> HostState:
        """Say who queued the song, if it came from the queue."""
        item, song = self.queue.current, state.song
        if item is None or song is None:
            return state
        if not same_song(item.song, song) and score(item.song, song) < 0.6:
            return state  # the player has moved on already
        return replace(state, by=item.by, song=replace(song, cover=item.song.cover))

    def _change_queue(self, changed: bool) -> None:
        if changed:
            self._share_queue()

    def _share_queue(self) -> None:
        """Send the queue when it changed, and now and then in case it got lost."""
        now, (revision, sent) = self._clock(), self._queue_sent
        if revision == self.queue.revision and now - sent < QUEUE_SECONDS:
            return
        self._queue_sent = (self.queue.revision, now)
        self._send(
            "queue",
            items=_pack_queue(self.queue.items),
        )
        if self.items != self.queue.items:
            self.items = list(self.queue.items)
            self._on_change()

    def _set_now_playing(self, playback: Target, by: str) -> None:
        now_playing = (playback.song, by) if playback.song else None
        old, now = self.playback, self._clock()
        moved = (
            old is None
            or old.playing != playback.playing
            or abs(old.position_at(now) - playback.position_at(now)) > 1
        )
        if moved or now_playing != self.now_playing:
            self.now_playing, self.playback = now_playing, playback
            self._on_change()

    def _broadcast(self, state: HostState) -> None:
        now = self._clock()
        self._set_now_playing(Target(state.song, state.playing, state.position, now), state.by)
        if self._sent:
            old, at = self._sent
            expected = old.position + (now - at if old.playing else 0)
            same = (
                (old.playing, old.by) == (state.playing, state.by)
                and (old.song and old.song.key) == (state.song and state.song.key)
                and abs(expected - state.position) < 0.7
            )
            if same and now - at < STATE_SECONDS:
                return
        self._sent = (state, now)
        song = state.song
        self._send(
            "state",
            song=song and _pack(song),
            by=state.by,
            playing=state.playing,
            position=state.position,
            at=now,
        )

    async def _follow_loop(self) -> None:
        while True:
            pause = TICK_SECONDS
            target = self.target()
            if target:
                try:
                    status, pause = await self._follow(target)
                except Exception:
                    traceback.print_exc()
                    status, pause = Status("Something went wrong, retrying", ok=False), 3.0
                self._set_status(status)
            elif self.host:
                self._set_status(Status(self.problem or "Hosting", ok=not self.problem))
            until = self._clock() + pause
            while (left := until - self._clock()) > 0:
                await asyncio.sleep(min(left, TICK_SECONDS))
                if self._heading(self.target()) != self._heading(target):
                    break  # a new song or a pause shouldn't have to wait

    @staticmethod
    def _heading(target: Target | None) -> tuple | None:
        return target and (target.song and target.song.key, target.playing)

    def target(self) -> Target | None:
        """What this PC should be playing, by our clock. None: leave it alone."""
        if self.host:
            return None  # the party is hearing our own player
        remote = self._remote
        if remote is None:
            return None
        offset = self._sync.offset
        at = remote["arrived"] if offset is None else remote["at"] - offset
        return Target(remote["song"], remote["playing"], remote["position"], at)

    def _set_status(self, status: Status) -> None:
        if status != self.status:
            self.status = status
            self.announce()
            self._on_change()

    # Receiving

    def receive(self, payload: bytes) -> None:
        message = self._sealer.open(payload)
        if message is None:
            return
        sender, seq = message.get("from"), message.get("seq")
        if not isinstance(sender, str) or len(sender) > 32 or sender == self.id:
            return
        if not isinstance(seq, int) or seq <= self._last_seq.get(sender, 0):
            return  # repeated or out of order
        if sender not in self._last_seq and len(self._last_seq) >= 200:
            return
        self._last_seq[sender] = seq
        if sender in self.members:
            self.members[sender].seen = self._clock()
        handler = getattr(self, f"_got_{message.get('type')}", None)
        if handler and message.get("type") in MESSAGES:
            handler(sender, message)

    def _got_here(self, sender: str, message: dict) -> None:
        new = sender not in self.members
        member = Member(
            sender,
            _text(message.get("name"), 24) or "Player",
            message.get("host") is True,
            _text(message.get("status"), 80),
            self._clock(),
            message.get("ok") is not False,
            _text(message.get("version"), 16),
        )
        old = self.members.get(sender)
        self.members[sender] = member
        if member.host and not self.host and self.host_id is None:
            self.host_id = sender
            self._sync = ClockSync()
            self._next_ping = 0.0
        if sender == self.host_id:
            self.host_allows_control = message.get("open") is True
        if new:
            self.announce()  # so the newcomer sees us right away
            self._sent = None
            self._queue_sent = (-1, 0.0)
        if new or (old.name, old.host, old.status) != (member.name, member.host, member.status):
            self._on_change()

    def _got_state(self, sender: str, message: dict) -> None:
        if self.host or sender != self.host_id:
            return
        song = _song(message.get("song"))
        self._remote = {
            "song": song,
            "playing": message.get("playing") is True,
            "position": max(-5.0, _number(message.get("position"))),
            "at": _number(message.get("at")),
            "arrived": self._clock(),
        }
        self._set_now_playing(self.target(), _text(message.get("by"), 24))

    def _got_ping(self, sender: str, message: dict) -> None:
        if message.get("to") == self.id:
            self._send("pong", to=sender, t=_number(message.get("t")), now=self._clock())

    def _got_pong(self, sender: str, message: dict) -> None:
        if message.get("to") == self.id and sender == self.host_id:
            self._sync.add(_number(message.get("t")), _number(message.get("now")), self._clock())

    def _got_command(self, sender: str, message: dict) -> None:
        action, now = message.get("action"), self._clock()
        if not self.host or not self._open_control() or action not in ACTIONS:
            return
        if sender not in self.members or now - self._last_command < 0.7:
            return
        self._last_command = now
        self._on_command(action, self.members[sender].name)

    def _got_queue(self, sender: str, message: dict) -> None:
        raw = message.get("items")
        if self.host or sender != self.host_id or not isinstance(raw, list):
            return
        items = [item for item in map(_item, raw[:MAX_ITEMS]) if item]
        if items != self.items:
            self.items = items
            self._on_change()

    def _got_queue_add(self, sender: str, message: dict) -> None:
        item = _item(message)
        if self.host and item and sender in self.members:
            by = self.members[sender].name
            self._change_queue(self.queue.add(QueueItem(item.id, item.song, by)))

    def _got_queue_remove(self, sender: str, message: dict) -> None:
        if self.host and sender in self.members:
            self._change_queue(self.queue.remove(_text(message.get("id"), 32)))

    def _got_bye(self, sender: str, _message: dict) -> None:
        self._drop(sender)

    def _drop(self, sender: str) -> None:
        if self.members.pop(sender, None) is None:
            return
        if sender == self.host_id:
            self.ended = True  # nobody left to follow
        self._on_change()
