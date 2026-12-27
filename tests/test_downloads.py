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
    assert asyncio.run(catalog.versions(fake_net())) == ["1.21.1", "1.18.1"]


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


SPEC = Spec("บ้าน", "1.21.1", 2048, 25565)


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
