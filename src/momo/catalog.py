"""Which Minecraft versions exist, and what each one needs."""

from dataclasses import dataclass

from .net import DownloadError, get_json

MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
CUTOFF = "2021-12-10"  # 1.18.1; anything older needs a manual Log4Shell workaround


@dataclass(frozen=True)
class Build:
    url: str
    sha1: str
    java_major: int


async def _releases(client) -> list[dict]:
    data = await get_json(client, MANIFEST)
    return [v for v in data["versions"] if v["type"] == "release" and v["releaseTime"][:10] >= CUTOFF]


async def versions(client) -> list[str]:
    return [v["id"] for v in await _releases(client)]


async def resolve(client, version: str) -> Build:
    entry = next((v for v in await _releases(client) if v["id"] == version), None)
    if entry is None:
        raise DownloadError(f"ไม่มีเวอร์ชัน {version} ให้เลือก")
    data = await get_json(client, entry["url"])
    jar = data["downloads"]["server"]
    return Build(jar["url"], jar["sha1"], data["javaVersion"]["majorVersion"])
