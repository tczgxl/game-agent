param(
    [string]$Sts2AiRoot = "",
    [string]$GodotExe = "",
    [string]$PythonExe = "",
    [string]$BaseUrl = "http://127.0.0.1:15526",
    [int]$McpPort = 15526,
    [ValidateSet("http", "pipe", "pipe-binary")]
    [string]$Transport = "http",
    [string]$CharacterId = "IRONCLAD",
    [string]$Seed = "",
    [switch]$StopExistingGodot,
    [string[]]$GodotExtraArgs = @(),
    [string[]]$PythonExtraArgs = @()
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($Sts2AiRoot)) {
    $repoRootCandidate = Join-Path $PSScriptRoot "..\..\.."
    $desktopCandidate = Join-Path $PSScriptRoot "..\..\..\..\sts2-ai-main\STS2AI"
    $inRepoCandidate = Join-Path $repoRootCandidate "STS2AI"
    $candidates = @(
        $env:STS2AI_ROOT,
        $desktopCandidate,
        $inRepoCandidate
    )
    foreach ($candidate in $candidates) {
        if ([string]::IsNullOrWhiteSpace($candidate)) {
            continue
        }
        if (Test-Path -LiteralPath $candidate) {
            $Sts2AiRoot = $candidate
            break
        }
    }
}

if ([string]::IsNullOrWhiteSpace($Sts2AiRoot)) {
    throw "Could not determine STS2AI root. Set -Sts2AiRoot explicitly or define STS2AI_ROOT."
}

if ([string]::IsNullOrWhiteSpace($GodotExe)) {
    $defaultGameExe = "C:\Program Files (x86)\Steam\steamapps\common\Slay the Spire 2\SlayTheSpire2.exe"
    if (Test-Path -LiteralPath $defaultGameExe) {
        $GodotExe = $defaultGameExe
    }
}

$resolvedRoot = Resolve-Path -LiteralPath $Sts2AiRoot -ErrorAction Stop | Select-Object -ExpandProperty Path
$spectateScript = Join-Path $resolvedRoot "Python\scripts\spectate.ps1"

if (-not (Test-Path -LiteralPath $spectateScript)) {
    throw "Could not find spectate.ps1 under $resolvedRoot"
}

$invokeArgs = @{
    McpPort     = [int]$McpPort
    BaseUrl     = [string]$BaseUrl
    Transport   = [string]$Transport
    CharacterId = [string]$CharacterId
}

if ($StopExistingGodot) {
    $invokeArgs.StopExistingGodot = $true
}
if (-not [string]::IsNullOrWhiteSpace($GodotExe)) {
    $invokeArgs.GodotExe = [string]$GodotExe
}
if (-not [string]::IsNullOrWhiteSpace($PythonExe)) {
    $invokeArgs.PythonExe = [string]$PythonExe
}
if (-not [string]::IsNullOrWhiteSpace($Seed)) {
    $invokeArgs.Seed = [string]$Seed
}

$cleanGodotExtraArgs = @(
    $GodotExtraArgs | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) } | ForEach-Object { [string]$_ }
)
if ($cleanGodotExtraArgs.Count -gt 0) {
    $invokeArgs.GodotExtraArgs = $cleanGodotExtraArgs
}

$cleanPythonExtraArgs = @(
    $PythonExtraArgs | Where-Object { -not [string]::IsNullOrWhiteSpace([string]$_) } | ForEach-Object { [string]$_ }
)
if ($cleanPythonExtraArgs.Count -gt 0) {
    $invokeArgs.PythonExtraArgs = $cleanPythonExtraArgs
}

Write-Host "Launching upstream spectate flow..." -ForegroundColor Cyan
Write-Host "STS2AI Root : $resolvedRoot"
Write-Host "Spectate PS1: $spectateScript"
Write-Host "BaseUrl     : $BaseUrl"
Write-Host "McpPort     : $McpPort"
Write-Host "Transport   : $Transport"

& $spectateScript @invokeArgs
