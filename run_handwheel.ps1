$ErrorActionPreference = "Stop"

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$env:PYTHONPATH = Join-Path $PSScriptRoot "src"
$env:MPLCONFIGDIR = Join-Path $PSScriptRoot ".cache\matplotlib"

if (-not (Test-Path $python)) {
    throw "Project environment not found. Create .venv and install dependencies first."
}

& $python -m handwheel.app
