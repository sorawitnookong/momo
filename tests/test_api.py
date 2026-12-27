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
        assert c.get("/api/versions").status_code == 401
        for path in ("", "/x/start", "/x/stop", "/x/restart", "/x/kill", "/x/command"):
            assert c.post("/api/servers" + path, json={}).status_code == 401, path
        assert c.get("/api/servers/x/log").status_code == 401
        assert c.delete("/api/servers/x").status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("ws://127.0.0.1:8780/api/ws", headers={"host": "127.0.0.1:8780"}) as ws:
                ws.receive_json()


def test_create_and_guards(app, tmp_path):
    with browser(app) as c:
        c.post("/api/setup", json={"password": "long enough"})
        new = {"name": "บ้าน", "version": "1.21.1", "ram_mb": 1024, "port": 25565, "eula": False}
        assert c.post("/api/servers", json=new).status_code == 422
        assert c.post("/api/servers", json=new | {"eula": True, "ram_mb": 10**7}).status_code == 422
        sid = c.post("/api/servers", json=new | {"eula": True}).json()["id"]
        with c.websocket_connect("ws://127.0.0.1:8780/api/ws", headers={"origin": BASE, "host": "127.0.0.1:8780"}) as ws:
            for _ in range(20):
                m = ws.receive_json()
                if m["type"] == "state" and m["servers"][0]["state"] == "offline":
                    break
            else:
                pytest.fail("never finished installing")
            assert "rcon" not in str(m)
        assert c.post(f"/api/servers/{sid}/kill", json={"confirm": "wrong"}).status_code == 422
        assert c.post(f"/api/servers/{sid}/stop").status_code == 409
        assert c.post(f"/api/servers/{sid}/command", json={"command": "a\nb"}).status_code == 422


def test_one_momo_per_folder(tmp_path):
    held = lock(tmp_path)
    with pytest.raises(AlreadyRunning):
        lock(tmp_path)
    held.close()
    lock(tmp_path).close()
