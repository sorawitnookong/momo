import asyncio
import socket
import sys
import time
from pathlib import Path

import pytest

from momo.server import DONE, Server, ServerError

FAKE = str(Path(__file__).with_name("fake_server.py"))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def make(tmp_path):
    (tmp_path / "files").mkdir()
    record = {"id": "a", "name": "Test", "kind": "vanilla", "version": "1", "java": 21, "ram_mb": 1024,
              "port": free_port(), "rcon_port": free_port(), "rcon_password": "pw", "created": 0}
    made = []

    def build(delay=0):
        # the real interpreter, not the venv launcher, which would be a second process
        argv = [sys._base_executable, FAKE, f"rcon={record['rcon_port']}", "password=pw", f"delay={delay}"]
        s = Server(record, tmp_path, lambda r: argv)
        made.append(s)
        return s

    yield build
    for s in made:
        if s._proc:
            try:
                s._proc.kill()
            except Exception:
                pass


async def until(s, state, seconds=10):
    end = time.monotonic() + seconds
    while s.state != state:
        assert time.monotonic() < end, f"stuck in {s.state}: {s.tail()}"
        await asyncio.sleep(0.05)


def run(coro):
    asyncio.run(coro)


def test_start_command_stop(make):
    async def go():
        s = make()
        s.start()
        assert s.state == "starting"
        await until(s, "online")
        with pytest.raises(ServerError):
            s.start()
        await s.command("say hi")
        await asyncio.sleep(0.6)
        assert any("ran say hi" in line for line in s.tail())
        await s.stop()
        assert s.state == "stopping"
        await until(s, "offline")
        assert not (s.folder / "run.json").exists()
    run(go())


def test_stop_from_inside_the_game_is_not_a_crash(make):
    async def go():
        s = make()
        s.start()
        await until(s, "online")
        s._write("stop")
        await until(s, "offline")
    run(go())


def test_sudden_exit_is_a_crash_and_can_start_again(make):
    async def go():
        s = make()
        s.start()
        await until(s, "online")
        s._write("die")
        await until(s, "crashed")
        assert s.reason
        s.start()
        await until(s, "online")
        s.kill()
        await until(s, "offline")
    run(go())


def test_stop_while_starting_ends_offline(make):
    async def go():
        s = make(delay=1)
        seen = []
        s.on_change = lambda: seen.append(s.state)
        s.start()
        await asyncio.sleep(0.3)
        await s.stop()
        await until(s, "offline")
        assert "online" not in seen
    run(go())


def test_restart(make):
    async def go():
        s = make()
        s.start()
        await until(s, "online")
        first = s._proc.pid
        await s.restart()
        await until(s, "starting")
        await until(s, "online")
        assert s._proc.pid != first
        await s.stop()
        await until(s, "offline")
    run(go())


def test_busy_port_is_explained(make):
    async def go():
        s = make()
        with socket.socket() as other:
            other.bind(("0.0.0.0", s.record["port"]))
            other.listen()
            with pytest.raises(ServerError, match="port"):
                s.start()
        assert s.state == "offline"
    run(go())


def test_new_momo_adopts_and_stops_over_rcon(make):
    async def go():
        old = make()
        old.start()
        await until(old, "online")
        old.forget()
        old._popen.stdin.close()  # what the server sees when Momo dies
        new = make()
        assert new.adopt()
        assert new.state == "online"
        await new.command("say again")
        await asyncio.sleep(0.6)
        assert any("ran say again" in line for line in new.tail())
        await new.stop()
        await until(new, "offline")
    run(go())


def test_adopt_ignores_a_reused_pid(make):
    from momo.config import write_json
    import os
    s = make()
    write_json(s.folder / "run.json", {"pid": os.getpid(), "created": 1})
    assert not s.adopt()
    assert s.state == "offline"


def test_chat_cannot_fake_the_ready_line():
    assert DONE.match('[12:00:00] [Server thread/INFO] [minecraft/DedicatedServer]: Done (3.21s)! For help, type "help"')
    assert not DONE.match("[12:00:00] [Server thread/INFO]: <Bob> x]: Done (3.21s)!")


def test_events(make):
    async def go():
        s, told = make(), []
        s.on_event = lambda sid, kind, text: told.append(kind)
        s.start()
        await until(s, "online")
        s._write("die")
        await until(s, "crashed")
        assert told == ["online", "crashed"]
        (s.folder / "console.log").write_text(
            "[1:1:1] [Server thread/INFO]: Kumo joined the game\n[1:1:1] [Server thread/INFO]: <Bob> Kumo left the game\n"
            "[1:1:1] [Server thread/INFO]: Kumo left the game\n")
        s._reset_tail()
        s._read()
        assert told[2:] == ["joined", "left"]
    run(go())
