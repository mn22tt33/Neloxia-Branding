@echo off
title QUIZORA Admin
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "& { & '%~dp0scripts\start_quizora.ps1'; Start-Process 'http://127.0.0.1:8080/admin' }"
if %ERRORLEVEL% neq 0 pause
