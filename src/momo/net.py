"""Downloads that either arrive whole and verified, or not at all."""

import hashlib
from pathlib import Path

import httpx


class DownloadError(Exception):
    pass


async def _get(client: httpx.AsyncClient, url: str) -> httpx.Response:
    try:
        r = await client.get(url)
        r.raise_for_status()
        return r
    except httpx.HTTPError as e:
        raise DownloadError(f"ติดต่อ {httpx.URL(url).host} ไม่ได้") from e


async def get_text(client, url: str) -> str:
    return (await _get(client, url)).text


async def get_json(client, url: str):
    try:
        return (await _get(client, url)).json()
    except ValueError as e:
        raise DownloadError(f"{httpx.URL(url).host} ตอบกลับมาแปลกๆ ลองใหม่อีกครั้ง") from e


async def download(client, url: str, dest: Path, algo=None, digest=None, progress=None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    h = hashlib.new(algo) if algo else None
    try:
        async with client.stream("GET", url) as r:
            r.raise_for_status()
            total, done = int(r.headers.get("content-length") or 0), 0
            with open(part, "wb") as f:
                async for chunk in r.aiter_bytes(1 << 18):
                    f.write(chunk)
                    done += len(chunk)
                    if h:
                        h.update(chunk)
                    if progress and total:
                        progress(min(done / total, 1.0))
        if h and h.hexdigest().lower() != digest.lower():
            raise DownloadError("ไฟล์ที่โหลดมาไม่ตรงกับต้นทาง ลองใหม่อีกครั้ง")
        part.replace(dest)
    except httpx.HTTPError as e:
        raise DownloadError(f"โหลดจาก {httpx.URL(url).host} ไม่สำเร็จ") from e
    finally:
        part.unlink(missing_ok=True)
