# Pruebas de extremo a extremo: compila la web y la recorre en Chrome como lo haría una persona
# (alta del administrador, ROV, importación del CSV del 10inchRov, edición, versiones, comparador,
# solver, informe reproducible, ensayo, biblioteca y visor 3D).
# Arranca su propio servidor en el puerto 8097 con datos vacíos en una carpeta temporal: no toca
# rovlab-data ni el servidor del 8080. Necesita Google Chrome instalado.
# Uso (desde la raíz del repo):  powershell -ExecutionPolicy Bypass -File scripts\e2e.ps1
# Con -Ver se abre después el informe HTML de Playwright (capturas y trazas de los fallos).
param([switch]$Ver)
$ErrorActionPreference = "Stop"
$frontend = Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..")) "frontend"
Push-Location $frontend
try {
    Write-Host "== compilar la web ==" -ForegroundColor Cyan
    & npm.cmd run --silent build
    if ($LASTEXITCODE -ne 0) { exit 1 }
    Write-Host "`n== pruebas de extremo a extremo ==" -ForegroundColor Cyan
    & npx.cmd playwright test
    $code = $LASTEXITCODE
    if ($Ver) { & npx.cmd playwright show-report }
    if ($code -ne 0) {
        Write-Host "`nFALLAN pruebas de extremo a extremo. Capturas y trazas en frontend\test-results (o usa -Ver)." -ForegroundColor Red
        exit 1
    }
    Write-Host "`nTodo correcto." -ForegroundColor Green
}
finally {
    Pop-Location
}
