# HeronIDP scheduled backup (DEMO). Creates an encrypted database dump and an encrypted
# document-vault backup. Both use HERON_BACKUP_KEY from .env (demo-only key).
#
# Output folder (outside the source tree): C:\HeronIDP_Secure_Backups\scheduled
# Refuses to write anything unencrypted.
$ErrorActionPreference = "Stop"
# pg_dump and pg_restore are called by name from the backup code.
$PgBin = "C:\Program Files\PostgreSQL\18\bin"
if (Test-Path $PgBin) { $env:PATH = "$PgBin;" + $env:PATH }
$Project = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Project
$Python = Join-Path $Project ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) { throw "Python environment missing: $Python" }

$Root = "C:\HeronIDP_Secure_Backups\scheduled"
$DbDir = Join-Path $Root "db"
$VaultDir = Join-Path $Root "vault"
New-Item -ItemType Directory -Force $DbDir, $VaultDir | Out-Null

& $Python scripts\db_backup.py --dir $DbDir --keep 14
if ($LASTEXITCODE -ne 0) { throw "Database backup failed with exit code $LASTEXITCODE" }

& $Python scripts\backup_documents.py --src heron_storage_objects --src data\vault --src heronidp_case_files --dest $VaultDir --keep 14 --require-key
if ($LASTEXITCODE -ne 0) { throw "Vault backup failed with exit code $LASTEXITCODE" }

Write-Output ("Backup completed: " + (Get-Date -Format s))
