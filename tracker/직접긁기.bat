@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Chrome 창이 열립니다. "사람인지 확인" 화면이 나오면 직접 눌러 주세요. 다 받으면 저절로 닫힙니다.
python tracker.py update --show
pause
