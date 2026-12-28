"""One Minecraft server: its process, its console and its state.

The process writes its console to a file and lives on its own, so it survives Momo
going down. A new Momo finds it again through run.json and talks to it over RCON.
Momo never ends a server by force unless the user asks for it.
"""

import asyncio
import logging
import re
import socket
import subprocess
import time
from collections import deque
from pathlib import Path

import psutil

from .config import read_json, write_json
from .ping import ping
from .rcon import RconError, rcon

log = logging.getLogger(__name__)
TICK = 0.25
STATS_EVERY = 4.0
OVERDUE_SECONDS = 60
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
# The part before the message never holds "<", so players can't fake these in chat.
DONE = re.compile(r"^\[[^<]*\]: Done \([\d.,]+s\)!")
STOPPING = re.compile(r"^\[[^<]*\]: Stopping server")
BROKEN = re.compile(r"^\[[^<]*\]: (Encountered an unexpected exception|This crash report has been saved|\*+ FAILED TO BIND)")
VISIT = re.compile(r"^\[[^<]*\]: (\w{1,16}) (joined|left) the game$")
RUNNING = ("starting", "online", "stopping")


class ServerError(Exception):
    """Something the user should read."""


def port_free(port: int) -> bool:
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def spawn(argv: list[str], cwd: Path, out) -> subprocess.Popen:
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    kw = dict(cwd=cwd, stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT)
    try:  # leave any job (such as the one `uv run` makes) that would end us together
        return subprocess.Popen(argv, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kw)
    except PermissionError:
        return subprocess.Popen(argv, creationflags=flags, **kw)


class Server:
    def __init__(self, record: dict, folder: Path, argv, on_change=lambda: None, on_lines=lambda sid, lines: None,
                 on_event=lambda sid, kind, text: None):
        self.record, self.folder, self.argv = record, folder, argv
        self.on_change, self.on_lines, self.on_event = on_change, on_lines, on_event
        self._quiet = False
        self.busy = ""  # set while the world is being copied or put back
        self.state, self.reason = "offline", ""
        self.lines: deque[str] = deque(maxlen=500)
        self.players = {"online": 0, "max": 0}
        self.mem_mb = 0
        self.stop_since = None
        self._popen: subprocess.Popen | None = None
        self._proc: psutil.Process | None = None
        self._task: asyncio.Task | None = None
        self._again = False
        self._reset_tail()

    # --- what the outside sees

    @property
    def id(self) -> str:
        return self.record["id"]

    @property
    def running(self) -> bool:
        return self.state in RUNNING

    def view(self) -> dict:
        keep = ("id", "name", "kind", "version", "build", "java", "ram_mb", "ram_min_mb", "port")
        overdue = self.stop_since is not None and time.monotonic() - self.stop_since > OVERDUE_SECONDS
        return {k: self.record.get(k) for k in keep} | {
            "state": self.state, "reason": self.reason, "players": self.players,
            "mem_mb": self.mem_mb, "overdue": overdue}

    def tail(self, n: int = 200) -> list[str]:
        return list(self.lines)[-n:]

    # --- actions

    def start(self) -> None:
        if self.running:
            raise ServerError("เซิร์ฟนี้เปิดอยู่แล้ว")
        self.not_busy()
        for key in ("port", "rcon_port"):
            if not port_free(self.record[key]):
                raise ServerError(f"port {self.record[key]} มีโปรแกรมอื่นใช้อยู่ ปิดตัวนั้นก่อนแล้วลองใหม่")
        console = self.folder / "console.log"
        if console.exists():
            console.replace(self.folder / "console.prev.log")
        self.lines.clear()
        self._reset_tail()
        try:
            with open(console, "wb") as out:
                self._popen = spawn(self.argv(self.record), self.folder / "files", out)
        except OSError as e:
            raise ServerError("เปิด Java ไม่ได้") from e
        self._proc = psutil.Process(self._popen.pid)
        write_json(self.folder / "run.json", {"pid": self._proc.pid, "created": self._proc.create_time()})
        self.stop_since = None
        self._set("starting")
        self._task = asyncio.create_task(self._watch())

    def adopt(self) -> bool:
        """Pick up a server that kept running while Momo was away."""
        saved = read_json(self.folder / "run.json")
        if not saved:
            return False
        try:
            proc = psutil.Process(saved["pid"])
            if abs(proc.create_time() - saved["created"]) > 1:
                raise psutil.NoSuchProcess(saved["pid"])
        except psutil.Error:
            (self.folder / "run.json").unlink(missing_ok=True)
            return False
        self._proc = proc
        self._set("starting")
        self._quiet = True  # old news: it happened before this Momo opened
        before = -1
        while self._offset != before:
            before = self._offset
            self._read()
        self._quiet = False
        self._task = asyncio.create_task(self._watch())
        return True

    async def stop(self) -> None:
        if self.state not in ("starting", "online"):
            raise ServerError("เซิร์ฟนี้ไม่ได้เปิดอยู่")
        self.stop_since = time.monotonic()
        self._set("stopping")
        if not self._write("stop"):
            asyncio.create_task(self._stop_by_rcon())

    def not_busy(self) -> None:
        if self.busy:
            raise ServerError(f"กำลัง{self.busy}อยู่ รอให้เสร็จก่อนนะ")

    async def restart(self) -> None:
        self.not_busy()
        await self.stop()
        self._again = True

    def kill(self) -> None:
        if not self.running:
            raise ServerError("เซิร์ฟนี้ไม่ได้เปิดอยู่")
        self._again = False
        self.stop_since = self.stop_since or time.monotonic()
        self._set("stopping")
        try:
            self._proc.kill()
        except psutil.NoSuchProcess:
            pass

    async def command(self, text: str) -> None:
        if self.state != "online":
            raise ServerError("ต้องรอให้เซิร์ฟเปิดเสร็จก่อน")
        if text.split(maxsplit=1)[0].lower() == "stop":
            return await self.stop()
        self._show(["> " + text])
        if self._write(text):
            return
        try:
            reply = await rcon(self.record["rcon_port"], self.record["rcon_password"], text)
        except RconError as e:
            raise ServerError("ส่งคำสั่งไม่ถึงเซิร์ฟ") from e
        if reply:
            self._show(reply.splitlines())

    async def wait(self) -> None:
        if self._task:
            await asyncio.shield(self._task)

    def set_ram(self, low: int, high: int) -> None:
        if self.running:
            raise ServerError("ปิดเซิร์ฟก่อน แล้วค่อยเปลี่ยน RAM")
        self.record.update(ram_min_mb=low, ram_mb=high)
        write_json(self.folder / "momo.json", self.record)
        self.on_change()

    def forget(self) -> None:
        """Stop watching without touching the server."""
        if self._task:
            self._task.cancel()

    # --- inside

    def _reset_tail(self):
        self._offset, self._rest = 0, b""
        self._saw_stop = self._saw_break = False

    def _set(self, state: str, reason: str = "") -> None:
        self.state, self.reason = state, reason
        self.on_change()

    def _tell(self, kind: str, text: str) -> None:
        if not self._quiet:
            self.on_event(self.id, kind, text)

    def _show(self, lines: list[str]) -> None:
        self.lines.extend(lines)
        self.on_lines(self.id, lines)

    def _write(self, text: str) -> bool:
        if not self._popen:
            return False
        try:
            self._popen.stdin.write(text.encode() + b"\n")
            self._popen.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    async def _stop_by_rcon(self) -> None:
        while self.state == "stopping":
            try:
                await rcon(self.record["rcon_port"], self.record["rcon_password"], "stop")
                return
            except RconError:
                await asyncio.sleep(2)  # it may still be loading, before RCON is up

    def _alive(self) -> bool:
        return self._popen.poll() is None if self._popen else self._proc.is_running()

    def _read(self) -> None:
        try:
            with open(self.folder / "console.log", "rb") as f:
                f.seek(self._offset)
                data = f.read(1 << 20)
        except FileNotFoundError:
            return
        if not data:
            return
        self._offset += len(data)
        *whole, self._rest = (self._rest + data).split(b"\n")
        lines = [ANSI.sub("", b.decode("utf-8", "replace")).rstrip("\r") for b in whole]
        for line in lines:
            self._saw_break |= bool(BROKEN.match(line))
            if STOPPING.match(line):
                self._saw_stop = True
                if self.state in ("starting", "online"):
                    self.stop_since = time.monotonic()
                    self._set("stopping")
                    self._tell("stopped", f"{self.record['name']} ถูกสั่งปิดจากในเกม")
            elif DONE.match(line) and self.state == "starting":
                self._set("online")
                self._tell("online", f"{self.record['name']} เปิดแล้ว เข้าเล่นได้เลย")
            elif visit := VISIT.match(line):
                who, what = visit.groups()
                self._tell(what, f"{who} {'เข้ามาใน' if what == 'joined' else 'ออกจาก'} {self.record['name']}")
        if lines:
            self._show(lines)

    async def _stats(self) -> None:
        try:
            self.mem_mb = self._proc.memory_info().rss >> 20
        except psutil.Error:
            return
        if self.state == "online" and (found := await ping(self.record["port"])):
            self.players = found
        self.on_change()

    async def _watch(self) -> None:
        stats = asyncio.create_task(self._watch_stats())  # apart, so a slow ping never holds up the console
        try:
            await self._watch_console()
        finally:
            stats.cancel()
        self._ended(clean=(self.state == "stopping" or self._saw_stop) and not self._saw_break)

    async def _watch_stats(self) -> None:
        warned = False
        while True:
            await self._stats()
            if self.view()["overdue"] and not warned:
                warned = True
                self._tell("overdue", f"{self.record['name']} ปิดนานผิดปกติ ยังรอเซฟอยู่")
            await asyncio.sleep(STATS_EVERY)

    async def _watch_console(self) -> None:
        while True:
            alive = self._alive()  # asked before reading, so the last lines are never missed
            before = self._offset
            self._read()
            if not alive and self._offset == before:
                break
            if alive:
                await asyncio.sleep(TICK)

    def _ended(self, clean: bool) -> None:
        if self._popen:
            try:
                self._popen.stdin.close()
            except OSError:
                pass
        self._popen = self._proc = None
        (self.folder / "run.json").unlink(missing_ok=True)
        self.players, self.mem_mb, self.stop_since = {"online": 0, "max": 0}, 0, None
        if not clean:
            self._tell("crashed", f"{self.record['name']} ล่ม ลองดู console")
        again, self._again = self._again, False
        self._set("offline" if clean else "crashed", "" if clean else "เซิร์ฟหยุดเองกะทันหัน ดูบรรทัดท้ายๆ ใน console")
        if again and clean:
            try:
                self.start()
            except ServerError as e:
                self._set("crashed", str(e))
