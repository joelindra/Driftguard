param([ValidateRange(1,65535)][int]$Port = 8010, [switch]$RulesOnly)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
$previousPort=$env:DRIFTGUARD_HTTP_PORT
$previousModel=$env:DRIFTGUARD_LLAMA_URL
try {
    docker info --format '{{.ServerVersion}}'
    if ($LASTEXITCODE -ne 0) { throw 'Start Docker Desktop before launching DRIFTGUARD.' }
    $env:DRIFTGUARD_HTTP_PORT = "$Port"
    foreach ($folder in 'batch','declaration','ledger') {
        [System.IO.Directory]::CreateDirectory((Join-Path $root "data\inbox\$folder")) | Out-Null
    }
    if ($RulesOnly) {
        $env:DRIFTGUARD_LLAMA_URL=''
        docker compose up -d --build --wait
    } else {
        $python=Join-Path $root '.venv\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $python)) {
            python -m venv .venv
            if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 is required to prepare the local model.' }
        }
        & $python -c 'import importlib.util,sys; sys.exit(importlib.util.find_spec("httpx") is None)'
        if ($LASTEXITCODE -ne 0) {
            & $python -m pip install -r requirements.txt
            if ($LASTEXITCODE -ne 0) { throw 'Could not install model download dependencies.' }
        }
        & $python -m scripts.setup_model
        if ($LASTEXITCODE -ne 0) { throw 'Could not verify the Qwen model.' }
        $env:DRIFTGUARD_LLAMA_URL='http://inference:8080'
        docker compose --profile ai up -d --build --wait
    }
    if ($LASTEXITCODE -ne 0) { throw 'Check the output of docker compose logs.' }
    $base="http://127.0.0.1:$Port"
    $health=Invoke-RestMethod "$base/api/health"
    if (-not $health.worker_running -or $health.version -ne '2.0.0') { throw 'Worker or API failed its readiness check.' }
    Write-Host "DRIFTGUARD v2  $base/#feeds"
    Write-Host "Agent registry  $base/#agents"
} finally {
    $env:DRIFTGUARD_HTTP_PORT=$previousPort
    $env:DRIFTGUARD_LLAMA_URL=$previousModel
    Pop-Location
}
