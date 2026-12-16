param(
    [ValidateSet('local','test','peer-test','peer-local')][string]$ProfileName = 'local',
    [switch]$NoBrowser,
    [string]$Revision,
    [switch]$Alpaca,
    [switch]$SaveAlpaca
)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$env:PYTHONUTF8 = '1'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONPATH = $null
$env:PYTHONHOME = $null
$env:PERSONALOS_PROFILE = $ProfileName
$env:PERSONALOS_RELEASE_REF = $Revision
$command = Get-Command conda.exe -ErrorAction SilentlyContinue
$candidates = @($env:CONDA_EXE)
if ($command) { $candidates += $command.Source }
$candidates += @("$env:USERPROFILE\miniforge3\Scripts\conda.exe", "$env:USERPROFILE\miniconda3\Scripts\conda.exe",
    "$env:LOCALAPPDATA\miniforge3\Scripts\conda.exe", "D:\Miniforge3\Scripts\conda.exe", "C:\ProgramData\miniforge3\Scripts\conda.exe")
$condaExe = $candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } | Select-Object -First 1
if (-not $condaExe) { throw 'Miniforge / Conda is required. See README.md.' }
$info = (& $condaExe env list --json | Out-String | ConvertFrom-Json)
if ($LASTEXITCODE -ne 0) { throw 'Cannot read Conda environments.' }
$envPath = $info.envs | Where-Object { (Split-Path $_ -Leaf) -ieq 'PersonalOS' } | Select-Object -First 1
if (-not $envPath) {
    & $condaExe env create --file (Join-Path $repo 'environment.yml') --yes
    if ($LASTEXITCODE -ne 0) { throw 'Creating PersonalOS failed.' }
}
$argsForLauncher = @((Join-Path $repo 'scripts\launch.py'), $ProfileName)
if ($NoBrowser) { $argsForLauncher += '--no-browser' }
if ($Alpaca) { $argsForLauncher += '--alpaca' }
if ($SaveAlpaca) { $argsForLauncher += '--save-alpaca' }
& $condaExe run --no-capture-output -n PersonalOS python -I @argsForLauncher
exit $LASTEXITCODE
