# Remove the board autostart task. The board itself is untouched.
$ErrorActionPreference = "SilentlyContinue"
Stop-ScheduledTask -TaskName "JustHireMeBoard"
Unregister-ScheduledTask -TaskName "JustHireMeBoard" -Confirm:$false
Write-Host "Autostart off: task JustHireMeBoard removed."
