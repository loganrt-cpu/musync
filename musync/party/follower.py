"""Makes one music player follow the party host."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, replace

from .matching import Song, rank, same_song


class PlayerError(Exception):
    """Something the listener should be told, in plain words."""


@dataclass(frozen=True)
class PlayerState:
    id: str
    duration: float
    position: float
    playing: bool
    at: float  # local time.monotonic() the position was true
    ad: bool = False
    title: str = ""
    artist: str = ""
    reported: str = ""  # the title the page gives Windows, where known


@dataclass(frozen=True)
class Queued:
    """The party's songs in a player's own queue, by the tags they were given."""

    current: str = ""  # playing now; empty for any other song
    upcoming: tuple[str, ...] = ()
    replaced: bool = False  # another playlist was started since the last look


class Unavailable(PlayerError):
    """The service has the song, but won't play it here."""


class Player(ABC):
    """A service that can be told to play one particular song."""

    label: str
    tolerance = 0.8  # seconds of drift we leave alone
    poll_seconds = 1.0
    # Stop this close to the end, before the player repeats or autoplays.
    end_margin = 0.35
    # For players whose queue can't be taken back: songs are only handed over
    # one at a time, once `ending` says the current one is nearly done.
    adds_late = False
    ending = True
    # A song was removed after that, and has to be skipped when it comes up.
    skipping = False

    @property
    def look_seconds(self) -> float:
        """How long the host's queue can go without a look."""
        return self.poll_seconds

    @abstractmethod
    async def find(self, song: Song) -> list[Song]: ...
    @abstractmethod
    async def play(self, song: Song, position: float) -> None: ...
    @abstractmethod
    async def pause(self) -> None: ...
    @abstractmethod
    async def resume(self) -> None: ...
    @abstractmethod
    async def seek(self, position: float) -> None: ...
    @abstractmethod
    async def state(self) -> PlayerState | None: ...

    # Only the host's player gets these. They must leave its playlist alone.

    @abstractmethod
    async def enqueue(self, song: Song, tag: str, idle: bool) -> None:
        """Play after the current song and what we queued earlier.

        If nothing is loaded (`idle`, or the player can tell), start it.
        """

    @abstractmethod
    async def dequeue(self, tag: str) -> None: ...
    @abstractmethod
    async def queued(self) -> Queued | None:
        """None if it can't be told right now."""


@dataclass(frozen=True)
class Target:
    """What the host is playing. `position` was true at local time `at`."""

    song: Song | None
    playing: bool
    position: float
    at: float

    def position_at(self, now: float) -> float:
        return self.position + (now - self.at if self.playing else 0.0)


@dataclass(frozen=True)
class Status:
    text: str
    ok: bool = True


SETTLE_SECONDS = 6.0  # time a player gets to react to a command
SEEK_COOLDOWN = 4.0
WRONG_LENGTH = 12.0  # seconds; catches 30 s previews and wrong versions
MAX_TRIES = 3
REWIND_SECONDS = 3.0  # players may report 0:00 between songs; a real restart lasts
WAITING = "Waiting for the next song"


class Follower:
    def __init__(self, player: Player, clock: Callable[[], float] = time.monotonic) -> None:
        self.player = player
        self._clock = clock
        self._lead = 0.0  # how late this player lands after a jump
        self.wait = player.poll_seconds  # until the next step
        self._song: Song | None = None
        self._reset()

    def _reset(self) -> None:
        self._matches: list[Song] | None = None
        self._loaded: Song | None = None
        self._loads = 0
        self._resumes = 0
        self._acted_at = float("-inf")
        self._measure_lead = False
        self._silenced = False
        self.length = 0.0  # of the song as this service has it
        self._ends_at: float | None = None  # when our copy runs out, if left alone
        self._ended = False
        self._rewound_at: float | None = None

    async def step(self, target: Target) -> Status:
        self.wait = self.player.poll_seconds
        if target.song is None:
            if self._loaded:
                await self._silence()
            return Status("Waiting for the host to play something")
        if self._song and same_song(self._song, target.song):
            # Keep the first name and length; the host's player may waver.
            length = self._song.duration or target.song.duration
            self._song = replace(self._song, duration=length)
            target = replace(target, song=self._song)
        else:
            self._song = target.song
            self._reset()

        if not target.playing:
            self._ends_at = None
            await self._silence()
            return Status("Paused")

        if self._matches is None:
            self._matches = rank(target.song, await self.player.find(target.song))
        if not self._matches:
            await self._silence()
            return Status(f"Couldn't find this song on {self.player.label}", ok=False)

        self._silenced = False
        now = self._clock()
        if self._loaded is None:
            return await self._load(target, now)

        state = await self.player.state()
        now = self._clock()
        settling = now - self._acted_at < SETTLE_SECONDS
        if state and state.ad:
            self._acted_at = now
            self._ends_at = None
            return Status("Ad playing, will catch up after it")

        if self._ended or self._just_ended(state, now):
            self._ended = True
            if not self._restarted(target, now):
                if state and state.playing:
                    await self.player.pause()
                return Status(WAITING)
            self._ended, self._ends_at = False, None
            return await self._load(target, now)

        remaining = target.song.duration - target.position_at(now) if target.song.duration else 99.0
        if state is None or state.id != self._loaded.id:
            if settling:
                return Status("Loading")
            if remaining < 5:
                return Status(WAITING)
            if self._loads >= MAX_TRIES:
                return Status(f"{self.player.label} won't play this song", ok=False)
            return await self._load(target, now)

        if self._wrong_length(target.song, state):
            self._matches.remove(self._loaded)
            self._loaded, self._loads = None, 0
            return Status("Trying another match")

        self.length = state.duration
        position = state.position + (now - state.at if state.playing else 0.0)
        if state.duration and state.duration - position < self._near_end():
            if self._rewinding(target) and not self._restarted(target, now):
                self._expect_end(state, position, now)
                return Status(WAITING)
        if not state.playing:
            if settling:
                return Status("Loading")
            if remaining < 5:
                return Status(WAITING)
            if self._resumes >= MAX_TRIES:
                return Status(
                    f"{self.player.label} is blocked from playing. Press play there once.", ok=False
                )
            self._resumes += 1
            self._acted_at = now
            await self.player.resume()
            return Status("Loading")

        self._loads = self._resumes = 0
        self._expect_end(state, position, now)
        return await self._correct(target, state, now)

    # The end of a song. Our copy may be shorter than the host's, so it can run
    # out while the host is still on it. Nothing may start it over then.

    def _expect_end(self, state: PlayerState, position: float, now: float) -> None:
        if state.duration and state.playing:
            left = state.duration - position
            self._ends_at = now + left
            self.wait = min(self.wait, max(0.05, left - self.player.end_margin / 2))

    def _just_ended(self, state: PlayerState | None, now: float) -> bool:
        if self._ends_at is None or now < self._ends_at - self.player.end_margin:
            return False
        if state and state.playing and state.id == self._loaded.id:
            left = state.duration - state.position - (now - state.at)
            return not self.player.end_margin < left < self._near_end()  # it was buffering
        return True

    def _near_end(self) -> float:
        return min(10.0, self.length / 2)

    def _rewinding(self, target: Target) -> bool:
        return target.position_at(self._clock()) < self.length - 2 * self._near_end()

    def _restarted(self, target: Target, now: float) -> bool:
        """Whether the host really went back, rather than being between songs."""
        if not self._rewinding(target):
            self._rewound_at = None
            return False
        if self._rewound_at is None:
            self._rewound_at = now
        if target.position_at(now) >= 0 and now - self._rewound_at < REWIND_SECONDS:
            return False  # only 2.4 and older hosts count in from below zero
        self._rewound_at = None
        return True

    async def _load(self, target: Target, now: float) -> Status:
        song = self._matches[0]
        if song.duration and target.position_at(now) > song.duration - 2:
            await self._silence()  # joined at the very end
            return Status(WAITING)
        self._loaded = song
        self._ends_at = None
        self._loads += 1
        self._acted_at = now
        self._measure_lead = False  # loading time says little about seeking time
        await self.player.play(self._loaded, max(0.0, target.position_at(now) + self._lead))
        return Status("Loading")

    async def _silence(self) -> None:
        """Pause once, so the listener can still use their player meanwhile."""
        if self._silenced:
            return
        self._silenced = True
        state = await self.player.state()
        if state and state.playing and not state.ad:
            await self.player.pause()

    def _wrong_length(self, song: Song, state: PlayerState) -> bool:
        return bool(
            song.duration
            and state.duration
            and abs(song.duration - state.duration) > WRONG_LENGTH
        )

    async def _correct(self, target: Target, state: PlayerState, now: float) -> Status:
        if target.position_at(now) < 0:
            return Status("Starting")
        drift = target.position_at(now) - (state.position + now - state.at)
        if self._measure_lead and now - self._acted_at > 1.5:
            self._measure_lead = False
            if abs(drift) < 4:
                self._lead = min(4.0, max(-1.0, self._lead + drift))
        if abs(drift) <= self.player.tolerance:
            return Status("In sync")
        if now - self._acted_at < SEEK_COOLDOWN:
            return Status("Catching up")
        goal = target.position_at(now) + self._lead
        if state.duration and goal > state.duration - 2:
            return Status(WAITING)
        self._acted_at = now
        self._ends_at = None
        self.wait = self.player.poll_seconds
        self._measure_lead = True
        await self.player.seek(max(0.0, goal))
        return Status("Catching up")
