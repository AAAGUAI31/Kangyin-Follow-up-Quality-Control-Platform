$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $project
if ($env:FOLLOWUP_STARTUP_CHECK -eq '1') { Write-Host 'Launcher OK'; exit 0 }
$env:HTTP_BIND = '127.0.0.1'

if (-not (Test-Path -LiteralPath '.env')) {
    throw '缺少 .env，请先从 .env.example 复制并设置密码。'
}

$dockerDesktop = 'C:\Program Files\Docker\Docker\Docker Desktop.exe'
function Test-DockerEngine {
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = 'docker.exe'
    $info.Arguments = 'info --format {{.ServerVersion}}'
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $process = [System.Diagnostics.Process]::Start($info)
    try {
        if (-not $process.WaitForExit(8000)) { $process.Kill(); return $false }
        return $process.ExitCode -eq 0
    } finally { $process.Dispose() }
}
$dockerReady = Test-DockerEngine
if (-not $dockerReady) {
    if (-not (Test-Path -LiteralPath $dockerDesktop)) { throw '未找到 Docker Desktop。' }
    if (-not (Get-Process -Name 'Docker Desktop' -ErrorAction SilentlyContinue)) {
        Write-Host '正在启动 Docker Desktop…'
        Start-Process -FilePath $dockerDesktop -WindowStyle Hidden
    } else {
        Write-Host 'Docker Desktop 已运行，但 Linux 引擎未响应，正在重启…'
        docker desktop restart
        if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop 重启失败，请查看桌面程序中的错误提示。' }
    }
    Write-Host '正在等待 Docker Linux 引擎就绪…'
    $deadline = (Get-Date).AddMinutes(3)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 5
        if (Test-DockerEngine) { $dockerReady = $true; break }
    }
    if (-not $dockerReady) { throw 'Docker Linux 引擎在 3 分钟内未就绪。请打开 Docker Desktop 查看报错，再重新运行一键启动.cmd。' }
}

Write-Host '正在启动本地随访服务…'
docker compose --env-file .env -f infrastructure/compose.yaml -f infrastructure/compose.local-https.yaml up -d --build
if ($LASTEXITCODE -ne 0) { throw 'Docker Compose 启动失败。' }
docker compose --env-file .env -f infrastructure/compose.yaml -f infrastructure/compose.local-https.yaml up -d --force-recreate nginx
if ($LASTEXITCODE -ne 0) { throw 'Nginx 重启失败。' }

$ready = $false
for ($attempt = 0; $attempt -lt 24; $attempt++) {
    try {
        $response = Invoke-WebRequest -Uri 'http://127.0.0.1:8082/api/v1/health' -UseBasicParsing -TimeoutSec 3
        if ($response.StatusCode -eq 200) { $ready = $true; break }
    } catch {}
    Start-Sleep -Seconds 5
}
if (-not $ready) { throw '本地服务未通过健康检查。' }

if (Test-Path -LiteralPath (Join-Path $project 'data\real-patient-data.marker')) {
    throw '数据库已导入真实患者名单，匿名 Quick Tunnel 已禁用。本地服务已启动，请使用 http://localhost:8082/ 。'
}

$cloudflared = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
if (-not $cloudflared) { throw '未找到 cloudflared，请先安装 Cloudflare Tunnel 客户端。' }
$quickDir = Join-Path $project 'data\quick-tunnel'
New-Item -ItemType Directory -Force -Path $quickDir | Out-Null
$quickConfig = Join-Path $quickDir 'config.yml'
Set-Content -LiteralPath $quickConfig -Value '{}' -Encoding ascii
$urlFile = Join-Path $quickDir 'url.txt'
if (Test-Path -LiteralPath $urlFile) { Remove-Item -LiteralPath $urlFile }

Write-Host '本机医护端：http://localhost:8082/staff/'
Write-Host '正在建立 Cloudflare Quick Tunnel；请保持此窗口打开。按 Ctrl+C 停止 Tunnel。'
$ErrorActionPreference = 'Continue'
& $cloudflared --config $quickConfig tunnel --url http://localhost:8082 2>&1 | ForEach-Object {
    $line = [string]$_
    Write-Host $line
    if ($line -match 'https://[a-z0-9-]+\.trycloudflare\.com') {
        $url = $Matches[0]
        Set-Content -LiteralPath $urlFile -Value $url -Encoding ascii
        Write-Host "医护端：$url/staff/" -ForegroundColor Green
        Write-Host "管理端：$url/admin/" -ForegroundColor Green
    }
}
