# Para y elimina el servicio de Windows de ROV Engineering Lab. No toca la carpeta de datos.
# Uso (como administrador): powershell -ExecutionPolicy Bypass -File scripts\servicio\desinstalar-servicio.ps1
$ErrorActionPreference = "Stop"
$serviceExe = Join-Path $PSScriptRoot "rovlab-service.exe"
if (-not (Test-Path $serviceExe)) {
    Write-Host "No está instalado (no existe $serviceExe)." -ForegroundColor Yellow
    exit 0
}
& $serviceExe stop | Out-Host
& $serviceExe uninstall | Out-Host
Write-Host "Servicio eliminado. Los datos y las copias siguen en su carpeta." -ForegroundColor Green
