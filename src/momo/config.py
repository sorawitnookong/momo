"""Where Momo keeps things, and small JSON helpers."""

import json
import os
from pathlib import Path

PORT = 8780


def home() -> Path:
    custom = os.environ.get("MOMO_HOME")
    return Path(custom) if custom else Path(os.environ["LOCALAPPDATA"]) / "Momo"


def write_json(path: Path, data) -> None:
    """Replace the file in one step, so a power cut never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
