param(
    [Parameter(Mandatory)][ValidateSet('local','test','peer-local','peer-test')][string]$ProfileName,
    [Parameter(Mandatory)][string]$BasePython,
    [Parameter(Mandatory)][string]$RuntimePython,
    [Parameter(Mandatory)][string]$RuntimeDirectory
)

$ErrorActionPreference = 'Stop'
$port = @{ local = 8780; test = 8781; 'peer-local' = 8782; 'peer-test' = 8783 }[$ProfileName]
function Find-LocalListener {
    Get-NetTCPConnection -State Listen | Where-Object {
        $_.LocalAddress -eq '127.0.0.1' -and $_.LocalPort -eq $port
    }
}

$listeners = @(Find-LocalListener)
if ($listeners.Count -eq 0) { return }
if ($listeners.Count -ne 1) { throw "Multiple listeners found on PersonalOS port $port." }

$ownerId = $listeners[0].OwningProcess
$owner = Get-Process -Id $ownerId
# Open and retain the process handle so shutdown and waiting refer to the same instance.
$null = $owner.Handle
$process = Get-CimInstance Win32_Process -Filter "ProcessId=$ownerId"
$runtimePattern = '^' + [regex]::Escape($RuntimeDirectory) + '\\(?:test|dev)-[0-9a-f]{12}\\Scripts\\python\.exe$'
$knownPython = $process.ExecutablePath -in @($BasePython, $RuntimePython) -or
    ($ProfileName -like '*test' -and $process.ExecutablePath -match $runtimePattern)
if (-not $knownPython -or $process.CommandLine -notmatch '(?:^|[\\\s"])manage\.py"?\s+runlocal(?:\s|$)') {
    throw "Port $port is already occupied by another process (PID $ownerId)."
}

try {
    $health = Invoke-RestMethod "http://127.0.0.1:$port/health/" -TimeoutSec 3 -MaximumRedirection 0
} catch {
    if ($owner.HasExited) { return }
    throw "Cannot verify that PID $ownerId is a ready PersonalOS instance on port $port."
}
$current = @(Find-LocalListener)
if ($owner.HasExited) { return }
if ($health.service -ne 'PersonalOS' -or $health.profile -ne $ProfileName -or
    $current.Count -ne 1 -or $current[0].OwningProcess -ne $ownerId) {
    throw "Port $port does not belong to the expected PersonalOS profile ($ProfileName)."
}

try {
    $signal = [Threading.EventWaitHandle]::OpenExisting("Local\PersonalOS.RunLocal.$ownerId")
} catch [Threading.WaitHandleCannotBeOpenedException] {
    # Older releases do not support a cooperative shutdown.
    $signal = $null
}

if ($signal) {
    try { $null = $signal.Set() } finally { $signal.Dispose() }
} elseif (-not $owner.HasExited) {
    $owner.Kill()
}
if (-not $owner.WaitForExit(20000)) { throw "PersonalOS PID $ownerId did not finish stopping within 20 seconds." }
Write-Host "Stopped PersonalOS $ProfileName (PID $ownerId)."
