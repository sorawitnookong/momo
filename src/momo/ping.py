"""Asks a Minecraft server for its player count, the way the game's server list does."""

import asyncio
import json


def varint(n: int) -> bytes:
    out = bytearray()
    while True:
        out.append((n & 0x7F) | (0x80 if n > 0x7F else 0))
        n >>= 7
        if not n:
            return bytes(out)


async def _read_varint(r) -> int:
    value = 0
    for i in range(5):
        b = (await r.readexactly(1))[0]
        value |= (b & 0x7F) << (7 * i)
        if not b & 0x80:
            return value
    raise ValueError("bad varint")


async def ping(port: int, timeout: float = 3) -> dict | None:
    """{'online': n, 'max': n}, or None if nothing sensible answers."""
    writer = None
    try:
        async with asyncio.timeout(timeout):
            r, writer = await asyncio.open_connection("127.0.0.1", port)
            hello = b"\x00" + varint(767) + b"\x09127.0.0.1" + port.to_bytes(2) + b"\x01"
            writer.write(varint(len(hello)) + hello + b"\x01\x00")
            await writer.drain()
            await _read_varint(r)
            if await _read_varint(r) != 0:
                return None
            size = await _read_varint(r)
            if size > 1 << 20:
                return None
            players = json.loads(await r.readexactly(size))["players"]
            return {"online": int(players["online"]), "max": int(players["max"])}
    except (OSError, TimeoutError, ValueError, KeyError, TypeError, asyncio.IncompleteReadError):
        return None
    finally:
        if writer:
            writer.close()
