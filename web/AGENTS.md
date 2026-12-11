<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

<!-- BEGIN:nextjs-agent-upgrade -->

## Next.js upgrade reminders

Upgrade reminders emitted by this project's installed Next.js CLI during `next dev` or `next build` are part of the `experimental.agentUpgrade` workflow. Follow these reminders' instructions while respecting user instructions declining upgrades.

<!-- END:nextjs-agent-upgrade -->

## Frontend ownership (GOV-001, 11 December 2026)

The root [`AGENTS.md`](../AGENTS.md) is authoritative for agent responsibilities, cross-agent coordination and the mandatory testing efficiency policy; it is not repeated here.

- **Owner:** Antigravity owns this directory (Next.js, React, TypeScript, design and user experience, responsive layouts, frontend security, integration with approved backend APIs) and its verification (TypeScript, ESLint, Vitest, Playwright/browser). Claude may change files here only with explicit Product Owner authorization.
- **Backend boundary:** do not modify `backend/`, database schemas or migrations without explicit Product Owner authorization. Integrate only with the approved contracts (`docs/FOUNDATION-API-REFERENCE.md`, `tests/contract/openapi.json`); report contract gaps or backend defects to the Solution Architect instead of working around them in the UI.
- **Frontend testing:** run focused Vitest specs and the affected Playwright specs. Run the full Vitest or Playwright suite, or a repeated production build, only with Product Owner authorization. Browser runs use `infrastructure/e2e-environment.ps1` (disposable stack). Add `-Turnstile` when a change touches the bot check (`src/components/auth/bot-check.tsx`, `src/lib/turnstile.ts`); it uses only Cloudflare's published test keys.
- **Security headers:** the CSP lives in `security-headers.mjs` and is applied by `next.config.ts`. Any new external origin, inline-script need or relaxation needs a recorded reason in `docs/APPLICATION-SECURITY.md`. `'unsafe-inline'` is an acknowledged residual risk, not a pattern to extend.

## School ERP Frontend Governance (Checkpoint 004-F)

- **Product identity (BRAND-001):** The product is VEENAKSHARA ([docs/BRAND-GUIDELINES.md](../docs/BRAND-GUIDELINES.md)). Use the `BrandLogo`, `BrandEmblem` and `BrandIdentity` components from `@/design-system` and the `brand-navy` / `brand-purple` / `brand-gold` tokens; never copy logo markup into screens, redraw the artwork or overwrite files in `public/brand/`. The application bar names only an institution the server reported for the signed-in user.

- **Knowledge base & milestone closure:** Follow the root `AGENTS.md` (read `docs/completed-work/PROJECT-STATUS.md` before starting and update the relevant `docs/completed-work/` records at milestone closure).

- **Auth and cache isolation:** Every authenticated Next.js route, server component, prefetch, API proxy and cached resource must be scoped to the active, server-verified session, organization, school(s) and permissions. Authenticated student, guardian, fee, school and tenant data must never be shared between unauthorized users through public/shared caches or prefetched responses. Caching behavior must be explicitly safe for the authenticated request context. Verify tenant switching, session revocation, two-user/cross-tenant cache isolation and CSRF defenses before authenticated UI pages are released. The mere existence of `cacheComponents` / `partialPrefetching` is not proof of leakage; review actual caching behavior in the implementation, and maintain existing Next.js version-specific rules.
- **Approved Release 1 scope:** Release 1 admission operations are staff-managed; parent-facing admission portals, public parent submissions and self-service parent payments remain deferred. Release 1 authorization roles use organization and school scope, with finer class/department restrictions deferred. Support masked cross-school matching, optional campus placement, action-specific approval escalation and cumulative concession-limit feedback.
