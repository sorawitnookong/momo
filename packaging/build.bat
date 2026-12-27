@echo off
rem Builds dist\Momo.exe
cd /d %~dp0..
uv run python -c "from momo.tray import draw; draw().save('build/momo.ico', sizes=[(16,16),(32,32),(48,48),(256,256)])" || (mkdir build & uv run python -c "from momo.tray import draw; draw().save('build/momo.ico', sizes=[(16,16),(32,32),(48,48),(256,256)])")
uv run pyinstaller --noconfirm --clean --onefile --windowed --name Momo --icon %cd%\build\momo.ico --add-data "%cd%\src\momo\web;momo/web" --collect-submodules uvicorn --hidden-import pystray._win32 --distpath dist --workpath build --specpath build packaging\entry.py
