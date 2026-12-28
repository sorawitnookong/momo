import json
import subprocess

import pytest

from momo import files
from momo.server import Server, ServerError

SECRET = "s3cret"


@pytest.fixture
def s(tmp_path):
    folder = tmp_path / "a"
    root = folder / "files"
    for d in ("config/deep", "defaultconfigs", "kubejs", "mods", "world/serverconfig", "logs"):
        (root / d).mkdir(parents=True)
    (root / "server.properties").write_bytes(
        f"#Minecraft\r\nmotd=\\u0e1a\\u0e49\\u0e32\\u0e19\r\nserver-port=25565\r\nenable-rcon=true\r\nrcon.port=25575\r\nrcon.password={SECRET}\r\n".encode())
    (root / "config" / "a.toml").write_bytes(b"rate = 10\r\nboss = true")
    (root / "config" / "deep" / "b.json").write_text('{"a": 1}', "utf-8")
    (root / "config" / "pic.png").write_bytes(b"x")
    (root / "kubejs" / "c.js").write_text("// hi", "utf-8")
    (root / "world" / "serverconfig" / "d.toml").write_text("a = 1", "utf-8")
    (root / "logs" / "e.txt").write_text("no", "utf-8")
    return Server({"id": "a", "name": "x", "kind": "neoforge", "port": 25565, "rcon_port": 25575, "rcon_password": SECRET}, folder, None)


def disk(s, path):
    return (s.folder / "files" / path).read_bytes()


def edit(s, path, text, **kw):
    return files.save(s, path, text, files.read(s, path)["stamp"], **kw)


def test_every_file_is_shown_one_folder_at_a_time(s):
    root = s.folder / "files"
    (root / "mods" / "a.jar").write_bytes(b"PK")
    (root / "config" / "big.json").write_bytes(b" " * (files.MAX_BYTES + 1))
    top = files.browse(s)
    assert top["folders"] == ["config", "defaultconfigs", "kubejs", "logs", "mods", "world"]
    assert [f["path"] for f in top["files"]] == ["server.properties"]
    inside = files.browse(s, "config")
    assert inside["folders"] == ["config/deep"]
    assert [(f["path"], f["edit"]) for f in inside["files"]] == [("config/a.toml", True), ("config/big.json", False), ("config/pic.png", False)]
    assert files.browse(s, "mods")["files"] == [{"path": "mods/a.jar", "size": 2, "edit": False}]
    assert files.read(s, "logs/e.txt")["text"] == "no"


@pytest.mark.parametrize("folder", ["..", "../..", "config/..", ".", "/", "C:/", "CONFIG", "config/", "nope", "config/a.toml", "a\0b"])
def test_other_folders_are_refused(s, folder):
    with pytest.raises(ServerError):
        files.browse(s, folder)


def test_search_looks_everywhere(s):
    assert files.search(s, "  ") == {"total": 0, "files": []}
    assert [f["path"] for f in files.search(s, "CONFIG toml")["files"]] == ["config/a.toml", "world/serverconfig/d.toml"]
    for i in range(files.MOST + 5):
        (s.folder / "files" / "logs" / f"many{i}.txt").write_text("x")
    (s.folder / "files" / "logs" / "many.jar").write_text("x")
    got = files.search(s, "many")
    assert got["total"] == files.MOST + 6 and len(got["files"]) == files.MOST and all(f["edit"] for f in got["files"])


def test_binary_files_are_never_written(s):
    p = s.folder / "files" / "world" / "region.odd"
    p.write_bytes(b"\x00\xff\x01")
    import hashlib
    for force in (False, True):
        with pytest.raises(ServerError):
            files.save(s, "world/region.odd", "x", hashlib.sha256(p.read_bytes()).hexdigest(), force)
    assert p.read_bytes() == b"\x00\xff\x01"


@pytest.mark.parametrize("path", [
    "../momo.json", "config/../../momo.json", "config/../logs/e.txt", "config\\a.toml", "CONFIG/a.toml", "Server.Properties",
    "config/a.toml:x", "config/a.toml.", "config", "", "C:/Windows/win.ini", "config/nope.toml", "config/pic.png", "a\0b"])
def test_other_paths_are_refused(s, path):
    (s.folder / "momo.json").write_text("{}", "utf-8")
    with pytest.raises(ServerError):
        files.read(s, path)
    with pytest.raises(ServerError):
        files.save(s, path, "x", "", force=True)


def test_a_junction_does_not_lead_out(s, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "x.toml").write_text("a = 1", "utf-8")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(s.folder / "files" / "config" / "j"), str(out)], check=True, capture_output=True)
    assert "config/j" not in files.browse(s, "config")["folders"] and not files.search(s, "x.toml")["files"]
    with pytest.raises(ServerError):
        files.browse(s, "config/j")
    with pytest.raises(ServerError):
        files.read(s, "config/j/x.toml")


def test_line_endings_and_bom_survive(s):
    assert files.read(s, "config/a.toml")["text"] == "rate = 10\nboss = true"
    edit(s, "config/a.toml", "rate = 5\nboss = true")
    assert disk(s, "config/a.toml") == b"rate = 5\r\nboss = true"
    (s.folder / "files" / "config" / "a.toml").write_bytes(b"\xef\xbb\xbfa = 1\n")
    assert files.read(s, "config/a.toml")["text"] == "a = 1\n"
    edit(s, "config/a.toml", "a = 2\n")
    assert disk(s, "config/a.toml") == b"\xef\xbb\xbfa = 2\n"


def test_not_text_or_too_big(s):
    p = s.folder / "files" / "config" / "a.toml"
    for data in (b"\xff\xfe\x00", b"a\0b", b" " * (files.MAX_BYTES + 1)):
        p.write_bytes(data)
        with pytest.raises(ServerError):
            files.read(s, "config/a.toml")
    p.write_bytes(b"a = 1")
    with pytest.raises(ServerError):
        edit(s, "config/a.toml", "#" * (files.MAX_BYTES + 1))
    assert p.read_bytes() == b"a = 1"


def test_a_file_changed_elsewhere_is_not_overwritten(s):
    old = files.read(s, "config/a.toml")["stamp"]
    (s.folder / "files" / "config" / "a.toml").write_text("rate = 99", "utf-8")
    with pytest.raises(ServerError):
        files.save(s, "config/a.toml", "rate = 1", old, force=True)
    with pytest.raises(ServerError):
        files.undo(s, "config/a.toml", old)
    assert disk(s, "config/a.toml") == b"rate = 99"


def test_undo_walks_back_and_ten_are_kept(s):
    for i in range(13):
        now = edit(s, "config/a.toml", f"rate = {i}")
    assert now["undo"] == files.KEEP == 10
    now = edit(s, "config/a.toml", "rate = 12")  # nothing changed, nothing kept
    assert now["undo"] == 10
    for i in range(11, 1, -1):
        now = files.undo(s, "config/a.toml", now["stamp"])
        assert now["text"] == f"rate = {i}"
    assert now["undo"] == 0
    with pytest.raises(ServerError):
        files.undo(s, "config/a.toml", now["stamp"])
    assert not list((s.folder / "files" / "config").glob("*.tmp"))


@pytest.mark.parametrize("path,bad", [("config/a.toml", "rate = = 1"), ("config/deep/b.json", '{"a": }')])
def test_broken_syntax_warns_first(s, path, bad):
    before = disk(s, path)
    assert edit(s, path, bad)["warning"] and disk(s, path) == before
    assert "warning" not in edit(s, path, bad, force=True)
    assert disk(s, path) == bad.encode()
    assert "warning" not in edit(s, path, bad + " ")  # it was already unusual


def test_rcon_is_hidden_and_kept(s):
    seen = files.read(s, "server.properties")["text"]
    assert seen == "#Minecraft\nmotd=บ้าน\nserver-port=25565\n"
    edit(s, "server.properties", "motd=สวัสดี🙂\nserver-port=25565\nrcon.password=mine\n rcon\\.port : 1\nenable-rcon=false\nlast=a\\")
    raw = disk(s, "server.properties").decode("ascii")
    assert "mine" not in raw and "enable-rcon=false" not in raw and "\\ud83d\\ude42" in raw
    assert raw.replace("\r\n", "\n").endswith(f"last=a\\\n\nenable-rcon=true\nrcon.port=25575\nrcon.password={SECRET}\n")
    assert SECRET not in json.dumps(files.read(s, "server.properties"))


def test_port_follows_the_file(s):
    s.state = "online"
    with pytest.raises(ServerError):
        edit(s, "server.properties", "server-port=25570\n")
    edit(s, "server.properties", "server-port=25565\nmotd=a\n")
    s.state = "offline"
    for bad in ("80", "x", "25575", "70000"):
        with pytest.raises(ServerError):
            edit(s, "server.properties", f"server-port={bad}\n")
    assert s.record["port"] == 25565
    now = edit(s, "server.properties", "server-port=25570\n")
    assert s.record["port"] == 25570 == json.loads((s.folder / "momo.json").read_text("utf-8"))["port"]
    files.undo(s, "server.properties", now["stamp"])
    assert s.record["port"] == 25565
    edit(s, "server.properties", "motd=b\n")
    assert b"server-port=25565" in disk(s, "server.properties")
