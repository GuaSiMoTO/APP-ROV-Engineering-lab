# Instala ROV Engineering Lab como servicio de Windows con WinSW
# (https://github.com/winsw/winsw).
#
# Requisitos:
#   - backend\.venv creado e instalado (ver README.md).
#   - Interfaz compilada (frontend\dist).
#   - WinSW-x64.exe (v2.12) descargado en esta carpeta.
#
# Uso, en una consola de PowerShell abierta como administrador:
#   powershell -ExecutionPolicy Bypass -File scripts\servicio\instalar-servicio.ps1 `
#       -Datos D:\rovlab-data -CopiaExterna \\NAS\copias\rovlab -AbrirFirewall
#
# Con -SoloGenerar solo escribe rovlab-service.xml, para revisarlo; no instala nada ni
# necesita permisos de administrador.
param(
    [string]$Datos = "C:\rovlab-data",
    [int]$Puerto = 8080,
    [string]$CopiaExterna = "",
    [string]$WinSW = (Join-Path $PSScriptRoot "WinSW-x64.exe"),
    [switch]$AbrirFirewall,
    [switch]$SoloGenerar
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$rovlab = Join-Path $root "backend\.venv\Scripts\rovlab.exe"
$dist = Join-Path $root "frontend\dist"
$serviceExe = Join-Path $PSScriptRoot "rovlab-service.exe"
$serviceXml = Join-Path $PSScriptRoot "rovlab-service.xml"

function Stop-WithError([string]$message) {
    Write-Host $message -ForegroundColor Red
    exit 1
}

if (-not (Test-Path $rovlab)) {
    Stop-WithError "No existe $rovlab. Crea el entorno del backend (ver README.md)."
}
if (-not (Test-Path (Join-Path $dist "index.html"))) {
    Stop-WithError "No está compilada la interfaz: cd frontend; npm ci; npm run build"
}
if ($root.StartsWith($env:USERPROFILE, [System.StringComparison]::OrdinalIgnoreCase)) {
    Write-Host ("Aviso: el código está en tu carpeta de usuario ($root). El servicio funciona, " +
        "pero es preferible una carpeta fija como C:\rovlab.") -ForegroundColor Yellow
}

$logs = [System.IO.Path]::Combine($Datos, "logs")   # Join-Path exige que la unidad exista
function ConvertTo-XmlText([string]$text) { [System.Security.SecurityElement]::Escape($text) }
$arguments = "serve --host 0.0.0.0 --puerto $Puerto --datos `"$Datos`""
if ($CopiaExterna) { $arguments += " --copia-externa `"$CopiaExterna`"" }
$x = @{
    Datos = ConvertTo-XmlText $Datos
    Rovlab = ConvertTo-XmlText $rovlab
    Arguments = ConvertTo-XmlText $arguments
    Root = ConvertTo-XmlText $root
    Dist = ConvertTo-XmlText $dist
    Logs = ConvertTo-XmlText $logs
}

$xml = @"
<!-- Generado por instalar-servicio.ps1; vuelve a ejecutarlo en lugar de editarlo. -->
<service>
  <id>rovlab</id>
  <name>ROV Engineering Lab</name>
  <description>Equilibrado hidrostático de ROV (web en el puerto $Puerto). Datos en $($x.Datos).</description>
  <executable>$($x.Rovlab)</executable>
  <arguments>$($x.Arguments)</arguments>
  <workingdirectory>$($x.Root)</workingdirectory>
  <env name="PYTHONIOENCODING" value="utf-8" />
  <env name="ROVLAB_FRONTEND_DIR" value="$($x.Dist)" />
  <startmode>Automatic</startmode>
  <delayedAutoStart>true</delayedAutoStart>
  <stoptimeout>20 sec</stoptimeout>
  <onfailure action="restart" delay="10 sec" />
  <onfailure action="restart" delay="60 sec" />
  <resetfailure>1 hour</resetfailure>
  <logpath>$($x.Logs)</logpath>
  <log mode="roll-by-size">
    <sizeThreshold>10240</sizeThreshold>
    <keepFiles>8</keepFiles>
  </log>
</service>
"@
[System.IO.File]::WriteAllText($serviceXml, $xml, (New-Object System.Text.UTF8Encoding $false))
Write-Host "Configuración escrita en $serviceXml"
if ($SoloGenerar) { exit 0 }

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Stop-WithError "Hay que ejecutarlo como administrador (clic derecho en PowerShell > Ejecutar como administrador)."
}
if (-not (Test-Path $WinSW)) {
    Stop-WithError ("Falta WinSW. Descarga WinSW-x64.exe (versión 2.12) de " +
        "https://github.com/winsw/winsw/releases y déjalo en $PSScriptRoot")
}

New-Item -ItemType Directory -Force -Path $Datos, $logs | Out-Null
Copy-Item $WinSW $serviceExe -Force   # WinSW usa el XML con su mismo nombre

if (Get-Service -Name rovlab -ErrorAction SilentlyContinue) {
    Write-Host "El servicio ya existe: se reinstala con la configuración nueva."
    & $serviceExe stop | Out-Host
    & $serviceExe uninstall | Out-Host
}
& $serviceExe install | Out-Host
if ($LASTEXITCODE -ne 0) { Stop-WithError "No se ha podido instalar el servicio." }

if ($AbrirFirewall) {
    if (-not (Get-NetFirewallRule -DisplayName "ROV Engineering Lab" -ErrorAction SilentlyContinue)) {
        New-NetFirewallRule -DisplayName "ROV Engineering Lab" -Direction Inbound -Protocol TCP `
            -LocalPort $Puerto -Action Allow -Profile Domain, Private | Out-Null
        Write-Host "Regla de firewall creada (puerto $Puerto, redes privadas y de dominio)."
    }
}

& $serviceExe start | Out-Host
Start-Sleep -Seconds 5
try {
    $health = Invoke-RestMethod "http://127.0.0.1:$Puerto/api/v1/health" -TimeoutSec 10
    Write-Host "Servicio en marcha: motor $($health.engine_version). Abre http://$($env:COMPUTERNAME):$Puerto" -ForegroundColor Green
}
catch {
    Write-Host "El servicio no responde todavía. Revisa el registro en $logs" -ForegroundColor Yellow
}
