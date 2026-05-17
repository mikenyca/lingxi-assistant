$ErrorActionPreference = "Stop"

function Import-DotEnv {
    param([string]$Path)

    if (-not (Test-Path -LiteralPath $Path)) {
        return
    }

    Get-Content -LiteralPath $Path | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) {
            return
        }
        $pair = $line.Split("=", 2)
        $key = $pair[0].Trim()
        $value = $pair[1].Trim().Trim("'").Trim('"')
        if (-not [string]::IsNullOrWhiteSpace($key) -and -not (Test-Path "Env:$key")) {
            Set-Item -Path "Env:$key" -Value $value
        }
    }
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $repoRoot

Import-DotEnv (Join-Path $repoRoot ".env")

if ([string]::IsNullOrWhiteSpace($env:OPENCLAW_AGENT_ID)) {
    $env:OPENCLAW_AGENT_ID = "indoor-exploration"
}
if ([string]::IsNullOrWhiteSpace($env:OPENCLAW_SESSION_PREFIX)) {
    $env:OPENCLAW_SESSION_PREFIX = "lingxi-explore"
}
if ([string]::IsNullOrWhiteSpace($env:OPENCLAW_GATEWAY_WS_URL)) {
    $env:OPENCLAW_GATEWAY_WS_URL = "ws://127.0.0.1:18789/gateway"
}

Write-Host ""
Write-Host "====================================" -ForegroundColor Cyan
Write-Host "   Lingxi OpenClaw Gateway Debug" -ForegroundColor Cyan
Write-Host "====================================" -ForegroundColor Cyan
Write-Host ""
Write-Host ("Agent ID: {0}" -f $env:OPENCLAW_AGENT_ID) -ForegroundColor Yellow
Write-Host ("Session Prefix: {0}" -f $env:OPENCLAW_SESSION_PREFIX) -ForegroundColor Yellow
Write-Host ("Gateway URL: {0}" -f $env:OPENCLAW_GATEWAY_WS_URL) -ForegroundColor Yellow
Write-Host ""

if (Get-Command uv -ErrorAction SilentlyContinue) {
    Write-Host "Starting local OpenClaw via uv..." -ForegroundColor Green
    & uv run openclaw start
    exit $LASTEXITCODE
}

if (Get-Command openclaw -ErrorAction SilentlyContinue) {
    Write-Host "Starting local OpenClaw via installed CLI..." -ForegroundColor Green
    & openclaw start
    exit $LASTEXITCODE
}

Write-Host "OpenClaw CLI was not found." -ForegroundColor Red
Write-Host "Install a local OpenClaw runtime first, then rerun this script." -ForegroundColor Red
Write-Host "Recommended path: install uv, clone/open your OpenClaw runtime, and run 'uv run openclaw start'." -ForegroundColor Yellow
exit 1

