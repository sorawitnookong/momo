"""Private copies of Java, one per major version, kept inside Momo's folder."""

import asyncio
import contextlib
import shutil
import zipfile
from pathlib import Path

from .net import DownloadError, download, get_json

API = ("https://api.adoptium.net/v3/assets/latest/{major}/hotspot"
       "?architecture=x64&image_type=jre&os=windows&vendor=eclipse")
_locks: dict[int, asyncio.Lock] = {}


def find(major: int, root: Path) -> Path | None:
    return next((root / str(major)).glob("*/bin/java.exe"), None)


def unpack(archive: Path, dest: Path) -> None:
    base = dest.resolve()
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if not (base / name).resolve().is_relative_to(base):
                raise DownloadError("ไฟล์ Java ที่โหลดมาผิดปกติ")
        z.extractall(base)


async def ensure(client, major: int, root: Path, progress=None) -> Path:
    async with _locks.setdefault(major, asyncio.Lock()):
        if exe := find(major, root):
            return exe
        found = await get_json(client, API.format(major=major))
        if not found:
            raise DownloadError(f"หา Java {major} ไม่เจอ")
        pkg = found[0]["binary"]["package"]
        archive, staging = root / f"{major}.zip", root / f"{major}.new"
        try:
            await download(client, pkg["link"], archive, "sha256", pkg["checksum"], progress)
            shutil.rmtree(staging, ignore_errors=True)
            await asyncio.to_thread(unpack, archive, staging)
            if not next(staging.glob("*/bin/java.exe"), None):
                raise DownloadError("ไฟล์ Java ที่โหลดมาผิดปกติ")
            shutil.rmtree(root / str(major), ignore_errors=True)
            staging.rename(root / str(major))
        finally:
            with contextlib.suppress(OSError):  # still being unpacked if Momo is closing; next time replaces it
                archive.unlink(missing_ok=True)
            shutil.rmtree(staging, ignore_errors=True)
        return find(major, root)
