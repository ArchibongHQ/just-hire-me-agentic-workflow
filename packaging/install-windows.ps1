# Just Hire Me installer for Windows, version __VERSION__.
# Status: script-only, unverified on Windows in this build. The test
# suite runs on Windows in CI; this installer script itself still
# needs a run on a real Windows machine before it is called proven.
# Installs into your user folder. No admin rights, no network calls,
# no secrets asked for. Your existing database is kept and backed up.
$ErrorActionPreference = "Stop"

$AppDir = if ($env:JAW_INSTALL_DIR) { $env:JAW_INSTALL_DIR }
          else { Join-Path $env:LOCALAPPDATA "JustHireMe" }
$SourceDir = Split-Path -Parent $MyInvocation.MyCommand.Path

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) {
  Write-Host "Python 3.11 or newer is required. Install it, then re-run."
  exit 1
}

New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
$db = Join-Path $AppDir "jaw.db"
if (Test-Path $db) {
  $stamp = Get-Date -Format "yyyyMMddHHmmss"
  Copy-Item $db "$db.backup-$stamp"
  Write-Host "Existing database backed up; it is never overwritten."
}

$items = @("ui","mcp-server","state","pipeline","discovery","scoring",
  "writing","providers","jaw_platform","tools","export","conformance",
  "skills","autostart","packaging","README.md","LICENSE","RULEBOOK.md",
  "AGENT-MANUAL.md","ACTION-API.md","writing_gate.py")
foreach ($item in $items) {
  $from = Join-Path $SourceDir $item
  if (Test-Path $from) {
    Copy-Item -Recurse -Force $from (Join-Path $AppDir $item)
  }
}

$launcher = Join-Path $AppDir "just-hire-me.bat"
"@echo off`r`npython `"$AppDir\ui\server.py`" %*" |
  Set-Content -Encoding ASCII $launcher

python (Join-Path $AppDir "tools\doctor.py")
Write-Host "Installed to $AppDir"
Write-Host "Start the board with: $launcher"
Write-Host "Then open http://127.0.0.1:8766/review"
Write-Host "Set JAW_USER_TOKEN in your environment to unlock changes."
