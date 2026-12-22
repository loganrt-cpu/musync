"""Where the overlay sits, as fractions of the room it can move in.

(0, 0) is the top left and (1, 1) the bottom right, so a spot means the same on
every screen, at every size, and in the small preview.
"""

from __future__ import annotations

PRESETS = {
    "top_left": (0.0, 0.0),
    "top_center": (0.5, 0.0),
    "top_right": (1.0, 0.0),
    "bottom_left": (0.0, 1.0),
    "bottom_center": (0.5, 1.0),
    "bottom_right": (1.0, 1.0),
}
SNAP = 0.03


def to_fraction(offset: float, room: float) -> float:
    """Fraction for a distance from the edge, pulled to edges and the middle."""
    value = min(1.0, max(0.0, offset / room)) if room > 0 else 0.0
    for line in (0.0, 0.5, 1.0):
        if abs(value - line) < SNAP:
            return line
    return round(value, 4)


def preset_at(x: float, y: float) -> str | None:
    return next((name for name, spot in PRESETS.items() if spot == (x, y)), None)
