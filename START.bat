@echo off
chcp 65001 >nul
title QUIZORA - تشغيل الخوادم
cd /d "%~dp0"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_quizora.ps1"
if errorlevel 1 (
    pause
    exit /b 1
)

start "" "https://quizora.online/"
