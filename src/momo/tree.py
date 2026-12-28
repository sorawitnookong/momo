"""Changing which files a server has: upload, delete, rename, and a bin that everything removed goes to first."""

import os
import re
import secrets
import shutil
import time
from pathlib import Path

from . import files, props
from .config import read_json, write_json
from .pack import MAX_FILES, RESERVED, SPARE
from .server import Server, ServerError

IDLE = 60  # an upload nobody has fed for this long is over
IN_USE = "มีโปรแกรมอื่นใช้ไฟล์นี้อยู่ ปิดก่อนแล้วลองใหม่"
BIN_ID = re.compile(r"[0-9a-f]{8}")


def ready(s: Server) -> None:
    if s.running:
        raise ServerError("ปิดเซิร์ฟก่อน แล้วค่อยอัปโหลด ลบ หรือเปลี่ยนชื่อ")
    s.not_busy()


def _root(s: Server) -> Path:
    return (s.folder / "files").resolve()


def _name(name: str) -> str:
    if (not name or len(name) > 200 or name[-1] in " ." or name[0] == " " or RESERVED.fullmatch(name)
            or re.search(r'[\\/:*?"<>|\x00-\x1f]', name)):
        raise ServerError(f"ใช้ชื่อ {name[:40]} ไม่ได้")
    return name


def _have(s: Server, path: str) -> Path:
    """Something that is there and may be moved. Momo reaches the server through server.properties, so that one stays."""
    real = files._real(s, path) if path else None
    if not real:
        raise ServerError("ไม่เจอไฟล์หรือโฟลเดอร์นี้")
    if real == _root(s) / files.PROPERTIES:
        raise ServerError("server.properties ลบหรือเปลี่ยนชื่อไม่ได้ Momo ต้องใช้ แต่กดเข้าไปแก้ได้")
    return real


class Places:
    """Where uploaded paths really land, whatever way they are spelled."""

    def __init__(self, s: Server):
        self.root, self.parents = _root(s), {}

    def find(self, path: str) -> Path:
        *folders, name = path.split("/")
        parent = "/".join(folders)
        if parent not in self.parents:
            for f in folders:
                _name(f)
            real = (self.root / parent).resolve()
            if not real.is_relative_to(self.root):
                raise ServerError("ไม่เจอโฟลเดอร์นี้")
            self.parents[parent] = real
        target = self.parents[parent] / _name(name)
        if os.path.lexists(target):
            target = target.resolve()
            if not target.is_relative_to(self.root):
                raise ServerError("ไม่เจอโฟลเดอร์นี้")
        if len(str(target)) >= 260:
            raise ServerError(f"ชื่อยาวเกินที่ Windows รับได้: {name[:60]}")
        return target


# --- the bin

def _bin(s: Server, tid: str) -> Path:
    where = s.folder / "trash" / tid
    if not BIN_ID.fullmatch(tid) or not (where / "info.json").is_file():
        raise ServerError("ไม่เจออันนี้ในถังขยะ")
    return where


def _new_bin(s: Server, what: str, name: str) -> Path:
    where = s.folder / "trash" / secrets.token_hex(4)
    (where / "f").mkdir(parents=True)
    write_json(where / "info.json", {"what": what, "name": name, "at": time.time()})
    return where


def _aside(s: Server, where: Path, real: Path) -> None:
    kept = where / "f" / real.relative_to(_root(s))
    kept.parent.mkdir(parents=True, exist_ok=True)
    real.rename(kept)


def _drop_if_empty(where: Path) -> None:
    if not any(p.is_file() for p in (where / "f").rglob("*")):
        shutil.rmtree(where, ignore_errors=True)


def delete(s: Server, path: str) -> None:
    ready(s)
    real = _have(s, path)
    where = _new_bin(s, "deleted", path)
    try:
        _aside(s, where, real)
    except OSError as e:
        shutil.rmtree(where, ignore_errors=True)  # a rename is all or nothing, so this holds nothing yet
        raise ServerError(IN_USE) from e


def trash(s: Server) -> list[dict]:
    rows = []
    for info in (s.folder / "trash").glob("*/info.json"):
        try:
            r, size, count = read_json(info), 0, 0
            for folder, _, names in os.walk(info.parent / "f"):
                for n in names:
                    size, count = size + os.path.getsize(os.path.join(folder, n)), count + 1
            rows.append({"id": info.parent.name, "what": r["what"], "name": r["name"], "at": r["at"], "size": size, "files": count})
        except (ValueError, KeyError, TypeError, OSError):
            continue
    return sorted(rows, key=lambda r: -r["at"])


def restore(s: Server, tid: str) -> None:
    """Back to where it was. Anything standing there now goes to the bin in turn."""
    ready(s)
    where, root = _bin(s, tid), _root(s)
    name = read_json(where / "info.json")["name"]
    swapped = _new_bin(s, "replaced", name)

    def put(src: Path, dst: Path) -> None:
        if src.is_dir() and dst.is_dir():
            for child in list(src.iterdir()):
                put(child, dst / child.name)
            return
        if os.path.lexists(dst):
            _aside(s, swapped, dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
    try:
        put(where / "f", root)
        shutil.rmtree(where, ignore_errors=True)
    except OSError as e:
        raise ServerError(f"กู้คืนได้ไม่ครบ {IN_USE} ที่เหลือยังอยู่ในถังขยะ") from e
    finally:
        _drop_if_empty(swapped)


def purge(s: Server, tid: str) -> None:
    where = _bin(s, tid)
    s.not_busy()
    try:
        shutil.rmtree(where / "f")
        shutil.rmtree(where)
    except OSError as e:
        raise ServerError(IN_USE) from e


# --- small changes

def _free(s: Server, path: str) -> Path:
    target = Places(s).find(path)
    if os.path.lexists(target):
        raise ServerError("มีชื่อนี้อยู่แล้ว")
    if target == _root(s) / files.PROPERTIES:
        raise ServerError("server.properties ต้องใช้วิธีอัปโหลดแทน")
    return target


def make(s: Server, path: str, folder: bool) -> None:
    """A new folder, or an empty file."""
    ready(s)
    target = _free(s, path)
    try:
        target.mkdir() if folder else target.touch(exist_ok=False)
    except OSError as e:
        raise ServerError("สร้างไม่ได้ ลองใหม่อีกครั้ง") from e


def move(s: Server, path: str, to: str) -> None:
    """Rename and move are the same thing."""
    ready(s)
    real, world = _have(s, path), path == level(s)
    if to == path:
        return
    target = Places(s).find(to)
    if real == target:  # only the case changes, and `find` gave back the old spelling
        target = real.with_name(_name(to.rsplit("/", 1)[-1]))
    else:
        target = _free(s, to)
    if target.is_relative_to(real) and target != real and target.parent != real.parent:
        raise ServerError("ย้ายโฟลเดอร์เข้าไปในตัวมันเองไม่ได้")
    if not target.parent.is_dir():
        raise ServerError("ไม่เจอโฟลเดอร์ปลายทาง")
    try:
        real.rename(target)
    except OSError as e:
        raise ServerError(IN_USE) from e
    if world and "/" not in to:
        _set_level(s, to)  # or the server would make a new, empty world


def download(s: Server, path: str) -> Path | str:
    """A file to send, or text for the one file that holds a password."""
    real = files._real(s, path) if path else None
    if not real or not real.is_file():
        raise ServerError("ไม่เจอไฟล์นี้")
    if path == files.PROPERTIES:
        return files.read(s, path)["text"]
    try:
        with open(real, "rb") as f:
            f.read(1)
    except OSError as e:
        raise ServerError("อ่านไฟล์ไม่ได้ อาจมีโปรแกรมอื่นใช้อยู่") from e
    return real


# --- which folder is the world

def level(s: Server) -> str:
    try:
        text = files._text(files.PROPERTIES, (s.folder / "files" / files.PROPERTIES).read_bytes())
    except (OSError, ServerError):
        text = ""
    return props.value(text, "level-name") or "world"


def _set_level(s: Server, name: str) -> None:
    p = s.folder / "files" / files.PROPERTIES
    old = p.read_bytes() if p.exists() else b""
    lines = [x for x in files._text(files.PROPERTIES, old).splitlines() if props.key(x) != "level-name"]
    files._replace(s, files.PROPERTIES, p, old, "\n".join([*lines, f"level-name={name}", ""]), keep=bool(old))


def worlds(s: Server) -> list[str]:
    return sorted(p.parent.name for p in (s.folder / "files").glob("*/level.dat"))


def use_world(s: Server, name: str) -> None:
    ready(s)
    if name not in worlds(s):
        raise ServerError("โฟลเดอร์นี้ไม่ใช่แมพ ต้องมี level.dat อยู่ข้างใน")
    _set_level(s, name)


# --- uploads

class Upload:
    """One batch of files on its way in. Each file is written aside and moved into place once it is whole."""

    def __init__(self, s: Server, wanted: dict[str, tuple[Path, int]]):
        self.s, self.wanted, self.id = s, wanted, secrets.token_hex(8)
        self.total = sum(size for _, size in wanted.values()) or 1
        self.got = self.done = 0
        self.last, self.closed = time.monotonic(), False
        self.folder = s.folder / "incoming" / self.id
        self.folder.mkdir(parents=True)
        self.old: Path | None = None

    @property
    def idle(self) -> bool:
        return time.monotonic() - self.last > IDLE

    async def put(self, path: str, chunks) -> None:
        if self.closed or path not in self.wanted:
            raise ServerError("การอัปโหลดนี้จบไปแล้ว ลองใหม่อีกครั้ง")
        target, size = self.wanted[path]
        part, got = self.folder / secrets.token_hex(8), 0
        try:
            with open(part, "xb") as f:
                async for chunk in chunks:
                    got += len(chunk)
                    if got > size:
                        break
                    f.write(chunk)
                    self.got, self.last = self.got + len(chunk), time.monotonic()
            if got != size:
                self.got -= min(got, size)
                raise ServerError(f"{path} มาไม่ครบ")
            if self.closed or path not in self.wanted:
                raise ServerError("การอัปโหลดนี้จบไปแล้ว ลองใหม่อีกครั้ง")
            self._place(part, target)
            del self.wanted[path]
            self.done, self.last = self.done + 1, time.monotonic()
        except OSError as e:
            raise ServerError(f"เขียน {path} ไม่ได้ อาจมีโปรแกรมอื่นใช้อยู่ หรือดิสก์เต็ม") from e
        finally:
            part.unlink(missing_ok=True)

    def _place(self, part: Path, target: Path) -> None:
        if target == _root(self.s) / files.PROPERTIES:
            return self._settings(part, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        moved = None
        if os.path.lexists(target):
            self.old = self.old or _new_bin(self.s, "replaced", "ของเดิมก่อนอัปโหลด")
            moved = self.old / "f" / target.relative_to(_root(self.s))
            _aside(self.s, self.old, target)
        try:
            part.rename(target)
        except OSError:
            if moved:
                moved.rename(target)
            raise

    def _settings(self, part: Path, target: Path) -> None:
        """Kept in step with what Momo needs, the same as saving it in the page."""
        text = files._text(files.PROPERTIES, files._load(part))
        old = target.read_bytes() if target.exists() else b""
        files._replace(self.s, files.PROPERTIES, target, old, text, keep=bool(old))

    def close(self) -> None:
        self.closed = True
        shutil.rmtree(self.folder, ignore_errors=True)
        if self.old:
            _drop_if_empty(self.old)


def plan(s: Server, listed: list[tuple[str, int]], clash: str) -> tuple[dict[str, tuple[Path, int]], list[str]]:
    """What would be written, and which of it is there already."""
    if not listed or len(listed) > MAX_FILES:
        raise ServerError("ไม่มีไฟล์ให้อัปโหลด" if not listed else "ไฟล์เยอะเกินไป แบ่งเป็นหลายรอบนะ")
    places, wanted, there, seen = Places(s), {}, [], set()
    for path, size in listed:
        target = places.find(path)
        if (low := str(target).lower()) in seen:
            raise ServerError(f"มีไฟล์ชื่อซ้ำกัน: {path[:80]}")
        seen.add(low)
        if target.is_dir():
            raise ServerError(f"มีโฟลเดอร์ชื่อ {path[:80]} อยู่แล้ว")
        if target.exists():
            there.append(path)
            if clash == "skip":
                continue
        wanted[path] = (target, size)
    if shutil.disk_usage(s.folder).free < sum(size for _, size in wanted.values()) + SPARE:
        raise ServerError("พื้นที่ในเครื่องที่เปิดเซิร์ฟไม่พอ")
    return wanted, there
