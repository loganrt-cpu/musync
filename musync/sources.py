"""Tells music playing in a browser from ordinary YouTube videos.

Windows only says "this browser plays something called X", not on which site.
What gives a video away is its wide picture, where songs have square covers.
YouTube Music's own music videos are wide too, so for those the page's title or
our browser extension decides.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# Parts of the app ids browsers use. The long one is Firefox.
BROWSERS = ("chrome", "msedge", "brave", "opera", "vivaldi", "firefox", "308046b0af4a39cb")
WIDE = 1.2  # width / height

MUSIC = "music"  # certain
LIKELY_MUSIC = "likely music"
VIDEO = "video"
WIDE_ART = "wide art"  # a video, unless a music site turns out to be playing it
UNSURE = "unsure"  # no cover yet


def is_browser(app: str) -> bool:
    return any(name in app.lower() for name in BROWSERS)


def judge(
    title: str,
    artist: str,
    album: str,
    art: tuple[int, int] | None,
    windows: Iterable[str] = (),
) -> str:
    """What a browser is playing. `windows` are the titles of open windows."""
    windows = [w for w in windows if title and title in w]
    if any("YouTube Music" in w for w in windows):
        return MUSIC
    if any(re.search(re.escape(title) + r" - YouTube(?! Music)", w) for w in windows):
        return VIDEO
    # Without an artist, browsers give the site's address instead.
    site = artist.strip().lower()
    if site.endswith("youtube.com"):
        return MUSIC if site == "music.youtube.com" else VIDEO
    if album:
        return MUSIC
    if art is None or not all(art):
        return UNSURE
    return WIDE_ART if art[0] / art[1] > WIDE else LIKELY_MUSIC
