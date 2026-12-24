"""The party's shared queue: the songs Musync put in the host's own music app.

The host's app plays them and carries on with its playlist afterwards. This
keeps the list everyone sees in step with it, and `LeaderQueue` makes the
changes people ask for.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field, replace

from .follower import Player, PlayerError, Queued, Unavailable
from .matching import Song, rank

MAX_ITEMS = 50


@dataclass(frozen=True)
class QueueItem:
    id: str
    song: Song
    by: str  # who added it

    @staticmethod
    def new(song: Song, by: str) -> "QueueItem":
        # The song id only means something on the service it was found on.
        return QueueItem(secrets.token_hex(6), replace(song, id=""), by)


@dataclass(frozen=True)
class HostState:
    song: Song | None
    playing: bool
    position: float  # right now
    by: str = ""  # who queued it; empty for the host's own music


@dataclass
class PartyQueue:
    items: list[QueueItem] = field(default_factory=list)  # still to be played
    current: QueueItem | None = None  # playing now, if it came from the queue
    revision: int = 0
    placed: set[str] = field(default_factory=set)  # those of `items` in the host's app
    unwanted: list[str] = field(default_factory=list)  # removed, but still in the app
    _known: dict[str, QueueItem] = field(default_factory=dict)

    def add(self, item: QueueItem) -> bool:
        if len(self.items) >= MAX_ITEMS or item.id in self._known:
            return False
        self._known[item.id] = item
        self._change([*self.items, item])
        return True

    def remove(self, item_id: str) -> bool:
        kept = [i for i in self.items if i.id != item_id]
        if len(kept) == len(self.items):
            return False
        if item_id in self.placed:
            self.placed.discard(item_id)
            self.unwanted.append(item_id)
        self._change(kept)
        return True

    def _change(self, items: list[QueueItem]) -> None:
        if items != self.items:
            self.items = items
            self.revision += 1

    @property
    def busy(self) -> bool:
        """Whether there's a reason to look at the host's app at all."""
        return bool(self.items or self.unwanted or self.current)

    @property
    def waiting(self) -> QueueItem | None:
        """The next song that isn't in the host's app yet."""
        return next((i for i in self.items if i.id not in self.placed), None)

    def put(self, item: QueueItem) -> None:
        """`item` is in the host's app now."""
        if item in self.items:
            self.placed.add(item.id)
        else:
            self.unwanted.append(item.id)  # removed in the meantime

    def mirror(self, app: Queued) -> None:
        """Take over what the host's app has: played, moved or removed songs."""
        self.current = self._known.get(app.current)
        ahead = [
            self._known[tag]
            for tag in app.upcoming
            if tag in self._known and tag not in self.unwanted
        ]
        found = {i.id for i in ahead}
        # Starting another playlist wipes the app's queue. Those songs go back in.
        left = [
            i
            for i in self.items
            if i.id not in found
            and i.id != app.current
            and (i.id not in self.placed or app.replaced)
        ]
        self.placed = found
        self._change((ahead + left)[:MAX_ITEMS])


class LeaderQueue:
    """Puts the party's songs in the host's music app, and takes them out."""

    def __init__(self, queue: PartyQueue) -> None:
        self._queue = queue
        self.player: Player | None = None
        self._found: dict[str, list[Song]] = {}  # for songs that are held back

    @property
    def holding(self) -> bool:
        """Whether the next song isn't in the host's app yet, on purpose."""
        late = self.player is not None and self.player.adds_late
        return late and not self._queue.placed and self._queue.waiting is not None

    @property
    def hurried(self) -> bool:
        """Whether there's something to do right away."""
        if self.player and self.player.adds_late:
            return self._unchecked() is not None
        return self._queue.waiting is not None

    def _unchecked(self) -> QueueItem | None:
        return next((i for i in self._queue.items if i.id not in self._found), None)

    @property
    def busy(self) -> bool:
        return self._queue.busy or bool(self.player and self.player.skipping)

    async def step(self, player: Player, idle: bool = False, now: bool = False) -> str:
        """Do what's needed next. Returns a problem to show, if any.

        `idle` means nothing at all is loaded in the host's player, `now` that
        a song that is held back is needed right away.
        """
        queue = self._queue
        if self.player is not player:
            await self._move_to(player)
        while queue.unwanted:
            await player.dequeue(queue.unwanted[0])
            queue.unwanted.pop(0)
        if queue.placed or queue.current or player.skipping or player.adds_late:
            app = await player.queued()
            if app:
                queue.mirror(app)
        item = queue.waiting
        if player.adds_late and not (item and not queue.placed and (now or player.ending)):
            item = self._unchecked()  # no hurry, but find out whether it's there
            return await self._find(item, player) if item else ""
        if item is None:
            return ""
        if not player.adds_late or item.id not in self._found:
            if problem := await self._find(item, player):
                return problem
        matches = self._found[item.id]
        for song in matches[:3]:
            if item not in queue.items:
                return ""  # removed while we were looking for it
            try:
                await player.enqueue(song, item.id, idle)
            except Unavailable:
                continue
            queue.put(item)
            return ""
        queue.remove(item.id)
        return f"{player.label} can't play {item.song.title[:30]}"

    async def _find(self, item: QueueItem, player: Player) -> str:
        found = rank(item.song, await player.find(item.song))
        if found:
            self._found[item.id] = found
            return ""
        self._queue.remove(item.id)
        return f"Couldn't find {item.song.title[:30]} on {player.label}"

    async def _move_to(self, player: Player) -> None:
        """The host switched services: take our songs along."""
        old, self.player = self.player, player
        self._found.clear()
        queue = self._queue
        leftover = [*queue.placed, *queue.unwanted]
        queue.placed, queue.unwanted, queue.current = set(), [], None
        if old:
            try:
                for tag in leftover:
                    await old.dequeue(tag)
            except PlayerError:
                pass  # it's closed, and its queue with it
