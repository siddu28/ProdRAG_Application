# Run from PowerShell. Keep the terminal open during the demo.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$client = Join-Path $root 'storage/cloudflared-2026.12.2.exe'
$frontend = Join-Path $root 'frontend'
$line = Get-Content (Join-Path $root '.env') | Where-Object { $_ -match '^RAG_GMAIL_USER=' } | Select-Object -Last 1
if (!$line) { throw 'Set RAG_GMAIL_USER in the root .env first.' }
$mail = $line.Substring(15).Trim().Trim('"').Trim("'")
if ($mail -notmatch '^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]+$') { throw 'Expected one Gmail sender address.' }
if (!(Test-Path $client)) { throw 'Install the verified Cloudflare Windows client in storage first.' }
if (!(Test-Path (Join-Path $frontend '.next/BUILD_ID'))) { throw 'Build the Next.js app first.' }
if (Get-NetTCPConnection -LocalPort 3101 -State Listen -ErrorAction SilentlyContinue) {
    throw 'Port 3101 is occupied. Stop the earlier demo before retrying.'
}
$previous = @($env:ATLAS_HTTPS, $env:RAG_ENV, $env:ATLAS_BACKEND_URL, $env:LOCAL_RAG)
$web = $null
try {
    $env:ATLAS_HTTPS = 'true'
    $env:RAG_ENV = 'local'
    $env:ATLAS_BACKEND_URL = 'http://127.0.0.1:8000'
    $web = Start-Process -FilePath (Get-Command node.exe).Source -WorkingDirectory $frontend -WindowStyle Hidden -PassThru -ArgumentList 'node_modules/next/dist/bin/next start -H 127.0.0.1 -p 3101'
    $ready = $false
    for ($i=0; $i -lt 15; $i++) {
        Start-Sleep 1
        if ($web.HasExited) { throw 'The test frontend exited.' }
        try {
            $ready = (Invoke-RestMethod http://127.0.0.1:3101/api/atlas/health -TimeoutSec 4).online
        } catch { continue }
        if ($ready) { break }
    }
    if (!$ready -or $web.HasExited) { throw 'Start the original FastAPI backend and check frontend health.' }
    Write-Host 'Wait for the private demo link. Press Ctrl+C to stop.'
    Push-Location $root
    try {
        $env:LOCAL_RAG = 'true'
        & (Join-Path $root '.venv-local/Scripts/python.exe') -m tools.private_demo
    } finally { Pop-Location }
    if ($LASTEXITCODE) { throw 'Cloudflare tunnel stopped with an error.' }
} finally {
    $env:ATLAS_HTTPS, $env:RAG_ENV, $env:ATLAS_BACKEND_URL, $env:LOCAL_RAG = $previous
    if ($web -and !$web.HasExited) { Stop-Process -InputObject $web }
}
