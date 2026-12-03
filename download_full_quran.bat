@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo دریافت افزایشی قرآن؛ سوره‌های کامل دوباره دانلود نمی‌شوند.
py -3 scripts\download_full_quran.py
echo.
pause
