@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
chcp 65001 >nul
runtime\python.exe -X utf8 desk.py --manage 
if errorlevel 1 pause
