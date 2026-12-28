import json
import re

import pytest
from starlette.websockets import WebSocketDisconnect

from momo.api import for_friends
from test_api import BASE, app, browser  # noqa: F401

HOME, AWAY, STRANGER = "192.168.1.3", "26.1.2.3", "26.1.2.4"
FRIEND = {"name": "Mint", "password": "friend pass", "ip": AWAY}
WS = "ws://127.0.0.1:8780/api/ws"
HEAD = {"origin": BASE, "host": "127.0.0.1:8780"}


@pytest.fixture
def admin(app):  # noqa: F811
    with browser(app) as c:
        c.post("/api/setup", json={"password": "long enough", "name": "Boss"})
        yield c


def sign_in(c, name="mint", password="friend pass"):
    return c.post("/api/login", json={"name": name, "password": password}).status_code


def server(app, tmp_path):  # noqa: F811
    folder = tmp_path / "servers" / "aa"
    (folder / "files" / "world").mkdir(parents=True)
    (folder / "files" / "world" / "level.dat").write_text("one")
    record = {"id": "aa", "name": "House", "kind": "vanilla", "version": "1.21.1", "java": 21, "ram_mb": 1024,
              "port": 25565, "rcon_port": 25999, "rcon_password": "pw", "created": 0}
    (folder / "momo.json").write_text(json.dumps(record))
    app.state.manager._add(record)


def test_radmin_needs_the_switch_and_a_known_address(app, admin):  # noqa: F811
    away, stranger = browser(app, AWAY), browser(app, STRANGER)
    assert admin.post("/api/users", json=FRIEND).status_code == 200
    assert away.get("/").status_code == 403
    assert admin.put("/api/users/radmin", json={"on": True}).json()["radmin"] is True
    assert away.get("/").status_code == 200 and stranger.get("/").status_code == 403
    assert away.get("/api/session").json()["away"] is True
    assert browser(app, "::ffff:" + AWAY).get("/api/session").status_code == 200
    assert away.get("/api/servers/x/backups").status_code == 401
    assert sign_in(away, password="wrong one") == 401 and sign_in(away) == 200
    assert away.get("/api/session").json()["role"] == "user"
    admin.put("/api/users/radmin", json={"on": False})
    assert away.get("/api/session").status_code == 403


def test_the_admin_can_never_come_in_over_radmin(app, admin):  # noqa: F811
    admin.post("/api/users", json=FRIEND)
    admin.put("/api/users/radmin", json={"on": True})
    away = browser(app, AWAY)
    for name in ("", "Boss", "Mint"):
        assert sign_in(away, name, "long enough") == 401
    away.cookies.set("momo_session", admin.cookies["momo_session"])  # not even with a stolen session
    assert away.get("/api/account").status_code == 401


def test_a_friend_reaches_only_what_friends_may(app, admin):  # noqa: F811
    admin.post("/api/users", json=FRIEND)
    c = browser(app, HOME)
    assert sign_in(c) == 200
    may, seen = {"/api/servers/{sid}/" + x for x in ("start", "stop", "restart", "backups")}, 0
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/") or path in ("/api/session", "/api/setup", "/api/login", "/api/logout", "/api/ws"):
            continue
        for method in route.methods - {"HEAD"}:
            seen += 1
            code = c.request(method, re.sub(r"\{\w+\}", "x", path), json={}).status_code
            assert (code != 403) is (path in may), (method, path, code)
    assert seen > 35


def test_a_friend_at_work(app, admin, tmp_path, monkeypatch):  # noqa: F811
    server(app, tmp_path)
    admin.post("/api/users", json=FRIEND)
    c = browser(app, HOME)
    sign_in(c)
    with c.websocket_connect(WS, headers=HEAD) as ws:
        m = ws.receive_json()
        assert m["servers"][0]["name"] == "House" and m["host"]["disks"] == []
        assert "rcon" not in str(m) and "reason" not in str(m)
    assert c.post("/api/servers/aa/stop").status_code == 409  # allowed, only not running
    assert c.post("/api/servers/aa/backups", json={"drop": "x"}).status_code == 403
    assert c.post("/api/servers/aa/backups", json={}).status_code == 200
    assert any("Mint" in n["text"] for n in admin.get("/api/notices").json()["items"])
    monkeypatch.setattr("momo.manager.Manager.backups", lambda *a: [{}] * 5)
    assert c.post("/api/servers/aa/backups", json={}).status_code == 409
    assert for_friends({"type": "log", "id": "aa", "lines": ["secret"]}) is None


def test_removing_or_resetting_a_friend_signs_them_out(app, admin):  # noqa: F811
    uid = admin.post("/api/users", json=FRIEND).json()["people"][0]["id"]
    c = browser(app, HOME)
    sign_in(c)
    assert admin.put(f"/api/users/{uid}/password", json={"password": "brand new one"}).status_code == 200
    assert c.get("/api/session").json()["signed_in"] is False
    assert sign_in(c) == 401 and sign_in(c, password="brand new one") == 200
    assert admin.delete(f"/api/users/{uid}").json()["people"] == []
    assert c.get("/api/session").json()["signed_in"] is False
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect(WS, headers=HEAD) as ws:
            ws.receive_json()


def test_what_makes_an_account(app, admin, tmp_path):  # noqa: F811
    for bad in ({"password": "short"}, {"password": "long enough"}, {"name": "boss"}, {"ip": "8.8.8.8"}, {"ip": "26.1"}, {"name": " "}):
        assert admin.post("/api/users", json=FRIEND | bad).status_code == 422, bad
    assert admin.post("/api/users", json=FRIEND).status_code == 200
    assert admin.post("/api/users", json=FRIEND | {"ip": ""}).status_code == 422
    assert admin.post("/api/users", json=FRIEND | {"name": "Other"}).status_code == 422
    assert admin.put("/api/account", json={"name": "MINT", "avatar": "momo"}).status_code == 422
    assert "friend pass" not in (tmp_path / "users.json").read_text("utf-8") and "hash" not in admin.get("/api/users").text
    lan = browser(app, HOME)
    assert sign_in(lan, "", "long enough") == 200 and lan.get("/api/session").json()["role"] == "admin"
    assert sign_in(lan, "boss", "long enough") == 200


def test_guessing_counts_over_all_accounts(app, admin):  # noqa: F811
    admin.post("/api/users", json=FRIEND)
    c = browser(app, HOME)
    assert [sign_in(c, n, "nope") for n in ("mint", "", "nobody", "mint", "")] == [401] * 5
    assert sign_in(c) == 429 and sign_in(c, "", "long enough") == 429
