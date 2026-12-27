import asyncio
import base64

import pytest

from musync.party import protocol
from musync.party.follower import Follower, Player, PlayerError, PlayerState, Queued, Target, Unavailable
from musync.party.matching import MAX_COVER
from musync.party.matching import Song, clean_title, rank, score, search_text
from musync.party.protocol import ClockSync, Sealer, new_code, parse_code
from musync.party.queue import MAX_ITEMS, HostState, LeaderQueue, PartyQueue, QueueItem
from musync.party.session import PartySession
from musync.win32 import Aes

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


def test_older_versions_understand_each_other(monkeypatch):
    """These were sealed by 2.8, with another library. One party can have both."""
    monkeypatch.setattr(protocol.time, "time", lambda: 1766700000.9)
    monkeypatch.setattr(protocol.secrets, "token_bytes", lambda count: bytes(range(count)))
    sealer = Sealer("ABCD-EFGH-JKMN")
    assert sealer.topic == "rlmo/1/85ffc7aa4b6396f26586d2f7b699f2e6"
    for message, sealed in (
        (
            {"type": "bye"},
            b"gAAAAABpTbPgAAECAwQFBgcICQoLDA0OD27ChGp1x2A_kwoB99EKi5fHFNetPPLTHjx272-zfy4887ZpdBPs8mBz"
            b"GqYc9pguEw==",
        ),
        (  # exactly 16 bytes, a whole block
            {"a": "12345678"},
            b"gAAAAABpTbPgAAECAwQFBgcICQoLDA0OD-w2Zlv-W0DLpKZvbxmEKuHM9KmJyg6tguNC3hHxq6fpE1N9FNctOTnx"
            b"DPaEwUUncPxMyvJodmtFZgtAwf86-Pk=",
        ),
        (
            {"title": "Señorita ♪"},
            b"gAAAAABpTbPgAAECAwQFBgcICQoLDA0OD6xXap4xp0W5_gAhj-950xrfdyD0MOq1w0FlVNAsKuP4HehE6G-Mq_Pl"
            b"7GyhuVFv5FKH0cb_LeV8-ZUb6XW_-wc=",
        ),
    ):
        assert sealer.open(sealed) == message
        assert sealer.seal(message) == sealed


def test_damaged_messages_are_ignored():
    code = new_code()
    sealer = Sealer(code)
    sealed = sealer.seal({"type": "bye"})
    raw = base64.urlsafe_b64decode(sealed)
    for place in range(len(raw)):
        wrong = bytes(byte ^ (index == place) for index, byte in enumerate(raw))
        assert sealer.open(base64.urlsafe_b64encode(wrong)) is None, place
    for length in range(len(sealed)):
        assert sealer.open(sealed[:length]) is None, length
    assert sealer.open(b"\xff" * 100) is None
    assert sealer.open(sealer.seal(["a list"])) is None
    sealed_by_a_later_format = Sealer(code)
    sealed_by_a_later_format.VERSION = b"\x81"
    assert sealer.open(sealed_by_a_later_format.seal({"type": "bye"})) is None


def test_encrypting_leaves_what_it_gets_alone():
    """Windows writes into one of these, which mustn't be Python's own copy."""
    data, start = bytes(range(100, 140)), bytes(range(16))
    aes = Aes(bytes(16))
    assert aes.decrypt(aes.encrypt(data, start), start) == data
    assert (data, start) == (bytes(range(100, 140)), bytes(range(16)))
    with pytest.raises(OSError):
        aes.decrypt(b"half a block", start)


def test_the_same_message_never_looks_the_same():
    sealer = Sealer(new_code())
    assert len({sealer.seal({"type": "bye"}) for _ in range(50)}) == 50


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

    async def enqueue(self, song, tag, idle):
        raise NotImplementedError  # only the host's player

    dequeue = queued = enqueue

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
            from musync.party.follower import Status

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


class QueueApp(Player):
    """The host's music app: a playlist, with the party's songs put in between."""

    label = "HostTunes"
    poll_seconds = 0.1

    def __init__(self, playlist, catalog):
        self.songs, self.catalog = [(song, "") for song in playlist], catalog
        self.at, self.last, self.broken = 0, None, False

    def titles(self):
        return [song.title for song, _ in self.songs]

    async def find(self, song):
        return [s for s in self.catalog if s.title == song.title]

    async def enqueue(self, song, tag, idle):
        if self.broken:
            raise PlayerError("closed")
        if song.id == "blocked":
            raise Unavailable
        place = self.at + 1
        while place < len(self.songs) and self.songs[place][1]:
            place += 1
        self.songs.insert(place, (song, tag))

    async def dequeue(self, tag):
        self.songs = [s for s in self.songs if s[1] != tag]

    async def queued(self):
        others = [s for s, tag in self.songs if not tag]
        replaced, self.last = others != self.last, others
        tags = [tag for _, tag in self.songs]
        return Queued(tags[self.at], tuple(t for t in tags[self.at + 1 :] if t), replaced)

    async def play(self, song, position): ...
    async def pause(self): ...
    async def resume(self): ...
    async def seek(self, position): ...
    async def state(self): ...


MINE = [Song(f"Playlist {n}", "Host", 200) for n in range(1, 4)]


def make_queue(*songs):
    queue, app = PartyQueue(), QueueApp(MINE, [RICK, FLUME, SHELTER])
    leader = LeaderQueue(queue)
    for song in songs:
        queue.add(QueueItem.new(song, "A"))

    def step(times=1, player=app):
        return [asyncio.run(leader.step(player)) for _ in range(times)][-1]

    return queue, app, step


def up_next(queue):
    return [i.song.title for i in queue.items]


def test_queued_songs_play_next_and_the_playlist_carries_on():
    queue, app, step = make_queue(FLUME, SHELTER)
    step(3)
    assert app.titles() == ["Playlist 1", FLUME.title, SHELTER.title, "Playlist 2", "Playlist 3"]
    app.at = 1
    step()
    assert queue.current.song == FLUME and up_next(queue) == [SHELTER.title]
    queue.add(QueueItem.new(RICK, "B"))  # behind the party's other song
    step(2)
    assert app.titles()[2:5] == [SHELTER.title, RICK.title, "Playlist 2"]
    app.at = 4
    step()
    assert queue.current is None and queue.items == [] and not queue.busy


def test_removing_takes_the_song_out_of_the_app():
    queue, app, step = make_queue(FLUME, SHELTER)
    step(3)
    assert queue.remove(queue.items[0].id) and not queue.remove("nope")
    step()
    assert app.titles() == ["Playlist 1", SHELTER.title, "Playlist 2", "Playlist 3"]
    del app.songs[1]  # the host removes it in the app itself
    step()
    assert queue.items == []


def test_going_back_brings_a_song_back():
    queue, app, step = make_queue(FLUME)
    step(2)
    app.at = 1
    step()
    assert queue.items == []
    app.at = 0
    step()
    assert queue.current is None and up_next(queue) == [FLUME.title]


def test_another_playlist_keeps_the_partys_songs():
    queue, app, step = make_queue(FLUME, SHELTER)
    step(3)
    app.songs = [(Song("Other 1", "Host"), ""), (Song("Other 2", "Host"), "")]
    step(3)
    assert app.titles() == ["Other 1", FLUME.title, SHELTER.title, "Other 2"]


def test_changing_service_takes_the_queue_along():
    queue, app, step = make_queue(FLUME)
    step(2)
    other = QueueApp(MINE, [FLUME])
    step(2, other)
    assert app.titles() == [s.title for s in MINE] and FLUME.title in other.titles()


def test_queue_problems():
    queue, app, step = make_queue(Song("Unknown", "X"), FLUME)
    assert "Couldn't find Unknown on HostTunes" in step()
    assert up_next(queue) == [FLUME.title]
    app.broken = True
    with pytest.raises(PlayerError):
        step()
    app.broken = False
    step()
    assert app.titles().count(FLUME.title) == 1  # tried again
    queue, app, step = make_queue(FLUME, SHELTER)
    blocked = [Song(s.title, s.artist, s.duration, "blocked") for s in (FLUME, SHELTER)]
    app.catalog = [blocked[0], FLUME, blocked[1]]
    step()
    assert FLUME.title in app.titles()  # the next match was fine
    assert "can't play Shelter" in step() and up_next(queue) == [FLUME.title]
    queue = PartyQueue()
    assert all(queue.add(QueueItem.new(FLUME, "A")) for _ in range(MAX_ITEMS))
    assert not queue.add(QueueItem.new(FLUME, "A"))


def test_follower_waits_for_the_starting_gun():
    clock = Clock()
    player = FakePlayer(clock, [HERE], load_delay=1.5)
    target = Target(RICK, True, -1.5, clock.now)
    status, _ = follow(player, clock, target, 6)
    assert status.text == "In sync" and "seek" not in player.calls


def test_everyone_can_add_and_remove():
    async def scenario():
        from musync.party.follower import Status

        relay, sealer = Relay(0.01), Sealer(new_code())
        loop = asyncio.get_running_loop()
        app, heard = QueueApp(MINE, [RICK, FLUME, SHELTER]), {}

        async def read():
            return HostState(app.songs[app.at][0], True, 10.0)

        def follower(name):
            async def follow_target(target):
                heard[name] = target.song and target.song.title
                return Status("In sync"), 0.05

            return follow_target

        host = make_member(relay, sealer, True, loop.time, follower("host"), read)
        ann = make_member(relay, sealer, False, loop.time, follower("ann"))
        bob = make_member(relay, sealer, False, loop.time, follower("bob"))
        leader = LeaderQueue(host.queue)

        async def lead():
            while True:
                await leader.step(app)
                await asyncio.sleep(0.02)

        tasks = [asyncio.create_task(t) for t in (host.run(), ann.run(), bob.run(), lead())]
        await asyncio.sleep(0.4)

        def titles(member):
            return [i.song.title for i in member.items]

        ann.add(FLUME)
        await asyncio.sleep(0.05)
        bob.add(SHELTER)
        await asyncio.sleep(0.05)
        host.add(RICK)
        await asyncio.sleep(0.4)
        assert titles(host) == titles(ann) == titles(bob) == [
            FLUME.title, SHELTER.title, RICK.title
        ]  # fmt: skip
        assert app.titles()[1:4] == titles(host)
        assert heard == {"ann": "Playlist 1", "bob": "Playlist 1"}  # nothing was cut off
        bob.remove(ann.items[2].id)  # removes the host's song
        await asyncio.sleep(0.4)
        assert titles(host) == titles(ann) == app.titles()[1:3] == [FLUME.title, SHELTER.title]

        app.at = 1  # the host's app moves on by itself
        await asyncio.sleep(1)
        assert heard == {"ann": FLUME.title, "bob": FLUME.title}
        assert ann.now_playing == (FLUME, "G") and titles(bob) == [SHELTER.title]

        late = make_member(relay, sealer, False, loop.time, follower("late"))
        tasks.append(asyncio.create_task(late.run()))
        await asyncio.sleep(0.8)
        assert titles(late) == [SHELTER.title] and heard["late"] == FLUME.title

        ann._send("queue", items=[])  # only the host decides what the queue is
        ann._send("queue_add", id="x" * 99, song={"title": 5})
        await asyncio.sleep(0.1)
        assert titles(bob) == titles(host) == [SHELTER.title]
        app.at = 3
        await asyncio.sleep(1)
        assert ann.now_playing == (MINE[1], "") and titles(ann) == []
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(scenario())


def test_full_queue_fits_in_a_message():
    from musync.party.session import _pack_queue

    sealer = Sealer(new_code())
    song = Song("夜" * 200, "夜" * 200, 200, cover="x" * MAX_COVER)
    items = _pack_queue([QueueItem("a" * 12, song, "夜" * 24)] * MAX_ITEMS)
    assert "cover" in items[20]["song"] and "cover" not in items[-1]["song"]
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
    heard, _ = listen(player, clock, lambda t: Target(RICK, True, -1.5, again), 6, follower)
    assert heard[-1] and heard[-1][1] < 7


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

    from musync.config import Config
    from musync.media import Track
    from musync.party import engine as engine_module
    from musync.party.steady import Steady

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
    from musync.party.steady import HOLD_SECONDS, Steady

    clock = Clock()
    steady = Steady(clock)
    steady.update(HostState(RICK, True, 100))
    clock.now += 1
    assert steady.update(HostState(RICK, True, 0)).position == pytest.approx(101)
    clock.now += HOLD_SECONDS
    assert steady.update(HostState(RICK, True, 3)).position == 3


def test_same_song():
    from musync.party.matching import same_song

    assert same_song(RICK, TOPIC)
    assert same_song(Song("Rick Astley - Never Gonna Give You Up", "RickAstleyVEVO"), RICK)
    assert not same_song(Song("Interlude, Pt. 1", "X"), Song("Interlude, Pt. 2", "X"))
    assert not same_song(Song("Shelter", "A"), Song("Shelter (Remix)", "A"))
    assert not same_song(Song("Intro", "The xx", 128), Song("Intro", "The xx - Topic", 300))
