"""The web side: pages, JSON actions, and one live WebSocket."""

import asyncio
import contextlib
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator

from . import __version__, catalog, files, mods, pack, tree
from .access import AccessMiddleware, is_loopback, is_radmin
from .auth import AVATARS, Auth, TooManyTries, matches
from .installer import Spec
from .manager import Manager, disks, host_stats
from .net import DownloadError
from .server import ServerError
from .users import ROLES, UserError, Users

COOKIE = "momo_session"
ADMIN_ONLY = "อันนี้ทำได้เฉพาะแอดมิน"
FRIEND_BACKUPS = 5
FRIEND_SEES = ("id", "name", "kind", "version", "build", "java", "ram_mb", "ram_min_mb", "port", "state",
               "players", "mem_mb", "overdue", "job", "trouble", "step", "progress")
WEB = Path(__file__).parent / "web"


class Password(BaseModel):
    password: str = Field(max_length=200)


class Login(Password):
    name: str = Field("", max_length=40)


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


class Where(BaseModel):
    path: str = Field(min_length=1, max_length=400)


class NewFile(Where):
    folder: bool = False


class Move(Where):
    to: str = Field(min_length=1, max_length=400)


class NewUpload(BaseModel):
    files: list[tuple[Annotated[str, Field(max_length=400)], Annotated[int, Field(ge=0)]]]
    clash: Literal["ask", "replace", "skip"] = "ask"


class Kill(BaseModel):
    confirm: str


class NewBackup(BaseModel):
    drop: str | None = Field(None, max_length=40)


class NewName(BaseModel):
    name: Name


class NewUser(Password):
    name: Name
    ip: str = Field("", max_length=40)
    role: Literal[ROLES] = "user"


class Role(BaseModel):
    role: Literal[ROLES]


class Switch(BaseModel):
    on: bool


@dataclass
class Guest:
    """Someone signed in. `name` is None for the admin."""
    m: Manager
    name: str | None
    role: str

    def tell(self, did: str, sid: str) -> None:
        """The admin hears about whatever a friend does."""
        if self.name is not None:
            self.m.notices.add("friend", f"{self.name} {did}", sid)

    def note(self, sid: str, did: str) -> None:
        self.tell(did + self.m.get(sid).record["name"], sid)


def for_friends(message: dict, role: str = "user") -> dict | None:
    """What a friend's page is told: no drives, no bell, and the console only for helpers."""
    if message["type"] != "state":
        return message if role == "helper" else None
    host = {k: message["host"][k] for k in ("cpu", "ram", "ram_mb")}
    sees = FRIEND_SEES + (("reason",) if role == "helper" else ())
    servers = [{k: s[k] for k in sees if k in s} for s in message["servers"]]
    return {"type": "state", "role": role, "servers": servers, "host": host | {"disks": []}, "bell": {"unread": 0, "latest": 0}}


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
    users = Users(home / "users.json", auth.tries)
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
    app.add_middleware(AccessMiddleware, also=users.may_reach)

    def who(token: str | None, ip: str) -> tuple[str, str | None] | None:
        """("admin", None), ("user" or "helper", name) or None. Never the admin over Radmin, whatever they know."""
        if auth.valid(token) and not is_radmin(ip):
            return "admin", None
        friend = users.who(token, ip)
        return (friend["role"], friend["name"]) if friend else None

    def anyone(request: Request) -> Guest:
        found = who(request.cookies.get(COOKIE), request.client.host)
        if not found:
            raise HTTPException(401, "ต้องเข้าสู่ระบบก่อน")
        return Guest(request.app.state.manager, found[1], found[0])

    def helper(request: Request) -> Guest:
        g = anyone(request)
        if g.role not in ("admin", "helper"):
            raise HTTPException(403, ADMIN_ONLY)
        return g

    def helping(request: Request) -> Manager:
        return helper(request).m

    def signed_in(request: Request) -> Manager:
        """The admin. Every route asks for this unless it is meant for friends as well."""
        g = anyone(request)
        if g.name is not None:
            raise HTTPException(403, ADMIN_ONLY)
        return g.m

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

    @app.exception_handler(UserError)
    async def _user_error(_, e):
        return JSONResponse({"detail": str(e)}, 422)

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
        found = who(request.cookies.get(COOKIE), request.client.host)
        role, name = found or (None, None)
        return {"signed_in": bool(found), "role": role, "name": name, "named": bool(users.people),
                "away": is_radmin(request.client.host), "needs_setup": not auth.is_set,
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
    def login(body: Login, request: Request, response: Response):
        try:
            ip, name = request.client.host, " ".join(body.name.split())
            admin = not is_radmin(ip) and (not name or name.casefold() == auth.profile()["name"].casefold())
            token = auth.login(body.password, ip) if admin else users.login(name, body.password, ip)
        except TooManyTries:
            raise HTTPException(429, "ลองผิดหลายครั้งเกินไป รอ 1 นาทีแล้วลองใหม่") from None
        if not token:
            raise HTTPException(401, "ชื่อหรือรหัสไม่ถูก ลองอีกทีนะ" if users.people else "รหัสไม่ถูก ลองอีกทีนะ")
        return remember(response, token)

    @app.post("/api/logout")
    def logout(request: Request, response: Response):
        auth.logout(request.cookies.get(COOKIE))
        users.logout(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @app.get("/api/account")
    def account(_: Manager = Depends(signed_in)):
        return auth.profile()

    @app.put("/api/account")
    def edit_account(body: Profile, _: Manager = Depends(signed_in)):
        if users.named(body.name):
            raise HTTPException(422, "มีเพื่อนใช้ชื่อนี้อยู่ ใช้ชื่ออื่นนะ")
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

    def friend_password(password: str) -> None:
        long_enough(password)
        if matches(password, auth.saved):
            raise HTTPException(422, "อย่าใช้รหัสเดียวกับแอดมิน ตั้งรหัสใหม่ให้เพื่อนนะ")

    @app.get("/api/users")
    def list_users(_: Manager = Depends(signed_in)):
        return users.view()

    @app.put("/api/users/radmin")
    def switch_radmin(body: Switch, _: Manager = Depends(signed_in)):
        users.set_radmin(body.on)
        return users.view()

    @app.post("/api/users")
    def add_user(body: NewUser, _: Manager = Depends(signed_in)):
        friend_password(body.password)
        if body.name.casefold() == auth.profile()["name"].casefold():
            raise HTTPException(422, "ชื่อนี้เป็นชื่อแอดมิน ใช้ชื่ออื่นนะ")
        users.add(body.name, body.password, body.ip.strip(), body.role)
        return users.view()

    @app.put("/api/users/{uid}/password")
    def user_password(uid: str, body: Password, _: Manager = Depends(signed_in)):
        friend_password(body.password)
        users.set_password(uid, body.password)
        return users.view()

    @app.put("/api/users/{uid}/role")
    def user_role(uid: str, body: Role, _: Manager = Depends(signed_in)):
        users.set_role(uid, body.role)
        return users.view()

    @app.delete("/api/users/{uid}")
    def remove_user(uid: str, _: Manager = Depends(signed_in)):
        users.remove(uid)
        return users.view()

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
    async def versions(kind: Literal[catalog.KINDS], m: Manager = Depends(helping)):
        if kind not in cache or time.monotonic() - cache[kind][0] > 600:
            cache[kind] = (time.monotonic(), await catalog.versions(m.client, kind))
        return cache[kind][1]

    @app.get("/api/builds")
    async def builds(kind: Literal[catalog.KINDS], version: str, m: Manager = Depends(helping)):
        if version not in await versions(kind, m):
            raise HTTPException(422, f"ไม่มีเวอร์ชัน {version} ให้เลือก")
        key = f"{kind} {version}"
        if key not in cache or time.monotonic() - cache[key][0] > 600:
            cache[key] = (time.monotonic(), await catalog.builds(m.client, kind, version))
        return cache[key][1]

    @app.post("/api/packs")
    async def add_pack(request: Request, m: Manager = Depends(helping)):
        length = request.headers.get("content-length", "")
        if not length.isascii() or not length.isdigit():
            raise HTTPException(411, "ไม่รู้ขนาดไฟล์ ลองใหม่อีกครั้ง")
        pid, found = await m.add_pack(request.stream(), int(length))
        return {"id": pid} | pack.view(found)

    @app.delete("/api/packs/{pid}")
    async def drop_pack(pid: str, m: Manager = Depends(helping)):
        m.drop_pack(pid)
        return {"ok": True}

    @app.post("/api/servers")
    async def create(body: NewServer, g: Guest = Depends(helper)):
        if not body.eula:
            raise HTTPException(422, "ต้องยอมรับ Minecraft EULA ก่อน")
        fits(body.ram_mb)
        if body.pack and mods.FOLDERS.get(body.kind) != "mods":
            raise HTTPException(422, "Server Pack ใช้ได้กับ NeoForge, Forge หรือ Fabric")
        spec = Spec(body.name, body.kind, body.version, body.ram_min_mb, body.ram_mb, body.port, body.build)
        made = g.m.create(spec, body.pack)
        g.tell(f"สร้าง {body.name}", made)
        return {"id": made}

    @app.put("/api/servers/{sid}/ram")
    async def set_ram(sid: str, body: Ram, g: Guest = Depends(helper)):
        fits(body.ram_mb)
        g.m.get(sid).set_ram(body.ram_min_mb, body.ram_mb)
        g.note(sid, "เปลี่ยน RAM ของ ")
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
    def backups(sid: str, g: Guest = Depends(anyone)):
        return g.m.backups(sid)

    @app.post("/api/servers/{sid}/backups")
    async def back_up(sid: str, body: NewBackup, g: Guest = Depends(anyone)):
        if g.name is not None:
            if body.drop:
                raise HTTPException(403, ADMIN_ONLY)
            if len(g.m.backups(sid)) >= FRIEND_BACKUPS:
                raise HTTPException(409, "backup เต็มแล้ว บอกแอดมินให้ลบอันเก่าก่อนนะ")
        g.m.back_up(sid, body.drop)
        g.note(sid, "backup ")
        return {"ok": True}

    @app.post("/api/servers/{sid}/backups/{bid}/restore")
    async def put_back(sid: str, bid: str, g: Guest = Depends(helper)):
        g.m.put_back(sid, bid)
        g.note(sid, "กู้คืนแมพ ")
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
    async def dismiss(sid: str, m: Manager = Depends(helping)):
        m.dismiss(sid)
        return {"ok": True}

    @app.get("/api/servers/{sid}/log")
    async def read_log(sid: str, m: Manager = Depends(helping)):
        return m.get(sid).tail()

    @app.post("/api/servers/{sid}/start")
    async def start(sid: str, g: Guest = Depends(anyone)):
        g.m.start(sid)
        g.note(sid, "เปิด")
        return {"ok": True}

    @app.post("/api/servers/{sid}/stop")
    async def stop(sid: str, g: Guest = Depends(anyone)):
        await g.m.get(sid).stop()
        g.note(sid, "ปิด")
        return {"ok": True}

    @app.post("/api/servers/{sid}/restart")
    async def restart(sid: str, g: Guest = Depends(anyone)):
        await g.m.get(sid).restart()
        g.note(sid, "รีสตาร์ต")
        return {"ok": True}

    @app.post("/api/servers/{sid}/kill")
    async def kill(sid: str, body: Kill, m: Manager = Depends(signed_in)):
        s = m.get(sid)
        if body.confirm != s.record["name"]:
            raise HTTPException(422, "ชื่อเซิร์ฟไม่ตรง")
        s.kill()
        return {"ok": True}

    @app.post("/api/servers/{sid}/command")
    async def command(sid: str, body: Command, m: Manager = Depends(helping)):
        await m.get(sid).command(body.command)
        return {"ok": True}

    @app.get("/api/servers/{sid}/mods")
    async def list_mods(sid: str, m: Manager = Depends(helping)):
        return mods.listing(m.get(sid))

    @app.put("/api/servers/{sid}/mods/{name}")
    async def add_mod(sid: str, name: str, request: Request, g: Guest = Depends(helper)):
        await mods.add(g.m.get(sid), name, request.stream())
        g.note(sid, f"ใส่ {name} ใน ")
        return mods.listing(g.m.get(sid))

    @app.post("/api/servers/{sid}/mods/{name}/toggle")
    async def toggle_mod(sid: str, name: str, g: Guest = Depends(helper)):
        mods.toggle(g.m.get(sid), name)
        g.note(sid, f"เปิดหรือปิด {name} ใน ")
        return mods.listing(g.m.get(sid))

    @app.delete("/api/servers/{sid}/mods/{name}")
    async def remove_mod(sid: str, name: str, g: Guest = Depends(helper)):
        mods.remove(g.m.get(sid), name)
        g.note(sid, f"ลบ {name} จาก ")
        return mods.listing(g.m.get(sid))

    @app.get("/api/servers/{sid}/files")
    def browse_files(sid: str, folder: str = "", m: Manager = Depends(helping)):
        return files.browse(m.get(sid), folder) | {"world": tree.level(m.get(sid))}

    @app.get("/api/servers/{sid}/files/search")
    def search_files(sid: str, words: str, m: Manager = Depends(helping)):
        return files.search(m.get(sid), words)

    @app.get("/api/servers/{sid}/file")
    async def read_file(sid: str, path: str, m: Manager = Depends(helping)):
        return files.read(m.get(sid), path)

    @app.put("/api/servers/{sid}/file")
    async def save_file(sid: str, body: FileText, g: Guest = Depends(helper)):
        g.m.get(sid).not_busy()
        saved = files.save(g.m.get(sid), body.path, body.text, body.stamp, body.force)
        if "warning" not in saved:
            g.note(sid, f"แก้ {body.path} ใน ")
        return saved

    @app.post("/api/servers/{sid}/file/undo")
    async def undo_file(sid: str, body: FileAt, g: Guest = Depends(helper)):
        g.m.get(sid).not_busy()
        undone = files.undo(g.m.get(sid), body.path, body.stamp)
        g.note(sid, f"ย้อน {body.path} ใน ")
        return undone

    # These change files, so they stay on the loop: nothing can start the server halfway through.
    @app.post("/api/servers/{sid}/files/new")
    async def new_file(sid: str, body: NewFile, g: Guest = Depends(helper)):
        tree.make(g.m.get(sid), body.path, body.folder)
        g.note(sid, f"สร้าง {body.path} ใน ")
        return {"ok": True}

    @app.post("/api/servers/{sid}/files/move")
    async def move_file(sid: str, body: Move, g: Guest = Depends(helper)):
        tree.move(g.m.get(sid), body.path, body.to)
        g.note(sid, f"ย้าย {body.path} ไป {body.to} ใน ")
        return {"ok": True}

    @app.post("/api/servers/{sid}/files/delete")
    async def delete_file(sid: str, body: Where, g: Guest = Depends(helper)):
        tree.delete(g.m.get(sid), body.path)
        g.note(sid, f"ลบ {body.path} ใน ")
        return {"ok": True}

    @app.post("/api/servers/{sid}/files/world")
    async def use_world(sid: str, body: Where, g: Guest = Depends(helper)):
        tree.use_world(g.m.get(sid), body.path)
        g.note(sid, f"เปลี่ยนแมพเป็น {body.path} ใน ")
        return {"ok": True}

    @app.get("/api/servers/{sid}/files/download")
    def download_file(sid: str, path: str, m: Manager = Depends(helping)):
        found = tree.download(m.get(sid), path)
        if isinstance(found, str):
            return PlainTextResponse(found, headers={"Content-Disposition": f'attachment; filename="{files.PROPERTIES}"'})
        return FileResponse(found, media_type="application/octet-stream", filename=found.name)

    @app.get("/api/servers/{sid}/trash")
    def list_trash(sid: str, m: Manager = Depends(helping)):
        return tree.trash(m.get(sid))

    @app.post("/api/servers/{sid}/trash/{tid}/restore")
    async def restore_file(sid: str, tid: str, g: Guest = Depends(helper)):
        tree.restore(g.m.get(sid), tid)
        g.note(sid, "กู้คืนไฟล์จากถังขยะใน ")
        return {"ok": True}

    @app.delete("/api/servers/{sid}/trash/{tid}")
    def purge_file(sid: str, tid: str, m: Manager = Depends(signed_in)):
        tree.purge(m.get(sid), tid)
        return {"ok": True}

    @app.post("/api/servers/{sid}/uploads")
    async def begin_upload(sid: str, body: NewUpload, g: Guest = Depends(helper)):
        begun = await g.m.begin_upload(sid, body.files, body.clash)
        if begun.get("id"):
            g.note(sid, f"อัปโหลด {len(begun['paths'])} ไฟล์เข้า ")
        return begun

    @app.put("/api/servers/{sid}/uploads/{uid}")
    async def upload_file(sid: str, uid: str, path: str, request: Request, m: Manager = Depends(helping)):
        await m.upload(sid, uid).put(path, request.stream())
        return {"ok": True}

    @app.post("/api/servers/{sid}/uploads/{uid}/done")
    async def end_upload(sid: str, uid: str, m: Manager = Depends(helping)):
        await m.end_upload(sid, uid)
        return {"ok": True}

    @app.post("/api/servers/{sid}/folder")
    async def open_folder(sid: str, request: Request, m: Manager = Depends(signed_in)):
        if not is_loopback(request.client.host):
            raise HTTPException(403, "เปิดโฟลเดอร์ได้จากเครื่องที่รัน Momo เท่านั้น")
        os.startfile(m.get(sid).folder / "files")
        return {"ok": True}

    @app.websocket("/api/ws")
    async def live(ws: WebSocket):
        token = ws.cookies.get(COOKIE)
        ip = ws.client.host
        if not who(token, ip):
            return await ws.close(4401)
        await ws.accept()
        q: asyncio.Queue = asyncio.Queue(500)
        q.put_nowait(snapshot())
        hub.pages.add(q)

        async def push():
            while (message := await q.get()) is not None and (now := who(token, ip)):
                if now[0] != "admin":
                    message = for_friends(message, now[0])
                if message:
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
