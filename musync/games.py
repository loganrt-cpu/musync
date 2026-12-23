"""Names games by their window titles, so each can keep its own overlay position."""

from __future__ import annotations

import re

# Games whose title has more in it than their name, which may change as you play.
KNOWN = (
    "Rocket League", "Minecraft", "Counter-Strike 2", "Roblox", "League of Legends", "VALORANT",
    "Overwatch", "Dota 2", "Fortnite", "Apex Legends", "Call of Duty", "Grand Theft Auto V",
    "Terraria",
)  # fmt: skip
MAX_NAME = 60


def game_name(title: str) -> str:
    """A name that stays the same between sessions, or "" for an untitled window."""
    title = " ".join(re.sub(r"[™®©\u200b-\u200f]", "", title).split())
    for name in KNOWN:
        # "Minecraft 1.21 - Multiplayer", but not "Minecraft Dungeons"
        if re.match(re.escape(name) + r"(?=$|\s*[^\w\s]|\s+\d)", title, re.I):
            return name
    name = re.sub(r"\s*[(\[][^)\]]*[)\]]", "", title)  # "(64-bit, DX11)"
    name = re.sub(r"\W*\b\d+(\.\d+)?\s*fps\b.*", "", name, flags=re.I)
    name = re.sub(r"\W*\bv?\d+(\.\d+)+\S*$", "", name, flags=re.I)  # "v1.2.3"
    return (name.strip(" -|:") or title)[:MAX_NAME]
