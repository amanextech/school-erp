# Privacy and Data Protection Foundation — VEENAKSHARA

**Status:** ENGINEERING FOUNDATION — backend and database **accepted for development scope** (PRIVACY-LEGAL-001-BE, Product Owner, 11 December 2026); frontend (`FE-01`–`FE-04`, `PRIVACY-001-FE-03-FE-04`, `DEF-P1-002` legal navigation, `DEF-P2-NEW-001` `PLATFORM_PRIVACY` transitions, `QA-P3-002` institutional handler queue) and OpenAPI contract synchronization **implemented and verified** (`FOUNDATION-REGRESSION-REMEDIATION-001`, 14 December 2026); persistent `school_erp_dev` at `0025` (`PLATFORM-AUDIT-REMEDIATION-001`); **no production legal text approved**; demonstration editions published in persistent `school_erp_dev` only (`LEGAL-DEMO-001`, §11), never in production; **not a statement of legal compliance.**
**Scope:** LEGAL-001 (versioned legal documents) and PRIVACY-001 (notice acknowledgement, consent, data-rights and grievance requests).
**Audience:** Product Owner, Solution Architect, qualified legal reviewer, Claude (backend), Antigravity (frontend).

> These capabilities are a **mandatory shared foundation** of the product, not a chargeable feature. Nothing here is legal advice. Every item marked **UNVERIFIED** or **LEGAL REVIEW** must be confirmed by a qualified Indian data-protection lawyer before launch.

---

## 1. Regulatory basis (what was checked, and what was not)

### 1.1 Sources consulted (11 December 2026)
- Press Information Bureau releases of 14 and 17 November 2025 announcing notification of the **Digital Personal Data Protection Rules, 2025** under the **Digital Personal Data Protection Act, 2023**.
- Cloudflare's public Turnstile documentation and privacy pages. **The body of the Cloudflare Turnstile Privacy Addendum could not be read by the agent** and has not been reviewed.

### 1.2 Facts taken from the official releases
| Topic | Recorded fact | Product implication |
|---|---|---|
| Commencement | Rules notified 14 Nov 2025 with an **18-month phased** implementation | Build capabilities now; per-obligation dates are configurable, never hard-coded |
| Notice | A clear, standalone notice is required, separate from other terms | Data Collection Notice and Privacy Policy are separate documents from the Terms |
| Consent | Consent must be free, specific, informed and withdrawable as easily as given | Purpose-specific, append-only consent records; withdrawal is one action |
| Consent Managers | Must be Indian companies registered with the Board | Not implemented; out of scope |
| Rights | Access, correction, update, erasure and nomination; grievance redressal | Request categories and workflow (§5) |
| Response time | Requests to be answered within **90 days** (as stated in the release) | Recorded for legal review; no automated deadline is enforced yet |
| Contact | A Data Protection Officer or designated contact must be published | **Launch dependency** — no contact is invented (§8) |
| Breach | Affected individuals and the Board must be informed | Breach Response Policy is an internal document placeholder only |
| Children | Verifiable consent of a parent or lawful guardian, with limited exemptions (including some educational purposes) | §6 — requirements recorded, not implemented |
| Persons with disabilities | A lawful guardian may act | §6 |
| Board | Digital Data Protection Board; appeals to TDSAT | No product change |
| Penalties | Up to ₹250 crore (security safeguards), ₹200 crore, ₹50 crore for other categories (as reported) | Risk context only |

### 1.3 UNVERIFIED — requires legal review
1. The exact commencement date of each Rule and which obligations apply **today** versus later in the phased timeline.
2. Exact section and rule texts (the agent relied on official summaries, not the Gazette text).
3. The breach-notification timeline to the Board and the content of the notice.
4. Any mandatory log or data retention periods. **No retention period is implemented or asserted.**
5. The scope of the educational-institution and other exemptions for children's data, and whether they cover this product's processing.
6. Whether each processing purpose rests on consent or a "legitimate use" (every seeded purpose is `REVIEW_REQUIRED`).
7. The Cloudflare Turnstile Privacy Addendum's terms, and whether a data-processing agreement with Cloudflare is needed.
8. Whether VEENAKSHARA is a Data Fiduciary, a Data Processor, or both, for each flow (see §2) — this must be confirmed contractually.

## 2. Processing contexts (kept distinct)
| Context code | Who decides purposes | Examples |
|---|---|---|
| `PLATFORM_ACCOUNT` | AMANEX, as operator of the VEENAKSHARA platform (presumed Data Fiduciary — **LEGAL REVIEW**) | Account registration, sign-in, sessions, contact verification, security |
| `INSTITUTIONAL` | The school or Trust (presumed Data Fiduciary); AMANEX presumed Processor | A member's records held by their institution |
| `PROCESSOR_FOR_INSTITUTION` | Reserved for processing AMANEX performs only on an institution's instructions | Future business modules |
| `EXTERNAL_PROVIDER` | A third party engaged by the platform | Cloudflare Turnstile bot protection |

Platform Operators have **no** access to institutional requests or student data through these features. Institutional requests are handled only by members of that institution holding `privacy_request.view` / `privacy_request.manage`.

## 3. Legal document registry (LEGAL-001)
- **Public documents (7):** `PRIVACY_POLICY`, `TERMS_OF_SERVICE`, `COOKIE_POLICY`, `DATA_COLLECTION_NOTICE`, `DATA_RIGHTS_GRIEVANCE_POLICY`, `SECURITY_PRIVACY_STATEMENT`, `ACCEPTABLE_USE_POLICY`.
- **Internal documents (4, never served publicly):** `INSTITUTIONAL_DPA`, `PARENTAL_CONSENT_NOTICE`, `DATA_RETENTION_POLICY`, `BREACH_RESPONSE_POLICY`.
- Each version has a label, language, title, Markdown content (no HTML, no `javascript:`/`vbscript:`/`data:` links, no control characters), a SHA-256 content hash, a material-change flag, an effective date and a reference to the version it supersedes.
- **Lifecycle:** `DRAFT` → `PUBLISHED` (immutable: the database account cannot rewrite title, content, hash or document) or `DRAFT` → `DISCARDED`.
- **Separation of duties:** `PLATFORM_LEGAL_EDITOR` drafts and discards; `PLATFORM_LEGAL_PUBLISHER` publishes. The Platform Owner holds neither by default. Roles are granted by administrative tooling only.
- **Effective dates** cannot be in the past or earlier than the previous version; a future-dated version is not current until its date.
- **Migration 0021 seeds the catalogue only. It publishes nothing.**

## 4. Acknowledgement, acceptance and consent (four separate events)
| Event | Stored as | Meaning |
|---|---|---|
| Privacy Policy / Data Collection Notice acknowledged | `policy_acceptance.action = ACKNOWLEDGED` | The person was shown the notice. It is **not** consent |
| Terms of Service accepted | `policy_acceptance.action = ACCEPTED` | Contract acceptance. It is **not** consent to processing |
| Purpose-specific consent | `consent_record.event_type = GRANTED` | Only for purposes where `consent_required = true` |
| Withdrawal | `consent_record.event_type = WITHDRAWN` | Appended; nothing is deleted |

- There is no generic "accepted" flag. Optional consent is never a condition of registration, and nothing is pre-selected: the API only records a grant the person explicitly submits.
- Evidence rows hold the minimum: user, document version or purpose and notice version, action, context, correlation id and time. No IP address, user agent, headers, tokens or fingerprints.
- All evidence tables are append-only for the application accounts (verified by `test_db_privileges.py`).

### 4.1 Registration activation (§9.1)
`SCHOOL_ERP_LEGAL_ACCEPTANCE` = `optional` | `enforce` (unset: `enforce` in production, `optional` elsewhere; any other value refuses to start). Production refuses to start with `optional`.

| State (`activation_state`) | Condition |
|---|---|
| `FRONTEND_INTEGRATION_PENDING` | Not enforced; `SCHOOL_ERP_LEGAL_FRONTEND_INTEGRATED` ≠ `1` |
| `LEGAL_PUBLICATION_PENDING` | Not enforced; frontend integrated; required documents not all published |
| `BACKEND_CAPABILITY_AVAILABLE` | Not enforced; frontend integrated; documents published |
| `ENFORCEMENT_ENABLED` | Enforced |

Under enforcement, every account-creation path (username, mobile, email) requires the current published Data Collection Notice (acknowledged), Privacy Policy (acknowledged) and Terms of Service (accepted) **before** any personal data is stored. If they are not published, registration fails closed with `503 LEGAL_PUBLICATION_PENDING`. Turnstile, CSRF, rate limits and anti-enumeration behaviour are unchanged.

**Production sequencing (each step needs Product Owner approval):**
1. Deploy migration 0021 with `SCHOOL_ERP_LEGAL_ACCEPTANCE=optional` in non-production environments.
2. Antigravity integrates FE-01 to FE-04 and the environment sets `SCHOOL_ERP_LEGAL_FRONTEND_INTEGRATED=1`.
3. Qualified legal review; the Product Owner approves texts; a Legal Publisher publishes them.
4. Set `SCHOOL_ERP_LEGAL_ACCEPTANCE=enforce` (the production default) and deploy.

**Production must not go live with registration open until step 3 is complete**, because production enforces by default and would otherwise refuse registrations with `503`.

### 4.2 Existing accounts (§9.2)
No acknowledgement is back-dated for existing accounts. `GET /account/legal-status` reports `action_required` per document (`NOT_YET_CONFIRMED`, or `MATERIAL_CHANGE` when a material new version supersedes what the person confirmed). The frontend should prompt without blocking sign-out, data-rights requests or the legal pages themselves, so there is no redirect loop. Whether to block other use until confirmation is a **Product Owner decision**.

### 4.3 Withdrawal and future processing
`consent_is_active(session, user_id, purpose_code)` is the single check future features must call before any consent-based processing. Withdrawal stops **future** processing that calls this check; it does not delete data or reverse past processing. **No current feature relies on consent** (all seeded purposes are `REVIEW_REQUIRED`), so no enforcement is claimed today.

## 5. Data-rights and grievance requests (PRIVACY-001)
- **Categories:** `ACCESS`, `CORRECTION`, `UPDATE`, `ERASURE`, `CONSENT`, `GRIEVANCE`, `NOMINATION`.
- **Statuses:** `SUBMITTED`, `IN_REVIEW`, `AWAITING_REQUESTER` (open); `RESOLVED`, `REJECTED`, `WITHDRAWN` (closed). Each change is appended to the request's history with the actor type.
- A signed-in person sees only their own requests (another person's id returns 404). At most 10 open requests per account; an optional `request_key` makes submission idempotent.
- Institutional requests require the requester to belong to that institution, and are handled only by that institution's authorized members. Platform-account requests are handled only by `PLATFORM_PRIVACY` operators. Nobody may handle their own request.
- **Nothing is exported or deleted automatically.** Resolving an erasure request records a decision only.
- **A nomination request does not complete a statutory nomination**; the process for recording a nominee is a LEGAL REVIEW item.
- **Alternative channel:** people who cannot sign in (lost access, no account, a parent acting for a child) need an identity-verified channel outside the application. None exists yet and none is invented here — **launch dependency**.

## 6. Children's data (requirements only — not implemented)
Release 1 has no student, parent or guardian accounts and no public parent portal. Before Admissions or Student Management processes children's data, the product needs:
1. Verifiable consent of a parent or lawful guardian, or a documented exemption confirmed by legal review.
2. A Parental Consent Notice (internal placeholder exists; no text).
3. No tracking, behavioural monitoring or targeted advertising of children.
4. Guardian authority recorded and evidenced, including for persons with disabilities.
5. Institutional Data Processing Agreement defining the school as Fiduciary and AMANEX as Processor.
These are recorded as requirements for the business-module design, not as completed work.

## 7. Cloudflare Turnstile disclosure (for drafting)
Accurate statements the legal texts may use, subject to review:
- Sign-in, registration and recovery forms use Cloudflare Turnstile to tell people from automated abuse.
- Turnstile runs in the browser and sends information about the browser and the interaction to Cloudflare, which returns a pass or fail token; VEENAKSHARA verifies that token with Cloudflare.
- VEENAKSHARA does not receive or store what Turnstile collects; it records only the outcome needed for security.
- Cloudflare processes that information under its own privacy policy and the Turnstile Privacy Addendum; link to Cloudflare's published pages.
- **Do not state that Turnstile collects no personal data.**

## 8. Launch dependencies (Product Owner / legal)
1. Legal entity details, registered address and contact for the legal texts.
2. Grievance officer or Data Protection Officer name and contact.
3. Identity-verified alternative channel for requests.
4. Legal-basis classification of every purpose.
5. Retention periods.
6. Reviewed texts for all seven public documents, then publication.
7. Production activation per §4.1.
8. Data-processing terms with Cloudflare and any other providers.

## 9. Database (migration 0021)
New tables: `legal_document`, `legal_document_version`, `processing_purpose`, `policy_acceptance`, `consent_record`, `privacy_request`, `privacy_request_event`. Adds `legal_acceptance_json` to the two registration-intent tables, three platform roles to `ck_platform_role_assignment_role`, and permissions `privacy_request.view` / `privacy_request.manage` to existing system administrator roles (audited). Downgrade refuses while any legal evidence, request, role assignment or intent data would be lost.

**Persistent development database:** `school_erp_dev` was upgraded `0020` → `0021` on 11 December 2026 (`DB-MIGRATION-002`); at that time no document was published. Since `LEGAL-DEMO-001` (§11) the seven public documents have demonstration versions `1.0-demo` there; still no acceptance, consent or request record exists. **Persistent upgrade procedure** (separately authorized; back up first): run `infrastructure/provision-database.ps1`, apply `alembic upgrade head`, then run `infrastructure/provision-database.ps1` again so the new tables receive least-privilege grants.

## 10. Frontend handover (Antigravity)
Contracts: `docs/FOUNDATION-API-REFERENCE.md` Part III. Regenerate the contract snapshot from `backend/` (Claude does not edit `web/`):

```powershell
uv run python -c "import json,sys; from app.main import create_app; open(sys.argv[1],'w',encoding='utf-8',newline='\n').write(json.dumps(create_app().openapi(), indent=1, sort_keys=True)+'\n')" ..\web\tests\contract\openapi.json
```

| Item | Scope | APIs |
|---|---|---|
| **FE-01** Footer and layout | Footer links to the seven public documents on public and signed-in layouts; language from the version | `GET /legal/documents` |
| **FE-02** Public legal pages | Render Markdown safely as text (no raw HTML), show version label, effective date and history; 404 state when unpublished | `GET /legal/documents/{code}`, `/versions`, `/legal/versions/{id}` |
| **FE-03** Registration notices | Fetch requirements, show the Data Collection Notice before any field, two acknowledgements and one Terms acceptance as separate **unticked** controls, send `legal_acceptances`; handle `LEGAL_ACCEPTANCE_REQUIRED`, `LEGAL_VERSION_OUTDATED` (refetch), `LEGAL_VERSION_INVALID`, `LEGAL_PUBLICATION_PENDING`; signed-in confirmation prompt from legal status | `GET /legal/registration-requirements`, register endpoints, `GET /account/legal-status`, `POST /account/legal-acceptances` |
| **FE-04** Privacy preferences and requests | Consent list with grant/withdraw (equal prominence), history; submit, list, view, reply to and withdraw requests; institutional handler queue for authorized members | `/account/consents*`, `/account/privacy-requests*`, `/organizations/{id}/privacy-requests*` |

Once FE-01 to FE-04 pass verification, set `SCHOOL_ERP_LEGAL_FRONTEND_INTEGRATED=1` in that environment.

## 11. Draft texts
Synthetic starting drafts for the seven public documents are in [`docs/legal-drafts/`](legal-drafts/). They are **DRAFT — require Product Owner and qualified legal review**, contain bracketed placeholders instead of invented facts, and must be entered through the Legal Editor workflow; they are never loaded automatically. On 11 December 2026 they were expanded into demonstration editions (each opens with a visible *Demonstration edition* notice; no bracketed placeholders).

**Demonstration publication (`LEGAL-DEMO-001`, 11 December 2026, persistent `school_erp_dev` only, Product Owner authorized):** the seven expanded demonstration-edition texts in `docs/legal-drafts/` (unchanged; `README.md` not loaded) were drafted by the development Legal Editor (user 2) and published by the separate development Legal Publisher (user 3) through `/api/v1/platform/legal/*` as versions `1`–`7`, label `1.0-demo`, language `en`, effective `2026-12-11 10:54:55 UTC` (immediately on publication). Audit: `legal_document_version.drafted` ×7 (actor 2), `legal_document_version.published` ×7 (actor 3). Each version's SHA-256 equals the file's normalized text (e.g. Privacy Policy `0524701a…`). Public APIs (`/legal/documents`, `/legal/documents/{code}`, `/versions`, `/legal/versions/{id}`) return the complete text for all seven; the four internal documents and unknown codes return `404`. A re-run of the import creates nothing (idempotent). Verified pre-publication backup: `%LOCALAPPDATA%\SchoolERP\backups\PLATFORM-ACCOUNT-001\school_erp_dev-0021-pre-legal-20261211-105411.sql` (SHA-256 `B2D65A8A46455CE122CE6138A91692A3A387C0B0033E6255F1333CBDD551BA23`, isolated restore matched). Enforcement remains **off** (`/legal/registration-requirements`: `enforced: false`, `activation_state: FRONTEND_INTEGRATION_PENDING`); `SCHOOL_ERP_LEGAL_FRONTEND_INTEGRATED` not set; no acceptance, consent or request record exists. This is **not** production publication, legal approval or a compliance claim; production still needs qualified legal review and the §8 launch dependencies.

**Frontend observations (reported to the Solution Architect; not changed — frontend is Antigravity's layer):** all seven `/legal/*` routes render the full text with version, effective date and language; the leading `> Demonstration edition …` blockquote line is shown with a literal `>` (the text-only renderer has no blockquote support); the title appears twice (page heading and the document's own `#` heading); the Next.js dev server logs a `params` outside `<Suspense>` warning for `/legal/[slug]`.
