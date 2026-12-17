@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
chcp 65001 >nul
runtime\python.exe -X utf8 touch_test.py
if errorlevel 1 pause
if exist touch-report.txt start "" notepad.exe touch-report.txt
