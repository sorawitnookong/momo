"""All the servers together, plus the ones still being installed."""

import asyncio
import logging
import msvcrt
import secrets
import shutil
from pathlib import Path

import httpx
import psutil

from . import java
from .config import read_json
from .installer import Spec, install
from .net import DownloadError
from .server import Server, ServerError

log = logging.getLogger(__name__)
STOP_WAIT = 120


class AlreadyRunning(Exception):
    pass


def lock(home: Path):
    """Hold the returned file open: only one Momo may look after a folder."""
    home.mkdir(parents=True, exist_ok=True)
    f = open(home / "momo.lock", "a+b")
    try:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as e:
        f.close()
        raise AlreadyRunning from e
    return f


class Manager:
    def __init__(self, home: Path, client: httpx.AsyncClient, on_change=lambda: None, on_lines=lambda sid, lines: None):
        self.home, self.client = home, client
        self.on_change, self.on_lines = on_change, on_lines
        self.servers: dict[str, Server] = {}
        self.installs: dict[str, dict] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    def argv(self, r: dict) -> list[str]:
        exe = java.find(r["java"], self.home / "java")
        if not exe:
            raise ServerError(f"ไม่เจอ Java {r['java']} ในโฟลเดอร์ของ Momo")
        return [str(exe), f"-Xmx{r['ram_mb']}M", "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8",
                "-jar", "server.jar", "nogui"]

    def load(self) -> None:
        shutil.rmtree(self.home / "staging", ignore_errors=True)  # installs cut off last time
        for path in sorted((self.home / "servers").glob("*/momo.json")):
            try:
                self._add(read_json(path)).adopt()
            except (ValueError, KeyError, TypeError):
                log.exception("skipped unreadable server %s", path)

    def _add(self, record: dict) -> Server:
        s = Server(record, self.home / "servers" / record["id"], self.argv, self.on_change, self.on_lines)
        self.servers[s.id] = s
        return s

    def view(self) -> list[dict]:
        done = sorted(self.servers.values(), key=lambda s: s.record["created"])
        return [s.view() for s in done] + list(self.installs.values())

    def get(self, sid: str) -> Server:
        if sid not in self.servers:
            raise ServerError("ไม่เจอเซิร์ฟนี้")
        return self.servers[sid]

    def start(self, sid: str) -> None:
        s = self.get(sid)
        for other in self.servers.values():
            if other is not s and other.running and other.record["port"] == s.record["port"]:
                raise ServerError(f"{other.record['name']} ใช้ port {s.record['port']} อยู่ ปิดตัวนั้นก่อนนะ")
        s.start()

    def create(self, spec: Spec) -> str:
        sid = secrets.token_hex(4)
        used = {s.record["rcon_port"] for s in self.servers.values()}
        used |= {s.record["port"] for s in self.servers.values()} | {spec.port}
        used |= {i["rcon_port"] for i in self.installs.values()}
        rcon_port = next(p for p in range(25575, 65535) if p not in used)
        self.installs[sid] = {
            "id": sid, "name": spec.name, "kind": "vanilla", "version": spec.version, "java": None,
            "ram_mb": spec.ram_mb, "port": spec.port, "rcon_port": rcon_port, "state": "installing",
            "reason": "", "step": "เตรียมที่ดิน", "progress": 0.0,
            "players": {"online": 0, "max": 0}, "mem_mb": 0, "overdue": False}
        self._tasks[sid] = asyncio.create_task(self._install(sid, spec, rcon_port))
        self.on_change()
        return sid

    async def _install(self, sid: str, spec: Spec, rcon_port: int) -> None:
        info = self.installs[sid]

        def progress(step: str, amount: float) -> None:
            if step != info["step"] or amount - info["progress"] >= 0.01:
                info.update(step=step, progress=round(amount, 3))
                self.on_change()

        try:
            record = await install(self.client, spec, sid, rcon_port, self.home, progress)
            del self.installs[sid]
            self._add(record)
        except (DownloadError, OSError) as e:
            log.warning("install failed: %r", e)
            reason = str(e) if isinstance(e, DownloadError) else "เขียนไฟล์ไม่ได้ เช็กพื้นที่ว่างในเครื่อง"
            info.update(state="failed", reason=reason)
        except Exception:
            log.exception("install failed")
            info.update(state="failed", reason="สร้างเซิร์ฟไม่สำเร็จ ดูรายละเอียดใน momo.log")
        finally:
            self._tasks.pop(sid, None)
            self.on_change()

    def dismiss(self, sid: str) -> None:
        if self.installs.get(sid, {}).get("state") != "failed":
            raise ServerError("เอาออกได้เฉพาะอันที่สร้างไม่สำเร็จ")
        del self.installs[sid]
        self.on_change()

    async def close(self) -> None:
        """Ask every server to save and stop. One that won't is left running, never killed."""
        for t in list(self._tasks.values()):
            t.cancel()
        live = [s for s in self.servers.values() if s.running]
        for s in live:
            s._again = False
            if s.state != "stopping":
                await s.stop()
        if live:
            await asyncio.wait([asyncio.create_task(s.wait()) for s in live], timeout=STOP_WAIT)
        for s in live:
            s.forget()


def host_stats() -> dict:
    mem = psutil.virtual_memory()
    return {"cpu": round(psutil.cpu_percent(None)), "ram": round(mem.percent), "ram_mb": mem.total >> 20}
