# Runs one command with an enforced deadline, owned process tree, checked steps and a status file.
#
#   .\infrastructure\bounded-run.ps1 -Command '<powershell text>' -TimeoutSeconds 900 -Label backend-focused -Wait
#       Runs under a supervisor and returns when the run ends, exiting with the run's result. Agents start this as a
#       TRACKED background task, so the harness reports completion. Without -Wait it returns at once: nothing then
#       announces completion, so the caller must follow the run with -Status -WaitSeconds until it ends.
#   .\infrastructure\bounded-run.ps1 -Status <runId> [-WaitSeconds 90]
#       State, times, deadline, exit code, log paths, recent stdout and stderr. -WaitSeconds waits at most that long
#       for the run to end first: one bounded observation, not a polling loop. SUCCEEDED, FAILED and TIMED_OUT are
#       what the supervisor recorded. A run recorded as unfinished is RUNNING only while its own supervisor is alive;
#       otherwise ORPHANED (the command is still alive, with no deadline enforced) or UNKNOWN (both are gone, so
#       the outcome is not known). A process is its own only if both the pid and the recorded start time match.
#   .\infrastructure\bounded-run.ps1 -Status list
#       Lists recent runs.
#   .\infrastructure\bounded-run.ps1 -Watch <runId>
#       Optional live view of both logs, from any terminal. Read-only; Ctrl+C stops the view, never the run.
#   .\infrastructure\bounded-run.ps1 -Cleanup <runId>
#       Removes the disposable resources an abandoned run registered. Refused while the run is alive.
#
# Checked steps: each top-level statement of -Command is one step. The first step that throws, ends with $? false or
# leaves a non-zero native exit code ends the run with that code, so a later success cannot hide it. Statements inside
# one block (try, if, a called script) are that block's own responsibility. $? is also false after an error silenced
# with -ErrorAction, so write optional work so that it does not error.
#
# Cleanup ownership: a script that creates disposable resources appends {"name":"school-erp-verify-...","work":"<dir>"}
# to $env:SCHOOL_ERP_RUN_DIR\owned.jsonl. After a timeout the supervisor removes exactly those.
#
# Runs live outside the repository in %LOCALAPPDATA%\SchoolERP\runs\<runId>\ (status.json, output.log, error.log).
# Nothing here touches Git, a persistent database or the tracker. Windows PowerShell 5.1 and pwsh.

[CmdletBinding(DefaultParameterSetName = 'Run')]
param(
    [Parameter(ParameterSetName = 'Run', Mandatory)][string]$Command,
    [Parameter(ParameterSetName = 'Run')][ValidateRange(1, 3600)][int]$TimeoutSeconds = 600,
    [Parameter(ParameterSetName = 'Run')][string]$Label = 'run',
    [Parameter(ParameterSetName = 'Run')][string]$WorkingDirectory = (Get-Location).Path,
    [Parameter(ParameterSetName = 'Run')][switch]$Wait,
    [Parameter(ParameterSetName = 'Status', Mandatory)][string]$Status,
    [Parameter(ParameterSetName = 'Status')][ValidateRange(0, 600)][int]$WaitSeconds = 0,
    [Parameter(ParameterSetName = 'Watch', Mandatory)][string]$Watch,
    [Parameter(ParameterSetName = 'Cleanup', Mandatory)][string]$Cleanup,
    [Parameter(ParameterSetName = 'Supervise', Mandatory)][string]$Supervise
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
    # A reader can hold the file for a moment; losing the final state would be worse than waiting.
    for ($i = 1; ; $i++) {
        try { Move-Item $tmp (Join-Path $dir 'status.json') -Force; return }
        catch { if ($i -ge 50) { throw }; Start-Sleep -Milliseconds 100 }
    }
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

function Get-RunDirectory([string]$runId) {
    $dir = Join-Path $runsRoot $runId
    if ($runId -notmatch '^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$' -or -not (Test-Path (Join-Path $dir 'status.json'))) {
        throw "No run named $runId."
    }
    return $dir
}

# Removes only what this run registered, and only names and directories of the disposable verification form.
function Remove-OwnedResources([string]$dir) {
    $manifest = Join-Path $dir 'owned.jsonl'
    if (-not (Test-Path $manifest)) { return @('no disposable resources registered') }
    $ErrorActionPreference = 'Continue'
    $report = @()
    $temp = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath())
    foreach ($line in @(Get-Content $manifest -Encoding UTF8 | Where-Object { $_.Trim() })) {
        $owned = $null; try { $owned = $line | ConvertFrom-Json } catch { }
        $name = [string]$owned.name
        # Any lower-case prefix, then the eight-digit run id; a developer sandbox is never removable here.
        if ($name -cnotmatch '^school-erp-verify-(?!.*sandbox)([a-z0-9]{1,20}-){0,4}[0-9a-f]{8}$') {
            $report += "refused (not a disposable run name): $line"; continue
        }
        if (Get-Command docker -ErrorAction SilentlyContinue) {
            # Server logs are diagnostics; keep them before the work directory goes.
            if (& docker container ls -a -q --filter "name=^$name-db$") {
                & docker logs --tail 200 "$name-db" 2>&1 | ForEach-Object { "$_" } | Set-Content (Join-Path $dir "$name-db.log") -Encoding utf8
            }
            foreach ($item in @(@('container', "$name-db"), @('volume', "$name-data"), @('network', "$name-network"))) {
                $kind, $resource = $item
                if (& docker $kind ls $(if ($kind -eq 'container') { '-a' }) -q --filter "name=^$resource$") {
                    if ($kind -eq 'container') { & docker rm -f $resource *> $null } else { & docker $kind rm $resource *> $null }
                    $report += if ($LASTEXITCODE -eq 0) { "removed $kind $resource" } else { "FAILED to remove $kind $resource" }
                }
            }
        }
        $work = [string]$owned.work
        if ($work -and (Test-Path -LiteralPath $work)) {
            $full = [System.IO.Path]::GetFullPath($work)
            if ($full.StartsWith($temp, [StringComparison]::OrdinalIgnoreCase) -and (Split-Path $full -Leaf) -ceq $name) {
                foreach ($log in @(Get-ChildItem -LiteralPath $full -File -Filter '*.log*')) {
                    Copy-Item -LiteralPath $log.FullName -Destination (Join-Path $dir "$name-$($log.Name)") -Force
                }
                Remove-Item -LiteralPath $full -Recurse -Force -ErrorAction SilentlyContinue
                $report += if (Test-Path -LiteralPath $full) { "FAILED to remove directory $full" } else { "removed directory $full" }
            } else { $report += "refused directory $work" }
        }
    }
    if (-not $report) { $report = @('registered resources were already removed') }
    return $report
}

# The checked script for a command: one guard after every top-level statement.
function ConvertTo-CheckedScript([string]$text) {
    $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseInput($text, [ref]$null, [ref]$errors)
    if ($errors) { throw "The command does not parse: $($errors[0].Message)" }
    if (-not $ast.EndBlock -or $ast.BeginBlock -or $ast.ProcessBlock -or $ast.ParamBlock) { throw 'The command must be plain statements.' }
    $script = @('$ProgressPreference = ''SilentlyContinue''', 'trap { [Console]::Error.WriteLine("bounded-run: step failed: $_"); exit 1 }')
    $n = 0
    foreach ($statement in $ast.EndBlock.Statements) {
        $n++
        $script += '$global:LASTEXITCODE = 0'
        $script += $statement.Extent.Text
        $script += "if (-not `$? -or `$global:LASTEXITCODE) { `$code = if (`$global:LASTEXITCODE) { `$global:LASTEXITCODE } else { 1 }; [Console]::Error.WriteLine(`"bounded-run: step $n failed (exit `$code)`"); exit `$code }"
    }
    $script += 'exit 0'
    return ($script -join "`r`n")
}

function Show-Run([string]$dir) {
    $s = Resolve-Run $dir
    # Elapsed time is unknown, not growing, once nothing is running and no result was recorded.
    $elapsed = $null
    if ($s.state -in 'STARTING', 'RUNNING', 'ORPHANED') { $elapsed = [int]([datetime]::UtcNow - (ConvertTo-Utc $s.startedAt)).TotalSeconds }
    elseif ($null -ne $s.elapsedSeconds) { $elapsed = [int]$s.elapsedSeconds }
    $logs = @(Join-Path $dir 'output.log'; Join-Path $dir 'error.log')
    $written = @($logs | Where-Object { (Test-Path $_) -and (Get-Item $_).Length -gt 0 } | ForEach-Object { (Get-Item $_).LastWriteTimeUtc })
    $last = $written | Sort-Object | Select-Object -Last 1
    $quiet = $null
    if ($s.state -in 'STARTING', 'RUNNING', 'ORPHANED') {
        $since = if ($last) { $last } else { ConvertTo-Utc $s.startedAt }
        $quiet = [int]([datetime]::UtcNow - $since).TotalSeconds
    }
    foreach ($pair in @{ elapsedNow = $elapsed; lastOutputAt = $(if ($last) { $last.ToString('o') }); quietSeconds = $quiet; errorLogFile = $logs[1] }.GetEnumerator()) {
        $s | Add-Member -NotePropertyName $pair.Key -NotePropertyValue $pair.Value -Force
    }
    $s | ConvertTo-Json -Depth 4
    foreach ($log in $logs) {
        "--- last $(if ($log -like '*error.log') { 'standard error' } else { 'standard output' }) ---"
        if (Test-Path $log) { Get-Content $log -Tail 12 }
    }
    if ($quiet -ge 300) { "NOTE: no output for $quiet s. Investigate (process, CPU, children, containers, deadline) before any action." }
}

function Wait-Run([string]$dir, [int]$seconds) {
    $until = [datetime]::UtcNow.AddSeconds($seconds)
    while ((Resolve-Run $dir).state -in 'STARTING', 'RUNNING' -and ($seconds -lt 0 -or [datetime]::UtcNow -lt $until)) { Start-Sleep -Seconds 1 }
}

if ($PSCmdlet.ParameterSetName -eq 'Status') {
    if ($Status -eq 'list') {
        Get-ChildItem $runsRoot -Directory -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 10 | ForEach-Object {
            $s = Resolve-Run $_.FullName
            if ($s) { '{0}  {1,-10} {2,-14} started {3}' -f $s.runId, $s.state, $s.label, $s.startedAt }
        }
        return
    }
    $dir = Get-RunDirectory $Status
    if ($WaitSeconds) { Wait-Run $dir $WaitSeconds }
    Show-Run $dir
    return
}

if ($PSCmdlet.ParameterSetName -eq 'Watch') {
    $dir = Get-RunDirectory $Watch
    $offsets = @{}
    "Watching $Watch (Ctrl+C stops the view only). Logs: $dir"
    while ($true) {
        $state = (Resolve-Run $dir).state
        foreach ($name in 'output.log', 'error.log') {
            $file = Join-Path $dir $name
            if (-not (Test-Path $file)) { continue }
            # Shared read/write/delete so that viewing never blocks the run.
            $stream = [System.IO.File]::Open($file, 'Open', 'Read', 'ReadWrite, Delete')
            try {
                $null = $stream.Seek([long]$offsets[$name], 'Begin')
                $reader = New-Object System.IO.StreamReader($stream)
                $chunk = $reader.ReadToEnd()
                $offsets[$name] = $stream.Position
            } finally { $stream.Dispose() }
            if ($chunk) { if ($name -eq 'error.log') { "[stderr] $($chunk.TrimEnd())" } else { $chunk.TrimEnd() } }
        }
        if ($state -notin 'STARTING', 'RUNNING') { break }
        Start-Sleep -Seconds 1
    }
    "Run $Watch ended: $state (exit $((Resolve-Run $dir).exitCode))."
    return
}

if ($PSCmdlet.ParameterSetName -eq 'Cleanup') {
    $dir = Get-RunDirectory $Cleanup
    $s = Resolve-Run $dir
    if ($s.state -in 'STARTING', 'RUNNING', 'ORPHANED') { throw "Run $Cleanup is $($s.state); its resources are still in use." }
    Remove-OwnedResources $dir
    return
}

if ($PSCmdlet.ParameterSetName -eq 'Supervise') {
    $dir = Join-Path $runsRoot $Supervise
    $s = Read-Run $dir
    $log = Join-Path $dir 'output.log'
    $psExe = (Get-Process -Id $PID).Path
    $env:SCHOOL_ERP_RUN_DIR = $dir
    $env:PYTHONUNBUFFERED = '1'  # test progress reaches the log as it happens
    $childArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"{0}"' -f (Join-Path $dir 'command.ps1')))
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
        $s.exitCode = 124
    } else {
        $s.exitCode = $child.ExitCode
    }
    $s.elapsedSeconds = [int]$clock.Elapsed.TotalSeconds
    # The killed script's own cleanup never ran, and a failed one may have left something behind. The state stays
    # RUNNING until this is done, so a waiting caller does not see the run end early.
    if (-not $finished -or ($child.ExitCode -ne 0 -and (Test-Path (Join-Path $dir 'owned.jsonl')))) {
        $report = @(try { Remove-OwnedResources $dir } catch { "cleanup FAILED: $_" })
        $s | Add-Member -NotePropertyName cleanup -NotePropertyValue $report -Force
    }
    $s.state = if (-not $finished) { 'TIMED_OUT' } elseif ($child.ExitCode -eq 0) { 'SUCCEEDED' } else { 'FAILED' }
    $s.finishedAt = [datetime]::UtcNow.ToString('o')
    Write-Run $dir $s
    return
}

# Run: record, start the supervisor, and return (or wait) without owning its lifetime.
$checked = ConvertTo-CheckedScript $Command
$runId = '{0}-{1}' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), ([guid]::NewGuid().ToString('n').Substring(0, 6))
$dir = Join-Path $runsRoot $runId
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Content (Join-Path $dir 'command.ps1') $checked -Encoding utf8
Write-Run $dir ([ordered]@{
    runId = $runId; label = $Label; state = 'STARTING'; command = $Command; workingDirectory = $WorkingDirectory
    timeoutSeconds = $TimeoutSeconds; startedAt = [datetime]::UtcNow.ToString('o'); childPid = $null; supervisorPid = $null
    exitCode = $null; elapsedSeconds = $null; finishedAt = $null; logFile = (Join-Path $dir 'output.log')
})
$self = $MyInvocation.MyCommand.Path
$psExe = (Get-Process -Id $PID).Path
$sup = Start-Process -FilePath $psExe -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"{0}"' -f $self), '-Supervise', $runId) -PassThru -WindowStyle Hidden
"runId=$runId supervisorPid=$($sup.Id) timeoutSeconds=$TimeoutSeconds"
"check:  .\infrastructure\bounded-run.ps1 -Status $runId"
"watch:  .\infrastructure\bounded-run.ps1 -Watch $runId"
if ($Wait) {
    # Ends when the supervisor records a result, or is found to be gone.
    Wait-Run $dir -1
    Show-Run $dir
    $s = Resolve-Run $dir
    if ($s.state -eq 'SUCCEEDED') { exit 0 }
    if ($s.state -in 'FAILED', 'TIMED_OUT') { exit $s.exitCode }
    exit 1
}
