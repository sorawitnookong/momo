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
ROOTS = ("config", "defaultconfigs", "kubejs")
TYPES = {".toml", ".json", ".json5", ".jsonc", ".cfg", ".conf", ".ini", ".properties", ".txt", ".yml", ".yaml", ".snbt",
         ".js", ".ts", ".zs", ".xml", ".csv", ".md", ".mcfunction", ".local"}
RCON = ("enable-rcon", "rcon.port", "rcon.password")
BOM = b"\xef\xbb\xbf"


def _root(s: Server) -> Path:
    return s.folder / "files"


def _roots(s: Server) -> list[str]:
    try:
        text = (_root(s) / PROPERTIES).read_text("utf-8", "replace")
    except OSError:
        text = ""
    return [*ROOTS, f"{props.value(text, 'level-name') or 'world'}/serverconfig"]


def listing(s: Server) -> list[str]:
    root, found = _root(s), []
    for top in _roots(s):
        if (root / top).is_junction():
            continue
        for folder, inside, names in os.walk(root / top):
            inside[:] = [d for d in inside if not os.path.isjunction(os.path.join(folder, d))]  # walk would follow these
            for name in names:
                p = Path(folder, name)
                if p.suffix.lower() in TYPES:
                    try:
                        if p.stat().st_size <= MAX_BYTES:
                            found.append(p.relative_to(root).as_posix())
                    except OSError:
                        continue  # gone or locked since the folder was read
    first = [PROPERTIES] if (root / PROPERTIES).is_file() else []
    return first + sorted(set(found), key=str.lower)


def _find(s: Server, path: str) -> Path:
    """The file, only if `path` is its one true spelling inside a folder we show."""
    allowed = path == PROPERTIES or (any(path.startswith(r + "/") for r in _roots(s)) and Path(path).suffix.lower() in TYPES)
    try:
        real = (_root(s) / path).resolve(strict=True)
        if allowed and ":" not in path and real.is_file() and real.relative_to(_root(s).resolve()).as_posix() == path:
            return real
    except (OSError, ValueError):
        pass
    raise ServerError("ไม่เจอไฟล์นี้ หรือแก้จากหน้านี้ไม่ได้")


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
    if not force and _broken(path, text) and not _broken(path, _text(path, old)):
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
