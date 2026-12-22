"""Party codes, encryption and clock sync. No network access in here."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets

from cryptography.fernet import Fernet, InvalidToken

ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"  # no look-alikes
CODE_LENGTH = 12
MAX_MESSAGE = 96 * 1024  # a full queue fits comfortably


def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    return "-".join(raw[i : i + 4] for i in range(0, CODE_LENGTH, 4))


def parse_code(text: str) -> str | None:
    """Tidy up a typed code, or None if it can't be one."""
    raw = re.sub(r"[\s-]", "", text).upper()
    if len(raw) != CODE_LENGTH or any(c not in ALPHABET for c in raw):
        return None
    return "-".join(raw[i : i + 4] for i in range(0, CODE_LENGTH, 4))


class Sealer:
    """Encrypts messages with a key only holders of the party code can derive.

    The relay sees an unrelated-looking topic name and unreadable payloads.
    """

    def __init__(self, code: str) -> None:
        secret = hashlib.scrypt(
            code.replace("-", "").encode(),
            salt=b"rl-music-overlay/party/v1",
            n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=48,
        )  # fmt: skip
        self.topic = "rlmo/1/" + secret[:16].hex()
        self._fernet = Fernet(base64.urlsafe_b64encode(secret[16:]))

    def seal(self, message: dict) -> bytes:
        text = json.dumps(message, separators=(",", ":"), ensure_ascii=False)
        return self._fernet.encrypt(text.encode())

    def open(self, payload: bytes) -> dict | None:
        if len(payload) > MAX_MESSAGE:
            return None
        try:
            message = json.loads(self._fernet.decrypt(payload))
        except (InvalidToken, ValueError):
            return None
        return message if isinstance(message, dict) else None


class ClockSync:
    """Estimates another PC's clock from ping round trips, like NTP."""

    def __init__(self) -> None:
        self._samples: list[tuple[float, float]] = []  # (round trip, offset)

    def add(self, sent: float, remote: float, received: float) -> None:
        trip = received - sent
        if trip < 0:
            return
        self._samples = [*self._samples[-7:], (trip, remote - (sent + received) / 2)]

    @property
    def count(self) -> int:
        return len(self._samples)

    @property
    def offset(self) -> float | None:
        """Remote clock minus ours, from the quickest (most accurate) trip."""
        return min(self._samples)[1] if self._samples else None
