# Register the board supervisor at logon (Windows Task Scheduler).
# Run: powershell -ExecutionPolicy Bypass -File .\install-windows.ps1
# Undo: .\uninstall-windows.ps1, or switch autostart OFF in Settings.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$supervisor = Join-Path $PSScriptRoot "supervisor.py"
$python = (Get-Command py -ErrorAction SilentlyContinue)
if ($python) { $exe = $python.Source; $argPrefix = "-3 " }
else { $exe = (Get-Command python).Source; $argPrefix = "" }
$action = New-ScheduledTaskAction -Execute $exe `
    -Argument "$argPrefix`"$supervisor`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Hours 0)
Register-ScheduledTask -TaskName "JustHireMeBoard" -Action $action `
    -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName "JustHireMeBoard"
Write-Host "Autostart on: board supervisor runs at logon (task JustHireMeBoard)."
Write-Host "Board: http://127.0.0.1:8766  Off switch: Settings, or uninstall-windows.ps1"
if ($argPrefix) { & $exe -3 (Join-Path $root "tools\lock_secrets.py") } else { & $exe (Join-Path $root "tools\lock_secrets.py") }
