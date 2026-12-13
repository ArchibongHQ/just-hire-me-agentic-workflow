# Start the local UI. JAW_DB_PATH and JAW_USER_TOKEN from the environment.
# If scripts are blocked: powershell -ExecutionPolicy Bypass -File .\run.ps1
Push-Location $PSScriptRoot
try {
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 server.py @args }
    else { python server.py @args }
    exit $LASTEXITCODE
} finally { Pop-Location }
