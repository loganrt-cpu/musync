"""Party codes, encryption and clock sync. No network access in here."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time

from ..win32 import Aes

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
    The format is Fernet (github.com/fernet/spec), as in every version so far.
    """

    VERSION = b"\x80"

    def __init__(self, code: str) -> None:
        secret = hashlib.scrypt(
            code.replace("-", "").encode(),
            salt=b"rl-music-overlay/party/v1",
            n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=48,
        )  # fmt: skip
        self.topic = "rlmo/1/" + secret[:16].hex()
        self._signing_key, self._aes = secret[16:32], Aes(secret[32:])

    def _signature(self, data: bytes) -> bytes:
        return hmac.digest(self._signing_key, data, "sha256")

    def seal(self, message: dict) -> bytes:
        text = json.dumps(message, separators=(",", ":"), ensure_ascii=False)
        start, now = secrets.token_bytes(16), int(time.time()).to_bytes(8, "big")
        data = self.VERSION + now + start + self._aes.encrypt(text.encode(), start)
        return base64.urlsafe_b64encode(data + self._signature(data))

    def open(self, payload: bytes) -> dict | None:
        if len(payload) > MAX_MESSAGE:
            return None
        try:
            token = base64.urlsafe_b64decode(payload)
            data, signature = token[:-32], token[-32:]
            if data[:1] != self.VERSION:
                return None
            if not hmac.compare_digest(signature, self._signature(data)):
                return None  # damaged, or not from someone in the party
            message = json.loads(self._aes.decrypt(data[25:], data[9:25]))
        except (OSError, ValueError):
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
