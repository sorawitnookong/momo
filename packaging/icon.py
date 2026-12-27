"""Draws build/momo.ico, the same block as on the web page."""

from pathlib import Path

from PIL import Image, ImageDraw


def draw(size: int = 256) -> Image.Image:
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


Path("build").mkdir(exist_ok=True)
draw().save("build/momo.ico", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
