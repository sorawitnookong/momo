@echo off
rem Builds dist\Momo.exe
cd /d %~dp0..
uv run python packaging\icon.py
uv run pyinstaller --noconfirm --clean --onefile --windowed --name Momo --icon %cd%\build\momo.ico --add-data "%cd%\src\momo\web;momo/web" --collect-submodules uvicorn --distpath dist --workpath build --specpath build packaging\entry.py
