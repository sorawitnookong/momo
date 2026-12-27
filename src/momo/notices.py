"""What the bell remembers."""

import time
from pathlib import Path

from .config import read_json, write_json

KEEP = 100


class Notices:
    def __init__(self, path: Path, on_change=lambda: None):
        self.path, self.on_change = path, on_change
        saved = read_json(path, {})
        self.items: list[dict] = saved.get("items", [])
        self.seen: int = saved.get("seen", 0)

    @property
    def latest(self) -> int:
        return self.items[-1]["id"] if self.items else self.seen

    @property
    def unread(self) -> int:
        return sum(n["id"] > self.seen for n in self.items)

    def _save(self) -> None:
        write_json(self.path, {"items": self.items, "seen": self.seen})
        self.on_change()

    def add(self, kind: str, text: str, server: str) -> None:
        self.items.append({"id": self.latest + 1, "at": time.time(), "kind": kind, "text": text, "server": server})
        del self.items[:-KEEP]
        self._save()

    def view(self) -> dict:
        return {"items": self.items[::-1], "seen": self.seen}

    def mark_seen(self, upto: int) -> None:
        self.seen = max(self.seen, min(upto, self.latest))
        self._save()

    def clear(self) -> None:
        self.seen, self.items = self.latest, []
        self._save()
