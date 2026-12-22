"""Button and key names, and combo ("chord") detection. No hardware access in here."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

# id -> label. Xbox name first, PlayStation name second where they differ.
BUTTONS = {
    "back": "View / Share",
    "start": "Menu / Options",
    "guide": "Guide / PS",
    "lb": "LB / L1",
    "rb": "RB / R1",
    "lt": "LT / L2",
    "rt": "RT / R2",
    "ls": "Left stick click",
    "rs": "Right stick click",
    "a": "A / Cross",
    "b": "B / Circle",
    "x": "X / Square",
    "y": "Y / Triangle",
    "dpad_up": "D-pad up",
    "dpad_down": "D-pad down",
    "dpad_left": "D-pad left",
    "dpad_right": "D-pad right",
    "misc": "Share / Mic",
    "paddle1": "Paddle 1",
    "paddle2": "Paddle 2",
    "paddle3": "Paddle 3",
    "paddle4": "Paddle 4",
    "touchpad": "Touchpad click",
}


# id -> (Windows virtual-key code, label). Ids start with "key_" so they can't
# be mistaken for controller buttons. Esc is left out: it cancels recording.
KEYS = {
    "key_ctrl": (0x11, "Ctrl"),
    "key_alt": (0x12, "Alt"),
    "key_shift": (0x10, "Shift"),
    **{f"key_f{n}": (0x6F + n, f"F{n}") for n in range(1, 25)},
    **{f"key_{c.lower()}": (ord(c), c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
    "key_left": (0x25, "Left arrow"),
    "key_up": (0x26, "Up arrow"),
    "key_right": (0x27, "Right arrow"),
    "key_down": (0x28, "Down arrow"),
    "key_space": (0x20, "Space"),
    "key_enter": (0x0D, "Enter"),
    "key_tab": (0x09, "Tab"),
    "key_backspace": (0x08, "Backspace"),
    "key_capslock": (0x14, "Caps Lock"),
    "key_insert": (0x2D, "Insert"),
    "key_delete": (0x2E, "Delete"),
    "key_home": (0x24, "Home"),
    "key_end": (0x23, "End"),
    "key_pageup": (0x21, "Page Up"),
    "key_pagedown": (0x22, "Page Down"),
    "key_pause": (0x13, "Pause"),
    "key_scrolllock": (0x91, "Scroll Lock"),
    **{f"key_num{n}": (0x60 + n, f"Num {n}") for n in range(10)},
    "key_nummultiply": (0x6A, "Num *"),
    "key_numadd": (0x6B, "Num +"),
    "key_numsubtract": (0x6D, "Num -"),
    "key_numdecimal": (0x6E, "Num ."),
    "key_numdivide": (0x6F, "Num /"),
    "key_comma": (0xBC, ","),
    "key_period": (0xBE, "."),
    "key_minus": (0xBD, "-"),
    "key_equals": (0xBB, "="),
    # What's printed on these differs between keyboard layouts (US shown).
    "key_semicolon": (0xBA, ";"),
    "key_slash": (0xBF, "/"),
    "key_backquote": (0xC0, "`"),
    "key_bracketleft": (0xDB, "["),
    "key_backslash": (0xDC, "\\"),
    "key_bracketright": (0xDD, "]"),
    "key_quote": (0xDE, "'"),
    "key_oem8": (0xDF, "OEM 8"),
    "key_oem102": (0xE2, "OEM 102"),
    "key_mouse4": (0x05, "Mouse 4"),
    "key_mouse5": (0x06, "Mouse 5"),
}

_LABELS = {**BUTTONS, **{key: label for key, (_, label) in KEYS.items()}}


def chord_label(chord: Iterable[str]) -> str:
    chord = set(chord)
    return "  +  ".join(name for key, name in _LABELS.items() if key in chord) or "Not set"


def find_conflict(
    action: str, chord: Iterable[str], bindings: Mapping[str, Iterable[str]]
) -> str | None:
    """Return the action whose combo contains, or is contained in, `chord`.

    With "View" and "View + RB" both bound, reaching for the second would
    always fire the first, so such pairs aren't allowed.
    """
    chord = set(chord)
    for other, other_chord in bindings.items():
        other_chord = set(other_chord)
        if other == action or not other_chord or not chord:
            continue
        if chord <= other_chord or other_chord <= chord:
            return other
    return None


class ChordDetector:
    """Fires an action once, at the moment its last button goes down.

    Unrelated held buttons are ignored, so combos work while accelerating.
    """

    def __init__(self, bindings: Mapping[str, Iterable[str]]):
        self._previous: frozenset[str] = frozenset()
        self.set_bindings(bindings)

    def set_bindings(self, bindings: Mapping[str, Iterable[str]]) -> None:
        self._bindings = {a: frozenset(c) for a, c in bindings.items() if c}

    def update(self, pressed: Iterable[str]) -> str | None:
        pressed = frozenset(pressed)
        new = pressed - self._previous
        self._previous = pressed
        hits = [a for a, c in self._bindings.items() if c <= pressed and c & new]
        return max(hits, key=lambda a: len(self._bindings[a]), default=None)


class ChordRecorder:
    """Collects every button held during one press, for rebinding.

    Buttons already down when recording starts are ignored until released.
    """

    def __init__(self, already_down: Iterable[str] = ()):
        self._ignored = set(already_down)
        self.buttons: set[str] = set()

    def update(self, pressed: Iterable[str]) -> set[str] | None:
        """Return the finished combo once everything has been let go."""
        pressed = set(pressed)
        self._ignored &= pressed
        pressed -= self._ignored
        self.buttons |= pressed
        return self.buttons if self.buttons and not pressed else None
