$ErrorActionPreference = "SilentlyContinue"

Write-Host "========================================================" -ForegroundColor Yellow
Write-Host "       QUIZORA - جارٍ إيقاف جميع الخوادم والأنفاق" -ForegroundColor Yellow
Write-Host "========================================================" -ForegroundColor Yellow

$ports = @(8700, 8080)
foreach ($p in $ports) {
    $conns = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        try { Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue } catch {}
    }
}

Get-Process -Name "ngrok", "cloudflared" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

Start-Sleep -Seconds 1

Write-Host "========================================================" -ForegroundColor Green
Write-Host "  تم إيقاف جميع خوادم وأنفاق QUIZORA بنجاح." -ForegroundColor Green
Write-Host "========================================================" -ForegroundColor Green
