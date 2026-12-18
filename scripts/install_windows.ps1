# Reproducible MINDER install for Windows 11. Does not download local models.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
py -3.12 -m venv .venv
if (-not $?) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe setup.py
Write-Host "Listo. Arranca con: .\.venv\Scripts\python.exe main.py"
