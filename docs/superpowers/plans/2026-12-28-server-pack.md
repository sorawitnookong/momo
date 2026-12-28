# Server Pack Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn a CurseForge Server Pack zip into a Momo server, and edit server and mod config files from the page.

**Architecture:** A new `files` module owns listing, reading, saving and undoing text files of one server. A new `pack` module inspects an uploaded zip and unpacks it; `installer.install` takes an optional pack and lays it over a freshly installed loader inside staging.

**Tech Stack:** unchanged. No new dependencies (`zipfile`, `tomllib`, `json`).

**Spec:** `docs/superpowers/specs/2026-12-28-server-pack-design.md`

## Global Constraints

- Nothing from a zip is ever run. `.bat`, `.sh`, `.ps1`, `.exe`, `libraries` and `eula.txt` from a pack are not placed.
- Editable: `server.properties`, `config`, `defaultconfigs`, `kubejs`, `<level-name>/serverconfig`; UTF-8 text up to 1 MB; 10 old copies per file, kept outside `files`.
- RCON values are never sent to the page and never changed from it.
- File names and contents reach the page only through `textContent` or `value`.
- Task 3 onwards starts only after the real Raven's zip has been inspected.

## Review Focus

1. A path or junction that leads out of the server folder: refused (Task 1).
2. A file changed by a mod or Notepad while open on the page: not overwritten (Task 1).
3. Windows line endings and a missing final newline survive a save (Task 1).
4. Switching server, room or file with unsaved text: it waits as a draft, never lost silently (Task 2).
5. An upload cut off halfway: nothing left behind (Task 3).

## Tasks

### Task 1: Editing files, server side
**Files:** `src/momo/files.py`, `src/momo/api.py`, `tests/test_files.py`, `tests/test_api.py`

**Produces:**
- `files.listing(s) -> list[str]`, posix paths sorted, `server.properties` first
- `files.read(s, path) -> {"path", "text", "stamp", "undo": int}`; `stamp` is the SHA-256 of the bytes on disk
- `files.save(s, path, text, stamp, force=False) -> dict`: as `read`, or `{"warning": str}` with nothing written when JSON/TOML does not parse and `force` is false
- `files.undo(s, path, stamp) -> dict`: puts the newest old copy back and drops it
- `GET /api/servers/{sid}/files`, `GET|PUT /api/servers/{sid}/file`, `POST .../file/undo`, `POST .../folder` (loopback only)

- [x] Tests: listing scope, escapes, junctions, size and encoding, stale stamp, line endings, 10 copies, undo, syntax warning, RCON hidden and kept, port change while running refused and while stopped remembered; implement; run

### Task 2: The "ไฟล์" room
**Files:** `src/momo/web/{files.js,app.js,index.html,styles.css}`

- [x] Tab with search, list, editor, save, undo and open-folder; unsaved text waits as a draft; check at 1366 and 390 px in a browser

### Task 3: Reading a pack
**Files:** `src/momo/pack.py`, `tests/test_pack.py`

**Produces:** `pack.inspect(zip: Path) -> Found(kind, version, build, ram_mb, extra_java: bool, mods: int, size: int)` with `None` for what is unknown; `pack.unpack(zip, dest, progress)`; `pack.PackError`

- [x] Inspect the real zip; stop and return to the design if its mods are not inside
- [x] Tests: each source of the loader version, wrapper folder, escapes, symlinks, reserved and duplicate names, no jars, too little space; implement

### Task 4: Installing a pack
**Files:** `src/momo/{installer,manager,api}.py`, `tests/test_downloads.py`, `tests/test_api.py`

**Produces:** `Spec.pack: str | None`; `POST /api/packs` (raw body) `-> {"id", ...Found}`; `DELETE /api/packs/{id}`; uploads live in `home/uploads` and are cleared at start

- [x] Tests: pack files placed, properties merged, failure leaves nothing, cut-off upload leaves nothing; implement

### Task 5: Dropping a pack on the create page
**Files:** `src/momo/web/{app.js,index.html,styles.css}`

- [x] Drop zone with upload progress; fills kind, version, build and RAM; every value stays changeable; check at 1366 and 390 px

### Task 6: Real run
- [x] Raven's 0.4.4: import, reach `Done`, stop, start again, edit two files, undo one, add and turn off a mod; update `docs/STATUS.md`
