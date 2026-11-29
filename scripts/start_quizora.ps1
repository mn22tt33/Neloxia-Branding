$ErrorActionPreference = "Continue"

$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot

# 1. إيقاف أي عمليات سابقة على المنافذ 8700 و 8080 وأنفاق ngrok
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

$ngrokExe = "$env:LOCALAPPDATA\Microsoft\WinGet\Links\ngrok.exe"
if (-not (Test-Path $ngrokExe)) {
    $ngrokCmd = Get-Command "ngrok.exe" -ErrorAction SilentlyContinue
    $ngrokExe = if ($ngrokCmd) { $ngrokCmd.Source } else { "ngrok" }
}

# 3. تشغيل محرك الباك إند المركزي
Write-Host "[2/4] تشغيل محرك الباك إند المركزي (Port 8700)..." -ForegroundColor Cyan
Start-Process -FilePath $pythonExe -ArgumentList "backend\server.py" -WorkingDirectory $projectRoot -RedirectStandardOutput "$projectRoot\backend.log" -RedirectStandardError "$projectRoot\backend_err.log" -WindowStyle Hidden

# 4. تشغيل ngrok باستخدام بيانات الاعتماد المحلية
Write-Host "[3/4] تشغيل نفق ngrok..." -ForegroundColor Cyan
$ngrokLog = "$projectRoot\tunnel.log"
$ngrokErrorLog = "$projectRoot\tunnel_err.log"
Start-Process -FilePath $ngrokExe -ArgumentList @("http", "8700", "--log=stdout") -WorkingDirectory $projectRoot -RedirectStandardOutput $ngrokLog -RedirectStandardError $ngrokErrorLog -WindowStyle Hidden

$tunnelUrl = ""
for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Seconds 1
    try {
        $ngrokStatus = Invoke-RestMethod -Uri "http://127.0.0.1:4040/api/tunnels" -TimeoutSec 2
        $tunnel = $ngrokStatus.tunnels |
            Where-Object { $_.proto -eq "https" -and $_.config.addr -match ":8700(?:/|$)" } |
            Select-Object -First 1
        if ($tunnel -and $tunnel.public_url -match '^https://') {
            $tunnelUrl = $tunnel.public_url.TrimEnd("/")
            break
        }
    } catch {}
}

if ($tunnelUrl) {
    $statusData = @{ "enabled" = $true }
    $statusSource = "$projectRoot\.local-run\site_status.json"
    if (-not (Test-Path $statusSource)) {
        $statusSource = "$projectRoot\public\site_status.json"
    }
    if (Test-Path $statusSource) {
        try {
            $savedStatus = Get-Content -LiteralPath $statusSource -Raw | ConvertFrom-Json
            foreach ($property in $savedStatus.PSObject.Properties) {
                $statusData[$property.Name] = $property.Value
            }
        } catch {
            Write-Warning "تعذّرت قراءة حالة الموقع السابقة؛ سيتم استخدام الحالة الافتراضية المفتوحة."
        }
    }
    $statusData["tunnel"] = $tunnelUrl
    $statusData["version"] = "2.4.13"
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    foreach ($statusPath in @("$projectRoot\.local-run\site_status.json", "$projectRoot\public\site_status.json")) {
        $statusDirectory = Split-Path -Parent $statusPath
        if (-not (Test-Path $statusDirectory)) {
            New-Item -ItemType Directory -Path $statusDirectory -Force | Out-Null
        }
        [System.IO.File]::WriteAllText($statusPath, ($statusData | ConvertTo-Json -Depth 10), $utf8NoBom)
    }
    Write-Host "رابط الموقع العام الحالي: $tunnelUrl" -ForegroundColor Green
} else {
    Write-Warning "لم يظهر رابط ngrok خلال 60 ثانية. تأكد من إعداد التوكن محليًا ومن توفر حصة الحساب؛ راجع tunnel_err.log."
}

# 5. تشغيل خادم الويب والواجهات
Write-Host "[4/4] تشغيل خادم الويب والواجهات (Port 8080)..." -ForegroundColor Cyan
Start-Process -FilePath $phpExe -ArgumentList "-S 127.0.0.1:8080 -t public" -WorkingDirectory $projectRoot -RedirectStandardOutput "$projectRoot\web.log" -RedirectStandardError "$projectRoot\web_err.log" -WindowStyle Hidden

# 6. التحقق من جاهزية الخوادم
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

if ($backendReady -and $webReady) {
    Write-Host ""
    Write-Host "========================================================" -ForegroundColor Green
    Write-Host "  تم تشغيل جميع خوادم QUIZORA بنجاح وجاهزة للعمل!" -ForegroundColor Green
    Write-Host "  - الواجهة المحلية:  http://127.0.0.1:8080/" -ForegroundColor White
    Write-Host "  - لوحة الإدارة:     http://127.0.0.1:8080/admin" -ForegroundColor White
    Write-Host "  - الباك إند:        http://127.0.0.1:8700/" -ForegroundColor White
    if ($tunnelUrl) {
        Write-Host "  - رابط الموقع العام: $tunnelUrl" -ForegroundColor Green
    }
    Write-Host "========================================================" -ForegroundColor Green
    if ($tunnelUrl) { Start-Process $tunnelUrl } else { Start-Process "http://127.0.0.1:8080/" }
} else {
    Write-Host ""
    Write-Host "[تنبيه] جارٍ فتح الموقع في المتصفح..." -ForegroundColor Yellow
    Start-Process "http://127.0.0.1:8080/"
}
