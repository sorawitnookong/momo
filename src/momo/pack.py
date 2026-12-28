"""A server pack someone else put together: look inside the zip, then lay its files over a fresh server.

Nothing in the zip is ever run. Scripts are only read, to find out which loader the pack wants.
"""

import re
import shutil
import threading
import zipfile
import zlib
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from . import props
from .catalog import neo_minecraft

MAX_FILES = 200_000
MAX_UNPACKED = 40 << 30
SPARE = 1 << 30
SCRIPTS = (".bat", ".cmd", ".sh", ".ps1", ".exe")
RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?")
INSTALLER = re.compile(r"(?i)(neo)?forge-[\w.-]+-installer\.jar|fabric-(installer|server)[\w.-]*\.jar")
SETTINGS = ("server.properties", "default-server.properties")
OURS = ("server-port", "server-ip", "enable-rcon", "rcon.port", "rcon.password", "broadcast-rcon-to-ops")
SAFE_FLAG = "-XX:-UseBASE64Intrinsics"  # Momo always sets this one itself
V = r"(\d+(?:\.\d+)+)"
LOADERS = [
    ("neoforge", re.compile(rf"neoforge-{V}-installer")), ("neoforge", re.compile(rf"net/neoforged/neoforge/{V}")),
    ("forge", re.compile(rf"(?<!neo)forge-{V}-{V}-installer")), ("forge", re.compile(rf"net/minecraftforge/forge/{V}-{V}")),
    ("fabric", re.compile(rf"fabric-server-mc\.{V}-loader\.{V}")),
    ("neoforge", re.compile(rf"(?i)neoforge_version\s*=\s*[\"']?{V}")),
]


class PackError(Exception):
    """Something the user should read."""


@dataclass(frozen=True)
class Found:
    kind: str | None
    version: str | None
    build: str | None
    ram_mb: int | None
    extra_java: bool
    mods: int
    size: int


def _entries(z: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Every file by its path inside the server, after checking that all of them are safe to write."""
    infos = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")]
    if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_UNPACKED:
        raise PackError("pack นี้ใหญ่เกินไป")
    found, folders = {}, set()
    for i in infos:
        parts = i.filename.split("/")
        for p in parts:
            if not p or p.strip(" .") == "" or p[-1] in " ." or re.search(r'[\\:*?"<>|\x00-\x1f]', p) or RESERVED.fullmatch(p):
                raise PackError("zip นี้มีชื่อไฟล์ที่ไม่ปลอดภัย เลยไม่แตกให้")
        if (i.external_attr >> 16) & 0o170000 == 0o120000:
            raise PackError("zip นี้มีลิงก์อยู่ข้างใน เลยไม่แตกให้")
        if i.flag_bits & 1:
            raise PackError("zip นี้ใส่รหัสไว้ เปิดไม่ได้")
        low = i.filename.lower()
        if low in found:
            raise PackError("zip นี้มีไฟล์ชื่อซ้ำกัน")
        found[low] = i
        folders.update(low.rsplit("/", n)[0] for n in range(1, len(parts)))
    if folders & found.keys():
        raise PackError("zip นี้มีไฟล์ชื่อซ้ำกัน")
    tops = {i.filename.split("/")[0] for i in infos}
    wrapped = len(tops) == 1 and all("/" in i.filename for i in infos) and next(iter(tops)).lower() != "mods"
    cut = len(next(iter(tops))) + 1 if wrapped else 0
    return {i.filename[cut:]: i for i in infos}


def _open(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as e:
        raise PackError("ไฟล์นี้ไม่ใช่ zip หรือไฟล์เสีย ลองโหลดใหม่อีกครั้ง") from e


def _read(z: zipfile.ZipFile, i: zipfile.ZipInfo) -> str:
    try:
        return z.read(i).decode("utf-8", "replace")
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as e:
        raise PackError("zip นี้เสีย ลองโหลดใหม่อีกครั้ง") from e


def _loader(names: str, text: str) -> tuple[str | None, str | None, str | None]:
    for where in (names, text):
        for kind, pattern in LOADERS:
            if hits := Counter(pattern.findall(where)).most_common(1):
                hit = hits[0][0]
                return (kind, neo_minecraft(hit), hit) if kind == "neoforge" else (kind, *hit)
    said = dict(re.findall(r"(?m)^\s*(MINECRAFT_VERSION|MODLOADER|MODLOADER_VERSION)\s*=\s*[\"']?([\w.]+)", text))
    kind = said.get("MODLOADER", "").lower()
    if kind in ("neoforge", "forge", "fabric"):
        return kind, said.get("MINECRAFT_VERSION"), said.get("MODLOADER_VERSION")
    return None, said.get("MINECRAFT_VERSION"), None


def inspect(path: Path) -> Found:
    with _open(path) as z:
        files = _entries(z)
        mods = sum(n.lower().startswith("mods/") and n.lower().endswith(".jar") for n in files)
        if not mods:
            raise PackError("ไม่เจอ mod ใน zip นี้ น่าจะเป็นตัวของผู้เล่น ลองโหลดไฟล์ที่ชื่อ Server Pack แทนนะ")
        texts = {n: _read(z, i) for n, i in files.items()
                 if "/" not in n and i.file_size < 200_000 and n.lower().endswith((*SCRIPTS[:4], ".txt", ".env", ".cfg", ".toml"))}
    text = "\n".join(texts.values()).replace("\\", "/")
    kind, version, build = _loader("\n".join(files), text)
    args = [w for line in texts.get("user_jvm_args.txt", "").splitlines() if not line.lstrip().startswith("#") for w in line.split()]
    ram = re.search(r"-Xmx(\d{1,6})([gGmM])", " ".join(args)) or re.search(r"-Xmx(\d{1,6})([gGmM])", text)
    return Found(kind, version, build, int(ram[1]) * (1024 if ram[2] in "gG" else 1) if ram else None,
                 any(not a.startswith(("-Xmx", "-Xms")) and a != SAFE_FLAG for a in args),
                 mods, sum(i.file_size for i in files.values()))


def view(found: Found) -> dict:
    return asdict(found)


def _skipped(name: str) -> bool:
    low = name.lower()
    return (low.endswith(SCRIPTS) or low.startswith("libraries/") or low in (*SETTINGS, "eula.txt", "user_jvm_args.txt")
            or (not low.startswith("mods/") and INSTALLER.fullmatch(low.rsplit("/", 1)[-1]) is not None))


def settings(path: Path) -> str:
    """The pack's own server.properties, without the lines Momo decides."""
    with _open(path) as z:
        files = {n.lower(): i for n, i in _entries(z).items()}
        text = next((_read(z, files[n]) for n in SETTINGS if n in files), "")
    lines = [x for x in text.removeprefix("\ufeff").splitlines() if x.strip() and props.key(x) not in OURS]
    if lines and lines[-1].endswith("\\"):
        lines.append("")  # or it would swallow the next line
    return props.ascii_only("".join(x + "\n" for x in lines))


def unpack(path: Path, dest: Path, progress=lambda amount: None, stop: threading.Event | None = None) -> None:
    """Files the loader already put in place win over the pack's."""
    with _open(path) as z:
        files = {n: i for n, i in _entries(z).items() if not _skipped(n)}
        total, done = sum(i.file_size for i in files.values()) or 1, 0
        if shutil.disk_usage(dest).free < total + SPARE:
            raise PackError(f"พื้นที่ไม่พอ pack นี้ต้องใช้ราว {(total + SPARE) / 2**30:.1f} GB")
        for name, info in files.items():
            if stop and stop.is_set():
                return
            target = dest / name
            if len(str(target)) >= 260:
                raise PackError("ชื่อไฟล์ใน pack ยาวเกินที่ Windows รับได้ ลองตั้ง MOMO_HOME ให้สั้นลง")
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with z.open(info) as src, open(target, "xb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)
                except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as e:
                    raise PackError("zip นี้เสีย ลองโหลดใหม่อีกครั้ง") from e
            done += info.file_size
            progress(done / total)
