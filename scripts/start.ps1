param([int]$Port = 8000, [switch]$SkipInstall, [switch]$LocalAI)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment.' }
}
if (-not $SkipInstall) {
    & '.\.venv\Scripts\python.exe' -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
    npm ci
    if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' }
}
npm run build
if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
if (Test-Path -LiteralPath '.env') {
    # Simple KEY=VALUE configuration; process variables take precedence.
    foreach ($line in Get-Content -LiteralPath '.env') {
        if ($line -match '^\s*([A-Z][A-Z0-9_]*)\s*=(.*)$') {
            $configKey = $Matches[1]
            $configValue = $Matches[2].Trim().Trim('"').Trim("'")
            if ($configValue -and -not [Environment]::GetEnvironmentVariable($configKey, 'Process')) {
                [Environment]::SetEnvironmentVariable($configKey, $configValue, 'Process')
            }
        }
    }
}
if ($LocalAI) {
    & '.\.venv\Scripts\python.exe' -m scripts.setup_model
    if ($LASTEXITCODE -ne 0) { throw 'Local model verification failed.' }
    docker compose --profile ai up -d --wait inference
    if ($LASTEXITCODE -ne 0) { throw 'Unable to start the model server. Check Docker Desktop.' }
    $env:DRIFTGUARD_LLAMA_URL = 'http://127.0.0.1:8096'
}
$env:PORT = "$Port"
Write-Host "DRIFTGUARD: http://127.0.0.1:$Port (Ctrl+C to stop)"
& '.\.venv\Scripts\python.exe' -m backend
