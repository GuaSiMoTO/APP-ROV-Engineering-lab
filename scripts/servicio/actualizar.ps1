# Actualiza la instalación después de traer el código nuevo (git pull):
#   1. Para el servicio.
#   2. Reinstala el backend en su entorno.
#   3. Compila la interfaz.
#   4. Vuelve a arrancar el servicio.
# Las migraciones del esquema se aplican solas al arrancar, después de una copia de
# seguridad automática de la base de datos (tipo antes-de-migrar).
# Uso (como administrador): powershell -ExecutionPolicy Bypass -File scripts\servicio\actualizar.ps1
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$serviceExe = Join-Path $PSScriptRoot "rovlab-service.exe"
$python = Join-Path $root "backend\.venv\Scripts\python.exe"
$installed = Test-Path $serviceExe

if ($installed) {
    Write-Host "== Parando el servicio ==" -ForegroundColor Cyan
    & $serviceExe stop | Out-Host
}

Write-Host "== Backend ==" -ForegroundColor Cyan
& $python -m pip install --quiet -e (Join-Path $root "backend")
if ($LASTEXITCODE -ne 0) { throw "Ha fallado la instalación del backend" }

Write-Host "== Interfaz ==" -ForegroundColor Cyan
Push-Location (Join-Path $root "frontend")
try {
    & npm.cmd ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw "Ha fallado npm ci" }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw "Ha fallado la compilación de la interfaz" }
}
finally { Pop-Location }

if ($installed) {
    Write-Host "== Arrancando el servicio ==" -ForegroundColor Cyan
    & $serviceExe start | Out-Host
}
else {
    Write-Host "El servicio no está instalado: arranca con rovlab serve o con instalar-servicio.ps1." -ForegroundColor Yellow
}
Write-Host "Actualización terminada." -ForegroundColor Green
