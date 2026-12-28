"""Reading and writing lines of server.properties the way Java does."""

import re


def key(line: str) -> str:
    m = re.match(r"\s*((?:\\.|[^\s=:\\])*)", line)
    name = re.sub(r"\\u([0-9a-fA-F]{4})", lambda u: chr(int(u[1], 16)), m[1])
    return re.sub(r"\\(.)", r"\1", name)


def value(text: str, name: str) -> str | None:
    found = None
    for line in text.splitlines():
        if not line.lstrip().startswith(("#", "!")) and key(line) == name:
            found = re.sub(r"^\s*(?:\\.|[^\s=:\\])*\s*[=:]?\s*", "", line).strip()
    return found


def ascii_only(text: str) -> str:
    units = text.encode("utf-16-be", "surrogatepass")
    codes = (int.from_bytes(units[i:i + 2]) for i in range(0, len(units), 2))
    return "".join(chr(c) if c < 127 else f"\\u{c:04x}" for c in codes)
