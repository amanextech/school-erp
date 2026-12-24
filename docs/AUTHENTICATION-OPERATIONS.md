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

---

# Transactional email, activation and recovery (AUTH-BATCH-003: AUTH-032 to AUTH-036)

Developer-verified with controlled adapters only. **No real email or SMS has been sent, and no provider, DNS record or credential has been configured.**

## 9. Microsoft Graph configuration (not yet performed)

| Setting | Meaning |
|---|---|
| `SCHOOL_ERP_MAIL_TRANSPORT` | `graph`, or unset (no live email) |
| `SCHOOL_ERP_GRAPH_TENANT_ID`, `SCHOOL_ERP_GRAPH_CLIENT_ID` | Entra directory and application ids |
| `SCHOOL_ERP_GRAPH_CLIENT_SECRET_FILE` (or `..._CLIENT_SECRET`) | Application client secret, outside Git |
| `SCHOOL_ERP_MAIL_FROM` | The one approved sending mailbox |
| `SCHOOL_ERP_PUBLIC_WEB_URL` | `https` address used in links |
| `SCHOOL_ERP_MAIL_ALLOWED_RECIPIENTS` | Addresses or `@domain` entries; **required outside production** |
| `SCHOOL_ERP_MAIL_MAX_PER_MINUTE` (30), `..._MAX_PER_RECIPIENT_HOUR` (10) | Send limits, shared by all instances through Valkey (proposed defaults; confirm against the mailbox limits) |

A partial configuration stops startup. Live email and capture adapters cannot both be selected. Nothing falls back to capture in staging or production.

**Least privilege, to be done before live use (needs Product Owner authorization):** register one application in the existing AMANEX Microsoft 365 tenant; grant only the `Mail.Send` application permission; restrict it to the sending mailbox with an Exchange application access policy and verify that sending as another mailbox is refused. No mail-reading permission, new mailbox, tenant or subscription.

**Credential rotation:** add a second client secret, replace the file, restart the API, confirm delivery, delete the old secret. Note its expiry date; an expired secret shows as `TEMPORARY_FAILURE` / `AUTHENTICATION`.

**Sent Items.** Messages are sent in MIME form so both plain text and HTML arrive; Microsoft Graph keeps a copy in the mailbox's Sent Items. That copy can contain an unexpired code or link. Graph's `saveToSentItems=false` applies to the JSON form, which carries one body part only, so the MIME form was kept. No mailbox read or delete permission is requested to remove copies. Before live use: restrict access to the mailbox to named administrators, apply a short Exchange retention policy to Sent Items, and confirm both during live qualification.

**Shared send limits.** Counts are kept in Valkey under a keyed digest of the recipient, never the address. If Valkey cannot be reached nothing is sent (`LIMIT_UNAVAILABLE`); durable notices keep their bounded retries, and the user can request a code or link again. Staging and production refuse to start the adapter without a shared limiter.

## 10. Delivery behaviour

- `SENT` means the provider accepted the message, never that it was received. A timeout is recorded as `TIMEOUT` and is not resent by the adapter.
- Security notices, invitation notices and operator alerts are written to `transactional_outbox` with the change, without any secret, then retried after 1, 5, 15 and 60 minutes, five attempts in all. Delivery is **at least once**: a timeout or a stopped process can duplicate a notice.
- One-time codes, reset links and activation links are **not** stored. If the process stops between the response and the send, the user requests another. This limitation needs explicit Product Owner acceptance before live use.
- The retry and alert worker runs every minute when live email is configured or `SCHOOL_ERP_AUTH_MAINTENANCE_INTERVAL_SECONDS` is set. `python -m app.authn.maintenance` also drains the outbox.
- Alert emails go to Platform Owners and Security operators, at most hourly per alert, and name no account or count. Nothing is suspended automatically.

## 11. Activation and recovery

- Activation: `POST /auth/activation/start` takes `email` or `mobile_number` and sends a 30-minute single-use link (email only) and a 10-minute code to the invited contact. The invitee sets their own password, signs in and accepts the invitation; activation alone grants nothing. Existing accounts get no activation.
- **Mobile-only staff:** a school-scope staff invitation may name `invited_mobile` instead of an email. Until then the invitee sees only that an invitation is waiting (id and expiry), with no institution, role or school. `POST /invitations/{id}/mobile-code` without a body sends a code; with `{"mobile_code"}` it shows the invitation; `POST /invitations/{id}/accept` with the same code accepts it. A token alone does neither. Platform Operator onboarding is unchanged.
- Recovery uses the channel asked for, or nothing. `EMAIL`, or no channel, uses the verified email: a 30-minute reset link, or a 10-minute code (`method: "CODE"`, then `/auth/password/recovery/verify`, then `/auth/password/reset`). `SMS` is **never sent at present**: possession of a number does not show it still belongs to the same person, and no continuity signal is available. A request is never moved to another channel, and every answer reads the same.
- **Frontend guidance:** after any recovery request, say that if nothing arrives the person can try another method or ask their institution for assisted recovery. Do not say which methods the account has.
- **Reset-link format:** reset and activation links carry the token in the URL fragment (`#token=`), which browsers do not send to servers. Release the Backend and Frontend together: the page also reads the older `?token=` form, so links already sent still work. The Platform Operator invitation link is `/platform/invitations/accept#token=` (`AUTH-PASS-003`; earlier messages pointed at the institution page `/invitations/accept?token=`, which does not accept operator tokens, so those are accepted by pasting the token on the operator page). Staff and Super Administrator invitation messages carry no token. Both acceptance pages read either form and remove it from the address bar. Links already sent with a query string may already be in web-server or proxy logs; moving new links to the fragment does not undo that.

### Assisted recovery

**Off** unless `SCHOOL_ERP_ASSISTED_RECOVERY_ENABLED=true`, and never on in staging or production, until independently accepted. Enable it only in disposable environments. The screens are shown only when the Frontend is also built with `NEXT_PUBLIC_ASSISTED_RECOVERY_ENABLED=true` (compiled into the build, off by default).

1. The person calls `POST /auth/recovery/assisted/request` (username, mobile number or unverified email). The server sets the device credential as an HttpOnly, SameSite=Strict cookie on that browser; no script, address, log or administrator holds it. They may return within 24 hours on the same browser. Clearing cookies loses the request; start another. Completion or discarding clears the cookie, and a cancelled or expired case is refused whatever the cookie says. Limitation: script injected into this origin could use the cookie from the person's browser after approval, though it could not read or copy it.
2. A first authority checks them in person (institutional record or photo identity) and verifies the case, naming their `membership_id`. Only that attestation and a short reference are stored; never a document or its number.
3. A second, different authority approves. Privileged, Trust-scoped and multi-institution accounts need a Platform Owner or Security operator.
4. The person sets a password within 30 minutes, on the same device; a username is chosen if they have no other way to sign in. Sessions, workspace tokens, reset credentials and their other open cases end.

Cases last 24 hours. Authority is `account_recovery.manage` (held by the protected Trust administrator role; a Trust administrator may add it to school roles; it cannot be delegated). Member management permissions do not confer it. Institution views: `GET /organizations/{id}/recovery-cases[/{case}]`. Platform views: `GET /platform/assisted-recovery-cases[/{case}]`. A Platform Owner or Security operator may cancel any open case with `POST /platform/assisted-recovery-cases/{case}/cancel`; cancelling is also how a case is rejected, and a cancelled or expired case never completes. The platform list shows verified and approved cases. Verify, approve and cancel need a recent re-authentication; refusals are audited. Platform Operator accounts are excluded and keep their own recovery procedure.

### What the screens offer

`GET /auth/capabilities` says whether email codes, mobile codes and assisted recovery are available (never how they are configured, and nothing about any account). The screens offer a code method only when it says yes. If the lookup fails, code methods are not offered and password sign-in still works. SMS recovery is always reported unavailable. Assisted recovery also needs the Frontend build setting.

### SMS wording (no provider yet)

`app/authn/sms_templates.py` holds every message a future adapter would send: one ASCII segment, no link, no name. These are the texts to register under DLT. The capture adapter refuses a purpose that has no wording.

### Before live SMS

SMS stays off in staging and production. Still open: SMS sign-in and mobile-only accounts rest on possession alone, so SMS sign-in eligibility must be restricted (no memberships or platform roles, or a second factor) or a number-continuity signal obtained.

## 12. Qualification still required (AUTH-035, AUTH-036)

1. Email receipt on Microsoft, Gmail and one other approved inbox for: activation, sign-in code, step-up code, contact verification, recovery link and code, password change, security notice, invitations. Record delivery time and folder (inbox or junk).
2. SPF, DKIM and DMARC: publish or confirm the records for the sending domain, then confirm `pass` in the received headers of each inbox.
3. Browser journeys for the same list, after the Frontend changes.
4. Refusals: expired, replayed, superseded, wrong purpose, wrong account, unauthorized sender mailbox.
5. SMS: choose a provider, DLT registration (header and templates), receipt on two Indian networks, spending alert, and independent acceptance of the recycled-number safeguards (`RISK-AUTH-001`) before SMS is enabled anywhere outside development.
