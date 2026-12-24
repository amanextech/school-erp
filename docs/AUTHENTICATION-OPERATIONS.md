# Authentication operations (AUTH-BATCH-002: AUTH-026 to AUTH-029)

Implemented and developer-verified on disposable environments, 24 December 2026, including the approved `AUTH-BATCH-002-R1` decisions. Not independently accepted. Values marked **PROPOSED** await a Product Owner decision.

## 1. Secret inventory (AUTH-026)

No values are recorded here. The Product Owner is accountable for deployment-secret governance; secret-store access is restricted to designated deployment operators (naming them per environment is outstanding).

| Secret | Setting | Storage | Access | Rotation effect |
|---|---|---|---|---|
| CSRF signing key | `SCHOOL_ERP_CSRF_SECRET` | Environment secret store | API process | Issued CSRF tokens stop verifying; the client fetches a new one. Sessions stay valid. |
| OTP protection key | `SCHOOL_ERP_OTP_SECRET` | Environment secret store | API process | Outstanding codes stop verifying; users request a new code. |
| Session and recovery tokens | none (random per issue, only hashes stored) | Database | API | No key to rotate. Revoke with the commands in section 6. |
| Database passwords (app, authority, migrator) | `SCHOOL_ERP_DB_*_PASSWORD` | Local ignored `.env.*`; environment secret store | Each identity separately; migrator is never given to the API | New password works and the old one is refused at once. Open connections keep working until recycled (30 minutes) or restart: restart the API. |
| Valkey password | `SCHOOL_ERP_VALKEY_PASSWORD_FILE` | File readable by the API only | API process | Restart required. |
| Turnstile secret key | `SCHOOL_ERP_TURNSTILE_SECRET_KEY` | Environment secret store | API process | Replace in Cloudflare and restart. |
| Email and SMS provider credentials | not configured | AUTH-032 / AUTH-036 | | |

**Rotation procedure.** Generate a new random value of at least 32 characters, place it in the environment's secret store, restart every API process together, check `/api/v1/health` and one sign-in, then destroy the old value. Keys are read at process start and there is no overlap period.

**Environment separation.** Development, UAT (`staging`) and production each need their own values and secret store. Startup cannot compare values across environments, so reuse between environments is a process control. This is an operational control. Within one environment, staging and production refuse any two of the CSRF, OTP, Turnstile, database (app, authority, migrator) and Valkey secrets being equal, and two database identities sharing a user name. A password held only inside a `SCHOOL_ERP_VALKEY_URL` is not compared.

**Staging and production refuse to start** without: CSRF and OTP keys (32+ characters, not placeholders), secure cookies, a shared rate limiter (not the in-memory one), a password on Valkey, enforced Turnstile with a non-test key and expected hostnames; and with capture-only delivery. Live SMS stays disabled.

**Restarts.** With configured keys, outstanding codes survive a restart. In development without keys, ephemeral keys are generated and every restart invalidates outstanding codes and CSRF tokens.

**Least privilege.** The app identity has no access to accounts' credentials or to the privacy data beyond its column grants; neither app nor authority can delete any row, and audit and security event tables are insert-only. Batch 2 adds only these column-level `UPDATE` grants for the authority identity, so that abandoned details can be overwritten (section 7). No table-level `UPDATE` or `DELETE` is granted, and migration `0052` adds no grants.

| Table | Added columns |
|---|---|
| `mobile_registration_intent` | `first_name`, `last_name`, `mobile_number`, `legal_acceptance_json` |
| `email_registration_intent` | `first_name`, `last_name`, `email`, `legal_acceptance_json` |
| `mobile_otp_challenge` | `mobile_number` (the challenge repeats the applicant's number) |
| `email_otp_challenge` | `email` (likewise) |

 The migrator identity is used by the operator commands and migrations only.

## 2. Failure behaviour (AUTH-027)

| Dependency | Behaviour when unavailable | Time bound | Recovery |
|---|---|---|---|
| MariaDB | `503 SERVICE_UNAVAILABLE`; transactions roll back whole | connect 5s, read/write 30s, pool wait 10s | Automatic (`pool_pre_ping`) |
| Valkey | Protected operations refused, `503 RATE_LIMITER_UNAVAILABLE` | connect and socket 1s by default | Automatic, same client |
| Email OTP delivery | Challenge marked expired; a new request is allowed | Set by the adapter; live adapters must bound it (AUTH-032) | User requests a new code |
| SMS delivery | As email; live SMS disabled | As above (AUTH-036) | As above |
| Authorization clock | Refuses rather than trusting an unverifiable time | Existing clock design | Automatic when sources agree |
| Turnstile | Protected actions refused | 5s (1 to 10) | Automatic |

One-time codes and recovery tokens are consumed under row locks in one transaction, so a retry cannot create a second account, session or membership.

**Stopped before delivery.** Delivery runs after commit in the API process. If the process stops first, the code is never sent; after the 60-second cooldown the user requests another, which supersedes it. No durable queue for one-time codes (approved: 5-minute lifetime, user-driven retry). **Requirement recorded for AUTH-032:** important account-security notices (such as contact changes) need durable delivery with retries. Today they are sent in-process and are lost if the process stops first, so they must not be treated as reliably delivered.

**Investigation.** Every error response carries `correlation_id`; match it in server logs and in security events. Logs carry exception types and identifiers, never codes, passwords or tokens.

## 3. Security events and alerts (AUTH-028)

One store: `platform_security_event` (and the existing audit events for successful changes). Recorded: refused sign-in, code, registration, reset and contact verification; refused reauthentication and step-up; HTTP 429 on authentication and invitation routes; maintenance runs. Contact changes, suspensions and session revocations are the existing audit events.

`GET /api/v1/platform/security-alerts` (Platform Owner and Security roles) computes, on request:

These thresholds are **approved operational defaults** (Product Owner, 24 December 2026), to be tuned from UAT and production observations. They only inform operators: nothing is suspended and no sign-in eligibility changes. Protective rate limits are separate and unchanged.

| Alert | Counts | Threshold |
|---|---|---|
| `SIGN_IN_FAILURES` | refused sign-in, registration and reset codes, platform-wide | 50 in 15 min |
| `RATE_LIMIT_BURST` | rate-limited authentication requests | 20 in 15 min |
| `RECOVERY_ABUSE` | rate-limited password recovery | 5 in 60 min |
| `STEP_UP_REFUSALS` | per account | 5 in 15 min |
| `CONTACT_VERIFY_FAILURES` | per account | 5 in 15 min |
| `PASSWORD_CHANGE_FAILURES` | per account | 5 in 15 min |

Alerts are pull only; nothing is pushed or emailed (AUTH-032). **Accounting under suppression.** Refusal records are rate limited per process (10 identical, 60 per actor, 600 in total per minute). What is not written is counted, and written as one aggregate record within 15 seconds (and at orderly shutdown) if no later record carries it; so a burst is visible without any further request. At most 100 aggregate records are written per flush, largest first, and the rest follow. Beyond 10,000 pending actor-level counts the actor is dropped but the count is kept. Limits of this: counts not yet flushed are lost if a process crashes (up to 15 seconds), and an aggregate record carries the time it was written.

**Institution.** A refusal inside an authorized Trust or School context is filed under that institution from the server-side context and shown only in that institution's feed. Sign-in and account events have no institution: they are platform-level by approved classification and are not copied to the account's institutions. Trust and School administrators see only their own tenant events through the existing tenant feeds; platform events are platform-only.

## 4. Audit integrity

Application identities cannot update or delete audit or security events. A database administrator can; off-database copies are not implemented.

## 5. Incident response

The Platform Security Operator investigates and contains, and escalates to the Product Owner.

1. **Detect:** alerts, `GET /api/v1/platform/security-events`, user report. Note the correlation ids.
2. **Preserve:** take a database backup and copy server logs before changing data. Do not delete events.
3. **Contain:** suspend the account (platform emergency suspension, which revokes sessions, workspace tokens and recovery links); revoke sessions (section 6); rotate any exposed secret (section 1).
4. **Escalate:** to the Product Owner. Named contacts and response times are outstanding.
5. **Notify institutions** whose users are affected, with facts only; wording needs legal review.
6. **Release** only after step-up authentication, per Batch 1 rules; released accounts sign in afresh.

## 6. Emergency session revocation

Operator host only, with the migrator identity. There is no HTTP route.

```powershell
uv run python -m app.platform.cli revoke-sessions --user-id <id> --incident <reference>
```

```powershell
uv run python -m app.platform.cli revoke-all-sessions --confirm REVOKE-ALL-SESSIONS --incident <reference>
```

Both end sessions, workspace tokens and pending recovery links, and print counts only.

**Revoking is not suspending.** Revocation ends existing credentials; the person can sign in again at once. To prevent that, suspend the account (platform emergency suspension).

**Audit.** Each run writes `auth_session.emergency_revoke_account` or `..._all` to the platform audit log: time, operating-system account and host, database account, scope, incident reference (a reference, not free text), outcome and counts. The record and the revocation commit together: if either fails, neither happens and a `DENIED` record is attempted. A wrong confirmation is recorded as `DENIED`. If the database is unreachable, nothing is revoked and nothing can be recorded there: note it in the incident log.

**Attribution limit.** The operating-system account is read from the OS, not typed. It identifies a person only if every operator has an individual host account; shared host accounts, and the shared migrator database account, do not. Individual operator host accounts are a deployment requirement.

## 7. Retention and cleanup (AUTH-029)

Expired, consumed, revoked or superseded items are refused at use, whether or not cleanup has run.

| Data | Validity | Cleanup | Row retention |
|---|---|---|---|
| OTP challenges and codes | 5 min, 5 attempts | marked expired | kept, no approved period |
| Reauthentication evidence | 15 min | with the session | kept |
| Password recovery tokens (hashes) | 30 min | marked expired | kept |
| Sessions | 8 h absolute, 30 min idle | refused at use, revoked on events | kept |
| Workspace tokens | session-bound | marked expired | kept |
| Invitations | invitation expiry (operator: 48 h) | existing behaviour | kept |
| Registration intents | 15 min | marked expired; personal details overwritten 30 days later | row kept |
| Contact-verification and delivery metadata | with their challenge | as challenges | kept |
| Audit and security events | | **never deleted** | provisional seven years, pending legal and Product Owner review |

**Running it.** `uv run python -m app.authn.maintenance`, scheduled by the host, or set `SCHOOL_ERP_AUTH_MAINTENANCE_INTERVAL_SECONDS` (60 or more) for the API process. Batched, `SKIP LOCKED`, repeatable, never deletes. Each run is recorded; `GET /api/v1/platform/authentication-maintenance` lists time, outcome and rows processed.

**Abandoned registrations.** Approved product default, subject to legal review before production: 30 days after expiry (or after cancellation, taken as the intent's last change), maintenance overwrites the names, contact and legal answers of the intent and the contact on its verification challenges with placeholders. Pending and completed registrations and accounts are not touched. `SCHOOL_ERP_REGISTRATION_PII_RETENTION_DAYS` changes the period. It runs only when maintenance runs, and needs the grants in section 1 applied to the database.

**Outstanding retention decisions.** No deletion period is approved for the rows of codes, challenges, tokens, sessions, workspace tokens, invitations or registration intents; nothing deletes them. Contacts on login, reauthentication and password-change challenges, which belong to accounts, are kept. The retention policy as a whole is therefore not accepted. Audit and security records keep the provisional seven years; nothing deletes them.

## 8. Needs legal confirmation

No statement here is a claim of legal compliance, and no statutory deadline is asserted.

* Whether and when CERT-In incident reporting applies, what counts as reportable, the deadline, and required log retention and time synchronisation.
* DPDP Act and Rules: breach notification to the Board and to affected people, content and timing, and the roles of AMANEX and each institution.
* Retention and erasure periods for registration data, authentication metadata and audit records; whether seven years is required or excessive.
* Institutional notification duties under customer contracts.
