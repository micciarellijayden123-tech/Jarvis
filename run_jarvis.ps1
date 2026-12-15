param(
    [switch]$Status,
    [switch]$Voice,
    [switch]$Web
)

$ErrorActionPreference = "Stop"
$jarvis = Join-Path $PSScriptRoot "jarvis.py"
$webApp = Join-Path $PSScriptRoot "web_app.py"

if (-not (Test-Path $jarvis)) {
    throw "Could not find jarvis.py next to this launcher."
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv was not found. Install uv first: https://docs.astral.sh/uv/getting-started/installation/"
}

if ($Status) {
    & uv run --with anthropic python $jarvis --status
    exit $LASTEXITCODE
}

if ($Web -and -not (Test-Path $webApp)) {
    throw "Could not find web_app.py next to this launcher."
}

if (-not $env:ANTHROPIC_API_KEY) {
    $secureKey = Read-Host "Paste your Anthropic API key" -AsSecureString
    $keyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)

    try {
        $env:ANTHROPIC_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($keyPointer)
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($keyPointer)
    }
}

$arguments = @()
if ($Web) {
    $arguments += $webApp
}
elseif ($Voice) {
    $arguments += "--voice"
}

if ($Web) {
    & uv run --with flask --with anthropic python @arguments
}
else {
    & uv run --with anthropic python $jarvis @arguments
}
exit $LASTEXITCODE
