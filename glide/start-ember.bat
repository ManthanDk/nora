@echo off
cd /d %~dp0
start "" "%~dp0..\freefall\.venv\Scripts\pythonw.exe" "%~dp0ember_web.py"
