@echo off
chcp 65001 >nul
title QUIZORA - تشغيل الخوادم والربط العام
echo ========================================================
echo        QUIZORA - تشغيل خوادم المنصة والربط العام
echo ========================================================
echo.

cd /d "%~dp0"

echo [1/4] فحص وإيقاف أي عمليات سابقة...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8700" ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8080" ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a >nul 2>&1
)
taskkill /F /IM ngrok.exe >nul 2>&1
taskkill /F /IM cloudflared.exe >nul 2>&1

echo [2/4] بدء تشغيل محرك الباك إند المركزي - المنفذ 8700...
start /B "QUIZORA Backend" python backend\server.py > backend.log 2>&1

ping 127.0.0.1 -n 3 >nul

echo [3/4] بدء تشغيل خادم الويب - المنفذ 8080...
start /B "QUIZORA Web" php -S 127.0.0.1:8080 -t public > web.log 2>&1

ping 127.0.0.1 -n 2 >nul

echo [4/4] بدء نفق ngrok برابطك الثابت...
if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\ngrok.exe" (
    start /B "QUIZORA Tunnel" "%LOCALAPPDATA%\Microsoft\WinGet\Links\ngrok.exe" http 8700 --url https://imprudent-written-stool.ngrok-free.dev > tunnel.log 2>&1
) else (
    start /B "QUIZORA Tunnel" ngrok http 8700 --url https://imprudent-written-stool.ngrok-free.dev > tunnel.log 2>&1
)

ping 127.0.0.1 -n 3 >nul

echo.
echo ========================================================
echo   تم تشغيل QUIZORA بنجاح والربط مكتمل!
echo   - رابط الموقع العام:  https://quizora.movb.workers.dev
echo   - رابط النفق الثابت:  https://imprudent-written-stool.ngrok-free.dev
echo   - الواجهة المحلية:   http://127.0.0.1:8080/
echo   - لوحة الإدارة:      http://127.0.0.1:8080/admin
echo   - محرك الباك إند:    http://127.0.0.1:8700/
echo ========================================================
echo.

start "" "http://127.0.0.1:8080/"

ping 127.0.0.1 -n 4 >nul
