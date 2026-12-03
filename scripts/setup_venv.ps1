# Launcher Windows PowerShell (activa .venv al terminar).
# Uso obligatorio con dot-source:
#   . .\scripts\setup_venv.ps1
$ErrorActionPreference = "Stop"
$Engine = Join-Path $PSScriptRoot "setup_venv.py"
$Activate = Join-Path (Split-Path -Parent $PSScriptRoot) ".venv\Scripts\Activate.ps1"
$env:SETUP_ACTIVATE = "1"

function Write-Setup([string]$Mark, [string]$Message) {
    Write-Host "[setup] $Mark $Message"
}

if (-not (Test-Path $Engine)) {
    Write-Setup "✗" "No se encontro $Engine"
    return
}

function Find-Bootstrap {
    if (Get-Command py -ErrorAction SilentlyContinue) { return @{ Exe = "py"; Args = @("-3") } }
    if (Get-Command python -ErrorAction SilentlyContinue) { return @{ Exe = "python"; Args = @() } }
    if (Get-Command python3 -ErrorAction SilentlyContinue) { return @{ Exe = "python3"; Args = @() } }
    return $null
}

$bootstrap = Find-Bootstrap
if ($null -eq $bootstrap) {
    Write-Setup "·" "No hay Python en PATH. Intentando winget..."
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Setup "✗" "Instala Python 3.12+ desde https://www.python.org/downloads/"
        return
    }
    & winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    $bootstrap = Find-Bootstrap
    if ($null -eq $bootstrap) {
        Write-Setup "✗" "Python instalado, pero no visible. Reabre la terminal."
        return
    }
}

Write-Setup "·" "Arrancando engine con $($bootstrap.Exe)"
& $bootstrap.Exe @($bootstrap.Args + @($Engine))
if ($LASTEXITCODE -ne 0) {
    Write-Setup "✗" "setup_venv.py fallo"
    return
}

if (-not (Test-Path $Activate)) {
    Write-Setup "✗" "No se encontro $Activate"
    return
}
. $Activate
Write-Setup "✓" "venv activo ($((Get-Command python).Source))"
