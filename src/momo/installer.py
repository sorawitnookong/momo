"""Builds a new server in a staging folder, then moves it into place."""

import asyncio
import contextlib
import logging
import secrets
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import catalog, java, pack, props
from .config import write_json
from .net import DownloadError, download

log = logging.getLogger(__name__)
INSTALL_SECONDS = 15 * 60
LABELS = {"forge": "Forge", "neoforge": "NeoForge"}


@dataclass(frozen=True)
class Spec:
    name: str
    kind: str
    version: str
    ram_min_mb: int
    ram_mb: int
    port: int
    build: str | None = None
    pack: Path | None = None


def properties(values: dict) -> str:
    """server.properties text; anything outside ASCII is escaped the way Java expects."""
    def esc(v):
        text = str(v).replace("\\", "\\\\").replace("\r", "").replace("\n", "\\n")
        units = text.encode("utf-16-be")
        codes = (int.from_bytes(units[i:i + 2]) for i in range(0, len(units), 2))
        return "".join(chr(c) if 32 <= c < 127 else f"\\u{c:04x}" for c in codes)
    return "".join(f"{k}={esc(v)}\n" for k, v in values.items())


async def run_installer(exe: Path, files: Path, label: str, progress) -> list[str]:
    """Forge and NeoForge put a server together themselves. Returns how to start it."""
    flags = subprocess.CREATE_NO_WINDOW
    with open(files.parent / "install.log", "wb") as out:
        p = await asyncio.create_subprocess_exec(
            str(exe), "-jar", "installer.jar", "--installServer", cwd=files, stdin=subprocess.DEVNULL,
            stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
        try:
            async with asyncio.timeout(INSTALL_SECONDS):
                amount = 0.6
                while p.returncode is None:
                    progress(f"ประกอบ {label}", amount)
                    amount += (0.97 - amount) * 0.03  # no real numbers to go by, so slow down towards the end
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(p.wait()), 1)
        except TimeoutError as e:
            raise DownloadError(f"ประกอบ {label} นานเกินไป ลองใหม่อีกครั้ง") from e
        finally:
            if p.returncode is None:
                p.kill()
                await p.wait()
    args = next(files.glob("libraries/**/win_args.txt"), None)
    if p.returncode or not args:
        tail = (files.parent / "install.log").read_text("utf-8", "replace")[-3000:]
        log.warning("%s installer ended with %s:\n%s", label, p.returncode, tail)
        raise DownloadError(f"ประกอบ {label} ไม่สำเร็จ ลองใหม่อีกครั้ง")
    for junk in ("installer.jar", "installer.jar.log", "run.bat", "run.sh", "user_jvm_args.txt"):
        (files / junk).unlink(missing_ok=True)
    return ["@" + args.relative_to(files).as_posix(), "nogui"]


async def add_pack(archive: Path, files: Path, progress) -> None:
    loop, stop = asyncio.get_running_loop(), threading.Event()
    work = asyncio.create_task(asyncio.to_thread(
        pack.unpack, archive, files, lambda p: loop.call_soon_threadsafe(progress, "วางไฟล์ของ pack", 0.7 + p * 0.28), stop))
    try:
        await asyncio.shield(work)
    except asyncio.CancelledError:  # let go of the files before the folder is cleared away
        stop.set()
        with contextlib.suppress(Exception):
            await work
        raise


async def install(client, spec: Spec, sid: str, rcon_port: int, home: Path, progress) -> dict:
    staging, final = home / "staging" / sid, home / "servers" / sid
    files = staging / "files"
    try:
        progress("หาเวอร์ชัน", 0.0)
        build = await catalog.resolve(client, spec.kind, spec.version, spec.build)
        exe = await java.ensure(client, build.java_major, home / "java",
                                lambda p: progress(f"โหลด Java {build.java_major}", 0.05 + p * 0.45))
        jar, share = ("installer.jar", 0.1) if build.installer else ("server.jar", 0.2 if spec.pack else 0.45)
        progress("โหลดตัวเซิร์ฟ", 0.5)
        await download(client, build.url, files / jar, build.algo, build.digest,
                       lambda p: progress("โหลดตัวเซิร์ฟ", 0.5 + p * share))
        launch = ["-jar", "server.jar", "nogui"]
        if build.installer:
            share = 0.7 if spec.pack else 1.0
            launch = await run_installer(exe, files, LABELS[spec.kind], lambda step, p: progress(step, p * share))
        extra = ""
        if spec.pack:
            await add_pack(spec.pack, files, progress)
            extra = await asyncio.to_thread(pack.settings, spec.pack)
        record = {
            "id": sid, "name": spec.name, "kind": spec.kind, "version": spec.version, "build": build.build,
            "java": build.java_major, "ram_min_mb": spec.ram_min_mb, "ram_mb": spec.ram_mb, "port": spec.port,
            "rcon_port": rcon_port, "rcon_password": secrets.token_hex(24), "created": time.time(), "launch": launch,
        }
        (files / "eula.txt").write_text("eula=true\n", encoding="ascii")
        (files / "server.properties").write_text(extra + properties({
            k: v for k, v in (("motd", spec.name), ("online-mode", "true")) if props.value(extra, k) is None
        } | {
            "server-port": spec.port,
            "enable-rcon": "true", "rcon.port": rcon_port, "rcon.password": record["rcon_password"],
            "broadcast-rcon-to-ops": "false",
        }), encoding="ascii")
        write_json(staging / "momo.json", record)
        final.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(final)
        return record
    finally:
        shutil.rmtree(staging, ignore_errors=True)
