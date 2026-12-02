@echo off
cd /d "%~dp0"
python m2036c_gui.py
if errorlevel 1 pause
