"""The icon by the clock. Closing Momo there saves and stops every server first."""

import threading
import time
import webbrowser

import pystray
from PIL import Image, ImageDraw


def draw(size: int = 256) -> Image.Image:
    """The same block as the web page."""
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


def run_tray(web, thread: threading.Thread, url: str, open_now: bool) -> None:
    def close(icon, _):
        icon.title = "Momo กำลังเซฟและปิดเซิร์ฟ..."
        web.should_exit = True

    icon = pystray.Icon("momo", draw(64), "Momo", pystray.Menu(
        pystray.MenuItem("เปิดหน้า Momo", lambda: webbrowser.open(url), default=True),
        pystray.MenuItem("เซฟแล้วปิด Momo", close)))

    def follow():
        while thread.is_alive() and not web.started:
            time.sleep(0.1)
        if thread.is_alive() and open_now:
            webbrowser.open(url)
        thread.join()
        icon.stop()

    threading.Thread(target=follow, daemon=True).start()
    icon.run()
