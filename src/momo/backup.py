"""Copies of a server's world as zip files, and putting one back.

A copy only counts once it has been read back whole. Putting one back never destroys the
world that was there: that one is saved as a copy of its own first.
"""

import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
import zipfile
import zlib
from pathlib import Path

from . import files, props
from .config import read_json, write_json
from .server import Server, ServerError

log = logging.getLogger(__name__)
SPARE = 1 << 30
PARTS = ("", "_nether", "_the_end")  # Paper keeps the other two beside the first
ID = re.compile(r"\d{8}-\d{6}-[0-9a-f]{4}")


class Stopped(Exception):
    """Asked to give up halfway."""


def level(s: Server) -> str:
    try:
        text = files._text(files.PROPERTIES, (s.folder / "files" / files.PROPERTIES).read_bytes())
    except (OSError, ServerError):
        text = ""
    return props.value(text, "level-name") or "world"


def worlds(s: Server) -> list[str]:
    """The folders that make up the world, by their path inside the server."""
    names = [level(s) + part for part in PARTS]
    return [n for n in names if (p := files._real(s, n)) and p.is_dir() and p != (s.folder / "files").resolve()]


def _walk(root: Path, names: list[str]) -> list[tuple[Path, str, int]]:
    found = []

    def fail(e):
        raise e
    for name in names:
        for folder, inside, inner in os.walk(root / name, onerror=fail):
            inside[:] = [d for d in inside if not os.path.isjunction(os.path.join(folder, d))]
            for n in inner:
                p = Path(folder, n)
                if n != "session.lock" and not p.is_symlink():  # the lock belongs to the running game
                    found.append((p, p.relative_to(root).as_posix(), p.stat().st_size))
    return found


def _copy(src, out, stop: threading.Event, tick) -> None:
    while chunk := src.read(1 << 20):
        if stop.is_set():
            raise Stopped
        out.write(chunk)
        tick(len(chunk))


def _check(z: zipfile.ZipFile, stop: threading.Event, tick) -> None:
    for info in z.infolist():
        with z.open(info) as f:  # reading to the end compares the checksum
            while chunk := f.read(1 << 20):
                if stop.is_set():
                    raise Stopped
                tick(len(chunk))


def make(s: Server, home: Path, label: str, stop: threading.Event, progress) -> str:
    """Writes a copy and reads it back. Leaves nothing behind unless it is whole."""
    names = worlds(s)
    if not names:
        raise ServerError("ยังไม่มีแมพให้ backup ลองเปิดเซิร์ฟสักครั้งก่อน")
    home.mkdir(parents=True, exist_ok=True)
    bid = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    part = home / f"{bid}.part"
    try:
        todo = _walk(s.folder / "files", names)
        total = sum(size for *_, size in todo) or 1
        if shutil.disk_usage(home).free < total + SPARE:
            raise ServerError(f"พื้นที่ไม่พอ backup ต้องมีที่ว่างราว {(total + SPARE) / 2**30:.1f} GB")
        done = 0

        def tick(n):
            nonlocal done
            done += n
            progress(min(done / total / 2, 1.0))
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=1, strict_timestamps=False) as z:
            for path, name, _ in todo:
                try:
                    with open(path, "rb") as src, z.open(zipfile.ZipInfo.from_file(path, name, strict_timestamps=False), "w", force_zip64=True) as out:
                        _copy(src, out, stop, tick)
                except FileNotFoundError:
                    continue  # the game tidied it away meanwhile
            z.comment = json.dumps({"at": time.time(), "level": level(s), "label": label}).encode()
        with zipfile.ZipFile(part) as z:
            _check(z, stop, tick)
        part.rename(home / f"{bid}.zip")
        return bid
    except (zipfile.BadZipFile, zlib.error) as e:
        raise ServerError("backup ที่ทำออกมาอ่านไม่ผ่าน เลยไม่เก็บไว้ ลองใหม่อีกครั้ง") from e
    except OSError as e:
        log.warning("backup failed: %r", e)
        what = f" ({Path(e.filename).name})" if e.filename else ""
        raise ServerError(f"backup ไม่สำเร็จ อ่านหรือเขียนไฟล์ไม่ได้{what}") from e
    finally:
        part.unlink(missing_ok=True)


def listing(home: Path) -> list[dict]:
    rows = []
    for path in home.glob("*.zip"):
        try:
            with zipfile.ZipFile(path) as z:
                about = json.loads(z.comment)
            if ID.fullmatch(path.stem):
                rows.append({"id": path.stem, "at": about["at"], "label": about["label"], "size": path.stat().st_size})
        except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile):
            log.warning("skipped unreadable backup %s", path)
    return sorted(rows, key=lambda r: -r["at"])


def find(home: Path, bid: str) -> Path:
    path = home / f"{bid}.zip"
    if not ID.fullmatch(bid) or not path.is_file():
        raise ServerError("ไม่เจอ backup นี้")
    return path


def unpack(s: Server, path: Path, stop: threading.Event, progress) -> None:
    """Lays the copy out beside the server, ready to be swapped in."""
    swap = s.folder / "swap"
    shutil.rmtree(swap, ignore_errors=True)
    now = level(s)
    try:
        with zipfile.ZipFile(path) as z:
            was = json.loads(z.comment)["level"]
            total, done = sum(i.file_size for i in z.infolist()) or 1, 0
            if shutil.disk_usage(s.folder).free < total + SPARE:
                raise ServerError(f"พื้นที่ไม่พอกู้คืน ต้องมีที่ว่างราว {(total + SPARE) / 2**30:.1f} GB")

            def tick(n):
                nonlocal done
                done += n
                progress(done / total)
            base = (swap / "new").resolve()
            for info in z.infolist():
                part = next((x for x in reversed(PARTS) if info.filename.startswith(f"{was}{x}/")), None)
                if part is None:
                    raise ServerError("backup นี้มีไฟล์แปลกปน เลยไม่กู้คืนให้")
                target = base / (now + part) / info.filename[len(was + part) + 1:]  # the world may go by another name today
                if not target.resolve().is_relative_to(base / (now + part)):
                    raise ServerError("backup นี้มีไฟล์แปลกปน เลยไม่กู้คืนให้")
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as src, open(target, "xb") as out:
                    _copy(src, out, stop, tick)
    except (zipfile.BadZipFile, zlib.error, EOFError, ValueError, KeyError) as e:
        raise ServerError("backup นี้เสีย กู้คืนไม่ได้ แมพปัจจุบันยังอยู่เหมือนเดิม") from e
    except OSError as e:
        raise ServerError("เขียนไฟล์ไม่ได้ แมพปัจจุบันยังอยู่เหมือนเดิม") from e


def swap_in(s: Server) -> None:
    """Only renames, so it is over in a moment. If it fails, `mend` puts the old world back."""
    root, swap, now = s.folder / "files", s.folder / "swap", level(s)
    if not any((swap / "new" / (now + part)).is_dir() for part in PARTS):
        raise ServerError("ชื่อแมพใน server.properties เปลี่ยนระหว่างกู้คืน แมพเดิมยังอยู่ ลองใหม่อีกครั้ง")
    had = worlds(s)
    (swap / "old").mkdir()
    write_json(swap / "undo.json", {"level": now, "had": had})
    try:
        for name in had:
            (swap / "old" / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).rename(swap / "old" / name)
        for part in PARTS:
            if (new := swap / "new" / (now + part)).is_dir():
                (root / (now + part)).parent.mkdir(parents=True, exist_ok=True)
                new.rename(root / (now + part))
        (swap / "undo.json").unlink()  # from here on the new world is the one
    except OSError as e:
        raise ServerError("มีไฟล์แมพเปิดค้างอยู่ ปิดโปรแกรมที่ใช้ไฟล์นั้นก่อนแล้วลองใหม่ แมพเดิมยังอยู่") from e


def mend(s: Server) -> None:
    """Undoes a swap that didn't finish. Safe to repeat; raises OSError while a file is in use."""
    root, swap = s.folder / "files", s.folder / "swap"
    if not (swap / "undo.json").exists():
        return
    undo = read_json(swap / "undo.json")
    for part in PARTS:
        name = undo["level"] + part
        old, here = swap / "old" / name, root / name
        if here.exists() and (old.is_dir() or name not in undo["had"]):
            here.rename(swap / f"half{part}-{secrets.token_hex(2)}")
        if old.is_dir():
            old.rename(here)
    (swap / "undo.json").unlink()


def tidy(s: Server) -> None:
    """Clears what a restore left behind, never while the old world may still be in there."""
    if not (s.folder / "swap" / "undo.json").exists():
        shutil.rmtree(s.folder / "swap", ignore_errors=True)
