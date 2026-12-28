"""All the servers together, plus the ones still being installed."""

import asyncio
import contextlib
import logging
import msvcrt
import os
import secrets
import shutil
import threading
import time
from dataclasses import replace
from pathlib import Path

import httpx
import psutil

from . import backup, java, tree
from .config import read_json, write_json
from .installer import Spec, install
from .net import DownloadError
from .notices import Notices
from .pack import SAFE_FLAG, Found, PackError, SPARE, inspect
from .rcon import RconError, rcon
from .server import Server, ServerError

log = logging.getLogger(__name__)
STOP_WAIT = 120
FLUSH_WAIT = 180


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
        self.notices = Notices(home / "notices.json", on_change)
        self.home, self.client = home, client
        self.on_change, self.on_lines = on_change, on_lines
        self.servers: dict[str, Server] = {}
        self.installs: dict[str, dict] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._closing = False
        self.jobs: dict[str, dict] = {}  # copying or putting back a world, by server
        self.trouble: dict[str, str] = {}  # why the last of those failed
        self.uploads: dict[str, tree.Upload] = {}  # files on their way into a server
        self.packs: dict[str, Path] = {}  # uploaded, waiting to become a server

    def argv(self, r: dict) -> list[str]:
        exe = java.find(r["java"], self.home / "java")
        if not exe:
            raise ServerError(f"ไม่เจอ Java {r['java']} ในโฟลเดอร์ของ Momo")
        low = [f"-Xms{r['ram_min_mb']}M"] if r.get("ram_min_mb") else []
        return [str(exe), *low, f"-Xmx{r['ram_mb']}M", SAFE_FLAG,  # CVE-2026-114938: a Java kept from before the fix stays safe
                "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8",
                *r.get("launch", ["-jar", "server.jar", "nogui"])]

    def load(self) -> None:
        shutil.rmtree(self.home / "staging", ignore_errors=True)  # installs cut off last time
        shutil.rmtree(self.home / "uploads", ignore_errors=True)
        for path in sorted((self.home / "servers").glob("*/momo.json")):
            try:
                s = self._add(read_json(path))
                shutil.rmtree(s.folder / "incoming", ignore_errors=True)
                adopted = s.adopt()
                if not adopted:
                    backup.mend(s)
                    backup.tidy(s)
                if (s.folder / "save-off").exists():  # Momo went down in the middle of a backup
                    if adopted:
                        self._tasks[f"save-on {s.id}"] = asyncio.create_task(self._save_on(s))
                    else:
                        (s.folder / "save-off").unlink()
            except (ValueError, KeyError, TypeError, OSError):
                log.exception("skipped unreadable server %s", path)

    def _add(self, record: dict) -> Server:
        s = Server(record, self.home / "servers" / record["id"], self.argv, self.on_change, self.on_lines,
                   lambda sid, kind, text: self.notices.add(kind, text, sid))
        self.servers[s.id] = s
        return s

    def view(self) -> list[dict]:
        done = sorted(self.servers.values(), key=lambda s: s.record["created"])
        return [s.view() | {"job": self.jobs.get(s.id), "trouble": self.trouble.get(s.id, "")} for s in done] + list(self.installs.values())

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

    async def add_pack(self, chunks, length: int) -> tuple[str, Found]:
        folder, pid = self.home / "uploads", secrets.token_hex(8)
        folder.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(folder).free < length + SPARE:
            raise PackError("พื้นที่ในเครื่องไม่พอเก็บ zip นี้")
        path, size = folder / f"{pid}.zip", 0
        try:
            with open(path, "xb") as f:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > length:
                        raise PackError("ไฟล์ที่ส่งมาไม่ครบ ลองใหม่อีกครั้ง")
                    f.write(chunk)
            if size != length:
                raise PackError("ไฟล์ที่ส่งมาไม่ครบ ลองใหม่อีกครั้ง")
            found = await asyncio.to_thread(inspect, path)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        for old in list(self.packs):
            self.drop_pack(old)
        self.packs[pid] = path
        return pid, found

    def drop_pack(self, pid: str) -> None:
        if path := self.packs.pop(pid, None):
            path.unlink(missing_ok=True)

    def create(self, spec: Spec, pid: str | None = None) -> str:
        if pid:
            if pid not in self.packs:
                raise ServerError("ไม่เจอไฟล์ pack แล้ว ลากมาใส่ใหม่อีกครั้งนะ")
            spec = replace(spec, pack=self.packs.pop(pid))
        sid = secrets.token_hex(4)
        used = {s.record["rcon_port"] for s in self.servers.values()}
        used |= {s.record["port"] for s in self.servers.values()} | {spec.port}
        used |= {i["rcon_port"] for i in self.installs.values()} | {r["rcon_port"] for r in self._kept().values()}
        rcon_port = next(p for p in range(25575, 65535) if p not in used)
        self.installs[sid] = {
            "id": sid, "name": spec.name, "kind": spec.kind, "version": spec.version, "build": spec.build, "java": None,
            "ram_min_mb": spec.ram_min_mb, "ram_mb": spec.ram_mb, "port": spec.port, "rcon_port": rcon_port, "state": "installing",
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
            self.notices.add("ready", f"สร้าง {spec.name} เสร็จแล้ว", sid)
        except (DownloadError, PackError, OSError) as e:
            log.warning("install failed: %r", e)
            reason = str(e) if isinstance(e, (DownloadError, PackError)) else "เขียนไฟล์ไม่ได้ เช็กพื้นที่ว่างในเครื่อง"
            info.update(state="failed", reason=reason)
        except Exception:
            log.exception("install failed")
            info.update(state="failed", reason="สร้างเซิร์ฟไม่สำเร็จ ดูรายละเอียดใน momo.log")
        finally:
            if info["state"] == "failed":
                self.notices.add("failed", f"สร้าง {spec.name} ไม่สำเร็จ", sid)
            if spec.pack:
                spec.pack.unlink(missing_ok=True)
            self._tasks.pop(sid, None)
            self.on_change()

    def dismiss(self, sid: str) -> None:
        if self.installs.get(sid, {}).get("state") != "failed":
            raise ServerError("เอาออกได้เฉพาะอันที่สร้างไม่สำเร็จ")
        del self.installs[sid]
        self.on_change()

    # --- looking after houses

    def rename(self, sid: str, name: str) -> None:
        s = self.get(sid)
        s.record["name"] = name
        write_json(s.folder / "momo.json", s.record)
        self.on_change()

    def _kept(self) -> dict[str, dict]:
        """Removed servers. They stay whole in their own folder until someone purges them."""
        found = {}
        for path in (self.home / "removed").glob("*/momo.json"):
            try:
                r = read_json(path)
                if r["id"] == path.parent.name and r["name"] and r["rcon_port"] and r["created"] is not None:
                    found[r["id"]] = r
            except (ValueError, KeyError, TypeError, OSError):
                log.exception("skipped unreadable removed server %s", path)
        return found

    def removed(self) -> list[dict]:
        rows = []
        for sid, r in self._kept().items():
            size = 0
            for folder, _, names in os.walk(self.home / "removed" / sid):
                for name in names:
                    with contextlib.suppress(OSError):
                        size += os.path.getsize(os.path.join(folder, name))
            rows.append({k: r.get(k) for k in ("id", "name", "kind", "version", "removed")} | {"size": size})
        return sorted(rows, key=lambda r: -(r["removed"] or 0))

    def _move(self, sid: str, here: str, there: str) -> None:
        target = self.home / there / sid
        if target.exists():
            raise ServerError("มีเซิร์ฟนี้อยู่ในที่เก็บแล้ว")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            (self.home / here / sid).rename(target)
        except OSError as e:
            raise ServerError("มีไฟล์ของเซิร์ฟนี้เปิดค้างอยู่ ปิดโปรแกรมที่ใช้ไฟล์นั้นก่อนแล้วลองใหม่") from e

    def remove(self, sid: str, confirm: str) -> None:
        s = self.get(sid)
        if s.running:
            raise ServerError("ปิดเซิร์ฟก่อน แล้วค่อยลบ")
        s.not_busy()
        if confirm != s.record["name"]:
            raise ServerError("ชื่อเซิร์ฟไม่ตรง")
        self._move(sid, "servers", "removed")
        del self.servers[sid]
        self.on_change()
        write_json(self.home / "removed" / sid / "momo.json", s.record | {"removed": time.time()})

    def _find_kept(self, sid: str) -> dict:
        if sid not in (kept := self._kept()):
            raise ServerError("ไม่เจอเซิร์ฟนี้ในที่เก็บ")
        return kept[sid]

    def restore(self, sid: str) -> None:
        record = self._find_kept(sid)
        self._move(sid, "removed", "servers")
        record.pop("removed", None)
        write_json(self.home / "servers" / sid / "momo.json", record)
        self._add(record)
        self.on_change()

    def purge(self, sid: str, confirm: str) -> None:
        """Gone for good. Moved to staging first, so whatever can't be deleted now goes at the next start."""
        if confirm != self._find_kept(sid)["name"]:
            raise ServerError("ชื่อเซิร์ฟไม่ตรง")
        self._move(sid, "removed", "staging")
        shutil.rmtree(self.home / "staging" / sid, ignore_errors=True)
        shutil.rmtree(self.home / "backups" / sid, ignore_errors=True)

    # --- files on their way in

    async def begin_upload(self, sid: str, listed: list[tuple[str, int]], clash: str) -> dict:
        """The server is busy, and so can't start on half a world, until the batch is done or has gone quiet."""
        s = self.get(sid)
        tree.ready(s)
        s.busy = "เตรียมรับไฟล์"
        try:
            wanted, there = await asyncio.to_thread(tree.plan, s, listed, clash)
        finally:
            s.busy = ""
        if there and clash == "ask":
            return {"clash": len(there), "some": there[:3]}
        if not wanted:
            return {"id": None, "paths": []}
        try:
            up = tree.Upload(s, wanted)
        except OSError as e:
            raise ServerError("เขียนไฟล์ไม่ได้ เช็กพื้นที่ว่างในเครื่อง") from e
        paths = list(wanted)

        async def work(progress):
            try:
                while not up.closed and not up.idle:
                    progress(up.got / up.total)
                    await asyncio.sleep(0.3)
            finally:
                left = len(up.wanted)
                await asyncio.to_thread(up.close)
                self.uploads.pop(up.id, None)
            return f"อัปโหลดเข้า {s.record['name']} แล้ว {up.done} ไฟล์" + (f" อีก {left} ไฟล์ไม่ได้ใส่" if left else "")
        self._job(s, "รับไฟล์", work)
        self.uploads[up.id] = up
        return {"id": up.id, "paths": paths}

    def upload(self, sid: str, uid: str) -> tree.Upload:
        up = self.uploads.get(uid)
        if not up or up.s.id != sid:
            raise ServerError("การอัปโหลดนี้จบไปแล้ว ลองใหม่อีกครั้ง")
        return up

    async def end_upload(self, sid: str, uid: str) -> None:
        self.upload(sid, uid).closed = True
        if job := self._tasks.get(f"job {sid}"):
            await asyncio.wait([job], timeout=10)  # so the page can look at the files right away

    # --- copies of the world

    def backups(self, sid: str) -> list[dict]:
        self.get(sid)
        return backup.listing(self.home / "backups" / sid)

    def drop_backup(self, sid: str, bid: str) -> None:
        s = self.get(sid)
        s.not_busy()
        try:
            backup.find(self.home / "backups" / sid, bid).unlink()
        except OSError as e:
            raise ServerError("ลบไม่ได้ มีโปรแกรมอื่นใช้ไฟล์นี้อยู่") from e

    def back_up(self, sid: str, drop: str | None = None) -> None:
        """Starts a copy. `drop` names an old one to delete, only once the new one is safe."""
        s = self.get(sid)
        if s.state not in ("online", "offline", "crashed"):
            raise ServerError("รอให้เซิร์ฟเปิดหรือปิดเสร็จก่อน แล้วค่อย backup")

        async def work(progress):
            await self._copy_world(s, "", progress)
            if drop:
                with contextlib.suppress(ServerError, OSError):
                    backup.find(self.home / "backups" / sid, drop).unlink()
            return f"backup {s.record['name']} เสร็จแล้ว"
        self._job(s, " backup ", work)

    def put_back(self, sid: str, bid: str) -> None:
        s = self.get(sid)
        if s.running:
            raise ServerError("ปิดเซิร์ฟก่อน แล้วค่อยกู้คืนแมพ")
        path = backup.find(self.home / "backups" / sid, bid)

        async def work(progress):
            if backup.worlds(s):
                await self._copy_world(s, "before", lambda p: progress(p / 2))
            await self._threaded(backup.unpack, s, path, progress=lambda p: progress(0.5 + p / 2))
            backup.swap_in(s)
            return f"กู้คืนแมพ {s.record['name']} แล้ว"
        self._job(s, "กู้คืนแมพ", work)

    def _job(self, s: Server, what: str, work) -> None:
        s.not_busy()
        s.busy = what
        self.jobs[s.id] = {"what": what.strip(), "progress": 0.0}
        self.trouble.pop(s.id, None)

        def progress(p: float) -> None:
            job = self.jobs.get(s.id)
            if job and p - job["progress"] >= 0.01:
                job["progress"] = round(p, 3)
                self.on_change()

        async def go():
            try:
                self.notices.add("ready", await work(progress), s.id)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if not isinstance(e, ServerError):
                    log.exception("%s failed", what)
                self.trouble[s.id] = str(e) if isinstance(e, ServerError) else f"{what.strip()} ไม่สำเร็จ ดูรายละเอียดใน momo.log"
                self.notices.add("failed", f"{what.strip()} {s.record['name']} ไม่สำเร็จ", s.id)
            finally:
                await self._mend(s)
                s.busy = ""
                self.jobs.pop(s.id, None)
                self._tasks.pop(f"job {s.id}", None)
                self.on_change()
        self._tasks[f"job {s.id}"] = asyncio.create_task(go())
        self.on_change()

    async def _mend(self, s: Server) -> None:
        """The server stays busy, and so can't start on a missing world, until this is done."""
        while True:
            try:
                backup.mend(s)
                break
            except OSError:
                log.warning("the old world of %s can't go back yet", s.id, exc_info=True)
                self.trouble[s.id] = "มีโปรแกรมอื่นเปิดไฟล์แมพอยู่ ปิดก่อนนะ แล้ว Momo จะเอาแมพเดิมกลับที่ให้เอง"
                self.on_change()
                if self._closing:
                    return  # done when Momo opens next time
                await asyncio.sleep(1)
        await asyncio.to_thread(backup.tidy, s)

    async def _threaded(self, work, *args, progress, still=lambda: True) -> object:
        """Runs file work in a thread, and has really stopped it before returning."""
        loop, stop = asyncio.get_running_loop(), threading.Event()
        task = asyncio.create_task(asyncio.to_thread(work, *args, stop, lambda p: loop.call_soon_threadsafe(progress, p)))
        try:
            while not (await asyncio.wait([task], timeout=0.3))[0]:
                if not still():
                    stop.set()
            return task.result()
        except asyncio.CancelledError:
            stop.set()
            with contextlib.suppress(Exception):
                await task
            raise

    async def _copy_world(self, s: Server, label: str, progress) -> str:
        home, hot, proc = self.home / "backups" / s.id, s.state == "online", s._proc
        ask = lambda text, wait: rcon(s.record["rcon_port"], s.record["rcon_password"], text, wait)

        def same() -> bool:
            return s._proc is proc and (s.state == "online") is hot
        try:
            if hot:
                (s.folder / "save-off").touch()
                await ask("save-off", 30)
                if "Saved the game" not in await ask("save-all flush", FLUSH_WAIT):
                    raise ServerError("เซิร์ฟเซฟแมพไม่สำเร็จ เลยยังไม่ได้ backup")
            bid = await self._threaded(backup.make, s, home, label, progress=progress, still=same)
            if not same():
                backup.find(home, bid).unlink()
                raise backup.Stopped
            return bid
        except RconError as e:
            raise ServerError("เซิร์ฟไม่ตอบตอนสั่งเซฟ เลยยังไม่ได้ backup") from e
        except backup.Stopped as e:
            raise ServerError("เซิร์ฟถูกปิดระหว่าง backup เลยไม่เก็บอันนี้ไว้ ลองใหม่อีกครั้ง") from e
        finally:
            if hot:
                await asyncio.shield(self._save_on(s))

    async def _save_on(self, s: Server) -> None:
        """Saving must never stay off, so this keeps asking for as long as that server runs."""
        warned = False
        for tries in range(10**6):
            if self._closing and tries >= 3:
                return  # it is about to be told to stop, which saves; the mark stays in case it won't
            if s.running and s.state != "stopping":
                try:
                    await rcon(s.record["rcon_port"], s.record["rcon_password"], "save-on", 10)
                except RconError:
                    if tries >= 3 and not warned:
                        warned = True
                        self.notices.add("failed", f"{s.record['name']} ยังไม่เปิดเซฟอัตโนมัติคืน พิมพ์ save-on ใน console", s.id)
                    await asyncio.sleep(2)
                    continue
            break  # a server that stops saves everything and starts next time with saving on
        (s.folder / "save-off").unlink(missing_ok=True)

    async def close(self) -> None:
        """Ask every server to save and stop. One that won't is left running, never killed."""
        self._closing = True
        installs = list(self._tasks.values())
        for t in installs:
            t.cancel()
        await asyncio.gather(*installs, return_exceptions=True)
        live = [s for s in self.servers.values() if s.running]
        for s in live:
            s._again = False
            if s.state != "stopping":
                await s.stop()
        if live:
            await asyncio.wait([asyncio.create_task(s.wait()) for s in live], timeout=STOP_WAIT)
        for s in live:
            s.forget()


def disks(home: Path) -> list[dict]:
    """Every fixed drive, marking the one Momo's worlds are on."""
    ours, found = home.resolve().drive.upper(), []
    for part in psutil.disk_partitions():
        if "fixed" not in part.opts:
            continue
        try:
            use = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        name = part.mountpoint.rstrip("\\").upper()
        found.append({"name": name, "total": use.total, "free": use.free, "ours": name == ours})
    return found


def host_stats() -> dict:
    mem = psutil.virtual_memory()
    return {"cpu": round(psutil.cpu_percent(None)), "ram": round(mem.percent), "ram_mb": mem.total >> 20}
