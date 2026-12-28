"""Friends' accounts. A user can look, start, stop and back up. A helper can also change mods, files and
settings, which amounts to running programs on this PC. Accounts and deleting servers stay the admin's.

Coming in over Radmin VPN also needs the switch on and the address the admin wrote down for that friend.
"""

import ipaddress
import secrets
import time
from pathlib import Path

import psutil

from .access import RADMIN, is_radmin
from .auth import SESSION_SECONDS, Tries, hashed, matches
from .config import read_json, write_json

MOST = 30
ROLES = ("user", "helper")


class UserError(Exception):
    """Shown to the admin as is."""


class Users:
    def __init__(self, path: Path, tries: Tries, clock=time.monotonic):
        self.path, self.tries, self.clock = path, tries, clock
        saved = read_json(path, {})
        self.radmin: bool = saved.get("radmin", False)
        self.people: list[dict] = [{"role": "user"} | p for p in saved.get("people", [])]
        self.sessions: dict[str, tuple[str, float]] = {}

    def _save(self) -> None:
        write_json(self.path, {"radmin": self.radmin, "people": self.people})

    def _get(self, uid: str) -> dict:
        for p in self.people:
            if p["id"] == uid:
                return p
        raise UserError("ไม่เจอเพื่อนคนนี้")

    def named(self, name: str) -> dict | None:
        return next((p for p in self.people if p["name"].casefold() == name.casefold()), None)

    # --- getting in

    def may_reach(self, ip: str) -> bool:
        """Whether a Radmin address gets to see the sign-in page at all."""
        return self.radmin and any(self._at(p, ip) for p in self.people)

    @staticmethod
    def _at(person: dict, ip: str) -> bool:
        return is_radmin(ip) and bool(person["ip"]) and ipaddress.ip_address(ip.removeprefix("::ffff:")) == ipaddress.ip_address(person["ip"])

    def _from_here(self, person: dict, ip: str) -> bool:
        return not is_radmin(ip) or (self.radmin and self._at(person, ip))

    def login(self, name: str, password: str, ip: str) -> str | None:
        self.tries.check(ip)
        p = self.named(name)
        good = matches(password, p) and p is not None and self._from_here(p, ip)
        self.tries.note(ip, good)
        if not good:
            return None
        now = self.clock()
        self.sessions = {t: s for t, s in self.sessions.items() if s[1] > now}
        token = secrets.token_urlsafe(32)
        self.sessions[token] = (p["id"], now + SESSION_SECONDS)
        return token

    def who(self, token: str | None, ip: str) -> dict | None:
        uid, end = self.sessions.get(token or "", ("", 0))
        if end <= self.clock():
            return None
        return next((p for p in self.people if p["id"] == uid and self._from_here(p, ip)), None)

    def logout(self, token: str | None) -> None:
        self.sessions.pop(token, None)

    # --- the admin's side

    def view(self) -> dict:
        here = [a.address for found in psutil.net_if_addrs().values() for a in found if is_radmin(a.address)]
        return {"radmin": self.radmin, "here": here[0] if here else None,
                "people": [{k: p[k] for k in ("id", "name", "ip", "role")} for p in self.people]}

    def set_radmin(self, on: bool) -> None:
        self.radmin = on
        self._save()

    def add(self, name: str, password: str, ip: str, role: str) -> None:
        if len(self.people) >= MOST:
            raise UserError(f"เพิ่มเพื่อนได้ไม่เกิน {MOST} คน")
        if self.named(name):
            raise UserError("มีเพื่อนชื่อนี้แล้ว ใช้ชื่ออื่นนะ")
        if ip:
            try:
                ip = str(ipaddress.IPv4Address(ip))
            except ValueError:
                raise UserError("IP Radmin ไม่ถูก ต้องเป็นแบบ 26.x.x.x") from None
            if ipaddress.ip_address(ip) not in RADMIN:
                raise UserError("IP Radmin ต้องขึ้นต้นด้วย 26. ถ้าเพื่อนอยู่บ้านเดียวกันให้เว้นว่างไว้")
            if any(p["ip"] == ip for p in self.people):
                raise UserError("มีเพื่อนใช้ IP นี้แล้ว")
        self.people.append({"id": secrets.token_hex(4), "name": name, "ip": ip, "role": role} | hashed(password))
        self._save()

    def set_role(self, uid: str, role: str) -> None:
        self._get(uid)["role"] = role
        self._save()

    def set_password(self, uid: str, password: str) -> None:
        self._get(uid).update(hashed(password))
        self._save()
        self._sign_out(uid)

    def remove(self, uid: str) -> None:
        self.people.remove(self._get(uid))
        self._save()
        self._sign_out(uid)

    def _sign_out(self, uid: str) -> None:
        self.sessions = {t: s for t, s in self.sessions.items() if s[0] != uid}
