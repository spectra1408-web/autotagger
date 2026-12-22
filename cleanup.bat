@echo off
chcp 65001 >nul
cd /d "%~dp0"
set DST=backup\cleanup_20261222
if not exist "%DST%" mkdir "%DST%"

move "auto_tagger.py.bak-20261221-211630" "%DST%\" >nul
move "auto_tagger3.py.txt" "%DST%\" >nul
move "auto_tagger4.py.txt" "%DST%\" >nul
move "auto_tagger5.py.txt" "%DST%\" >nul
move "bp_patch6.py.txt" "%DST%\" >nul
move "bp_patch7.py.txt" "%DST%\" >nul
move "bp_patch8.py.txt" "%DST%\" >nul
move "bp_probe.py" "%DST%\" >nul
move "bp_test.py" "%DST%\" >nul
move "bp_test.bat.txt" "%DST%\" >nul
move "bp_lookup.bat.txt" "%DST%\" >nul
move "bp_token.py.txt" "%DST%\" >nul
move "set_file_dates.py.txt" "%DST%\" >nul

if exist "__pycache__" rmdir /s /q "__pycache__"

echo.
echo Чистка завершена. Старьё лежит в %DST%
echo Проверка живости: python bp_token.py
pause
