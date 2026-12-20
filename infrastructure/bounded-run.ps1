# Runs one command with an enforced deadline, owned process tree and a status file, without blocking the caller.
#
#   .\infrastructure\bounded-run.ps1 -Command '<powershell text>' -TimeoutSeconds 600 -Label backend-focused
#       Starts a detached supervisor and returns at once with the run id. The supervisor starts the command,
#       waits at most TimeoutSeconds, and on expiry stops ONLY the process tree it started (never another process).
#   .\infrastructure\bounded-run.ps1 -Status <runId>
#       Instant, non-blocking: state, pids, elapsed, exit code, log tail. SUCCEEDED, FAILED and TIMED_OUT are what
#       the supervisor recorded. A run recorded as unfinished is RUNNING only while its own supervisor is alive;
#       otherwise ORPHANED (the command is still alive, with no deadline enforced) or UNKNOWN (both are gone, so
#       the outcome is not known). A process is its own only if both the pid and the recorded start time match.
#   .\infrastructure\bounded-run.ps1 -Status list
#       Lists recent runs.
#
# Runs live outside the repository in %LOCALAPPDATA%\SchoolERP\runs\<runId>\ (status.json, output.log). Nothing here
# touches Git, a database or the tracker; the caller chooses what the command does. Windows PowerShell 5.1 and pwsh.

[CmdletBinding(DefaultParameterSetName = 'Run')]
param(
    [Parameter(ParameterSetName = 'Run', Mandatory)][string]$Command,
    [Parameter(ParameterSetName = 'Run')][ValidateRange(1, 3600)][int]$TimeoutSeconds = 600,
    [Parameter(ParameterSetName = 'Run')][string]$Label = 'run',
    [Parameter(ParameterSetName = 'Run')][string]$WorkingDirectory = (Get-Location).Path,
    [Parameter(ParameterSetName = 'Status', Mandatory)][string]$Status,
    [Parameter(ParameterSetName = 'Supervise', Mandatory)][string]$Supervise,
    [Parameter(ParameterSetName = 'Run')][switch]$Wait
)

$ErrorActionPreference = 'Stop'
$runsRoot = Join-Path $env:LOCALAPPDATA 'SchoolERP\runs'

function Read-Run([string]$dir) {
    $file = Join-Path $dir 'status.json'
    if (-not (Test-Path $file)) { return $null }
    for ($i = 0; $i -lt 5; $i++) {
        try { return Get-Content $file -Raw | ConvertFrom-Json } catch { Start-Sleep -Milliseconds 100 }
    }
    return $null
}

function Write-Run([string]$dir, $state) {
    $tmp = Join-Path $dir 'status.json.tmp'
    ($state | ConvertTo-Json -Depth 4) | Set-Content $tmp -Encoding utf8
    Move-Item $tmp (Join-Path $dir 'status.json') -Force
}

function ConvertTo-Utc($value) {
    if ($value -is [datetime]) { return $value.ToUniversalTime() }
    [datetime]::Parse($value, [cultureinfo]::InvariantCulture, [System.Globalization.DateTimeStyles]::RoundtripKind).ToUniversalTime()
}

# Is this pid still the process the run recorded? A pid alone is not identity: Windows reuses them.
function Test-OwnedProcess($processId, $recordedStart, $runStart) {
    if (-not $processId) { return $false }
    $p = Get-Process -Id $processId -ErrorAction SilentlyContinue
    if (-not $p) { return $false }
    try { $started = $p.StartTime.ToUniversalTime() } catch { return $false }
    if ($recordedStart) { return [math]::Abs(($started - (ConvertTo-Utc $recordedStart)).TotalSeconds) -lt 1 }
    # Records from before start times were kept: both processes start within moments of the run itself.
    $after = ($started - (ConvertTo-Utc $runStart)).TotalSeconds
    return ($after -ge -5 -and $after -le 60)
}

# The recorded state checked against the processes themselves. Reads only; the record is left as written.
function Resolve-Run([string]$dir) {
    $s = Read-Run $dir
    if (-not $s -or $s.state -notin 'STARTING', 'RUNNING') { return $s }
    if (Test-OwnedProcess $s.supervisorPid $s.supervisorStartedAt $s.startedAt) { return $s }
    # The supervisor has not recorded itself yet: allow it a moment before calling the run lost.
    if (-not $s.supervisorPid -and ([datetime]::UtcNow - (ConvertTo-Utc $s.startedAt)).TotalSeconds -lt 60) { return $s }
    # It may have written its result and exited between the two reads.
    $s = Read-Run $dir
    if ($s.state -notin 'STARTING', 'RUNNING') { return $s }
    if (Test-OwnedProcess $s.childPid $s.childStartedAt $s.startedAt) {
        $s.state = 'ORPHANED'
        $note = 'The supervisor is gone and the command is still running; no deadline is being enforced.'
    } else {
        $s.state = 'UNKNOWN'
        $note = 'The processes ended without recording a result; the outcome is not known.'
    }
    $s | Add-Member -NotePropertyName note -NotePropertyValue $note -Force
    return $s
}

if ($PSCmdlet.ParameterSetName -eq 'Status') {
    if ($Status -eq 'list') {
        Get-ChildItem $runsRoot -Directory -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 10 | ForEach-Object {
            $s = Resolve-Run $_.FullName
            if ($s) { '{0}  {1,-10} {2,-14} started {3}' -f $s.runId, $s.state, $s.label, $s.startedAt }
        }
        return
    }
    $dir = Join-Path $runsRoot $Status
    $s = Resolve-Run $dir
    if (-not $s) { throw "No run named $Status." }
    # Elapsed time is unknown, not growing, once nothing is running and no result was recorded.
    $elapsed = $null
    if ($s.state -in 'STARTING', 'RUNNING', 'ORPHANED') { $elapsed = [int]([datetime]::UtcNow - (ConvertTo-Utc $s.startedAt)).TotalSeconds }
    elseif ($null -ne $s.elapsedSeconds) { $elapsed = [int]$s.elapsedSeconds }
    $s | Add-Member -NotePropertyName elapsedNow -NotePropertyValue $elapsed -Force
    $s | ConvertTo-Json -Depth 4
    $log = Join-Path $dir 'output.log'
    if (Test-Path $log) { '--- last output ---'; Get-Content $log -Tail 8 }
    return
}

if ($PSCmdlet.ParameterSetName -eq 'Supervise') {
    $dir = Join-Path $runsRoot $Supervise
    $s = Read-Run $dir
    $log = Join-Path $dir 'output.log'
    $psExe = (Get-Process -Id $PID).Path
    $childArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $s.command)
    $child = Start-Process -FilePath $psExe -ArgumentList $childArgs -WorkingDirectory $s.workingDirectory -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $log -RedirectStandardError (Join-Path $dir 'error.log')
    $null = $child.Handle  # keeps the exit code readable on Windows PowerShell 5.1
    $s.state = 'RUNNING'; $s.childPid = $child.Id; $s.supervisorPid = $PID
    $s | Add-Member -NotePropertyName supervisorStartedAt -NotePropertyValue (Get-Process -Id $PID).StartTime.ToUniversalTime().ToString('o') -Force
    # A command that has already ended has no start time to read; its result is recorded just below.
    $childStart = $null; try { $childStart = $child.StartTime.ToUniversalTime().ToString('o') } catch { }
    $s | Add-Member -NotePropertyName childStartedAt -NotePropertyValue $childStart -Force
    Write-Run $dir $s
    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    $finished = $child.WaitForExit($s.timeoutSeconds * 1000)
    if (-not $finished) {
        # Only the tree this supervisor started: the child and what it spawned.
        & taskkill.exe /PID $child.Id /T /F *> $null
        $child.WaitForExit(10000) | Out-Null
        $s.state = 'TIMED_OUT'; $s.exitCode = 124
    } else {
        $s.exitCode = $child.ExitCode
        $s.state = if ($child.ExitCode -eq 0) { 'SUCCEEDED' } else { 'FAILED' }
    }
    $s.elapsedSeconds = [int]$clock.Elapsed.TotalSeconds
    $s.finishedAt = [datetime]::UtcNow.ToString('o')
    Write-Run $dir $s
    return
}

# Run: record, start the supervisor detached, and return immediately.
$runId = '{0}-{1}' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), ([guid]::NewGuid().ToString('n').Substring(0, 6))
$dir = Join-Path $runsRoot $runId
New-Item -ItemType Directory -Force $dir | Out-Null
Write-Run $dir ([ordered]@{
    runId = $runId; label = $Label; state = 'STARTING'; command = $Command; workingDirectory = $WorkingDirectory
    timeoutSeconds = $TimeoutSeconds; startedAt = [datetime]::UtcNow.ToString('o'); childPid = $null; supervisorPid = $null
    exitCode = $null; elapsedSeconds = $null; finishedAt = $null; logFile = (Join-Path $dir 'output.log')
})
$self = $MyInvocation.MyCommand.Path
$psExe = (Get-Process -Id $PID).Path
$sup = Start-Process -FilePath $psExe -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $self, '-Supervise', $runId) -PassThru -WindowStyle Hidden
"runId=$runId supervisorPid=$($sup.Id) timeoutSeconds=$TimeoutSeconds"
"check:  .\infrastructure\bounded-run.ps1 -Status $runId"
if ($Wait) {
    # Ends when the supervisor records a result, or is found to be gone.
    while ((Resolve-Run $dir).state -in 'STARTING', 'RUNNING') { Start-Sleep -Seconds 1 }
    (Resolve-Run $dir) | ConvertTo-Json -Depth 4
}
