@echo off
title QUIZORA Stop
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop_quizora.ps1"
ping 127.0.0.1 -n 3 >nul
