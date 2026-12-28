"""The admin's account: its password, its profile, and who is signed in."""

import hashlib
import hmac
import secrets
import time
from pathlib import Path

from .config import read_json, write_json

MAX_TRIES = 5
LOCK_SECONDS = 60
SESSION_SECONDS = 7 * 24 * 3600
AVATARS = ("momo", "kumo", "melly")
PROFILE = {"name": "เจ้าของบ้าน", "avatar": "momo", "last": None, "previous": None}


class TooManyTries(Exception):
    pass


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26)


def hashed(password: str) -> dict:
    salt = secrets.token_bytes(16)
    return {"salt": salt.hex(), "hash": _hash(password, salt).hex()}


def matches(password: str, saved: dict | None) -> bool:
    """Takes as long for an account that doesn't exist, so names can't be found by timing."""
    saved = saved or {"salt": "00" * 16, "hash": "00"}
    return hmac.compare_digest(_hash(password, bytes.fromhex(saved["salt"])), bytes.fromhex(saved["hash"]))


class Tries:
    """Slows guessing down, per address, over every account together."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.wrong: dict[str, tuple[int, float]] = {}

    def check(self, ip: str) -> None:
        count, since = self.wrong.get(ip, (0, 0.0))
        if count and self.clock() - since >= LOCK_SECONDS:
            del self.wrong[ip]
        elif count >= MAX_TRIES:
            raise TooManyTries

    def note(self, ip: str, good: bool) -> None:
        if good:
            self.wrong.pop(ip, None)
        else:
            self.wrong[ip] = (self.wrong.get(ip, (0, 0.0))[0] + 1, self.clock())


class Auth:
    def __init__(self, path: Path, clock=time.monotonic):
        self.path = path
        self.clock = clock
        self.saved = read_json(path)
        self.sessions: dict[str, float] = {}
        self.tries = Tries(clock)

    @property
    def is_set(self) -> bool:
        return self.saved is not None

    def _save(self, **changes) -> None:
        self.saved = PROFILE | (self.saved or {}) | changes
        write_json(self.path, self.saved)

    def set_password(self, password: str) -> None:
        self._save(**hashed(password))
        self.sessions.clear()

    def check(self, password: str, ip: str) -> bool:
        self.tries.check(ip)
        good = matches(password, self.saved)
        self.tries.note(ip, good)
        return good

    def login(self, password: str, ip: str) -> str | None:
        return self.open_session(ip) if self.check(password, ip) else None

    def open_session(self, ip: str) -> str:
        now = self.clock()
        self.sessions = {t: end for t, end in self.sessions.items() if end > now}
        token = secrets.token_urlsafe(32)
        self.sessions[token] = now + SESSION_SECONDS
        self._save(previous=self.saved.get("last"), last={"at": time.time(), "ip": ip})
        return token

    def valid(self, token: str | None) -> bool:
        return bool(token) and self.sessions.get(token, 0) > self.clock()

    def logout(self, token: str | None) -> None:
        self.sessions.pop(token, None)

    def logout_others(self, token: str) -> None:
        self.sessions = {t: end for t, end in self.sessions.items() if t == token}

    def profile(self) -> dict:
        now = self.clock()
        view = {k: (self.saved or {}).get(k, v) for k, v in PROFILE.items() if k != "last"}
        return view | {"sessions": sum(end > now for end in self.sessions.values())}

    def set_profile(self, name: str, avatar: str) -> None:
        self._save(name=name, avatar=avatar)
