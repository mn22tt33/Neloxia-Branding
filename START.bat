@echo off
chcp 65001 >nul
title QUIZORA - تشغيل الخوادم (نفق مجاني بلا حدود)
echo ========================================================
echo        QUIZORA - تشغيل خوادم المنصة (Cloudflare Tunnel)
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

echo [4/4] بدء النفق المجاني (Cloudflare) + تحديث الروابط تلقائيا...
start "QUIZORA Auto-Tunnel" python auto_tunnel.py

ping 127.0.0.1 -n 3 >nul

echo.
echo ========================================================
echo   تم تشغيل QUIZORA بنجاح!
echo   - النفق: Cloudflare Tunnel (مجاني بلا حدود)
echo   - الرابط يتحدث تلقائيا عند كل تشغيل
echo   - رابط الموقع العام:  https://quizora.movb.workers.dev
echo   - الواجهة المحلية:   http://127.0.0.1:8080/
echo   - لوحة الإدارة:      http://127.0.0.1:8080/admin
echo   - محرك الباك إند:    http://127.0.0.1:8700/
echo ========================================================
echo.

start "" "http://127.0.0.1:8080/"

ping 127.0.0.1 -n 4 >nul
