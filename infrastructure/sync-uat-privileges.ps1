# Synchronizes least-privilege database grants for the single dedicated UAT database
# (school_erp_uat) using the shared definitions in infrastructure/grant-definitions.ps1
# (including infrastructure/grants/*.ps1, e.g. student.ps1).
#
# By default this script runs in READ-ONLY PREVIEW mode and prints the current vs. desired
# grants without modifying anything. Pass -Apply to execute the synchronization.
#
# Sequence for UAT changes (UAT-AD-004):
#   1. Backup
#   2. Migration rehearsal (disposable database)
#   3. Explicit migration approval
#   4. Migration (alembic upgrade head)
#   5. Privilege synchronization (preview first, then -Apply)
#   6. Independent verification
#
# Security guarantees:
#   - Targets only school_erp_uat (unless -AllowDisposableDatabase is explicitly passed for
#     a disposable test database matching ^school_erp_v_[a-z0-9_]+$).
#   - Refuses school_erp_dev and school_erp_test unconditionally.
#   - Reuses existing identities (school_erp_migrator, school_erp_app, school_erp_authority);
#     never creates users or rotates passwords.
#   - Never grants DELETE or schema modification rights to school_erp_app or school_erp_authority.
#   - Scopes school_erp_migrator strictly to the single target database.
#   - Never grants _t_scratch in UAT.
#   - Safely skips missing tables/columns from incomplete migrations and reports them.
#   - Reads the MariaDB root password inside the container from $MARIADB_ROOT_PASSWORD_FILE
#     via stdin SQL so credentials never appear in command lines or logs.

param(
    [string]$Database = 'school_erp_uat',
    [string]$Container = '',
    [string]$SnapshotDir = '',
    [switch]$Apply,
    [switch]$AllowDisposableDatabase
)

$ErrorActionPreference = 'Stop'

if ($Database -notmatch '^[a-z0-9_]+$') {
    throw 'Database name must contain only lowercase letters, digits, and underscores.'
}
if ($Database -in @('school_erp_dev', 'school_erp_test')) {
    throw "Refusing to synchronize persistent local database '$Database'."
}
if ($Database -ne 'school_erp_uat') {
    if (-not $AllowDisposableDatabase) {
        throw "Refusing target '$Database': this procedure targets only 'school_erp_uat' (use -AllowDisposableDatabase for disposable test runs only)."
    }
    if ($Database -notmatch '^school_erp_v_[a-z0-9_]+$') {
        throw "Refusing disposable target '$Database': name must match '^school_erp_v_[a-z0-9_]+$'."
    }
}

if (-not $Container) {
    throw 'Specify -Container <mariadb-container-name>.'
}
if ($Container -eq 'school-erp-mariadb' -and $AllowDisposableDatabase) {
    throw 'Refusing persistent local container school-erp-mariadb with -AllowDisposableDatabase.'
}

. (Join-Path $PSScriptRoot 'grant-definitions.ps1')

if ((docker inspect --format '{{.State.Health.Status}}' $Container) -ne 'healthy') {
    throw "$Container is not healthy."
}

$OutputEncoding = New-Object System.Text.ASCIIEncoding
$shell = 'MYSQL_PWD=$(cat $MARIADB_ROOT_PASSWORD_FILE) exec mariadb -uroot'

function Invoke-MariaDbQuery([string]$Sql) {
    $result = @($Sql | docker exec -i $Container sh -c "$shell -N")
    if ($LASTEXITCODE -ne 0) {
        throw 'MariaDB query failed.'
    }
    return $result
}

function Invoke-MariaDbExec([string]$Sql) {
    $Sql | docker exec -i $Container sh -c $shell
    if ($LASTEXITCODE -ne 0) {
        throw 'MariaDB command failed.'
    }
}

$escapedDb = $Database.Replace('_', '\_')
$dbExists = Invoke-MariaDbQuery "SELECT SCHEMA_NAME FROM information_schema.schemata WHERE schema_name = '$Database';"
if (-not ($dbExists -contains $Database)) {
    throw "Target database '$Database' does not exist."
}

$requiredUsers = @('school_erp_migrator', 'school_erp_app', 'school_erp_authority')
$existingUsers = Invoke-MariaDbQuery "SELECT User FROM mysql.user WHERE Host = '%' AND User IN ('school_erp_migrator', 'school_erp_app', 'school_erp_authority');"
foreach ($u in $requiredUsers) {
    if ($existingUsers -notcontains $u) {
        throw "Required existing database account '$u'@'%' was not found. This script does not create accounts."
    }
}

$existingTables = Invoke-MariaDbQuery "SELECT table_name FROM information_schema.tables WHERE table_schema = '$Database';"
$existingColumns = Invoke-MariaDbQuery "SELECT CONCAT(table_name, '.', column_name) FROM information_schema.columns WHERE table_schema = '$Database';"

# Build desired GRANT statements (without trailing semicolons for comparison, with for execution).
$desiredByUser = [ordered]@{
    school_erp_migrator = @(
        "GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, ALTER, DROP, INDEX, REFERENCES ON ``$escapedDb``.* TO ``school_erp_migrator``@``%``"
        "GRANT CREATE, TRIGGER ON ``$Database``.``authorization_clock`` TO ``school_erp_migrator``@``%``"
        "GRANT CREATE, TRIGGER ON ``$Database``.``academic_template`` TO ``school_erp_migrator``@``%``"
        "GRANT CREATE, TRIGGER ON ``$Database``.``academic_template_version`` TO ``school_erp_migrator``@``%``"
    )
    school_erp_app = @()
    school_erp_authority = @()
}

$missing = @()
$tableGrantCount = 0

foreach ($user in $writers.Keys) {
    $userGrants = @("GRANT SELECT ON ``$escapedDb``.* TO ``$user``@``%``")
    foreach ($table in $writers[$user].Keys) {
        if ($existingTables -notcontains $table) {
            $missing += "$Database.$table"
            continue
        }
        $insert, $update = $writers[$user][$table]
        $privileges = @()
        foreach ($pair in @(@('INSERT', $insert), @('UPDATE', $update))) {
            $verb, $list = $pair
            if ($list -eq '*') { $privileges += $verb; continue }
            if (-not $list) { continue }
            $names = $list -split ', '
            $present = @($names | Where-Object { $existingColumns -contains "$table.$_" })
            $missing += @($names | Where-Object { $present -notcontains $_ } |
                ForEach-Object { "$Database.$table.$_" })
            if ($present) {
                $quotedCols = ($present | ForEach-Object { "``$_``" }) -join ', '
                $privileges += "$verb ($quotedCols)"
            }
        }
        if (-not $privileges) { continue }
        $userGrants += "GRANT $($privileges -join ', ') ON ``$Database``.``$table`` TO ``$user``@``%``"
        $tableGrantCount++
    }
    $desiredByUser[$user] = $userGrants
}

function Split-TopLevelCsv([string]$Text) {
    $items = @()
    $depth = 0
    $current = New-Object System.Text.StringBuilder
    foreach ($ch in $Text.ToCharArray()) {
        if ($ch -eq '(') { $depth++ }
        elseif ($ch -eq ')') { $depth-- }
        if ($ch -eq ',' -and $depth -eq 0) {
            $token = $current.ToString().Trim()
            if ($token) { $items += $token }
            [void]$current.Clear()
        } else {
            [void]$current.Append($ch)
        }
    }
    $tail = $current.ToString().Trim()
    if ($tail) { $items += $tail }
    return $items
}

function Normalize-Grant([string]$Line) {
    # Semantically normalize MariaDB GRANT statements for drift-free comparison
    # without suppressing genuine differences in privileges, columns, target, or grantee.
    $clean = ($Line.Trim().TrimEnd(';') -replace '\s+', ' ')
    if ($clean -notmatch '^GRANT (.+) ON (.+) TO (.+)$') {
        return $clean
    }
    $privRaw = $Matches[1].Trim()
    $targetRaw = $Matches[2].Trim()
    $granteeRaw = $Matches[3].Trim()

    # Canonicalize privileges and any column lists (sorted, unquoted, uppercase verb).
    $privItems = @(Split-TopLevelCsv $privRaw | ForEach-Object {
        if ($_ -match '^([A-Za-z ]+?)\s*\((.+)\)$') {
            $verb = ($Matches[1].Trim() -replace '\s+', ' ').ToUpperInvariant()
            $cols = @($Matches[2] -split ',' | ForEach-Object { $_.Trim().Trim('`') } | Where-Object { $_ } | Sort-Object)
            "$verb ($($cols -join ', '))"
        } else {
            ($_ -replace '\s+', ' ').ToUpperInvariant()
        }
    } | Sort-Object)

    # Canonicalize target: unquote identifiers and collapse MariaDB escaped underscores (\\_, \_).
    $targetParts = @($targetRaw -split '\.' | ForEach-Object {
        $part = $_.Trim().Trim('`')
        $part = $part -replace '\\\\_', '_'
        $part = $part -replace '\\_', '_'
        $part
    })
    $targetNorm = $targetParts -join '.'

    # Canonicalize grantee (unquote user and host).
    $granteeNorm = ($granteeRaw -replace '`', '')

    return "GRANT $($privItems -join ', ') ON $targetNorm TO $granteeNorm"
}

$mode = if ($Apply) { 'APPLY' } else { 'PREVIEW (read-only)' }
Write-Host "=== UAT Privilege Synchronization [$mode] target=$Database container=$Container ==="

$currentByUser = [ordered]@{}
$totalAdditions = 0
$totalRemovals = 0

foreach ($user in $requiredUsers) {
    $rawCurrent = Invoke-MariaDbQuery "SHOW GRANTS FOR '$user'@'%';"
    $currentNorm = @($rawCurrent | ForEach-Object { Normalize-Grant $_ } | Where-Object { $_ -notmatch '^GRANT USAGE ON \*\.\*' })
    $desiredNorm = @($desiredByUser[$user] | ForEach-Object { Normalize-Grant $_ })
    $currentByUser[$user] = $currentNorm

    $toAdd = @($desiredNorm | Where-Object { $currentNorm -notcontains $_ })
    $toRemove = @($currentNorm | Where-Object { $desiredNorm -notcontains $_ })

    Write-Host "`n[$user] current=$($currentNorm.Count) desired=$($desiredNorm.Count) add=$($toAdd.Count) remove=$($toRemove.Count)"
    foreach ($line in $toRemove) {
        Write-Host "  - $line"
        $totalRemovals++
    }
    foreach ($line in $toAdd) {
        Write-Host "  + $line"
        $totalAdditions++
    }
}

$uniqueMissing = @($missing | Sort-Object -Unique)
if ($uniqueMissing.Count -gt 0) {
    Write-Warning "Incomplete migration objects skipped ($($uniqueMissing.Count)): $($uniqueMissing -join ', ')"
}

if (-not $Apply) {
    Write-Host "`nPreview complete (no changes made). Re-run with -Apply after verifying the diff."
    Write-Host "Summary: table_grants=$tableGrantCount add=$totalAdditions remove=$totalRemovals missing_objects=$($uniqueMissing.Count)"
    return
}

# Validate migrator scope before capturing snapshot or mutating any account.
$migratorOtherDbGrants = @($currentByUser['school_erp_migrator'] | Where-Object {
    $_ -notmatch ("^GRANT .+ ON " + [regex]::Escape("$Database."))
})
if ($migratorOtherDbGrants.Count -gt 0) {
    throw "Refusing to modify school_erp_migrator: unexpected grants outside '$Database' detected ($($migratorOtherDbGrants -join ' | ')). Resolve manually."
}

# Capture a protected pre-change grant snapshot before mutating anything (R2-03).
# MariaDB privilege statements (REVOKE/GRANT) are non-transactional, so this snapshot
# is the authoritative recovery record if a mid-apply failure occurs.
if (-not $SnapshotDir) {
    $SnapshotDir = Join-Path ([System.IO.Path]::GetTempPath()) 'veenakshara-uat-grant-snapshots'
}
New-Item -ItemType Directory -Force -Path $SnapshotDir | Out-Null
$timestamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$snapshotPath = Join-Path $SnapshotDir "grants-snapshot-$Database-$timestamp.json"
$snapshotRaw = [ordered]@{}
foreach ($user in $requiredUsers) {
    $snapshotRaw[$user] = @(Invoke-MariaDbQuery "SHOW GRANTS FOR '$user'@'%';" |
        Where-Object { $_ -notmatch '^GRANT USAGE ON \*\.\*' })
}
$snapshotDoc = [ordered]@{
    captured_at_utc = (Get-Date).ToUniversalTime().ToString('o')
    database        = $Database
    container       = $Container
    accounts        = $snapshotRaw
}
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($snapshotPath, ($snapshotDoc | ConvertTo-Json -Depth 5), $utf8NoBom)
# Restrict snapshot file permissions (best effort).
if ($IsLinux -or $IsMacOS) {
    & chmod 600 $snapshotPath 2>$null
} else {
    $currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    & icacls $snapshotPath /inheritance:r /grant:r "${currentUser}:(R,W)" 2>$null | Out-Null
}
Write-Host "`nCaptured pre-change grant snapshot: $snapshotPath"

# Apply account-by-account with clear non-transactional failure recovery evidence.
$appliedAccounts = @()
$remainingAccounts = [System.Collections.Generic.List[string]]::new()
foreach ($u in $requiredUsers) { $remainingAccounts.Add($u) }

foreach ($user in $requiredUsers) {
    $accountSql = @("REVOKE ALL PRIVILEGES, GRANT OPTION FROM '$user'@'%';")
    foreach ($stmt in $desiredByUser[$user]) {
        $accountSql += "$stmt;"
    }
    try {
        Invoke-MariaDbExec ($accountSql -join "`n")
        $appliedAccounts += $user
        [void]$remainingAccounts.Remove($user)
    } catch {
        [void]$remainingAccounts.Remove($user)
        Write-Error ("FAILED while updating grants for '$user' on '$Database'. " +
            "MariaDB privilege changes are NOT transactional. " +
            "Snapshot saved at: $snapshotPath. " +
            "Already modified: [$($appliedAccounts -join ', ')]. " +
            "Failed account: [$user]. " +
            "Untouched accounts: [$($remainingAccounts -join ', ')]. " +
            "Review snapshot and restore manually before retrying.")
        throw
    }
}

# Post-apply zero-drift verification.
$postDrift = 0
foreach ($user in $requiredUsers) {
    $rawPost = Invoke-MariaDbQuery "SHOW GRANTS FOR '$user'@'%';"
    $postNorm = @($rawPost | ForEach-Object { Normalize-Grant $_ } | Where-Object { $_ -notmatch '^GRANT USAGE ON \*\.\*' })
    $desiredNorm = @($desiredByUser[$user] | ForEach-Object { Normalize-Grant $_ })
    $pAdd = @($desiredNorm | Where-Object { $postNorm -notcontains $_ })
    $pRem = @($postNorm | Where-Object { $desiredNorm -notcontains $_ })
    if ($pAdd.Count -gt 0 -or $pRem.Count -gt 0) {
        Write-Warning "Post-apply drift on [$user]: add=$($pAdd.Count) remove=$($pRem.Count)"
        $postDrift += ($pAdd.Count + $pRem.Count)
    }
}
if ($postDrift -gt 0) {
    throw "Post-apply verification detected drift ($postDrift differences). Pre-change snapshot: $snapshotPath"
}

Write-Host "`nApplied and verified UAT privileges for '$Database' ($tableGrantCount table grants; missing_objects=$($uniqueMissing.Count); post_drift=0; snapshot=$snapshotPath)."
if ($uniqueMissing.Count -gt 0) {
    Write-Warning "Re-run this synchronization after completing remaining migrations."
}
