# Un solo comando en Windows:  .\run.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host ">> Creé .env: completá OPENAI_API_KEY y volvé a ejecutar."; exit 1 }
if (-not (Select-String -Path .env -Pattern '^OPENAI_API_KEY=.+' -Quiet)) { Write-Host ">> Falta OPENAI_API_KEY en .env"; exit 1 }
if (Get-Command docker -ErrorAction SilentlyContinue) { docker compose up --build; exit $LASTEXITCODE }
if (-not (Test-Path .venv)) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install -q -e .
Write-Host ">> API en http://localhost:8000/docs"
& .\.venv\Scripts\python.exe -m uvicorn intelligence.api.main:app --host 0.0.0.0 --port 8000
