# Runs Alembic migrations against a verified disposable MariaDB database.
# Refuses to run unless disposable environment variables are explicitly set.
# Respects the hardened 0022 migration contract by passing explicit
# -x school_0022_unapplied=confirmed and -x school_admin_targets=<targets>.

param(
    [Parameter(Mandatory = $true)]
    [string]$Database,
    [string]$Revision = 'head',
    [string]$SchoolAdminTargets = 'none'
)

$ErrorActionPreference = 'Stop'

if ($env:SCHOOL_ERP_DISPOSABLE -ne '1' -or $env:SCHOOL_ERP_ENV_CLASS -ne 'disposable_verification') {
    throw 'Refusing disposable migration: SCHOOL_ERP_DISPOSABLE=1 and SCHOOL_ERP_ENV_CLASS=disposable_verification are required.'
}
if (-not $env:SCHOOL_ERP_HOME) {
    throw 'Refusing disposable migration: SCHOOL_ERP_HOME is not set.'
}
if ($Database -in 'school_erp_dev', 'school_erp_test') {
    throw "Refusing disposable migration: '$Database' is a persistent database name."
}

$backend = Join-Path (Split-Path $PSScriptRoot -Parent) 'backend'
$files = $env:SCHOOL_ERP_HOME.Replace('\', '/')

$ErrorActionPreference = 'Continue'
Push-Location $backend
$env:SCHOOL_ERP_DB_NAME = $Database
try {
    uv run --frozen --env-file "$files/app.env" --env-file "$files/migrator.env" `
        --env-file "$files/authority.env" `
        alembic -x school_0022_unapplied=confirmed -x "school_admin_targets=$SchoolAdminTargets" `
        upgrade $Revision
    if ($LASTEXITCODE -ne 0) {
        throw "Disposable migration ($Database -> $Revision) failed (exit $LASTEXITCODE)."
    }
} finally {
    Remove-Item -LiteralPath Env:SCHOOL_ERP_DB_NAME -ErrorAction SilentlyContinue
    Pop-Location
}
