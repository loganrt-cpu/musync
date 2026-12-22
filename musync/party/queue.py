"""The party's shared queue. The host's app owns it; everyone can change it.

Two modes:
- a queued song is playing: the queue keeps its own clock and everyone,
  host included, follows it;
- otherwise the party hears whatever the host's own player is playing.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, replace

from .matching import Song

MAX_ITEMS = 50
LEAD_IN = 1.5  # a song's clock starts below zero, giving players time to load
IDLE_SECONDS = 1.5  # how long the host's player must be quiet before we take over
RESTART_AFTER = 5.0  # past this, "previous" restarts the song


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


class PartyQueue:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.items: list[QueueItem] = []
        self.current: QueueItem | None = None
        self.revision = 0
        self._clock = clock
        self._history: list[QueueItem] = []
        self._playing = False
        self._position = 0.0
        self._at = 0.0
        self._waiting_for: tuple | None = None  # host's own song we let finish
        self._idle_since: float | None = None

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def position(self) -> float:
        return self._position + (self._clock() - self._at if self._playing else 0.0)

    # Changes

    def add(self, item: QueueItem) -> bool:
        if len(self.items) >= MAX_ITEMS or any(i.id == item.id for i in self.items):
            return False
        self.items.append(item)
        self.revision += 1
        return True

    def remove(self, item_id: str) -> bool:
        kept = [i for i in self.items if i.id != item_id]
        if len(kept) == len(self.items):
            return False
        self.items = kept
        self.revision += 1
        return True

    def set_length(self, song: Song, length: float) -> None:
        """Fill in a length the search didn't know, once somebody's player does."""
        if self.current and self.current.song == song and not song.duration and length > 0:
            self.current = replace(self.current, song=replace(song, duration=length))

    # Controls

    def handles(self, action: str) -> bool:
        """False if `action` should go to the host's own player instead."""
        if action == "next":
            return bool(self.items)
        return self.current is not None

    def do(self, action: str) -> None:
        if action == "next":
            self._advance()
        elif self.current is None:
            return
        elif action == "play_pause":
            self._position, self._at, self._playing = self.position, self._clock(), not self._playing
        elif action == "previous":
            if self.position < RESTART_AFTER and self._history:
                self.items.insert(0, self.current)
                self.revision += 1
                self._start(self._history.pop())
            else:
                self._start(self.current)

    def finish(self) -> None:
        """Hand the party back to the host's own player."""
        self._history = self._history[-19:] + ([self.current] if self.current else [])
        self.current = self._waiting_for = self._idle_since = None

    def _start(self, item: QueueItem) -> None:
        self.current = item
        self._position, self._at, self._playing = -LEAD_IN, self._clock(), True

    def _advance(self) -> None:
        self.finish()
        if self.items:
            item = self.items.pop(0)
            self.revision += 1
            self._start(item)

    # Playback

    def step(self, own: HostState) -> HostState:
        """What the party should hear now, given what the host's player does."""
        if self.current:
            length = self.current.song.duration
            if length and self.position >= length:
                self._advance()
        elif self.items and self._own_music_done(own):
            self._advance()
        if self.current:
            return HostState(self.current.song, self._playing, self.position, self.current.by)
        if not self.items:
            self._waiting_for = self._idle_since = None
        return own

    def _own_music_done(self, own: HostState) -> bool:
        """Let the host's current song finish before the queue takes over."""
        now = self._clock()
        if own.song is None or not own.playing:
            if self._idle_since is None:
                self._idle_since = now
            return now - self._idle_since >= IDLE_SECONDS
        self._idle_since = None
        if self._waiting_for is None:
            self._waiting_for = own.song.key
        return own.song.key != self._waiting_for
