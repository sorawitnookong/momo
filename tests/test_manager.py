import json

import pytest

from momo.manager import Manager
from momo.server import ServerError


@pytest.fixture
def m(tmp_path):
    for i, sid in enumerate(("aa", "bb")):
        files = tmp_path / "servers" / sid / "files" / "world"
        files.mkdir(parents=True)
        (files / "level.dat").write_text("precious")
        (tmp_path / "servers" / sid / "momo.json").write_text(json.dumps({
            "id": sid, "name": "บ้าน " + sid, "kind": "fabric", "version": "1.21.1", "java": 21, "ram_mb": 1024,
            "port": 25565, "rcon_port": 25575 + i, "rcon_password": "p", "created": i}), "utf-8")
    m = Manager(tmp_path, None)
    m.load()
    return m


def again(m):
    fresh = Manager(m.home, None)
    fresh.load()
    return fresh


def test_remove_keeps_everything_and_restore_brings_it_back(m):
    m.remove("aa", "บ้าน aa")
    assert list(m.servers) == ["bb"] and list(again(m).servers) == ["bb"]
    kept = m.removed()
    assert [(r["id"], r["name"], r["size"] > 0) for r in kept] == [("aa", "บ้าน aa", True)] and "rcon" not in str(kept)
    m.restore("aa")
    assert (m.home / "servers" / "aa" / "files" / "world" / "level.dat").read_text() == "precious"
    assert not m.removed() and set(again(m).servers) == {"aa", "bb"} and "aa" in m.servers


@pytest.mark.parametrize("state", ["starting", "online", "stopping"])
def test_running_servers_are_not_removed(m, state):
    m.servers["aa"].state = state
    with pytest.raises(ServerError):
        m.remove("aa", "บ้าน aa")
    assert (m.home / "servers" / "aa").exists() and "aa" in m.servers


def test_the_name_has_to_match(m):
    with pytest.raises(ServerError):
        m.remove("aa", "บ้าน bb")
    m.remove("aa", "บ้าน aa")
    with pytest.raises(ServerError):
        m.purge("aa", "บ้าน bb")
    assert m.removed()


def test_purge_only_touches_removed_ones(m):
    for sid in ("bb", "../servers/bb", "..", "", "."):
        for act in (lambda: m.purge(sid, "บ้าน bb"), lambda: m.restore(sid)):
            with pytest.raises(ServerError):
                act()
    assert (m.home / "servers" / "bb" / "files" / "world" / "level.dat").exists()
    m.remove("aa", "บ้าน aa")
    m.purge("aa", "บ้าน aa")
    assert not m.removed() and not list(m.home.rglob("aa")) and list(m.servers) == ["bb"]


def test_a_file_in_use_stops_the_removal(m):
    with open(m.home / "servers" / "aa" / "files" / "world" / "level.dat"):
        with pytest.raises(ServerError):
            m.remove("aa", "บ้าน aa")
    assert "aa" in m.servers and (m.home / "servers" / "aa" / "momo.json").exists()


def test_rename_is_remembered(m):
    m.rename("aa", "ปราสาท")
    assert again(m).servers["aa"].record["name"] == "ปราสาท"
