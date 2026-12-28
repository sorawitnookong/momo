"""Makes build/momo.ico from the icon Momo shows by the clock."""

from pathlib import Path

from momo.tray import draw

Path("build").mkdir(exist_ok=True)
draw().save("build/momo.ico", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
