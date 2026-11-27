@echo off
title QUIZORA Launcher
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_quizora.ps1"
if %ERRORLEVEL% neq 0 pause
