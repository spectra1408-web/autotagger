@echo off
chcp 65001 >nul
cd /d "C:\Music\script"
echo === Перенос дат (set_file_dates.py) ===
py -3 set_file_dates.py
echo.
pause
