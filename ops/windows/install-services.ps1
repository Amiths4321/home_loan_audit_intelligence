# Installs HeronIDP API, Streamlit and Worker as Windows services using NSSM.
# Replaces the three Task Scheduler tasks. NSSM restarts a crashed process; Task Scheduler does not.
#
# Requires: an elevated (Administrator) PowerShell and nssm.exe on PATH or given with -Nssm.
# Default is a dry run that prints the commands. Add -Apply to install.
#
#   .\install-services.ps1                 # dry run
#   .\install-services.ps1 -Apply          # install (elevated)
#   .\install-services.ps1 -Apply -Remove  # remove services (after the Task Scheduler tasks are gone)
[CmdletBinding()]
param(
    [switch]$Apply,
    [switch]$Remove,
    [string]$Nssm = "nssm.exe"
)
$ErrorActionPreference = "Stop"
$Project = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $Project ".venv\Scripts\python.exe"
$LogDir = Join-Path $Project "logs\windows"

$Services = @(
    @{ Name = "HeronIDP-API";       Args = "-m uvicorn src.api.main:app --host 127.0.0.1 --port 8001" },
    @{ Name = "HeronIDP-Streamlit"; Args = "-m streamlit run app_v3_themed.py --server.address localhost --server.port 8503 --server.headless true" },
    @{ Name = "HeronIDP-Worker";    Args = "-m celery -A src.workers.celery_app:celery_app worker --loglevel=INFO --pool=solo" }
)

if (-not (Test-Path $Python)) { throw "Python virtual environment not found at $Python" }

if ($Apply) {
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $isAdmin) { throw "Run this script in an elevated PowerShell to install services." }
    if (-not (Get-Command $Nssm -ErrorAction SilentlyContinue)) { throw "nssm.exe not found. Pass -Nssm <path>." }
}

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

foreach ($svc in $Services) {
    if ($Remove) {
        $cmd = "$Nssm remove $($svc.Name) confirm"
    } else {
        $cmd = "$Nssm install $($svc.Name) `"$Python`" $($svc.Args)"
    }
    if (-not $Apply) { Write-Output "[dry run] $cmd"; continue }
    Invoke-Expression $cmd
    if (-not $Remove) {
        & $Nssm set $svc.Name AppDirectory $Project | Out-Null
        & $Nssm set $svc.Name AppExit Default Restart | Out-Null          # restart after any exit
        & $Nssm set $svc.Name AppRestartDelay 5000 | Out-Null
        & $Nssm set $svc.Name AppStdout (Join-Path $LogDir "$($svc.Name).out.log") | Out-Null
        & $Nssm set $svc.Name AppStderr (Join-Path $LogDir "$($svc.Name).err.log") | Out-Null
        & $Nssm set $svc.Name AppRotateFiles 1 | Out-Null
        & $Nssm set $svc.Name AppRotateBytes 10485760 | Out-Null
        & $Nssm set $svc.Name Start SERVICE_AUTO_START | Out-Null
        & $Nssm start $svc.Name | Out-Null
    }
}
if (-not $Apply) { Write-Output "Dry run only. Re-run with -Apply in an elevated PowerShell." }
