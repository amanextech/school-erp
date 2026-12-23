# Proves the database setup from nothing, in a throwaway MariaDB of its own:
# provision, migrate, grant, run every test, back up, restore, and restart.
# CI runs this; developers can too. Nothing of the local developer database is
# read or changed (except that -RestoreCheck reads a dump file you name).
#
#   .\infrastructure\verify-environment.ps1
#   .\infrastructure\verify-environment.ps1 -RestoreCheck <dump.sql>
#
# -SkipRecoveryDrills stops after the tests. CI uses it on all shards but one.
#
# -RestoreCheck also restores that dump here and migrates the copy to head, as a
# rehearsal before migrating the real database.
#
# Everything created is named school-erp-verify-<random> and removed at the end.
# Needs Docker, uv, and `uv sync` already done in backend/. Works in Windows
# PowerShell 5.1 and in pwsh on Linux.

param(
    [int]$Port = 3317,
    [string]$RestoreCheck,
    [string[]]$PytestArgs,
    [switch]$SkipRecoveryDrills
)

$ErrorActionPreference = 'Stop'

# Under bounded-run.ps1 the log is the progress report: one line per test with its [done/total] count.
if (-not $PytestArgs) {
    $PytestArgs = if ($env:SCHOOL_ERP_RUN_DIR) { @('-v', '-o', 'console_output_style=count') } else { @('-q') }
}

$infrastructure = $PSScriptRoot
$backend = Join-Path (Split-Path $infrastructure -Parent) 'backend'
$runId = [guid]::NewGuid().ToString('n').Substring(0, 8)
$name = "school-erp-verify-$runId"
$container = "$name-db"
$volume = "$name-data"
$devDb = "school_erp_v_${runId}_dev"
$testDb = "school_erp_v_${runId}_test"
$work = Join-Path ([System.IO.Path]::GetTempPath()) $name
$identityFile = Join-Path $work 'disposable-env.json'
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)

if ($Port -eq 3306) { throw 'Port 3306 belongs to the developer database.' }
if ($RestoreCheck) { $RestoreCheck = (Resolve-Path $RestoreCheck).Path }

$variables = 'SCHOOL_ERP_CONTAINER', 'SCHOOL_ERP_HOME', 'SCHOOL_ERP_DB_PORT',
    'SCHOOL_ERP_SECRETS_DIR', 'SCHOOL_ERP_DB_HOST', 'SCHOOL_ERP_DB_NAME',
    'SCHOOL_ERP_DB_APP_USER', 'SCHOOL_ERP_DB_APP_PASSWORD', 'SCHOOL_ERP_DB_MIGRATOR_USER',
    'SCHOOL_ERP_DB_MIGRATOR_PASSWORD', 'SCHOOL_ERP_DB_AUTHORITY_USER',
    'SCHOOL_ERP_DB_AUTHORITY_PASSWORD', 'SCHOOL_ERP_RUN_DB_TESTS',
    'SCHOOL_ERP_REQUIRE_DB_TESTS', 'SCHOOL_ERP_DISPOSABLE',
    'SCHOOL_ERP_ENV_CLASS', 'SCHOOL_ERP_DISPOSABLE_RUN_ID',
    'SCHOOL_ERP_DISPOSABLE_IDENTITY_FILE',
    'SCHOOL_ERP_PERSISTENT_MIGRATION_APPROVED',
    'SCHOOL_ERP_PERSISTENT_MIGRATION_TARGET',
    'SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED'
# Removes the variable when there is no value. In pwsh on .NET 9, setting an empty
# value leaves it defined, and `uv --env-file` then does not fill it from the file.
function Set-EnvironmentValue([string]$Name, [string]$Value) {
    if ($Value) { Set-Item -LiteralPath "Env:$Name" -Value $Value }
    else { Remove-Item -LiteralPath "Env:$Name" -ErrorAction SilentlyContinue }
}

$saved = @{}
foreach ($variable in $variables) {
    $saved[$variable] = [Environment]::GetEnvironmentVariable($variable)
    Set-EnvironmentValue $variable ''
}

function Step([string]$Message) { Write-Host "`n=== $Message" }

# Docker Compose, Alembic and Docker logs report progress on stderr. When output is
# redirected, Windows PowerShell would treat that as a failure, so these calls are
# judged by their exit code only.
function Invoke-Native([scriptblock]$Command) {
    $ErrorActionPreference = 'Continue'
    & $Command
}

function Assert-Success([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit $LASTEXITCODE)." }
}

# The root password is read inside the container; it is never on a command line.
$rootClient = 'MYSQL_PWD=$(cat $MARIADB_ROOT_PASSWORD_FILE) exec mariadb -uroot'

function Invoke-RootSql([string]$Sql) {
    $OutputEncoding = New-Object System.Text.ASCIIEncoding
    $result = $Sql | docker exec -i $container sh -c "$rootClient -N"
    Assert-Success 'SQL'
    $result
}

function Wait-Healthy {
    foreach ($attempt in 1..90) {
        if ((docker inspect --format '{{.State.Health.Status}}' $container) -eq 'healthy') { return }
        Start-Sleep -Seconds 2
    }
    throw "$container did not become healthy."
}

function Invoke-Backend {
    $ErrorActionPreference = 'Continue'
    Push-Location $backend
    try {
        $files = $work.Replace('\', '/')
        uv run --frozen --env-file "$files/app.env" --env-file "$files/migrator.env" `
            --env-file "$files/authority.env" @args
        Assert-Success "$args"
    } finally { Pop-Location }
}

function Update-Schema([string]$Database) {
    & (Join-Path $infrastructure 'invoke-disposable-migration.ps1') -Database $Database
}

# Revision, constraints, row counts and content checksums of one database.
function Get-Fingerprint([string]$Database) {
    $tables = @(Invoke-RootSql ("SELECT table_name FROM information_schema.tables " +
        "WHERE table_schema = '$Database' AND table_name NOT LIKE '\_t\_%' ORDER BY table_name;"))
    $constraints = Invoke-RootSql ("SELECT CONCAT(constraint_type, ' ', COUNT(*)) " +
        "FROM information_schema.table_constraints WHERE table_schema = '$Database' " +
        "AND table_name NOT LIKE '\_t\_%' GROUP BY constraint_type ORDER BY constraint_type;")
    $rows = foreach ($table in $tables) {
        $count = Invoke-RootSql "SELECT COUNT(*) FROM $Database.$table;"
        $sum = (Invoke-RootSql "CHECKSUM TABLE $Database.$table;") -split "`t" | Select-Object -Last 1
        "$table rows=$count checksum=$sum"
    }
    $revision = Invoke-RootSql "SELECT version_num FROM $Database.alembic_version;"
    (@("revision $revision") + $constraints + $rows) -join "`n"
}

# Read with .NET so that Windows PowerShell and pwsh judge the same last line.
function Test-DumpComplete([string]$File) {
    $last = ''
    foreach ($line in [System.IO.File]::ReadLines($File)) {
        if ($line.Trim()) { $last = $line }
    }
    $last.StartsWith('-- Dump completed')
}

function Restore-Dump([string]$File, [string]$Database) {
    docker cp $File "${container}:/tmp/restore.sql"
    Assert-Success 'Copying the dump'
    Invoke-RootSql ("DROP DATABASE IF EXISTS $Database; CREATE DATABASE $Database " +
        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;") | Out-Null
    docker exec $container sh -c "$rootClient $Database < /tmp/restore.sql"
    Assert-Success 'Restore'
}

$compose = @('compose', '-p', $name, '-f', (Join-Path $infrastructure 'compose.yaml'),
    '-f', (Join-Path $work 'override.yaml'))
$failed = $true

try {
    # Under bounded-run.ps1: register what this run owns, so a timeout can still remove it.
    if ($env:SCHOOL_ERP_RUN_DIR) {
        Add-Content (Join-Path $env:SCHOOL_ERP_RUN_DIR 'owned.jsonl') (@{ name = $name; work = $work } | ConvertTo-Json -Compress) -Encoding utf8
    }
    Step "Disposable environment $name on 127.0.0.1:$Port"
    New-Item -ItemType Directory -Force (Join-Path $work 'secrets') | Out-Null
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    [System.IO.File]::WriteAllText((Join-Path $work 'secrets/mariadb-root-password'),
        (-join ($bytes | ForEach-Object { $_.ToString('x2') })), $utf8NoBom)
    $override = @"
services:
  mariadb:
    container_name: $container
    restart: "no"
networks:
  database:
    name: $name-network
volumes:
  mariadb-data:
    name: $volume
"@
    [System.IO.File]::WriteAllText((Join-Path $work 'override.yaml'), $override, $utf8NoBom)
    $identityPayload = @{
        run_id = $runId
        env_class = 'disposable_verification'
        container = $container
        volume = $volume
        host = '127.0.0.1'
        port = $Port
        dev_database = $devDb
        test_database = $testDb
    } | ConvertTo-Json -Compress
    [System.IO.File]::WriteAllText($identityFile, $identityPayload, $utf8NoBom)
    $env:SCHOOL_ERP_CONTAINER = $container
    $env:SCHOOL_ERP_HOME = $work
    $env:SCHOOL_ERP_DB_PORT = "$Port"
    $env:SCHOOL_ERP_SECRETS_DIR = Join-Path $work 'secrets'
    $env:SCHOOL_ERP_ENV_CLASS = 'disposable_verification'
    $env:SCHOOL_ERP_DISPOSABLE = '1'
    $env:SCHOOL_ERP_DISPOSABLE_RUN_ID = $runId
    $env:SCHOOL_ERP_DISPOSABLE_IDENTITY_FILE = $identityFile

    Step 'Start MariaDB on an empty volume'
    docker volume create $volume | Out-Null
    Assert-Success 'Creating the volume'
    Invoke-Native { docker @compose up -d }
    Assert-Success 'Starting MariaDB'
    Wait-Healthy
    Invoke-RootSql 'SELECT VERSION();'

    Step 'Provision, migrate, grant (repeated to prove it is safe)'
    & (Join-Path $infrastructure 'provision-database.ps1') -DevDatabase $devDb -TestDatabase $testDb  # warns: not migrated yet
    Update-Schema $devDb
    Update-Schema $testDb
    & (Join-Path $infrastructure 'provision-database.ps1') -DevDatabase $devDb -TestDatabase $testDb
    & (Join-Path $infrastructure 'provision-database.ps1') -DevDatabase $devDb -TestDatabase $testDb
    Update-Schema $devDb
    Invoke-Backend alembic current
    Invoke-Backend alembic check
    $roots = Invoke-RootSql "SELECT GROUP_CONCAT(host ORDER BY host) FROM mysql.user WHERE user = 'root';"
    Write-Host "root accounts for hosts: $roots"
    # compose.yaml must give a new volume no network root account.
    if ($roots -cne 'localhost') { throw "Expected root for localhost only, found: $roots" }

    Step 'All tests; a skipped test fails the run'
    $env:SCHOOL_ERP_RUN_DB_TESTS = '1'
    $env:SCHOOL_ERP_REQUIRE_DB_TESTS = '1'
    $env:SCHOOL_ERP_DB_NAME = $testDb
    try {
        Invoke-Backend pytest @PytestArgs
    } finally {
        Set-EnvironmentValue 'SCHOOL_ERP_DB_NAME' ''
        Set-EnvironmentValue 'SCHOOL_ERP_RUN_DB_TESTS' ''
        Set-EnvironmentValue 'SCHOOL_ERP_REQUIRE_DB_TESTS' ''
    }

    if (-not $SkipRecoveryDrills) {
        Step 'Back up synthetic data, restore it elsewhere, compare'
        Invoke-Backend python -m tests.seed_restore_drill
        $before = Get-Fingerprint $devDb
        docker exec $container sh -c "MYSQL_PWD=`$(cat `$MARIADB_ROOT_PASSWORD_FILE) exec mariadb-dump -uroot --single-transaction --routines --events --result-file=/tmp/backup.sql $devDb"
        Assert-Success 'Backup'
        $dump = Join-Path $work 'backup.sql'
        docker cp "${container}:/tmp/backup.sql" $dump
        Assert-Success 'Copying the backup'
        # A complete dump ends with mariadb-dump's marker, and the copy is the whole file.
        $inContainer = [long](docker exec $container stat -c %s /tmp/backup.sql)
        Assert-Success 'Sizing the backup'
        $copied = (Get-Item -LiteralPath $dump).Length
        if ($copied -ne $inContainer) { throw "The dump was copied incompletely: $copied of $inContainer bytes." }
        if (-not (Test-DumpComplete $dump)) { throw "The dump is incomplete ($copied bytes, no completion marker)." }
        Restore-Dump $dump 'school_erp_restore'
        if ((Get-Fingerprint 'school_erp_restore') -cne $before) { throw 'The restored copy differs.' }
        Write-Host $before

        Step 'Recover in place: replace the (disposable) database from the dump and re-grant'
        Restore-Dump $dump $devDb
        & (Join-Path $infrastructure 'provision-database.ps1') -DevDatabase $devDb -TestDatabase $testDb
        Invoke-Backend alembic check
        if ((Get-Fingerprint $devDb) -cne $before) { throw 'The recovered database differs.' }

        Step 'Data survives a restart'
        docker restart $container | Out-Null
        Assert-Success 'Restart'
        Wait-Healthy
        if ((Get-Fingerprint $devDb) -cne $before) { throw 'Data changed across a restart.' }
        Write-Host 'Unchanged after restart.'

        Step 'A damaged backup is detected and fails to restore'
        $damaged = Join-Path $work 'damaged.sql'
        $whole = [System.IO.File]::ReadAllText($dump)
        # The client accepts a file cut between statements or inside a comment, so cut
        # inside a table definition rather than wherever a fixed fraction happens to land.
        $table = $whole.IndexOf('CREATE TABLE', [int]($whole.Length * 0.5))
        if ($table -lt 0) { $table = $whole.LastIndexOf('CREATE TABLE') }
        if ($table -lt 0) { throw 'The dump has no table definition to cut.' }
        $cut = $whole.IndexOf(',', $table) + 1
        [System.IO.File]::WriteAllText($damaged, $whole.Substring(0, $cut), $utf8NoBom)
        if (Test-DumpComplete $damaged) { throw 'The truncation was not detected.' }
        docker cp $damaged "${container}:/tmp/damaged.sql"
        Assert-Success 'Copying the damaged dump'
        Invoke-RootSql 'CREATE DATABASE school_erp_damaged;' | Out-Null
        Invoke-Native { docker exec $container sh -c "$rootClient school_erp_damaged < /tmp/damaged.sql 2>/dev/null" }
        if ($LASTEXITCODE -eq 0) { throw 'A truncated dump restored without an error.' }
        Invoke-RootSql 'DROP DATABASE school_erp_damaged;' | Out-Null
        if ((Get-Fingerprint $devDb) -cne $before) { throw 'The source database changed.' }
        Write-Host 'Rejected, and the source database is unchanged.'

        if ($RestoreCheck) {
            Step "Rehearsal: restore $(Split-Path $RestoreCheck -Leaf), then migrate the copy"
            Restore-Dump $RestoreCheck $devDb
            Write-Host "Restored as taken:`n$(Get-Fingerprint $devDb)"
            Update-Schema $devDb
            Invoke-Backend alembic check
            & (Join-Path $infrastructure 'provision-database.ps1') -DevDatabase $devDb -TestDatabase $testDb
            Write-Host "After upgrade:`n$(Get-Fingerprint $devDb)"
        }
    }

    $failed = $false
    $covered = if ($SkipRecoveryDrills) { 'clean setup and tests (recovery drills not run)' }
        else { 'clean setup, tests, backup restore and restart' }
    Write-Host "`nVERIFIED: $covered."
} finally {
    # Cleanup always runs to the end.
    $ErrorActionPreference = 'Continue'
    if ($failed -and (Test-Path (Join-Path $work 'override.yaml'))) {
        Write-Host "`n--- MariaDB log (last 40 lines)"
        docker logs --tail 40 $container
    }
    if ($name -like 'school-erp-verify-*') {
        if (Test-Path (Join-Path $work 'override.yaml')) { docker @compose down | Out-Null }
        docker volume rm $volume | Out-Null
        Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
        Write-Host "Removed the disposable environment $name."
    }
    foreach ($variable in $variables) {
        Set-EnvironmentValue $variable $saved[$variable]
    }
}
