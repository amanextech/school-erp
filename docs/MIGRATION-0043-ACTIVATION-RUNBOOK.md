# Migration `0043` — activation and recovery runbook (EXECUTED 19 December 2026)

**Status:** prepared by `SCH-FE-021-022-029-R2` and corrected by `R3` (19 December 2026) for independent technical review. **Approved and executed** by `MIG-SCH-0043-001` (19 December 2026); the record is in §7. Do not run it again. Recovery (§5) was not needed and remains unauthorized.

## 1. What changes

Revision `0042` to `0043` (single head). Additive; no existing row is rewritten.

| Object | Change |
|---|---|
| `compliance_requirement` | New table, with foreign keys to organization, School, creator and itself, and checks on designation, status, dates and blank text |
| `institutional_document_link` | New `requirement_id`, `removed_at`, `removed_by_user_id`, `removal_reason`; two foreign keys and one index; checks `resource_kind`, `target` and `scope_target` replaced; new check `removal` |
| `institutional_identifier` | New nullable `sensitivity` with check (`OTHER_INSTITUTIONAL` only). Existing rows stay `NULL`, which is treated as sensitive |
| `permission`, `role_permission` | `document_requirement.manage`, granted only to each organization's Trust Super Administrator role |

## 2. Code and schema compatibility

**A controlled service stop is required.** Code and schema must change together.

| Combination | Result |
|---|---|
| New code on `0042` | Fails: every read of document links and of institutional identifiers selects columns that do not exist |
| Committed code (`62a1008`) on `0043` | Not qualified. Additive columns are ignored by its reads, but it cannot interpret requirement links and would show removed evidence as current. Do not run it on `0043` after any new data exists |

Affected consumers:

| Data | Backend | Screens |
|---|---|---|
| `institutional_document_link` | School documents, affiliation evidence and committee appointment documents (`app/documents/service.py`); requirements (`app/documents/requirements.py`); Trust documents, their list filter, detail and links (`app/documents/trust_service.py`); `/operations` and `/trust-documents` routes | School documents, affiliations, requirements; Trust documents and their governing-body and member links; committee appointment documents |
| `institutional_identifier` | `app/governance/service.py`, `app/legal_entity/service.py`, `/governance` and `/legal-entity` routes | School profile, School regulatory profile, Trust legal entity |

Committee membership, governance register, templates and branding do not read the changed columns except through the document links above.

## 3. Authorizations

Each needs its own explicit Product Owner approval, naming the database. Approving one never approves another.

| Authorization | Covers |
|---|---|
| Activation | Stopping the application, the backup, migration `0043`, the two statements in step 6 and resuming |
| Recovery (destructive) | Dropping and recreating `school_erp_dev`, loading the backup, removing privileges and running `clock_admin recover`. Ask for it only when a failure has happened and its state is recorded |

## 4. Activation sequence

Do the steps in this order. Stop at the first unexpected result.

**Step 1. Confirm the approved source and database baseline.**
- The review is complete, actionable findings are closed, and the activation is approved.
- The exact source to deploy is committed and identified (the working tree was uncommitted when this was written).
- `alembic_version` is `0042`. Recorded at `INT-11`: `138` tables, `4` triggers, `123` permissions, `1,058` declared write grants. Record today's table, permission and `role_permission` counts, row counts of `institutional_document_link`, `institutional_document` and `institutional_identifier`, and `SHOW GRANTS` for `school_erp_app` and `school_erp_authority`. Explain any difference before going on.

**Step 2. Stop application services and prevent writes.** Stop the backend, the web application and any script or console that writes. Confirm no `school_erp_app` or `school_erp_authority` connection remains.

**Step 3. Create a verified backup.** `mariadb-dump --single-transaction --routines --events` (triggers are included by default). Confirm the completion marker; record size and SHA-256; keep it outside the repository.

**Step 4. Restore and rehearse on disposable infrastructure.** `.\infrastructure\verify-environment.ps1 -RestoreCheck <dump.sql>` restores the backup into a disposable server and migrates the copy to head. Check the restored copy against the record of step 1. Do not continue without this.

**Step 5. Migrate**, under the activation approval. As `school_erp_migrator` through the persistent-migration guard (`backend/README.md`, *Migrate*): set the four persistent variables, run `alembic upgrade 0043`, clear the variables. No extra migrator privilege is needed.

**Step 6. Apply the grants**, after the migration and never before it: MariaDB refuses a column grant on a column that does not exist yet. On `school_erp_dev` only. Do **not** run `provision-database.ps1` against the persistent server (§6A.8: it revokes and re-grants every account, including on `school_erp_test`).

```sql
GRANT INSERT, UPDATE (status, effective_to, updated_at, row_version)
  ON school_erp_dev.compliance_requirement TO 'school_erp_app'@'%';
GRANT UPDATE (removed_at, removed_by_user_id, removal_reason, updated_at, row_version)
  ON school_erp_dev.institutional_document_link TO 'school_erp_app'@'%';
```

`sensitivity` needs none: it is written only on insert, which the application already holds. No `DELETE` is given and audit tables are unchanged.

**Step 7. Verify, with the application still stopped.**
- Revision `0043`; `alembic check` clean; `python -m app.db.schema_preflight` reports current.
- `139` tables (one more), `124` permissions (one more); `role_permission` up by the number of organizations only; `4` triggers and the authorization-clock row present.
- Row counts of the three tables unchanged; every `sensitivity` is `NULL`; no `removed_at` or `requirement_id` is set.
- `SHOW GRANTS` differs from step 1 only by the two statements of step 6.

**Step 8. Resume the matching application code.** Only the source identified in step 1.

**Step 9. Verify after activation.** Sign in; open one School document list, one affiliation's evidence, one committee appointment's documents, one Trust document and the regulatory profile; check the logs for database errors. Then take and restore-check a **post-migration backup**.

## 5. Recovery

MariaDB DDL is not transactional; a failure can leave `0043` partly applied.

1. Keep the application stopped. Record the error, `alembic_version` and what exists, and keep a forensic copy. Do not retry, hand-edit `alembic_version` or downgrade.
2. **Stop here and obtain the recovery authorization** (§3).
3. Drop and recreate `school_erp_dev` (`utf8mb4` / `utf8mb4_unicode_ci`), then load the step 3 backup. Loading over the failed schema would leave the new table behind.
4. Database, table and column privileges survive the recreate. If step 6 ran, `REVOKE` exactly those two sets of privileges.
5. Preserve authorization-clock integrity:
   - Keep the witness file (`SCHOOL_ERP_AUTHZ_CLOCK_WITNESS`, outside the database and its backups). Do not delete, copy over or restore it: it is what remembers time the restored database has forgotten.
   - Confirm the backup brought back the `authorization_clock` row and its two guard triggers (`4` triggers in all).
   - With the same witness path and the persistent-migration variables set, run `python -m app.authz.clock_admin recover`. It raises the restored marks to the verified time and records every lapsed assignment as revoked, with an audit event, so restoring the backup cannot revive expired access. If it reports unverified time, stop and fix the time source.
   - Do not use `clock_admin reset`.
6. Confirm revision `0042`, counts and grants against the record of step 1. Differences from `clock_admin recover` (revoked assignments and their audit events) are expected. Run only code compatible with `0042` (`62a1008`).

`downgrade` to `0042` refuses once a requirement, a removed evidence link, a classified identifier or a custom-role grant of `document_requirement.manage` exists. That refusal is intended. After new data exists, recovery is a **forward fix**: restoring the backup loses everything written since.

## 6. Disposable evidence (19 December 2026, MariaDB `11.8.10`)

- `R2`: related suites on a fresh database at head `1,393` passed, with backup, restore, in-place recovery, restart and damaged-backup drills.
- `R2`: populated `0042` to `0043` left links (affiliation, committee appointment, governing body), documents and identifiers unchanged; downgrade refusals confirmed.
- `R3` rehearsal of this text on a populated disposable database: at `0042`, a column privilege for a missing column was refused; after `0043`, the two statements of step 6, read from this file, produced exactly the privileges a fresh provisioning gives, and the application account created, linked, removed and retired with them; a `0042` backup restored with identical table checksums and four triggers, the added privileges were revoked, and `clock_admin recover` moved the clock marks forward (`0` lapsed assignments in the synthetic data).
- **Table counts.** The persistent baseline is `138` tables. A disposable *test* database shows `139` because `provision-database.ps1` adds the test-only scratch table `_t_scratch` there and nowhere else; without it the count is `138` at `0042` and `139` at `0043`.
- Synthetic counts such as `role_permission` differ from the persistent database by design (they depend on how many organizations and roles exist).
- Limits: synthetic data only; the persistent database, its grants, witness file and data volume were not read or tested; the restores ran on a server that already had the accounts.

## 7. Activation record (`MIG-SCH-0043-001`, 19 December 2026)

| Step | Evidence |
|---|---|
| 1. Source and baseline | Commit `e03f6a7a7fa35c193ae41f06f41d072671a48e16`; migration SHA-256 `D316A3C8…F34EB`. `0042`, 138 tables, 4 triggers, 123 permissions, 255 `role_permission`, 2 organizations, 1,058 write grants (814 application, 244 authority). No documents, document links or identifiers |
| 2. Writers stopped | No application was running; no `school_erp_*` connection |
| 3. Backup | `D:\School-ERP\Backups\Database\MIG-SCH-0043-001\school_erp_dev-pre-0043.sql`, 630,957 bytes, SHA-256 `c795efa62c86950bd8983d679c6c70de0a837c261d71a5adec3073539e2b356e`, completion marker present. Table checksums and grants (password hashes redacted) kept beside it |
| 4. Restore and rehearsal | Restored copy matched all 138 live table checksums; `0043` applied, `alembic check` clean; live grants plus the two statements equalled a fresh provisioning, with no difference |
| 5. Migration | `alembic upgrade 0043` through the persistent-migration guard, exit 0 |
| 6. Grants | Exactly the two statements of §4: ten column-level privileges added, none removed |
| 7. Verification | `0043`; 139 tables; 4 triggers; 124 permissions; 257 `role_permission`; `alembic check` clean; preflight current. Only `alembic_version`, `permission` and `role_permission` changed; new table empty. Authorization-clock row and witness file unchanged |
| 8. Application | Committed code run on this computer for the check, then stopped |
| 9. Smoke | Signed in by the Product Owner. School administrator: sign-in, workspace and School profile work; compliance and Trust screens refused, as their role requires. Trust administrator: School profile, regulatory profile, affiliations, documents, requirements, Trust requirements, Trust documents, legal entity and governance register all loaded with `200`. No server errors |
| Post-migration backup | `school_erp_dev-post-0043.sql`, 636,014 bytes, SHA-256 `84552b959450d6cfc021fc95e0d60449f02aa9379010210151071017b66a1cdf`; restored at `0043` with matching permission checksums, `alembic check` clean |

**Not exercised:** affiliation evidence and committee appointment documents (the database has none), and no write was made through the application, so the new privileges rest on the grant comparison and the disposable rehearsals.
