"""Mods and plugins: jar files in a folder, turned off by renaming."""

import re
import zipfile
from pathlib import Path

from .server import Server, ServerError

FOLDERS = {"paper": "plugins", "fabric": "mods", "forge": "mods", "neoforge": "mods"}
MAX_BYTES = 512 << 20
OFF = ".disabled"
RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?")


def folder(record: dict) -> str | None:
    return FOLDERS.get(record["kind"])


def _dir(s: Server) -> Path:
    if not folder(s.record):
        raise ServerError("Vanilla ใส่ mod ไม่ได้")
    return s.folder / "files" / folder(s.record)


def _name(name: str) -> str:
    bad = len(name) > 150 or not name.isprintable() or re.search(r'[\\/:*?"<>|]', name)
    if bad or name.startswith(".") or not name.lower().endswith(".jar") or RESERVED.fullmatch(name):
        raise ServerError("ใส่ได้เฉพาะไฟล์ .jar ที่ชื่อปกติ")
    return name


def _find(s: Server, name: str) -> Path:
    path = _dir(s) / _name(name)
    for p in (path, path.with_name(path.name + OFF)):
        if p.is_file():
            return p
    raise ServerError("ไม่เจอไฟล์นี้")


def _stopped(s: Server) -> None:
    if s.running:
        raise ServerError("ปิดเซิร์ฟก่อน แล้วค่อยปิดหรือลบ mod")


def listing(s: Server) -> dict:
    if not folder(s.record):
        return {"folder": None, "files": []}
    found = [p for p in _dir(s).glob("*") if p.is_file() and p.name.removesuffix(OFF).lower().endswith(".jar")]
    files = [{"name": p.name.removesuffix(OFF), "size": p.stat().st_size, "on": not p.name.endswith(OFF)} for p in found]
    return {"folder": folder(s.record), "files": sorted(files, key=lambda f: f["name"].lower())}


async def add(s: Server, name: str, chunks) -> None:
    path = _dir(s) / _name(name)
    path.parent.mkdir(exist_ok=True)
    part = path.with_name(path.name + ".part")
    if part.exists() or path.exists() or path.with_name(path.name + OFF).exists():
        raise ServerError(f"มี {name} อยู่แล้ว ลบตัวเก่าก่อนถ้าจะเปลี่ยน")
    size = 0
    try:
        with open(part, "xb") as f:
            async for chunk in chunks:
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ServerError("ไฟล์ใหญ่เกิน 512 MB")
                f.write(chunk)
        if not zipfile.is_zipfile(part):
            raise ServerError(f"{name} ไม่ใช่ไฟล์ mod หรือไฟล์เสีย")
        part.rename(path)
    finally:
        part.unlink(missing_ok=True)


def toggle(s: Server, name: str) -> None:
    _stopped(s)
    p = _find(s, name)
    p.rename(p.with_name(name if p.name.endswith(OFF) else name + OFF))


def remove(s: Server, name: str) -> None:
    _stopped(s)
    _find(s, name).unlink()
