# Comprobaciones de calidad: backend (lint, formato, tipos, pruebas) y frontend (tipos, pruebas).
# Uso (desde la raíz del repo):  powershell -ExecutionPolicy Bypass -File scripts\check.ps1
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..")
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
$venv = Join-Path $backend ".venv\Scripts"

if (-not (Test-Path (Join-Path $venv "python.exe"))) {
    Write-Host "No existe backend\.venv. Créalo primero (ver README.md)." -ForegroundColor Red
    exit 1
}

$steps = @(
    @("ruff (lint)",    $backend, "$venv\ruff.exe",    @("check", ".")),
    @("ruff (formato)", $backend, "$venv\ruff.exe",    @("format", "--check", ".")),
    @("pyright",        $backend, "$venv\pyright.exe", @()),
    @("pytest",         $backend, "$venv\python.exe",  @("-m", "pytest", "-q"))
)
if (Test-Path (Join-Path $frontend "node_modules")) {
    $steps += , @("frontend: tipos",   $frontend, "npm.cmd", @("run", "--silent", "typecheck"))
    $steps += , @("frontend: pruebas", $frontend, "npm.cmd", @("run", "--silent", "test"))
}
else {
    Write-Host "frontend\node_modules no existe: se omiten las comprobaciones del frontend (npm install)." -ForegroundColor Yellow
}

$failed = @()
foreach ($step in $steps) {
    Write-Host "`n== $($step[0]) ==" -ForegroundColor Cyan
    Push-Location $step[1]
    try {
        & $step[2] @($step[3])
        if ($LASTEXITCODE -ne 0) { $failed += $step[0] }
    }
    finally {
        Pop-Location
    }
}
if ($failed.Count -gt 0) {
    Write-Host "`nFALLAN: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "`nTodo correcto." -ForegroundColor Green
