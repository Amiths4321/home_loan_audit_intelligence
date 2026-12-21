param(
    [Parameter(Mandatory=$true)]
    [ValidateSet("API","Streamlit","Worker")]
    [string]$Service
)

$ErrorActionPreference = "Stop"
$Project = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Project

$Python = Join-Path $Project ".venv\Scripts\python.exe"
if (!(Test-Path $Python)) { throw "Python environment missing." }

$LogDir = Join-Path $Project "logs\windows"
New-Item -ItemType Directory -Force $LogDir | Out-Null

$Variables = @(
    "SECRET_KEY","HERON_DATA_KEY","HERON_AUTH_BASE",
    "HERON_REDIRECT_URI","HERON_API_BASE","HERONIDP_DEMO_ALL_CASES_USER","HERONIDP_DEMO_ALLOW_ALL_CASES",
    "REQUESTS_CA_BUNDLE","CELERY_BROKER_URL",
    "CELERY_RESULT_BACKEND"
)

foreach ($Name in $Variables) {
    $Value = [Environment]::GetEnvironmentVariable($Name,"User")
    if (![string]::IsNullOrWhiteSpace($Value)) {
        [Environment]::SetEnvironmentVariable($Name,$Value,"Process")
    }
}

$env:APP_ENV = "production"
$env:AUTH_MODE = "keycloak"
$env:HERONIDP_DEV_MODE = "1"; $env:HERON_NEW_UI = "1"; $env:ENVIRONMENT = "development"; $env:APP_ENV = "development"; $env:HERON_ENV = "development"
$env:HERON_NEW_UI = "1"; $env:ENVIRONMENT = "development"; $env:APP_ENV = "development"; $env:HERON_ENV = "development"

if ($Service -eq "API") {
    $Arguments = @("-m","uvicorn","src.api.main:app","--host","127.0.0.1","--port","8001")
}
elseif ($Service -eq "Streamlit") {
    $Arguments = @(
        "-m","streamlit","run",".\app_v3_themed.py",
        "--server.address","localhost",
        "--server.port","8503",
        "--server.sslCertFile",".\certs\heronidp-local.pem",
        "--server.sslKeyFile",".\certs\heronidp-local-key.pem"
    )
}
else {
    $Arguments = @(
        "-m","celery","-A","src.workers.celery_app:celery_app",
        "worker","--loglevel=INFO","--pool=solo"
    )
}

while ($true) {
    if ($Service -eq "API") {
        $Busy = [bool](Get-NetTCPConnection -LocalPort 8001 -State Listen -ErrorAction SilentlyContinue)
    }
    elseif ($Service -eq "Streamlit") {
        $Busy = [bool](Get-NetTCPConnection -LocalPort 8503 -State Listen -ErrorAction SilentlyContinue)
    }
    else {
        $Busy = [bool](Get-CimInstance Win32_Process | Where-Object {
            $_.CommandLine -match 'src\.workers\.celery_app:celery_app'
        })
    }

    if ($Busy) {
        Start-Sleep -Seconds 10
        continue
    }

    $Stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $StdOut = Join-Path $LogDir "$($Service.ToLower())-$Stamp.out.log"
    $StdErr = Join-Path $LogDir "$($Service.ToLower())-$Stamp.err.log"

    "Starting $Service at $(Get-Date -Format o)" | Add-Content (Join-Path $LogDir "supervisor.log")

    try {
        $Process = Start-Process -FilePath $Python `
            -ArgumentList $Arguments `
            -WorkingDirectory $Project `
            -RedirectStandardOutput $StdOut `
            -RedirectStandardError $StdErr `
            -PassThru -Wait

        "Service $Service exited with code $($Process.ExitCode) at $(Get-Date -Format o)" |
            Add-Content (Join-Path $LogDir "supervisor.log")
    }
    catch {
        "Service $Service launch error at $(Get-Date -Format o): $($_.Exception.Message)" |
            Add-Content (Join-Path $LogDir "supervisor.log")
    }

    Start-Sleep -Seconds 15
}
