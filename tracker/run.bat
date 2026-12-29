@echo off
chcp 65001 >nul
cd /d "%~dp0"
python tracker.py update
start "" "%~dp0out"
pause
