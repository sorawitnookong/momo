"""Which Minecraft versions exist for each kind of server, and what each one needs."""

import asyncio
import re
from dataclasses import dataclass

from .net import DownloadError, get_json, get_text

MANIFEST = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
PAPER = "https://fill.papermc.io/v3/projects/paper"
FABRIC = "https://meta.fabricmc.net/v2/versions"
FORGE_PROMOS = "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json"
FORGE_BUILDS = "https://files.minecraftforge.net/net/minecraftforge/forge/maven-metadata.json"  # the maven copy takes 30 s
FORGE_MAVEN = "https://maven.minecraftforge.net/net/minecraftforge/forge"
NEO_VERSIONS = "https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge"
NEO_MAVEN = "https://maven.neoforged.net/releases/net/neoforged/neoforge"
CUTOFF = "2021-12-10"  # 1.18.1; anything older needs a manual Log4Shell workaround
KINDS = ("vanilla", "paper", "fabric", "forge", "neoforge")


@dataclass(frozen=True)
class Build:
    url: str
    algo: str | None
    digest: str | None
    java_major: int
    build: str | None = None
    installer: bool = False


async def _releases(client) -> list[dict]:
    data = await get_json(client, MANIFEST)
    return [v for v in data["versions"] if v["type"] == "release" and v["releaseTime"][:10] >= CUTOFF]


def neo_minecraft(version: str) -> str | None:
    """'21.1.269' is for 1.21.1, '26.3.0.119' is for 26.3. Test builds give None."""
    if not re.fullmatch(r"\d+(\.\d+){2,3}", version):
        return None
    parts = version.split(".")
    base = ["1", *parts[:2]] if len(parts) == 3 else parts[:3]
    return ".".join(base[:2] if base[2] == "0" else base)


def _order(version: str) -> list[int]:
    return [int(p) for p in version.split(".")]


async def _neo_builds(client) -> dict[str, list[str]]:
    data = await get_json(client, NEO_VERSIONS)
    found: dict[str, list[str]] = {}
    for v in sorted((v for v in data["versions"] if neo_minecraft(v)), key=_order, reverse=True):
        found.setdefault(neo_minecraft(v), []).append(v)
    return found


async def _forge_latest(client) -> dict[str, str]:
    promos = (await get_json(client, FORGE_PROMOS))["promos"]
    found = {k.removesuffix("-latest"): v for k, v in promos.items() if k.endswith("-latest")}
    return found | {k.removesuffix("-recommended"): v for k, v in promos.items() if k.endswith("-recommended")}


async def builds(client, kind: str, version: str) -> dict:
    """The builds of one Minecraft version, newest first, and the one to use unless told otherwise."""
    if kind == "paper":
        data = await get_json(client, f"{PAPER}/versions/{version}/builds?channel=STABLE")
        ids = [str(i) for i in sorted((b["id"] for b in data), reverse=True)]
    elif kind == "fabric":
        data = [v["loader"] for v in await get_json(client, f"{FABRIC}/loader/{version}")]
        ids = [v["version"] for v in data if re.fullmatch(r"\d+\.\d+\.\d+", v["version"])]
        ids = sorted((v for v in ids if _order(v) >= [0, 12, 0]), key=_order, reverse=True)  # older ones have no server jar
        stable = next((v["version"] for v in data if v["stable"]), None)
        return {"builds": ids, "best": stable if stable in ids else next(iter(ids), None)}
    elif kind == "forge":
        data, best = await asyncio.gather(get_json(client, FORGE_BUILDS), _forge_latest(client))
        ids = [v.removeprefix(f"{version}-") for v in data.get(version, [])]
        ids = sorted((v for v in ids if re.fullmatch(r"\d+(\.\d+)+", v)), key=_order, reverse=True)
        return {"builds": ids, "best": best[version] if best.get(version) in ids else next(iter(ids), None)}
    elif kind == "neoforge":
        ids = (await _neo_builds(client)).get(version, [])
    else:
        ids = []
    return {"builds": ids, "best": next(iter(ids), None)}


async def _offered(client, kind: str):
    if kind == "paper":
        return {v for group in (await get_json(client, PAPER))["versions"].values() for v in group}
    if kind == "fabric":
        return {v["version"] for v in await get_json(client, f"{FABRIC}/game") if v["stable"]}
    if kind == "forge":
        return await _forge_latest(client)
    if kind == "neoforge":
        return await _neo_builds(client)
    return None


async def versions(client, kind: str) -> list[str]:
    releases, offered = await asyncio.gather(_releases(client), _offered(client, kind))
    return [v["id"] for v in releases if offered is None or v["id"] in offered]


async def resolve(client, kind: str, version: str, build: str | None = None) -> Build:
    entry = next((v for v in await _releases(client) if v["id"] == version), None)
    if entry is None or kind not in KINDS:
        raise DownloadError(f"ไม่มีเวอร์ชัน {version} ให้เลือก")
    data = await get_json(client, entry["url"])
    major = data["javaVersion"]["majorVersion"]
    if kind == "vanilla":
        jar = data["downloads"]["server"]
        return Build(jar["url"], "sha1", jar["sha1"], major)

    # Only a build from the maker's own list is ever put into an address.
    offered = await builds(client, kind, version)
    build = build or offered["best"]
    if build is None:
        raise DownloadError(f"{kind} ยังไม่มีตัวเสถียรสำหรับ {version} ลองเวอร์ชันอื่นก่อนนะ")
    if build not in offered["builds"]:
        raise DownloadError(f"ไม่มี {kind} {build} สำหรับ {version}")
    if kind == "paper":
        jar = (await get_json(client, f"{PAPER}/versions/{version}/builds/{build}"))["downloads"]["server:default"]
        return Build(jar["url"], "sha256", jar["checksums"]["sha256"], major, build)
    if kind == "fabric":
        installer = next(v["version"] for v in await get_json(client, f"{FABRIC}/installer") if v["stable"])
        # Built on request by Fabric, which publishes no checksum for it.
        return Build(f"{FABRIC}/loader/{version}/{build}/{installer}/server/jar", None, None, major, build)
    if kind == "forge":
        name, base, algo, full = "forge", FORGE_MAVEN, "sha1", f"{version}-{build}"
    else:
        name, base, algo, full = "neoforge", NEO_MAVEN, "sha256", build
    url = f"{base}/{full}/{name}-{full}-installer.jar"
    digest = (await get_text(client, f"{url}.{algo}")).split()[0]
    return Build(url, algo, digest, major, build, installer=True)
