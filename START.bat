@echo off
chcp 65001 >nul
title QUIZORA - تشغيل الخوادم (Cloudflare Permanent Tunnel)
echo ========================================================
echo        QUIZORA - تشغيل المنصة الرسمية (نفق دائم بلا حدود)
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

echo [3/4] بدء تشغيل خادم الويب المحلي - المنفذ 8080...
start /B "QUIZORA Web" php -S 127.0.0.1:8080 -t public > web.log 2>&1

ping 127.0.0.1 -n 2 >nul

echo [4/4] تشغيل نفق Cloudflare الدائم (api.quizora.online)...
set CF_EXE="%ProgramFiles(x86)%\cloudflared\cloudflared.exe"
if not exist %CF_EXE% set CF_EXE=cloudflared.exe
start /B "QUIZORA Cloudflare Tunnel" %CF_EXE% tunnel run --token eyJhIjoiNGVmZTRjODg2YzhiYThiNmYxMDkzOWU0ZTJhNmEzMjkiLCJ0IjoiMmM1M2UyZjYtZTVjMS00ODZiLTg3MmEtNWYzOGE1MmFiOWY5IiwicyI6Ik1qUXdaV0UxWmpBdE16YzBOaTAwTm1NNUxXSTBaV1F0WlRWaU9XUmpPV0pqWXpRMCJ9 > tunnel.log 2>&1

ping 127.0.0.1 -n 3 >nul

echo.
echo ========================================================
echo   تم تشغيل QUIZORA بنجاح - المنظومة الرسمية الدائمة!
echo   - الدومين الرسمي:    https://quizora.online/
echo   - رابط الباك إند:    https://api.quizora.online/
echo   - لوحة الإدارة:      http://127.0.0.1:8080/admin
echo   - الواجهة المحلية:   http://127.0.0.1:8080/
echo   - المحرك المركزي:    http://127.0.0.1:8700/
echo ========================================================
echo.

start "" "https://quizora.online/"

ping 127.0.0.1 -n 4 >nul
