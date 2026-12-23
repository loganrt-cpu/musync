"""Finds the same recording on another music service."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from urllib.parse import urlsplit

ACCEPT_SCORE = 0.72
# Where the services keep their covers. Party members send each other addresses,
# and nobody should be able to make a friend's PC contact anything else.
COVER_HOSTS = re.compile(r"i\.ytimg\.com|i\.scdn\.co|i\d\.sndcdn\.com")
MAX_COVER = 90  # a full queue still has to fit in one message


def cover_address(raw) -> str:
    """`raw` if it's a cover on one of the music services, else nothing."""
    if not isinstance(raw, str) or len(raw) > MAX_COVER or not raw.isascii():
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return ""
    safe = parts.scheme == "https" and COVER_HOSTS.fullmatch(parts.netloc)
    return raw if safe and raw.isprintable() and " " not in raw else ""


@dataclass(frozen=True)
class Song:
    title: str
    artist: str
    duration: float = 0.0  # seconds, 0 = unknown
    id: str = ""  # only meaningful to the service it came from
    cover: str = field(default="", compare=False)  # address of a small picture

    @property
    def key(self) -> tuple[str, str]:
        return self.title, self.artist


# Bracketed or trailing text that doesn't change which recording it is.
_NOISE = re.compile(
    r"\b(official|video|audio|lyrics?|visuali[sz]er|music video|mv|hd|hq|4k|remaster(ed)?|"
    r"explicit|clean|feat|ft|featuring|with|prod|original mix|out now|free download|"
    r"single version|album version)\b",
    re.I,
)
_BRACKETS = re.compile(r"[(\[{]([^)\]}]*)[)\]}]")
_TRAILING = re.compile(r"\s[-–—|]\s+([^-–—|]*)$")
_FEAT = re.compile(r"\s\(?(feat|ft|featuring)\b\.?.*$", re.I)
_ARTIST_SPLIT = re.compile(r"\s*(?:,|;|&|/|\bx\b|\band\b|\bvs\b\.?|\bfeat\b\.?|\bft\b\.?|\bfeaturing\b)\s*", re.I)
_TITLE_SPLIT = re.compile(r"\s+[-–—|]\s+")

# If only one side has one of these it's a different recording.
_VERSIONS = {
    "remix", "live", "acoustic", "instrumental", "karaoke", "cover", "sped", "slowed", "reverb",
    "nightcore", "demo", "extended", "vip", "bootleg", "mashup", "tribute", "8d", "mix", "flip",
    "piano", "orchestral", "unplugged", "preview", "loop", "lofi",
}  # fmt: skip


def _has_version(text: str) -> bool:
    return bool(_VERSIONS & set(_words(text)))


def _words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"['’`]", "", text)
    return re.findall(r"[^\W_]+", text)


def clean_title(title: str) -> str:
    """Drop "(Official Video)", "feat. X", "- Remastered 2011" and the like."""

    def is_noise(text: str) -> bool:
        return bool(_NOISE.search(text)) and not _has_version(
            re.sub("original mix", "", text, flags=re.I)
        )

    cleaned = _BRACKETS.sub(lambda m: " " if is_noise(m[1]) else m[0], title)
    trailing = _TRAILING.search(cleaned)
    if trailing and is_noise(trailing[1]):
        cleaned = cleaned[: trailing.start()]
    if not _has_version(cleaned):
        cleaned = _FEAT.sub("", cleaned)
    return " ".join(cleaned.split()) or title.strip()


def clean_artist(artist: str) -> str:
    artist = re.sub(r"\s+-\s+topic$", "", artist.strip(), flags=re.I)
    return re.sub(r"\s*(vevo|official)$", "", artist, flags=re.I).strip()


def _artists(artist: str) -> list[str]:
    names = [clean_artist(artist), *_ARTIST_SPLIT.split(clean_artist(artist))]
    return [n for n in ("".join(_words(name)) for name in names) if n]


def _readings(song: Song) -> list[tuple[str, list[str]]]:
    """Ways to read a song: uploads are often titled "Artist - Title"."""
    title = clean_title(song.title)
    readings = [(title, _artists(song.artist))]
    parts = _TITLE_SPLIT.split(title, maxsplit=1)
    if len(parts) == 2:
        readings.append((parts[1], _artists(parts[0])))
    return readings


def _similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def _title_similarity(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return 1.0 if a.strip().casefold() == b.strip().casefold() else 0.0
    shared = 2 * len(set(wa) & set(wb)) / (len(set(wa)) + len(set(wb)))
    return max(shared, _similar("".join(wa), "".join(wb)))


def score(wanted: Song, found: Song) -> float:
    """0..1; how sure we are that both are the same recording."""
    best = 0.0
    for title_a, artists_a in _readings(wanted):
        for title_b, artists_b in _readings(found):
            title = _title_similarity(title_a, title_b)
            if not artists_a:
                artist = 0.6  # host's player doesn't say; lean on title and length
            else:
                artist = max((_similar(a, b) for a in artists_a for b in artists_b), default=0.0)
            if title >= 0.6 and artist >= 0.6:
                best = max(best, 0.6 * title + 0.4 * artist)

    versions_a = _VERSIONS & set(_words(clean_title(wanted.title)))
    versions_b = _VERSIONS & set(_words(clean_title(found.title)))
    if versions_a != versions_b:
        best -= 0.35
    if wanted.duration and found.duration:
        off = abs(wanted.duration - found.duration)
        best -= min(0.35, max(0.0, off - 3) * 0.02)
    elif wanted.duration:
        best -= 0.03
    return max(0.0, best)


def same_song(a: Song, b: Song) -> bool:
    """Whether two names are certainly the same song. Stricter than `score`."""
    if a.key == b.key:
        return True
    if a.duration and b.duration and abs(a.duration - b.duration) > 12:
        return False
    for title_a, artists_a in _readings(a):
        for title_b, artists_b in _readings(b):
            if _words(title_a) != _words(title_b) or not _words(title_a):
                continue
            if not artists_a or not artists_b:
                return True
            if max(_similar(x, y) for x in artists_a for y in artists_b) >= 0.75:
                return True
    return False


def rank(wanted: Song, found: Iterable[Song]) -> list[Song]:
    """Good matches only, best first."""
    scored = [(score(wanted, song), song) for song in found]
    scored = [pair for pair in scored if pair[0] >= ACCEPT_SCORE]
    return [song for _, song in sorted(scored, key=lambda pair: -pair[0])]


def search_text(song: Song) -> str:
    title = clean_title(song.title)
    artist = clean_artist(song.artist)
    if artist and "".join(_words(artist)) in "".join(_words(title)):
        return title  # already "Artist - Title"
    return f"{artist} {title}".strip()
