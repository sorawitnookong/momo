import asyncio
import io
import stat
import zipfile

import httpx
import pytest

from momo import pack
from momo.installer import Spec, install
from momo.manager import Manager
from momo.pack import PackError, inspect, settings, unpack
from test_downloads import JAR, with_forge


def make(path, files, **change):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return path


BASE = {"mods/a.jar": b"mod", "config/a.toml": "a = 1"}


@pytest.mark.parametrize("extra,want", [
    ({"packraven/neoforge-21.1.265-installer.jar": "x"}, ("neoforge", "1.21.1", "21.1.265")),
    ({"run.bat": "java @libraries\\net\\neoforged\\neoforge\\21.1.265\\win_args.txt"}, ("neoforge", "1.21.1", "21.1.265")),
    ({"startserver.sh": "NEOFORGE_VERSION=21.1.200\n"}, ("neoforge", "1.21.1", "21.1.200")),
    ({"forge-1.20.1-47.4.10-installer.jar": "x"}, ("forge", "1.20.1", "47.4.10")),
    ({"run.sh": "java @libraries/net/minecraftforge/forge/1.20.1-47.4.10/unix_args.txt"}, ("forge", "1.20.1", "47.4.10")),
    ({"fabric-server-mc.1.21.1-loader.0.16.10-launcher.1.0.1.jar": "x"}, ("fabric", "1.21.1", "0.16.10")),
    ({"variables.txt": 'MINECRAFT_VERSION=1.20.1\nMODLOADER="Forge"\nMODLOADER_VERSION=47.4.0\n'}, ("forge", "1.20.1", "47.4.0")),
    ({}, (None, None, None))])
def test_finding_the_loader(tmp_path, extra, want):
    f = inspect(make(tmp_path / "a.zip", BASE | extra))
    assert (f.kind, f.version, f.build) == want and f.mods == 1


def test_ram_and_java_options(tmp_path):
    f = inspect(make(tmp_path / "a.zip", BASE | {"user_jvm_args.txt": "# -Xmx4G\n-Xmx6G\n-XX:-UseBASE64Intrinsics\n"}))
    assert f.ram_mb == 6144 and f.extra_java is False
    assert inspect(make(tmp_path / "b.zip", BASE | {"user_jvm_args.txt": "-Xmx6000M -Xms1G -XX:+UseZGC"})).extra_java is True
    assert inspect(make(tmp_path / "c.zip", BASE)).ram_mb is None


def test_a_wrapping_folder_is_removed(tmp_path):
    z = make(tmp_path / "a.zip", {f"Pack 1/{k}": v for k, v in (BASE | {"forge-1.20.1-47.4.10-installer.jar": "x"}).items()})
    assert inspect(z).kind == "forge"
    (tmp_path / "out").mkdir()
    unpack(z, tmp_path / "out")
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["config", "mods"]


@pytest.mark.parametrize("name", ["../x", "a/../../x", "/x", "C:/x", "a\\..\\x", "nul.txt", "config/con", "a.", "a /b", "a//b", "MODS/A.JAR", "mods/a.jar/x", "config/a?b"])
def test_dangerous_names_are_refused(tmp_path, name):
    z = make(tmp_path / "a.zip", BASE)
    with zipfile.ZipFile(z, "a") as f:
        info = zipfile.ZipInfo("placeholder")
        info.filename = name
        f.writestr(info, "x")
    (tmp_path / "out").mkdir()
    with pytest.raises(PackError):
        inspect(z)
    with pytest.raises(PackError):
        unpack(z, tmp_path / "out")
    assert not list((tmp_path / "out").iterdir())


def test_links_client_packs_and_broken_zips(tmp_path):
    z = make(tmp_path / "a.zip", BASE)
    with zipfile.ZipFile(z, "a") as f:
        info = zipfile.ZipInfo("config/link")
        info.create_system, info.external_attr = 3, (stat.S_IFLNK | 0o777) << 16
        f.writestr(info, "C:/Windows")
    with pytest.raises(PackError, match="ลิงก์"):
        inspect(z)
    with pytest.raises(PackError, match="Server Pack"):
        inspect(make(tmp_path / "b.zip", {"manifest.json": "{}", "overrides/config/a.toml": "a = 1"}))
    (tmp_path / "c.zip").write_bytes(b"nope")
    with pytest.raises(PackError):
        inspect(tmp_path / "c.zip")


def test_what_is_placed(tmp_path):
    z = make(tmp_path / "a.zip", BASE | {
        "run.bat": "x", "tools/go.ps1": "x", "libraries/a.jar": "x", "eula.txt": "eula=true", "user_jvm_args.txt": "x", "server.jar": "theirs",
        "x/neoforge-21.1.265-installer.jar": "x", "mods/forge-tools-installer.jar": "x", "server.properties": "x=1", ".cache/a": "x", "server-icon.png": "x"})
    out = tmp_path / "out"
    out.mkdir()
    (out / "server.jar").write_text("ours")
    amounts = []
    unpack(z, out, amounts.append)
    assert sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()) == [
        ".cache/a", "config/a.toml", "mods/a.jar", "mods/forge-tools-installer.jar", "server-icon.png", "server.jar"]
    assert (out / "server.jar").read_text() == "ours" and amounts[-1] == 1.0 and amounts == sorted(amounts)


def test_too_little_space(tmp_path, monkeypatch):
    monkeypatch.setattr(pack, "SPARE", 1 << 60)
    (tmp_path / "out").mkdir()
    with pytest.raises(PackError, match="พื้นที่"):
        unpack(make(tmp_path / "a.zip", BASE), tmp_path / "out")
    assert not list((tmp_path / "out").iterdir())


def test_settings_leave_out_what_momo_decides(tmp_path):
    z = make(tmp_path / "a.zip", BASE | {"server.properties": "motd=บ้าน\r\nserver-port=1\r\nrcon\\.password=x\r\nenable-rcon=false\r\nallow-flight=true\r\nlast=a\\"})
    assert settings(z) == "motd=\\u0e1a\\u0e49\\u0e32\\u0e19\nallow-flight=true\nlast=a\\\n\n"
    assert settings(make(tmp_path / "b.zip", BASE | {"default-server.properties": "difficulty=hard\n"})) == "difficulty=hard\n"


def with_fabric():
    base = with_forge()._transport.handler

    def answer(req):
        url = str(req.url)
        if url.endswith("/server/jar"):
            return httpx.Response(200, content=JAR)
        if url.endswith("/versions/loader/1.21.1"):
            return httpx.Response(200, json=[{"loader": {"version": "0.16.10", "stable": True}}])
        if url.endswith("/versions/installer"):
            return httpx.Response(200, json=[{"version": "1.0.1", "stable": True}])
        return base(req)
    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def test_install_with_a_pack(tmp_path):
    z = make(tmp_path / "a.zip", BASE | {"server.properties": "motd=Pack\nserver-port=1\nallow-flight=true\n"})
    steps = []
    spec = Spec("x", "fabric", "1.21.1", 1024, 2048, 25570, "0.16.10", z)
    rec = asyncio.run(install(with_fabric(), spec, "ab", 25575, tmp_path, lambda s, p: steps.append(p)))
    files = tmp_path / "servers" / "ab" / "files"
    lines = (files / "server.properties").read_text("ascii").splitlines()
    assert {"motd=Pack", "allow-flight=true", "server-port=25570", "online-mode=true", f"rcon.password={rec['rcon_password']}"} <= set(lines)
    assert "server-port=1" not in lines and "motd=x" not in lines
    assert (files / "mods" / "a.jar").read_bytes() == b"mod" and steps == sorted(steps)


def test_a_broken_pack_leaves_no_server(tmp_path):
    z = make(tmp_path / "a.zip", {"mods/a.jar": bytes(range(256)) * 50})
    raw = bytearray(z.read_bytes())
    raw[200] ^= 0xFF
    z.write_bytes(raw)
    with pytest.raises(PackError):
        asyncio.run(install(with_fabric(), Spec("x", "fabric", "1.21.1", 1024, 2048, 25570, "0.16.10", z), "ab", 25575, tmp_path, lambda s, p: None))
    assert not (tmp_path / "servers" / "ab").exists() and not (tmp_path / "staging" / "ab").exists()


def test_uploads(tmp_path):
    data = make(tmp_path / "a.zip", BASE).read_bytes()
    m = Manager(tmp_path / "home", None)
    up = tmp_path / "home" / "uploads"

    async def go():
        async def chunks(parts, fail=False):
            for p in parts:
                yield p
            if fail:
                raise ConnectionResetError
        for bad, length in ((chunks([data[:50]]), len(data)), (chunks([data, b"x"]), len(data)), (chunks([b"junk"]), 4)):
            with pytest.raises(PackError):
                await m.add_pack(bad, length)
        with pytest.raises(ConnectionResetError):
            await m.add_pack(chunks([data[:50]], fail=True), len(data))
        assert not list(up.iterdir()) and not m.packs
        first, found = await m.add_pack(chunks([data[:50], data[50:]]), len(data))
        assert found.mods == 1
        second, _ = await m.add_pack(chunks([data]), len(data))
        assert list(m.packs) == [second] and [p.stem for p in up.iterdir()] == [second]
        m.drop_pack(second)
        assert not list(up.iterdir())
    asyncio.run(go())
