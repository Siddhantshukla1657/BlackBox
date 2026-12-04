<#
.SYNOPSIS
    Bootstraps and runs the entire Black Box application (backend, frontend UI, PWA, and demo data).
.EXAMPLE
    .\run.ps1
    .\run.ps1 -Port 8080 -Open
    .\run.ps1 -Postgres -Reseed
#>
param(
    [int]$Port = 8000,
    [string]$HostAddr = "127.0.0.1",
    [switch]$Postgres,
    [switch]$Reseed,
    [switch]$Open
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$VenvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[1/5] Creating virtual environment and installing dependencies..."
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        uv venv .venv
        uv pip install --python $VenvPython -e ".[dev]"
    } else {
        python -m venv .venv
        & $VenvPython -m pip install --upgrade pip
        & $VenvPython -m pip install -e ".[dev]"
    }
} else {
    Write-Host "[1/5] Virtual environment ready."
}

if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Host "[2/5] Created .env from .env.example."
} else {
    Write-Host "[2/5] Environment file ready."
}

if ($Postgres) {
    Write-Host "[3/5] Starting PostgreSQL container via Docker Compose..."
    docker compose -f docker/compose.yml up -d db
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to start Docker Postgres. Ensure Docker Desktop is running or omit -Postgres to use SQLite."
    }
    if (-not $env:DATABASE_URL) {
        $env:DATABASE_URL = "postgres://blackbox:blackbox@localhost:5432/blackbox"
    }
} else {
    Write-Host "[3/5] Using configured database (SQLite by default, or DATABASE_URL from .env)."
}

Write-Host "[4/5] Applying database migrations..."
& $VenvPython manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$HasDemoEvents = & $VenvPython -c "
import os, django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings.local')
django.setup()
from apps.accounts.models import User
from apps.recorder.models import Event
u = User.objects.filter(username='demo').first()
print('yes' if (u and Event.objects.filter(user=u).exists()) else 'no')
"

if ($Reseed -or $HasDemoEvents -ne "yes") {
    Write-Host "[5/5] Seeding 90-day planted demo dataset..."
    & $VenvPython manage.py reset_demo
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host "[5/5] Demo dataset already present (pass -Reseed to refresh)."
}

$Url = "http://${HostAddr}:${Port}/"
Write-Host ""
Write-Host "Black Box is starting at $Url" -ForegroundColor Green
Write-Host "  - Click 'Try the demo' on the login page to explore 90 days of planted data immediately."
Write-Host "  - Or create your own owner account: .\.venv\Scripts\python.exe manage.py create_owner --username you --timezone Asia/Kolkata"
Write-Host ""

if ($Open) {
    Start-Job -ScriptBlock {
        param($TargetUrl)
        Start-Sleep -Seconds 2
        Start-Process $TargetUrl
    } -ArgumentList $Url | Out-Null
}

& $VenvPython manage.py runserver "${HostAddr}:${Port}"
