# Start the MCP server. Stdio by default; set JAW_HTTP_PORT for HTTP.
# If scripts are blocked: powershell -ExecutionPolicy Bypass -File .\run.ps1
Push-Location $PSScriptRoot
try {
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 -m server @args }
    else { python -m server @args }
    exit $LASTEXITCODE
} finally { Pop-Location }
