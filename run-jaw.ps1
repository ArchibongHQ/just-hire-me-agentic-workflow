# run-jaw.ps1 - starts the Just Hire Me board on Windows.
# The MCP server is not started here: your agent launches it as a
# stdio child (mcp-server\run.ps1). If scripts are blocked:
# powershell -ExecutionPolicy Bypass -File .\run-jaw.ps1
param(
    [string]$Db = $(if ($env:JAW_DB_PATH) { $env:JAW_DB_PATH }
                    else { Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "jaw.db" }),
    [int]$Port = 8766
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

$parent = Split-Path -Parent $Db
if ($parent -and -not (Test-Path $parent)) {
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
}
if (-not (Test-Path $Db)) {
    Write-Host "State file not found: $Db" -ForegroundColor Yellow
    Write-Host "A fresh empty board will be created there. Run .\jaw-doctor.ps1 to check the install."
}

$env:JAW_DB_PATH = $Db
$env:JAW_UI_PORT = "$Port"

Write-Host "Just Hire Me board: http://127.0.0.1:$Port"
Write-Host "State: $Db"
if (-not $env:JAW_USER_TOKEN) {
    Write-Host "JAW_USER_TOKEN is empty: the board is read-only and every" -ForegroundColor Yellow
    Write-Host "approval or settings change will be refused." -ForegroundColor Yellow
}

Push-Location $root
try {
    if (Get-Command py -ErrorAction SilentlyContinue) { py -3 ui\server.py }
    else { python ui\server.py }
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
