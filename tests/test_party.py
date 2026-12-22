import asyncio

import pytest

from rl_music_overlay.party.follower import Follower, Player, PlayerState, Target
from rl_music_overlay.party.matching import Song, clean_title, rank, score, search_text
from rl_music_overlay.party.protocol import ClockSync, Sealer, new_code, parse_code
from rl_music_overlay.party.queue import LEAD_IN, MAX_ITEMS, HostState, PartyQueue, QueueItem
from rl_music_overlay.party.session import PartySession

RICK = Song("Never Gonna Give You Up", "Rick Astley", 213)


# Matching


@pytest.mark.parametrize(
    "found",
    [
        Song("Never Gonna Give You Up", "Rick Astley", 214),
        Song("Never Gonna Give You Up (2022 Remaster)", "Rick Astley", 213),
        Song("Rick Astley - Never Gonna Give You Up (Official Music Video)", "RickAstleyVEVO", 213),
        Song("Rick Astley - Never Gonna Give You Up", "some uploader", 0),
        Song("Never Gonna Give You Up", "Rick Astley - Topic", 213),
    ],
)
def test_same_recording_matches(found):
    assert rank(RICK, [found]) == [found]
    assert rank(found, [RICK]) == [RICK]


@pytest.mark.parametrize(
    "found",
    [
        Song("Hold Me in Your Arms", "Rick Astley", 274),
        Song("Never Gonna Give You Up (Deep House)", "Dj Cali CR", 212),
        Song("Never Gonna Give You up (Piano Version)", "PianoX", 197),
        Song("Never Gonna Give You Up (Live)", "Rick Astley", 213),
        Song("Never Gonna Give You Up (Sped Up)", "Rick Astley", 170),
        Song("Never Gonna Give You Up", "Karaoke Kings", 213),
    ],
)
def test_other_recordings_are_rejected(found):
    assert rank(RICK, [found]) == []


def test_matching_details():
    flume = Song("Never Be Like You (feat. Kai)", "Flume", 235)
    plain = Song("Never Be Like You feat. Kai", "Flume", 235)
    remix = Song("Flume - Never Be Like You (it's murph Remix)", "it's murph", 235)
    assert rank(flume, [remix, plain]) == [plain]
    assert rank(remix, [flume, remix]) == [remix]
    assert score(Song("夜に駆ける", "YOASOBI", 261), Song("夜に駆ける", "YOASOBI", 261)) > 0.95
    assert rank(Song("Señorita", "Shawn Mendes, Camila Cabello", 191), [
        Song("Senorita", "Camila Cabello & Shawn Mendes", 191)
    ])  # fmt: skip
    assert clean_title("Bohemian Rhapsody - Remastered 2011") == "Bohemian Rhapsody"
    assert search_text(Song("Daft Punk - One More Time (Official Video)", "DaftPunkVEVO")) == (
        "Daft Punk - One More Time"
    )


# Protocol


def test_codes_and_encryption():
    code = new_code()
    assert parse_code(code.lower().replace("-", " ")) == code
    assert parse_code("nope") is None
    a, b, other = Sealer(code), Sealer(code), Sealer(new_code())
    sealed = a.seal({"hi": 1})
    assert a.topic == b.topic != other.topic
    assert b.open(sealed) == {"hi": 1}
    assert other.open(sealed) is None and b.open(b"junk") is None
    assert code.replace("-", "") not in a.topic


def test_clock_sync_prefers_fast_trips():
    sync = ClockSync()
    sync.add(10.0, 1010.9, 11.0)  # slow, lopsided
    sync.add(20.0, 1020.02, 20.04)
    assert sync.offset == pytest.approx(1000.0)


# Following


class Clock:
    def __init__(self, now=100.0):
        self.now = now

    def __call__(self):
        return self.now


class FakePlayer(Player):
    label = "FakeTunes"

    def __init__(self, clock, catalog, seek_delay=0.0, load_delay=0.0, blocked=False):
        self.clock, self.catalog = clock, catalog
        self.seek_delay, self.load_delay, self.blocked = seek_delay, load_delay, blocked
        self.current, self.pos, self.at, self.playing, self.ad = None, 0.0, 0.0, False, False
        self.calls = []

    def _now_pos(self):
        moving = self.playing and not self.ad
        return self.pos + (max(0, self.clock() - self.at) if moving else 0)

    async def find(self, song):
        self.calls.append("find")
        return self.catalog

    async def play(self, song, position):
        self.calls.append("play")
        self.current, self.pos, self.at = song, position, self.clock() + self.load_delay
        self.playing = not self.blocked

    async def pause(self):
        self.calls.append("pause")
        self.pos, self.at, self.playing = self._now_pos(), self.clock(), False

    async def resume(self):
        self.calls.append("resume")
        self.at, self.playing = self.clock(), not self.blocked

    async def seek(self, position):
        self.calls.append("seek")
        self.pos, self.at = position, self.clock() + self.seek_delay

    async def state(self):
        if self.current is None:
            return None
        return PlayerState(
            self.current.id, self.current.duration, self._now_pos(), self.playing,
            self.clock(), self.ad,
        )  # fmt: skip


def follow(player, clock, target, seconds, follower=None):
    follower = follower or Follower(player, clock)
    status = None
    for _ in range(seconds):
        status = asyncio.run(follower.step(target))
        clock.now += 1
    return status, follower


HERE = Song("Never Gonna Give You Up", "Rick Astley", 214, id="yt1")


def test_follower_joins_mid_song_and_learns_seek_delay():
    clock = Clock()
    player = FakePlayer(clock, [HERE], seek_delay=1.5, load_delay=2.5)
    target = Target(RICK, True, 40.0, clock.now)
    status, follower = follow(player, clock, target, 25)
    assert status.text == "In sync"
    assert abs(player._now_pos() - target.position_at(clock.now)) <= player.tolerance
    assert player.calls.count("find") == player.calls.count("play") == 1
    assert follower._lead == pytest.approx(1.5, abs=0.3)
    seeks = player.calls.count("seek")
    follow(player, clock, target, 20, follower)
    assert player.calls.count("seek") == seeks  # stays put once in sync


def test_follower_pauses_and_resumes_with_host():
    clock = Clock()
    player = FakePlayer(clock, [HERE])
    _, f = follow(player, clock, Target(RICK, True, 10.0, clock.now), 5)
    status, _ = follow(player, clock, Target(RICK, False, 15.0, clock.now), 3, f)
    assert status.text == "Paused" and not player.playing
    assert player.calls.count("pause") == 1
    target = Target(RICK, True, 15.0, clock.now)
    status, _ = follow(player, clock, target, 15, f)
    assert status.text == "In sync" and player.playing


def test_follower_stops_when_host_clears_the_song():
    clock = Clock()
    player = FakePlayer(clock, [HERE])
    nothing = Target(None, False, 0.0, clock.now)
    _, f = follow(player, clock, nothing, 2)
    assert player.calls == []  # leaves the listener's own music alone
    follow(player, clock, Target(RICK, True, 10.0, clock.now), 5, f)
    follow(player, clock, nothing, 3, f)
    assert not player.playing and player.calls.count("pause") == 1


def test_follower_catches_up_after_ad():
    clock = Clock()
    player = FakePlayer(clock, [HERE])
    target = Target(RICK, True, 0.0, clock.now)
    asyncio.run((f := Follower(player, clock)).step(target))
    player.ad = True
    status, _ = follow(player, clock, target, 15, f)
    assert "Ad" in status.text and "seek" not in player.calls
    player.ad, player.at = False, clock.now
    status, _ = follow(player, clock, target, 15, f)
    assert status.text == "In sync"


def test_follower_skips_preview_clip():
    clock = Clock()
    preview = Song("Never Gonna Give You Up", "Rick Astley", 0, id="clip")
    player = FakePlayer(clock, [preview, HERE])

    async def state():
        s = await FakePlayer.state(player)
        return s and (PlayerState(s.id, 30, s.position, True, s.at) if s.id == "clip" else s)

    player.catalog = [Song(RICK.title, RICK.artist, 213, "clip"), HERE]
    player.state = state
    status, _ = follow(player, clock, Target(RICK, True, 5.0, clock.now), 15)
    assert player.current.id == "yt1" and status.text == "In sync"


def test_follower_reports_problems():
    clock = Clock()
    status, _ = follow(FakePlayer(clock, []), clock, Target(RICK, True, 0, clock.now), 3)
    assert not status.ok and "Couldn't find" in status.text
    blocked = FakePlayer(clock, [HERE], blocked=True)
    status, _ = follow(blocked, clock, Target(RICK, True, 0, clock.now), 40)
    assert not status.ok and "blocked" in status.text


# Whole party over a fake relay, with PCs whose clocks disagree


class Relay:
    def __init__(self, delay=0.02):
        self.members, self.delay, self.log = [], delay, []

    def send(self, payload):
        self.log.append(payload)
        for member in list(self.members):
            asyncio.get_running_loop().call_later(self.delay, member.receive, payload)


def make_member(relay, sealer, host, clock, follow=None, read=None, commands=None, open_=True):
    async def no_read():
        return HostState(None, False, 0)

    session = PartySession(
        sealer, host, lambda: "H" if host else "G", relay.send, read or no_read,
        follow, lambda: None, lambda a, n: commands.append((a, n)), lambda: open_, clock,
    )  # fmt: skip
    relay.members.append(session)
    return session


def test_party_syncs_across_different_clocks():
    async def scenario():
        relay, sealer, commands = Relay(), Sealer(new_code()), []
        loop = asyncio.get_running_loop()
        started = loop.time()

        async def read():
            return HostState(RICK, True, 50 + loop.time() - started)

        errors = []

        async def follow_target(target):
            errors.append(target.position_at(loop.time() - 777) - (50 + loop.time() - started))
            from rl_music_overlay.party.follower import Status

            return Status("In sync"), 0.05

        host = make_member(relay, sealer, True, loop.time, read=read, commands=commands)
        guest = make_member(relay, sealer, False, lambda: loop.time() - 777, follow_target)
        tasks = [asyncio.create_task(host.run()), asyncio.create_task(guest.run())]
        await asyncio.sleep(1.5)
        assert guest.host_id == host.id and len(host.members) == len(guest.members) == 1
        assert abs(errors[-1]) < 0.05
        assert guest.request("next")
        await asyncio.sleep(0.1)
        assert commands == [("next", "G")]
        relay.members[0].receive(relay.log[-1])  # replayed messages are ignored
        assert not any(b"Rick" in m or b"Astley" in m for m in relay.log)
        host.leave()
        await asyncio.wait_for(tasks[1], 2)
        assert guest.ended
        tasks[0].cancel()

    asyncio.run(scenario())


def test_host_can_lock_controls():
    async def scenario():
        relay, sealer, commands = Relay(0), Sealer(new_code()), []
        loop = asyncio.get_running_loop()
        host = make_member(relay, sealer, True, loop.time, commands=commands, open_=False)
        guest = make_member(relay, sealer, False, loop.time)
        host.announce()
        await asyncio.sleep(0.05)
        assert guest.request("next") is False
        guest._send("command", action="next")  # a modified client can't bypass it
        await asyncio.sleep(0.05)
        assert commands == []

    asyncio.run(scenario())


# Queue

FLUME = Song("Never Be Like You", "Flume", 235)
SHELTER = Song("Shelter", "Porter Robinson", 219)
IDLE = HostState(None, False, 0)


def test_queue_plays_in_order_then_hands_back():
    clock = Clock()
    q = PartyQueue(clock)
    own = HostState(RICK, True, 100)
    q.add(QueueItem.new(FLUME, "A"))
    q.add(QueueItem.new(SHELTER, "B"))
    assert q.step(own).song == RICK  # the host's song may finish first
    state = q.step(HostState(Song("Autoplay", "X"), True, 0))
    assert (state.song, state.by, state.position) == (FLUME, "A", -LEAD_IN)
    clock.now += 235 + LEAD_IN
    assert q.step(own).song == SHELTER and q.items == []
    clock.now += 100
    assert q.step(own).position == pytest.approx(100 - LEAD_IN)
    clock.now += 200
    assert q.step(own) == own  # queue over


def test_queue_starts_soon_when_host_plays_nothing():
    clock = Clock()
    q = PartyQueue(clock)
    q.step(IDLE)
    q.add(QueueItem.new(FLUME, "A"))
    assert q.step(IDLE).song is None
    clock.now += 2
    assert q.step(IDLE).song == FLUME


def test_queue_controls():
    clock = Clock()
    q = PartyQueue(clock)
    assert not q.handles("next") and not q.handles("play_pause")
    for song in (FLUME, SHELTER):
        q.add(QueueItem.new(song, "A"))
    assert q.handles("next")
    q.do("next")
    clock.now += 11.5
    q.do("play_pause")
    clock.now += 50
    assert (q.step(IDLE).position, q.step(IDLE).playing) == (10.0, False)
    q.do("play_pause")
    q.do("previous")  # restarts, as we're 10 s in
    assert q.current.song == FLUME and q.position < 0
    q.do("next")
    q.do("previous")  # right after a skip: back to the song before
    assert q.current.song == FLUME and [i.song for i in q.items] == [SHELTER]
    q.do("next")
    assert not q.handles("next")  # nothing left; goes to the host's player


def test_queue_limits_and_unknown_length():
    clock = Clock()
    q = PartyQueue(clock)
    assert all(q.add(QueueItem.new(FLUME, "A")) for _ in range(MAX_ITEMS))
    assert not q.add(QueueItem.new(FLUME, "A"))
    assert q.remove(q.items[3].id) and not q.remove("nope")
    q = PartyQueue(clock)
    endless = Song("Loop", "X")
    q.add(QueueItem.new(endless, "A"))
    q.do("next")
    clock.now += 1000
    assert q.step(IDLE).song == endless
    q.set_length(endless, 90)
    assert q.step(IDLE).song is None


def test_follower_waits_for_the_starting_gun():
    clock = Clock()
    player = FakePlayer(clock, [HERE], load_delay=1.5)
    target = Target(RICK, True, -1.5, clock.now)
    status, _ = follow(player, clock, target, 6)
    assert status.text == "In sync" and "seek" not in player.calls


def test_everyone_can_add_and_remove():
    async def scenario():
        from rl_music_overlay.party.follower import Status

        relay, sealer = Relay(0.01), Sealer(new_code())
        loop = asyncio.get_running_loop()
        heard = {}

        def follower(name):
            async def follow_target(target):
                heard[name] = (target.song and target.song.title, round(target.position, 1))
                return Status("In sync"), 0.05

            return follow_target

        host = make_member(relay, sealer, True, loop.time, follower("host"))
        ann = make_member(relay, sealer, False, loop.time, follower("ann"))
        bob = make_member(relay, sealer, False, loop.time, follower("bob"))
        tasks = [asyncio.create_task(m.run()) for m in (host, ann, bob)]
        await asyncio.sleep(0.4)

        def titles(member):
            return [i.song.title for i in member.items]

        ann.add(FLUME)
        await asyncio.sleep(0.05)
        bob.add(SHELTER)
        await asyncio.sleep(0.05)
        host.add(RICK)
        await asyncio.sleep(0.1)
        assert titles(host) == titles(ann) == titles(bob) == [
            FLUME.title, SHELTER.title, RICK.title
        ]  # fmt: skip
        bob.remove(ann.items[2].id)  # removes the host's song
        await asyncio.sleep(0.1)
        assert titles(host) == titles(ann) == [FLUME.title, SHELTER.title]

        await asyncio.sleep(2.2)  # the host plays nothing, so the queue starts
        assert {song for song, _ in heard.values()} == {FLUME.title} and len(heard) == 3
        assert ann.now_playing == (FLUME, "G") and titles(bob) == [SHELTER.title]

        late = make_member(relay, sealer, False, loop.time, follower("late"))
        tasks.append(asyncio.create_task(late.run()))
        await asyncio.sleep(0.8)
        assert titles(late) == [SHELTER.title] and heard["late"][0] == FLUME.title

        ann._send("queue", items=[])  # only the host decides what the queue is
        ann._send("queue_add", id="x" * 99, song={"title": 5})
        await asyncio.sleep(0.1)
        assert titles(bob) == titles(host) == [SHELTER.title]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(scenario())


def test_full_queue_fits_in_a_message():
    sealer = Sealer(new_code())
    song = {"title": "夜" * 200, "artist": "夜" * 200, "duration": 200}
    items = [{"id": "a" * 12, "song": song, "by": "夜" * 24}] * MAX_ITEMS
    assert sealer.open(sealer.seal({"items": items}))


# The end of a song


class EndingPlayer(FakePlayer):
    """Does what real players do at the end: stop, repeat, or play something else."""

    def __init__(self, clock, song, at_end, poll=1.0):
        super().__init__(clock, [song])
        self.at_end, self.poll_seconds = at_end, poll

    def settle(self):
        if self.playing and self._now_pos() >= self.current.duration:
            self.pos, self.at = 0.0, self.clock()
            if self.at_end == "stop":
                self.playing = False  # pressing play now starts it over
            elif self.at_end == "autoplay":
                self.current = Song("Radio", "Someone", 200, id="radio")

    async def state(self):
        self.settle()
        return await super().state()


def listen(player, clock, target_at, seconds, follower=None):
    """Follow for a while. Returns what was audible each tenth of a second."""
    follower = follower or Follower(player, clock)
    heard, due, start = [], clock.now, clock.now
    while clock.now - start < seconds:
        player.settle()
        if clock.now >= due:
            asyncio.run(follower.step(target_at(clock.now - start)))
            due = clock.now + getattr(follower, "wait", player.poll_seconds)
        heard.append((player.current.id, player._now_pos()) if player.playing else None)
        clock.now += 0.1
    return heard, follower


@pytest.mark.parametrize("poll", [1.0, 3.0])
@pytest.mark.parametrize("at_end", ["stop", "repeat", "autoplay"])
@pytest.mark.parametrize("host_length", [214, 222, 0])
def test_song_never_restarts_at_its_end(host_length, at_end, poll):
    clock = Clock()
    player = EndingPlayer(clock, HERE, at_end, poll)
    song = Song(RICK.title, RICK.artist, host_length)
    start = clock.now
    heard, _ = listen(
        player, clock, lambda t: Target(song, True, 190.0, start), 36
    )  # the host's copy keeps going past the end of ours
    after_loading = [h for h in heard[20:] if h]
    wrong = [h for h in after_loading if h[0] != "yt1" or h[1] < 150]
    assert len(wrong) <= 1, f"{len(wrong) / 10} s of the wrong thing"
    assert max(h[1] for h in after_loading) > 213  # and the ending isn't cut off


def test_host_jumping_to_zero_between_songs_is_ignored():
    clock = Clock()
    player = EndingPlayer(clock, HERE, "stop")
    start = clock.now

    def target(t):
        if t < 23.0:  # a second before our end, the host's player reports 0:00
            return Target(RICK, True, 190.0, start)
        return Target(RICK, True, 0.0, start + 23.0)

    heard, follower = listen(player, clock, target, 25.4)
    assert not [h for h in heard[20:] if h and h[1] < 150]
    # But if the host really did restart the song, we follow.
    heard, _ = listen(player, clock, lambda t: Target(RICK, True, 2.4 + t, clock.now), 12, follower)
    assert heard[-1] and heard[-1][1] == pytest.approx(2.4 + 11.9, abs=1.5)


def test_restart_from_the_queue_is_followed_at_once():
    clock = Clock()
    player = EndingPlayer(clock, HERE, "stop")
    start = clock.now
    _, follower = listen(player, clock, lambda t: Target(RICK, True, 190.0, start), 26)
    again = clock.now
    heard, _ = listen(player, clock, lambda t: Target(RICK, True, -LEAD_IN, again), 6, follower)
    assert heard[-1] and heard[-1][1] < 7


def test_last_song_leaves_the_hosts_player_alone():
    clock = Clock()
    player = EndingPlayer(clock, HERE, "autoplay")
    follower, start = Follower(player, clock), clock.now
    follower.stop_at_end = False
    heard, _ = listen(player, clock, lambda t: Target(RICK, True, 190.0, start), 28, follower)
    assert heard[-1][0] == "radio" and "pause" not in player.calls


def test_buffering_near_the_end_is_not_cut_off():
    clock = Clock()
    player = EndingPlayer(clock, HERE, "repeat")
    song, start, stalled = Song(RICK.title, RICK.artist, 222), clock.now, []

    def target(t):
        if t > 21 and not stalled:
            stalled.append(player.pos)
            player.pos, player.at = player._now_pos(), clock.now + 0.9
        return Target(song, True, 190.0, start)

    heard, _ = listen(player, clock, target, 30)
    assert max(h[1] for h in heard if h) > 213
    assert len([h for h in heard[20:] if h and h[1] < 150]) <= 1


TOPIC = Song("Never Gonna Give You Up (Official Video)", "Rick Astley - Topic", 0)
NEXT = Song("Shelter", "Porter Robinson", 219, id="next")


@pytest.mark.parametrize("ends_after", [22.5, 24.5])
def test_renamed_song_at_the_end_does_not_restart(ends_after):
    """The host's song briefly shows up under its other name, at 0:00."""
    clock = Clock()
    player = EndingPlayer(clock, HERE, "stop")
    player.catalog = [HERE, NEXT]
    start = clock.now

    def target(t):
        if t < ends_after:
            return Target(RICK, True, 190.0, start)
        if t < ends_after + 2.5:
            return Target(TOPIC, True, 0.0, start + ends_after)
        return Target(NEXT, True, 0.0, start + ends_after + 2.5)

    heard, _ = listen(player, clock, target, 40)
    assert not [h for h in heard[20:] if h and h[0] == "yt1" and h[1] < 150]
    assert heard[-1][0] == "next"


def test_host_sends_steady_song_between_songs():
    """The engine's own reading, with the tab and Windows disagreeing."""
    from types import SimpleNamespace

    from rl_music_overlay.config import Config
    from rl_music_overlay.media import Track
    from rl_music_overlay.party import engine as engine_module
    from rl_music_overlay.party.steady import Steady

    clock = Clock()
    engine = engine_module.PartyEngine(Config())
    engine._bridge = SimpleNamespace(sites=["ytmusic"])
    steady, tab = Steady(clock), [None]

    async def tab_state(_site):
        return tab[0]

    engine._tab_state = tab_state
    old, new = ("Never Gonna Give You Up", "Rick Astley - Topic"), ("Shelter", "Porter Robinson")

    def read(tab_song, title, position, playing=True):
        now = engine_module.time.monotonic()
        tab[0] = tab_song and PlayerState(
            "x", tab_song[2], tab_song[3], True, now, title=tab_song[0], artist=tab_song[1]
        )
        engine.set_local_track(Track(*title, "chrome", playing, position, 0, now))
        state = steady.update(asyncio.run(engine._read_host()))
        clock.now += 0.5
        return state

    rick = ("Never Gonna Give You Up", "Rick Astley", 213)
    first = read((*rick, 212.0), old, 212.0)
    for tab_song, title, position in (
        (None, old, 0.0),  # tab between videos; Windows has reset the position
        (("Shelter", "Porter Robinson", 219, 0.3), old, 0.3),  # tab is ahead of Windows
    ):
        state = read(tab_song, title, position)
        assert state.song.key == first.song.key and state.position > 211
    state = read(None, new, 213.0)  # new title, old position
    assert state.song.title == "Shelter" and state.position < 1
    state = read(("Shelter", "Porter Robinson", 219, 1.5), new, 1.5)
    assert state.song.title == "Shelter" and state.position == pytest.approx(1.5, abs=0.2)


def test_real_restart_still_gets_through():
    from rl_music_overlay.party.steady import HOLD_SECONDS, Steady

    clock = Clock()
    steady = Steady(clock)
    steady.update(HostState(RICK, True, 100))
    clock.now += 1
    assert steady.update(HostState(RICK, True, 0)).position == pytest.approx(101)
    clock.now += HOLD_SECONDS
    assert steady.update(HostState(RICK, True, 3)).position == 3


def test_same_song():
    from rl_music_overlay.party.matching import same_song

    assert same_song(RICK, TOPIC)
    assert same_song(Song("Rick Astley - Never Gonna Give You Up", "RickAstleyVEVO"), RICK)
    assert not same_song(Song("Interlude, Pt. 1", "X"), Song("Interlude, Pt. 2", "X"))
    assert not same_song(Song("Shelter", "A"), Song("Shelter (Remix)", "A"))
    assert not same_song(Song("Intro", "The xx", 128), Song("Intro", "The xx - Topic", 300))
