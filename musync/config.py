"""User settings, stored as JSON (see paths.py for where)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .chords import BUTTONS, KEYS
from .paths import DATA_DIR
from .placement import PRESETS

CONFIG_PATH = DATA_DIR / "config.json"

ACTIONS = {
    "previous": "Previous song",
    "play_pause": "Play / pause",
    "next": "Skip song",
    "clear": "Clear song",  # no default bind
}

POSITIONS = {  # see placement.py for where they are
    "top_left": "Top left",
    "top_center": "Top center",
    "top_right": "Top right",
    "bottom_left": "Bottom left",
    "bottom_center": "Bottom center",
    "bottom_right": "Bottom right",
}

MODES = {
    "popup": "Pop up on song change or button press",
    "always": "Always visible in game",
}

PARTY_SERVICES = {
    "auto": "Automatic",
    "spotify": "Spotify",
    "ytmusic": "YouTube Music",
    "soundcloud": "SoundCloud",
    "applemusic": "Apple Music",
}


def default_bindings() -> dict[str, list[str]]:
    return {
        "previous": ["back", "lb"],
        "play_pause": ["back", "rs"],
        "next": ["back", "rb"],
    }


def default_keyboard_bindings() -> dict[str, list[str]]:
    return {
        "previous": ["key_f7"],
        "play_pause": ["key_f8"],
        "next": ["key_f9"],
    }


@dataclass
class Config:
    bindings: dict[str, list[str]] = field(default_factory=default_bindings)  # controller
    keyboard_bindings: dict[str, list[str]] = field(default_factory=default_keyboard_bindings)
    mode: str = "popup"
    popup_seconds: int = 4
    overlay_x: float = 1.0  # 0 is the left edge of the screen, 1 the right
    overlay_y: float = 0.0  # 0 is the top, 1 the bottom
    # Games with a position of their own, by name (games.py): [x, y]
    game_positions: dict[str, list[float]] = field(default_factory=dict)
    opacity: int = 95  # percent
    scale: int = 100  # percent
    only_in_game: bool = True
    ignore_while_typing: bool = True
    auto_update: bool = True  # installed copies only
    # Part of a player's app id, e.g. "spotify". Empty = whatever Windows
    # considers the current media session.
    preferred_player: str = ""
    # Players restart the current song if you press "previous" a few seconds
    # in. When true we press it a second time so you really go back.
    force_previous: bool = True
    # Full-screen games are recognised by themselves. This is for one played in
    # a window: how its title starts.
    game_window_title: str = ""

    accepted_policy: str = ""  # date of the privacy policy they accepted

    # Offer to set up the browser extension at launch, until it has linked once
    offer_extension: bool = True

    # Parties
    party_name: str = ""
    party_service: str = "auto"  # which service plays the party's music here
    party_open_control: bool = True  # guests may skip/pause when we host
    party_broker: str = "broker.hivemq.com:8883"  # MQTT relay, must support TLS
    spotify_client_id: str = ""

    @classmethod
    def from_dict(cls, raw: dict) -> "Config":
        """Build a config, replacing anything missing or invalid by its default."""
        cfg = cls()
        if not isinstance(raw, dict):
            return cfg

        for name, known in (("bindings", BUTTONS), ("keyboard_bindings", KEYS)):
            bindings = raw.get(name)
            if not isinstance(bindings, dict):
                continue
            for action in ACTIONS:
                chord = bindings.get(action)
                if isinstance(chord, list) and all(
                    isinstance(b, str) and b in known for b in chord
                ):
                    getattr(cfg, name)[action] = list(dict.fromkeys(chord))

        for name, choices in (
            ("mode", MODES),
            ("party_service", PARTY_SERVICES),
        ):
            value = raw.get(name)
            if isinstance(value, str) and value in choices:
                setattr(cfg, name, value)
        for name, low, high in (
            ("popup_seconds", 1, 30),
            ("opacity", 20, 100),
            ("scale", 60, 200),
        ):
            value = raw.get(name)
            if isinstance(value, int) and not isinstance(value, bool):
                setattr(cfg, name, min(high, max(low, value)))
        for name in (
            "only_in_game", "ignore_while_typing", "force_previous", "party_open_control",
            "auto_update", "offer_extension",
        ):  # fmt: skip
            if isinstance(raw.get(name), bool):
                setattr(cfg, name, raw[name])
        old = raw.get("position")  # a corner's name, up to version 2.1
        if isinstance(old, str) and old in PRESETS:
            cfg.overlay_x, cfg.overlay_y = PRESETS[old]
        for name in ("overlay_x", "overlay_y"):
            value = _fraction(raw.get(name))
            if value is not None:
                setattr(cfg, name, value)
        positions = raw.get("game_positions")
        for game, spot in positions.items() if isinstance(positions, dict) else ():
            if isinstance(spot, list) and len(spot) == 2:
                x, y = map(_fraction, spot)
                if game and x is not None and y is not None:
                    cfg.game_positions[game] = [x, y]
        for name in (
            "preferred_player", "party_name", "spotify_client_id", "game_window_title",
            "accepted_policy",
        ):  # fmt: skip
            if isinstance(raw.get(name), str):
                setattr(cfg, name, raw[name].strip())
        broker = raw.get("party_broker")
        if isinstance(broker, str) and broker.strip():
            cfg.party_broker = broker.strip()
        return cfg

    def position(self, game: str = "") -> tuple[float, float]:
        """Where the overlay goes in a game; "" is every game without its own spot."""
        x, y = self.game_positions.get(game, (self.overlay_x, self.overlay_y))
        return x, y

    def set_position(self, game: str, x: float, y: float) -> None:
        if game:
            self.game_positions[game] = [x, y]
        else:
            self.overlay_x, self.overlay_y = x, y

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "Config":
        """The saved settings, or their backup if they're missing or damaged."""
        for file in (path, _backup(path)):
            try:
                raw = json.loads(file.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    raise ValueError("not a settings file")
            except FileNotFoundError:
                continue
            except ValueError:
                # Keep the broken file so hand edits aren't lost.
                os.replace(file, path.with_suffix(".broken.json"))
                continue
            config = cls.from_dict(raw)
            if file != path:
                config.save(path)
            return config
        return cls()

    def back_up(self, path: Path = CONFIG_PATH) -> None:
        """Remember these settings as good ones. Done at every start."""
        self._write(_backup(path))

    def save(self, path: Path = CONFIG_PATH) -> None:
        self._write(path)

    def _write(self, path: Path) -> None:
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as file:
            json.dump(asdict(self), file, indent=2)
            file.flush()
            os.fsync(file.fileno())  # or a power cut could leave an empty file
        os.replace(tmp, path)


def _fraction(value) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value == value:
        return min(1.0, max(0.0, float(value)))
    return None


def _backup(path: Path) -> Path:
    return path.with_suffix(".backup.json")
