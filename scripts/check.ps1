# Comprobaciones de calidad del backend: lint, formato, tipos y pruebas.
# Uso (desde la raíz del repo):  powershell -ExecutionPolicy Bypass -File scripts\check.ps1
$ErrorActionPreference = "Stop"
$backend = Join-Path $PSScriptRoot "..\backend"
$venv = Join-Path $backend ".venv\Scripts"

if (-not (Test-Path (Join-Path $venv "python.exe"))) {
    Write-Host "No existe backend\.venv. Créalo primero (ver README.md)." -ForegroundColor Red
    exit 1
}

Push-Location $backend
try {
    $steps = @(
        @("ruff (lint)",    "$venv\ruff.exe",    @("check", ".")),
        @("ruff (formato)", "$venv\ruff.exe",    @("format", "--check", ".")),
        @("pyright",        "$venv\pyright.exe", @()),
        @("pytest",         "$venv\python.exe",  @("-m", "pytest", "-q"))
    )
    $failed = @()
    foreach ($step in $steps) {
        Write-Host "`n== $($step[0]) ==" -ForegroundColor Cyan
        & $step[1] @($step[2])
        if ($LASTEXITCODE -ne 0) { $failed += $step[0] }
    }
    if ($failed.Count -gt 0) {
        Write-Host "`nFALLAN: $($failed -join ', ')" -ForegroundColor Red
        exit 1
    }
    Write-Host "`nTodo correcto." -ForegroundColor Green
}
finally {
    Pop-Location
}
