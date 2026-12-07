param(
    [string]$Python,
    [int]$Year = 2026,
    [ValidateRange(1, 60)][int]$IntervalMinutes = 3,
    [int]$WorkerPid = 0,
    [string]$WorkerLog = '',
    [string]$AuditDirectory,
    [ValidateSet('local', 'test')][string]$ProfileName = 'local',
    [switch]$CheckOnly
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = (Get-Command python.exe -ErrorAction Stop).Source }
$pythonPath = (Resolve-Path -LiteralPath $Python).Path
$env:PYTHONUTF8 = '1'
$env:PYTHONNOUSERSITE = '1'
$env:PERSONALOS_PROFILE = $ProfileName
if (-not $AuditDirectory) {
    $AuditDirectory = Join-Path $env:LOCALAPPDATA "PersonalOS\papernotes-audit\watch-$ProfileName-$Year"
}
New-Item -ItemType Directory -Path $AuditDirectory -Force | Out-Null
$auditDir = (Resolve-Path -LiteralPath $AuditDirectory).Path
$statusPath = Join-Path $auditDir 'status.json'
$checksPath = Join-Path $auditDir 'checks.jsonl'
$utf8 = [Text.UTF8Encoding]::new($false)

function Read-Audit([bool]$Integrity) {
    $arguments = @('-s', 'manage.py', 'audit_papernotes_guides', '--year', $Year)
    if ($Integrity) { $arguments += '--integrity' }
    $output = & $pythonPath @arguments
    if ($LASTEXITCODE) { throw 'The PaperNotes database check failed.' }
    return ($output | ConvertFrom-Json)
}

function Find-Worker([int]$Candidate) {
    if (-not $Candidate) { return $null }
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$Candidate"
    if ($process -and $process.ExecutablePath -eq $pythonPath -and
            $process.CommandLine -match '(?:^|[\s"])manage\.py["\s]+backfill_papernotes_guides(?:\s|$)') {
        return Get-Process -Id $Candidate -ErrorAction SilentlyContinue
    }
    return $null
}

function Write-Status($Audit, [string]$State, $Worker, [string]$WorkerLog) {
    $record = [ordered]@{ checked_at = [DateTimeOffset]::Now.ToString('o'); state = $State; interval_minutes = $IntervalMinutes
        worker_pid = if ($Worker) { $Worker.Id } else { $null }; worker_log = $WorkerLog; database = $Audit }
    $json = $record | ConvertTo-Json -Depth 8 -Compress
    $tempStatus = "$statusPath.$PID.tmp"
    [IO.File]::WriteAllText($tempStatus, $json + [Environment]::NewLine, $utf8)
    Move-Item -LiteralPath $tempStatus -Destination $statusPath -Force
    [IO.File]::AppendAllText($checksPath, $json + [Environment]::NewLine, $utf8)
    Write-Output $json
}

Push-Location -LiteralPath $repo
$lock = [Threading.Mutex]::new($false, "Local\PersonalOS.PaperNotes.$ProfileName.$Year")
$ownsLock = $false
try {
    if ($CheckOnly) { Read-Audit $true | ConvertTo-Json -Depth 8 -Compress; return }
    try { $ownsLock = $lock.WaitOne(0) } catch [Threading.AbandonedMutexException] { $ownsLock = $true }
    if (-not $ownsLock) { throw 'A PaperNotes monitor for this profile and year is already running.' }

    if (Test-Path -LiteralPath $statusPath) {
        $previous = Get-Content -LiteralPath $statusPath -Encoding utf8 -Raw | ConvertFrom-Json
        if (-not $WorkerPid) { $WorkerPid = $previous.worker_pid }
        if (-not $WorkerLog) { $WorkerLog = $previous.worker_log }
    }
    $worker = Find-Worker $WorkerPid
    $lastValid = $null
    $stalledRuns = 0
    while ($true) {
        try { $audit = Read-Audit $false } catch {
            Write-Status @{ error = $_.Exception.Message } 'audit_error' $worker $workerLog
            Start-Sleep -Seconds ($IntervalMinutes * 60)
            continue
        }
        if ($audit.complete -or $audit.targets -eq 0) {
            $audit = Read-Audit $true
            $state = if ($audit.complete) { 'complete' } else { 'needs_review' }
            Write-Status $audit $state $worker $workerLog
            break
        }
        if (-not $worker -or $worker.HasExited) {
            if ($audit.valid -eq $lastValid) { $stalledRuns++ } else { $stalledRuns = 0 }
            if ($stalledRuns -ge 3) { Write-Status $audit 'needs_review' $null $workerLog; break }
            $lastValid = $audit.valid
            $stem = Join-Path $auditDir ('backfill-' + [DateTimeOffset]::Now.ToString('yyyyMMdd-HHmmss-fff'))
            $report = "$stem.json"
            $workerLog = "$stem.log"
            $arguments = @('-u', '-s', 'manage.py', 'backfill_papernotes_guides', '--year', $Year,
                           '--apply', '--report', ('"' + $report + '"'))
            $worker = Start-Process -FilePath $pythonPath -ArgumentList $arguments -WorkingDirectory $repo `
                -WindowStyle Hidden -RedirectStandardOutput $workerLog -RedirectStandardError "$stem.err.log" -PassThru
        }
        Write-Status $audit 'running' $worker $workerLog
        Start-Sleep -Seconds ($IntervalMinutes * 60)
    }
} finally {
    if ($ownsLock) { $lock.ReleaseMutex() }
    $lock.Dispose()
    Pop-Location
}
