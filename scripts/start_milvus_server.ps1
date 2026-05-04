param(
    [string]$DataDir = "C:\Users\Fog\Desktop\ow\runtime_data\milvus",
    [int]$ProxyPort = 19530,
    [int]$WaitSeconds = 60
)

$exe = "C:\Users\Fog\AppData\Local\Programs\Python\Python313\Scripts\milvus-server.exe"
$logDir = Split-Path -Parent $DataDir
$stdoutLog = Join-Path $logDir "milvus-server.log"
$stderrLog = Join-Path $logDir "milvus-server.err.log"

if (-not (Test-Path $exe)) {
    throw "milvus-server.exe not found at $exe"
}

New-Item -ItemType Directory -Force -Path $DataDir | Out-Null

$listener = Get-NetTCPConnection -LocalPort $ProxyPort -ErrorAction SilentlyContinue
if ($listener) {
    Write-Host "Milvus already listening on port $ProxyPort."
    exit 0
}

Start-Process -FilePath $exe `
    -ArgumentList @(
        "--data", $DataDir,
        "--proxy-port", "$ProxyPort",
        "--log-stdout", "true"
    ) `
    -WindowStyle Hidden `
    -RedirectStandardOutput $stdoutLog `
    -RedirectStandardError $stderrLog | Out-Null

$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    $listener = Get-NetTCPConnection -LocalPort $ProxyPort -ErrorAction SilentlyContinue
    if ($listener) {
        Write-Host "Milvus is listening on port $ProxyPort."
        Write-Host "Data dir: $DataDir"
        Write-Host "Logs: $stdoutLog"
        exit 0
    }
    Start-Sleep -Seconds 1
}

throw "Timed out waiting for Milvus on port $ProxyPort."
