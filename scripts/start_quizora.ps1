$ErrorActionPreference = "Stop"

$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $projectRoot
$runtimeDirectory = Join-Path $projectRoot ".local-run"
New-Item -ItemType Directory -Path $runtimeDirectory -Force | Out-Null
$runStamp = Get-Date -Format "yyyyMMdd-HHmmss"

function Get-ListenerProcess {
    param([int]$Port)

    $processIds = @(
        Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty OwningProcess -Unique
    )
    if ($processIds.Count -gt 1) {
        throw "أكثر من عملية تستمع على المنفذ $Port."
    }
    if ($processIds.Count -eq 0) { return $null }
    return Get-CimInstance Win32_Process -Filter "ProcessId = $($processIds[0])"
}

# تحديد مسارات البرامج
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

# تشغيل محرك الباك إند دون قطع أي عملية قائمة
Write-Host "[1/3] التأكد من تشغيل الباك إند (Port 8700)..." -ForegroundColor Cyan
$backendProcess = Get-ListenerProcess 8700
if ($backendProcess) {
    if ($backendProcess.Name -notmatch "^python(w)?\.exe$" -or $backendProcess.CommandLine -notmatch "backend[\\/]server\.py") {
        throw "المنفذ 8700 مستخدم من عملية غير معروفة؛ لم أوقفها."
    }
    Write-Host "الباك إند يعمل بالفعل؛ لم تتم إعادة تشغيله." -ForegroundColor Green
} else {
    $previousPort = $env:PORT
    try {
        $env:PORT = "8700"
        $backendProcess = Start-Process `
            -FilePath $pythonExe `
            -ArgumentList @("-u", "backend\server.py") `
            -WorkingDirectory $projectRoot `
            -RedirectStandardOutput (Join-Path $runtimeDirectory "backend.$runStamp.out.log") `
            -RedirectStandardError (Join-Path $runtimeDirectory "backend.$runStamp.err.log") `
            -WindowStyle Hidden `
            -PassThru
    } finally {
        if ($null -eq $previousPort) {
            Remove-Item Env:PORT -ErrorAction SilentlyContinue
        } else {
            $env:PORT = $previousPort
        }
    }
}

$backendHealth = $null
for ($i = 0; $i -lt 90; $i++) {
    try {
        $backendHealth = Invoke-RestMethod -Uri "http://127.0.0.1:8700/api/health" -TimeoutSec 3
        if ($backendHealth.ok) { break }
    } catch {}
    Start-Sleep -Seconds 1
}
if (-not $backendHealth -or -not $backendHealth.ok) {
    throw "لم يستجب الباك إند على المنفذ 8700."
}

# تشغيل مشرف نفق Cloudflare؛ يعيد تشغيل cloudflared تلقائيًا إذا توقف
Write-Host "[2/3] التأكد من تشغيل نفق Cloudflare..." -ForegroundColor Cyan
$tunnelSupervisor = Get-CimInstance Win32_Process |
    Where-Object {
        $_.Name -match "^python(w)?\.exe$" -and
        $_.CommandLine -match "run_tunnel\.py"
    } |
    Select-Object -First 1
$cloudflaredProcess = Get-CimInstance Win32_Process |
    Where-Object { $_.Name -eq "cloudflared.exe" } |
    Select-Object -First 1
if (-not $tunnelSupervisor -and -not $cloudflaredProcess) {
    Start-Process `
        -FilePath $pythonExe `
        -ArgumentList @("-u", "run_tunnel.py") `
        -WorkingDirectory $projectRoot `
        -RedirectStandardOutput (Join-Path $runtimeDirectory "cloudflare-supervisor.$runStamp.out.log") `
        -RedirectStandardError (Join-Path $runtimeDirectory "cloudflare-supervisor.$runStamp.err.log") `
        -WindowStyle Hidden
    Write-Host "تم تشغيل مشرف النفق في الخلفية." -ForegroundColor Green
} elseif ($tunnelSupervisor) {
    Write-Host "مشرف نفق Cloudflare يعمل بالفعل." -ForegroundColor Green
} else {
    Write-Warning "يوجد cloudflared يعمل دون المشرف التلقائي؛ لم أشغّل نفقًا مكررًا."
}

$cloudflareReady = $false
for ($i = 0; $i -lt 90; $i++) {
    try {
        $publicHealth = Invoke-RestMethod -Uri "https://api.quizora.online/api/health" -TimeoutSec 5
        if ($publicHealth.ok) { $cloudflareReady = $true; break }
    } catch {}
    Start-Sleep -Seconds 1
}
if ($cloudflareReady) {
    Write-Host "نفق Cloudflare متصل بالباك إند." -ForegroundColor Green
} else {
    Write-Warning "النفق يعمل في الخلفية وسيعيد المحاولة، لكن api.quizora.online لم يستجب بعد."
}

$tunnelUrl = ""
try {
    $ngrokStatus = Invoke-RestMethod -Uri "http://127.0.0.1:4040/api/tunnels" -TimeoutSec 2
    $tunnel = $ngrokStatus.tunnels |
        Where-Object { $_.proto -eq "https" -and $_.config.addr -match ":8700(?:/|$)" } |
        Select-Object -First 1
    if ($tunnel) { $tunnelUrl = $tunnel.public_url.TrimEnd("/") }
} catch {}
if (-not $tunnelUrl -and (Test-Path $ngrokExe)) {
    $ngrokProcesses = Get-CimInstance Win32_Process |
        Where-Object { $_.Name -eq "ngrok.exe" }
    if (-not $ngrokProcesses) {
        Start-Process `
            -FilePath $ngrokExe `
            -ArgumentList @("http", "8700", "--log=stdout") `
            -WorkingDirectory $projectRoot `
            -RedirectStandardOutput (Join-Path $runtimeDirectory "ngrok.$runStamp.out.log") `
            -RedirectStandardError (Join-Path $runtimeDirectory "ngrok.$runStamp.err.log") `
            -WindowStyle Hidden
    }
}
for ($i = 0; -not $tunnelUrl -and $i -lt 60; $i++) {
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
    $statusData["version"] = $backendHealth.version
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    foreach ($statusPath in @("$projectRoot\.local-run\site_status.json", "$projectRoot\public\site_status.json")) {
        $statusDirectory = Split-Path -Parent $statusPath
        if (-not (Test-Path $statusDirectory)) {
            New-Item -ItemType Directory -Path $statusDirectory -Force | Out-Null
        }
        [System.IO.File]::WriteAllText($statusPath, ($statusData | ConvertTo-Json -Depth 10), $utf8NoBom)
    }
    Write-Host "رابط الموقع العام الحالي: $tunnelUrl" -ForegroundColor Green
}

# تشغيل خادم الويب إن لم يكن يعمل بالفعل
Write-Host "[3/3] التأكد من تشغيل الواجهة المحلية (Port 8080)..." -ForegroundColor Cyan
$webProcess = Get-ListenerProcess 8080
$webReady = $false
if ($webProcess) {
    try {
        $page = Invoke-WebRequest -Uri "http://127.0.0.1:8080/admin" -UseBasicParsing -TimeoutSec 5
        $webReady = $page.StatusCode -eq 200
    } catch {}
    if (-not $webReady) {
        throw "المنفذ 8080 مستخدم بالفعل لكن لوحة الإدارة المحلية لا تستجيب؛ لم أوقف العملية."
    }
    Write-Host "خادم الويب يعمل بالفعل؛ لم تتم إعادة تشغيله." -ForegroundColor Green
} else {
    Start-Process `
        -FilePath $phpExe `
        -ArgumentList @("-S", "127.0.0.1:8080", "-t", "public") `
        -WorkingDirectory $projectRoot `
        -RedirectStandardOutput (Join-Path $runtimeDirectory "web.$runStamp.out.log") `
        -RedirectStandardError (Join-Path $runtimeDirectory "web.$runStamp.err.log") `
        -WindowStyle Hidden
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        try {
            $page = Invoke-WebRequest -Uri "http://127.0.0.1:8080/admin" -UseBasicParsing -TimeoutSec 3
            if ($page.StatusCode -eq 200) { $webReady = $true; break }
        } catch {}
    }
}

if ($backendHealth.ok -and $webReady) {
    Write-Host ""
    Write-Host "تم التأكد من تشغيل الباك إند والواجهة ونفق Cloudflare دون إيقاف أي عملية قائمة." -ForegroundColor Green
    Write-Host "لوحة الإدارة: http://127.0.0.1:8080/admin" -ForegroundColor White
    Write-Host "فحص API العام: $(if ($cloudflareReady) { 'متصل' } else { 'النفق يعيد المحاولة' })" -ForegroundColor White
} else {
    throw "تعذّر التحقق من جاهزية الواجهة المحلية."
}
