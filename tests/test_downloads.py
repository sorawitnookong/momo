import asyncio
import hashlib
import io
import zipfile

import httpx
import pytest

from momo import catalog, java
from momo.installer import Spec, install, properties
from momo.net import DownloadError, download

JAR = b"jar bytes"


def java_zip(name="jdk-21-jre/bin/java.exe"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, b"exe")
    return buf.getvalue()


def fake_net(jar=JAR, zipped=None, calls=None):
    zipped = zipped or java_zip()

    def answer(req):
        url = str(req.url)
        if calls is not None:
            calls.append(url)
        if url == catalog.MANIFEST:
            def v(i, t, d):
                return {"id": i, "type": t, "releaseTime": d + "T00:00:00+00:00", "url": f"https://x/{i}.json"}
            return httpx.Response(200, json={"versions": [
                v("1.21.1", "release", "2024-08-08"), v("24w01a", "snapshot", "2024-01-03"),
                v("1.18.1", "release", "2021-12-10"), v("1.16.5", "release", "2021-01-14")]})
        if url == "https://x/1.21.1.json":
            return httpx.Response(200, json={"javaVersion": {"majorVersion": 21}, "downloads": {
                "server": {"url": "https://x/server.jar", "sha1": hashlib.sha1(JAR).hexdigest()}}})
        if url == "https://x/server.jar":
            return httpx.Response(200, content=jar)
        if "adoptium" in url:
            return httpx.Response(200, json=[{"binary": {"package": {
                "link": "https://x/java.zip", "checksum": hashlib.sha256(zipped).hexdigest()}}}])
        if url == "https://x/java.zip":
            return httpx.Response(200, content=zipped)
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def test_versions_skip_snapshots_and_old_releases():
    assert asyncio.run(catalog.versions(fake_net(), "vanilla")) == ["1.21.1", "1.18.1"]


def test_bad_checksum_leaves_nothing(tmp_path):
    with pytest.raises(DownloadError):
        asyncio.run(download(fake_net(), "https://x/server.jar", tmp_path / "a.jar", "sha1", "00"))
    assert list(tmp_path.iterdir()) == []


def test_java_is_fetched_once(tmp_path):
    calls = []
    async def go():
        net = fake_net(calls=calls)
        first = await java.ensure(net, 21, tmp_path)
        count = len(calls)
        assert first.name == "java.exe"
        assert await java.ensure(net, 21, tmp_path) == first
        assert len(calls) == count
    asyncio.run(go())
    assert [p.name for p in tmp_path.iterdir()] == ["21"]


def test_java_zip_cannot_escape(tmp_path):
    with pytest.raises(DownloadError):
        asyncio.run(java.ensure(fake_net(zipped=java_zip("../evil.exe")), 21, tmp_path / "java"))
    assert not list(tmp_path.rglob("evil.exe"))


SPEC = Spec("บ้าน", "vanilla", "1.21.1", 1024, 2048, 25565)


def test_install(tmp_path):
    steps = []
    rec = asyncio.run(install(fake_net(), SPEC, "ab", 25575, tmp_path, lambda s, p: steps.append(p)))
    files = tmp_path / "servers" / "ab" / "files"
    assert (files / "server.jar").read_bytes() == JAR
    assert (files / "eula.txt").read_text() == "eula=true\n"
    props = (files / "server.properties").read_text()
    assert "server-port=25565\n" in props and rec["rcon_password"] in props and "motd=\\u0e1a" in props
    assert (tmp_path / "servers" / "ab" / "momo.json").exists()
    assert rec["java"] == 21 and steps == sorted(steps)


def test_failed_install_leaves_no_server(tmp_path):
    with pytest.raises(DownloadError):
        asyncio.run(install(fake_net(jar=b"broken"), SPEC, "ab", 25575, tmp_path, lambda s, p: None))
    assert not (tmp_path / "servers" / "ab").exists() and not (tmp_path / "staging" / "ab").exists()


def test_name_cannot_add_settings():
    assert properties({"motd": "x\nonline-mode=false"}).count("\n") == 1


@pytest.mark.parametrize("neo,mc", [
    ("21.1.269", "1.21.1"), ("21.0.167", "1.21"), ("26.3.0.119", "26.3"), ("26.1.2.7", "26.1.2"),
    ("26.4.1.7-beta", None), ("26.1.0.0-alpha.1+snapshot-1", None)])
def test_neoforge_version_names(neo, mc):
    assert catalog.neo_minecraft(neo) == mc


def with_forge(calls=None):
    base = fake_net()._transport.handler

    def answer(req):
        url = str(req.url)
        if url == catalog.FORGE_PROMOS:
            return httpx.Response(200, json={"promos": {
                "1.21.1-latest": "52.2", "1.21.1-recommended": "52.1", "1.16.5-latest": "36"}})
        if url == catalog.FORGE_BUILDS:
            return httpx.Response(200, json={"1.21.1": ["1.21.1-52.1", "1.21.1-52.10", "1.21.1-52.2", "1.21.1-52.3-beta"]})
        if url == catalog.NEO_VERSIONS:
            return httpx.Response(200, json={"versions": ["21.1.9", "21.1.10", "21.1.11-beta"]})
        if url.endswith("-installer.jar"):
            return httpx.Response(200, content=JAR)
        if url.endswith(".sha1"):
            return httpx.Response(200, text=hashlib.sha1(JAR).hexdigest())
        if url.endswith(".sha256"):
            return httpx.Response(200, text=hashlib.sha256(JAR).hexdigest() + "\n")
        return base(req)
    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def test_forge_and_neoforge_builds():
    async def go():
        net = with_forge()
        assert await catalog.versions(net, "forge") == ["1.21.1"]
        forge = await catalog.resolve(net, "forge", "1.21.1")
        assert "/1.21.1-52.1/forge-1.21.1-52.1-installer.jar" in forge.url and forge.installer
        neo = await catalog.resolve(net, "neoforge", "1.21.1")
        assert "/21.1.10/neoforge-21.1.10-installer.jar" in neo.url and neo.java_major == 21
        assert await catalog.builds(net, "forge", "1.21.1") == {"builds": ["52.10", "52.2", "52.1"], "best": "52.1"}
        assert await catalog.builds(net, "neoforge", "1.21.1") == {"builds": ["21.1.10", "21.1.9"], "best": "21.1.10"}
        older = await catalog.resolve(net, "neoforge", "1.21.1", "21.1.9")
        assert "/21.1.9/" in older.url and older.build == "21.1.9"
        for wrong in ("21.1.11-beta", "../../x"):
            with pytest.raises(DownloadError):
                await catalog.resolve(net, "neoforge", "1.21.1", wrong)
    asyncio.run(go())


def test_installer_that_cannot_run_leaves_no_server(tmp_path):
    spec = Spec("x", "neoforge", "1.21.1", 1024, 2048, 25565)  # the fake java.exe is not a real program
    with pytest.raises((DownloadError, OSError)):
        asyncio.run(install(with_forge(), spec, "ab", 25575, tmp_path, lambda s, p: None))
    assert not (tmp_path / "servers" / "ab").exists() and not (tmp_path / "staging" / "ab").exists()


def test_start_arguments(tmp_path):
    from momo.manager import Manager
    exe = tmp_path / "java" / "21" / "jre" / "bin" / "java.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    m = Manager(tmp_path, None)
    assert "-XX:-UseBASE64Intrinsics" in m.argv({"java": 21, "ram_mb": 2048})
    assert m.argv({"java": 21, "ram_mb": 2048})[-3:] == ["-jar", "server.jar", "nogui"]  # made by phase 1
    assert m.argv({"java": 21, "ram_mb": 2048, "launch": ["@a.txt", "nogui"]})[-2:] == ["@a.txt", "nogui"]


@pytest.mark.parametrize("resumes", [True, False])
def test_download_carries_on_after_a_stall(tmp_path, resumes):
    data, asked = bytes(range(256)) * 800, []

    class Stall(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield data[:150_000]
            raise httpx.ReadTimeout("stalled")

    def answer(req):
        asked.append(req.headers.get("range"))
        if len(asked) == 1:
            return httpx.Response(200, stream=Stall())
        start = int(asked[-1].removeprefix("bytes=").rstrip("-"))
        return httpx.Response(206, content=data[start:]) if resumes else httpx.Response(200, content=data)

    net = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    asyncio.run(download(net, "https://x/a", tmp_path / "a", "sha1", hashlib.sha1(data).hexdigest()))
    assert (tmp_path / "a").read_bytes() == data and asked == [None, "bytes=131072-"]


def test_download_gives_up_in_the_end(tmp_path):
    def answer(req):
        raise httpx.ConnectError("no")
    with pytest.raises(DownloadError):
        asyncio.run(download(httpx.AsyncClient(transport=httpx.MockTransport(answer)), "https://x/a", tmp_path / "a"))
    assert list(tmp_path.iterdir()) == []
