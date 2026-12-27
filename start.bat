@echo off
cd /d %~dp0
uv run momo %*
if errorlevel 1 pause
