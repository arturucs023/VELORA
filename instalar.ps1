$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creando entorno virtual..."
    py -m venv .venv
}

Write-Host "Instalando dependencias..."
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

Write-Host ""
Write-Host ""
Write-Host "VELORA - listo."
Write-Host "  1) Guarda tu API key:  .\debrid-pelis.cmd login"
Write-Host "  2) Abre la app:         .\debrid-pelis.cmd web"
