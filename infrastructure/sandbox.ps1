# One isolated development environment per workstream (INT-12): its own MariaDB server,
# volume, credentials, synthetic data, API, web app, temporary files and logs.
#
#   .\infrastructure\sandbox.ps1 start              # database, then API and web app
#   .\infrastructure\sandbox.ps1 stop               # stop only this workstream's processes and database
#   .\infrastructure\sandbox.ps1 status
#   .\infrastructure\sandbox.ps1 up                 # database only: create, provision, migrate, seed
#   .\infrastructure\sandbox.ps1 run alembic heads  # any backend command against this sandbox
#   .\infrastructure\sandbox.ps1 reset -Force       # delete this sandbox's database and start again
#
# The workstream is the name of the checkout folder (Main or Student); -Workstream overrides it.
# Nothing here reads the authoritative environment (%LOCALAPPDATA%\SchoolERP, port 3306).
# The sandbox is classed as disposable_verification, so the existing guards apply to it.
# Automated test runs still use their own throwaway databases (verify-environment.ps1).

param(
    [Parameter(Position = 0, Mandatory = $true)]
    [ValidateSet('up', 'start', 'stop', 'status', 'run', 'reset')]
    [string]$Action,
    [ValidateSet('Main', 'Student')]
    [string]$Workstream,
    [string]$Repo,
    [switch]$Force,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$ErrorActionPreference = 'Stop'

$ownRepo = Split-Path $PSScriptRoot -Parent
if (-not $Workstream) {
    $leaf = Split-Path $ownRepo -Leaf
    if ($leaf -notin 'Main', 'Student') { throw "Cannot tell the workstream from '$ownRepo'; pass -Workstream Main or Student." }
    $Workstream = $leaf
}
if (-not $Repo) {
    $sibling = Join-Path (Split-Path $ownRepo -Parent) $Workstream
    $Repo = if (Test-Path (Join-Path $sibling 'backend')) { $sibling } else { $ownRepo }
}
$backend = Join-Path $Repo 'backend'
$web = Join-Path $Repo 'web'

$key = $Workstream.ToLower()
$ports = @{ Main = @{ Db = 3310; Api = 8000; Web = 3000; Origin = 'localhost' }
            Student = @{ Db = 3311; Api = 8001; Web = 3001; Origin = '127.0.0.1' } }[$Workstream]
$container = "school-erp-verify-sandbox-$key"
$volume = "$container-data"
$project = $container
$devDb = "school_erp_${key}_sandbox"
$testDb = "school_erp_${key}_sandbox_test"
# Outside the repository and outside the authoritative secrets directory.
$sandbox = Join-Path $env:USERPROFILE ".school-erp\sandboxes\$key"
$identityFile = Join-Path $sandbox 'disposable-env.json'
$processFile = Join-Path $sandbox 'processes.json'
$loginFile = Join-Path $sandbox 'test-login.txt'
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$rootClient = 'MYSQL_PWD=$(cat $MARIADB_ROOT_PASSWORD_FILE) exec mariadb -uroot'

function Invoke-Native([scriptblock]$Script, [string]$What) {
    $ErrorActionPreference = 'Continue'
    & $Script
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit $LASTEXITCODE)." }
}

function Test-Container { [bool](docker ps -a --filter "name=^/$container$" --format '{{.Names}}') }

function Invoke-RootSql([string]$Sql) {
    $OutputEncoding = New-Object System.Text.ASCIIEncoding
    $ErrorActionPreference = 'Continue'
    $result = $Sql | docker exec -i $container sh -c "$rootClient -N"
    if ($LASTEXITCODE -ne 0) { throw "SQL failed on $container." }
    $result
}

# Replaces every SCHOOL_ERP_* variable of this process, so nothing inherited from the
# caller's shell (least of all authoritative settings) can reach a sandbox command.
function Set-SandboxEnvironment {
    Get-ChildItem Env: | Where-Object Name -like 'SCHOOL_ERP_*' | ForEach-Object { Remove-Item "Env:$($_.Name)" }
    foreach ($file in 'app.env', 'migrator.env', 'authority.env') {
        $path = Join-Path $sandbox $file
        if (-not (Test-Path $path)) { continue }
        foreach ($line in Get-Content $path) {
            if ($line -match '^(SCHOOL_ERP_[A-Z_]+)=(.*)$') { Set-Item "Env:$($Matches[1])" $Matches[2] }
        }
    }
    $env:SCHOOL_ERP_CONTAINER = $container
    $env:SCHOOL_ERP_HOME = $sandbox
    $env:SCHOOL_ERP_DB_PORT = "$($ports.Db)"
    $env:SCHOOL_ERP_SECRETS_DIR = Join-Path $sandbox 'secrets'
    $env:SCHOOL_ERP_ENV_CLASS = 'disposable_verification'
    $env:SCHOOL_ERP_DISPOSABLE = '1'
    $env:SCHOOL_ERP_DISPOSABLE_RUN_ID = "sandbox-$key"
    $env:SCHOOL_ERP_DISPOSABLE_IDENTITY_FILE = $identityFile
    $env:SCHOOL_ERP_AUTHZ_CLOCK_WITNESS = Join-Path $sandbox 'authz-clock.json'
}

# The configured target must be this workstream's own server, by name, port and database.
function Assert-SandboxTarget {
    if ($env:SCHOOL_ERP_DB_HOST -ne '127.0.0.1' -or $env:SCHOOL_ERP_DB_PORT -ne "$($ports.Db)" -or
        $env:SCHOOL_ERP_DB_NAME -ne $devDb) {
        throw "Refusing: the configured database is not $devDb on 127.0.0.1:$($ports.Db)."
    }
    $published = @(docker port $container 3306/tcp)
    if ($published -notcontains "127.0.0.1:$($ports.Db)") {
        throw "Refusing: port $($ports.Db) is not published by $container."
    }
}

function Wait-Healthy {
    foreach ($attempt in 1..90) {
        if ((docker inspect --format '{{.State.Health.Status}}' $container) -eq 'healthy') { return }
        Start-Sleep -Seconds 2
    }
    throw "$container did not become healthy."
}

function Install-Dependencies {
    if (-not (Test-Path (Join-Path $backend '.venv'))) {
        Push-Location $backend
        try { Invoke-Native { uv sync --frozen } 'uv sync' } finally { Pop-Location }
    }
    if ($Action -eq 'start' -and -not (Test-Path (Join-Path $web 'node_modules\next'))) {
        Push-Location $web
        try { Invoke-Native { pnpm install --frozen-lockfile } 'pnpm install' } finally { Pop-Location }
    }
}

function New-Secret([int]$Bytes) {
    $buffer = New-Object byte[] $Bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($buffer) } finally { $rng.Dispose() }
    -join ($buffer | ForEach-Object { $_.ToString('x2') })
}

function Invoke-Migration {
    foreach ($database in $devDb, $testDb) {
        & (Join-Path $Repo 'infrastructure\invoke-disposable-migration.ps1') -Database $database
    }
}

function Initialize-Database {
    New-Item -ItemType Directory -Force (Join-Path $sandbox 'secrets'), (Join-Path $sandbox 'tmp'), (Join-Path $sandbox 'logs') | Out-Null
    $rootFile = Join-Path $sandbox 'secrets\mariadb-root-password'
    if (-not (Test-Path $rootFile)) { [System.IO.File]::WriteAllText($rootFile, (New-Secret 32), $utf8NoBom) }
    $identity = @{ run_id = "sandbox-$key"; env_class = 'disposable_verification'; container = $container
        volume = $volume; host = '127.0.0.1'; port = $ports.Db; dev_database = $devDb; test_database = $testDb }
    [System.IO.File]::WriteAllText($identityFile, ($identity | ConvertTo-Json -Compress), $utf8NoBom)
    Set-SandboxEnvironment

    if (-not (Test-Container)) {
        $override = Join-Path $sandbox 'compose.override.yaml'
        [System.IO.File]::WriteAllText($override, @"
services:
  mariadb:
    container_name: $container
    restart: "no"
networks:
  database:
    name: $container-network
volumes:
  mariadb-data:
    name: $volume
"@, $utf8NoBom)
        Invoke-Native { docker volume create $volume | Out-Null } 'Creating the volume'
        Invoke-Native { docker compose -p $project -f (Join-Path $Repo 'infrastructure\compose.yaml') -f $override up -d } 'Starting MariaDB'
    } else {
        Invoke-Native { docker start $container | Out-Null } 'Starting MariaDB'
    }
    Wait-Healthy
    Install-Dependencies

    $revisionTable = Invoke-RootSql "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$devDb' AND table_name='alembic_version';"
    $fresh = $revisionTable -ne '1'
    & (Join-Path $Repo 'infrastructure\provision-database.ps1') -DevDatabase $devDb -TestDatabase $testDb | Out-Null
    Set-SandboxEnvironment
    Assert-SandboxTarget
    Invoke-Migration
    & (Join-Path $Repo 'infrastructure\provision-database.ps1') -DevDatabase $devDb -TestDatabase $testDb | Out-Null
    Set-SandboxEnvironment
    if ($fresh) { Write-Host 'New database migrated.' }

    if ((Invoke-RootSql "SELECT COUNT(*) FROM $devDb.platform_operator;") -eq '0') { Add-SyntheticData }
    Write-Host "Sandbox database $devDb at revision $(Invoke-RootSql "SELECT version_num FROM $devDb.alembic_version;") on 127.0.0.1:$($ports.Db)."
}

# A synthetic Platform Owner plus the synthetic Trusts, Schools and users of the workspace seed.
function Add-SyntheticData {
    $password = "Sandbox $(New-Secret 12) passphrase"
    Push-Location $backend
    try {
        Invoke-Native { uv run --frozen python -m app.platform.cli bootstrap --email "owner@$key.synthetic.example" | Out-Null } 'Owner bootstrap'
        $ownerId = (Invoke-RootSql "SELECT user_id FROM $devDb.platform_operator LIMIT 1;").Trim()
        Invoke-Native { $password | uv run --frozen python -m app.platform.cli activate-owner --user-id $ownerId --username "owner.$key" --password-stdin | Out-Null } 'Owner activation'
        $env:E2E_WS_PASSWORD = $password
        try { Invoke-Native { uv run --frozen python (Join-Path $Repo 'web\e2e\seed-workspaces.py') | Out-Null } 'Synthetic seed' }
        finally { Remove-Item Env:E2E_WS_PASSWORD }
    } finally { Pop-Location }
    [System.IO.File]::WriteAllText($loginFile, @"
Synthetic $Workstream sandbox sign-in. Valid only for this local sandbox database.
Platform Owner user name: owner.$key   (sign in at /platform)
Institutional users: see web/e2e/seed-workspaces.py
Password (all of them): $password
"@, $utf8NoBom)
    Write-Host "Synthetic data added. Sign-in details: $loginFile"
}

function Get-Processes {
    if (-not (Test-Path $processFile)) { return @() }
    # Windows PowerShell returns a JSON array as one object unless it is assigned first.
    $recorded = Get-Content $processFile -Raw | ConvertFrom-Json
    foreach ($entry in $recorded) {
        $process = Get-Process -Id $entry.Id -ErrorAction SilentlyContinue
        # The start time guards against a recycled process id.
        if ($process -and $process.StartTime.ToUniversalTime().Ticks -eq $entry.Started) { $entry }
    }
}

function Stop-Application {
    foreach ($entry in @(Get-Processes)) {
        $ErrorActionPreference = 'Continue'
        taskkill /PID $entry.Id /T /F | Out-Null
        $ErrorActionPreference = 'Stop'
        Write-Host "Stopped $($entry.Name) (process $($entry.Id))."
    }
    Remove-Item $processFile -ErrorAction SilentlyContinue
}

function Wait-Url([string]$Url) {
    foreach ($attempt in 1..90) {
        try { if ((Invoke-WebRequest $Url -UseBasicParsing -TimeoutSec 20).StatusCode -eq 200) { return } } catch {}
        Start-Sleep -Seconds 2
    }
    throw "$Url did not answer; see $sandbox\logs."
}

function Start-Server([string]$Directory, [string]$Line, [string]$Log) {
    Start-Process cmd.exe -WorkingDirectory $Directory -WindowStyle Hidden -PassThru -ArgumentList "/s /c `"$Line > `"$Log`" 2>&1`""
}

function Start-Application {
    if (@(Get-Processes).Count) { throw "$Workstream is already running. Use 'stop' first." }
    foreach ($port in $ports.Api, $ports.Web) {
        if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) {
            throw "Port $port is already in use; nothing was started."
        }
    }
    Set-SandboxEnvironment
    Assert-SandboxTarget
    # Cloudflare's published always-pass test keys: local development only.
    $env:SCHOOL_ERP_TURNSTILE_MODE = 'enforce'
    $env:SCHOOL_ERP_TURNSTILE_SECRET_KEY = '1x0000000000000000000000000000000AA'
    $env:NEXT_PUBLIC_TURNSTILE_SITE_KEY = '1x00000000000000000000AA'
    $env:SCHOOL_ERP_API_ORIGIN = "http://127.0.0.1:$($ports.Api)"
    $saved = $env:TEMP, $env:TMP
    $env:TEMP = $env:TMP = Join-Path $sandbox 'tmp'
    $logs = Join-Path $sandbox 'logs'
    try {
        # Launched through the shell so that the servers inherit no handle of the caller:
        # otherwise a captured terminal (an agent's) would wait until they exit.
        $python = Join-Path $backend '.venv\Scripts\python.exe'
        $api = Start-Server $backend "`"$python`" -m uvicorn app.main:app --host 127.0.0.1 --port $($ports.Api)" "$logs\api.log"
        $site = Start-Server $web "node node_modules/next/dist/bin/next dev --port $($ports.Web) --hostname 127.0.0.1" "$logs\web.log"
        $entries = @(
            @{ Name = 'api'; Id = $api.Id; Started = $api.StartTime.ToUniversalTime().Ticks }
            @{ Name = 'web'; Id = $site.Id; Started = $site.StartTime.ToUniversalTime().Ticks })
        [System.IO.File]::WriteAllText($processFile, (ConvertTo-Json $entries), $utf8NoBom)
    } finally { $env:TEMP, $env:TMP = $saved }
    Wait-Url "http://127.0.0.1:$($ports.Api)/api/v1/health"
    Wait-Url "http://127.0.0.1:$($ports.Web)/api/v1/health"
    Write-Host "$Workstream is running: http://$($ports.Origin):$($ports.Web)/  (Platform: /platform)"
}

$previous = @{}
Get-ChildItem Env: | Where-Object Name -like 'SCHOOL_ERP_*' | ForEach-Object { $previous[$_.Name] = $_.Value }
try {
    switch ($Action) {
        'up' { Initialize-Database }
        'start' { Initialize-Database; Start-Application }
        'stop' {
            Stop-Application
            if (Test-Container) { Invoke-Native { docker stop $container | Out-Null } 'Stopping MariaDB'; Write-Host "Stopped $container." }
        }
        'status' {
            "$Workstream  code: $Repo"
            "database $container : $(docker ps -a --filter "name=^/$container$" --format '{{.Status}}')  (127.0.0.1:$($ports.Db)/$devDb)"
            "running: $(((Get-Processes).Name) -join ', ')  web http://$($ports.Origin):$($ports.Web)  api 127.0.0.1:$($ports.Api)"
        }
        'run' {
            if (-not $Rest) { throw 'Nothing to run.' }
            if (-not (Test-Container)) { throw "No sandbox yet; run 'up' first." }
            Set-SandboxEnvironment
            Assert-SandboxTarget
            Push-Location $backend
            try { Invoke-Native { uv run --frozen @Rest } "$Rest" } finally { Pop-Location }
        }
        'reset' {
            if (-not $Force) { throw "This deletes the $Workstream sandbox database. Repeat with -Force." }
            Stop-Application
            if (Test-Container) { Invoke-Native { docker rm -f $container | Out-Null } 'Removing the container' }
            if (docker volume ls -q --filter "name=^$volume$") { Invoke-Native { docker volume rm $volume | Out-Null } 'Removing the volume' }
            Remove-Item $loginFile, (Join-Path $sandbox 'authz-clock.json') -ErrorAction SilentlyContinue
            Initialize-Database
        }
    }
} finally {
    Get-ChildItem Env: | Where-Object Name -like 'SCHOOL_ERP_*' | ForEach-Object { Remove-Item "Env:$($_.Name)" }
    foreach ($name in $previous.Keys) { Set-Item "Env:$name" $previous[$name] }
}
