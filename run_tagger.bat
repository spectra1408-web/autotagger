python bp_token.py
@echo off
chcp 65001 >nul
cd /d "E:\Music\script"
echo === Автотегирование (auto_tagger.py) ===
py -3 auto_tagger.py
echo.
pause
