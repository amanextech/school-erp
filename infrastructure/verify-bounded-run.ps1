# Self-test for bounded-run.ps1 with harmless synthetic commands. No application test, database or build is run.
#
#   .\infrastructure\verify-bounded-run.ps1 [-SkipDocker]
#
# Creates only its own short processes, run records and (unless -SkipDocker) a throwaway container, volume and
# network named school-erp-verify-synthetic-<random>, using the alpine image if it is already present.

param([switch]$SkipDocker)

$ErrorActionPreference = 'Stop'
$runner = Join-Path $PSScriptRoot 'bounded-run.ps1'
$runsRoot = Join-Path $env:LOCALAPPDATA 'SchoolERP\runs'
$psExe = (Get-Process -Id $PID).Path
$script:results = @()

function Check([string]$Case, [bool]$Passed, [string]$Detail) {
    $script:results += [pscustomobject]@{ Case = $Case; Result = $(if ($Passed) { 'PASS' } else { 'FAIL' }); Detail = $Detail }
    '{0}  {1}  [{2}]' -f $(if ($Passed) { 'PASS' } else { 'FAIL' }), $Case, $Detail
}
function Start-Run([string]$Command, [int]$Timeout = 60, [string]$Label = 'selftest') {
    $first = & $runner -Command $Command -TimeoutSeconds $Timeout -Label $Label | Select-Object -First 1
    ($first -split '[ =]')[1]
}
function Get-State([string]$Id) { Get-Content (Join-Path $runsRoot "$Id\status.json") -Raw | ConvertFrom-Json }
function Get-Log([string]$Id, [string]$Name = 'output.log') { "$(Get-Content (Join-Path $runsRoot "$Id\$Name") -Raw)" }  # "" for an empty log
# Returns the -Status text after waiting (bounded) for the run to end.
function Complete-Run([string]$Id) { (& $runner -Status $Id -WaitSeconds 60) -join "`n" }
function Invoke-Run([string]$Command, [int]$Timeout = 60) {
    $id = Start-Run $Command $Timeout
    $text = Complete-Run $id
    $s = Get-State $id
    [pscustomobject]@{ Id = $id; State = $s.state; Exit = $s.exitCode; Status = $text; Run = $s }
}

$bystander = Start-Process $psExe -ArgumentList '-NoProfile', '-Command', 'Start-Sleep 600' -PassThru -WindowStyle Hidden
try {
    $r = Invoke-Run "Write-Output 'short ok'"
    Check '01 short command succeeds' ($r.State -eq 'SUCCEEDED' -and $r.Exit -eq 0) "$($r.State) $($r.Exit)"

    $r = Invoke-Run "[Console]::Error.WriteLine('synthetic-stderr-line'); cmd /c 'echo native-stderr 1>&2'"
    Check '03 standard error is shown by -Status' ($r.Status -match 'synthetic-stderr-line' -and $r.Status -match 'native-stderr' -and $r.State -eq 'SUCCEEDED') "$($r.State)"

    $r = Invoke-Run "cmd /c exit 3; Write-Output 'MUST-NOT-RUN'"
    Check '04 failed step not hidden by later success' ($r.State -eq 'FAILED' -and $r.Exit -eq 3 -and (Get-Log $r.Id) -notmatch 'MUST-NOT-RUN') "$($r.State) $($r.Exit)"
    $r = Invoke-Run "throw 'boom'; Write-Output 'MUST-NOT-RUN'"
    Check '04b terminating error fails the run' ($r.State -eq 'FAILED' -and (Get-Log $r.Id) -notmatch 'MUST-NOT-RUN') "$($r.State) $($r.Exit)"
    $r = Invoke-Run "Get-Item 'Z:\no-such-item'; Write-Output 'MUST-NOT-RUN'"
    Check '04c cmdlet error fails the run' ($r.State -eq 'FAILED' -and (Get-Log $r.Id) -notmatch 'MUST-NOT-RUN') "$($r.State) $($r.Exit)"
    $r = Invoke-Run "cmd /c exit 7 | Out-String"
    Check '04d native failure inside a pipeline' ($r.State -eq 'FAILED' -and $r.Exit -eq 7) "$($r.State) $($r.Exit)"
    $child = Join-Path $env:TEMP "br-selftest $PID.ps1"
    Set-Content $child 'exit 5'
    $r = Invoke-Run "& '$child'; Write-Output 'MUST-NOT-RUN'"
    Check '04e exit code of a called script (path with space)' ($r.State -eq 'FAILED' -and $r.Exit -eq 5) "$($r.State) $($r.Exit)"
    Remove-Item $child

    $r = Invoke-Run "cmd /c exit 0; `$v = `"two words`"; Write-Output `$v; if (`$false) { 'no' }; Write-Output 'last-step'"
    Check '05 successful multi-step command' ($r.State -eq 'SUCCEEDED' -and (Get-Log $r.Id) -match 'two words' -and (Get-Log $r.Id) -match 'last-step') "$($r.State) $($r.Exit)"

    $id = Start-Run "Write-Output 'begin'; Start-Sleep 8; Write-Output 'end'" 40
    Start-Sleep 5
    $mid = (& $runner -Status $id) -join "`n"
    $null = Complete-Run $id
    Check '06 silent healthy process is not terminated' ((Get-State $id).state -eq 'SUCCEEDED' -and $mid -match '"state":\s+"RUNNING"' -and $mid -match '"quietSeconds":\s+\d') "$((Get-State $id).state); was RUNNING and quiet mid-run"

    $r = Invoke-Run "Write-Output 'before-timeout'; [Console]::Error.WriteLine('err-before-timeout'); Start-Sleep 60; Write-Output 'MUST-NOT-RUN'" 6
    Check '07 deadline is enforced' ($r.State -eq 'TIMED_OUT' -and $r.Exit -eq 124) "$($r.State) $($r.Exit) after $($r.Run.elapsedSeconds)s"
    Check '08 output preserved after timeout' ((Get-Log $r.Id) -match 'before-timeout' -and (Get-Log $r.Id 'error.log') -match 'err-before-timeout' -and (Get-Log $r.Id) -notmatch 'MUST-NOT-RUN') 'stdout and stderr kept'
    Check '09a status reports times, deadline, logs' ($r.Status -match '"startedAt"' -and $r.Status -match '"timeoutSeconds":\s+6' -and $r.Status -match '"elapsedNow"' -and $r.Status -match '"lastOutputAt"' -and $r.Status -match '"errorLogFile"') 'fields present'

    # ORPHANED and UNKNOWN, by ending only this run's own supervisor and child.
    $id = Start-Run "Start-Sleep 60" 90
    foreach ($i in 1..50) { if ((Get-State $id).supervisorPid) { break }; Start-Sleep -Milliseconds 200 }
    $s = Get-State $id
    Stop-Process -Id $s.supervisorPid -Force; Start-Sleep 1
    $orphan = (& $runner -Status $id) -join "`n"
    $refused = $false; try { $null = & $runner -Cleanup $id } catch { $refused = $true }
    Stop-Process -Id $s.childPid -Force; Start-Sleep 1
    $unknown = (& $runner -Status $id) -join "`n"
    Check '09b ORPHANED and UNKNOWN are distinguished' ($orphan -match '"state":\s+"ORPHANED"' -and $unknown -match '"state":\s+"UNKNOWN"') 'no success reported for a lost run'
    Check '09c cleanup refused while the command is alive' $refused 'refused'

    $id = Start-Run "Write-Output 'watch-1'; Start-Sleep 3; Write-Output 'watch-2'; [Console]::Error.WriteLine('watch-err'); Start-Sleep 2" 40
    $seen = (& $runner -Watch $id) -join "`n"
    Check '10 -Watch streams both logs and ends with the state' ($seen -match 'watch-1' -and $seen -match 'watch-2' -and $seen -match '\[stderr\] watch-err' -and $seen -match 'ended: SUCCEEDED') 'run not affected'

    & $psExe -NoProfile -ExecutionPolicy Bypass -File $runner -Command 'cmd /c exit 9' -TimeoutSeconds 30 -Wait | Out-Null
    $failedExit = $LASTEXITCODE
    & $psExe -NoProfile -ExecutionPolicy Bypass -File $runner -Command 'Write-Output ok' -TimeoutSeconds 30 -Wait | Out-Null
    Check '13 -Wait exits with the run result (no false pass)' ($failedExit -eq 9 -and $LASTEXITCODE -eq 0) "failed run exit $failedExit, good run exit $LASTEXITCODE"

    if (-not $SkipDocker) {
        $hex = [guid]::NewGuid().ToString('n').Substring(0, 8)
        $other = [guid]::NewGuid().ToString('n').Substring(0, 8)
        $name = "school-erp-verify-synthetic-$hex"
        $bystanderVolume = "school-erp-verify-synthetic-$other-data"
        $before = @(docker ps -a --format '{{.Names}}'; docker volume ls -q; docker network ls --format '{{.Name}}') | Sort-Object
        docker volume create $bystanderVolume | Out-Null
        $work = Join-Path ([System.IO.Path]::GetTempPath()) $name
        $grandchildFile = Join-Path $env:TEMP "br-grandchild-$hex.txt"
        $custom = "school-erp-verify-custom-prefix-$hex"
        $body = @"
Add-Content (Join-Path `$env:SCHOOL_ERP_RUN_DIR 'owned.jsonl') '{"name":"$custom"}'
docker volume create $custom-data | Out-Null
New-Item -ItemType Directory -Force '$work' | Out-Null
Set-Content '$work\api.log' 'synthetic server log'
Add-Content (Join-Path `$env:SCHOOL_ERP_RUN_DIR 'owned.jsonl') (@{ name = '$name'; work = '$work' } | ConvertTo-Json -Compress) -Encoding utf8
Add-Content (Join-Path `$env:SCHOOL_ERP_RUN_DIR 'owned.jsonl') '{"name":"school-erp-verify-sandbox-deadbeef"}'
Add-Content (Join-Path `$env:SCHOOL_ERP_RUN_DIR 'owned.jsonl') '{"name":"school-erp-nonexistent-db"}'
docker volume create $name-data | Out-Null
docker network create $name-network | Out-Null
docker create --pull never --name $name-db --network $name-network alpine sleep 1 | Out-Null
`$g = Start-Process '$psExe' -ArgumentList '-NoProfile','-Command','Start-Sleep 600' -PassThru -WindowStyle Hidden
Set-Content '$grandchildFile' `$g.Id
Start-Sleep 120
"@
        $script = Join-Path $env:TEMP "br-owned-$hex.ps1"
        Set-Content $script $body -Encoding utf8
        $r = Invoke-Run "& '$script'" 20
        $left = @(docker ps -a --format '{{.Names}}'; docker volume ls -q; docker network ls --format '{{.Name}}') | Where-Object { $_ -like "$name*" }
        $gone = -not (Get-Process -Id (Get-Content $grandchildFile) -ErrorAction SilentlyContinue)
        Check '12 timed-out run cleans up what it owns' ($r.State -eq 'TIMED_OUT' -and -not $left -and -not (Test-Path $work) -and $gone) "$($r.State); $(($r.Run.cleanup) -join '; ')"
        $customLeft = [bool](docker volume ls -q --filter "name=^$custom-data$")
        Check '12a a custom run prefix is cleaned up' (-not $customLeft) "$custom-data removed"
        Check '12b diagnostic log kept from the removed work directory' (Test-Path (Join-Path $runsRoot "$($r.Id)\$name-api.log")) 'api.log copied to the run directory'
        Check '12c non-disposable names are refused' (@($r.Run.cleanup | Where-Object { $_ -like 'refused*' }).Count -eq 2) 'sandbox-like and foreign names refused'
        $survived = [bool](docker volume ls -q --filter "name=^$bystanderVolume$")
        docker volume rm $bystanderVolume | Out-Null
        Remove-Item $script, $grandchildFile
        $after = @(docker ps -a --format '{{.Names}}'; docker volume ls -q; docker network ls --format '{{.Name}}') | Sort-Object
        Check '14a unrelated Docker resources preserved' ($survived -and -not (Compare-Object $before $after)) "$($after.Count) resources identical before and after"
    }
    Check '14b unrelated process preserved' (-not $bystander.HasExited) "bystander pid $($bystander.Id) alive"
} finally {
    if (-not $bystander.HasExited) { Stop-Process -Id $bystander.Id -Force }
}

$failed = @($script:results | Where-Object Result -ne 'PASS')
"`n$($script:results.Count - $failed.Count)/$($script:results.Count) checks passed"
if ($failed) { exit 1 }
exit 0
