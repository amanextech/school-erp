# Cloudflare Hybrid Post-Quantum Proof of Concept — Technical Evidence Report

> **Documentation synchronization — 10 December 2026.** This package updates the uploaded documentation using the FOUNDATION-RCA-001, FOUNDATION-RCA-002 and GIT-AUDIT-001 reports supplied in this conversation. Verification results are **agent-reported**, not independently reproduced for this document edit. Claude GIT-RECON-001 and GIT-FINAL-FIX-001 have since completed (10 December 2026) and the foundation checkpoint was authorized for `main` (GIT-CHECKPOINT-001); hosted CI qualification and production release are still not approved. No live repository, database or Git state was changed while preparing this package.

| Record | Value |
|---|---|
| Project | School Management ERP |
| Evidence completion date | 8 December 2026 |
| Document status | Final POC assessment; production architecture not approved |
| Overall verdict | **PASS — all four gates accepted** |
| Product owner | Amit Kadia |
| Implementation and testing | Antigravity |
| Architecture and acceptance review | ChatGPT |
| Intended repository location | `D:\School-ERP\docs\CLOUDFLARE-PQC-POC-REPORT.md` |
| Primary local evidence | `D:\School-ERP-PQC-POC\reports\POC-RESULTS.md` |

> **Evidence provenance:** This report consolidates the four gate completion reports supplied by the Product Owner and the subsequent architectural acceptance and handover. It is the final consolidated POC record, not an independent audit or a substitute for the original logs, scripts and local evidence report. The reviewer did not execute the tests or independently inspect the complete local files. “Verified” below means demonstrated by the reported test evidence unless otherwise qualified. No credentials or token values are reproduced.

## 1. Executive conclusion

The POC demonstrated that a conventional Docker-hosted Next.js frontend and FastAPI backend can be reached through Cloudflare's public HTTPS edge and a remotely managed Cloudflare Tunnel without running application code on Cloudflare Workers or Cloudflare Containers.

Actual TLS 1.3 hybrid key establishment using `X25519MLKEM768` was reported by OpenSSL against the POC hostname in both default and hybrid-only negotiation tests. Classical `X25519` compatibility was also demonstrated. The connector registered four QUIC connections with mandatory post-quantum key agreement enabled. The final reliability matrix returned 700/700 valid first-attempt responses, and all three services recovered after controlled stop/restart tests.

| Gate | Acceptance | Principal evidence |
|---|---|---|
| 1 — Local application | PASS | 220/220 measured requests; Docker health, browser and recovery checks |
| 2 — Tunnel integration | PASS | Four QUIC connections; public DNS, HTTPS, API and recovery checks |
| 3 — Cryptographic verification | PASS | Actual hybrid and classical TLS group selection; documented boundaries |
| 4 — Reliability and recovery | PASS | 700/700 first-attempt successes; three recovery scenarios; PQC regression |

**Conclusion:** Cloudflare edge + Cloudflare Tunnel + conventional Docker-hosted Next.js and FastAPI is a feasible candidate for the School ERP. Private MariaDB remains an existing main-project decision, not a tested POC component. Production adoption, hosting, internal encryption and availability design remain subject to approval and qualification.

The POC does **not** establish end-to-end post-quantum protection, post-quantum certificate authentication, browser-specific negotiated PQC, production scalability, high availability, data-at-rest protection or DPDP compliance.

## 2. Background, objectives and scope

The School ERP is a multi-tenant product initially intended for Gujarat schools using CBSE, CISCE (ICSE/ISC) and GSEB. Its approved application stack at POC inception included Next.js 16, React 19, TypeScript, Tailwind CSS, Python 3.13, FastAPI, SQLAlchemy, Alembic and Docker-managed MariaDB 11.8.10. Android and iOS were deferred until after web MVP approval. The reported Milestone 1A baseline was migration `0005` and 957 passing tests, with organization/school/campus relationships, users, memberships, roles, permissions, platform authority, support-access grants, audit/security events and emergency suspension controls. This is historical context, not a reverified current main-project checkpoint.

The experiment addressed earlier backend request failures encountered during a separate MORA ERP Cloudflare hosting exercise. It tested whether conventional application execution could be separated from Cloudflare edge security while retaining standards-based hybrid post-quantum transport. It did not diagnose or reproduce the original MORA failures and cannot establish their root cause.

Objectives:

- Demonstrate isolated Next.js/FastAPI Docker functionality and genuine API communication.
- Publish only the frontend through Cloudflare Tunnel and validate HTTPS and cache behavior.
- Demonstrate actual hybrid key agreement against the POC hostname and classical client compatibility.
- Enforce PQC on the QUIC tunnel; distinguish enforcement from directly observed selected groups.
- Exercise modest concurrency and controlled component recovery without extrapolating production capacity.
- Preserve unrelated resources and avoid custom cryptography, broad account credentials and additional paid services.

Excluded: database integration, authentication, business modules, real school/personal data, VPS hosting, large-scale load testing, production rollout, Git operations, destructive Docker cleanup and unrelated DNS changes. The actual repository `D:\School-ERP` and existing School ERP, MORA and ADOMS resources were protected. No changes to these resources were reported; a full independent before/after inventory was not supplied.

## 3. Environment and tested architecture

| Item | Reported configuration |
|---|---|
| Host | Existing Windows 11 Pro development machine with Docker |
| POC workspace | `D:\School-ERP-PQC-POC` |
| Compose project | `school-erp-pqc-poc` |
| Docker network | `school-erp-pqc-poc-net` |
| Frontend | Next.js 16.5.1, React 19, TypeScript, standalone build |
| Backend | Python 3.13-slim, FastAPI |
| Local URL | `http://127.0.0.1:3100/` |
| Public URL | `https://pqc-poc.amcustomops.com/` |
| Frontend container | `school-erp-pqc-poc-frontend` |
| Backend container | `school-erp-pqc-poc-backend` |
| Connector container | `school-erp-pqc-poc-cloudflared` |
| Database | None in POC |
| Production server | None; no VPS used |

```text
Compatible or classical TLS client
    | HTTPS / TLS 1.3 (hybrid group verified with OpenSSL)
Cloudflare edge — public TLS termination
    | QUIC / mandatory PQ key agreement
Cloudflared connector
    | HTTP/1.1 — frontend:3000
Next.js frontend / same-origin API proxy
    | HTTP/1.1 — backend:8000
FastAPI backend
    [No database in POC]
```

The frontend host port was bound to `127.0.0.1:3100`; its internal port was 3000. Neither FastAPI nor the connector had published host ports. The frontend fetched the backend message through its same-origin `/api/hello` route, forwarding to `http://backend:8000/api/hello`. Cloudflare published the frontend, not FastAPI directly. The two internal HTTP links were unencrypted despite the dedicated Docker bridge network.

### 3.1 Functional contract

Frontend rendered the four required lines:

- School Management ERP
- Cloudflare Post-Quantum Encryption POC
- Frontend Status: Running
- Hello from School ERP FastAPI

The final line was obtained through an actual API call, not a simulated status.

| Endpoint | Expected response |
|---|---|
| Internal FastAPI `GET /health` | `{"status":"ok"}` |
| Internal FastAPI `GET /api/hello` | `{"message":"Hello from School ERP FastAPI"}` |
| Frontend `GET /api/hello` | Same backend JSON, HTTP 200 when healthy |
| Frontend API during backend outage | HTTP 502, `{"error":"Backend unavailable (fetch failed)"}` |

API cache policy: `Cache-Control: no-store, no-cache, must-revalidate`.

## 4. Gate 1 — Local Docker application

**Acceptance: PASS.** Both application containers were built and reported healthy. Browser inspection confirmed all four text lines, HTTP 200 on `/api/hello`, and zero console errors. Backend interruption produced the expected controlled 502; backend and frontend restarts restored functionality. Existing `school-erp-mariadb` remained healthy and was reported untouched.

| Scenario | Requests | Successes | Concurrency | Average (ms) | P95 (ms) |
|---|---:|---:|---:|---:|---:|
| Local homepage | 100 | 100 | 1 | 10.45 | 27.85 |
| Local API | 100 | 100 | 1 | 9.68 | 28.95 |
| Concurrent burst | 20 | 20 | 5 | 8.59 | 23.28 |
| Total | 220 | 220 | — | — | — |

No unexpected failures were reported. Both containers ran as non-root, with `Privileged=false`, `ReadOnly=true`, `CapDrop=[ALL]`, `no-new-privileges:true`, and no host mounts. The initial environment inspection exited with code 1; its exact cause was not established, but subsequent builds and verification succeeded.

Gate 2 was initially blocked by absent Cloudflare authorization, connector installation and DNS. At that point the proposed hostname `pqc-poc.amanextech.com` returned NXDOMAIN. The Product Owner subsequently selected the separate previously unused domain `amcustomops.com` to avoid interference with AMANEX applications.

## 5. Gate 2 — Cloudflare Tunnel integration

**Acceptance: PASS.** Public connectivity, application routing, connector configuration, dynamic API responses and controlled recovery were demonstrated.

### 5.1 Dashboard and route configuration

The Product Owner manually created a remotely managed tunnel from the account-level dashboard, using the existing Free-plan domain. The dedicated tunnel name was `school-erp-pqc-poc`. The published route was created within that tunnel, rather than the private network route creation screen.

| Setting | Value |
|---|---|
| Route type | Published Application |
| Subdomain | `pqc-poc` |
| Domain | `amcustomops.com` |
| Hostname | `pqc-poc.amcustomops.com` |
| Path | Empty |
| Origin service | `http://frontend:3000` |
| DNS record | CNAME for `pqc-poc.amcustomops.com` pointing to dedicated `cfargotunnel.com` hostname |
| Management | Remotely managed, dashboard administered |

Cloudflare confirmed route and DNS creation. The dashboard required the full service URL including `http://`; the bare `frontend:3000` was rejected. Tunnel identifiers and credentials are intentionally omitted. No unrelated DNS modifications were reported.

### 5.2 Connector runtime configuration

- Official image: `cloudflare/cloudflared:2026.12.0`.
- Pinned digest: `sha256:cfe98613e211b393c5dd7dfd7adc4d302a16d87d7601b5f193edf343cc1e0254`.
- Runtime user: `65532:65532`.
- Effective settings: `no-autoupdate:true`, `p:quic`, `protocol:quic`, `post-quantum:true`, `pq:true`, token-file authentication.
- `restart: unless-stopped`; read-only root filesystem; all Linux capabilities dropped; no-new-privileges; privileged mode disabled; no published ports; dedicated POC Docker network.
- No Docker socket mount or host networking under the approved configuration; exact Compose file was not independently inspected by the reviewer.
- The token-file mount was read-only. Host secret directory ACL inheritance was removed and access limited to the current user, SYSTEM and Administrators, as reported.
- No broad Cloudflare API token, DNS editing token or account origin certificate was required for the connector.
- No automatic in-container upgrades; production image selection and patch management remain future decisions.

The initial token file contained the complete installation command, causing `Provided Tunnel token is not valid.` Antigravity extracted the raw token locally without reporting its value. Subsequent connector startup succeeded. The secret file path, value, tunnel UUID and account identifiers are omitted from this permanent repository report. Do not copy POC credentials into production or inspect secret contents during evidence review.

Compose validation returned `COMPOSE_CONFIG_VALID`. A preceding flag-help validation exited with code 1; runtime settings and successful registration subsequently established the relevant effective configuration.

### 5.3 Registration and public DNS/TLS observations

UDP QUIC connectivity prechecks passed to `region1.v2.argotunnel.com` and `region2.v2.argotunnel.com` (`suggested_protocol=quic`). Four connections (`connIndex=0..3`) registered with `protocol=quic`, initially at `bom03`, `bom10`, `bom06`, `bom09`. Later reports included `bom12`. These are observed connection identifiers, not proof of host or regional disaster recovery.

Connector curve preferences: `[X25519MLKEM768 CurveID(65074)]`. Remote ingress synced to `http://frontend:3000` for the POC hostname. Actual individual tunnel-selected groups were not independently captured; see Gate 3.

Observed public DNS addresses: `104.21.12.97`, `172.67.194.8`, `2606:4700:3032::6815:c61`, `2606:4700:3035::ac43:c208`. These are historical Cloudflare edge observations, not origin addresses or permanent configuration values.

Public TLS: `TLSv1.3`, `TLS_AES_256_GCM_SHA384`; valid Let's Encrypt certificate for `*.amcustomops.com` and `amcustomops.com`, reported expiry 11 February 2027 11:49:45 GMT. Certificate details are observations, not production requirements.

| Verification | Reported result |
|---|---|
| Public homepage | HTTP 200; `CF-Cache-Status: DYNAMIC` |
| Public `/api/hello`, two consecutive requests | HTTP 200; correct JSON; `DYNAMIC`; no-store cache directives |
| Public `/health` | HTTP 404; backend health route not published |
| Browser | All four lines; API HTTP 200; zero console errors |
| Local homepage and API | HTTP 200 |
| Connector stopped | Local API remained HTTP 200 |
| Connector restarted | Public API restored to HTTP 200 |
| Backend stopped/restarted | Public API 502, then healthy/200 |
| Existing MariaDB | Healthy; reported untouched |

An initial public DNS/TLS/HTTPS verification command exited with code 1; the test script was later adjusted to use a standard User-Agent and succeeded. The exact cause of every initial failure was not independently established.

## 6. Gate 3 — Actual hybrid post-quantum verification

**Acceptance: PASS.** Direct OpenSSL evidence established actual negotiated hybrid key establishment against the POC hostname. Browser-specific inspection was attempted but unavailable, as permitted by the predefined gate criteria.

### 6.1 Tools and test methodology

Temporary isolated Docker container `alpine:latest`, reported digest `sha256:69447917796609cfd4bc55d0e4989e311549510ca3c5ee4eb768e25dce5f78bc`, removed with `--rm` after each run. OpenSSL 3.5.10 (1 December 2026) was used. Local Python SSL also used OpenSSL 3.5.10 but did not expose `SSLSocket.group()`.

The test design used TLS 1.3, the correct SNI hostname and certificate/hostname verification against `pqc-poc.amcustomops.com:443`. Reference commands from the approved test prompt (not a verbatim raw execution transcript):

```sh
openssl s_client -connect pqc-poc.amcustomops.com:443 -servername pqc-poc.amcustomops.com -tls1_3 -verify_hostname pqc-poc.amcustomops.com -verify_return_error
openssl s_client -connect pqc-poc.amcustomops.com:443 -servername pqc-poc.amcustomops.com -tls1_3 -groups X25519MLKEM768 -verify_hostname pqc-poc.amcustomops.com -verify_return_error
openssl s_client -connect pqc-poc.amcustomops.com:443 -servername pqc-poc.amcustomops.com -tls1_3 -groups X25519 -verify_hostname pqc-poc.amcustomops.com -verify_return_error
```

### 6.2 Observed negotiation results

| Test | TLS | Cipher suite | Selected group / evidence | Verification |
|---|---|---|---|---|
| Default client | TLSv1.3 | TLS_AES_256_GCM_SHA384 | `Negotiated TLS1.3 group: X25519MLKEM768` | OK (0) |
| Hybrid-only | TLSv1.3 | TLS_AES_256_GCM_SHA384 | `Negotiated TLS1.3 group: X25519MLKEM768` | OK (0) |
| Classical-only | TLSv1.3 | TLS_AES_256_GCM_SHA384 | `Peer Temp Key: X25519, 253 bits` | OK (0) |

Default test peer signature type: `ecdsa_secp256r1_sha256`.

`X25519MLKEM768` combines classical X25519 and ML-KEM-768 key establishment. The TLS cipher suite identifies symmetric authenticated encryption and hashing-related algorithms; it does not establish the negotiated key exchange group. The reported ECDSA signature is classical authentication. Hybrid key establishment is not evidence of post-quantum certificate authentication or data-at-rest encryption.

Classical TLS 1.3 compatibility was demonstrated; compatibility with all legacy browsers/devices was not. Public client group selection and tunnel PQ enforcement are independent.

### 6.3 Browser evidence and limitation

Chromium `152.0.7977.167` (Antigravity `2.38.0`, Windows x64) rendered all four lines, received HTTP 200 and the correct FastAPI payload, and reported zero console errors. The `webview_browser` interface did not expose `Response.securityDetails()`, `page.evaluate()` or DevTools/CDP security state. The browser's actual negotiated group and HTTP/2 versus HTTP/3 protocol could not be observed. `alt-svc: h3=":443"; ma=86400` was advertised; this does not prove HTTP/3 use. No browser-specific PQC negotiation claim is made.

### 6.4 Tunnel evidence and limitation

Cloudflared 2026.12.0 maintained four active QUIC connections with `--protocol quic --post-quantum` and curve preferences `[X25519MLKEM768 CurveID(65074)]`. Mandatory post-quantum mode is intended to prevent classical key agreement fallback on QUIC; the reported successful registration under enforcement supports this conclusion according to the documented behavior used during the exercise. The preference list is not direct evidence of the exact selected group for each individual connection. No independently captured tunnel handshake selection was supplied. No classical or HTTP/2 fallback was reported.

### 6.5 Transport boundaries

| Boundary | Transport | Encryption | PQC evidence |
|---|---|---|---|
| Compatible TLS client → Cloudflare edge | HTTPS/TLS 1.3 | Yes | Actual X25519MLKEM768 selection verified by OpenSSL |
| Classical TLS client → Cloudflare edge | HTTPS/TLS 1.3 | Yes | Actual X25519 compatibility verified |
| Cloudflare network ↔ cloudflared | QUIC | Yes | Mandatory PQ enforcement and successful registration; exact selected groups not independently inspected |
| Cloudflared → Next.js | HTTP/1.1 | No | Not applicable |
| Next.js → FastAPI | HTTP/1.1 | No | Not applicable |
| FastAPI → MariaDB | Not present | Not tested | Not tested |

Cloudflare terminates public TLS and therefore processes application traffic at the edge. Internal network isolation is not encryption. This architecture is not end-to-end PQ encrypted.

All three POC containers remained operational, no temporary verification containers remained, no new public ports were reported, the existing MariaDB was unaffected, and `gate2_test.py` passed after cryptographic checks.

## 7. Gate 4 — Reliability, controlled recovery and final regression

**Acceptance: PASS.** The final test matrix completed with 700/700 valid first-attempt responses. All three controlled restart scenarios recovered. Post-recovery hybrid TLS and classical compatibility were reconfirmed. No security configuration weakening was reported.

### 7.1 Workload and measured results

The approved test used seven sequential scenarios with a maximum concurrency of 10. Four warm-up requests returned HTTP 200 and were excluded from the measured 700 requests. Recovery and diagnostic requests were also excluded. The test design required certificate and response-content validation, monotonic duration measurements, bounded timeouts and separate reporting of first-attempt failures. The supplied summary establishes first-attempt success but does not include the complete script, timeout settings, connection-reuse methodology, elapsed times or detailed pre-test/resource utilization measurements; consult the primary evidence before relying on these details.

| Scenario | Requests | Concurrency | HTTP 200 | Min (ms) | Avg (ms) | Median (ms) | P95 (ms) | Max (ms) | Observed req/s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A. Local homepage | 100 | 1 | 100 | 1.71 | 5.94 | 2.20 | 25.53 | 28.42 | 167.64 |
| B. Local API | 100 | 1 | 100 | 2.47 | 9.69 | 3.57 | 28.42 | 31.37 | 102.82 |
| C. Public homepage | 100 | 1 | 100 | 315.97 | 396.10 | 360.64 | 641.30 | 705.44 | 2.52 |
| D. Public API | 100 | 1 | 100 | 302.00 | 349.36 | 348.74 | 378.71 | 471.77 | 2.86 |
| E. Public API | 100 | 5 | 100 | 307.33 | 349.72 | 347.56 | 384.81 | 439.49 | 13.94 |
| F. Public API | 100 | 10 | 100 | 314.91 | 367.14 | 352.75 | 397.78 | 806.39 | 25.60 |
| G. Mixed public traffic | 100 | 5 | 100 | 310.72 | 363.53 | 355.66 | 422.70 | 800.68 | 13.47 |

Scenario G consisted of 50 homepage and 50 API requests. Local requests used `http://127.0.0.1:3100`; public requests used `https://pqc-poc.amcustomops.com`. Homepage path `/`; API path `/api/hello`.

| Aggregate metric | Result |
|---|---:|
| Measured requests | 700 |
| First-attempt successes | 700 |
| First-attempt success rate | 100.0% |
| Failed requests | 0 |
| Connection errors | 0 |
| TLS errors | 0 |
| Timeouts | 0 |
| Invalid payloads | 0 |
| Unexpected Cloudflare errors | 0 |
| Excluded warm-up successes | 4/4 |

Gate 1 separately recorded 220/220 successes; these are not part of the Gate 4 total. Neither count includes all gate-specific diagnostics or deliberate outages.

### 7.2 Performance interpretation

From concurrency 1 to 10, public API average latency increased from 349.36 to 367.14 ms (approximately 5.1%); P95 increased from 378.71 to 397.78 ms (approximately 5.0%); observed throughput increased from 2.86 to 25.60 requests/sec (approximately 8.95 times). These observations support basic reliability within the tested workload, not a maximum sustainable throughput or service-level guarantee.

Sequential public API average latency was 349.36 ms versus 9.69 ms locally. Public homepage average was 396.10 ms versus 5.94 ms locally. Internet routing, ISP, TLS connection setup, connection reuse, edge processing, origin environment and tunnel transport may contribute. The experiment did not isolate these contributions, or compare PQC against an otherwise identical classical workload. Do not attribute the latency difference specifically to PQC or Cloudflare Tunnel. Retest on the selected production environment with representative application workloads and documented client methodology.

### 7.3 Cache behavior

All 350 measured public API responses (100 each in D/E/F plus 50 in G) returned the expected payload and:

```text
CF-Cache-Status: DYNAMIC
Cache-Control: no-store, no-cache, must-revalidate
```

No unexpected stale payloads were reported. This is evidence for the minimal API only; it does not establish tenant-safe caching for authenticated responses. Detailed static asset cache measurements were not supplied. Production must separately govern static assets, public content, authenticated responses, tenant-specific server-side caches and private document delivery.

### 7.4 Controlled recovery

The recovery test stopped and restarted each POC service independently. Timings are reported elapsed durations following restart, not full outage durations or production RTO commitments. Expected outage failures are separate from the 700-request success count.

| Service | Observed behavior while stopped | Healthy / registered | Public homepage restored | Public API restored |
|---|---|---:|---:|---:|
| FastAPI backend | Public API HTTP 502 | 6.35 s | Not reported | 6.67 s |
| Next.js frontend | Public HTTP 502 | 6.38 s | 6.76 s | 7.14 s |
| Cloudflared connector | Public HTTP 502; local API HTTP 200 | Four QUIC connections in 3.60 s | 4.08 s | 4.53 s |

The connector timing test was repeated after adjustment to `gate4_recovery.py`. The initial timing result and precise instrumentation change were not included in the supplied summary. These results demonstrate recovery after controlled restart; they do not demonstrate automatic failover, zero downtime, host-level resilience or recovery from loss of the origin machine.

### 7.5 Post-recovery cryptographic regression

OpenSSL 3.5.10 again reported `Negotiated TLS1.3 group: X25519MLKEM768` and `Verification: OK`; classical compatibility again reported `Peer Temp Key: X25519, 253 bits`. The temporary Alpine verification container was removed. Cloudflared 2026.12.0 maintained four active QUIC connections, `--protocol quic --post-quantum`, and the reported curve preferences `[X25519MLKEM768 CurveID(65074)]`. No classical fallback was reported. The exact tunnel-side selected groups remain unobserved independently.

### 7.6 Final runtime and isolation checks

All three POC containers were reported up/healthy with non-root users, `Privileged=false`, `ReadOnly=true`, `CapDrop=[ALL]` and `no-new-privileges:true`. FastAPI and cloudflared had no published host ports. The frontend remained bound to `127.0.0.1:3100`. Existing `school-erp-mariadb` was reported untouched and healthy. No temporary verification containers were reported remaining. No modifications to the actual School ERP workspace or unrelated infrastructure were reported. These are reported checks, not a complete independent resource audit.

## 8. Consolidated security assessment

| Control / property | Evidence status |
|---|---|
| TLS 1.3 and valid public certificate | Verified for tested clients |
| Hybrid X25519MLKEM768 key establishment | Actual negotiation reported by OpenSSL (default, forced hybrid and post-recovery) |
| Classical X25519 compatibility | Verified for tested TLS 1.3 client |
| Browser-specific hybrid negotiation | Not directly observed |
| Tunnel QUIC and mandatory PQC | Effective settings and successful registration verified; exact per-connection selected group not independently observed |
| Tunnel classical fallback | Prohibited by approved mandatory configuration; no fallback reported |
| Public backend port | None published; public `/health` returned 404 |
| Local frontend exposure | Localhost-only binding reported |
| Connector credential scope | Dedicated tunnel token, restricted local storage and read-only mount reported |
| Container privileges | Non-root, read-only, dropped capabilities, no-new-privileges, non-privileged reported |
| Network isolation | Dedicated POC bridge network; not proof of fine-grained service segmentation |
| Internal transport | Unencrypted HTTP/1.1 on both application links |
| API cache behavior | 350/350 measured public API responses dynamic with no-store directives |
| Database isolation, transport and encryption | Not tested; no POC database |
| Tenant isolation, authorization and session security | Not tested in POC |
| Certificate authentication | Classical ECDSA signature reported; no PQ signature claim |
| End-to-end PQ protection | Not established; public TLS terminates at edge; internal HTTP is unencrypted |
| Data-at-rest PQ protection | Not tested |
| Penetration testing, vulnerability and dependency audits | Not performed as part of this POC |

The edge can terminate TLS and access plaintext application data as part of normal proxy operation. Production privacy, data flow, contractual and threat-model reviews must account for this boundary. A private Docker network is not proof of cryptographic confidentiality or authorization between services. Four tunnel connections supply connection-level redundancy, not four independent origin hosts or connectors.

## 9. Issue and deviation register

| Observed issue / deviation | Resolution or disposition |
|---|---|
| Initial environment inspection exited with code 1 | Later builds and tests passed; exact cause not established |
| Initial proposed hostname NXDOMAIN and missing account authorization | Product Owner selected unused alternative domain and created dedicated tunnel |
| Tunnel menu absent in domain dashboard | Account-level tunnel navigation used |
| Private network route screen opened | Correct Published Application route used |
| Origin service URL lacked `http://` | Full URL accepted; route and DNS created |
| Connector flag-help validation exited with code 1 | Compose validation and subsequent runtime registration passed; precise help exit cause not established |
| Initial invalid token file contained entire Docker command | Raw token extracted locally without reporting secret value |
| Initial token encoding inspection exited with code 1 | Subsequent local checks and startup succeeded; exact inspection failure cause unreported |
| Initial public DNS/TLS/HTTPS check exited with code 1 | Subsequent checks passed; exact initial cause not established |
| Public test script adjusted to use standard User-Agent | Rerun successful; no claim that this explains every initial failure |
| Browser tooling lacked negotiated group/HTTP protocol visibility | OpenSSL used for direct group evidence; browser limitation retained |
| Exact tunnel group unavailable | Mandatory enforcement plus registration accepted, not misrepresented as directly inspected selection |
| Connector timing test adjusted and repeated | Final reported recovery measurements retained; prior timing and change details not supplied |
| Public latency substantially higher than local | Documented; cause attribution and production latency qualification deferred |
| Detailed CPU/memory, test-network and connection-reuse measurements absent from supplied final summary | Evidence gap; inspect primary report/scripts if needed; no values invented |

No unresolved issue invalidates the scoped POC objectives under the acceptance criteria used. The evidence gaps do limit the conclusions that may be drawn. No formal production release acceptance is implied.

## 10. Cost findings

No incremental paid subscription was reported as necessary for the POC. The domain zone used the Free plan, the tunnel and hybrid PQC capability were used without a reported new subscription, and the experiment reused existing Docker, local hardware and internet connectivity. Total **reported incremental POC subscription cost: ₹0**. This is not a billing audit or proof of zero total cost. Existing domain registration, hardware, power, internet and pre-existing account subscriptions are excluded. The handover noted existing Workers Paid Plan and Stream subscription entries; their billing status and usage were outside scope. Production hosting, storage, backups, monitoring, support and premium security features require separate current pricing review. No subscription modification is authorized by this report.

## 11. Production architecture recommendations — not implementation approval

The preferred candidate is Cloudflare DNS and public security edge, remotely managed Cloudflare Tunnel, conventional Docker-hosted Next.js and FastAPI, and private MariaDB (retaining the existing database decision). This separates application hosting from edge security and does not require Cloudflare Workers or Containers for the main ERP runtime.

| Area | Recommendation | Decision status |
|---|---|---|
| Cloudflare DNS and edge | Prefer tested pattern | Production adoption pending reconciliation/approval |
| Cloudflare Tunnel | Prefer outbound connector and dedicated production identity | Production adoption pending |
| Next.js/FastAPI conventional Docker | Adopt as candidate architecture direction | Actual integration not authorized |
| Same-origin API routing | Prefer reviewed proxy/gateway; avoid direct public FastAPI exposure | Production design pending |
| MariaDB | Retain existing project decision; private database access | Existing decision, not tested here |
| Public hybrid TLS | Prefer standards-based hybrid key establishment for compatible clients | Production configuration and qualification pending |
| Classical client compatibility | Retain appropriate compatibility | Supported client matrix pending |
| Tunnel mandatory PQC over QUIC | Preferred subject to network/availability qualification | Production enforcement policy unapproved |
| Internal service security | Assess TLS/mTLS, authentication and segmented networks against threat model | Design decision open |
| Hosting provider, region and production domain | Select separately | Open |
| High availability, backups and disaster recovery | Design independently | Open |
| Cloudflare paid features | Evaluate only when justified | Not approved |

A potential production network design separates connector-to-frontend, frontend-to-backend and backend-to-database networks. The connector should not need unrestricted access to the database or backend. This is a proposal, not a tested or approved design. Assess internal transport encryption, authenticated service communication and isolation against actual threats rather than assuming every internal link requires a particular technology.

Mandatory QUIC/PQC enforcement introduces an availability dependency on suitable outbound UDP connectivity (including the connector's required UDP 7844 access). Qualify the selected hosting network and firewall behavior; do not silently weaken cryptographic enforcement to resolve a connectivity problem. Evaluate an explicitly approved availability policy before production.

## 12. Remaining production qualification requirements

All requirements in this section remain outside completed POC acceptance. They must be reconciled with the main project's existing roadmap and decision records, not automatically scheduled as new immediate implementation work.

### 12.1 Actual application integration

- Review actual Next.js/FastAPI architecture, Dockerfiles, health/readiness checks and existing governance decisions.
- Qualify same-origin API routing with authenticated, tenant-specific requests, sessions, cookies, errors, uploads/downloads and future mobile access.
- Retain the approved application technology stack unless explicitly changed; introduce Cloudflared only at the approved milestone.
- Validate organization, school and campus tenant boundaries, membership, permissions, platform authority, support grants, emergency suspension and audit/security events across real endpoints.
- Assess deployment, migrations, compatibility and rollback with the actual application, not copied POC code.

### 12.2 Hosting and network architecture

- Select provider, region, compute, memory, storage, bandwidth, budget, operating model and production domain.
- Verify UDP/QUIC connectivity, firewall rules, reconnect behavior, egress requirements and the availability impact of mandatory PQC/no fallback.
- Review host hardening, ingress exposure, network segmentation, origin access controls, internal TLS/mTLS and service authentication.
- Select reviewed, supported production image versions/digests; implement dependency/image vulnerability scanning, provenance, patch management and controlled upgrades.
- Use dedicated production tunnel identity and credentials; define secure provisioning, access controls, rotation, revocation, incident response and secret lifecycle. Never reuse POC credentials automatically.

### 12.3 Database, storage and data protection

- Keep MariaDB private and validate database authentication, least-privilege access, tenant isolation and network restrictions.
- Review database transport security, encryption at rest, key management, migrations and rollback.
- Establish private file/document storage, authorized delivery, retention, deletion and tenant-safe access controls.
- Design encrypted backups, backup retention, storage provider, restoration rehearsals, integrity checks and disaster recovery objectives.
- Test representative database and storage workloads; no such workloads were included in this POC.

### 12.4 Application and edge security

- Qualify authentication, authorization, role/permission enforcement, support-access governance, emergency suspension, sessions and secure cookies.
- Review CSRF, request-origin controls, input validation, secure HTTP headers, rate limiting, abuse prevention and dependency security.
- Establish safe cache rules for static assets, public content, authenticated and tenant-specific responses, private files and internal application caches.
- Validate cross-tenant isolation and conduct security assessments, vulnerability testing and penetration testing before production.
- Verify audit-event integrity, access, retention and incident investigation requirements.

### 12.5 Browser/mobile compatibility and cryptography

- Test supported Chromium, Firefox, Safari and older supported browsers on representative school computers; test Android and iOS clients when mobile implementation is approved.
- Directly observe negotiated TLS groups and HTTP protocols where tooling permits; distinguish actual selection from advertisement.
- Confirm hybrid and classical client behavior, certificate and hostname validation, and tunnel enforcement after deployments, recovery and updates.
- Review certificate authentication and internal/data-at-rest cryptography separately from hybrid key establishment. Do not implement custom cryptographic algorithms.

### 12.6 Performance and scalability

- Measure actual authenticated workloads, database-intensive queries, admissions, attendance, fee workflows, reporting, document generation, uploads/downloads and simultaneous multi-school activity.
- Define representative traffic mix, peak concurrency, test duration, connection reuse, timeout/retry behavior, resource instrumentation, error budgets, latency percentiles and throughput objectives.
- Test from representative client locations against the selected production hosting region. Separate local origin baseline, end-to-end latency and cryptographic/connection-setup contributions where practicable.
- Establish resource utilization, saturation behavior, long-duration stability and capacity planning before estimating tenant or user limits.
- The POC's maximum concurrency of 10 and 700-request sample do not demonstrate capacity for tens or hundreds of schools or 50,000 users.

### 12.7 Availability, operations and disaster recovery

- Establish service-level targets, recovery time and recovery point objectives based on product requirements.
- Test host, ISP/network, connector, frontend, backend and database failures; assess relevant regional/edge dependencies.
- Evaluate multiple connectors on independent hosts, multiple application instances, database resilience and failover where justified.
- Test deployment rollback, migration recovery, backup restoration and credential rotation under controlled conditions.
- Implement monitoring, alerting, logs, health checks, audit retention, incident response, operational ownership and customer support processes.
- Distinguish automatic recovery from manual restart and connection redundancy from service/host redundancy.

### 12.8 Indian DPDP and privacy qualification

The actual ERP will process personal data relating to students (including children), parents, teachers and other staff. The POC used no personal data and established no legal compliance certification. TLS, PQC and Cloudflare Tunnel are technical controls, not proof of DPDP compliance.

At the relevant milestone, verify current legislation, rules, commencement dates and applicable obligations using authoritative sources. Assess data categories and processing purposes, minimization, appropriate notices and consent, children's data protections, school/vendor responsibilities, data principal rights, retention/deletion, access and support governance, audit logging, breach notification, subprocessors, Cloudflare and hosting-provider roles, processing locations, applicable cross-border requirements, contractual obligations, backups and incident response. Do not assume that Indian hosting alone establishes compliance. This report does not make a current legal determination.

## 13. Open decisions and governance disposition

The following are not approved by POC completion: production hosting provider and region; domain and tunnel identity; production credential lifecycle; internal TLS and network segmentation; database transport and at-rest encryption; backup and storage providers; high availability/disaster recovery; monitoring; premium Cloudflare services; production subscription budget; production capacity; supported-client matrix; regulatory compliance; and POC decommissioning.

Main-project governance should record the completed experiment, evidence reference, preferred architecture direction, limitations and production qualification dependencies. Reconcile against the latest verified checkpoint and existing decision records before proposing any changes. Prefer updating existing governance documents to duplicating the complete test evidence. Any conflicting approved decision must be surfaced to the Product Owner. The main functional development sequence remains unchanged by this report. No application, database, Docker, Git, DNS, hosting or deployment changes are authorized.

## 14. Permitted security positioning

Evidence-based statement for the experiment:

> The tested POC infrastructure demonstrated standards-based hybrid post-quantum TLS key establishment for compatible OpenSSL clients and successful Cloudflare Tunnel registration under mandatory post-quantum key agreement enforcement.

Only apply corresponding claims to the deployed School ERP after actual implementation and qualification. Do not claim that the ERP is quantum-proof, that every browser uses PQC, that the whole connection is end-to-end post-quantum encrypted, that certificates or stored data are post-quantum protected, that source code is impossible to inspect, that Cloudflare prevents every attack, that four tunnel connections establish full high availability, or that this POC proves production capacity or DPDP compliance.

## 15. Evidence index and operational disposition

The original local evidence report is `D:\School-ERP-PQC-POC\reports\POC-RESULTS.md`. The following paths are reported evidence references, not files independently accessed by the reviewer.

| Relative path under `D:\School-ERP-PQC-POC` | Purpose |
|---|---|
| `reports/POC-RESULTS.md` | Primary four-gate local evidence and results |
| `backend/main.py` | FastAPI endpoints |
| `backend/requirements.txt` | Backend dependencies |
| `backend/Dockerfile` | Backend image definition |
| `frontend/package.json` | Frontend dependencies/configuration |
| `frontend/next.config.ts` | Next.js configuration |
| `frontend/tsconfig.json` | TypeScript configuration |
| `frontend/src/app/layout.tsx` | Frontend layout |
| `frontend/src/app/page.tsx` | POC homepage |
| `frontend/src/app/api/hello/route.ts` | Same-origin API proxy |
| `frontend/Dockerfile` | Frontend image definition |
| `infrastructure/compose.yaml` | Isolated Compose services and connector configuration |
| `tests/gate1_test.py` | Local verification |
| `tests/gate2_test.py` | Public HTTPS, API and cache verification |
| `tests/gate4_test.py` | 700-request reliability matrix |
| `tests/gate4_recovery.py` | Controlled recovery timing |

Gate 3 used direct OpenSSL, Docker and browser verification. A separate Gate 3 script was not confirmed. No additional files are assumed. Restricted secrets are excluded from evidence copying and documentation review. Source and configuration inspection, if needed, must be narrowly scoped and read-only with credential redaction.

At the conclusion of testing, all three POC services remained running, four QUIC connections were active and both local and public endpoints were reported functional. This is the last reported state, not a new live availability check. The public POC is intentionally unauthenticated and contains test content only. Stopping the dedicated public connector after demonstration is recommended, but no shutdown, deletion, DNS change, token rotation or decommissioning is authorized by this report. Preserve evidence for future qualification.

## 16. Final acceptance and limitations of this record

**Final POC verdict: PASS (4/4 gates).** The experiment satisfied the predefined local functionality, public connectivity, hybrid key establishment and basic reliability/recovery objectives. It supports conventional Docker hosting behind Cloudflare as a preferred candidate, not an approved production deployment.

Acceptance is based on Antigravity's supplied reports and architectural review, not independent replication. Outstanding evidence gaps include raw log/script inspection, detailed resource utilization and connection-reuse methodology, browser-specific cryptographic selection, exact tunnel-selected groups, and independent resource-isolation inventory. No production workloads, real database, host-level failover, privacy compliance or comprehensive security audit were tested. No secret values or tunnel identifiers have been included. The report was generated as a standalone Markdown artifact; no changes to the main repository or running POC are required or authorized by its creation.

**End of report.**

## Documentation-status note — 10 December 2026

This technical evidence report is **preserved as a standalone permanent POC record** and is not merged into production architecture decisions. Its four-gate measured results and limitations remain unchanged. Subsequent main School ERP Foundation/RCA work does not imply production adoption of Cloudflare, end-to-end PQC, or MariaDB coverage by this POC. The separately located `D:\School-ERP-PQC-POC` workspace, Docker stack and tunnel credentials must be inventoried separately during a development-machine migration.
