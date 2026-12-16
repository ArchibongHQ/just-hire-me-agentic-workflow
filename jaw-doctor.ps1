# jaw-doctor.ps1 - health check for Just Hire Me on Windows.
# Never starts a hunt, never sends anything, never prints a secret
# value. The database check runs tools\doctor.py, which may apply
# additive schema migrations to the state file it opens.
param(
    [string]$Db = $(if ($env:JAW_DB_PATH) { $env:JAW_DB_PATH }
                    else { Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "jaw.db" }),
    [int]$Port = 8766
)

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$script:fail = 0
function Check($name, $ok, $detail) {
    if ($ok) { Write-Host ("PASS  " + $name + "  " + $detail) -ForegroundColor Green }
    else {
        Write-Host ("FAIL  " + $name + "  " + $detail) -ForegroundColor Red
        $script:fail++
    }
}

# py -3 avoids the Microsoft Store python stub.
$py = $null
if (Get-Command py -ErrorAction SilentlyContinue) { $py = @("py", "-3") }
elseif (Get-Command python -ErrorAction SilentlyContinue) { $py = @("python") }
$pyExe = if ($py) { $py[0] } else { $null }
$pyArgs = if ($py -and $py.Count -gt 1) { $py[1..($py.Count - 1)] } else { @() }
Check "python" ($null -ne $py) $(if ($py) { (& $pyExe @pyArgs --version) } else { "not on PATH; install Python 3.11 or newer" })

foreach ($f in @("mcp-server\server.py", "ui\server.py",
                 "pipeline\proof_ledger.py", "pipeline\artifacts.py",
                 "state\jaw_state\store.py", "discovery\reach.py",
                 "tools\doctor.py", "run-jaw.ps1")) {
    Check ("file:" + $f) (Test-Path (Join-Path $root $f)) "present"
}

Check "state file" (Test-Path $Db) $Db
if ($py -and (Test-Path $Db)) {
    $doctor = & $pyExe @pyArgs (Join-Path $root "tools\doctor.py") --db $Db 2>&1
    Check "doctor" ($LASTEXITCODE -eq 0) (($doctor | Select-Object -Last 1) -join "")
}

if ($py) {
    $probe = "import sys; sys.path.insert(0, r'$root\mcp-server'); import server; names=[t[0] for t in server.TOOLS]; print(len(server.TOOLS)); print('detect_closed_roles' in names)"
    $tools = & $pyExe @pyArgs -c $probe 2>&1
    $count = 0
    [void][int]::TryParse(("$($tools[0])").Trim(), [ref]$count)
    Check "tool contract" ($count -gt 0 -and "$($tools[1])".Trim() -eq "True") ("$count tools listed, detect_closed_roles present")
}

$client = New-Object System.Net.Sockets.TcpClient
try {
    $wait = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
    $serving = $wait.AsyncWaitHandle.WaitOne(750) -and $client.Connected
} catch { $serving = $false } finally { $client.Close() }
if ($serving) { Write-Host ("PASS  board  port " + $Port + " is serving") -ForegroundColor Green }
else { Write-Host ("INFO  board  port " + $Port + " is closed; run .\run-jaw.ps1") -ForegroundColor Yellow }

$keys = @("JAW_USER_TOKEN", "HIREBASE_API_KEY", "APOLLO_API_KEY")
$present = $keys | Where-Object { [Environment]::GetEnvironmentVariable($_) }
Write-Host ("INFO  providers  keys set: " + $(if ($present) { $present -join ", " } else { "none (keyless lanes only)" }))

Write-Host ""
if ($script:fail -eq 0) { Write-Host "Doctor: healthy." -ForegroundColor Green; exit 0 }
Write-Host ("Doctor: " + $script:fail + " check(s) failed.") -ForegroundColor Red
exit 1
