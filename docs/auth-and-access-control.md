# Authentication, Authorization & Document Access Control

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Platform Engineering & Security · **Last reviewed:** 2026-12-28 · **Index:** [docs/README.md](README.md)

This document is the **authoritative home** for AegisGraph's endpoint RBAC capability matrix,
3-tier document ownership and accessibility rules, and end-to-end user authentication and
governance lifecycles. Binding architectural rationale lives in
[ADR-0012](adr/0012-identity-authentication-and-access-control.md) and
[ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md); table DDL lives in
[Database Design.md](Database%20Design.md) §1 & §4; HTTP payloads and error codes live in
[API Documentation.md](API%20Documentation.md) §5; requirements live in
[SRS.md](SRS.md) `FR-08`, `FR-09`, and `NR-06`; low-level crypto, Redis Auth revocation, and graph
projection mechanics live in [TDD.md](TDD.md) §4.1 & §4.6; and configuration defaults live in
[.env.example](../.env.example).

---

## 1. Authentication architecture

AegisGraph supports **hybrid authentication** configured per tenant via
`tenant_settings.auth_mode`:

| `auth_mode` | Local email + password | Per-tenant OIDC SSO | Break-glass local `tenant_admin` | Intended use |
| :--- | :--- | :--- | :--- | :--- |
| `local_only` _(default)_ | Allowed | Disabled | N/A (all admins local) | Local dev, pilots, self-hosted deployments without an IdP |
| `hybrid` | Allowed | Allowed | Allowed via `POST /v1/auth/break-glass/login` | Enterprise migration or mixed contractor/employee tenants |
| `oidc_only` | Blocked (`403 AUTH_MODE_FORBIDDEN`) | Required | Allowed only via `POST /v1/auth/break-glass/login` when `is_break_glass = true` & unexpired (audited) | Regulated enterprise tenants enforcing IdP-managed MFA |

### Core security guarantees

- **Zero cross-tenant superadmin in `rag-api`:** Every user account belongs to exactly one
  tenant (`principals.tenant_id`). Platform operators provision tenants, bind per-tenant KMS
  keys, and bootstrap initial tenant administrators strictly out-of-band via the `aegis-admin`
  CLI ([OPERATIONS.md](OPERATIONS.md)).
- **Zero `BYPASSRLS` in `rag-api`:** Local login resolves `tenant_id` from `tenants.slug` before
  binding `SET LOCAL app.current_tenant_id`. Pre-auth opaque tokens (`refresh_token`,
  `invite_token`, `reset_token`) carry a non-secret routing prefix
  (`ag_rt_<tenant_id_hex>_<secret>`, `ag_inv_...`, `ag_rst_...`) so `rag-api` binds tenant RLS
  before hashing and querying PostgreSQL.
- **Exchange-only asymmetric API JWTs:** Every authenticated API route accepts _only_
  AegisGraph-minted asymmetric JWTs (`EdDSA`/`RS256`, 15 min TTL, rotated via `kid` and internal
  JWKS; [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)). External OIDC
  IdP tokens are validated and exchanged once at `GET /v1/auth/oidc/{tenant_slug}/callback`,
  eliminating `BYPASSRLS` lookup and external IdP custom-claim friction.
- **Immediate fail-closed revocation on dedicated Auth Redis (`REDIS_AUTH_URL`):** Active JWT
  revocations (`auth:revoked:jti:{jti}`, `auth:revoked:sid:{sid}`,
  `auth:revoked:principal:{tenant_id}:{principal_id}`, `auth:revoked:tenant:{tenant_id}`,
  `auth:revoked:global_before`), login lockout counters
  (`auth:login_fail:{tenant_id}:{hmac_email}`,
  `auth:login_fail:break_glass:{tenant_id}:{hmac_email}`), and OIDC PKCE state
  (`auth:oidc_state:{state}`) live on a dedicated persistent `noeviction` Redis instance separate
  from ephemeral caches ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)).
  Session (`sid`), principal, tenant, and global revocation entries carry a TTL
  `>= max(JWT_ACCESS_TTL_SECONDS, BREAK_GLASS_SESSION_TTL_SECONDS)` (`3600 s`) so revoked 1-hour
  break-glass JWTs can never resurrect after 15 minutes; `revoked_before` values store sub-second
  Unix timestamps (millisecond/float precision) compared against token `iat` to eliminate
  same-second revocation races. Logout, `logout-all`, password change/reset, role change,
  deactivation, and tenant suspension (`403 TENANT_SUSPENDED`) or erasure take effect immediately;
  if `REDIS_AUTH_URL` is unreachable, all authenticated requests and logout revocation writes fail
  closed with `503 DEGRADED_SERVICE`.
- **Strict `HttpOnly` cookie separation & CSRF defense:** Every `auth_sessions` row persists
  `client_mode ('cookie' | 'token')` at issuance. Browser clients (`client_mode = 'cookie'`)
  authenticate refresh and logout via `HttpOnly; Secure; SameSite=Lax` cookies (`Path=/v1/auth`)
  and **never receive `refresh_token` in JSON response bodies** (preserving XSS isolation).
  `AUTH_COOKIE_SAMESITE=lax` is mandated so the `HttpOnly` OIDC state cookie survives the
  cross-site IdP redirect back to `/v1/auth/oidc/{tenant_slug}/callback`. Non-browser CLI/service
  clients opt into JSON `refresh_token` delivery (`client_mode = 'token'`) explicitly via
  `X-Aegis-Client-Mode: token`; when `X-Aegis-Client-Mode: token` is sent on
  `POST /v1/auth/refresh`, **cookie fallback is strictly forbidden** (must present a JSON
  `refresh_token` belonging to a `client_mode = 'token'` session), preventing XSS from
  exfiltrating a browser cookie session into JSON. Cookie-authenticated `POST /v1/auth/refresh`,
  `/v1/auth/logout`, and `/v1/auth/logout-all` enforce fail-closed `Origin` validation against
  `CORS_ALLOWED_ORIGINS` (missing or mismatched `Origin` returns `403 ORIGIN_FORBIDDEN`).
- **Rotating refresh tokens with reuse detection:** Standard refresh tokens are single-use
  (`7 d` sliding, `30 d` absolute max), SHA-256 hashed in `auth_sessions`, and grouped by
  `family_id`. Browser SPAs serialize concurrent multi-tab refreshes via a single-flight client
  mutex (e.g., Web Locks API / `BroadcastChannel`); the server may additionally honor a bounded
  5-second single-flight grace note for an identical in-flight retry before treating a replay as
  theft. Replaying an already-rotated token immediately revokes the entire `family_id`, bumps
  `REDIS_AUTH_URL` `auth:revoked:principal:{tenant_id}:{principal_id}` (sub-second timestamp,
  `TTL >= 3600 s`), writes `auth.session.reuse_detected` to `security_audit_logs`, and returns
  `401 TOKEN_REVOKED`.
- **Dedicated, time-boxed break-glass login:** Break-glass `tenant_admin` accounts require
  `is_break_glass = true` and a non-null `break_glass_expires_at` set via `aegis-admin`,
  authenticate **exclusively** at `POST /v1/auth/break-glass/login` (valid under `oidc_only` and
  `hybrid`; standard `POST /v1/auth/login` unconditionally rejects `is_break_glass = true` with
  uniform `401 INVALID_CREDENTIALS`), and use an isolated lockout counter
  (`auth:login_fail:break_glass:{tenant_id}:{hmac_email}`) so attacker lockout attempts on
  `/v1/auth/login` cannot block break-glass recovery. Break-glass access JWT `exp` is clamped to
  `LEAST(now() + 1 h, break_glass_expires_at)` (non-renewable, no refresh token) and emits
  high-priority `auth.break_glass.used` alerts. Break-glass accounts are excluded from
  `LAST_ADMIN_PROTECTED`, cannot be demoted via `PATCH /v1/admin/users/{principal_id}`
  (`422 VALIDATION_ERROR`), and are silently suppressed on `POST /v1/auth/password/reset-request`
  (returning `202 Accepted` without minting a reset token).
- **Anti-enumeration, timing defense, pre-auth rate limits & Argon2id DoS protection:**
  `GET /v1/auth/discovery` returns a uniform generic `local_only` response for unknown or
  suspended tenant slugs. `POST /v1/auth/login` checks `tenants.status = 'active'` **before**
  evaluating `auth_mode`, executes a **dummy Argon2id verify** on unknown tenant slugs or unknown
  emails to equalize response timing, and returns identical `401 INVALID_CREDENTIALS` responses
  for unknown tenant slugs, unknown emails, wrong passwords, break-glass accounts, inactive users,
  suspended tenants, and locked accounts (5 consecutive failures → 15 min lockout; once
  `locked_until` expires, the next login attempt resets `failed_attempts = 0` before evaluation).
  `POST /v1/auth/password/reset-request` always returns `202 Accepted` (and suppresses break-glass
  accounts). Edge Ingress and `rag-api` enforce per-IP/CIDR pre-auth rate limits
  (`PREAUTH_IP_RPM_LIMIT`) and bounded Argon2id worker concurrency (`ARGON2_MAX_CONCURRENCY`) to
  prevent memory-exhaustion DoS and mitigate targeted lockout DoS.
- **MFA posture:** Built-in local TOTP MFA is deferred to post-v1 ([WBS.md](WBS.md) Deferred
  Backlog). Enterprise tenants requiring MFA in v1 configure `auth_mode = 'oidc_only'` and
  enforce MFA at their OIDC IdP.

---

## 2. User, registration, session & offboarding lifecycle

### 2.1 Tenant bootstrap & invite-only registration

Self-service tenant signup is out of scope for v1 ([ADR-0006](adr/0006-deployment-baseline.md)).
New accounts enter a tenant through one of three controlled paths:

1. **Initial Tenant Administrator bootstrap:** A platform operator runs `aegis-admin tenant create`
   (or `aegis-admin tenant bootstrap-admin`), which writes a `user_invitations` row with
   `is_bootstrap = true`, `invited_role = 'tenant_admin'`, and a 24-hour TTL. The operator
   delivers the single-use `ag_inv_*` token out-of-band; the administrator registers via
   `POST /v1/auth/register`. In `ENVIRONMENT=development` only, a local dev seed may create a
   demo administrator; `DEV_SEED_ADMIN_ENABLED=true` aborts startup in `staging` and `production`.
2. **Admin-invited registration (local / hybrid):** A `tenant_admin` calls
   `POST /v1/admin/invitations` with `(email, invited_role, initial_group_ids[])`, producing a
   single-use, SHA-256-hashed 72-hour `ag_inv_*` token (revocable via
   `DELETE /v1/admin/invitations/{invitation_id}`). The invitee submits
   `POST /v1/auth/register` with `(invite_token, display_name, password)` to atomically create
   the active `principals` row, `local_credentials` (Argon2id), initial `principal_memberships`,
   and `security_audit_logs` record.
3. **OIDC SSO with optional JIT provisioning (`hybrid` / `oidc_only`):**
   `PUT /v1/admin/auth-provider` rejects switching to `auth_mode = 'oidc_only'` unless an enabled
   OIDC provider configuration exists for the tenant (`422 VALIDATION_ERROR`) and SSRF-validates
   `issuer`, `jwks_url`, and the discovered `authorization_endpoint` / `token_endpoint` against
   RFC1918, loopback, link-local, and cloud IMDS addresses.
   `GET /v1/auth/oidc/{tenant_slug}/login` generates a cryptographic `state`, `nonce`, and PKCE
   `code_verifier`, stores them in `REDIS_AUTH_URL` (`auth:oidc_state:{state}`, 5 min TTL) bound
   to a short-lived `HttpOnly; Secure; SameSite=Lax` browser cookie (`AUTH_COOKIE_SAMESITE=lax`),
   and redirects to the SSRF-validated IdP `authorization_endpoint` (unknown, suspended, or
   non-OIDC slugs fail uniformly). On `GET /v1/auth/oidc/{tenant_slug}/callback`, `rag-api`
   verifies `state`, cookie binding, PKCE `code_verifier`, and ID-token `nonce` + signature
   against `tenant_auth_providers.jwks_url`:
   - **Deactivated accounts never auto-reactivate:** If a matched principal has `is_active = false`,
     OIDC login and JIT provisioning reject the login (`401 INVALID_CREDENTIALS`) without
     reactivating the user.
   - **Explicit linking for local admins:** When `jit_provisioning_enabled` is `true`,
     existing-account linking requires `email_verified == true` and **never silently auto-links**
     an external OIDC `sub` onto an existing local `tenant_admin` account; administrators link
     `external_idp_id` explicitly via `PATCH /v1/admin/users/{principal_id}` (or operator CLI).
   - **Deterministic role precedence & last-admin guard:** Multiple mapped IdP roles resolve
     deterministically by highest privilege precedence (`tenant_admin > analyst > viewer`),
     falling back safely to `viewer` when unmapped, while respecting `LAST_ADMIN_PROTECTED` so
     JIT sync cannot silently demote the sole remaining permanent active `tenant_admin`.
   - **Group synchronization:** Mapped `groups` synchronize into `principal_memberships` (emitting
     `ACL_CHANGED` in `transactional_outbox` if memberships changed).
   - **Session issuance:** `rag-api` mints an AegisGraph session (`auth_method = 'oidc'`,
     `client_mode = 'cookie'`), sets the `HttpOnly` refresh cookie, and issues a `302` redirect to
     an allowlisted `FRONTEND_APP_URL` path (validated against `OIDC_ALLOWED_REDIRECT_ORIGINS`).

### 2.2 Login, refresh, password reset & logout

- **Login (`POST /v1/auth/login` & `POST /v1/auth/break-glass/login`):** On `/v1/auth/login`,
  `rag-api` checks `tenants.status = 'active'` **before** evaluating `auth_mode` (preventing
  suspended tenants from returning `403 AUTH_MODE_FORBIDDEN`), rejects `is_break_glass = true`
  with uniform `401 INVALID_CREDENTIALS`, validates the Argon2id password hash under tenant RLS
  (executing a dummy Argon2id verify on unknown tenant/email), resets `failed_attempts` once
  `locked_until` has passed or upon success, inserts an `auth_sessions` row with a fresh
  `family_id` and persisted `client_mode ('cookie' | 'token')`, issues a 15-minute AegisGraph
  access JWT + rotating refresh token (`HttpOnly; Secure; SameSite=Lax` cookie for browsers with
  **no** `refresh_token` in JSON; JSON `refresh_token` only when `X-Aegis-Client-Mode: token` is
  sent), and writes `auth.login.succeeded` to `security_audit_logs`. On
  `/v1/auth/break-glass/login`, `rag-api` clamps JWT `exp` to
  `LEAST(now() + BREAK_GLASS_SESSION_TTL_SECONDS, break_glass_expires_at)` (non-renewable, no
  refresh token), uses `auth:login_fail:break_glass:{tenant_id}:{hmac_email}`, and logs
  `auth.break_glass.used`.
- **Forced password rotation (`must_rotate_password = true`):** While `must_rotate_password` is
  `true`, authenticated requests are restricted to an explicit 5-route allowlist —
  `POST /v1/auth/password/change`, `GET /v1/auth/me`, `POST /v1/auth/refresh`,
  `POST /v1/auth/logout`, and `POST /v1/auth/logout-all`. Every other authenticated route fails
  closed with `403 PASSWORD_ROTATION_REQUIRED`.
- **Refresh (`POST /v1/auth/refresh`):** Enforces `auth_sessions.client_mode`. When
  `X-Aegis-Client-Mode: token` is sent, cookie fallback is strictly forbidden (the refresh token
  must come from the JSON body and match a `client_mode = 'token'` session). In browser cookie
  mode, `rag-api` reads the `aegis_refresh` cookie, enforces fail-closed `Origin` validation,
  verifies `client_mode = 'cookie'`, rotates the cookie, and omits `refresh_token` from JSON.
- **Logout (`POST /v1/auth/logout`):** Supports both cookie mode (valid Bearer + cookie, or
  cookie + valid `Origin` even after access JWT expiry) and token mode
  (`X-Aegis-Client-Mode: token` with Bearer JWT and optional `{ "refresh_token" }` body). Commits
  `auth_sessions.revoked_at` in PostgreSQL first, then writes **both** `auth:revoked:jti:{jti}`
  (when Bearer JWT is present) and `auth:revoked:sid:{sid}` (`TTL >= 3600 s`) to `REDIS_AUTH_URL`
  so even cookie-only logout without a Bearer header immediately invalidates active JWTs for that
  `sid` (failing closed with `503 DEGRADED_SERVICE` if the Redis write fails), clears the refresh
  cookie in cookie mode, and logs `auth.logout`.
- **Logout all devices (`POST /v1/auth/logout-all`):** Requires authenticated caller (plus
  fail-closed `Origin` check when cookie-bearing). Revokes all active `auth_sessions` rows for the
  caller, sets `REDIS_AUTH_URL` `auth:revoked:principal:{tenant_id}:{principal_id}` to sub-second
  `now()` (`TTL >= 3600 s`), clears the refresh cookie, and logs `auth.logout_all`.
- **Password change & reset:** `POST /v1/auth/password/change` verifies the current password,
  updates `local_credentials.password_hash`, clears `must_rotate_password`, revokes all **other**
  active `auth_sessions` rows in PostgreSQL, and writes `auth:revoked:sid:{other_sid}`
  (`TTL >= 3600 s`) for every other active `sid` in `REDIS_AUTH_URL` — immediately revoking other
  devices' JWTs while preserving the caller's active session (`204 No Content`). Self-service
  (`POST /v1/auth/password/reset-request`) mints a single-use 1-hour `ag_rst_*` token and delivers
  it out-of-band via the pluggable transactional email adapter
  (`packages/core/notifications/email.py`), silently suppressing break-glass accounts and always
  returning `202 Accepted`. Admin-initiated reset
  (`POST /v1/admin/users/{principal_id}/reset-password`) returns the one-time token (or dispatches
  via email adapter if configured). Consuming `ag_rst_*` at
  `POST /v1/auth/password/reset-confirm` updates the password, clears `must_rotate_password`,
  resets `failed_attempts = 0` / `locked_until = NULL` and deletes
  `auth:login_fail:{tenant_id}:{hmac_email}`, revokes **all** sessions, and writes sub-second
  `auth:revoked:principal:{tenant_id}:{principal_id}` (`TTL >= 3600 s`).

### 2.3 Offboarding, deactivation & last-admin protection

When a `tenant_admin` deactivates a user via `PATCH /v1/admin/users/{principal_id}`
(`{ "is_active": false }`):

1. **Last-admin guard (break-glass excluded):** Active admin counts evaluate
   `tenant_role = 'tenant_admin' AND is_active = TRUE AND is_break_glass = FALSE`. If the target
   is the sole remaining permanent active `tenant_admin` in the tenant, both deactivation and role
   demotion fail closed with `409 LAST_ADMIN_PROTECTED`. Demoting an `is_break_glass = TRUE`
   account via `PATCH /v1/admin/users/{principal_id}` is unconditionally rejected
   (`422 VALIDATION_ERROR`).
2. **Immediate lockout:** All `auth_sessions` rows revoke immediately and `REDIS_AUTH_URL`
   `auth:revoked:principal:{tenant_id}:{principal_id}` bumps to sub-second `now()`
   (`TTL >= 3600 s`) so active access JWTs (including break-glass JWTs) fail on the next request
   with `401 TOKEN_REVOKED`.
3. **Owned documents preserved:** Documents where `owner_principal_id` is the deactivated user
   remain intact with their existing `accessibility` and `resource_acls` so active collaborators
   do not suffer silent outages and `tenant_admin` does not silently gain read access to private
   documents. The API response returns `owned_document_count` and `owned_private_document_count`
   so the administrator can explicitly reassign ownership via
   `PATCH /v1/documents/{document_id}/owner`.
4. **Audit & DSAR preservation:** Historical `qa_sessions`, `qa_turns`, `claim_citations`, and
   `security_audit_logs` remain intact under the two-clock retention policy
   ([DATA-PRIVACY.md](DATA-PRIVACY.md) §3).

---

## 3. Two-layer authorization model & endpoint RBAC matrix

AegisGraph separates **API capability authorization** from **document/section content access**:

- **Layer 1 — Canonical Tenant Roles (`principals.tenant_role`):** Every active user holds
  exactly one primary role governing which API actions they may perform:
  - `viewer` — read-only consumer of permitted documents and Q&A.
  - `analyst` — `viewer` capabilities plus uploading documents/batches and managing documents
    they own (or hold document `write`/`admin` permission on).
  - `tenant_admin` — `analyst` capabilities plus tenant-scoped identity, group, governance,
    metadata, ownership-transfer, audited ACL, HITL ER, OIDC, audit-log, and DSAR operations.
- **Layer 2 — Groups, Ownership & Resource ACLs:** Tenant-managed `group` principals
  (`principal_type = 'group'`) and individual `user` principals control which documents and
  sections a caller can read, modify, or share.

### Authoritative endpoint RBAC capability matrix

| Endpoint / action | `viewer` | `analyst` | `tenant_admin` | Additional resource / ownership rule |
| :--- | :--- | :--- | :--- | :--- |
| `GET /v1/auth/discovery`, `POST /v1/auth/login`, `break-glass/login`, `register`, `refresh`, `password/reset-*`, `/v1/auth/oidc/*` | Public | Public | Public | Subject to `auth_mode`, routing-prefixed RLS lookup, IP rate limits, and Argon2id concurrency cap |
| `POST /v1/auth/logout`, `logout-all`, `GET /v1/auth/me`, `POST /v1/auth/password/change` | Own | Own | Own | Authenticated caller's own session/account only (permitted while `must_rotate_password = true`; `logout` supports cookie + `Origin` or `X-Aegis-Client-Mode: token`) |
| `GET /v1/documents`, `GET /v1/documents/{document_id}`, `GET /v1/documents/{document_id}/sections` | Readable | Readable | Readable | Returns only documents where caller has effective `read` access (`404 DOCUMENT_NOT_FOUND` otherwise) |
| `GET /v1/documents/{document_id}/download`, `GET /v1/documents/{document_id}/assets/{asset_id}` | Readable | Readable | Readable | Requires effective `read` (`404 DOCUMENT_NOT_FOUND` otherwise); `/download` returns `403 SECTION_DENY_DOWNLOAD_BLOCKED` when caller has any active section deny on that doc; `/assets` enforces section read |
| `POST /v1/documents/presign` (new doc) & `POST /v1/batches` | Deny (`403`) | Allow | Allow | Caller becomes `created_by_principal_id` and initial `owner_principal_id`; default `accessibility = 'private'` (rejects `private` + `initial_grants` with `422`); `/batches` checks per-item write/owner authorization |
| `POST /v1/documents/presign` (`v2` revision) & `POST /v1/documents/{document_id}/reindex` | Deny (`403`) | Conditional | Allow | Requires **Document Owner**, document `write` or `admin` ACL, or `tenant_admin` (`404 DOCUMENT_NOT_FOUND` if caller lacks `read`); `v2` presign rejects `accessibility`/`initial_grants` changes unless Owner/`admin`/`tenant_admin`; `reindex` creates a new `document_versions` row (`reindex_of_version_id`) |
| `GET/PUT /v1/documents/{document_id}/acls`, `DELETE /v1/documents/{document_id}/acls/{acl_id}`, `PATCH /v1/documents/{document_id}/accessibility` | Deny (`403`) | Conditional | Allow | Requires **Document Owner**, document `admin` ACL, or `tenant_admin` (`404 DOCUMENT_NOT_FOUND` if caller lacks `read`); section ACLs strictly `effect = 'deny'` (`permission = 'read'`); path-to-resource validated; `restricted -> private` deletes `allow` ACLs and rejects new `allow` grants while `private` |
| `PATCH /v1/documents/{document_id}/owner` | Deny (`403`) | Conditional | Allow | Requires current **Document Owner** or `tenant_admin` on a non-`deleted` doc; target must be active `analyst` or `tenant_admin` without active `deny` ACL (`409 TARGET_DENIED`); prior owner loses implicit access immediately |
| `DELETE /v1/documents/{document_id}` & `POST /v1/documents/{document_id}/restore` | Deny (`403`) | Conditional | Allow | Requires **Document Owner**, document `admin` ACL, or `tenant_admin` (`404 DOCUMENT_NOT_FOUND` on unreadable docs; `restore` valid within 30-day soft-delete grace window) |
| `GET /v1/batches`, `GET /v1/batches/{batch_id}` | Deny (`403`) | Own | All tenant | `viewer` cannot create/manage batches; `analyst` views own batches; `tenant_admin` views all tenant batches |
| `POST/GET/DELETE /v1/chat/sessions*` & `POST /v1/chat/sessions/{session_id}/query` | Own | Own | Own | Session owner verified before checkpoint load; queries run strictly over caller-readable docs (no `tenant_admin` read bypass) |
| `GET /v1/evidence/{evidence_id}` | Readable | Readable | Readable | Requires effective `read` across **all** `source_document_ids` and `section_id` (`404 EVIDENCE_NOT_FOUND` otherwise) |
| `POST /v1/feedback` | Own turns | Own turns | Own turns | Caller must own the referenced `qa_session` |
| `GET/POST/DELETE /v1/admin/invitations*` | Deny (`403`) | Deny (`403`) | Allow | Tenant-scoped via RLS; rejects existing email (`409 CONFLICT`) and validates `initial_group_ids` |
| `GET/PATCH /v1/admin/users*`, `POST .../reset-password`, `POST .../revoke-sessions` | Deny (`403`) | Deny (`403`) | Allow | Supports role, `is_active`, `display_name`/`email` rectification, and `external_idp_id` linking; protects last permanent active `tenant_admin` (`409 LAST_ADMIN_PROTECTED`) and rejects break-glass demotion (`422`) |
| `GET/POST/PATCH/DELETE /v1/admin/groups*`, `PUT/DELETE .../members/{principal_id}` | Deny (`403`) | Deny (`403`) | Allow | Cycle-safe group graph (users or nested groups); deleting/deactivating a group referenced by active `deny` ACLs requires `?confirm_deny_removal=true`; emits `ACL_CHANGED` |
| `GET /v1/admin/documents` & `GET /v1/admin/acls` | Deny (`403`) | Deny (`403`) | Allow | **Metadata-only** inventory (title, owner, accessibility, status, ACL rows — zero C2 text/chunks) |
| `GET/PUT /v1/admin/auth-provider` | Deny (`403`) | Deny (`403`) | Allow | Client secrets write-only (KMS-encrypted); `oidc_only` requires enabled OIDC provider; `issuer`/`jwks_url`/discovered endpoints SSRF-validated |
| `GET /v1/admin/audit-logs` | Deny (`403`) | Deny (`403`) | Allow | Read-only tenant-RLS view of `security_audit_logs` |
| `GET /v1/admin/feedback`, `PATCH /v1/admin/feedback/{feedback_id}` | Deny (`403`) | Deny (`403`) | Allow | List and triage user feedback (`reviewed`, `promoted_to_eval`, `dismissed`) |
| `GET/POST/PATCH/DELETE /v1/admin/glossaries*` & `GET/POST /v1/admin/entities/*` | Deny (`403`) | Deny (`403`) | Allow | Tenant glossary CRUD and HITL entity-resolution review/merge |
| `GET/PATCH /v1/admin/settings` & `GET /v1/admin/usage` | Deny (`403`) | Deny (`403`) | Allow | Tenant settings (`locale`, `pii_vault_enabled`, rate limits) and FinOps token/cost/eval usage summary |
| `POST /v1/admin/dsar/export`, `POST /v1/admin/dsar/erase`, `GET /v1/admin/dsar/jobs/{job_id}` | Deny (`403`) | Deny (`403`) | Allow | Tenant-scoped GDPR export/erasure (`erase` accepts `scope: "document" \| "user"` only; tenant offboarding is `aegis-admin tenant erase`) |
| `GET /v1/healthz`, `GET /v1/readyz`, `GET /v1/metrics` | Infra | Infra | Infra | Unauthenticated liveness/readiness; `/v1/metrics` internal network only |

---

## 4. Document ownership & 3-tier accessibility rules

### 4.1 Ownership vs. creator

Every row in `documents` records two distinct principals ([Database Design.md](Database%20Design.md) §1):

- **`created_by_principal_id` (immutable):** The uploader who created the document. Preserved
  forever for provenance and audit lineage.
- **`owner_principal_id` (transferable):** The current **Document Owner**, initially equal to
  `created_by_principal_id`. Can be transferred via `PATCH /v1/documents/{document_id}/owner` by
  the current owner or a `tenant_admin`, subject to four invariants:
  1. **Non-`deleted` document:** Ownership transfer is rejected (`409 CONFLICT`) while
     `documents.status = 'deleted'` (restore the document first).
  2. **Eligible active target:** Target principal must be an active user in the same tenant with
     `tenant_role IN ('analyst', 'tenant_admin')` (`422 VALIDATION_ERROR` for `viewer`, inactive
     users, or group principals).
  3. **No active deny on target:** If the target principal matches any active `effect = 'deny'`
     `resource_acls` row on the document (directly or via recursive group membership), transfer
     fails closed with `409 TARGET_DENIED`.
  4. **Immediate revocation of prior owner's implicit access:** Upon transfer, the prior owner
     immediately loses implicit owner access (retaining access only if covered by
     `accessibility = 'tenant'` or an explicit `resource_acls` `allow` row), `ACL_CHANGED` is
     emitted, and `document.owner.transferred` is audited.

### 4.2 Accessibility modes & evaluation order

Effective read access on a document (or section) is evaluated **before retrieval** (Invariant I-3):

| `accessibility` | Baseline readers (before explicit deny) | Neo4j `allowed_principals` projection | Typical use |
| :--- | :--- | :--- | :--- |
| `private` _(default)_ | **Document Owner** only | `[owner_principal_id]` | Personal drafts, confidential analysis before review |
| `restricted` | **Document Owner** + principals with an active `effect = 'allow'` grant in `resource_acls` | `[owner_principal_id, ...allow_principals]` | Departmental folders (`finance`, `legal`, named reviewers) |
| `tenant` | All active users in the tenant + **Document Owner** | `['tenant:<tenant_id>:all_users', owner_principal_id, ...allow_principals]` | Company-wide policies, shared glossaries, public internal briefs |

**Accessibility transitions & existence-oracle prevention:**

- **`restricted` / `tenant` → `private` cleanup:** Transitioning a document to
  `accessibility = 'private'` via `PATCH /v1/documents/{document_id}/accessibility` **immediately
  deletes** all existing `effect = 'allow'` `resource_acls` rows on that document within the same
  ACID transaction and emits `ACL_CHANGED`. While `accessibility = 'private'`,
  `PUT /v1/documents/{document_id}/acls` rejects any `effect = 'allow'` grant with
  `422 VALIDATION_ERROR` (and `POST /v1/documents/presign` rejects `accessibility = 'private'`
  with non-empty `initial_grants` with `422 VALIDATION_ERROR`).
- **No `403 OWNERSHIP_REQUIRED` existence oracle:** Whenever a caller lacks effective `read`
  access on `{document_id}` (unknown ID, cross-tenant ID, `private`/`restricted` document without
  a grant, or explicit `read` deny), every document-scoped endpoint returns
  `404 DOCUMENT_NOT_FOUND`. `403 OWNERSHIP_REQUIRED` is returned _only_ when the caller holds
  effective `read` on the document but lacks Owner, `write`, `admin`, or `tenant_admin` authority
  for the requested mutation.

**Evaluation precedence (unconditional across PostgreSQL, Neo4j, and DuckDB):**

1. **Tenant boundary (RLS / tenant key):** Cross-tenant access is structurally impossible (I-2).
2. **Document status:** Soft-deleted (`status = 'deleted'`) documents return zero access immediately.
3. **Explicit-deny wins unconditionally:** Any active (`expires_at IS NULL OR expires_at > now()`)
   `resource_acls` row with `effect = 'deny'` matching any principal in the caller's
   `effective_principal_ids` (user or cycle-safe active recursive groups) blocks access—even in
   `tenant` mode and even on owned documents.
   - **Real principal targets & group-deletion guard:** `resource_acls` `deny` rows always target
     real `principals` UUIDs (`user` or `group`), never the synthetic Neo4j projection token
     `tenant:<tenant_id>:all_users`. Deleting or deactivating a `group` referenced by any active
     `effect = 'deny'` row fails closed with `409 CONFLICT` unless the administrator passes
     `?confirm_deny_removal=true`, preventing silent removal of explicit denies.
   - **Permission-scoped deny projection:** Neo4j `denied_principals` projects `permission = 'read'`
     denies only (so a `write`-only deny blocks mutations without stripping `read`). A `read` deny
     implies denying `write` and `admin` as well (a principal explicitly denied read access cannot
     modify or administer the document).
   - **Hierarchical section-level deny (`effect = 'deny'` only):** Section-level ACLs are strictly
     constrained to `effect = 'deny'` and `permission = 'read'` (`CHECK (section_id IS NULL OR
     (permission = 'read' AND effect = 'deny'))`). A section-level `deny` hides that section _and
     all `ltree` descendant sections_ (chunks, passages, and extracted tables; tables with
     `section_id IS NULL` fail closed whenever any section-level deny exists on the document)
     while leaving permitted sibling sections readable.
     - **Path-to-resource validation:** `PUT /v1/documents/{document_id}/acls` and
       `DELETE /v1/documents/{document_id}/acls/{acl_id}` validate that every `section_id` or
       `acl_id` belongs to `{document_id}` in the current tenant (`404 RESOURCE_NOT_FOUND`
       otherwise).
     - **`v2` auto-carry & fail-closed review gate:** On `v2` revision ingestion, active `v1`
       section denies automatically carry forward to `v2` sections matching the exact `ltree`
       `section_path`. If any active `v1` section deny has no matching `section_path` in `v2`,
       promotion fails closed into `pending_acl_review` (surfacing
       `409 SECTION_DENY_REVIEW_REQUIRED`) until an Owner, document `admin`, or `tenant_admin`
       reviews and confirms updated section denies on `v2` while `v1` remains active and
       citation-locked.
     - **Raw file download block:** When a caller matches any active section-level `deny` on a
       document, `GET /v1/documents/{document_id}/download` fails closed with
       `403 SECTION_DENY_DOWNLOAD_BLOCKED` so redacted sections cannot be exfiltrated via the raw
       file; the caller views authorized passages and cropped assets via
       `GET /v1/evidence/{evidence_id}` and `GET /v1/documents/{document_id}/assets/{asset_id}`.
   - **Expiring ACLs (`expires_at`):** A scheduled worker sweeper selects rows with
     `expires_at <= now() AND expiry_processed_at IS NULL`, stamps `expiry_processed_at = now()`,
     and emits `ACL_CHANGED` once in `transactional_outbox` so Neo4j projections and
     `corpus_epoch` converge automatically without manual writes or repeated cache flushes.
4. **Baseline allow:** Caller must match the `accessibility` baseline above (owner, explicit
   active `allow`, or `tenant` mode).
5. **No silent `tenant_admin` read bypass:** Holding `tenant_role = 'tenant_admin'` grants
   governance capabilities (metadata inventory, ownership transfer, ACL administration, delete,
   DSAR) but **never** grants implicit read/query/evidence access to a `private` or `restricted`
   document. To inspect content during an investigation, a `tenant_admin` must either add an
   explicit `resource_acls` `allow` grant or change `accessibility`—both of which write an
   immutable `security_audit_logs` record, emit `ACL_CHANGED` (bumping `corpus_epoch`), and—when
   executed by an admin on another user's `private` document—emit a high-priority security alert
   metric and notify the Document Owner via the transactional email adapter.

### 4.3 Document & section ACL permissions

| `resource_acls.permission` | Scope | Allowed `effect` | Capabilities governed |
| :--- | :--- | :--- | :--- |
| `read` | `document_id` | `allow` \| `deny` | List in `GET /v1/documents`, download raw file, retrieve chunks/graph/tables in Q&A, view `GET /v1/evidence/{id}` |
| `read` | `section_id` | `deny` only | Hide section and all `ltree` descendants from retrieval/evidence and block raw `/download` (`403 SECTION_DENY_DOWNLOAD_BLOCKED`) |
| `write` | `document_id` only | `allow` \| `deny` | Everything in `read` + upload new revisions (`v2`) + trigger `reindex` |
| `admin` | `document_id` only | `allow` \| `deny` | Everything in `write` + manage `accessibility` and `resource_acls` + soft-delete/restore (ownership transfer remains Owner or `tenant_admin` only) |

---

## 5. Audit & cache-invalidation contract

Every authenticated authentication or governance mutation writes a **fail-closed** row to
`security_audit_logs` ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)) in
the same ACID transaction as the state change. Application Logs emit C1-only static dotted events
with zero credentials, tokens, email addresses, `user_principal_id`, or client IPs.

| Operation | `security_audit_logs.action` | C1 Application Log event | Side effects |
| :--- | :--- | :--- | :--- |
| Local / OIDC login success | `auth.login.succeeded` | `auth.login.succeeded` (`INFO`) | Creates `auth_sessions` row (`client_mode`) |
| Login failure (pre-auth `401`) | _(none — pre-auth)_ | `auth.login.rejected` (`WARNING`) | Increments `auth_failures_total` & lockout counter |
| Break-glass admin login (`oidc_only` & `hybrid`) | `auth.break_glass.used` | `auth.break_glass.used` (`WARNING`) | High-priority alert metric + audit record; clamped `exp <= LEAST(now() + 1 h, break_glass_expires_at)` |
| Invite registration completed | `auth.register.completed` | `auth.register.completed` (`INFO`) | Marks invitation accepted; adds initial group memberships |
| Refresh token reuse detected | `auth.session.reuse_detected` | `auth.session.reuse_detected` (`WARNING`) | Revokes entire `family_id` + bumps `auth:revoked:principal` (`TTL >= 3600 s`) |
| Logout / Logout-all | `auth.logout` / `auth.logout_all` | `auth.logout.succeeded` (`INFO`) | Revokes session(s) + writes `auth:revoked:jti` & `auth:revoked:sid` (or `auth:revoked:principal`, `TTL >= 3600 s`) |
| Password changed / reset | `auth.password.changed` / `auth.password.reset` | `auth.password.updated` (`INFO`) | `change`: revokes other sessions + writes `auth:revoked:sid` for each; `reset`: revokes all + bumps `auth:revoked:principal` (`TTL >= 3600 s`) + clears lockout |
| Invitation created / revoked | `admin.invitation.created` / `revoked` | `admin.invitation.changed` (`INFO`) | — |
| User role changed | `admin.user.role_changed` | `admin.user.updated` (`INFO`) | Bumps `auth:revoked:principal` (`TTL >= 3600 s`); does **not** emit `ACL_CHANGED` (`tenant_role` grants zero doc read bypass) |
| User deactivated / reactivated | `admin.user.deactivated` / `reactivated` | `admin.user.updated` (`INFO`) | Revokes all sessions + bumps `auth:revoked:principal` (`TTL >= 3600 s`) |
| Group created / deleted / membership edited | `admin.group.changed` / `admin.group.member_changed` | `admin.group.updated` (`INFO`) | Emits `ACL_CHANGED` → Neo4j projection + `corpus_epoch` bump |
| OIDC / `auth_mode` updated | `admin.auth_provider.updated` | `admin.auth_provider.updated` (`INFO`) | Invalidates cached OIDC discovery metadata |
| Tenant settings / glossary updated | `admin.settings.updated` / `admin.glossary.changed` | `admin.settings.updated` (`INFO`) | Updates `tenant_settings` (`locale`, limits) or `tenant_glossaries` |
| Document accessibility changed | `document.accessibility.changed` | `document.acl.updated` (`INFO`) | Deletes `allow` ACLs on `-> private` + emits `ACL_CHANGED` → Neo4j projection + `corpus_epoch` bump |
| Document owner transferred | `document.owner.transferred` | `document.owner.updated` (`INFO`) | Drops prior owner's implicit access + emits `ACL_CHANGED` → Neo4j projection + `corpus_epoch` bump |
| Document / section ACL upserted / revoked | `document.acl.upserted` / `revoked` | `document.acl.updated` (`INFO`) | Emits `ACL_CHANGED` → Neo4j projection + `corpus_epoch` bump |
| Document soft-deleted / restored | `document.deleted` / `document.restored` | `document.lifecycle.updated` (`INFO`) | Emits `DOC_DELETED` or `DOC_INDEXED` + `ACL_CHANGED` → Neo4j projection + `corpus_epoch` bump |
