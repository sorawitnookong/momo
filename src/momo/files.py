"""Config files of one server, read and changed as text. Every save keeps the old copy."""

import hashlib
import json
import os
import re
import time
import tomllib
from pathlib import Path

from . import props
from .config import write_json
from .server import Server, ServerError

MAX_BYTES = 1 << 20
KEEP = 10
PROPERTIES = "server.properties"
MOST = 200
# Never text. Anything else is tried, and refused on reading if it turns out not to be.
BINARY = {".jar", ".zip", ".gz", ".xz", ".7z", ".rar", ".mca", ".mcr", ".mcc", ".dat", ".dat_old", ".nbt", ".schem", ".litematic", ".lock",
          ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".ogg", ".wav", ".mp3", ".ttf", ".otf", ".class", ".exe", ".dll", ".so", ".db",
          ".sqlite", ".bin", ".disabled"}
RCON = ("enable-rcon", "rcon.port", "rcon.password")
BOM = b"\xef\xbb\xbf"


def _root(s: Server) -> Path:
    return s.folder / "files"


def _entry(path: str, size: int) -> dict:
    return {"path": path, "size": size, "edit": size <= MAX_BYTES and Path(path).suffix.lower() not in BINARY}


def _real(s: Server, path: str) -> Path | None:
    """What `path` names, only if it is its one true spelling inside the server's folder."""
    try:
        real = (_root(s) / path).resolve(strict=True)
        if ":" not in path and path != "." and real.relative_to(_root(s).resolve()).as_posix() == (path or "."):
            return real
    except (OSError, ValueError):
        pass
    return None


def browse(s: Server, folder: str = "") -> dict:
    """One folder, the way a file manager shows it."""
    here = _real(s, folder)
    if not here or not here.is_dir():
        raise ServerError("ไม่เจอโฟลเดอร์นี้")
    folders, found = [], []
    try:
        with os.scandir(here) as entries:
            for e in entries:
                path = f"{folder}/{e.name}" if folder else e.name
                if e.is_symlink() or e.is_junction():
                    continue  # these may lead out of the server
                if e.is_dir():
                    folders.append(path)
                else:
                    found.append(_entry(path, e.stat().st_size))
    except OSError as e:
        raise ServerError("อ่านโฟลเดอร์นี้ไม่ได้ ลองใหม่อีกครั้ง") from e
    maps = [f for f in folders if (here / f / "level.dat").is_file()] if not folder else []
    return {"folder": folder, "maps": maps, "folders": sorted(folders, key=str.lower), "files": sorted(found, key=lambda f: f["path"].lower())}


def search(s: Server, words: str) -> dict:
    """Files anywhere in the server whose path holds every word; the ones that can be edited come first."""
    root, wanted, found = _root(s), words.lower().split(), []
    if not wanted:
        return {"total": 0, "files": []}
    for folder, inside, names in os.walk(root):
        inside[:] = [d for d in inside if not os.path.isjunction(os.path.join(folder, d))]  # walk would follow these
        base = Path(folder).relative_to(root).as_posix()
        for name in names:
            path = name if base == "." else f"{base}/{name}"
            if all(w in path.lower() for w in wanted):
                try:
                    found.append(_entry(path, os.path.getsize(os.path.join(folder, name))))
                except OSError:
                    continue  # gone since the folder was read
    found.sort(key=lambda f: (not f["edit"], f["path"].lower()))
    return {"total": len(found), "files": found[:MOST]}


def _find(s: Server, path: str) -> Path:
    real = _real(s, path) if path else None
    if not real or not real.is_file():
        raise ServerError("ไม่เจอไฟล์นี้")
    if real.suffix.lower() in BINARY:
        raise ServerError("ไฟล์นี้ไม่ใช่ไฟล์ข้อความ")
    return real


def _load(p: Path) -> bytes:
    try:
        if p.stat().st_size > MAX_BYTES:
            raise ServerError("ไฟล์ใหญ่เกิน 1 MB เปิดจากโฟลเดอร์แทนนะ")
        return p.read_bytes()
    except OSError as e:
        raise ServerError("อ่านไฟล์ไม่ได้ อาจมีโปรแกรมอื่นใช้อยู่") from e


def _text(path: str, data: bytes) -> str:
    """What the page shows: plain line ends, readable Thai, and no RCON lines."""
    try:
        text = data.removeprefix(BOM).decode("utf-8")
    except UnicodeDecodeError as e:
        raise ServerError("ไฟล์นี้ไม่ใช่ข้อความ UTF-8") from e
    if "\0" in text:
        raise ServerError("ไฟล์นี้ไม่ใช่ไฟล์ข้อความ")
    text = text.replace("\r\n", "\n")
    if path != PROPERTIES:
        return text
    text = "".join(line for line in text.splitlines(True) if props.key(line) not in RCON)

    def show(m):
        code = int(m[2], 16)
        return m[0] if code < 0x80 or 0xD800 <= code < 0xE000 else m[1] + chr(code)
    return re.sub(r"(?<!\\)((?:\\\\)*)\\u([0-9a-fA-F]{4})", show, text)


def _properties(s: Server, text: str) -> str:
    """Puts back what Momo needs to stay in touch with the server."""
    r = s.record
    lines = [line for line in text.split("\n") if props.key(line) not in RCON]
    if lines and not lines[-1]:
        lines.pop()
    if lines and lines[-1].endswith("\\"):
        lines.append("")  # or it would swallow the next line
    if props.value(text, "server-port") is None:
        lines.append(f"server-port={r['port']}")
    lines += ["enable-rcon=true", f"rcon.port={r['rcon_port']}", f"rcon.password={r['rcon_password']}", ""]
    return props.ascii_only("\n".join(lines))


def _port(s: Server, text: str) -> int:
    raw, now = props.value(text, "server-port"), s.record["port"]
    if raw is None or raw == str(now):
        return now
    if not re.fullmatch(r"[0-9]{4,5}", raw) or not 1024 <= int(raw) <= 65535 or int(raw) == s.record["rcon_port"]:
        raise ServerError(f"server-port ใช้ {raw[:20]} ไม่ได้ เลือกเลข 1024 ถึง 65535 ที่ว่างอยู่")
    if s.running:
        raise ServerError("ปิดเซิร์ฟก่อน แล้วค่อยเปลี่ยน server-port")
    return int(raw)


def _broken(path: str, text: str) -> bool:
    parse = {".json": json.loads, ".toml": tomllib.loads}.get(Path(path).suffix.lower())
    try:
        if parse:
            parse(text)
    except (ValueError, RecursionError):
        return True
    return False


def _shelf(s: Server, path: str) -> Path:
    return s.folder / "old-files" / hashlib.sha256(path.encode()).hexdigest()[:24]


def _copies(s: Server, path: str) -> list[Path]:
    return sorted(_shelf(s, path).glob("*.old"))


def _put(p: Path, data: bytes) -> None:
    tmp = p.with_name(p.name + ".momo.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except OSError as e:
        raise ServerError("เซฟไม่ได้ อาจมีโปรแกรมอื่นใช้ไฟล์นี้อยู่ หรือดิสก์เต็ม") from e
    finally:
        tmp.unlink(missing_ok=True)


def _view(s: Server, path: str, data: bytes) -> dict:
    return {"path": path, "text": _text(path, data), "stamp": hashlib.sha256(data).hexdigest(), "undo": len(_copies(s, path))}


def read(s: Server, path: str) -> dict:
    return _view(s, path, _load(_find(s, path)))


def _current(s: Server, path: str, stamp: str) -> tuple[Path, bytes]:
    p = _find(s, path)
    data = _load(p)
    if hashlib.sha256(data).hexdigest() != stamp:
        raise ServerError("ไฟล์นี้ถูกแก้จากที่อื่นแล้ว กดโหลดใหม่ก่อนนะ")
    return p, data


def _replace(s: Server, path: str, p: Path, old: bytes, text: str, keep: bool) -> dict:
    text = text.replace("\r\n", "\n")
    port = s.record.get("port")
    if path == PROPERTIES:
        port = _port(s, text)
        text = _properties(s, text)
    if old.count(b"\r\n") * 2 > old.count(b"\n"):
        text = text.replace("\n", "\r\n")
    try:
        data = (BOM if old.startswith(BOM) else b"") + text.encode("utf-8")
    except UnicodeEncodeError as e:
        raise ServerError("มีตัวอักษรที่เซฟไม่ได้") from e
    if len(data) > MAX_BYTES:
        raise ServerError("ไฟล์ใหญ่เกิน 1 MB")
    if data != old:
        if keep:
            _shelf(s, path).mkdir(parents=True, exist_ok=True)
            _put(_shelf(s, path) / f"{time.time_ns():020}.old", old)
        _put(p, data)
        for extra in _copies(s, path)[:-KEEP]:
            extra.unlink(missing_ok=True)
    if port != s.record.get("port"):
        s.record["port"] = port
        write_json(s.folder / "momo.json", s.record)
        s.on_change()
    return _view(s, path, data)


def save(s: Server, path: str, text: str, stamp: str, force: bool = False) -> dict:
    p, old = _current(s, path, stamp)
    before = _text(path, old)  # refuses anything that isn't text
    if not force and _broken(path, text) and not _broken(path, before):
        return {"warning": f"ไฟล์นี้เขียนไม่ถูกแบบ {p.suffix[1:].upper()} เซิร์ฟอาจเปิดไม่ขึ้นหรือล้างค่ากลับเป็นค่าเริ่มต้น"}
    return _replace(s, path, p, old, text, keep=True)


def undo(s: Server, path: str, stamp: str) -> dict:
    p, old = _current(s, path, stamp)
    copies = _copies(s, path)
    if not copies:
        raise ServerError("ไม่มีของเก่าให้ย้อนแล้ว")
    _replace(s, path, p, old, _text(path, _load(copies[-1])), keep=False)
    copies[-1].unlink(missing_ok=True)
    return read(s, path)
