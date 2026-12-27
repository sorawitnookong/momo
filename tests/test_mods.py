import asyncio
import io
import zipfile

import pytest

from momo import mods
from momo.server import Server, ServerError


def jar():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a", "b")
    return buf.getvalue()


@pytest.fixture
def s(tmp_path):
    (tmp_path / "files").mkdir()
    return Server({"id": "a", "kind": "neoforge"}, tmp_path, None)


def add(s, name, data=None):
    async def chunks():
        yield data if data is not None else jar()
    asyncio.run(mods.add(s, name, chunks()))


def test_add_turn_off_and_remove(s):
    add(s, "Cool Mod+1.jar")
    assert mods.listing(s)["files"][0] | {"size": 0} == {"name": "Cool Mod+1.jar", "size": 0, "on": True}
    mods.toggle(s, "Cool Mod+1.jar")
    assert mods.listing(s)["files"][0]["on"] is False
    with pytest.raises(ServerError):
        add(s, "Cool Mod+1.jar")
    mods.toggle(s, "Cool Mod+1.jar")
    assert mods.listing(s)["files"][0]["on"] is True
    mods.remove(s, "Cool Mod+1.jar")
    assert mods.listing(s)["files"] == []


@pytest.mark.parametrize("name", ["../x.jar", "a\\b.jar", "C:x.jar", "x.exe", "x.jar:y.jar", "nul.jar", ".jar", "a\n.jar"])
def test_strange_names_are_refused(s, name):
    with pytest.raises(ServerError):
        add(s, name)
    with pytest.raises(ServerError):
        mods.remove(s, name)


def test_a_broken_jar_leaves_nothing(s):
    with pytest.raises(ServerError):
        add(s, "x.jar", b"not a zip")
    assert list((s.folder / "files" / "mods").iterdir()) == []


def test_running_servers_keep_their_mods(s):
    add(s, "a.jar")
    s.state = "online"
    for act in (mods.toggle, mods.remove):
        with pytest.raises(ServerError):
            act(s, "a.jar")
    add(s, "b.jar")


def test_vanilla_has_no_mods(s):
    s.record["kind"] = "vanilla"
    assert mods.listing(s)["folder"] is None
    with pytest.raises(ServerError):
        add(s, "a.jar")
