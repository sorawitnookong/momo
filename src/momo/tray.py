"""The icon by the clock: shows that Momo is running, opens its page and closes it."""

import ctypes
import logging
import threading
import webbrowser

import pystray
from PIL import Image, ImageDraw

log = logging.getLogger(__name__)
YES, ASK = 6, 0x4 | 0x20 | 0x100 | 0x10000 | 0x40000  # yes/no, "no" chosen, in front of other windows


def draw(size: int = 256) -> Image.Image:
    """The same block as on the web page."""
    k = size / 100
    img = Image.new("RGBA", (size, size))
    d = ImageDraw.Draw(img)

    def box(x, y, w, h, fill, r=0):
        d.rounded_rectangle([x * k, y * k, (x + w) * k, (y + h) * k], r * k, fill=fill)

    d.polygon([(6 * k, 26 * k), (20 * k, 8 * k), (80 * k, 8 * k), (94 * k, 26 * k)], fill="#ffd9e4")
    box(6, 25, 88, 70, "#f594b2", 7)
    box(6, 25, 88, 58, "#ffb3c8", 7)
    box(14, 62, 14, 8, "#ff86a9")
    box(72, 62, 14, 8, "#ff86a9")
    d.ellipse([30 * k, 47 * k, 40 * k, 57 * k], fill="#45206f")
    d.ellipse([60 * k, 47 * k, 70 * k, 57 * k], fill="#45206f")
    d.arc([42 * k, 56 * k, 58 * k, 70 * k], 15, 165, fill="#45206f", width=max(1, round(4 * k)))
    d.ellipse([56 * k, 2 * k, 73 * k, 12 * k], fill="#83cdaa")
    return img


def ask(text: str) -> bool:
    return ctypes.windll.user32.MessageBoxW(None, text, "Momo", ASK) == YES


def label(running: int, closing: bool) -> str:
    if closing:
        return "Momo กำลังเซฟและปิด"
    return f"Momo ทำงานอยู่ เซิร์ฟเปิด {running} ตัว" if running else "Momo ทำงานอยู่ ไม่มีเซิร์ฟเปิด"


class Tray:
    """`running` counts the servers that are on, `closing` says whether Momo is on its way out."""

    def __init__(self, url: str, running, closing, quit_momo, sure=ask):
        self.running, self.closing, self.quit_momo, self.sure = running, closing, quit_momo, sure
        self._done = threading.Event()
        self.icon = pystray.Icon("momo", draw(64), label(0, False), pystray.Menu(
            pystray.MenuItem("เปิดหน้า Momo", lambda: webbrowser.open(url), default=True),
            pystray.MenuItem("ปิด Momo", lambda: threading.Thread(target=self.quit, daemon=True).start(),
                             enabled=lambda _: not closing())))

    def quit(self) -> None:
        count = self.running()
        if not count or self.sure(f"มีเซิร์ฟเปิดอยู่ {count} ตัว จะเซฟและปิดทุกตัวก่อน แล้วค่อยปิด Momo\n\nปิดเลยไหม?"):
            self.quit_momo()

    def start(self) -> None:
        self.icon.run_detached()
        threading.Thread(target=self._keep_label, daemon=True).start()

    def _keep_label(self) -> None:
        while not self._done.wait(1):
            text = label(self.running(), self.closing())
            if text != self.icon.title:
                self.icon.title = text
                self.icon.update_menu()

    def stop(self) -> None:
        self._done.set()
        self.icon.stop()


def show(*args) -> Tray | None:
    """Momo works the same without its icon, so a failure here is only noted."""
    try:
        tray = Tray(*args)
        tray.start()
        return tray
    except Exception:
        log.exception("no tray icon")
        return None
