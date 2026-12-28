"""Starts Momo and opens its page. An icon by the clock shows it is running; that or the page closes it."""

import argparse
import ctypes
import logging
import logging.handlers
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

from . import config
from .api import create_app
from .manager import AlreadyRunning, lock
from .server import port_free
from .tray import show


def complain(text: str) -> None:
    if sys.stdout:  # Momo.exe has no console
        print(text)
    else:
        ctypes.windll.user32.MessageBoxW(None, text, "Momo", 0x10)


def this_copy() -> dict:
    """Tells one build of Momo.exe from another."""
    return {"exe": sys.executable, "made": Path(sys.executable).stat().st_mtime}


def main() -> None:
    p = argparse.ArgumentParser(prog="momo")
    p.add_argument("--port", type=int, default=config.PORT)
    p.add_argument("--no-browser", action="store_true")
    args = p.parse_args()
    url, home = f"http://127.0.0.1:{args.port}/", config.home()

    try:
        held = lock(home)
    except AlreadyRunning:
        if config.read_json(home / "running.json") != this_copy():
            complain("มี Momo อีกตัวเปิดค้างอยู่ ตัวที่เพิ่งกดเลยยังไม่ได้เปิด\n\n"
                     "ปิดตัวเดิมก่อน (คลิกขวาที่ไอคอน Momo ข้างนาฬิกา > ปิด Momo) แล้วเปิดตัวนี้อีกครั้ง")
        elif not args.no_browser:
            webbrowser.open(url)
        return

    if not port_free(args.port):
        complain(f"port {args.port} มีโปรแกรมอื่นใช้อยู่ Momo เลยเปิดไม่ได้")
        raise SystemExit(1)

    config.write_json(home / "running.json", this_copy())
    handler = logging.handlers.RotatingFileHandler(home / "momo.log", maxBytes=1 << 20, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    # proxy_headers off: the client address decides who gets in, so nobody may supply their own.
    app = create_app(home)
    web = uvicorn.Server(uvicorn.Config(
        app, host="0.0.0.0", port=args.port, log_config=None, access_log=False,
        proxy_headers=False, server_header=False, timeout_graceful_shutdown=3))

    app.state.quit = lambda: setattr(web, "should_exit", True)

    def open_page() -> None:
        while not web.started and not web.should_exit:
            time.sleep(0.05)
        if web.started:
            webbrowser.open(url)

    if sys.stdout:
        print(f"Momo: {url}  (Ctrl+C ปิด)")
    if not args.no_browser:
        threading.Thread(target=open_page, daemon=True).start()

    def running() -> int:
        manager = getattr(app.state, "manager", None)  # not there until the web side is up
        return sum(s.running for s in list(manager.servers.values())) if manager else 0

    tray = show(url, running, lambda: web.should_exit, app.state.quit)
    try:
        web.run()
    finally:
        if tray:
            tray.stop()
    held.close()


if __name__ == "__main__":
    main()
