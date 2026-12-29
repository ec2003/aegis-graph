# 0014. Frontend SPA architecture (React 19 + TypeScript + Vite) and UI verification tier

- **Status:** Accepted
- **Date:** 2026-12-27
- **Deciders:** Platform Engineering, Frontend, Security
- **Affects:** [SyRS.md](../SyRS.md), [Architecture.md](../Architecture.md), [Source Code Documentation.md](../Source%20Code%20Documentation.md), [TESTING.md](../TESTING.md), [WBS.md](../WBS.md), [TRACEABILITY.md](../TRACEABILITY.md), [docs/README.md](../README.md)

## Context

[WBS.md](../WBS.md) commits v1 to shipping two web interfaces with WCAG 2.1 AA compliance (`NFR-07`, `UI-01`–`UI-06`): the Verification Viewer (`6.1.2`) and the Tenant Admin Console (`6.1.3`). However, the v1.0 specification omitted:

1. A frontend technology stack, build/hosting tier in [SyRS.md](../SyRS.md), and `apps/web/` directory in [Source Code Documentation.md](../Source%20Code%20Documentation.md).
2. Explicit WBS ownership for first-party authentication screens (login, invite registration, password reset, OIDC callback), document batch upload (`FR-01`), and `analyst` document accessibility/sharing controls (`FR-09`), while misplacing end-user 6-type feedback submission inside the Tenant Admin Console (`6.1.3`).
3. A UI end-to-end and accessibility test contract in [TESTING.md](../TESTING.md) backing `TRACEABILITY.md`'s `UI E2E / axe` references.

## Decision

1. **Build `apps/web/` as a React 19 + TypeScript + Vite single-page application (SPA)** compiled to immutable static assets and served behind the Kubernetes Ingress Controller / CDN (`web-spa` tier in [SyRS.md](../SyRS.md) §2.1). No server-side Node.js BFF runtime is deployed in v1, eliminating a second auth/session attack surface.
2. **Use strict `HttpOnly` refresh cookies + in-memory access JWTs in the browser.** `apps/web/` calls `/v1/*` directly (same-origin via Ingress routing or explicit `CORS_ALLOWED_ORIGINS`), keeps short-lived access tokens strictly in JavaScript memory (never `localStorage` or `sessionStorage`), and relies on `HttpOnly; Secure; SameSite=Lax` cookies (`Path=/v1/auth`) + fail-closed `Origin` validation per [ADR-0013](0013-synchronous-ml-inference-and-auth-redis-topology.md).
3. **Assign complete v1 UI ownership cleanly across WBS `6.1.2` and `6.1.3`:**
   - **`6.1.2` End-User & Verification Viewer UI:** Authentication views (tenant discovery, local login, invite registration, password reset, OIDC callback), Document Batch Upload & status tracking (`FR-01`), Document Ownership/Accessibility/Sharing drawer (`FR-09`), Multi-Turn Q&A SSE stream with inline citations, split-pane PDF bbox highlighter, SQL drawer, Neo4j subgraph drawer, abstention card (`UI-01`–`UI-09`), and 6-type end-user feedback submission (`FR-05`).
   - **`6.1.3` Tenant Admin Console UI:** Invitations, user role/status/rectification management, group membership management, metadata-only document inventory & ownership transfer (`GET /v1/admin/documents`), OIDC auth-provider config, tenant settings & glossaries (`/v1/admin/settings`, `/v1/admin/glossaries`), HITL entity-merge queue, feedback triage (`/v1/admin/feedback`), DSAR triggers & status polling (`/v1/admin/dsar/*`), audit-log viewer, and FinOps usage view (`GET /v1/admin/usage`, `UI-10`).
4. **Add a Playwright + `axe-core` UI E2E & WCAG 2.1 AA test contract to [TESTING.md](../TESTING.md)** running against `apps/web/` + mock/staging API on PRs touching `apps/web/`.

## Consequences

- **Easier:** Single stateless backend (`rag-api`), zero Node.js server CVE surface in production, clear `apps/web/` scaffolding target for Sprint 0 (`1.2.5`), and verifiable `NFR-07` / `UI-01`–`UI-06` gates.
- **Harder:** Detailed per-screen wireframes remain a pre-Sprint-5 gate (`docs/README.md` §6), and frontend packages (`react`, `vite`, `@playwright/test`, `@axe-core/playwright`) will be pinned in `apps/web/package.json` with lockfile & Trivy scanning during Sprint 0/5 scaffolding.
- **Forbidden:** Storing access or refresh JWTs in `localStorage` or `sessionStorage`; introducing an unapproved SSR/BFF server runtime; shipping `6.1.2` or `6.1.3` without passing automated `axe-core` WCAG 2.1 AA checks.
- **Verified by:** Playwright E2E flows (login/OIDC/refresh, upload/share, cited Q&A with bbox/SQL/subgraph drawers, feedback submission, admin console RBAC denial for `viewer`/`analyst`) and `axe-core` WCAG 2.1 AA assertions in [TESTING.md](../TESTING.md).

## Alternatives considered

- **Next.js App Router with Node.js BFF tier.** Rejected for v1: adds a second stateful/runtime tier to size, patch, and secure in Kubernetes when Ingress same-origin routing + `HttpOnly` cookies already protect browser sessions cleanly.
- **Deferring frontend architecture until Sprint 5.** Rejected: leaves `1.2.5` repo scaffolding, `SyRS.md` ingress routing, and `TESTING.md` `NFR-07` verification undefined during Sprints 0–4.
