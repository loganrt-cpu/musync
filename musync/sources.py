"""Decides what counts as music: YouTube Music, Spotify and SoundCloud, nothing else.

Windows names the app that plays something, which settles it for Spotify. For a
browser it doesn't say which site is playing. There our browser extension knows,
or else the page's title may tell. When neither does, it's ignored.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# Parts of app ids, without punctuation. Includes the unofficial YouTube Music apps.
SERVICE_APPS = ("spotify", "youtubemusic", "musicyoutubecom", "ytmusic", "ytmd", "soundcloud")
# The long one is Firefox.
BROWSERS = ("chrome", "msedge", "brave", "opera", "vivaldi", "firefox", "308046b0af4a39cb")
SITES = ("music.youtube.com", "soundcloud.com")


def is_service_app(app: str) -> bool:
    app = re.sub(r"[^a-z0-9]", "", app.lower())
    return any(name in app for name in SERVICE_APPS)


def is_browser(app: str) -> bool:
    return any(name in app.lower() for name in BROWSERS)


def on_music_page(title: str, artist: str, windows: Iterable[str]) -> bool:
    """Whether a browser's song is certainly from one of the sites.

    `windows` are the titles of open windows, which show each one's front tab.
    """
    # Without an artist, browsers give the site's address instead.
    if artist.strip().lower().removeprefix("www.") in SITES:
        return True
    song = re.escape(title.strip())
    youtube = re.compile(song + r" [|\-–] YouTube Music\b")
    soundcloud = re.compile(song + r" by [^|]* \| .*\bon SoundCloud\b")
    return bool(title.strip()) and any(
        youtube.search(window) or soundcloud.search(window) for window in windows
    )
