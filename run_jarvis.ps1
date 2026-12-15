param(
    [switch]$Status,
    [switch]$Voice,
    [switch]$Web
)

$ErrorActionPreference = "Stop"
$jarvis = Join-Path $PSScriptRoot "jarvis.py"
$webApp = Join-Path $PSScriptRoot "web_app.py"
$envFile = Join-Path $PSScriptRoot ".env"

if (-not (Test-Path $jarvis)) {
    throw "Could not find jarvis.py next to this launcher."
}

if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        if ($_ -match '^\s*([^#][^=]*)=(.*)$') {
            $name = $matches[1].Trim()
            $value = $matches[2].Trim().Trim('"').Trim("'")
            if (-not (Test-Path "Env:$name")) {
                Set-Item -Path "Env:$name" -Value $value
            }
        }
    }
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv was not found. Install uv first: https://docs.astral.sh/uv/getting-started/installation/"
}

if ($Status) {
    & uv run --with google-genai python $jarvis --status
    exit $LASTEXITCODE
}

if (-not $env:JARVIS_PROJECT_ROOT) {
    $env:JARVIS_PROJECT_ROOT = 'Z:\Ingodspresence-main'
}

if ($Web -and -not (Test-Path $webApp)) {
    throw "Could not find web_app.py next to this launcher."
}

if (-not $env:GEMINI_API_KEY -and -not $env:GOOGLE_API_KEY) {
    $secureKey = Read-Host "Paste your Google Gemini API key" -AsSecureString
    $keyPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureKey)

    try {
        $env:GEMINI_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($keyPointer)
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
    & uv run --with flask --with google-genai --with pyttsx3 python @arguments
}
else {
    & uv run --with google-genai --with pyttsx3 --with SpeechRecognition python $jarvis @arguments
}
exit $LASTEXITCODE
