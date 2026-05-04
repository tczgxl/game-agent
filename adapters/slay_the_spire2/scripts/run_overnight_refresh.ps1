param(
    [string]$RepoRoot = "",
    [string]$LogPath = "",
    [switch]$ForceFullRefresh
)

$ErrorActionPreference = "Continue"

if ([string]::IsNullOrWhiteSpace($RepoRoot)) {
    $repoCandidate = Join-Path $PSScriptRoot "..\..\.."
    $RepoRoot = (Resolve-Path -LiteralPath $repoCandidate -ErrorAction Stop | Select-Object -ExpandProperty Path)
}

if ([string]::IsNullOrWhiteSpace($LogPath)) {
    $LogPath = Join-Path $RepoRoot "adapters\slay_the_spire2\runtime\run_summary\overnight_refresh\scheduled_refresh.log"
}
$statusPath = Join-Path $RepoRoot "adapters\slay_the_spire2\runtime\run_summary\overnight_refresh\latest_run_status.json"

$logDir = Split-Path -Parent $LogPath
if (-not [string]::IsNullOrWhiteSpace($logDir)) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}

function Append-Log([string]$message) {
    $timestamp = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
    Add-Content -LiteralPath $LogPath -Value ("[{0}] {1}" -f $timestamp, $message) -Encoding utf8
}

function Get-JsonlPathCoverage([string]$Path, [string[]]$KeyPath) {
    $result = [ordered]@{
        exists = $false
        total = 0
        hit = 0
        ratio = 0.0
    }
    if (-not (Test-Path -LiteralPath $Path)) {
        return $result
    }
    $result["exists"] = $true
    # JSONL includes UTF-8 (often with BOM) and non-ASCII card/enemy names.
    # Force UTF-8 decoding so ConvertFrom-Json sees valid text and schema coverage is accurate.
    $lines = Get-Content -LiteralPath $Path -Encoding utf8 -ErrorAction SilentlyContinue
    foreach ($line in $lines) {
        $text = [string]$line
        if ([string]::IsNullOrWhiteSpace($text)) {
            continue
        }
        $result["total"] = [int]$result["total"] + 1
        try {
            $payload = $text | ConvertFrom-Json -ErrorAction Stop
        }
        catch {
            continue
        }
        $cursor = $payload
        $ok = $true
        foreach ($key in $KeyPath) {
            if ($null -eq $cursor) {
                $ok = $false
                break
            }
            if ($cursor.PSObject.Properties.Name -notcontains $key) {
                $ok = $false
                break
            }
            $cursor = $cursor.$key
        }
        if ($ok) {
            $result["hit"] = [int]$result["hit"] + 1
        }
    }
    if ([int]$result["total"] -gt 0) {
        $result["ratio"] = [double]$result["hit"] / [double]$result["total"]
    }
    return $result
}

function Load-JsonObject([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) {
        return $null
    }
    try {
        $content = Get-Content -LiteralPath $Path -Raw -Encoding utf8 -ErrorAction Stop
        if ([string]::IsNullOrWhiteSpace($content)) {
            return $null
        }
        return $content | ConvertFrom-Json -ErrorAction Stop
    }
    catch {
        return $null
    }
}

function Get-NestedValue([object]$Source, [string[]]$Path, $Default = $null) {
    $cursor = $Source
    foreach ($key in $Path) {
        if ($null -eq $cursor) {
            return $Default
        }
        if ($cursor -is [hashtable]) {
            if (-not $cursor.ContainsKey($key)) {
                return $Default
            }
            $cursor = $cursor[$key]
            continue
        }
        $prop = $cursor.PSObject.Properties[$key]
        if ($null -eq $prop) {
            return $Default
        }
        $cursor = $prop.Value
    }
    if ($null -eq $cursor) {
        return $Default
    }
    return $cursor
}

function To-Double($Value, [double]$Default = 0.0) {
    if ($null -eq $Value) {
        return $Default
    }
    $parsed = 0.0
    if ([double]::TryParse([string]$Value, [ref]$parsed)) {
        return [double]$parsed
    }
    return $Default
}

function To-Int($Value, [int]$Default = 0) {
    if ($null -eq $Value) {
        return $Default
    }
    $parsed = 0
    if ([int]::TryParse([string]$Value, [ref]$parsed)) {
        return [int]$parsed
    }
    return $Default
}

function Get-RefreshSummaryPath([string]$RepoRoot, [string]$PolicyKind) {
    $normalized = [string]$PolicyKind
    if ([string]::IsNullOrWhiteSpace($normalized)) {
        $normalized = "mlp"
    }
    $mlpPath = Join-Path $RepoRoot "adapters\slay_the_spire2\runtime\candidate_policy\combat_mlp_ranker_policy_candidate_refresh_summary.json"
    $linearPath = Join-Path $RepoRoot "adapters\slay_the_spire2\runtime\candidate_policy\combat_linear_ranker_policy_candidate_refresh_summary.json"
    if ($normalized -eq "linear") {
        return $linearPath
    }
    if ($normalized -eq "mlp") {
        return $mlpPath
    }
    if (Test-Path -LiteralPath $mlpPath) {
        return $mlpPath
    }
    return $linearPath
}

function Append-OvernightMetricsHistory(
    [string]$RepoRoot,
    [datetime]$RunStart,
    [hashtable]$RunStatus,
    [string]$PolicyKind
) {
    $historyPath = Join-Path $RepoRoot "adapters\slay_the_spire2\runtime\run_summary\overnight_refresh\metrics_history.jsonl"
    $summaryPath = Get-RefreshSummaryPath -RepoRoot $RepoRoot -PolicyKind $PolicyKind
    $promotionGapPath = Join-Path $RepoRoot "adapters\slay_the_spire2\runtime\eval_report\combat_promotion_gap_report.json"

    $result = [ordered]@{
        history_path = $historyPath
        appended = $false
        refresh_summary_path = $summaryPath
        promotion_gap_report_path = $promotionGapPath
        reason = ""
    }

    $summaryInfo = Get-Item -LiteralPath $summaryPath -ErrorAction SilentlyContinue
    if ($null -eq $summaryInfo) {
        $result["reason"] = "refresh_summary_missing"
        return $result
    }
    if ($summaryInfo.LastWriteTime -lt $RunStart) {
        $result["reason"] = "refresh_summary_not_updated_this_run"
        return $result
    }

    $summary = Load-JsonObject -Path $summaryPath
    if ($null -eq $summary) {
        $result["reason"] = "refresh_summary_unreadable"
        return $result
    }
    $promotionGap = Load-JsonObject -Path $promotionGapPath

    $offlineEval = Get-NestedValue -Source $summary -Path @("offline_eval") -Default $null
    $promotionGate = Get-NestedValue -Source $summary -Path @("promotion_gate") -Default $null
    $gapSnapshot = if ($null -ne $promotionGap) {
        Get-NestedValue -Source $promotionGap -Path @("snapshot") -Default $null
    }
    else {
        $null
    }

    $captureTag = [string](Get-NestedValue -Source $promotionGate -Path @("live_capture_tag") -Default "live_coach")
    if ([string]::IsNullOrWhiteSpace($captureTag)) {
        $captureTag = "live_coach"
    }

    $record = [ordered]@{
        timestamp_utc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        run_started_at = [string]$RunStatus["started_at"]
        run_completed_at = [string]$RunStatus["completed_at"]
        mode = [string]$RunStatus["mode"]
        reason = [string]$RunStatus["reason"]
        exit_code = To-Int -Value $RunStatus["exit_code"] -Default -1
        policy_kind = [string](Get-NestedValue -Source $summary -Path @("policy_kind") -Default $PolicyKind)
        dataset_profile = [string](Get-NestedValue -Source $summary -Path @("dataset_profile") -Default "")
        offline_accuracy = To-Double -Value (Get-NestedValue -Source $offlineEval -Path @("accuracy") -Default $null)
        offline_pairwise_accuracy = To-Double -Value (Get-NestedValue -Source $offlineEval -Path @("pairwise_accuracy") -Default $null)
        offline_eval_rows = To-Int -Value (Get-NestedValue -Source $offlineEval -Path @("evaluated") -Default $null)
        live_capture_tag = $captureTag
        live_capture_accuracy = To-Double -Value (Get-NestedValue -Source $offlineEval -Path @("live_capture_accuracy") -Default $null)
        live_capture_rows = To-Int -Value (Get-NestedValue -Source $offlineEval -Path @("live_capture_rows") -Default $null)
        promotion_gate_status = [string](Get-NestedValue -Source $promotionGate -Path @("status") -Default "unknown")
        promotion_gate_reasons = @(
            Get-NestedValue -Source $promotionGate -Path @("reasons") -Default @()
        )
        queue_items = To-Int -Value (Get-NestedValue -Source $gapSnapshot -Path @("queue_items") -Default $null)
        queue_pending_items = To-Int -Value (Get-NestedValue -Source $gapSnapshot -Path @("queue_pending_items") -Default $null)
        queue_auto_ready_items = To-Int -Value (Get-NestedValue -Source $gapSnapshot -Path @("queue_auto_ready_items") -Default $null)
        refresh_summary_path = $summaryPath
        promotion_gap_report_path = if ($null -ne $promotionGap) { $promotionGapPath } else { "" }
    }

    $historyDir = Split-Path -Parent $historyPath
    if (-not [string]::IsNullOrWhiteSpace($historyDir)) {
        New-Item -ItemType Directory -Path $historyDir -Force | Out-Null
    }

    ($record | ConvertTo-Json -Depth 6 -Compress) | Add-Content -LiteralPath $historyPath -Encoding utf8
    $result["appended"] = $true
    $result["reason"] = "ok"
    return $result
}

$start = Get-Date
Append-Log "Refresh run started."

Set-Location $RepoRoot

$capturedDir = Join-Path $RepoRoot "adapters\slay_the_spire2\fixtures\captured"
$transitionDatasetPath = Join-Path $RepoRoot "adapters\slay_the_spire2\runtime\dataset\combat_transition_dataset.jsonl"
$teacherLabelsPath = Join-Path $RepoRoot "adapters\slay_the_spire2\runtime\dataset\combat_teacher_labels.jsonl"
$transitionTurnSignalCoverage = Get-JsonlPathCoverage -Path $transitionDatasetPath -KeyPath @("turn_signal", "turn_intent_class")
$teacherTurnSignalCoverage = Get-JsonlPathCoverage -Path $teacherLabelsPath -KeyPath @("metadata", "turn_signal", "turn_intent_class")
$minCoverageForFastMode = 0.95

$needsFullRefresh = $false
$fullRefreshReason = ""
if ($ForceFullRefresh) {
    $needsFullRefresh = $true
    $fullRefreshReason = "forced_by_flag"
}
elseif (-not (Test-Path -LiteralPath $transitionDatasetPath)) {
    $needsFullRefresh = $true
    $fullRefreshReason = "missing_transition_dataset"
}
elseif (-not (Test-Path -LiteralPath $teacherLabelsPath)) {
    $needsFullRefresh = $true
    $fullRefreshReason = "missing_teacher_labels"
}
elseif ([double]$transitionTurnSignalCoverage["ratio"] -lt $minCoverageForFastMode) {
    $needsFullRefresh = $true
    $fullRefreshReason = "missing_transition_turn_signal_schema"
}
elseif ([double]$teacherTurnSignalCoverage["ratio"] -lt $minCoverageForFastMode) {
    $needsFullRefresh = $true
    $fullRefreshReason = "missing_teacher_turn_signal_schema"
}
elseif (Test-Path -LiteralPath $capturedDir) {
    $latestCapture = Get-ChildItem -Path $capturedDir -Recurse -File -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTimeUtc -Descending |
        Select-Object -First 1
    $transitionInfo = Get-Item -LiteralPath $transitionDatasetPath -ErrorAction SilentlyContinue
    if ($latestCapture -and $transitionInfo -and $latestCapture.LastWriteTimeUtc -gt $transitionInfo.LastWriteTimeUtc) {
        $needsFullRefresh = $true
        $fullRefreshReason = "captured_newer_than_transition"
    }
}

$refreshArgs = @(
    "adapters/slay_the_spire2/scripts/refresh_combat_rl_pipeline.py",
    "--dataset-profile", "hybrid",
    "--policy-kind", "mlp",
    "--include-latest-label-queue",
    "--include-teacher-labels",
    "--allow-small-policy-dataset",
    "--allow-small-teacher-label-set",
    "--allow-ungated-teacher-labels",
    "--teacher-label-min-rows", "1",
    "--teacher-training-min-rows", "1",
    "--teacher-tag-min-cases", "1",
    "--teacher-tag-min-accuracy", "0.0",
    "--teacher-label-weight", "12.0",
    "--local-teacher-weight", "1.0",
    "--manual-label-weight", "12.0",
    "--encounter-pending-allowed-profile", "lagavulin_setup_window",
    "--encounter-pending-min-next-distinct-gap", "0.0",
    "--encounter-pending-max-equivalent-top-count", "2",
    "--focus-encounter", "captured_state",
    "--focus-encounter", "captured_state__captured_state",
    "--focus-encounter", "captured_state__captured_state__captured_state",
    "--focus-encounter", "captured_state__captured_state__captured_state__captured_state",
    "--focus-encounter-weight", "12.0",
    "--skip-captured-audit"
)
$policyKind = "mlp"

if ($needsFullRefresh) {
    $refreshArgs += @(
        "--rebuild-sessions-from-captured",
        "--captured-state-dir", "adapters/slay_the_spire2/fixtures/captured"
    )
    Append-Log ("Refresh mode: FULL ({0})" -f $fullRefreshReason)
}
else {
    $refreshArgs += @("--skip-transition-export", "--skip-teacher-export")
    Append-Log "Refresh mode: FAST (transition/teacher reuse)."
}

$runStatus = [ordered]@{
    started_at = $start.ToString("yyyy-MM-dd HH:mm:ss")
    mode = if ($needsFullRefresh) { "full" } else { "fast" }
    reason = if ($needsFullRefresh) { $fullRefreshReason } else { "reuse_transition_and_teacher" }
    log_path = $LogPath
    transition_turn_signal_coverage = $transitionTurnSignalCoverage
    teacher_turn_signal_coverage = $teacherTurnSignalCoverage
    min_coverage_for_fast_mode = $minCoverageForFastMode
    exit_code = $null
    elapsed_seconds = $null
    completed_at = $null
}
($runStatus | ConvertTo-Json -Depth 4) | Set-Content -LiteralPath $statusPath -Encoding utf8

& python @refreshArgs 2>&1 | Out-File -LiteralPath $LogPath -Append -Encoding utf8

$exitCode = $LASTEXITCODE
$elapsed = (Get-Date) - $start
Append-Log ("Refresh run finished with exit_code={0}, elapsed={1} sec." -f $exitCode, [math]::Round($elapsed.TotalSeconds, 1))

$runStatus["exit_code"] = $exitCode
$runStatus["elapsed_seconds"] = [math]::Round($elapsed.TotalSeconds, 1)
$runStatus["completed_at"] = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
$runStatus["after_transition_turn_signal_coverage"] = Get-JsonlPathCoverage -Path $transitionDatasetPath -KeyPath @("turn_signal", "turn_intent_class")
$runStatus["after_teacher_turn_signal_coverage"] = Get-JsonlPathCoverage -Path $teacherLabelsPath -KeyPath @("metadata", "turn_signal", "turn_intent_class")
$metricsHistoryResult = Append-OvernightMetricsHistory -RepoRoot $RepoRoot -RunStart $start -RunStatus $runStatus -PolicyKind $policyKind
$runStatus["metrics_history_path"] = [string]$metricsHistoryResult["history_path"]
$runStatus["metrics_history_appended"] = [bool]$metricsHistoryResult["appended"]
$runStatus["metrics_history_reason"] = [string]$metricsHistoryResult["reason"]
if ([bool]$metricsHistoryResult["appended"]) {
    Append-Log ("Metrics history appended: {0}" -f $runStatus["metrics_history_path"])
}
else {
    Append-Log ("Metrics history skipped: {0}" -f $runStatus["metrics_history_reason"])
}
($runStatus | ConvertTo-Json -Depth 4) | Set-Content -LiteralPath $statusPath -Encoding utf8

exit $exitCode
