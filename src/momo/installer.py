"""Builds a new server in a staging folder, then moves it into place."""

import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from . import catalog, java
from .config import write_json
from .net import download


@dataclass(frozen=True)
class Spec:
    name: str
    version: str
    ram_mb: int
    port: int


def properties(values: dict) -> str:
    """server.properties text; anything outside ASCII is escaped the way Java expects."""
    def esc(v):
        text = str(v).replace("\\", "\\\\").replace("\r", "").replace("\n", "\\n")
        units = text.encode("utf-16-be")
        codes = (int.from_bytes(units[i:i + 2]) for i in range(0, len(units), 2))
        return "".join(chr(c) if 32 <= c < 127 else f"\\u{c:04x}" for c in codes)
    return "".join(f"{k}={esc(v)}\n" for k, v in values.items())


async def install(client, spec: Spec, sid: str, rcon_port: int, home: Path, progress) -> dict:
    staging, final = home / "staging" / sid, home / "servers" / sid
    files = staging / "files"
    try:
        progress("หาเวอร์ชัน", 0.0)
        build = await catalog.resolve(client, spec.version)
        await java.ensure(client, build.java_major, home / "java",
                          lambda p: progress(f"โหลด Java {build.java_major}", 0.05 + p * 0.45))
        await download(client, build.url, files / "server.jar", "sha1", build.sha1,
                       lambda p: progress("โหลดตัวเซิร์ฟ", 0.5 + p * 0.45))
        record = {
            "id": sid, "name": spec.name, "kind": "vanilla", "version": spec.version,
            "java": build.java_major, "ram_mb": spec.ram_mb, "port": spec.port,
            "rcon_port": rcon_port, "rcon_password": secrets.token_hex(24), "created": time.time(),
        }
        (files / "eula.txt").write_text("eula=true\n", encoding="ascii")
        (files / "server.properties").write_text(properties({
            "server-port": spec.port, "motd": spec.name, "online-mode": "true",
            "enable-rcon": "true", "rcon.port": rcon_port, "rcon.password": record["rcon_password"],
            "broadcast-rcon-to-ops": "false",
        }), encoding="ascii")
        write_json(staging / "momo.json", record)
        final.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(final)
        return record
    finally:
        shutil.rmtree(staging, ignore_errors=True)
