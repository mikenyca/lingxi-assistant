$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location $repoRoot

Write-Host ''
Write-Host '====================================' -ForegroundColor Cyan
Write-Host '         Lingxi One-Click Launcher' -ForegroundColor Cyan
Write-Host '====================================' -ForegroundColor Cyan
Write-Host ''

$qwenKey = Read-Host 'Enter DashScope/Qwen API Key'
if ([string]::IsNullOrWhiteSpace($qwenKey)) {
    Write-Host ''
    Write-Host 'DashScope/Qwen API Key cannot be empty.' -ForegroundColor Red
    Read-Host 'Press Enter to exit'
    exit 1
}

$amapKey = Read-Host 'Enter AMap Web Service Key'
if ([string]::IsNullOrWhiteSpace($amapKey)) {
    Write-Host ''
    Write-Host 'AMap Web Service Key cannot be empty.' -ForegroundColor Red
    Read-Host 'Press Enter to exit'
    exit 1
}

$dataKey = Read-Host 'Enter LINGXI_DATA_KEY for encrypted user storage'
if ([string]::IsNullOrWhiteSpace($dataKey)) {
    Write-Host ''
    Write-Host 'LINGXI_DATA_KEY cannot be empty.' -ForegroundColor Red
    Read-Host 'Press Enter to exit'
    exit 1
}

$tavilyKey = Read-Host 'Enter TAVILY_API_KEY for real-time web search'
if ([string]::IsNullOrWhiteSpace($tavilyKey)) {
    Write-Host ''
    Write-Host 'TAVILY_API_KEY cannot be empty.' -ForegroundColor Red
    Read-Host 'Press Enter to exit'
    exit 1
}

$env:QWEN_API_KEY = $qwenKey.Trim()
$env:AMAP_WEB_API_KEY = $amapKey.Trim()
$env:LINGXI_DATA_KEY = $dataKey.Trim()
$env:TAVILY_API_KEY = $tavilyKey.Trim()

Write-Host ''
Write-Host 'Starting Lingxi service...' -ForegroundColor Yellow
Write-Host ''

$venvDir = Join-Path $repoRoot '.venv'
$venvPython = Join-Path $venvDir 'Scripts\python.exe'
$requirementsPath = Join-Path $repoRoot 'requirements.txt'
$mainPath = Join-Path $repoRoot 'main.py'
$runnerExe = $null
$runnerArgs = @()

if (-not (Get-Command python -ErrorAction SilentlyContinue) -and -not (Get-Command py -ErrorAction SilentlyContinue)) {
    Write-Host 'Python was not found. Please install Python and add it to PATH.' -ForegroundColor Red
    Read-Host 'Press Enter to exit'
    exit 1
}

$bootstrapExe = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
    $bootstrapExe = 'py'
    $runnerArgs = @('-3')
} else {
    $bootstrapExe = 'python'
}

if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host 'Creating virtual environment...' -ForegroundColor Yellow
    & $bootstrapExe @runnerArgs -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Failed to create the virtual environment.' -ForegroundColor Red
        Read-Host 'Press Enter to exit'
        exit 1
    }
}

if (Test-Path -LiteralPath $venvPython) {
    $runnerExe = $venvPython
    $runnerArgs = @()
} else {
    Write-Host 'Virtual environment python was not found. Falling back to the available Python interpreter.' -ForegroundColor Yellow
    $runnerExe = $bootstrapExe
}

Write-Host 'Checking dependencies...' -ForegroundColor Yellow
$depsReady = $false
try {
    & $runnerExe @runnerArgs -c "import bcrypt, cryptography, edge_tts, fastapi, jwt, multipart, numpy, PIL, ultralytics, uvicorn, cv2" | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $depsReady = $true
    }
} catch {
    $depsReady = $false
}

if (-not $depsReady) {
    Write-Host 'Installing requirements...' -ForegroundColor Yellow
    & $runnerExe @runnerArgs -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Failed to upgrade pip.' -ForegroundColor Red
        Read-Host 'Press Enter to exit'
        exit 1
    }

    & $runnerExe @runnerArgs -m pip install -r $requirementsPath
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'Failed to install requirements.' -ForegroundColor Red
        Read-Host 'Press Enter to exit'
        exit 1
    }
}

try {
    & $runnerExe @runnerArgs -c "import bcrypt, cryptography, edge_tts, fastapi, jwt, multipart, numpy, PIL, ultralytics, uvicorn, cv2" | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw 'Dependency check failed.'
    }
} catch {
    Write-Host 'Dependencies are still missing after installation.' -ForegroundColor Red
    Read-Host 'Press Enter to exit'
    exit 1
}

Write-Host 'Launching app...' -ForegroundColor Yellow
& $runnerExe @runnerArgs $mainPath
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Lingxi exited with an error. Please review the output above.' -ForegroundColor Red
    Read-Host 'Press Enter to exit'
    exit 1
}

$exitCode = $LASTEXITCODE
Write-Host ''
Write-Host ('Service exited with code: {0}' -f $exitCode) -ForegroundColor Cyan
Read-Host 'Press Enter to exit'
exit $exitCode
