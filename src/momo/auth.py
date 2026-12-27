"""One password, in-memory sessions, and a brake on guessing."""

import hashlib
import hmac
import secrets
import time
from pathlib import Path

from .config import read_json, write_json

MAX_TRIES = 5
LOCK_SECONDS = 60
SESSION_SECONDS = 7 * 24 * 3600


class TooManyTries(Exception):
    pass


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26)


class Auth:
    def __init__(self, path: Path, clock=time.monotonic):
        self.path = path
        self.clock = clock
        self.saved = read_json(path)
        self.sessions: dict[str, float] = {}
        self.tries: dict[str, tuple[int, float]] = {}

    @property
    def is_set(self) -> bool:
        return self.saved is not None

    def set_password(self, password: str) -> None:
        salt = secrets.token_bytes(16)
        self.saved = {"salt": salt.hex(), "hash": _hash(password, salt).hex()}
        write_json(self.path, self.saved)
        self.sessions.clear()

    def login(self, password: str, ip: str) -> str | None:
        count, since = self.tries.get(ip, (0, 0.0))
        if count and self.clock() - since >= LOCK_SECONDS:
            count = 0
        if count >= MAX_TRIES:
            raise TooManyTries
        good = self.is_set and hmac.compare_digest(
            _hash(password, bytes.fromhex(self.saved["salt"])), bytes.fromhex(self.saved["hash"])
        )
        if not good:
            self.tries[ip] = (count + 1, self.clock())
            return None
        self.tries.pop(ip, None)
        return self.open_session()

    def open_session(self) -> str:
        token = secrets.token_urlsafe(32)
        self.sessions[token] = self.clock() + SESSION_SECONDS
        return token

    def valid(self, token: str | None) -> bool:
        return bool(token) and self.sessions.get(token, 0) > self.clock()

    def logout(self, token: str | None) -> None:
        self.sessions.pop(token, None)
