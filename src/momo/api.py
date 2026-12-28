"""The web side: pages, JSON actions, and one live WebSocket."""

import asyncio
import contextlib
import os
import time
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator

from . import __version__, catalog, files, mods, pack
from .access import AccessMiddleware, is_loopback
from .auth import AVATARS, Auth, TooManyTries
from .installer import Spec
from .manager import Manager, disks, host_stats
from .net import DownloadError
from .server import ServerError

COOKIE = "momo_session"
WEB = Path(__file__).parent / "web"


class Password(BaseModel):
    password: str = Field(max_length=200)


def tidy_name(v: str) -> str:
    v = " ".join(v.split())
    if not v or not v.isprintable():
        raise ValueError("bad name")
    return v


Name = Annotated[str, Field(min_length=1, max_length=40), AfterValidator(tidy_name)]


class Setup(Password):
    name: Name = "เจ้าของบ้าน"


class Profile(BaseModel):
    name: Name
    avatar: Literal[AVATARS]


class NewPassword(BaseModel):
    old: str = Field(max_length=200)
    new: str = Field(max_length=200)


class Seen(BaseModel):
    upto: int


class Ram(BaseModel):
    ram_min_mb: int = Field(ge=512)
    ram_mb: int = Field(ge=1024)

    @model_validator(mode="after")
    def in_order(self):
        if self.ram_min_mb > self.ram_mb:
            raise ValueError("min above max")
        return self


class NewServer(Ram):
    name: Name
    kind: Literal[catalog.KINDS]
    version: str = Field(max_length=20)
    build: str | None = Field(None, max_length=20)
    port: int = Field(ge=1024, le=65535)
    eula: bool
    pack: str | None = Field(None, max_length=32)


class Command(BaseModel):
    command: str = Field(min_length=1, max_length=1000)

    @field_validator("command")
    @classmethod
    def one_line(cls, v: str) -> str:
        v = v.strip().removeprefix("/").strip()
        if not v or any(ord(c) < 32 for c in v):
            raise ValueError("one line only")
        return v


class FileAt(BaseModel):
    path: str = Field(max_length=400)
    stamp: str = Field(max_length=64)


class FileText(FileAt):
    text: str = Field(max_length=files.MAX_BYTES)
    force: bool = False


class Kill(BaseModel):
    confirm: str


class NewBackup(BaseModel):
    drop: str | None = Field(None, max_length=40)


class NewName(BaseModel):
    name: Name


class Hub:
    """Fans live messages out to open pages. A page that can't keep up is dropped and reconnects."""

    def __init__(self):
        self.pages: set[asyncio.Queue] = set()
        self.dirty = asyncio.Event()

    def send(self, message: dict) -> None:
        for q in list(self.pages):
            try:
                q.put_nowait(message)
            except asyncio.QueueFull:
                self.pages.discard(q)
                q.get_nowait()
                q.put_nowait(None)


def create_app(home: Path, client: httpx.AsyncClient | None = None) -> FastAPI:
    auth, hub = Auth(home / "auth.json"), Hub()
    cache: dict[str, tuple[float, list | dict]] = {}
    drives: dict = {"at": -1e9, "list": []}

    def snapshot() -> dict:
        servers = [{k: v for k, v in s.items() if k != "rcon_port"} for s in app.state.manager.view()]
        bell = app.state.manager.notices
        if time.monotonic() - drives["at"] > 30:
            drives.update(at=time.monotonic(), list=disks(home))
        return {"type": "state", "servers": servers, "host": host_stats() | {"disks": drives["list"]},
                "bell": {"unread": bell.unread, "latest": bell.latest}}

    async def beat():
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(hub.dirty.wait(), 2)
            hub.dirty.clear()
            if hub.pages:
                hub.send(snapshot())
            await asyncio.sleep(0.2)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        http = client or httpx.AsyncClient(
            follow_redirects=True, timeout=30, headers={"User-Agent": f"momo-server-panel/{__version__}"})
        app.state.manager = Manager(home, http, hub.dirty.set,
                                    lambda sid, lines: hub.send({"type": "log", "id": sid, "lines": lines}))
        app.state.manager.load()
        host_stats()
        task = asyncio.create_task(beat())
        try:
            yield
        finally:
            await app.state.manager.close()
            task.cancel()
            await http.aclose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(AccessMiddleware)

    def signed_in(request: Request) -> Manager:
        if not auth.valid(request.cookies.get(COOKIE)):
            raise HTTPException(401, "ต้องเข้าสู่ระบบก่อน")
        return request.app.state.manager

    def long_enough(password: str) -> None:
        if len(password) < 8:
            raise HTTPException(422, "รหัสต้องยาวอย่างน้อย 8 ตัว")

    def fits(ram_mb: int) -> None:
        if ram_mb > host_stats()["ram_mb"] - 1024:
            raise HTTPException(422, "RAM มากเกินไป ต้องเหลือให้เครื่องอย่างน้อย 1 GB")

    def remember(response: Response, token: str) -> dict:
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=7 * 24 * 3600)
        return {"ok": True}

    @app.exception_handler(ServerError)
    async def _server_error(_, e):
        return JSONResponse({"detail": str(e)}, 409)

    @app.exception_handler(pack.PackError)
    async def _pack_error(_, e):
        return JSONResponse({"detail": str(e)}, 422)

    @app.exception_handler(DownloadError)
    async def _download_error(_, e):
        return JSONResponse({"detail": str(e)}, 502)

    @app.middleware("http")
    async def headers(request, call_next):
        r = await call_next(request)
        r.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        r.headers["X-Content-Type-Options"] = "nosniff"
        r.headers["Cache-Control"] = "no-cache"
        return r

    @app.get("/api/session")
    def session(request: Request):
        return {"signed_in": auth.valid(request.cookies.get(COOKIE)), "needs_setup": not auth.is_set,
                "can_setup": is_loopback(request.client.host)}

    @app.post("/api/setup")
    def setup(body: Setup, request: Request, response: Response):
        if auth.is_set:
            raise HTTPException(409, "ตั้งรหัสไปแล้ว")
        if not is_loopback(request.client.host):
            raise HTTPException(403, "ตั้งรหัสครั้งแรกได้จากเครื่องที่เปิด Momo เท่านั้น")
        long_enough(body.password)
        auth.set_password(body.password)
        auth.set_profile(body.name, AVATARS[0])
        return remember(response, auth.open_session(request.client.host))

    @app.post("/api/login")
    def login(body: Password, request: Request, response: Response):
        try:
            token = auth.login(body.password, request.client.host)
        except TooManyTries:
            raise HTTPException(429, "ลองผิดหลายครั้งเกินไป รอ 1 นาทีแล้วลองใหม่") from None
        if not token:
            raise HTTPException(401, "รหัสไม่ถูก ลองอีกทีนะ")
        return remember(response, token)

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        auth.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/account")
    def account(_: Manager = Depends(signed_in)):
        return auth.profile()

    @app.put("/api/account")
    def edit_account(body: Profile, _: Manager = Depends(signed_in)):
        auth.set_profile(body.name, body.avatar)
        return auth.profile()

    @app.post("/api/account/password")
    def change_password(body: NewPassword, request: Request, response: Response, _: Manager = Depends(signed_in)):
        long_enough(body.new)
        try:
            good = auth.check(body.old, request.client.host)
        except TooManyTries:
            raise HTTPException(429, "ลองผิดหลายครั้งเกินไป รอ 1 นาทีแล้วลองใหม่") from None
        if not good:
            raise HTTPException(422, "รหัสเดิมไม่ถูก")
        auth.set_password(body.new)  # signs every device out, then this one back in
        return remember(response, auth.open_session(request.client.host))

    @app.post("/api/account/logout-others")
    def logout_others(request: Request, _: Manager = Depends(signed_in)):
        auth.logout_others(request.cookies[COOKIE])
        return auth.profile()

    @app.post("/api/quit")
    async def quit_momo(request: Request, _: Manager = Depends(signed_in)):
        # Only here: from another PC nobody could open it again.
        if not is_loopback(request.client.host) or not getattr(app.state, "quit", None):
            raise HTTPException(403, "ปิด Momo ได้จากเครื่องที่รัน Momo เท่านั้น")
        app.state.quit()
        return {"ok": True}

    @app.get("/api/notices")
    async def notices(m: Manager = Depends(signed_in)):
        return m.notices.view()

    @app.post("/api/notices/seen")
    async def seen(body: Seen, m: Manager = Depends(signed_in)):
        m.notices.mark_seen(body.upto)
        return {"ok": True}

    @app.delete("/api/notices")
    async def clear_notices(m: Manager = Depends(signed_in)):
        m.notices.clear()
        return {"ok": True}

    @app.get("/api/versions")
    async def versions(kind: Literal[catalog.KINDS], m: Manager = Depends(signed_in)):
        if kind not in cache or time.monotonic() - cache[kind][0] > 600:
            cache[kind] = (time.monotonic(), await catalog.versions(m.client, kind))
        return cache[kind][1]

    @app.get("/api/builds")
    async def builds(kind: Literal[catalog.KINDS], version: str, m: Manager = Depends(signed_in)):
        if version not in await versions(kind, m):
            raise HTTPException(422, f"ไม่มีเวอร์ชัน {version} ให้เลือก")
        key = f"{kind} {version}"
        if key not in cache or time.monotonic() - cache[key][0] > 600:
            cache[key] = (time.monotonic(), await catalog.builds(m.client, kind, version))
        return cache[key][1]

    @app.post("/api/packs")
    async def add_pack(request: Request, m: Manager = Depends(signed_in)):
        length = request.headers.get("content-length", "")
        if not length.isascii() or not length.isdigit():
            raise HTTPException(411, "ไม่รู้ขนาดไฟล์ ลองใหม่อีกครั้ง")
        pid, found = await m.add_pack(request.stream(), int(length))
        return {"id": pid} | pack.view(found)

    @app.delete("/api/packs/{pid}")
    async def drop_pack(pid: str, m: Manager = Depends(signed_in)):
        m.drop_pack(pid)
        return {"ok": True}

    @app.post("/api/servers")
    async def create(body: NewServer, m: Manager = Depends(signed_in)):
        if not body.eula:
            raise HTTPException(422, "ต้องยอมรับ Minecraft EULA ก่อน")
        fits(body.ram_mb)
        if body.pack and mods.FOLDERS.get(body.kind) != "mods":
            raise HTTPException(422, "Server Pack ใช้ได้กับ NeoForge, Forge หรือ Fabric")
        spec = Spec(body.name, body.kind, body.version, body.ram_min_mb, body.ram_mb, body.port, body.build)
        return {"id": m.create(spec, body.pack)}

    @app.put("/api/servers/{sid}/ram")
    async def set_ram(sid: str, body: Ram, m: Manager = Depends(signed_in)):
        fits(body.ram_mb)
        m.get(sid).set_ram(body.ram_min_mb, body.ram_mb)
        return {"ok": True}

    @app.put("/api/servers/{sid}/name")
    async def rename(sid: str, body: NewName, m: Manager = Depends(signed_in)):
        m.rename(sid, body.name)
        return {"ok": True}

    @app.post("/api/servers/{sid}/remove")
    async def remove(sid: str, body: Kill, m: Manager = Depends(signed_in)):
        m.remove(sid, body.confirm)
        return {"ok": True}

    @app.get("/api/servers/{sid}/backups")
    def backups(sid: str, m: Manager = Depends(signed_in)):
        return m.backups(sid)

    @app.post("/api/servers/{sid}/backups")
    async def back_up(sid: str, body: NewBackup, m: Manager = Depends(signed_in)):
        m.back_up(sid, body.drop)
        return {"ok": True}

    @app.post("/api/servers/{sid}/backups/{bid}/restore")
    async def put_back(sid: str, bid: str, m: Manager = Depends(signed_in)):
        m.put_back(sid, bid)
        return {"ok": True}

    @app.delete("/api/servers/{sid}/backups/{bid}")
    async def drop_backup(sid: str, bid: str, m: Manager = Depends(signed_in)):
        m.drop_backup(sid, bid)
        return {"ok": True}

    @app.get("/api/removed")
    def removed(m: Manager = Depends(signed_in)):
        return m.removed()

    @app.post("/api/removed/{sid}/restore")
    async def restore(sid: str, m: Manager = Depends(signed_in)):
        m.restore(sid)
        return {"ok": True}

    @app.post("/api/removed/{sid}/purge")
    def purge(sid: str, body: Kill, m: Manager = Depends(signed_in)):
        m.purge(sid, body.confirm)
        return {"ok": True}

    @app.delete("/api/servers/{sid}")
    async def dismiss(sid: str, m: Manager = Depends(signed_in)):
        m.dismiss(sid)
        return {"ok": True}

    @app.get("/api/servers/{sid}/log")
    async def read_log(sid: str, m: Manager = Depends(signed_in)):
        return m.get(sid).tail()

    @app.post("/api/servers/{sid}/start")
    async def start(sid: str, m: Manager = Depends(signed_in)):
        m.start(sid)
        return {"ok": True}

    @app.post("/api/servers/{sid}/stop")
    async def stop(sid: str, m: Manager = Depends(signed_in)):
        await m.get(sid).stop()
        return {"ok": True}

    @app.post("/api/servers/{sid}/restart")
    async def restart(sid: str, m: Manager = Depends(signed_in)):
        await m.get(sid).restart()
        return {"ok": True}

    @app.post("/api/servers/{sid}/kill")
    async def kill(sid: str, body: Kill, m: Manager = Depends(signed_in)):
        s = m.get(sid)
        if body.confirm != s.record["name"]:
            raise HTTPException(422, "ชื่อเซิร์ฟไม่ตรง")
        s.kill()
        return {"ok": True}

    @app.post("/api/servers/{sid}/command")
    async def command(sid: str, body: Command, m: Manager = Depends(signed_in)):
        await m.get(sid).command(body.command)
        return {"ok": True}

    @app.get("/api/servers/{sid}/mods")
    async def list_mods(sid: str, m: Manager = Depends(signed_in)):
        return mods.listing(m.get(sid))

    @app.put("/api/servers/{sid}/mods/{name}")
    async def add_mod(sid: str, name: str, request: Request, m: Manager = Depends(signed_in)):
        await mods.add(m.get(sid), name, request.stream())
        return mods.listing(m.get(sid))

    @app.post("/api/servers/{sid}/mods/{name}/toggle")
    async def toggle_mod(sid: str, name: str, m: Manager = Depends(signed_in)):
        mods.toggle(m.get(sid), name)
        return mods.listing(m.get(sid))

    @app.delete("/api/servers/{sid}/mods/{name}")
    async def remove_mod(sid: str, name: str, m: Manager = Depends(signed_in)):
        mods.remove(m.get(sid), name)
        return mods.listing(m.get(sid))

    @app.get("/api/servers/{sid}/files")
    def browse_files(sid: str, folder: str = "", m: Manager = Depends(signed_in)):
        return files.browse(m.get(sid), folder)

    @app.get("/api/servers/{sid}/files/search")
    def search_files(sid: str, words: str, m: Manager = Depends(signed_in)):
        return files.search(m.get(sid), words)

    @app.get("/api/servers/{sid}/file")
    async def read_file(sid: str, path: str, m: Manager = Depends(signed_in)):
        return files.read(m.get(sid), path)

    @app.put("/api/servers/{sid}/file")
    async def save_file(sid: str, body: FileText, m: Manager = Depends(signed_in)):
        m.get(sid).not_busy()
        return files.save(m.get(sid), body.path, body.text, body.stamp, body.force)

    @app.post("/api/servers/{sid}/file/undo")
    async def undo_file(sid: str, body: FileAt, m: Manager = Depends(signed_in)):
        m.get(sid).not_busy()
        return files.undo(m.get(sid), body.path, body.stamp)

    @app.post("/api/servers/{sid}/folder")
    async def open_folder(sid: str, request: Request, m: Manager = Depends(signed_in)):
        if not is_loopback(request.client.host):
            raise HTTPException(403, "เปิดโฟลเดอร์ได้จากเครื่องที่รัน Momo เท่านั้น")
        os.startfile(m.get(sid).folder / "files")
        return {"ok": True}

    @app.websocket("/api/ws")
    async def live(ws: WebSocket):
        token = ws.cookies.get(COOKIE)
        if not auth.valid(token):
            return await ws.close(4401)
        await ws.accept()
        q: asyncio.Queue = asyncio.Queue(500)
        q.put_nowait(snapshot())
        hub.pages.add(q)

        async def push():
            while (message := await q.get()) is not None and auth.valid(token):
                await ws.send_json(message)
            await ws.close(4000 if message is None else 4401)

        async def listen():  # pages never talk here; this only notices them leaving
            while True:
                await ws.receive_text()

        jobs = [asyncio.create_task(push()), asyncio.create_task(listen())]
        try:
            await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        finally:
            hub.pages.discard(q)
            for j in jobs:
                j.cancel()
            await asyncio.wait(jobs)  # unlike gather, passes our own cancelling on as it came
            for j in jobs:
                e = None if j.cancelled() else j.exception()
                if e and not isinstance(e, (WebSocketDisconnect, RuntimeError)):
                    raise e

    app.mount("/", StaticFiles(directory=WEB, html=True))
    return app
