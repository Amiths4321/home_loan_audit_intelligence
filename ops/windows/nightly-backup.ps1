# Nightly document-vault backup with manifest verification.
# Schedule it with Task Scheduler (current user, no elevation needed):
#   schtasks /Create /TN "HeronIDP-Backup" /SC DAILY /ST 02:00 /TR "powershell -NoProfile -ExecutionPolicy Bypass -File <path>\ops\windows\nightly-backup.ps1"
$ErrorActionPreference = "Stop"
$Project = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Project
$Python = Join-Path $Project ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { $Python = "python" }
$Dest = Join-Path $Project "backups"
& $Python scripts\backup_documents.py --src heron_storage_objects --src data\vault --src heronidp_case_files --dest $Dest --keep 14
if ($LASTEXITCODE -ne 0) { throw "Backup failed with exit code $LASTEXITCODE" }
Write-Output "Backup completed: $(Get-Date -Format s)"
