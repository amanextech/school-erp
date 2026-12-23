# Full-stack browser acceptance in a throwaway environment (FOUNDATION-CLOSURE-002).
#
#   .\infrastructure\e2e-environment.ps1                 # provision, run Playwright, remove
#   .\infrastructure\e2e-environment.ps1 -Hold           # keep the stack until <work>\stop exists
#
# Creates its own MariaDB container/volume/network (school-erp-verify-e2e-<random>), migrates a
# fresh database to head with the scoped grants, bootstraps and activates a *synthetic*
# Platform Owner through the real CLI (password generated per run, passed on stdin,
# never on a command line), then starts FastAPI and a production Next.js build on
# isolated ports with capture-only email/SMS delivery writing to a per-run directory.
# Playwright (installed Edge, no browser download) drives the rendered UI and reads
# captured codes from that directory: there is no OTP endpoint in the application.
# Nothing of the developer database (port 3306, school-erp-mariadb, school_erp_dev,
# school_erp_test) is read or changed. Everything created is removed at the end.
#
#   .\infrastructure\e2e-environment.ps1 -Turnstile      # SEC-BOT-001: bot protection enforced
#
# -Turnstile builds the web app with Cloudflare's published always-pass *test* site key and
# starts FastAPI with the matching published *test* secret (SCHOOL_ERP_TURNSTILE_MODE=enforce),
# so every sign-in, registration and recovery step solves a real Turnstile widget and is
# verified against Cloudflare's real Siteverify endpoint. It needs outbound HTTPS to
# challenges.cloudflare.com. No live keys are used; production startup refuses test secrets.

param(
    [int]$DbPort = 3323,
    [int]$ApiPort = 8011,
    [int]$WebPort = 3011,
    [switch]$Hold,
    [switch]$SkipBuild,
    [switch]$Turnstile,
    [string]$ReportDir,
    [string]$SeedScript = '',
    [string[]]$PlaywrightArgs = @()
)

$ErrorActionPreference = 'Stop'

$infrastructure = $PSScriptRoot
$root = Split-Path $infrastructure -Parent
$backend = Join-Path $root 'backend'
$web = Join-Path $root 'web'
$runId = [guid]::NewGuid().ToString('n').Substring(0, 8)
# The disposable-target guard accepts only school-erp-verify-* containers.
$name = "school-erp-verify-e2e-$runId"
$container = "$name-db"
$volume = "$name-data"
$devDb = "school_erp_e2e_${runId}_dev"
$testDb = "school_erp_e2e_${runId}_test"
$work = Join-Path ([System.IO.Path]::GetTempPath()) $name
$identityFile = Join-Path $work 'disposable-env.json'
$captureDir = Join-Path $work "capture-$runId"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
if (-not $ReportDir) {
    $ReportDir = Join-Path $env:LOCALAPPDATA "SchoolERP\reports\FOUNDATION-CLOSURE-002-$runId"
}

foreach ($p in @($DbPort, $ApiPort, $WebPort)) {
    if ($p -in 3306, 8000, 3000) { throw "Port $p belongs to the developer stack." }
}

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
    'SCHOOL_ERP_PERSISTENT_BACKUP_VERIFIED',
    'SCHOOL_ERP_ENV', 'SCHOOL_ERP_COOKIE_SECURE', 'SCHOOL_ERP_DELIVERY_CAPTURE',
    'SCHOOL_ERP_DELIVERY_CAPTURE_DIR', 'SCHOOL_ERP_DELIVERY_CAPTURE_RUN_ID',
    'SCHOOL_ERP_API_ORIGIN', 'E2E_BASE_URL', 'E2E_CAPTURE_FILE', 'E2E_OWNER_USERNAME',
    'E2E_OWNER_PASSWORD', 'E2E_OWNER_EMAIL', 'E2E_RUN_ID', 'E2E_REPORT_DIR',
    'SCHOOL_ERP_TURNSTILE_MODE', 'SCHOOL_ERP_TURNSTILE_SECRET_KEY',
    'NEXT_PUBLIC_TURNSTILE_SITE_KEY', 'E2E_TURNSTILE'
$saved = @{}
foreach ($variable in $variables) {
    $saved[$variable] = [Environment]::GetEnvironmentVariable($variable)
    [Environment]::SetEnvironmentVariable($variable, $null)
}

function Step([string]$Message) { Write-Host "`n=== $Message" }
function Invoke-Native([scriptblock]$Command) { $ErrorActionPreference = 'Continue'; & $Command }
function Assert-Success([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit $LASTEXITCODE)." }
}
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
function Get-EnvFiles {
    $files = $work.Replace('\', '/')
    @('--env-file', "$files/app.env", '--env-file', "$files/migrator.env", '--env-file', "$files/authority.env")
}
function Invoke-Backend {
    $ErrorActionPreference = 'Continue'
    Push-Location $backend
    try {
        $envFiles = Get-EnvFiles
        uv run --frozen @envFiles @args
        Assert-Success "$args"
    } finally { Pop-Location }
}
function New-Secret([int]$Bytes = 24) {
    $buffer = New-Object byte[] $Bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($buffer) } finally { $rng.Dispose() }
    [Convert]::ToBase64String($buffer).TrimEnd('=').Replace('+', 'x').Replace('/', 'y')
}
function Wait-Http([string]$Url, [int]$Seconds = 120) {
    foreach ($attempt in 1..$Seconds) {
        try {
            $r = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 3
            if ($r.StatusCode -lt 500) { return }
        } catch { }
        Start-Sleep -Seconds 1
    }
    throw "$Url did not answer."
}

$compose = @('compose', '-p', $name, '-f', (Join-Path $infrastructure 'compose.yaml'),
    '-f', (Join-Path $work 'override.yaml'))
$processes = @()
$failed = $true

try {
    # Under bounded-run.ps1: register what this run owns, so a timeout can still remove it.
    if ($env:SCHOOL_ERP_RUN_DIR) {
        Add-Content (Join-Path $env:SCHOOL_ERP_RUN_DIR 'owned.jsonl') (@{ name = $name; work = $work } | ConvertTo-Json -Compress) -Encoding utf8
    }
    Step "Disposable full-stack environment $name (db $DbPort, api $ApiPort, web $WebPort)"
    New-Item -ItemType Directory -Force (Join-Path $work 'secrets') | Out-Null
    New-Item -ItemType Directory -Force $captureDir | Out-Null
    New-Item -ItemType Directory -Force $ReportDir | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $work 'secrets/mariadb-root-password'), (New-Secret 32), $utf8NoBom)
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
        run_id = $runId; env_class = 'disposable_verification'; container = $container
        volume = $volume; host = '127.0.0.1'; port = $DbPort
        dev_database = $devDb; test_database = $testDb
    } | ConvertTo-Json -Compress
    [System.IO.File]::WriteAllText($identityFile, $identityPayload, $utf8NoBom)
    $env:SCHOOL_ERP_CONTAINER = $container
    $env:SCHOOL_ERP_HOME = $work
    $env:SCHOOL_ERP_DB_PORT = "$DbPort"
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

    Step 'Provision, migrate to head, grant'
    & (Join-Path $infrastructure 'provision-database.ps1') -DevDatabase $devDb -TestDatabase $testDb
    & (Join-Path $infrastructure 'invoke-disposable-migration.ps1') -Database $devDb
    $env:SCHOOL_ERP_DB_NAME = $devDb
    & (Join-Path $infrastructure 'provision-database.ps1') -DevDatabase $devDb -TestDatabase $testDb
    Invoke-Backend alembic current
    Invoke-Backend alembic check
    $tables = Invoke-RootSql "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = '$devDb';"
    $revision = Invoke-RootSql "SELECT version_num FROM $devDb.alembic_version;"
    $grants = Invoke-RootSql "SELECT COUNT(*) FROM mysql.tables_priv WHERE Db = '$devDb';"
    Write-Host "database $devDb revision $revision tables $tables table-grants $grants"

    Step 'Bootstrap and activate the synthetic Platform Owner through the CLI'
    $ownerEmail = "owner.$runId@synthetic.example"
    $ownerUsername = "owner.$runId"
    $ownerPassword = "E2E $(New-Secret 18) passphrase"
    Invoke-Backend python -m app.platform.cli bootstrap --email $ownerEmail
    # Second bootstrap must be refused.
    Push-Location $backend
    try {
        $envFiles = Get-EnvFiles
        $ErrorActionPreference = 'Continue'
        uv run --frozen @envFiles python -m app.platform.cli bootstrap --email "again.$runId@synthetic.example" 2>&1 | Out-Host
        if ($LASTEXITCODE -eq 0) { throw 'A second bootstrap was accepted.' }
        Write-Host "second bootstrap refused (exit $LASTEXITCODE)"
        $ErrorActionPreference = 'Stop'
        $ownerId = (Invoke-RootSql "SELECT user_id FROM $devDb.platform_operator LIMIT 1;").Trim()
        $ErrorActionPreference = 'Continue'
        # Without --password-stdin and without a terminal the command refuses.
        $null | uv run --frozen @envFiles python -m app.platform.cli activate-owner --user-id $ownerId --username $ownerUsername 2>&1 | Out-Host
        if ($LASTEXITCODE -eq 0) { throw 'Activation without a password source was accepted.' }
        # A weak password is refused and leaves nothing behind.
        "short" | uv run --frozen @envFiles python -m app.platform.cli activate-owner --user-id $ownerId --username $ownerUsername --password-stdin 2>&1 | Out-Host
        if ($LASTEXITCODE -eq 0) { throw 'A weak owner password was accepted.' }
        $ownerPassword | uv run --frozen @envFiles python -m app.platform.cli activate-owner --user-id $ownerId --username $ownerUsername --password-stdin 2>&1 | Out-Host
        Assert-Success 'Owner activation'
        $ownerPassword | uv run --frozen @envFiles python -m app.platform.cli activate-owner --user-id $ownerId --username "other.$runId" --password-stdin 2>&1 | Out-Host
        if ($LASTEXITCODE -eq 0) { throw 'A second activation was accepted.' }
        Write-Host 'repeat activation refused'
    } finally { $ErrorActionPreference = 'Stop'; Pop-Location }
    $verifiedAt = (Invoke-RootSql "SELECT COALESCE(email_verified_at, 'NULL') FROM $devDb.user_account WHERE id = $ownerId;").Trim()
    if ($verifiedAt -ne 'NULL') { throw 'Activation must not verify the email.' }
    Write-Host "owner user id $ownerId activated; email_verified_at is NULL until verified in the app"

    if (-not [string]::IsNullOrWhiteSpace($SeedScript)) {
        Step "Run disposable seed script $SeedScript"
        $seedPath = if ([System.IO.Path]::IsPathRooted($SeedScript)) { $SeedScript } else { Join-Path $root $SeedScript }
        $env:SCHOOL_ERP_DELIVERY_CAPTURE_DIR = $captureDir
        try {
            Invoke-Backend python $seedPath
        } finally {
            $env:SCHOOL_ERP_DELIVERY_CAPTURE_DIR = $null
        }
    }

    Step 'Start FastAPI with capture-only delivery'
    $apiLog = Join-Path $work 'api.log'
    $apiEnv = @{
        SCHOOL_ERP_DB_NAME = $devDb; SCHOOL_ERP_ENV = 'development'; SCHOOL_ERP_COOKIE_SECURE = 'false'
        SCHOOL_ERP_DELIVERY_CAPTURE = 'file'; SCHOOL_ERP_DELIVERY_CAPTURE_DIR = $captureDir
        SCHOOL_ERP_DELIVERY_CAPTURE_RUN_ID = $runId
    }
    if ($Turnstile) {
        # Cloudflare's published always-pass TEST secret (not a credential). Refused in production.
        $apiEnv.SCHOOL_ERP_TURNSTILE_MODE = 'enforce'
        $apiEnv.SCHOOL_ERP_TURNSTILE_SECRET_KEY = '1x0000000000000000000000000000000AA'
    }
    foreach ($k in $apiEnv.Keys) { [Environment]::SetEnvironmentVariable($k, $apiEnv[$k]) }
    $envFiles = Get-EnvFiles
    $apiArgs = @('run', '--frozen') + $envFiles + @('uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$ApiPort", '--no-access-log')
    $processes += Start-Process -FilePath 'uv' -ArgumentList $apiArgs -WorkingDirectory $backend `
        -RedirectStandardOutput $apiLog -RedirectStandardError "$apiLog.err" -PassThru -WindowStyle Hidden
    Wait-Http "http://127.0.0.1:$ApiPort/api/v1/health"
    foreach ($k in $apiEnv.Keys) { [Environment]::SetEnvironmentVariable($k, $null) }
    Write-Host "FastAPI ready on 127.0.0.1:$ApiPort"

    Step 'Build and start Next.js against the isolated API'
    $env:SCHOOL_ERP_API_ORIGIN = "http://127.0.0.1:$ApiPort"
    # The public site key is compiled into the build: -Turnstile needs a fresh build.
    if ($Turnstile) {
        if ($SkipBuild) { throw '-Turnstile needs a fresh build (the site key is compiled in); drop -SkipBuild.' }
        $env:NEXT_PUBLIC_TURNSTILE_SITE_KEY = '1x00000000000000000000AA'
    }
    Push-Location $web
    try {
        if (-not $SkipBuild) { Invoke-Native { pnpm exec next build | Out-Host }; Assert-Success 'next build' }
    } finally { Pop-Location }
    $webLog = Join-Path $work 'web.log'
    $processes += Start-Process -FilePath 'cmd.exe' -ArgumentList '/c', "pnpm exec next start -p $WebPort -H 127.0.0.1" `
        -WorkingDirectory $web -RedirectStandardOutput $webLog -RedirectStandardError "$webLog.err" -PassThru -WindowStyle Hidden
    Wait-Http "http://127.0.0.1:$WebPort/login"
    $proxied = Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:$WebPort/api/v1/health"
    Write-Host "Next.js ready on 127.0.0.1:$WebPort; proxy /api/v1/health -> $($proxied.StatusCode)"

    $env:E2E_BASE_URL = "http://localhost:$WebPort"
    $env:E2E_CAPTURE_FILE = Join-Path $captureDir 'outbox.jsonl'
    $env:E2E_OWNER_USERNAME = $ownerUsername
    $env:E2E_OWNER_PASSWORD = $ownerPassword
    $env:E2E_OWNER_EMAIL = $ownerEmail
    $env:E2E_RUN_ID = $runId
    $env:E2E_REPORT_DIR = $ReportDir
    if ($Turnstile) { $env:E2E_TURNSTILE = '1' }
    # Failure snapshots may hold typed field values: they stay in the work directory, which
    # teardown deletes. Only the JSON result and deliberate screenshots are kept.
    $env:E2E_OUTPUT_DIR = Join-Path $work 'playwright-output'

    $playwrightExit = 0
    if ($Hold) {
        $holdFile = Join-Path $work 'hold.env'
        [System.IO.File]::WriteAllText($holdFile, (@(
            "E2E_BASE_URL=$env:E2E_BASE_URL", "E2E_CAPTURE_FILE=$env:E2E_CAPTURE_FILE",
            "E2E_OWNER_USERNAME=$ownerUsername", "E2E_OWNER_PASSWORD=$ownerPassword",
            "E2E_OWNER_EMAIL=$ownerEmail", "E2E_RUN_ID=$runId", "E2E_REPORT_DIR=$ReportDir",
            "E2E_OUTPUT_DIR=$env:E2E_OUTPUT_DIR", "E2E_TURNSTILE=$env:E2E_TURNSTILE"
        ) -join "`n") + "`n", $utf8NoBom)
        Write-Host "HOLDING. Environment file: $holdFile. Create $work\stop to tear down."
        while (-not (Test-Path (Join-Path $work 'stop'))) { Start-Sleep -Seconds 2 }
    } else {
        Step 'Playwright browser acceptance'
        Push-Location $web
        try {
            Invoke-Native { pnpm exec playwright test -c e2e/playwright.config.ts @PlaywrightArgs | Out-Host }
            $playwrightExit = $LASTEXITCODE
        } finally { Pop-Location }
    }

    # No password may appear in the server logs or in the kept report (the test passwords
    # are derived from the run id in e2e/support.ts).
    $secrets = @($ownerPassword, "Synthetic E2E passphrase $runId", "Changed synthetic passphrase $runId")
    $scanned = @("$apiLog*", "$webLog*")
    if (Test-Path $ReportDir) { $scanned += @(Get-ChildItem -Recurse -File $ReportDir | ForEach-Object FullName) }
    $leaks = @(Select-String -Path $scanned -SimpleMatch -Pattern $secrets -ErrorAction SilentlyContinue)
    if ($leaks.Count) { throw "A test password appeared in $($leaks[0].Path)." }
    Write-Host 'Server logs and the kept report checked: no test password appears.'
    if ($playwrightExit -ne 0) { throw "Playwright failed (exit $playwrightExit)." }
    $failed = $false
    Write-Host "`nE2E VERIFIED. Sanitized report: $ReportDir"
} finally {
    $ErrorActionPreference = 'Continue'
    foreach ($process in $processes) {
        if ($process -and -not $process.HasExited) { & taskkill /PID $process.Id /T /F | Out-Null }
    }
    if ($failed) {
        foreach ($log in @("$work\api.log.err", "$work\web.log.err")) {
            if (Test-Path $log) { Write-Host "--- $log (last 30 lines)"; Get-Content $log -Tail 30 }
        }
    }
    if ($name -like 'school-erp-verify-e2e-*') {
        if (Test-Path (Join-Path $work 'override.yaml')) { docker @compose down | Out-Null }
        docker volume rm $volume | Out-Null
        Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
        Write-Host "Removed the disposable environment $name (captured messages included)."
    }
    foreach ($variable in $variables) {
        [Environment]::SetEnvironmentVariable($variable, $saved[$variable])
    }
}
