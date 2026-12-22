"""Smooths over what the host's own player reports between two songs.

The host's song is read from the browser tab or from Windows, which often name
the same song differently. While one song gives way to the next, either can lag:
the old title may come with 0:00, or the new title with the old position. Sent
on as is, that makes every guest start the finished song again.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace

from .matching import same_song
from .queue import HostState

HOLD_SECONDS = 3.0  # how long a jump back must last before it's believed
JUMP_BACK = 10.0
STALE_WITHIN = 5.0


class Steady:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._last: HostState | None = None  # with a song; what we last passed on
        self._at = 0.0
        self._jumped_at: float | None = None
        self._stale: tuple[float, float] | None = None  # new song's start, old position then

    def note(self, state: HostState) -> None:
        """Remember what the party heard from the queue."""
        if state.song:
            self._last, self._at = state, self._clock()
            self._jumped_at = self._stale = None

    def update(self, state: HostState) -> HostState:
        if state.song is None:
            return state
        now, last = self._clock(), self._last
        if last is None:
            return self._pass_on(state, now)
        expected = last.position + (now - self._at if last.playing else 0.0)

        if not same_song(last.song, state.song):
            self._jumped_at = None
            self._stale = (now, expected) if expected > JUMP_BACK else None
            return self._pass_on(self._fresh_position(state, now), now)

        length = last.song.duration or state.song.duration
        state = replace(state, song=replace(last.song, duration=length))
        state = self._fresh_position(state, now)
        if state.position < expected - JUMP_BACK:
            if self._jumped_at is None:
                self._jumped_at = now
            if now - self._jumped_at < HOLD_SECONDS:
                held = min(expected, length) if length else expected
                return replace(state, position=held)  # last stays as it was
        self._jumped_at = None
        return self._pass_on(state, now)

    def _fresh_position(self, state: HostState, now: float) -> HostState:
        """A new song can't already be where the old one was."""
        if self._stale:
            since, old = self._stale
            elapsed = now - since
            if elapsed < HOLD_SECONDS and abs(state.position - old - elapsed) < STALE_WITHIN:
                return replace(state, position=elapsed)
            self._stale = None
        return state

    def _pass_on(self, state: HostState, now: float) -> HostState:
        self._last, self._at = state, now
        return state
