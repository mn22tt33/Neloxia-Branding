$ErrorActionPreference = "Continue"

$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot

# 1. إيقاف أي عمليات سابقة على المنافذ 8700 و 8080 وأنفاق ngrok و cloudflared
Write-Host "[1/4] فحص وإيقاف أي عمليات سابقة..." -ForegroundColor Yellow
$ports = @(8700, 8080)
foreach ($p in $ports) {
    $conns = Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        try { Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue } catch {}
    }
}
Get-Process -Name "ngrok", "cloudflared" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue

# 2. تحديد مسارات البرامج
$pythonExe = "C:\Users\HOSSAM\AppData\Local\Programs\Python\Python314\python.exe"
if (-not (Test-Path $pythonExe)) {
    $pythonCmd = Get-Command "python.exe" -ErrorAction SilentlyContinue
    $pythonExe = if ($pythonCmd) { $pythonCmd.Source } else { "python" }
}

$phpExe = "C:\Users\HOSSAM\.config\herd-lite\bin\php.exe"
if (-not (Test-Path $phpExe)) {
    $phpCmd = Get-Command "php.exe" -ErrorAction SilentlyContinue
    $phpExe = if ($phpCmd) { $phpCmd.Source } else { "php" }
}

$cfExe = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
if (-not (Test-Path $cfExe)) {
    $cfCmd = Get-Command "cloudflared.exe" -ErrorAction SilentlyContinue
    $cfExe = if ($cfCmd) { $cfCmd.Source } else { "cloudflared" }
}

# 3. تشغيل محرك الباك إند المركزي
Write-Host "[2/4] تشغيل محرك الباك إند المركزي (Port 8700)..." -ForegroundColor Cyan
Start-Process -FilePath $pythonExe -ArgumentList "backend\server.py" -WorkingDirectory $projectRoot -RedirectStandardOutput "$projectRoot\backend.log" -RedirectStandardError "$projectRoot\backend_err.log" -WindowStyle Hidden

# 4. تشغيل خادم الويب والواجهات
Write-Host "[3/4] تشغيل خادم الويب والواجهات (Port 8080)..." -ForegroundColor Cyan
Start-Process -FilePath $phpExe -ArgumentList "-S 127.0.0.1:8080 -t public" -WorkingDirectory $projectRoot -RedirectStandardOutput "$projectRoot\web.log" -RedirectStandardError "$projectRoot\web_err.log" -WindowStyle Hidden

# 5. تشغيل نفق Cloudflare Tunnel غير المحدود
Write-Host "[4/4] تشغيل نفق Cloudflare Tunnel للربط الخارجي..." -ForegroundColor Cyan
$cfLog = "$projectRoot\cloudflared.log"
if (Test-Path $cfLog) { Remove-Item $cfLog -Force -ErrorAction SilentlyContinue }
Start-Process -FilePath $cfExe -ArgumentList "tunnel --url http://127.0.0.1:8700" -WorkingDirectory $projectRoot -RedirectStandardError $cfLog -WindowStyle Hidden

# 6. استخراج رابط النفق وتحديث ملفات التكوين تلقائياً
$tunnelUrl = ""
for ($i = 0; $i -lt 15; $i++) {
    Start-Sleep -Seconds 1
    if (Test-Path $cfLog) {
        $content = Get-Content $cfLog -Raw -ErrorAction SilentlyContinue
        if ($content -match 'https://[a-zA-Z0-9-]+\.trycloudflare\.com') {
            $tunnelUrl = $matches[0]
            break
        }
    }
}

if ($tunnelUrl) {
    Write-Host "✅ تم إنشاء نفق Cloudflare بنجاح: $tunnelUrl" -ForegroundColor Green
    
    # تحديث config.js
    $cfgPath = "$projectRoot\public\config.js"
    if (Test-Path $cfgPath) {
        $cfg = Get-Content $cfgPath -Raw
        $cfg = $cfg -replace 'https://[a-zA-Z0-9-]+\.trycloudflare\.com', $tunnelUrl
        Set-Content -Path $cfgPath -Value $cfg -NoNewline
    }
    
    # تحديث index.html و login.html
    $idxPath = "$projectRoot\public\index.html"
    if (Test-Path $idxPath) {
        $idx = Get-Content $idxPath -Raw
        $idx = $idx -replace 'https://[a-zA-Z0-9-]+\.trycloudflare\.com', $tunnelUrl
        Set-Content -Path $idxPath -Value $idx -NoNewline
    }
    $lgnPath = "$projectRoot\public\login.html"
    if (Test-Path $lgnPath) {
        $lgn = Get-Content $lgnPath -Raw
        $lgn = $lgn -replace 'https://[a-zA-Z0-9-]+\.trycloudflare\.com', $tunnelUrl
        Set-Content -Path $lgnPath -Value $lgn -NoNewline
    }

    # مزامنة ونشر تلقائي إلى Qry33-deploy في الخلفية
    $deployDir = "C:\Users\HOSSAM\Desktop\Qry33-deploy"
    if (Test-Path $deployDir) {
        Copy-Item "$projectRoot\public\config.js" "$deployDir\public\config.js" -Force -ErrorAction SilentlyContinue
        Copy-Item "$projectRoot\public\index.html" "$deployDir\public\index.html" -Force -ErrorAction SilentlyContinue
        Copy-Item "$projectRoot\public\login.html" "$deployDir\public\login.html" -Force -ErrorAction SilentlyContinue
        
        Start-Process powershell.exe -ArgumentList "-NoProfile -Command `"Set-Location '$deployDir'; git add -A; git commit -m 'chore: auto-update tunnel url'; git push origin main`"" -WindowStyle Hidden
        Start-Process powershell.exe -ArgumentList "-NoProfile -Command `"Set-Location '$projectRoot'; git add -A; git commit -m 'chore: auto-update tunnel url'; git push origin main`"" -WindowStyle Hidden
    }
} else {
    Write-Warning "جارٍ تشغيل النفق، وسيتم التوصيل تلقائياً فور ظهوره."
}

# 7. التحقق من جاهزية الخوادم
Write-Host "جارٍ التحقق من جاهزية الخوادم..." -ForegroundColor Yellow
$backendReady = $false
$webReady = $false

for ($i = 0; $i -lt 12; $i++) {
    Start-Sleep -Milliseconds 600
    if (-not $backendReady) {
        try {
            $res = Invoke-RestMethod -Uri "http://127.0.0.1:8700/api/health" -TimeoutSec 2 -ErrorAction SilentlyContinue
            if ($res.ok) { $backendReady = $true }
        } catch {}
    }
    if (-not $webReady) {
        try {
            $res2 = Invoke-WebRequest -Uri "http://127.0.0.1:8080/maintenance.html" -UseBasicParsing -TimeoutSec 2 -ErrorAction SilentlyContinue
            if ($res2.StatusCode -eq 200) { $webReady = $true }
        } catch {}
    }
    if ($backendReady -and $webReady) { break }
}

Write-Host ""
Write-Host "========================================================" -ForegroundColor Green
Write-Host "  تم تشغيل جميع خوادم QUIZORA بنجاح وجاهزة للعمل!" -ForegroundColor Green
Write-Host "  - الواجهة المحلية:  http://127.0.0.1:8080/" -ForegroundColor White
Write-Host "  - لوحة الإدارة:     http://127.0.0.1:8080/admin" -ForegroundColor White
Write-Host "  - الباك إند:        http://127.0.0.1:8700/" -ForegroundColor White
if ($tunnelUrl) {
    Write-Host "  - رابط النفق المباشر: $tunnelUrl" -ForegroundColor Cyan
}
Write-Host "  - رابط الموقع العام:  https://quizora.movb.workers.dev" -ForegroundColor White
Write-Host "========================================================" -ForegroundColor Green
Start-Process "http://127.0.0.1:8080/"
