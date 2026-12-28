import asyncio
import json
import sys
import zipfile
from pathlib import Path

import pytest

from momo import backup
from momo.manager import Manager
from momo.server import ServerError
from test_server import FAKE, free_port, until


@pytest.fixture
def home(tmp_path):
    world = tmp_path / "servers" / "aa" / "files" / "world"
    (world / "region").mkdir(parents=True)
    (world / "level.dat").write_text("one")
    (world / "region" / "r.0.0.mca").write_bytes(bytes(range(256)) * 5000)
    (world / "session.lock").write_text("x")
    (world.parent / "server.properties").write_text("level-name=world\n")
    (world.parent.parent / "momo.json").write_text(json.dumps({
        "id": "aa", "name": "บ้าน", "kind": "vanilla", "version": "1.21.1", "java": 21, "ram_mb": 1024, "port": free_port(),
        "rcon_port": free_port(), "rcon_password": "pw", "created": 0}), "utf-8")
    return tmp_path


def play(home, work, *extra):
    """Runs `work(m, s)` with a manager whose servers are the stand-in."""
    async def go():
        m = Manager(home, None)
        m.argv = lambda r: [sys._base_executable, FAKE, f"rcon={r['rcon_port']}", "password=pw", *extra]
        m.load()
        s = m.servers["aa"]
        try:
            await work(m, s)
        finally:
            for t in list(m._tasks.values()):
                t.cancel()
            await asyncio.gather(*m._tasks.values(), return_exceptions=True)
            if s._proc:
                s._proc.kill()
    asyncio.run(go())


async def finished(m, seconds=20):
    async with asyncio.timeout(seconds):
        while m.jobs:
            await asyncio.sleep(0.02)


def dat(home, name="world"):
    return home / "servers" / "aa" / "files" / name / "level.dat"


def test_copy_and_put_back(home):
    async def work(m, s):
        m.back_up("aa")
        assert m.view()[0]["job"]["what"] == "backup"
        for busy in (lambda: m.back_up("aa"), lambda: m.start("aa"), lambda: m.remove("aa", "บ้าน"), lambda: m.drop_backup("aa", "x")):
            with pytest.raises(ServerError, match="กำลัง"):
                busy()
        await finished(m)
        first = m.backups("aa")[0]
        with zipfile.ZipFile(home / "backups" / "aa" / f"{first['id']}.zip") as z:
            assert sorted(z.namelist()) == ["world/level.dat", "world/region/r.0.0.mca"]
        dat(home).write_text("two")
        (dat(home).parent / "later.txt").write_text("x")
        m.put_back("aa", first["id"])
        await finished(m)
        assert not m.trouble and dat(home).read_text() == "one" and not (dat(home).parent / "later.txt").exists()
        assert not (s.folder / "swap").exists()
        kept = m.backups("aa")
        assert [b["label"] for b in kept] == ["before", ""]  # the world that was there can be had back too
        m.put_back("aa", kept[0]["id"])
        await finished(m)
        assert dat(home).read_text() == "two" and (dat(home).parent / "later.txt").exists()
        assert [n["kind"] for n in m.notices.items] == ["ready"] * 3
    play(home, work)


def test_running_server_is_told_to_save_and_goes_on_saving(home):
    async def work(m, s):
        s.start()
        await until(s, "online")
        with pytest.raises(ServerError):
            m.put_back("aa", "x")
        m.back_up("aa")
        with pytest.raises(ServerError):
            await s.restart()
        await finished(m)
        await asyncio.sleep(0.6)
        ran = [line.split("ran ")[1] for line in s.tail() if "ran save" in line]
        assert ran == ["save-off", "save-all flush", "save-on"] and len(m.backups("aa")) == 1 and not m.trouble
        assert not (s.folder / "save-off").exists()
    play(home, work)


def test_saving_goes_back_on_when_the_copy_fails(home, monkeypatch):
    monkeypatch.setattr(backup, "SPARE", 1 << 60)

    async def work(m, s):
        s.start()
        await until(s, "online")
        m.back_up("aa")
        await finished(m)
        await asyncio.sleep(0.6)
        assert "พื้นที่" in m.trouble["aa"] and any("ran save-on" in line for line in s.tail())
        assert not m.backups("aa") and not list((home / "backups" / "aa").iterdir())
    play(home, work)


def test_no_copy_without_word_that_it_saved(home):
    async def work(m, s):
        s.start()
        await until(s, "online")
        m.back_up("aa")
        await finished(m)
        await asyncio.sleep(0.6)
        assert m.trouble["aa"] and not m.backups("aa") and any("ran save-on" in line for line in s.tail())
    play(home, work, "mute=1")


def test_stopping_midway_throws_the_copy_away(home, monkeypatch):
    real = backup._copy

    def slow(*a):
        import time
        time.sleep(0.8)
        real(*a)
    monkeypatch.setattr(backup, "_copy", slow)

    async def work(m, s):
        s.start()
        await until(s, "online")
        m.back_up("aa")
        await asyncio.sleep(0.5)
        await s.stop()
        await finished(m)
        await until(s, "offline")
        assert "ถูกปิด" in m.trouble["aa"] and not list((home / "backups" / "aa").iterdir()) and not (s.folder / "save-off").exists()
    play(home, work)


def test_momo_coming_back_turns_saving_on(home):
    async def work(m, s):
        s.start()
        await until(s, "online")
        (s.folder / "save-off").touch()
        s.forget()
        again = Manager(home, None)
        again.load()
        async with asyncio.timeout(10):
            while (s.folder / "save-off").exists():
                await asyncio.sleep(0.05)
        await asyncio.sleep(0.6)
        assert any("ran save-on" in line for line in again.servers["aa"].tail())
        again.servers["aa"].forget()
    play(home, work)


def test_a_damaged_copy_changes_nothing(home):
    async def work(m, s):
        m.back_up("aa")
        await finished(m)
        bid = m.backups("aa")[0]["id"]
        path = home / "backups" / "aa" / f"{bid}.zip"
        raw = bytearray(path.read_bytes())
        raw[400:900] = bytes(500)
        path.write_bytes(raw)
        dat(home).write_text("two")
        m.put_back("aa", bid)
        await finished(m)
        assert "เสีย" in m.trouble["aa"] and dat(home).read_text() == "two" and not (s.folder / "swap").exists()
    play(home, work)


def test_a_file_in_use_keeps_the_old_world(home):
    async def work(m, s):
        m.back_up("aa")
        await finished(m)
        dat(home).write_text("two")
        with open(dat(home)):
            m.put_back("aa", m.backups("aa")[0]["id"])
            await finished(m)
        assert m.trouble["aa"] and dat(home).read_text() == "two" and not (s.folder / "swap").exists()
    play(home, work)


@pytest.mark.parametrize("moved_in", [False, True])
def test_power_cut_during_the_swap(home, moved_in):
    folder = home / "servers" / "aa"
    (folder / "swap" / "old").mkdir(parents=True)
    (folder / "swap" / "undo.json").write_text(json.dumps({"level": "world", "had": ["world"]}))
    (folder / "files" / "world").rename(folder / "swap" / "old" / "world")
    if moved_in:
        (folder / "files" / "world").mkdir()
        (folder / "files" / "world" / "level.dat").write_text("half")
        (folder / "files" / "world_nether").mkdir()

    async def work(m, s):
        assert dat(home).read_text() == "one" and not (folder / "swap").exists() and not (folder / "files" / "world_nether").exists()
    play(home, work)


def test_paper_worlds_and_a_renamed_level(home):
    root = home / "servers" / "aa" / "files"
    (root / "world_nether").mkdir()
    (root / "world_nether" / "a").write_text("n")

    async def work(m, s):
        m.back_up("aa")
        await finished(m)
        (root / "server.properties").write_text("level-name=castle\n")
        m.put_back("aa", m.backups("aa")[0]["id"])
        await finished(m)
        assert dat(home, "castle").read_text() == "one" and (root / "castle_nether" / "a").read_text() == "n"
        assert dat(home).exists()  # the folder no longer in use is left alone
    play(home, work)


def test_old_copy_goes_only_after_the_new_one_is_safe(home, monkeypatch):
    async def work(m, s):
        m.back_up("aa")
        await finished(m)
        old = m.backups("aa")[0]["id"]
        with monkeypatch.context() as p:
            p.setattr(backup, "SPARE", 1 << 60)
            m.back_up("aa", old)
            await finished(m)
        assert [b["id"] for b in m.backups("aa")] == [old]
        m.back_up("aa", old)
        await finished(m)
        assert len(m.backups("aa")) == 1 and m.backups("aa")[0]["id"] != old
        for bad in ("../aa", "", old):
            with pytest.raises(ServerError):
                m.drop_backup("aa", bad)
        m.drop_backup("aa", m.backups("aa")[0]["id"])
        assert m.backups("aa") == []
    play(home, work)


def test_no_world_yet(home):
    import shutil
    shutil.rmtree(dat(home).parent)
    (dat(home).parent.parent / "server.properties").write_text("level-name=../..\n")

    async def work(m, s):
        m.back_up("aa")
        await finished(m)
        assert "ยังไม่มีแมพ" in m.trouble["aa"]
    play(home, work)


def test_a_world_that_cannot_go_back_yet_keeps_the_server_shut(home, monkeypatch):
    real, tries = Path.rename, []

    def stuck(self, target):
        if "new" in self.parts or ("old" in self.parts and len(tries) < 1):
            tries.append(self)
            raise PermissionError(13, "in use", str(self))
        return real(self, target)

    async def work(m, s):
        m.back_up("aa")
        await finished(m)
        dat(home).write_text("two")
        monkeypatch.setattr(Path, "rename", stuck)
        tries.clear()
        m.put_back("aa", m.backups("aa")[0]["id"])
        await finished(m)
        assert tries and m.trouble["aa"] and dat(home).read_text() == "two" and not (s.folder / "swap").exists()
    play(home, work)


def test_undo_waits_for_the_file(home):
    folder = home / "servers" / "aa"

    async def work(m, s):
        (folder / "swap" / "old").mkdir(parents=True)
        (folder / "swap" / "undo.json").write_text(json.dumps({"level": "world", "had": ["world"]}))
        (folder / "files" / "world").rename(folder / "swap" / "old" / "world")
        held = open(folder / "swap" / "old" / "world" / "level.dat")

        async def nothing(progress):
            return "x"
        m._job(s, "กู้คืนแมพ", nothing)
        await asyncio.sleep(0.5)
        backup.tidy(s)
        with pytest.raises(ServerError, match="กำลัง"):
            m.start("aa")
        held.close()
        await finished(m)
        assert dat(home).read_text() == "one"
    play(home, work)
