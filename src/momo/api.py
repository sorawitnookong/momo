"""The web side: pages, JSON actions, and one live WebSocket."""

import asyncio
import contextlib
import time
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from . import __version__, catalog
from .access import AccessMiddleware, is_loopback
from .auth import Auth, TooManyTries
from .installer import Spec
from .manager import Manager, host_stats
from .net import DownloadError
from .server import ServerError

COOKIE = "momo_session"
WEB = Path(__file__).parent / "web"


class Password(BaseModel):
    password: str = Field(max_length=200)


class NewServer(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    version: str = Field(max_length=20)
    ram_mb: int = Field(ge=1024)
    port: int = Field(ge=1024, le=65535)
    eula: bool

    @field_validator("name")
    @classmethod
    def tidy(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v or not v.isprintable():
            raise ValueError("bad name")
        return v


class Command(BaseModel):
    command: str = Field(min_length=1, max_length=1000)

    @field_validator("command")
    @classmethod
    def one_line(cls, v: str) -> str:
        v = v.strip().removeprefix("/").strip()
        if not v or any(ord(c) < 32 for c in v):
            raise ValueError("one line only")
        return v


class Kill(BaseModel):
    confirm: str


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
    cache: dict = {"at": -1e9, "list": []}

    def snapshot() -> dict:
        servers = [{k: v for k, v in s.items() if k != "rcon_port"} for s in app.state.manager.view()]
        return {"type": "state", "servers": servers, "host": host_stats()}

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

    def remember(response: Response, token: str) -> dict:
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=7 * 24 * 3600)
        return {"ok": True}

    @app.exception_handler(ServerError)
    async def _server_error(_, e):
        return JSONResponse({"detail": str(e)}, 409)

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
    def setup(body: Password, request: Request, response: Response):
        if auth.is_set:
            raise HTTPException(409, "ตั้งรหัสไปแล้ว")
        if not is_loopback(request.client.host):
            raise HTTPException(403, "ตั้งรหัสครั้งแรกได้จากเครื่องที่เปิด Momo เท่านั้น")
        if len(body.password) < 8:
            raise HTTPException(422, "รหัสต้องยาวอย่างน้อย 8 ตัว")
        auth.set_password(body.password)
        return remember(response, auth.open_session())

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

    @app.get("/api/versions")
    async def versions(m: Manager = Depends(signed_in)):
        if time.monotonic() - cache["at"] > 600:
            cache.update(list=await catalog.versions(m.client), at=time.monotonic())
        return cache["list"]

    @app.post("/api/servers")
    async def create(body: NewServer, m: Manager = Depends(signed_in)):
        if not body.eula:
            raise HTTPException(422, "ต้องยอมรับ Minecraft EULA ก่อน")
        if body.ram_mb > host_stats()["ram_mb"] - 1024:
            raise HTTPException(422, "RAM มากเกินไป ต้องเหลือให้เครื่องอย่างน้อย 1 GB")
        return {"id": m.create(Spec(body.name, body.version, body.ram_mb, body.port))}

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
            for r in await asyncio.gather(*jobs, return_exceptions=True):
                if isinstance(r, Exception) and not isinstance(r, (WebSocketDisconnect, RuntimeError)):
                    raise r

    app.mount("/", StaticFiles(directory=WEB, html=True))
    return app
