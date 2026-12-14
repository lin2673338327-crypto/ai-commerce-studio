@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 backend/test_recovery.py
pause
