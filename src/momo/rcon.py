"""Remote console, for when Momo has lost a server's own input or needs to hear the answer."""

import asyncio
import struct


class RconError(Exception):
    pass


async def rcon(port: int, password: str, command: str, timeout: float = 5) -> str:
    writer = None

    async def ask(kind: int, body: str):
        data = struct.pack("<ii", 7, kind) + body.encode() + b"\0\0"
        writer.write(struct.pack("<i", len(data)) + data)
        await writer.drain()
        size = struct.unpack("<i", await r.readexactly(4))[0]
        if not 10 <= size <= 1 << 16:
            raise RconError("bad reply")
        reply = await r.readexactly(size)
        return struct.unpack("<i", reply[:4])[0], reply[8:-2].decode("utf-8", "replace")

    try:
        async with asyncio.timeout(timeout):
            r, writer = await asyncio.open_connection("127.0.0.1", port)
            if (await ask(3, password))[0] == -1:
                raise RconError("wrong password")
            return (await ask(2, command))[1]
    except (OSError, TimeoutError, asyncio.IncompleteReadError) as e:
        raise RconError("no answer") from e
    finally:
        if writer:
            writer.close()
