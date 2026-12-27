import socket

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from momo.access import host_allowed, ip_allowed
from momo.api import create_app
from momo.manager import AlreadyRunning, lock
from test_downloads import fake_net

BASE = "http://127.0.0.1:8780"


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path, fake_net())


def browser(app, ip="127.0.0.1"):
    return TestClient(app, base_url=BASE, client=(ip, 5000), headers={"origin": BASE})


@pytest.mark.parametrize("ip,ok", [
    ("127.0.0.1", True), ("::1", True), ("192.168.1.3", True), ("::ffff:192.168.1.3", True),
    ("26.1.2.3", False), ("8.8.8.8", False), ("::ffff:26.1.1.1", False), ("", False)])
def test_who_gets_in(ip, ok):
    assert ip_allowed(ip) is ok


def test_hosts():
    assert host_allowed("192.168.1.2:8780") and host_allowed(socket.gethostname() + ":8780")
    assert not host_allowed("evil.example:8780") and not host_allowed("")


def test_radmin_and_foreign_pages_are_refused(app):
    with browser(app, "26.1.2.3") as c:
        assert c.get("/api/session").status_code == 403
        assert c.get("/").status_code == 403
    with browser(app) as c:
        body = {"password": "long enough"}
        assert c.post("/api/setup", json=body, headers={"origin": "http://evil.example"}).status_code == 403
        assert c.get("/api/session", headers={"host": "evil.example"}).status_code == 403


def test_setup_only_here_and_only_once(app):
    with browser(app, "192.168.1.3") as c:
        assert c.post("/api/setup", json={"password": "long enough"}).status_code == 403
    with browser(app) as c:
        assert c.post("/api/setup", json={"password": "short"}).status_code == 422
        assert c.post("/api/setup", json={"password": "long enough"}).status_code == 200
        assert c.post("/api/setup", json={"password": "another one"}).status_code == 409


def test_everything_needs_a_login(app):
    with browser(app) as c:
        assert c.get("/api/versions?kind=paper").status_code == 401
        for path in ("", "/x/start", "/x/stop", "/x/restart", "/x/kill", "/x/command"):
            assert c.post("/api/servers" + path, json={}).status_code == 401, path
        assert c.get("/api/servers/x/log").status_code == 401
        assert c.delete("/api/servers/x").status_code == 401
        assert c.get("/api/servers/x/mods").status_code == 401
        assert c.put("/api/servers/x/mods/a.jar", content=b"x").status_code == 401
        assert c.delete("/api/servers/x/mods/a.jar").status_code == 401
        assert c.post("/api/servers/x/mods/a.jar/toggle").status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("ws://127.0.0.1:8780/api/ws", headers={"host": "127.0.0.1:8780"}) as ws:
                ws.receive_json()


def test_create_and_guards(app, tmp_path):
    with browser(app) as c:
        c.post("/api/setup", json={"password": "long enough"})
        new = {"name": "บ้าน", "kind": "vanilla", "version": "1.21.1", "ram_min_mb": 1024, "ram_mb": 1024, "port": 25565, "eula": False}
        assert c.post("/api/servers", json=new).status_code == 422
        assert c.post("/api/servers", json=new | {"eula": True, "ram_mb": 10**7}).status_code == 422
        assert c.post("/api/servers", json=new | {"eula": True, "ram_min_mb": 2048}).status_code == 422
        sid = c.post("/api/servers", json=new | {"eula": True}).json()["id"]
        with c.websocket_connect("ws://127.0.0.1:8780/api/ws", headers={"origin": BASE, "host": "127.0.0.1:8780"}) as ws:
            for _ in range(20):
                m = ws.receive_json()
                if m["type"] == "state" and m["servers"][0]["state"] == "offline":
                    break
            else:
                pytest.fail("never finished installing")
            assert "rcon" not in str(m)
            ours = [d for d in m["host"]["disks"] if d["ours"]]
            assert len(ours) == 1 and 0 < ours[0]["free"] < ours[0]["total"]
        assert c.post(f"/api/servers/{sid}/kill", json={"confirm": "wrong"}).status_code == 422
        assert c.post(f"/api/servers/{sid}/stop").status_code == 409
        assert c.put(f"/api/servers/{sid}/ram", json={"ram_min_mb": 1024, "ram_mb": 2048}).status_code == 200
        bell = c.get("/api/notices").json()
        assert [n["kind"] for n in bell["items"]] == ["ready"] and bell["seen"] == 0
        c.post("/api/notices/seen", json={"upto": 99})
        assert c.get("/api/notices").json()["seen"] == 1
        c.delete("/api/notices")
        assert c.get("/api/notices").json() == {"items": [], "seen": 1}
        assert c.post(f"/api/servers/{sid}/command", json={"command": "a\nb"}).status_code == 422


def test_one_momo_per_folder(tmp_path):
    held = lock(tmp_path)
    with pytest.raises(AlreadyRunning):
        lock(tmp_path)
    held.close()
    lock(tmp_path).close()


def test_account(app):
    with browser(app) as c, browser(app) as phone:
        c.post("/api/setup", json={"password": "long enough", "name": " Mell  y "})
        assert phone.post("/api/login", json={"password": "long enough"}).status_code == 200
        me = c.get("/api/account").json()
        assert me["name"] == "Mell y" and me["sessions"] == 2 and me["previous"]["ip"] == "127.0.0.1"
        assert "hash" not in me and "salt" not in me
        assert c.put("/api/account", json={"name": "Melly", "avatar": "kumo"}).json()["avatar"] == "kumo"
        assert c.put("/api/account", json={"name": "Melly", "avatar": "x"}).status_code == 422
        assert c.post("/api/account/password", json={"old": "nope", "new": "brand new one"}).status_code == 422
        assert c.post("/api/account/password", json={"old": "long enough", "new": "brand new one"}).status_code == 200
        assert phone.get("/api/account").status_code == 401
        assert phone.post("/api/quit").status_code == 401
        quits = []
        app.state.quit = lambda: quits.append(1)
        assert c.post("/api/quit").status_code == 200 and quits == [1]
        assert c.get("/api/account").json()["name"] == "Melly"
        assert phone.post("/api/login", json={"password": "long enough"}).status_code == 401
        assert phone.post("/api/login", json={"password": "brand new one"}).status_code == 200
        assert c.post("/api/account/logout-others").json()["sessions"] == 1
        assert phone.get("/api/account").status_code == 401
