# Authentication, Authorization & Document Access Control

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Platform Engineering & Security · **Last reviewed:** 2026-12-27 · **Index:** [docs/README.md](README.md)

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
  revocations (`auth:revoked:jti:{jti}`, `auth:revoked:principal:{tenant_id}:{principal_id}`)
  and login lockouts live on a dedicated persistent `noeviction` Redis instance separate from
  ephemeral LRU caches ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)).
  Logout, `logout-all`, password reset, role change, and deactivation take effect immediately; if
  `REDIS_AUTH_URL` is unreachable, all authenticated requests fail closed with
  `503 DEGRADED_SERVICE`.
- **Strict `HttpOnly` cookie separation & CSRF defense:** Browser clients authenticate refresh
  and logout via `HttpOnly; Secure; SameSite=Lax` cookies (`Path=/v1/auth`) and **never receive
  `refresh_token` in JSON response bodies** (preserving XSS isolation). Non-browser CLI/service
  clients opt into JSON `refresh_token` delivery explicitly via `X-Aegis-Client-Mode: token`.
  Cookie-authenticated `POST /v1/auth/refresh`, `/v1/auth/logout`, and `/v1/auth/logout-all`
  enforce fail-closed `Origin` validation against `CORS_ALLOWED_ORIGINS` (missing or mismatched
  `Origin` returns `403 ORIGIN_FORBIDDEN`).
- **Rotating refresh tokens with reuse detection:** Standard refresh tokens are single-use
  (`7 d` sliding, `30 d` absolute max), SHA-256 hashed in `auth_sessions`, and grouped by
  `family_id`. Replaying an already-rotated token immediately revokes the entire `family_id`,
  bumps `REDIS_AUTH_URL` `revoked_before`, writes `auth.session.reuse_detected` to
  `security_audit_logs`, and returns `401 TOKEN_REVOKED`.
- **Dedicated, time-boxed break-glass login:** Break-glass `tenant_admin` accounts require
  `is_break_glass = true` and a non-null `break_glass_expires_at` set via `aegis-admin`,
  authenticate exclusively at `POST /v1/auth/break-glass/login` (returning uniform
  `401 INVALID_CREDENTIALS` on all failures to eliminate `oidc_only` email enumeration), and
  receive non-renewable 1-hour sessions (`BREAK_GLASS_SESSION_TTL_SECONDS=3600`, no refresh
  token) emitting high-priority `auth.break_glass.used` alerts.
- **Anti-enumeration, pre-auth rate limits & Argon2id DoS protection:** `GET /v1/auth/discovery`
  returns a uniform generic `local_only` response for unknown tenant slugs; `POST /v1/auth/login`
  returns identical `401 INVALID_CREDENTIALS` responses for unknown tenant slugs, unknown emails,
  wrong passwords, inactive users, suspended tenants, and locked accounts (5 consecutive failures
  → 15 min lockout); `POST /v1/auth/password/reset-request` always returns `202 Accepted`. Edge
  Ingress and `rag-api` enforce per-IP/CIDR pre-auth rate limits (`PREAUTH_IP_RPM_LIMIT`) and
  bounded Argon2id worker concurrency (`ARGON2_MAX_CONCURRENCY`) to prevent memory-exhaustion DoS
  and mitigate targeted lockout DoS.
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
   `GET /v1/auth/oidc/{tenant_slug}/login` generates a cryptographic `state`, `nonce`, and PKCE
   `code_verifier`, stores them in `REDIS_AUTH_URL` (`auth:oidc_state:{state}`, 5 min TTL) bound
   to a short-lived `HttpOnly` browser cookie, and redirects to the SSRF-validated IdP authorize
   endpoint (unknown or non-OIDC slugs fail uniformly). On
   `GET /v1/auth/oidc/{tenant_slug}/callback`, `rag-api` verifies `state`, cookie binding, PKCE
   `code_verifier`, and ID-token `nonce` + signature against `tenant_auth_providers.jwks_url`.
   When `jit_provisioning_enabled` is `true`:
   - Existing-account linking requires `email_verified == true` and **never silently auto-links**
     an external OIDC `sub` onto an existing local `tenant_admin` account (must be linked
     explicitly by an operator or existing admin).
   - Multiple mapped IdP roles resolve deterministically by highest privilege precedence
     (`tenant_admin > analyst > viewer`), falling back safely to `viewer` when unmapped.
   - Mapped `groups` synchronize into `principal_memberships` (emitting `ACL_CHANGED` in
     `transactional_outbox` if memberships changed).
   - `rag-api` mints an AegisGraph session (`auth_method = 'oidc'`), sets the `HttpOnly` refresh
     cookie, and issues a `302` redirect to an allowlisted `FRONTEND_APP_URL` path (validated
     against `OIDC_ALLOWED_REDIRECT_ORIGINS`).

### 2.2 Login, refresh, password reset & logout

- **Login (`POST /v1/auth/login` & `POST /v1/auth/break-glass/login`):** Verifies `tenants.status = 'active'` and `auth_mode`, validates Argon2id password hash under tenant RLS, enforces `must_rotate_password = TRUE` (returning `403 PASSWORD_ROTATION_REQUIRED` on non-password-change routes until rotated), resets `failed_attempts`, inserts an `auth_sessions` row with a fresh `family_id`, issues a 15-minute AegisGraph access JWT + rotating refresh token (`HttpOnly; Secure; SameSite=Lax` cookie for browsers with **no** `refresh_token` in JSON; JSON `refresh_token` only when `X-Aegis-Client-Mode: token` is sent), and writes `auth.login.succeeded` (or `auth.break_glass.used` for non-renewable 1 h break-glass sessions) to `security_audit_logs`.
- **Logout (`POST /v1/auth/logout`):** Accepts either valid `Authorization: Bearer` + cookie or cookie + valid `Origin` (so logout still succeeds if the 15 min access JWT already expired). Commits `auth_sessions.revoked_at` in PostgreSQL first, then writes the access JWT `jti` (if present) to `REDIS_AUTH_URL` for its remaining TTL, clears the refresh cookie, and logs `auth.logout`.
- **Logout all devices (`POST /v1/auth/logout-all`):** Requires authenticated caller (plus fail-closed `Origin` check when cookie-bearing). Revokes all active `auth_sessions` rows for the caller, sets `REDIS_AUTH_URL` `auth:revoked:principal:{tenant_id}:{principal_id}` to `now()`, clears the refresh cookie, and logs `auth.logout_all`.
- **Password change & reset:** `POST /v1/auth/password/change` verifies the current password, updates `local_credentials.password_hash`, clears `must_rotate_password`, and revokes all other sessions. Self-service (`POST /v1/auth/password/reset-request`) mints a single-use 1-hour `ag_rst_*` token and delivers it out-of-band via the pluggable transactional email adapter (`packages/core/notifications/email.py`, returning `202 Accepted` unconditionally). Admin-initiated reset (`POST /v1/admin/users/{principal_id}/reset-password`) returns the one-time token (or dispatches via email adapter if configured). Consuming `ag_rst_*` at `POST /v1/auth/password/reset-confirm` updates the password, clears `must_rotate_password`, and revokes **all** sessions + bumps `REDIS_AUTH_URL` `revoked_before`.

### 2.3 Offboarding, deactivation & last-admin protection

When a `tenant_admin` deactivates a user via `PATCH /v1/admin/users/{principal_id}`
(`{ "is_active": false }`):

1. **Last-admin guard:** If the target is the sole remaining active `tenant_admin` in the tenant,
   both deactivation and role demotion fail closed with `409 LAST_ADMIN_PROTECTED`.
2. **Immediate lockout:** All `auth_sessions` rows revoke immediately and Redis `revoked_before`
   bumps so active access JWTs fail on the next request with `401 TOKEN_REVOKED`.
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
| `POST /v1/auth/logout`, `logout-all`, `GET /v1/auth/me`, `POST /v1/auth/password/change` | Own | Own | Own | Authenticated caller's own session/account only (`logout` also accepts valid cookie + `Origin` when JWT expired) |
| `GET /v1/documents`, `GET /v1/documents/{document_id}` | Readable | Readable | Readable | Returns only documents where caller has effective `read` access (`404 DOCUMENT_NOT_FOUND` otherwise) |
| `POST /v1/documents/presign` (new doc) & `POST /v1/batches` | Deny (`403`) | Allow | Allow | Caller becomes `created_by_principal_id` and initial `owner_principal_id`; default `accessibility = 'private'` |
| `POST /v1/documents/presign` (`v2` revision) & `POST /v1/documents/{document_id}/reindex` | Deny (`403`) | Conditional | Allow | Requires **Document Owner**, document `write` or `admin` ACL, or `tenant_admin`; `v2` presign rejects `accessibility`/`initial_grants` changes unless caller has `admin`/owner/`tenant_admin` |
| `GET/PUT /v1/documents/{document_id}/acls`, `DELETE /v1/documents/{document_id}/acls/{acl_id}`, `PATCH /v1/documents/{document_id}/accessibility` | Deny (`403`) | Conditional | Allow | Requires **Document Owner**, document `admin` ACL, or `tenant_admin` (audited + emits `ACL_CHANGED`) |
| `PATCH /v1/documents/{document_id}/owner` | Deny (`403`) | Conditional | Allow | Requires current **Document Owner** or `tenant_admin`; target must be an active tenant user (audited + owner notified on admin override) |
| `DELETE /v1/documents/{document_id}` (soft-delete) | Deny (`403`) | Conditional | Allow | Requires **Document Owner**, document `admin` ACL, or `tenant_admin` |
| `GET /v1/batches`, `GET /v1/batches/{batch_id}` | Deny (`403`) | Own | All tenant | `viewer` cannot create/manage batches; `analyst` views own batches; `tenant_admin` views all tenant batches |
| `POST/GET/DELETE /v1/chat/sessions*` & `POST /v1/chat/sessions/{session_id}/query` | Own | Own | Own | Session owner verified before checkpoint load; queries run strictly over caller-readable docs (no `tenant_admin` read bypass) |
| `GET /v1/evidence/{evidence_id}` | Readable | Readable | Readable | Requires effective `read` access on the underlying document/section (`404 EVIDENCE_NOT_FOUND` otherwise) |
| `POST /v1/feedback` | Own turns | Own turns | Own turns | Caller must own the referenced `qa_session` |
| `GET/POST/DELETE /v1/admin/invitations*` | Deny (`403`) | Deny (`403`) | Allow | Tenant-scoped via RLS |
| `GET/PATCH /v1/admin/users*`, `POST .../reset-password`, `POST .../revoke-sessions` | Deny (`403`) | Deny (`403`) | Allow | Last active `tenant_admin` protected (`409 LAST_ADMIN_PROTECTED`) |
| `GET/POST/PATCH/DELETE /v1/admin/groups*`, `PUT/DELETE .../members/{principal_id}` | Deny (`403`) | Deny (`403`) | Allow | Cycle-safe group graph; group toggle/deletion and membership edits emit `ACL_CHANGED` |
| `GET /v1/admin/documents` & `GET /v1/admin/acls` | Deny (`403`) | Deny (`403`) | Allow | **Metadata-only** inventory (title, owner, accessibility, status, ACL rows — zero C2 text/chunks) |
| `GET/PUT /v1/admin/auth-provider` | Deny (`403`) | Deny (`403`) | Allow | Client secrets write-only (KMS-encrypted); `issuer`/`jwks_url` SSRF-validated against RFC1918/IMDS |
| `GET /v1/admin/audit-logs` | Deny (`403`) | Deny (`403`) | Allow | Read-only tenant-RLS view of `security_audit_logs` |
| `PATCH /v1/admin/feedback/{feedback_id}` | Deny (`403`) | Deny (`403`) | Allow | Triage user feedback (`reviewed`, `promoted_to_eval`, `dismissed`) |
| `GET/POST /v1/admin/entities/*` & `POST /v1/admin/dsar/*` | Deny (`403`) | Deny (`403`) | Allow | Tenant-scoped governance and GDPR operations |
| `GET /v1/healthz`, `GET /v1/readyz`, `GET /v1/metrics` | Infra | Infra | Infra | Unauthenticated liveness/readiness; `/v1/metrics` internal network only |

---

## 4. Document ownership & 3-tier accessibility rules

### 4.1 Ownership vs. creator

Every row in `documents` records two distinct principals ([Database Design.md](Database%20Design.md) §1):

- **`created_by_principal_id` (immutable):** The uploader who created the document. Preserved
  forever for provenance and audit lineage.
- **`owner_principal_id` (transferable):** The current **Document Owner**, initially equal to
  `created_by_principal_id`. Can be transferred to any active user in the same tenant by the
  current owner or a `tenant_admin`.

### 4.2 Accessibility modes & evaluation order

Effective read access on a document (or section) is evaluated **before retrieval** (Invariant I-3):

| `accessibility` | Baseline readers (before explicit deny) | Neo4j `allowed_principals` projection | Typical use |
| :--- | :--- | :--- | :--- |
| `private` _(default)_ | **Document Owner** only | `[owner_principal_id]` | Personal drafts, confidential analysis before review |
| `restricted` | **Document Owner** + principals with an active `effect = 'allow'` grant in `resource_acls` | `[owner_principal_id, ...allow_principals]` | Departmental folders (`finance`, `legal`, named reviewers) |
| `tenant` | All active users in the tenant + **Document Owner** | `['tenant:<tenant_id>:all_users', owner_principal_id, ...allow_principals]` | Company-wide policies, shared glossaries, public internal briefs |

**Evaluation precedence (unconditional across PostgreSQL, Neo4j, and DuckDB):**

1. **Tenant boundary (RLS / tenant key):** Cross-tenant access is structurally impossible (I-2).
2. **Document status:** Soft-deleted (`status = 'deleted'`) documents return zero access immediately.
3. **Explicit-deny wins unconditionally:** Any active (`expires_at IS NULL OR expires_at > now()`)
   `resource_acls` row with `effect = 'deny'` matching any principal in the caller's
   `effective_principal_ids` (user, cycle-safe active recursive groups, or
   `tenant:<tenant_id>:all_users`) blocks access—even in `tenant` mode and even on owned documents.
   - **Permission-scoped deny projection:** Neo4j `denied_principals` projects `permission = 'read'`
     denies only (so a `write`-only deny blocks mutations without stripping `read`). A `read` deny
     implies denying `write` and `admin` as well (a principal explicitly denied read access cannot
     modify or administer the document).
   - **Hierarchical section-level deny:** A section-level `deny` hides that section _and all
     `ltree` descendant sections_ (chunks, passages, and extracted tables; tables with
     `section_id IS NULL` fail closed whenever any section-level deny exists on the document)
     while leaving permitted sibling sections readable.
   - **Expiring ACLs (`expires_at`):** A scheduled worker sweeper detects newly expired
     `resource_acls` rows and emits `ACL_CHANGED` in `transactional_outbox` so Neo4j projections
     and `corpus_epoch` converge automatically without manual writes.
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

| `resource_acls.permission` | Scope | Capabilities granted (when `effect = 'allow'` and not denied) |
| :--- | :--- | :--- |
| `read` | `document_id` or `section_id` | List in `GET /v1/documents`, retrieve chunks/graph/tables in Q&A, view `GET /v1/evidence/{id}` |
| `write` | `document_id` only | Everything in `read` + upload new revisions (`v2`) + trigger `reindex` |
| `admin` | `document_id` only | Everything in `write` + manage `accessibility` and `resource_acls` + soft-delete (ownership transfer remains Owner or `tenant_admin` only) |

---

## 5. Audit & cache-invalidation contract

Every authenticated authentication or governance mutation writes a **fail-closed** row to
`security_audit_logs` ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)) in
the same ACID transaction as the state change. Application Logs emit C1-only static dotted events
with zero credentials, tokens, email addresses, `user_principal_id`, or client IPs.

| Operation | `security_audit_logs.action` | C1 Application Log event | Side effects |
| :--- | :--- | :--- | :--- |
| Local / OIDC login success | `auth.login.succeeded` | `auth.login.succeeded` (`INFO`) | Creates `auth_sessions` row |
| Login failure (pre-auth `401`) | _(none — pre-auth)_ | `auth.login.rejected` (`WARNING`) | Increments `auth_failures_total` & lockout counter |
| Break-glass admin login (`oidc_only`) | `auth.break_glass.used` | `auth.break_glass.used` (`WARNING`) | High-priority alert metric + audit record |
| Invite registration completed | `auth.register.completed` | `auth.register.completed` (`INFO`) | Marks invitation accepted; adds initial group memberships |
| Refresh token reuse detected | `auth.session.reuse_detected` | `auth.session.reuse_detected` (`WARNING`) | Revokes entire `family_id` + bumps Redis `revoked_before` |
| Logout / Logout-all | `auth.logout` / `auth.logout_all` | `auth.logout.succeeded` (`INFO`) | Revokes session(s) + writes Redis `jti` or `revoked_before` |
| Password changed / reset | `auth.password.changed` / `auth.password.reset` | `auth.password.updated` (`INFO`) | Revokes sessions + bumps Redis `revoked_before` |
| Invitation created / revoked | `admin.invitation.created` / `revoked` | `admin.invitation.changed` (`INFO`) | — |
| User role changed | `admin.user.role_changed` | `admin.user.updated` (`INFO`) | Bumps Redis `revoked_before` + emits `ACL_CHANGED` |
| User deactivated / reactivated | `admin.user.deactivated` / `reactivated` | `admin.user.updated` (`INFO`) | Revokes all sessions + bumps Redis `revoked_before` |
| Group created / deleted / membership edited | `admin.group.changed` / `admin.group.member_changed` | `admin.group.updated` (`INFO`) | Emits `ACL_CHANGED` → Neo4j projection + `corpus_epoch` bump |
| OIDC / `auth_mode` updated | `admin.auth_provider.updated` | `admin.auth_provider.updated` (`INFO`) | Invalidates cached OIDC discovery metadata |
| Document accessibility changed | `document.accessibility.changed` | `document.acl.updated` (`INFO`) | Emits `ACL_CHANGED` → Neo4j projection + `corpus_epoch` bump |
| Document owner transferred | `document.owner.transferred` | `document.owner.updated` (`INFO`) | Emits `ACL_CHANGED` → Neo4j projection + `corpus_epoch` bump |
| Document / section ACL upserted / revoked | `document.acl.upserted` / `revoked` | `document.acl.updated` (`INFO`) | Emits `ACL_CHANGED` → Neo4j projection + `corpus_epoch` bump |
