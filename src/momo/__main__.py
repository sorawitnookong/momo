"""Starts Momo: the web server, plus a tray icon to open or close it."""

import argparse
import ctypes
import logging
import logging.handlers
import threading
import webbrowser

import uvicorn

from . import config
from .api import create_app
from .manager import AlreadyRunning, lock
from .server import port_free


def complain(text: str, console: bool) -> None:
    if console:
        print(text)
    else:
        ctypes.windll.user32.MessageBoxW(None, text, "Momo", 0x10)


def main() -> None:
    p = argparse.ArgumentParser(prog="momo")
    p.add_argument("--port", type=int, default=config.PORT)
    p.add_argument("--no-tray", action="store_true", help="run in this window; Ctrl+C closes Momo")
    p.add_argument("--no-browser", action="store_true")
    args = p.parse_args()
    url, home = f"http://127.0.0.1:{args.port}/", config.home()

    try:
        held = lock(home)
    except AlreadyRunning:
        if not args.no_browser:
            webbrowser.open(url)
        return

    if not port_free(args.port):
        complain(f"port {args.port} มีโปรแกรมอื่นใช้อยู่ Momo เลยเปิดไม่ได้", args.no_tray)
        raise SystemExit(1)

    handler = logging.handlers.RotatingFileHandler(home / "momo.log", maxBytes=1 << 20, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    # proxy_headers off: the client address decides who gets in, so nobody may supply their own.
    web = uvicorn.Server(uvicorn.Config(
        create_app(home), host="0.0.0.0", port=args.port, log_config=None, access_log=False,
        proxy_headers=False, server_header=False, timeout_graceful_shutdown=3))

    if args.no_tray:
        print(f"Momo: {url}")
        web.run()
    else:
        from .tray import run_tray
        thread = threading.Thread(target=web.run, name="web")
        thread.start()
        run_tray(web, thread, url, open_now=not args.no_browser)
        thread.join()
    held.close()


if __name__ == "__main__":
    main()
