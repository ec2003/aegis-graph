> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-API-005 (5 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-28 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

# API Documentation

The HTTP and SSE contract. This document is the **owner** of every endpoint path, request and
response payload, SSE event name, and error code in the suite. A machine-readable `openapi.yaml`
is a tracked gap ([README.md](README.md) §6).

## 5.1 Conventions and authentication

* **Base URL:** `https://api.aegisgraph.internal` — the version segment is part of every path
  (`/v1/...`). Do **not** write the version twice; the v1.0 baseline listed a base URL ending in
  `/v1` _and_ paths beginning `/v1`, which composed to `/v1/v1`.
* **Required headers:**

  | Header | When | Semantics |
  | :--- | :--- | :--- |
  | `Authorization: Bearer {jwt}` | every authenticated request | Always an AegisGraph-minted asymmetric JWT (`EdDSA`/`RS256`, rotated via `kid`); claims `sub`, `tenant_id`, `role`, `jti`, `sid`, `auth_method`; checked fail-closed against `REDIS_AUTH_URL` (`jti`, `sid`, `principal`, `tenant`, `global_before`; TTL `>= 3600 s`) and active tenant/principal state ([ADR-0012](adr/0012-identity-authentication-and-access-control.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)). OIDC IdP tokens are exchanged once at `/v1/auth/oidc/{tenant_slug}/callback`. |
  | `Origin` | cookie-authenticated `/v1/auth/refresh`, `/v1/auth/logout`, `/v1/auth/logout-all` | Fail-closed CSRF defense: must be present and match `CORS_ALLOWED_ORIGINS` (`403 ORIGIN_FORBIDDEN` if missing or mismatched) |
  | `X-Aegis-Client-Mode: token` | optional on `/v1/auth/login`, `/v1/auth/refresh`, `/v1/auth/logout` | Opts non-browser API/CLI clients into `auth_sessions.client_mode = 'token'` with JSON `refresh_token` body delivery (omits `Set-Cookie`). Cookie fallback is **strictly forbidden** when this header is sent. Default browser mode (`client_mode = 'cookie'`) sets `HttpOnly; Secure; SameSite=Lax` cookie and **omits** `refresh_token` from JSON |
  | `Idempotency-Key: {uuid}` | `POST /v1/batches`, `POST /v1/documents/presign` | Retained 24 h (in `batches.idempotency_expires_at` / unique `idx_batches_idempotency` + `request_sha256` in Postgres and Redis `idemp:{tenant_id}:{key}`); replay returns original result with `Idempotent-Replayed: true`; different body returns `409 IDEMPOTENCY_CONFLICT` |
  | `Last-Event-ID` | SSE reconnect | Format `{turn_id}:{seq}`; replay-only short-circuit on `POST /v1/chat/sessions/{session_id}/query` (request body ignored, no new turn created); resumes buffered frames after `seq` or returns `SSE_STREAM_EXPIRED` |
  | `Accept: text/event-stream` | query endpoint | Selects streaming mode (non-SSE `Accept` returns `406`) |

* **Security invariant:** `tenant_id`, `user_principal_id`, canonical `role`, and `effective_principal_ids` are resolved strictly from verified, unrevoked JWT claims and PostgreSQL `principal_memberships` into a frozen server-side `SecurityContext`. They are never read from a request body, header, or query parameter. (I-1 in [SECURITY.md](../SECURITY.md).)
* **Pre-auth opaque token format:** Opaque tokens accepted before authentication (`refresh_token`, `invite_token`, `reset_token`) carry a non-secret tenant routing prefix (`ag_rt_<tenant_id_hex>_<secret>`, `ag_inv_<tenant_id_hex>_<secret>`, `ag_rst_<tenant_id_hex>_<secret>`) so `rag-api` sets `SET LOCAL app.current_tenant_id` before validating `SHA-256(full_token)` under PostgreSQL RLS with zero `BYPASSRLS` ([ADR-0012](adr/0012-identity-authentication-and-access-control.md)).
* **Role & access matrix:** Canonical endpoint permissions per **Tenant Role** (`viewer`, `analyst`, `tenant_admin`), **Document Owner**, and document collaborator are owned by [auth-and-access-control.md](auth-and-access-control.md) §3–4.
* **Identifier naming:** `document_id` and `session_id` are the canonical names, matching
  [Database Design.md](Database%20Design.md) ([ADR-0003](adr/0003-schema-of-record.md)).
  `thread_id` is a LangGraph checkpoint concept and is a 1:1 alias of `session_id`; both are
  accepted on query paths, and `session_id` is what appears in responses.
* **Trace correlation:** every response carries `X-Trace-Id` (canonical 32-hex W3C Trace Context `trace_id`) and `traceparent`. `rag-api` mints a fresh `trace_id` at the API edge and ignores untrusted client-supplied `traceparent` headers unless `LOG_TRUST_TRACEPARENT=true` behind a trusted ingress ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)).
* **Rate limits:** Authenticated API responses carry `RateLimit-Limit`, `RateLimit-Remaining`,
  and `RateLimit-Reset` reflecting the per-tenant TPM/RPM budget; unauthenticated `/v1/auth/*`
  endpoints enforce separate per-IP/CIDR pre-auth budgets (`PREAUTH_IP_RPM_LIMIT`). Exceeding
  either budget returns `429 RATE_LIMITED` with `Retry-After`. Infrastructure probes
  (`/v1/healthz`, `/v1/readyz`, `/v1/metrics`) are **exempt** from rate limiting and do not emit
  `RateLimit-*` headers.

## 5.2 Endpoint summary

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/v1/auth/discovery` | Public tenant auth discovery (`?tenant_slug=`; uniform generic fallback on unknown slug) |
| `POST` | `/v1/auth/login` | Local email/password login (`(tenant_slug, email, password)`) → access JWT + rotating refresh session |
| `POST` | `/v1/auth/break-glass/login` | Dedicated time-boxed break-glass `tenant_admin` login (`auth_method = "break_glass"`, 1 h non-renewable, uniform `401` on failure) |
| `POST` | `/v1/auth/register` | Complete invite-only user registration (`invite_token`, `display_name`, `password`) |
| `POST` | `/v1/auth/refresh` | Rotate refresh token and mint fresh access JWT (reuse revokes entire `family_id`) |
| `POST` | `/v1/auth/logout` | Revoke current `auth_sessions` row and immediately write `jti` + `sid` revocation in `REDIS_AUTH_URL` (cookie or token mode) |
| `POST` | `/v1/auth/logout-all` | Revoke all caller sessions and bump `REDIS_AUTH_URL` `revoked_before` timestamp (`TTL >= 3600 s`) |
| `GET` | `/v1/auth/me` | Return authenticated caller's profile, canonical `role`, `locale`, `groups`, and `auth_method` |
| `POST` | `/v1/auth/password/change` | Change local password (clears `must_rotate_password`, revokes all other active sessions + `sid`s) |
| `POST` | `/v1/auth/password/reset-request` | Anti-enumeration `202` request delivering a single-use 1 h reset token via transactional email adapter (suppressed for break-glass) |
| `POST` | `/v1/auth/password/reset-confirm` | Consume `reset_token`, set new Argon2id password, clear lockout, and revoke all sessions |
| `GET` | `/v1/auth/oidc/{tenant_slug}/login` | Initiate OIDC Authorization Code + PKCE redirect (binds `state`/`nonce`/`code_verifier` in `REDIS_AUTH_URL`) |
| `GET` | `/v1/auth/oidc/{tenant_slug}/callback` | Complete OIDC callback, optional JIT sync, mint AegisGraph JWT/cookie, and `302` redirect to `FRONTEND_APP_URL` |
| `POST` | `/v1/documents/presign` | Tenant-scoped 5-minute presigned S3 PUT URL with enforced `Content-Length` bounds |
| `GET` | `/v1/documents` | List documents readable by caller (paginated), filterable by status, batch, and ownership |
| `GET` | `/v1/documents/{document_id}` | Fetch metadata and version summary for a readable document (`404 DOCUMENT_NOT_FOUND` otherwise) |
| `GET` | `/v1/documents/{document_id}/download` | Authorized raw document download (`403 SECTION_DENY_DOWNLOAD_BLOCKED` when caller has any active section deny) |
| `GET` | `/v1/documents/{document_id}/assets/{asset_id}` | Authorized evidence image crop / extracted asset download (document + section read enforced) |
| `GET` | `/v1/documents/{document_id}/sections` | List active document sections (`section_id`, `section_path`, `heading`) for section-deny management |
| `PATCH` | `/v1/documents/{document_id}/accessibility` | Change document `accessibility` (`private` \| `restricted` \| `tenant`; `-> private` deletes `allow` ACLs; emits `ACL_CHANGED`) |
| `PATCH` | `/v1/documents/{document_id}/owner` | Transfer `owner_principal_id` to an active `analyst` or `tenant_admin` on a non-`deleted` doc (`409 TARGET_DENIED` on deny match; emits `ACL_CHANGED`) |
| `GET` | `/v1/documents/{document_id}/acls` | List `resource_acls` for a document and its sections (Owner, doc `admin`, or `tenant_admin`) |
| `PUT` | `/v1/documents/{document_id}/acls` | Upsert document ACLs or section-level `deny` (`permission = "read"`) grants (`ACL_CHANGED` outbox event) |
| `DELETE` | `/v1/documents/{document_id}/acls/{acl_id}` | Revoke a document or section ACL entry (`ACL_CHANGED` outbox event) |
| `POST` | `/v1/documents/{document_id}/reindex` | Re-parse via new `document_versions` row (`reindex_of_version_id`, write-then-retract) |
| `DELETE` | `/v1/documents/{document_id}` | Soft-delete (immediate access removal + 30-day restore grace; [ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)) |
| `POST` | `/v1/documents/{document_id}/restore` | Restore a soft-deleted document within the 30-day grace window (Owner, doc `admin`, or `tenant_admin`) |
| `POST` | `/v1/batches` | Register uploaded objects and enqueue an ingestion batch (per-item auth + PG/Redis idempotency) |
| `GET` | `/v1/batches` | List batches (paginated) |
| `GET` | `/v1/batches/{batch_id}` | Poll batch progress and per-file status |
| `POST` | `/v1/chat/sessions` | Create a session (a thread) |
| `GET` | `/v1/chat/sessions` | List the caller's sessions |
| `GET` | `/v1/chat/sessions/{session_id}` | Fetch session metadata and turn history (with `claim_id`s) |
| `DELETE` | `/v1/chat/sessions/{session_id}` | Delete a session and purge its LangGraph checkpoints |
| `POST` | `/v1/chat/sessions/{session_id}/query` | Execute hybrid Q&A over SSE (or replay-only short-circuit via `Last-Event-ID`) |
| `GET` | `/v1/evidence/{evidence_id}` | Fetch the verified payload for one citation (requires `read` across all `source_document_ids` and `section_id`) |
| `POST` | `/v1/feedback` | Submit granular user feedback on a turn or claim |
| `POST` | `/v1/admin/invitations` | Create a single-use 72 h user invitation (`tenant_admin` only) |
| `GET` | `/v1/admin/invitations` | List tenant invitations (paginated; `tenant_admin` only) |
| `DELETE` | `/v1/admin/invitations/{invitation_id}` | Revoke a pending invitation (`tenant_admin` only) |
| `GET` | `/v1/admin/users` | List tenant user principals, roles, active state, and owned-doc counts (`tenant_admin` only) |
| `PATCH` | `/v1/admin/users/{principal_id}` | Update `tenant_role`, `is_active`, `display_name`, `email`, or `external_idp_id` (last-admin protected; `tenant_admin` only) |
| `POST` | `/v1/admin/users/{principal_id}/reset-password` | Issue an admin-initiated 1 h password reset token (`tenant_admin` only) |
| `POST` | `/v1/admin/users/{principal_id}/revoke-sessions` | Immediately revoke all sessions and active JWTs for a user (`tenant_admin` only) |
| `GET` | `/v1/admin/groups` | List tenant-managed ACL groups (`tenant_admin` only) |
| `POST` | `/v1/admin/groups` | Create a tenant ACL group (`tenant_admin` only) |
| `PATCH` | `/v1/admin/groups/{group_id}` | Rename or toggle a tenant ACL group (`?confirm_deny_removal=true` if `deny`-referenced; `tenant_admin` only) |
| `DELETE` | `/v1/admin/groups/{group_id}` | Delete a tenant ACL group (`?confirm_deny_removal=true` if `deny`-referenced; `ACL_CHANGED`; `tenant_admin` only) |
| `PUT` | `/v1/admin/groups/{group_id}/members/{principal_id}` | Add a user or nested group principal to a group (cycle-checked; `ACL_CHANGED`; `tenant_admin` only) |
| `DELETE` | `/v1/admin/groups/{group_id}/members/{principal_id}` | Remove a user or nested group principal from a group (`ACL_CHANGED`; `tenant_admin` only) |
| `GET` | `/v1/admin/documents` | Metadata-only tenant document inventory (no chunk/content text; `tenant_admin` only) |
| `GET` | `/v1/admin/acls` | Tenant-wide `resource_acls` governance listing (paginated; `tenant_admin` only) |
| `GET` | `/v1/admin/auth-provider` | Inspect tenant `auth_mode` and OIDC provider metadata (secrets redacted; `tenant_admin` only) |
| `PUT` | `/v1/admin/auth-provider` | Configure tenant `auth_mode` and OIDC IdP settings (`tenant_admin` only) |
| `GET` | `/v1/admin/audit-logs` | Paginated read-only view of tenant `security_audit_logs` (`tenant_admin` only) |
| `GET` | `/v1/admin/feedback` | Keyset-paginated feedback triage queue (`tenant_admin` only) |
| `PATCH` | `/v1/admin/feedback/{feedback_id}` | Triage user feedback (`reviewed`, `promoted_to_eval`, `dismissed`; `tenant_admin` only) |
| `GET` | `/v1/admin/glossaries` | List tenant glossary terms and aliases (`tenant_admin` only) |
| `POST` | `/v1/admin/glossaries` | Create a tenant glossary term (`tenant_admin` only) |
| `PATCH` | `/v1/admin/glossaries/{glossary_id}` | Update a tenant glossary term or aliases (`tenant_admin` only) |
| `DELETE` | `/v1/admin/glossaries/{glossary_id}` | Delete a tenant glossary term (`tenant_admin` only) |
| `GET` | `/v1/admin/settings` | Inspect tenant settings (`locale`, `pii_vault_enabled`, rate limits; `tenant_admin` only) |
| `PATCH` | `/v1/admin/settings` | Update tenant settings (`locale`, `pii_vault_enabled`, rate limits; `tenant_admin` only) |
| `GET` | `/v1/admin/usage` | FinOps token, cost, and evaluation usage summary (`tenant_admin` only; [ADR-0014](adr/0014-frontend-spa-architecture.md)) |
| `GET` | `/v1/admin/entities/review` | List borderline entity-resolution candidates (paginated; `tenant_admin` only) |
| `POST` | `/v1/admin/entities/resolve` | Approve or reject a merge; optionally bind a `glossary_id` synonym (`tenant_admin` only) |
| `POST` | `/v1/admin/dsar/export` | Enqueue export of a data subject's profile, turns, claims, citations, and feedback (`tenant_admin` only) |
| `POST` | `/v1/admin/dsar/erase` | Enqueue formal GDPR erasure (`scope: "document" \| "user"` only; tenant offboarding is `aegis-admin tenant erase`; `tenant_admin` only) |
| `GET` | `/v1/admin/dsar/jobs/{job_id}` | Poll DSAR job status and retrieve short-lived presigned export download URL (`tenant_admin` only) |
| `GET` | `/v1/healthz` | Liveness (no auth, no datastore call) |
| `GET` | `/v1/readyz` | Readiness (`503 DEGRADED_SERVICE` on Postgres, `REDIS_AUTH_URL`, or `rag-ml-inference`; `200 OK` `"degraded"` on Neo4j or `REDIS_URL` cache) |
| `GET` | `/v1/metrics` | Prometheus scrape (internal network only) |

## 5.3 Pagination

Every collection endpoint accepts `?limit=` (default 50, max 200) and `?cursor=<opaque>`, and
returns `{ "items": [...], "next_cursor": "<opaque>|null" }`. Cursors are **stable**: they
encode the last sort key, not an offset, so concurrent inserts do not duplicate or skip rows.

| Collection endpoint | Default keyset sort key | Supported filter query params |
| :--- | :--- | :--- |
| `GET /v1/documents` | `(created_at DESC, document_id DESC)` | `status`, `accessibility`, `owner_principal_id`, `batch_id`, `doc_type` |
| `GET /v1/documents/{document_id}/sections` | `(section_path ASC, section_id ASC)` | `version_id` |
| `GET /v1/documents/{document_id}/acls` | `(created_at DESC, acl_id DESC)` | `effect`, `permission`, `section_id`, `principal_id` |
| `GET /v1/batches` | `(created_at DESC, batch_id DESC)` | `status` |
| `GET /v1/batches/{batch_id}` (`items`) | `(updated_at DESC, document_id ASC)` | `ingestion_status` |
| `GET /v1/chat/sessions` | `(updated_at DESC, session_id DESC)` | _(none)_ |
| `GET /v1/admin/invitations` | `(created_at DESC, invitation_id DESC)` | `status` (`pending \| accepted \| revoked \| expired`) |
| `GET /v1/admin/users` | `(created_at DESC, principal_id DESC)` | `tenant_role`, `is_active`, `search` |
| `GET /v1/admin/groups` | `(lower(display_name) ASC, principal_id ASC)` | `is_active` |
| `GET /v1/admin/documents` | `(created_at DESC, document_id DESC)` | `status`, `accessibility`, `owner_principal_id` |
| `GET /v1/admin/acls` | `(created_at DESC, acl_id DESC)` | `document_id`, `principal_id`, `effect`, `permission` |
| `GET /v1/admin/audit-logs` | `(occurred_at DESC, audit_id DESC)` | `action`, `user_principal_id`, `trace_id`, `from`, `to` |
| `GET /v1/admin/feedback` | `(created_at DESC, feedback_id DESC)` | `triage_status`, `feedback_type`, `from`, `to` |
| `GET /v1/admin/glossaries` | `(lower(canonical_term) ASC, glossary_id ASC)` | `search` |
| `GET /v1/admin/entities/review` | `(similarity_score DESC, candidate_id ASC)` | `status`, `entity_type` |

## 5.4 Core endpoint contracts

### Authentication & registration endpoints

#### GET /v1/auth/discovery?tenant_slug={slug}

Returns `200 OK` `{ "auth_mode": "local_only" | "hybrid" | "oidc_only", "oidc_enabled": true | false }`. For unknown or suspended tenant slugs, returns the identical generic `{ "auth_mode": "local_only", "oidc_enabled": false }` payload to prevent tenant-slug enumeration.

#### POST /v1/auth/login & POST /v1/auth/break-glass/login

Request:

```json
{
  "tenant_slug": "acme-corp",
  "email": "analyst@acme.example",
  "password": "correct-horse-battery-staple"
}
```

Response `200 OK` (default browser mode sets `Set-Cookie: aegis_refresh=ag_rt_...; HttpOnly; Secure; SameSite=Lax; Path=/v1/auth` and **omits** `refresh_token` from JSON; non-browser clients passing `X-Aegis-Client-Mode: token` receive `refresh_token` in JSON and no `Set-Cookie`):

```json
{
  "access_token": "eyJhbGciOiJFZERTQSIsImtpZCI6IjIwMjYtMTIifQ...",
  "token_type": "Bearer",
  "expires_in_seconds": 900,
  "must_rotate_password": false,
  "user": {
    "principal_id": "2c8a91ef-0001-4000-8000-000000000010",
    "tenant_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
    "display_name": "Jordan Lee",
    "role": "analyst",
    "auth_method": "local"
  }
}
```

On `POST /v1/auth/login`: `rag-api` verifies `tenants.status = 'active'` **before** evaluating
`auth_mode` (so suspended tenants return `401 INVALID_CREDENTIALS`, never `403 AUTH_MODE_FORBIDDEN`),
executes a dummy Argon2id verify on unknown tenant slugs or emails, persists
`auth_sessions.client_mode ('cookie' | 'token')`, and returns identical `401 INVALID_CREDENTIALS`
responses for invalid tenant slug, unknown email, wrong password, `is_break_glass = true` accounts,
inactive user, suspended tenant, or locked account. When an active tenant has
`tenant_settings.auth_mode = 'oidc_only'`, `POST /v1/auth/login` unconditionally returns
`403 AUTH_MODE_FORBIDDEN` for every email.

On `POST /v1/auth/break-glass/login`: authenticates operator-flagged break-glass `tenant_admin`
accounts (`is_break_glass = true` and `break_glass_expires_at > now()`) under `oidc_only` or
`hybrid` modes using the isolated lockout counter
`auth:login_fail:break_glass:{tenant_id}:{hmac_email}`. Returns uniform `401 INVALID_CREDENTIALS`
on any failure, issues a non-renewable access JWT with `exp` clamped to
`LEAST(now() + 3600 s, break_glass_expires_at)` (`expires_in_seconds <= 3600`, no refresh cookie
or `refresh_token`), and writes `auth.break_glass.used` to `security_audit_logs`.

#### POST /v1/auth/register

Request:

```json
{
  "invite_token": "ag_inv_9b1deb4d3b7d4bad9bdd2b0d7b3dcb6d_...",
  "display_name": "Jordan Lee",
  "password": "correct-horse-battery-staple"
}
```

Response `201 Created`: returns `{ "principal_id", "tenant_id", "role", "display_name", "status": "active" }`. Rejects expired, consumed, or revoked tokens with `422 INVITATION_INVALID`, and weak passwords with `422 PASSWORD_POLICY_VIOLATION`.

#### POST /v1/auth/refresh, POST /v1/auth/logout, POST /v1/auth/logout-all, GET /v1/auth/me & Password endpoints

- **`POST /v1/auth/refresh`:** Enforces `auth_sessions.client_mode`. Browser clients send the `HttpOnly` cookie plus required `Origin` header (fail-closed `403 ORIGIN_FORBIDDEN` if absent/mismatched), verify `client_mode = 'cookie'`, and receive a rotated `Set-Cookie` + fresh JSON `access_token` (without `refresh_token` in JSON). Non-browser clients send `X-Aegis-Client-Mode: token` + `{ "refresh_token": "ag_rt_..." }`; **cookie fallback is strictly forbidden** when `X-Aegis-Client-Mode: token` is sent and the session must have `client_mode = 'token'`. Replaying an already-rotated token revokes the entire `family_id`, sets sub-second `auth:revoked:principal:{tenant_id}:{principal_id}` (`TTL >= 3600 s`), writes `auth.session.reuse_detected` to `security_audit_logs`, and returns `401 TOKEN_REVOKED`.
- **`POST /v1/auth/logout`:** Supports cookie mode (authenticated Bearer + cookie, or cookie + valid `Origin` even after access JWT expiry) and token mode (`X-Aegis-Client-Mode: token` with Bearer JWT + optional `{ "refresh_token": "ag_rt_..." }`). Commits `auth_sessions.revoked_at` first, writes **both** `auth:revoked:jti:{jti}` (if Bearer present) and `auth:revoked:sid:{sid}` (`TTL >= 3600 s`) to `REDIS_AUTH_URL` (failing closed `503 DEGRADED_SERVICE` on Redis write failure), clears the cookie in cookie mode, logs `auth.logout`, and returns `204 No Content`.
- **`POST /v1/auth/logout-all`:** Requires authenticated Bearer (plus valid `Origin` if cookie-bearing). Revokes all active `auth_sessions` for the caller, sets `REDIS_AUTH_URL` `auth:revoked:principal:{tenant_id}:{principal_id}` to sub-second `now()` (`TTL >= 3600 s`), clears the cookie, logs `auth.logout_all`, and returns `204 No Content`.
- **`GET /v1/auth/me`:** Returns `200 OK` `{ "principal_id", "tenant_id", "display_name", "email", "role", "locale", "groups": [{ "group_id", "display_name" }], "auth_method", "must_rotate_password" }` (`locale` sourced from `tenant_settings.locale`). While `must_rotate_password = true`, only `POST /v1/auth/password/change`, `GET /v1/auth/me`, `POST /v1/auth/refresh`, `POST /v1/auth/logout`, and `POST /v1/auth/logout-all` are permitted (`403 PASSWORD_ROTATION_REQUIRED` elsewhere).
- **`POST /v1/auth/password/change`:** Request `{ "current_password", "new_password" }`; updates Argon2id hash, clears `must_rotate_password`, revokes all **other** active `auth_sessions` and writes `auth:revoked:sid:{other_sid}` (`TTL >= 3600 s`) for each in `REDIS_AUTH_URL` (preserving the caller's session), and returns `204 No Content`.
- **`POST /v1/auth/password/reset-request` & `reset-confirm`:** `reset-request` accepts `{ "tenant_slug", "email" }`, dispatches a single-use 1 h `ag_rst_*` link via the transactional email adapter (`packages/core/notifications/email.py`), silently suppresses `is_break_glass = true` accounts, and always returns `202 Accepted`. `reset-confirm` accepts `{ "reset_token": "ag_rst_...", "new_password" }`, updates `local_credentials.password_hash`, clears `must_rotate_password`, resets `failed_attempts = 0` / `locked_until = NULL` / `auth:login_fail:{tenant_id}:{hmac_email}`, revokes all active sessions + writes sub-second `auth:revoked:principal:{tenant_id}:{principal_id}` (`TTL >= 3600 s`), and returns `204 No Content`.
- **`GET /v1/auth/oidc/{tenant_slug}/login` & `callback`:** `login` generates `state`, `nonce`, and PKCE `code_verifier`, stores them in `REDIS_AUTH_URL` (`auth:oidc_state:{state}`, 5 min TTL) bound to an `HttpOnly; Secure; SameSite=Lax` state cookie (`AUTH_COOKIE_SAMESITE=lax`), and returns `302` to the SSRF-validated IdP `authorization_endpoint`. `callback` verifies `state`/cookie/`nonce`/PKCE against SSRF-validated `token_endpoint`/`jwks_url`, rejects deactivated (`is_active = false`) users without reactivating, runs optional JIT sync (`email_verified == true` required for linking; never auto-links to a local `tenant_admin`; respects `LAST_ADMIN_PROTECTED`; emits `ACL_CHANGED` on group change), sets the `HttpOnly` refresh cookie (`client_mode = 'cookie'`), and returns `302` to an allowlisted `FRONTEND_APP_URL` path.

### POST /v1/documents/presign

Request:

```json
{
  "document_id": null,
  "filename": "Q3_Vendor_Invoices.xlsx",
  "title": "Q3 Vendor Invoices",
  "doc_type": "xlsx",
  "source_system": "upload",
  "external_source_uri": "upload://finance/Q3_Vendor_Invoices.xlsx",
  "content_type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  "size_bytes": 418240,
  "accessibility": "restricted",
  "initial_grants": [
    { "principal_id": "5d2f1a00-0001-4000-8000-000000000042", "permission": "read" }
  ]
}
```

Response `201 Created`:

```json
{
  "document_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "version_id": "3f7a1c22-0d5e-4f2b-8f11-77a2b6c9e001",
  "owner_principal_id": "2c8a91ef-0001-4000-8000-000000000010",
  "accessibility": "restricted",
  "upload_url": "https://s3.internal/aegis-store/tenants/.../raw/9b1deb4d-.../3f7a1c22-.../Q3_Vendor_Invoices.xlsx?X-Amz-Signature=...",
  "expires_in_seconds": 300
}
```

Supply `document_id` when uploading a new revision (`v2`) of an existing document (requires **Document Owner**, document `write`/`admin` permission, or `tenant_admin`; returns `404 DOCUMENT_NOT_FOUND` if caller lacks effective `read`; `v2` presigns reject `accessibility`/`initial_grants` changes unless caller holds Owner, `admin`, or `tenant_admin`); omit it (or pass `null`) to allocate a new `document_id` in `status = "draft"` owned by the caller (`created_by_principal_id = owner_principal_id = ctx.user_principal_id`, `document_versions.content_sha256 = NULL` until quarantine computes it). `accessibility` defaults to `"private"` when omitted; passing `accessibility: "private"` with non-empty `initial_grants` fails with `422 VALIDATION_ERROR`. `size_bytes` is validated against `QUARANTINE_MAX_UPLOAD_BYTES` at presign (`413 PAYLOAD_TOO_LARGE`) and enforced directly on the presigned S3 upload via signed `Content-Length` bounds as well as at quarantine. On `v2` ingestion, active `v1` section-level `deny` ACLs auto-carry by `section_path`; any unmatched `section_path` halts promotion in `pending_acl_review` (`409 SECTION_DENY_REVIEW_REQUIRED`) until reviewed. If ingestion detects a `content_sha256` matching a soft-deleted document inside the 30-day grace window ([ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)), the existing document re-activates only when the caller is authorized on it; otherwise a fresh caller-owned `document_id` reuses tenant-scoped `artifact_cache` blocks without inheriting prior ACLs or metadata.

### Document listing, download, sections, restore, deletion, ownership & accessibility endpoints

> **Existence-oracle invariant:** On every document-scoped endpoint below, if the caller lacks
> effective `read` access on `{document_id}`, the API MUST return `404 DOCUMENT_NOT_FOUND`
> (never `403 OWNERSHIP_REQUIRED`).

- **`GET /v1/documents` & `GET /v1/documents/{document_id}`:** Paginated list or single-document metadata + current `version_id` summary for caller-readable documents (`404 DOCUMENT_NOT_FOUND` if unknown or unauthorized).
- **`GET /v1/documents/{document_id}/download`:** Returns a short-lived presigned download URL or streams the raw uploaded object (`?version_id=` optional, defaults to `current_version_id`) for a caller-readable document. If the caller matches **any** active section-level `deny` on that version, fails closed with `403 SECTION_DENY_DOWNLOAD_BLOCKED` so redacted sections cannot be exfiltrated via the raw file.
- **`GET /v1/documents/{document_id}/assets/{asset_id}`:** Streams or redirects to a short-lived presigned URL for an extracted evidence image crop (`image_region` / table crop), enforcing effective `read` on both the document and the asset's `section_id` (`404 DOCUMENT_NOT_FOUND` or `404 RESOURCE_NOT_FOUND` otherwise).
- **`GET /v1/documents/{document_id}/sections`:** Paginated list (`{ "items": [{ "section_id", "version_id", "section_path", "heading", "page_start", "page_end" }], "next_cursor" }`) for caller-readable documents, used to inspect and target section-level `deny` rules.
- **`DELETE /v1/documents/{document_id}`:** Soft-deletes the document (`status = "deleted"`, `deleted_at = now()`, immediately emits `DOC_DELETED` to retract Neo4j projections and bump `corpus_epoch`, retaining S3/`artifact_cache` for 30 days per [ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)); returns `204 No Content`.
- **`POST /v1/documents/{document_id}/restore`:** Restores a soft-deleted document (`status = "deleted"`) within the 30-day grace window. Allowed for **Document Owner**, document `admin` ACL, or `tenant_admin`; clears `deleted_at`, restores `status = "active"`, emits `DOC_INDEXED` + `ACL_CHANGED`, writes `document.restored` to `security_audit_logs`, and returns `200 OK` with restored metadata (`409 CONFLICT` if not soft-deleted; `404 DOCUMENT_NOT_FOUND` if purged or unauthorized).
- **`PATCH /v1/documents/{document_id}/accessibility`:** Request `{ "accessibility": "private" | "restricted" | "tenant" }`; returns `200 OK` with updated metadata. Allowed for **Document Owner**, document `admin`, or `tenant_admin`. Transitioning `restricted` (or `tenant`) → `private` **immediately deletes** existing `effect = "allow"` `resource_acls` rows in the same transaction. Writes `ACL_CHANGED` in `transactional_outbox` and `document.accessibility.changed` in `security_audit_logs`.
- **`PATCH /v1/documents/{document_id}/owner`:** Request `{ "new_owner_principal_id": "uuid" }`; returns `200 OK`. Allowed for current **Document Owner** or `tenant_admin` on a **non-`deleted`** document (`409 CONFLICT` if `deleted`). Target must be an active user with `tenant_role IN ("analyst", "tenant_admin")` (`422 VALIDATION_ERROR` for `viewer`, inactive, or group principal) and must not match any active `effect = "deny"` ACL on the document (`409 TARGET_DENIED`). Prior owner immediately loses implicit owner access; writes `ACL_CHANGED` and `document.owner.transferred` (and notifies the prior owner when performed by a `tenant_admin` on a `private` document).
- **`GET /v1/documents/{document_id}/acls`, `PUT /v1/documents/{document_id}/acls`, `DELETE /v1/documents/{document_id}/acls/{acl_id}`:** List (`{ "items": [...], "next_cursor" }`), upsert (`{ "grants": [{ "principal_id", "section_id": null, "permission": "read" | "write" | "admin", "effect": "allow" | "deny", "expires_at": null }], "confirm_v2_acl_review"?: false }` → `200 OK`), or revoke (`204 No Content`) document/section ACL entries. Enforces:
  - Section-level entries (`section_id != null`) are strictly `effect = "deny"` and `permission = "read"` (`422 VALIDATION_ERROR` otherwise).
  - `effect = "allow"` grants are rejected (`422 VALIDATION_ERROR`) while `documents.accessibility = "private"`.
  - Path-to-resource validation verifies every `section_id` and `acl_id` belongs to `{document_id}` (`404 RESOURCE_NOT_FOUND` otherwise).
  - Setting `confirm_v2_acl_review: true` clears a `pending_acl_review` gate (`409 SECTION_DENY_REVIEW_REQUIRED`) and promotes the reviewed `v2` version. Emits `ACL_CHANGED` and logs to `security_audit_logs`.

### POST /v1/batches & GET /v1/batches

Request (`POST /v1/batches`, requires `Idempotency-Key`):

```json
{
  "items": [
    {
      "document_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
      "version_id": "3f7a1c22-0d5e-4f2b-8f11-77a2b6c9e001"
    }
  ],
  "glossary_id": null
}
```

Response `202 Accepted`:

```json
{
  "batch_id": "7c2e...",
  "status": "queued",
  "accepted": 1,
  "rejected": 0,
  "items": [
    {
      "document_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
      "version_id": "3f7a1c22-0d5e-4f2b-8f11-77a2b6c9e001",
      "status": "accepted",
      "error_code": null
    }
  ]
}
```

**Per-item authorization & idempotency:** For each item in `POST /v1/batches`, `rag-api` verifies
the caller holds Owner, document `write`/`admin`, or `tenant_admin` permission, that `version_id`
belongs to `document_id`, and that `document_versions.ingestion_status = 'pending'`. Items failing
validation are returned with `status: "rejected"` and a machine-readable `items[].error_code`
(e.g., `DOCUMENT_NOT_FOUND`, `OWNERSHIP_REQUIRED`, `VALIDATION_ERROR`, `CONFLICT`) while valid
items proceed. Idempotency is enforced via Redis `idemp:{tenant_id}:{key}` **with a durable
PostgreSQL fallback** on unique `idx_batches_idempotency (tenant_id, idempotency_key)` and
`batches.request_sha256` (so Redis cache eviction never breaks 24 h replay or `409 IDEMPOTENCY_CONFLICT`).

`GET /v1/batches` returns `{ "items": [{ "batch_id", "status", "item_count", "accepted_count", "rejected_count", "created_at", "completed_at" }], "next_cursor" }` scoped to the caller's own batches (`analyst`) or all tenant batches (`tenant_admin`).

### GET /v1/batches/{batch_id}

Per-file status uses exactly one vocabulary, owned by [Database Design.md](Database%20Design.md) §9:

```json
{
  "batch_id": "7c2e...",
  "status": "running",
  "items": [
    {
      "document_id": "9b1deb4d-...",
      "filename": "Q3_Vendor_Invoices.xlsx",
      "ingestion_status": "parsing",
      "stage": "chunk",
      "error": null
    }
  ],
  "next_cursor": null
}
```

`ingestion_status` ∈ `pending | quarantine_passed | quarantined | parsing | embedding | pending_acl_review | indexed | failed | superseded`
(see [Database Design.md](Database%20Design.md) §9; `quarantined` denotes a security-rejected upload and `pending_acl_review` denotes a `v2` revision awaiting unmatched section-deny confirmation). A client must treat an unknown value as `pending`.

### GET /v1/evidence/{evidence_id}

Returns the verification payload behind one citation. `evidence_id` is a globally unique UUID in
`evidence_items` and is only readable when the caller holds effective `read` across **all**
`source_document_ids` and `section_id` (`404 EVIDENCE_NOT_FOUND` otherwise).

```json
{
  "evidence_id": "c7f1a410-8a1e-4b3b-92c0-9d0e1a2b3c4d",
  "display_label": "E2",
  "type": "pdf_passage",
  "document_id": "2c8a91ef-...",
  "version_id": "1b9d...",
  "section_id": "8e4c2a10-...",
  "source_document_ids": ["2c8a91ef-..."],
  "asset_id": null,
  "page_number": 7,
  "bbox": [72.4, 310.2, 512.0, 348.8],
  "anchor_quote": "Quarterly SLA penalties shall not exceed $40,000 effective Jan 1, 2026.",
  "nli_score": 0.98
}
```

`type` ∈ `pdf_passage | image_region | sql | graph_path`. A `sql` payload carries `safe_sql` and
the returned `rows`; a `graph_path` payload carries `subgraph.nodes` and `subgraph.edges`; an
`image_region` payload includes `asset_id` fetchable via
`GET /v1/documents/{document_id}/assets/{asset_id}`.

### Chat sessions & POST /v1/chat/sessions/{session_id}/query

- **`POST /v1/chat/sessions`:** Request `{ "title"?: "Q3 Vendor SLA Review" }` → `201 Created` `{ "session_id", "title", "created_at" }` owned by `ctx.user_principal_id`.
- **`GET /v1/chat/sessions` & `GET /v1/chat/sessions/{session_id}`:** Paginated list of the caller's own sessions, or single session metadata + ordered `turns[]` (including each sentence's `claim_id`, `evidence_ids`, and `nli_score`; `404 SESSION_NOT_FOUND` if unknown or owned by another user).
- **`DELETE /v1/chat/sessions/{session_id}`:** Deletes the caller's session and purges its LangGraph checkpoints; returns `204 No Content`.
- **`POST /v1/chat/sessions/{session_id}/query`:** Accepts optional alias query param `?thread_id=` matching `session_id` (if supplied and `thread_id != session_id`, returns `400 VALIDATION_ERROR`). Verifies `qa_sessions.user_principal_id == ctx.user_principal_id` before loading checkpoints. When `Last-Event-ID: {turn_id}:{seq}` is supplied, the endpoint executes a **replay-only short-circuit** (the request body is ignored and no new `qa_turns` row is created).

Request (`Accept: text/event-stream`):

```json
{
  "query": "Compare Apex Logistics Q3 SLA penalties against the amended 2026 contract cap.",
  "mode": "auto"
}
```

`mode` ∈ `auto | fast | multi_hop | sql | global`; `auto` lets the adaptive router classify into `single_hop | multi_hop | aggregation | global_thematic | clarify | out_of_domain`.

Stream response (`200 OK`, `Content-Type: text/event-stream`):

```text
id: 99a1b2c3-0001-4000-8000-000000000099:1
event: status
data: {"seq":1,"step":"router","label":"Classified as multi-hop relational + tabular","elapsed_ms":210}

id: 99a1b2c3-0001-4000-8000-000000000099:2
event: status
data: {"seq":2,"step":"tool_sql","label":"Queried tabular dataset (cache miss)","elapsed_ms":1140}

id: 99a1b2c3-0001-4000-8000-000000000099:3
event: status
data: {"seq":3,"step":"nli_audit","label":"Verified 4 citations (nli_pass_rate 1.00)","elapsed_ms":3480}

id: 99a1b2c3-0001-4000-8000-000000000099:4
event: evidence_trace
data: {
  "seq": 4,
  "evidence_lookup": {
    "a11b2c3d-0001-4000-8000-000000000001": {"display_label":"E1","type":"sql","document_id":"9b1deb4d-...","safe_sql":"SELECT SUM(penalty_usd) FROM q3_invoices WHERE vendor = 'Apex Logistics' LIMIT 50","rows":[{"sum":42500}]},
    "c7f1a410-8a1e-4b3b-92c0-9d0e1a2b3c4d": {"display_label":"E2","type":"pdf_passage","document_id":"2c8a91ef-...","page_number":7,"bbox":[72.4,310.2,512.0,348.8],"anchor_quote":"Quarterly SLA penalties shall not exceed $40,000 effective Jan 1, 2026."}
  },
  "subgraph": {"nodes":["Apex Logistics","2026 SLA Addendum"],"edges":["GOVERNED_BY"]}
}

id: 99a1b2c3-0001-4000-8000-000000000099:5
event: answer
data: {
  "seq": 5,
  "routed_intent": "multi_hop",
  "sentences": [
    {"claim_id":"4d2e8a10-0001-4000-8000-000000000101","text":"Apex Logistics accrued $42,500 in Q3 SLA penalties [E1].","evidence_ids":["a11b2c3d-0001-4000-8000-000000000001"],"nli_score":0.99},
    {"claim_id":"4d2e8a10-0001-4000-8000-000000000102","text":"This exceeds the $40,000 quarterly cap in the 2026 addendum by $2,500 [E1][E2].","evidence_ids":["a11b2c3d-0001-4000-8000-000000000001","c7f1a410-8a1e-4b3b-92c0-9d0e1a2b3c4d"],"nli_score":0.96}
  ],
  "abstained": false,
  "conflict_detected": false,
  "clarification_questions": [],
  "missing_facts": [],
  "cache_layer_hit": "none",
  "degradation_tier": "none"
}

id: 99a1b2c3-0001-4000-8000-000000000099:6
event: done
data: {"seq":6,"turn_id":"99a1b2c3-0001-4000-8000-000000000099","trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","total_ms":3620,"tokens_used":4180}
```

**SSE rules**

| Rule | Detail |
| :--- | :--- |
| Event vocabulary | Exactly `status`, `evidence_trace`, `answer`, `done`, `error`, and `ping`. `done` is always last on success. |
| Ordering & `id:` | Every event carries an SSE `id: {turn_id}:{seq}` line and a monotonic `seq` integer in JSON. Clients discard out-of-order events. |
| `degradation_tier` | ∈ `none \| vector_bm25 \| bm25`. `none` = full hybrid retrieval; `vector_bm25` = Cypher/PPR timeout with healthy Neo4j vector index; `bm25` = Neo4j circuit-breaker / outage ([TDD.md](TDD.md) §4.3). |
| Abstention & clarify | `out_of_domain` or insufficient evidence completes with `200 OK` SSE `event: answer` (`abstained: true`, `missing_facts: [...]`). `clarify` returns `abstained: false`, `clarification_questions: [...]`, `sentences: []`. |
| Conflicts | Cross-document contradictions set `conflict_detected: true` and surface both dated sources in `sentences` rather than failing the request. |
| Keep-alive | A `ping` event is emitted every 15 s while the agent is thinking, so proxies do not close the stream. |
| Resume | PII-masked SSE frames are buffered in a tenant-scoped Redis Cache Stream (`sse:{tenant_id}:{session_id}:{turn_id}`, `300 s` TTL). On reconnect the client sends `Last-Event-ID: {turn_id}:{seq}`; after `SecurityContext` + session-owner verification, the server executes a **replay-only short-circuit** (body ignored, no new turn created), detokenizes + runs `OutputSanitizer`, and replays events with a greater `seq`, or returns `SSE_STREAM_EXPIRED` (`410` / SSE `event: error`, `retryable: false`) if expired. |
| Error mid-stream | `event: error` with the RFC 9457 problem-details body below, then the stream closes. A stream that dies without `done` or `error` is a client-visible failure. |

A citation's `evidence_id` is a globally unique UUID fetchable via `GET /v1/evidence/{evidence_id}`.

### Admin, feedback, health & governance endpoints

- **`POST /v1/admin/invitations` & `GET/DELETE /v1/admin/invitations`:** (`tenant_admin` only) Request `{ "email", "invited_role": "tenant_admin" | "analyst" | "viewer", "initial_group_ids": [] }`; returns `409 CONFLICT` if a user with that normalized email already exists in the tenant, and validates that every ID in `initial_group_ids` is an active tenant `group` principal (`422 VALIDATION_ERROR` otherwise). Response `201 Created` returns `{ "invitation_id", "invite_token", "expires_at" }` (token returned once at creation and stored SHA-256 hashed; expired prior pending invitations for the same email are automatically revoked before insert). `DELETE` returns `204 No Content`.
- **`GET /v1/admin/users` & `PATCH /v1/admin/users/{principal_id}`:** (`tenant_admin` only) `PATCH` accepts `{ "tenant_role"?, "is_active"?, "display_name"?, "email"?, "external_idp_id"? }` (supporting GDPR Art. 16 rectification of `display_name`/`email` and explicit OIDC `external_idp_id` linking). Rejects deactivating or demoting the last permanent active `tenant_admin` (`is_break_glass = false`) with `409 LAST_ADMIN_PROTECTED`, and unconditionally rejects demoting an `is_break_glass = true` admin (`422 VALIDATION_ERROR`). Deactivation revokes all `auth_sessions`, writes sub-second `auth:revoked:principal:{tenant_id}:{principal_id}` (`TTL >= 3600 s`), preserves owned documents and collaborator ACLs, and returns `{ "principal_id", "is_active": false, "owned_document_count", "owned_private_document_count" }`.
- **`POST /v1/admin/users/{principal_id}/reset-password` & `revoke-sessions`:** (`tenant_admin` only) `reset-password` returns `201 Created` `{ "reset_token", "expires_at", "delivered_via_email": true | false }` (and dispatches via email adapter if configured); `revoke-sessions` revokes all sessions, bumps `auth:revoked:principal` (`TTL >= 3600 s`), and returns `204 No Content`.
- **`GET/POST/PATCH/DELETE /v1/admin/groups` & `PUT/DELETE /v1/admin/groups/{group_id}/members/{principal_id}`:** (`tenant_admin` only) `POST` `{ "display_name" }` → `201 Created` (`409 CONFLICT` on duplicate case-insensitive group name); `PATCH` `{ "display_name"?, "is_active"? }` → `200 OK`; `DELETE` → `204 No Content`. Deleting or deactivating (`is_active: false`) a group referenced by any active `effect = "deny"` `resource_acls` row requires `?confirm_deny_removal=true` (`409 CONFLICT` otherwise). `PUT/DELETE .../members/{principal_id}` accepts either a `user` or nested `group` principal, rejects group cycles (`409 CONFLICT`), and returns `204 No Content`. Group toggle/deletion and membership edits emit `ACL_CHANGED` in `transactional_outbox`.
- **`GET /v1/admin/documents` & `GET /v1/admin/acls`:** (`tenant_admin` only) Paginated metadata-only tenant document inventory (`document_id`, `title`, `owner_principal_id`, `accessibility`, `status`, `created_at` — zero C2 chunk/passage text) and tenant-wide ACL listing.
- **`GET/PUT /v1/admin/auth-provider`:** (`tenant_admin` only) `PUT` accepts `{ "auth_mode", "oidc"?: { "issuer", "audience", "jwks_url", "client_id", "client_secret"?, "role_claim_path", "group_claim_path", "role_mapping_jsonb", "jit_provisioning_enabled", "is_enabled" } }` → `200 OK` (redacting `client_secret`). Rejects setting `auth_mode: "oidc_only"` unless an enabled OIDC provider exists (`422 VALIDATION_ERROR`), and rejects `issuer`, `jwks_url`, or discovered `authorization_endpoint`/`token_endpoint` resolving to RFC1918, loopback, link-local, or cloud metadata IPs (`422 VALIDATION_ERROR`).
- **`GET /v1/admin/audit-logs`:** (`tenant_admin` only) Paginated, read-only query over tenant-RLS `security_audit_logs` filterable by `action`, `user_principal_id`, `trace_id`, and `from`/`to` timestamps.
- **`GET /v1/admin/feedback` & `PATCH /v1/admin/feedback/{feedback_id}`:** (`tenant_admin` only) `GET` returns keyset-paginated user feedback (`{ "items": [{ "feedback_id", "turn_id", "claim_id", "user_principal_id", "feedback_type", "triage_status", "comment", "created_at" }], "next_cursor" }`); `PATCH` accepts `{ "triage_status": "reviewed" | "promoted_to_eval" | "dismissed" }` and returns `200 OK`.
- **`GET/POST/PATCH/DELETE /v1/admin/glossaries`:** (`tenant_admin` only) Full CRUD over `tenant_glossaries`: `POST` `{ "canonical_term", "aliases": [], "entity_type", "description"?: "" }` → `201 Created`; `PATCH /v1/admin/glossaries/{glossary_id}` → `200 OK`; `DELETE /v1/admin/glossaries/{glossary_id}` → `204 No Content`.
- **`GET/PATCH /v1/admin/settings`:** (`tenant_admin` only) Inspects and updates `tenant_settings` (`locale` BCP-47 string defaulting to `"en-US"`, `pii_vault_enabled`, `rpm_limit`, `tpm_limit`, `max_upload_bytes`); returns `200 OK` (`locale` is also surfaced in `GET /v1/auth/me`).
- **`GET /v1/admin/usage`:** (`tenant_admin` only) FinOps usage and evaluation summary (`?from=&to=&granularity=day|month`) returning `200 OK` `{ "period": { "from", "to" }, "total_tokens_in", "total_tokens_out", "estimated_cost_usd", "query_count", "cache_hit_rate", "by_model": [...], "latest_eval_summary": { ... } }` backing the [ADR-0014](adr/0014-frontend-spa-architecture.md) Admin Console.
- **`GET /v1/admin/entities/review`:** Returns `{ "items": [{ "candidate_id", "source_entity_id", "source_name", "target_entity_id", "target_name", "entity_type", "similarity_score", "status" }], "next_cursor" }`.
- **`POST /v1/admin/entities/resolve`:** Request `{ "candidate_id", "decision": "approve" | "reject", "glossary_id"?: "uuid", "synonym_alias"?: "..." }`; response `200 OK` `{ "candidate_id", "status", "merged_entity_id", "glossary_id" }`.
- **`POST /v1/feedback`:** Request `{ "turn_id", "claim_id": null, "feedback_type": "accurate" | "inaccurate" | "unsupported_claim" | "wrong_source" | "missed_conflict" | "unnecessary_refusal", "comment": "..." }`; returns `201 Created`.
- **`POST /v1/documents/{document_id}/reindex`:** Allocates a **new** `document_versions` row referencing the existing S3 `storage_uri` with `reindex_of_version_id = current_version_id` (excluded from `idx_doc_versions_active_sha256`), executes write-then-retract re-parsing and indexing while keeping `v1` active and citation-locked until promotion, and returns `202 Accepted` `{ "document_id", "version_id", "reindex_of_version_id", "ingestion_status": "pending" }`.
- **`POST /v1/admin/dsar/export`, `POST /v1/admin/dsar/erase` & `GET /v1/admin/dsar/jobs/{job_id}`:** (`tenant_admin` only, backed by the tenant-RLS `dsar_jobs` table; [DATA-PRIVACY.md](DATA-PRIVACY.md) §4–5). `export` accepts `{ "subject_principal_id" }` → `202 Accepted` `{ "job_id", "job_type": "export", "scope": "user", "status": "queued" }`. `erase` accepts `{ "scope": "document" | "user", "target_id", "ticket_id" }` **only** (`scope: "tenant"` is rejected with `422 VALIDATION_ERROR`; tenant-wide offboarding and KMS key destruction execute strictly out-of-band via `aegis-admin tenant erase`) → `202 Accepted` `{ "job_id", "job_type": "erase", "scope", "status": "queued" }`. `GET /v1/admin/dsar/jobs/{job_id}` returns `200 OK` `{ "job_id", "job_type", "scope", "target_id", "status": "queued" | "running" | "completed" | "failed", "export_download_url": "<short-lived presigned URL>|null", "export_expires_at": "<iso8601>|null", "error_detail": null, "created_at", "completed_at" }`.
- **`GET /v1/healthz`, `GET /v1/readyz`, `GET /v1/metrics`:** `healthz` returns `200 OK` `{ "status": "ok" }` with no datastore calls. `readyz` checks PostgreSQL, `REDIS_AUTH_URL`, `rag-ml-inference`, Neo4j, and ephemeral `REDIS_URL` cache: it returns **`503 DEGRADED_SERVICE`** _only_ when a hard fail-closed dependency (**PostgreSQL**, **`REDIS_AUTH_URL`**, or **`rag-ml-inference`**) is unhealthy; when Neo4j or ephemeral `REDIS_URL` cache is unreachable, `readyz` returns **`200 OK`** with `{ "status": "degraded", "degradation_tier": "bm25", "checks": { ... } }` so Kubernetes keeps `rag-api` pods routable and `bm25` degradation remains active. `metrics` exposes Prometheus text format on the internal network only.

## 5.5 Error envelope (RFC 9457)

All non-2xx responses — and the SSE `error` event — carry `Content-Type: application/problem+json`
and a **problem details** object as defined by [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457). The required members are `type`, `title`, `status`, `detail`, and extension members are namespaced by convention:

```json
{
  "type": "https://errors.aegisgraph.internal/sql-policy-violation",
  "title": "Generated query was blocked by policy",
  "status": 422,
  "detail": "The generated statement attempted DDL and was rejected before execution.",
  "instance": "/v1/chat/sessions/8f2c/query",
  "trace_id": "4bf92f3577b34da6a3ce929d0e0e4736",
  "code": "SQL_POLICY_VIOLATION",
  "retryable": false
}
```

| Member | Required | Meaning |
| :--- | :--- | :--- |
| `type` | yes | URI identifying the problem class; a stable, dereferenceable documentation link |
| `title` | yes | Short, human-readable, stable per `type` |
| `status` | yes | Mirrors the HTTP status code |
| `detail` | yes | Instance-specific explanation, safe to show a user — never a stack trace |
| `instance` | yes | The request path (plus query if needed) |
| `trace_id` | yes | Canonical W3C 32-hex `trace_id` shared across HTTP, Application Logs, `security_audit_logs`, OTel, and Langfuse ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)) |
| `code` | yes | Machine-readable enum, see §5.6 |
| `retryable` | yes | Whether the client may safely retry the identical request |
| `errors[]` | optional | Field-level validation problems: `{ "pointer": "/document_ids/0", "detail": "..." }` |

## 5.6 Error code registry

| `code` | HTTP | Meaning | Retryable |
| :--- | :--- | :--- | :--- |
| `MALFORMED_REQUEST` | 400 | Body or query could not be parsed | no |
| `UNAUTHENTICATED` | 401 | Missing, expired, or unverifiable JWT | after re-auth |
| `INVALID_CREDENTIALS` | 401 | Generic login failure (invalid tenant, email, password, inactive, suspended, or locked account; anti-enumeration) | no |
| `TOKEN_REVOKED` | 401 | Access JWT `jti`/epoch revoked or refresh token family invalidated on reuse | after re-auth |
| `ROLE_FORBIDDEN` | 403 | Principal lacks the required canonical Tenant Role | no |
| `AUTH_MODE_FORBIDDEN` | 403 | Requested auth flow disabled by `tenant_settings.auth_mode` (e.g., local login under `oidc_only`) | no |
| `PASSWORD_ROTATION_REQUIRED` | 403 | Account has `must_rotate_password = true`; only `/password/change`, `/me`, `/refresh`, `/logout`, and `/logout-all` are permitted | no |
| `ORIGIN_FORBIDDEN` | 403 | Missing or disallowed `Origin` header on cookie-authenticated auth mutation | no |
| `OWNERSHIP_REQUIRED` | 403 | Action requires **Document Owner**, document `write`/`admin`, or `tenant_admin` (returned only when caller already holds effective `read` on the document) | no |
| `SECTION_DENY_DOWNLOAD_BLOCKED` | 403 | Caller matches an active section-level `deny` on the document; raw file download is blocked | no |
| `TENANT_SUSPENDED` | 403 | Tenant status is `suspended`; authenticated access is blocked until reactivated via `aegis-admin` | no |
| `DOCUMENT_NOT_FOUND` | 404 | Unknown or not visible to this principal (deliberately indistinguishable, including cross-tenant IDs and unreadable documents) | no |
| `EVIDENCE_NOT_FOUND` | 404 | Evidence id unknown, expired, or caller lacks `read` on any referenced source document or section | no |
| `SESSION_NOT_FOUND` | 404 | Chat session unknown or owned by another principal | no |
| `RESOURCE_NOT_FOUND` | 404 | Batch, principal, group, invitation, ACL, section, glossary, DSAR job, or feedback resource not found in tenant | no |
| `NOT_ACCEPTABLE` | 406 | Unsupported `Accept` header (e.g., non-SSE request to `/query`) | no |
| `IDEMPOTENCY_CONFLICT` | 409 | Same `Idempotency-Key` with a different body | no |
| `CONFLICT` | 409 | Duplicate email/group/URI, cyclic group membership, invalid state transition, or unconfirmed `deny`-group removal | no |
| `LAST_ADMIN_PROTECTED` | 409 | Cannot deactivate or demote the last permanent active `tenant_admin` (`is_break_glass = false`) in a tenant | no |
| `SECTION_DENY_REVIEW_REQUIRED` | 409 | New document version (`v2`) has unmatched `v1` section-level `deny` `section_path`s and awaits review before promotion | no |
| `TARGET_DENIED` | 409 | Ownership transfer target matches an active `effect = 'deny'` ACL on the document (direct or via group) | no |
| `SSE_STREAM_EXPIRED` | 410 / SSE `error` | Requested `Last-Event-ID` replay stream has expired (`> 300 s` TTL) or does not exist | no |
| `PAYLOAD_TOO_LARGE` | 413 | Upload or decompressed size exceeds the ceiling | no |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | Content type not in the parser allowlist | no |
| `VALIDATION_ERROR` | 422 (or 400 on `?thread_id` mismatch) | Semantic/schema validation error (e.g., invalid SSRF URL, `private` + `initial_grants`, break-glass demotion, or field constraint; details in `errors[]`) | no |
| `INVITATION_INVALID` | 422 | Invitation or password reset token is expired, consumed, or revoked | no |
| `PASSWORD_POLICY_VIOLATION` | 422 | Password violates minimum length or common-password denylist | no |
| `MALWARE_DETECTED` | 422 | ClamAV verdict; object quarantined and never parsed | no |
| `DECOMPRESSION_LIMIT` | 422 | ZIP/XML expansion ratio exceeded | no |
| `SQL_POLICY_VIOLATION` | 422 | Generated SQL rejected by the AST allowlist | no |
| `TABLE_TOO_LARGE` | 422 | Parquet table exceeds DuckDB per-table memory cap | no |
| `RATE_LIMITED` | 429 | Tenant TPM/RPM or pre-auth IP rate limit exhausted; `Retry-After` present | yes, after `Retry-After` |
| `BUDGET_EXCEEDED` | 429 | Per-request iteration/token ceiling reached | no |
| `DEGRADED_SERVICE` | 503 | Critical dependency unavailable (e.g., `REDIS_AUTH_URL` fail-closed outage) or circuit-broken | yes, with backoff |
| `ALL_TIERS_UNAVAILABLE` | 503 | The degradation ladder is exhausted | yes, with backoff |
| `INTERNAL` | 500 | Unexpected server fault; `trace_id` is mandatory | yes |

`422` is used for "well-formed but refused"; a refusal that a user can act on must never be a
`500`.

## 5.7 Versioning and deprecation

* The path segment (`/v1`) is the major version. A breaking change requires a new segment;
  additive, optional fields do not.
* Response payloads may gain fields at any time. Clients must ignore unknown fields and must treat
  an unknown enum value as the documented safe default (`pending` for status,
  `all_tiers_unavailable` is not a default — it is an error).
* Deprecation: a `Deprecation` header plus a `Sunset` date (RFC 8594) is sent for at least 90 days
  before removal, and the change is announced in [CHANGELOG.md](../CHANGELOG.md).
* Idempotency keys are retained for 24 hours; replay outside that window is a new request.





