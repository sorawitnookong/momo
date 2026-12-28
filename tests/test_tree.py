import asyncio
import os
import subprocess

import pytest

from momo import files, tree
from momo.server import Server, ServerError
from test_api import app, browser  # noqa: F401


@pytest.fixture
def s(tmp_path):
    folder = tmp_path / "a"
    root = folder / "files"
    for d in ("config/deep", "world", "Lunaria World"):
        (root / d).mkdir(parents=True)
    (root / "server.properties").write_text("server-port=25565\nlevel-name=world\nenable-rcon=true\nrcon.port=25575\nrcon.password=s3cret\n", "utf-8")
    (root / "config" / "a.toml").write_text("a = 1", "utf-8")
    (root / "config" / "deep" / "b.json").write_text("{}", "utf-8")
    for w in ("world", "Lunaria World"):
        (root / w / "level.dat").write_bytes(b"x")
    return Server({"id": "a", "name": "x", "kind": "neoforge", "port": 25565, "rcon_port": 25575, "rcon_password": "s3cret"}, folder, None)


def root(s):
    return s.folder / "files"


def send(s, sent, clash="ask"):
    wanted, there = tree.plan(s, [(p, len(d)) for p, d in sent.items()], clash)
    up = tree.Upload(s, wanted)

    async def go():
        for p in list(wanted):
            async def chunks():
                yield sent[p]
            await up.put(p, chunks())
    try:
        asyncio.run(go())
    finally:
        up.close()
    return there


def test_delete_and_restore(s):
    tree.delete(s, "config")
    assert not (root(s) / "config").exists()
    [row] = tree.trash(s)
    assert (row["name"], row["what"], row["files"]) == ("config", "deleted", 2)
    (root(s) / "config").mkdir()
    (root(s) / "config" / "a.toml").write_text("new", "utf-8")
    tree.restore(s, row["id"])
    assert (root(s) / "config/a.toml").read_text() == "a = 1" and (root(s) / "config/deep/b.json").exists()
    [other] = tree.trash(s)  # what stood in the way was kept too
    assert other["what"] == "replaced" and other["files"] == 1
    tree.purge(s, other["id"])
    assert tree.trash(s) == []


@pytest.mark.parametrize("path", ["", ".", "..", "../momo.json", "CONFIG", "nope", "server.properties", "config/../world"])
def test_what_cannot_be_deleted(s, path):
    with pytest.raises(ServerError):
        tree.delete(s, path)
    assert (root(s) / "server.properties").exists() and (root(s) / "world").exists()


def test_nothing_changes_while_it_runs_or_is_busy(s):
    for state, busy in (("online", ""), ("offline", "backup")):
        s.state, s.busy = state, busy
        for work in (lambda: tree.delete(s, "config"), lambda: tree.make(s, "n", True), lambda: tree.move(s, "config", "c"),
                     lambda: tree.restore(s, "00000000"), lambda: tree.use_world(s, "Lunaria World")):
            with pytest.raises(ServerError):
                work()


def test_make_and_move(s):
    tree.make(s, "kubejs", True)
    tree.make(s, "kubejs/a.js", False)
    assert files.read(s, "kubejs/a.js")["text"] == ""
    for path in ("kubejs", "KubeJS", "a:b", "con", "../x", "x/", "a\\b", "x."):
        with pytest.raises(ServerError):
            tree.make(s, path, True)
    tree.move(s, "kubejs", "KubeJS")
    assert "KubeJS" in os.listdir(root(s))
    tree.move(s, "KubeJS/a.js", "config/z.js")
    assert (root(s) / "config/z.js").exists()
    for path, to in (("config", "config/deep/config"), ("config/a.toml", "config/z.js"), ("config", "../out"), ("server.properties", "x"),
                     ("config/a.toml", "nowhere/a.toml")):
        with pytest.raises(ServerError):
            tree.move(s, path, to)


def test_the_world_can_be_chosen_and_follows_its_name(s):
    assert files.browse(s)["maps"] == ["Lunaria World", "world"]
    tree.use_world(s, "Lunaria World")
    assert tree.level(s) == "Lunaria World"
    raw = (root(s) / "server.properties").read_text()
    assert "rcon.password=s3cret" in raw and raw.count("level-name") == 1
    tree.move(s, "Lunaria World", "บ้านเรา")
    assert tree.level(s) == "บ้านเรา"
    with pytest.raises(ServerError):
        tree.use_world(s, "config")


def test_upload_folders_and_replace(s):
    assert send(s, {"mods/x/a.jar": b"PK", "config/new.toml": b"", "a/b/c/d.txt": b"hi"}) == []
    assert (root(s) / "a/b/c/d.txt").read_bytes() == b"hi" and (root(s) / "config/new.toml").read_bytes() == b""
    assert send(s, {"config/a.toml": b"zz", "config/c.toml": b"c"}, "skip") == ["config/a.toml"]
    assert (root(s) / "config/a.toml").read_text() == "a = 1" and (root(s) / "config/c.toml").exists()
    send(s, {"CONFIG/A.toml": b"zz"}, "replace")
    assert (root(s) / "config/a.toml").read_bytes() == b"zz"
    [row] = tree.trash(s)
    tree.restore(s, row["id"])
    assert (root(s) / "config/a.toml").read_text() == "a = 1"
    assert not any((s.folder / "incoming").iterdir())


@pytest.mark.parametrize("path", ["../x", "a/../../x", "/x", "C:/x", "a//b", "con/x", "a/nul.txt", "x ", "a:b", "config", "x" * 199 + "/" + "y" * 199])
def test_uploads_that_are_refused(s, path):
    with pytest.raises(ServerError):
        tree.plan(s, [(path, 1)], "replace")


def test_same_file_twice_is_refused(s):
    with pytest.raises(ServerError):
        tree.plan(s, [("a.txt", 1), ("A.TXT", 1)], "replace")


def test_a_short_file_never_lands(s):
    wanted, _ = tree.plan(s, [("config/a.toml", 9)], "replace")
    up = tree.Upload(s, wanted)

    async def chunks():
        yield b"abc"
    with pytest.raises(ServerError):
        asyncio.run(up.put("config/a.toml", chunks()))
    up.close()
    assert (root(s) / "config/a.toml").read_text() == "a = 1" and tree.trash(s) == []


def test_uploaded_properties_keep_rcon(s):
    send(s, {"server.properties": b"motd=hi\nserver-port=25570\nrcon.password=evil\nenable-rcon=false\n"}, "replace")
    raw = (root(s) / "server.properties").read_text()
    assert "motd=hi" in raw and "rcon.password=s3cret" in raw and "enable-rcon=true" in raw and "evil" not in raw
    assert s.record["port"] == 25570
    assert "s3cret" not in tree.download(s, "server.properties")


def test_junctions_lead_nowhere(s, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(root(s) / "link"), str(out)], check=True, capture_output=True)
    for work in (lambda: tree.plan(s, [("link/x", 1)], "replace"), lambda: tree.make(s, "link/x", True), lambda: tree.move(s, "config", "link/config"),
                 lambda: tree.delete(s, "link")):
        with pytest.raises(ServerError):
            work()
    assert out.exists() and not any(out.iterdir())


def test_over_the_web(app, s, monkeypatch):
    with browser(app) as c:
        c.post("/api/setup", json={"password": "long enough"})
        m = app.state.manager
        m.servers["a"] = s
        at = "/api/servers/a"
        begun = c.post(f"{at}/uploads", json={"files": [["config/a.toml", 2], ["n/b.txt", 3]]}).json()
        assert begun == {"clash": 1, "some": ["config/a.toml"]} and not s.busy
        begun = c.post(f"{at}/uploads", json={"files": [["config/a.toml", 2], ["n/b.txt", 3]], "clash": "replace"}).json()
        assert s.busy and c.post(f"{at}/start").status_code == 409
        assert c.post(f"{at}/uploads", json={"files": [["q", 1]]}).status_code == 409
        put = f"{at}/uploads/{begun['id']}"
        assert c.put(put, params={"path": "config/a.toml"}, content=b"hi").status_code == 200
        assert c.put(put, params={"path": "config/other"}, content=b"hi").status_code == 409
        assert c.put(put, params={"path": "n/b.txt"}, content=b"abc").status_code == 200
        assert c.post(f"{put}/done").status_code == 200
        assert not s.busy and (root(s) / "n/b.txt").read_bytes() == b"abc"
        assert c.put(put, params={"path": "n/b.txt"}, content=b"abc").status_code == 409
        monkeypatch.setattr(tree, "IDLE", 0.2)  # a page that was closed doesn't hold the server for ever
        c.post(f"{at}/uploads", json={"files": [["late", 1]]})
        c.portal.call(asyncio.sleep, 1.2)
        assert not s.busy and not m.uploads
        r = c.get(f"{at}/files/download", params={"path": "n/b.txt"})
        assert r.content == b"abc" and "attachment" in r.headers["content-disposition"]
        c.post(f"{at}/files/delete", json={"path": "n"})
        tid = c.get(f"{at}/trash").json()[0]["id"]
        assert c.post(f"{at}/trash/{tid}/restore").status_code == 200 and (root(s) / "n/b.txt").exists()


def test_who_may_change_files(app, s):
    with browser(app) as c:
        at = "/api/servers/a"
        routes = [("post", "/files/new"), ("post", "/files/move"), ("post", "/files/delete"), ("post", "/files/world"), ("get", "/files/download?path=a"),
                  ("get", "/trash"), ("post", "/trash/00000000/restore"), ("delete", "/trash/00000000"), ("post", "/uploads"), ("put", "/uploads/x?path=a"), ("post", "/uploads/x/done")]
        for method, path in routes:
            assert getattr(c, method)(at + path).status_code == 401, path
        c.post("/api/setup", json={"password": "long enough"})
        app.state.manager.servers["a"] = s
        for name, role in (("u", "user"), ("h", "helper")):
            assert c.post("/api/users", json={"name": name, "password": f"friend {name} pass", "role": role}).status_code == 200
        c.cookies.clear()
        c.post("/api/login", json={"name": "u", "password": "friend u pass"})
        for method, path in routes:
            body = {"json": {"path": "config", "to": "c", "files": [["a", 1]]}} if method == "post" else {}
            assert getattr(c, method)(at + path, **body).status_code == 403, path
        c.cookies.clear()
        c.post("/api/login", json={"name": "h", "password": "friend h pass"})
        assert c.post(f"{at}/files/delete", json={"path": "config"}).status_code == 200
        tid = c.get(f"{at}/trash").json()[0]["id"]
        assert c.delete(f"{at}/trash/{tid}").status_code == 403
        assert c.post(f"{at}/trash/{tid}/restore").status_code == 200
