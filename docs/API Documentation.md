> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-API-005 (5 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-27 · **Index:** [docs/README.md](README.md)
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
  | `Authorization: Bearer {jwt}` | every authenticated request | Always an AegisGraph-minted asymmetric JWT (`EdDSA`/`RS256`, rotated via `kid`); claims `sub`, `tenant_id`, `role`, `jti`, `sid`, `auth_method`; checked fail-closed against `REDIS_AUTH_URL` revocation state ([ADR-0012](adr/0012-identity-authentication-and-access-control.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)). OIDC IdP tokens are exchanged once at `/v1/auth/oidc/{tenant_slug}/callback`. |
  | `Origin` | cookie-authenticated `/v1/auth/refresh`, `/v1/auth/logout`, `/v1/auth/logout-all` | Fail-closed CSRF defense: must be present and match `CORS_ALLOWED_ORIGINS` (`403 ORIGIN_FORBIDDEN` if missing or mismatched) |
  | `X-Aegis-Client-Mode: token` | optional on `/v1/auth/login` & `/v1/auth/refresh` | Opts non-browser API/CLI clients into JSON `refresh_token` body delivery (omits `Set-Cookie`). Default browser mode sets `HttpOnly; Secure; SameSite=Lax` cookie and **omits** `refresh_token` from JSON |
  | `Idempotency-Key: {uuid}` | `POST /v1/batches`, `POST /v1/documents/presign` | Retained 24 h (in `batches.idempotency_expires_at` / Redis `idemp:{tenant_id}:{key}`); replay returns original result with `Idempotent-Replayed: true`; different body returns `409 IDEMPOTENCY_CONFLICT` |
  | `Last-Event-ID` | SSE reconnect | Format `{turn_id}:{seq}`; resumes an interrupted stream after the last delivered `seq` |
  | `Accept: text/event-stream` | query endpoint | Selects streaming mode (non-SSE `Accept` returns `406`) |

* **Security invariant:** `tenant_id`, `user_principal_id`, canonical `role`, and `effective_principal_ids` are resolved strictly from verified, unrevoked JWT claims and PostgreSQL `principal_memberships` into a frozen server-side `SecurityContext`. They are never read from a request body, header, or query parameter. (I-1 in [SECURITY.md](../SECURITY.md).)
* **Pre-auth opaque token format:** Opaque tokens accepted before authentication (`refresh_token`, `invite_token`, `reset_token`) carry a non-secret tenant routing prefix (`ag_rt_<tenant_id_hex>_<secret>`, `ag_inv_<tenant_id_hex>_<secret>`, `ag_rst_<tenant_id_hex>_<secret>`) so `rag-api` sets `SET LOCAL app.current_tenant_id` before validating `SHA-256(full_token)` under PostgreSQL RLS with zero `BYPASSRLS` ([ADR-0012](adr/0012-identity-authentication-and-access-control.md)).
* **Role & access matrix:** Canonical endpoint permissions per **Tenant Role** (`viewer`, `analyst`, `tenant_admin`), **Document Owner**, and document collaborator are owned by [auth-and-access-control.md](auth-and-access-control.md) §3–4.
* **Identifier naming:** `document_id` and `session_id` are the canonical names, matching
  [Database Design.md](Database%20Design.md) ([ADR-0003](adr/0003-schema-of-record.md)).
  `thread_id` is a LangGraph checkpoint concept and is a 1:1 alias of `session_id`; both are
  accepted on query paths, and `session_id` is what appears in responses.
* **Trace correlation:** every response carries `X-Trace-Id` (canonical 32-hex W3C Trace Context `trace_id`) and `traceparent`. `rag-api` mints a fresh `trace_id` at the API edge and ignores untrusted client-supplied `traceparent` headers unless `LOG_TRUST_TRACEPARENT=true` behind a trusted ingress ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)).
* **Rate limits:** every response carries `RateLimit-Limit`, `RateLimit-Remaining`,
  `RateLimit-Reset`; exceeding a tenant TPM/RPM budget returns `429` with `Retry-After`.

## 5.2 Endpoint summary

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/v1/auth/discovery` | Public tenant auth discovery (`?tenant_slug=`; uniform generic fallback on unknown slug) |
| `POST` | `/v1/auth/login` | Local email/password login (`(tenant_slug, email, password)`) → access JWT + rotating refresh session |
| `POST` | `/v1/auth/break-glass/login` | Dedicated time-boxed break-glass `tenant_admin` login (`auth_method = "break_glass"`, 1 h non-renewable, uniform `401` on failure) |
| `POST` | `/v1/auth/register` | Complete invite-only user registration (`invite_token`, `display_name`, `password`) |
| `POST` | `/v1/auth/refresh` | Rotate refresh token and mint fresh access JWT (reuse revokes entire `family_id`) |
| `POST` | `/v1/auth/logout` | Revoke current `auth_sessions` row and immediately revoke access JWT `jti` in `REDIS_AUTH_URL` |
| `POST` | `/v1/auth/logout-all` | Revoke all caller sessions and bump `REDIS_AUTH_URL` `revoked_before` timestamp |
| `GET` | `/v1/auth/me` | Return authenticated caller's profile, canonical `role`, `groups`, and `auth_method` |
| `POST` | `/v1/auth/password/change` | Change local password (clears `must_rotate_password`, revokes all other active sessions) |
| `POST` | `/v1/auth/password/reset-request` | Anti-enumeration `202` request delivering a single-use 1 h reset token via transactional email adapter |
| `POST` | `/v1/auth/password/reset-confirm` | Consume `reset_token`, set new Argon2id password, and revoke all sessions |
| `GET` | `/v1/auth/oidc/{tenant_slug}/login` | Initiate OIDC Authorization Code + PKCE redirect (binds `state`/`nonce`/`code_verifier` in `REDIS_AUTH_URL`) |
| `GET` | `/v1/auth/oidc/{tenant_slug}/callback` | Complete OIDC callback, optional JIT sync, mint AegisGraph JWT/cookie, and `302` redirect to `FRONTEND_APP_URL` |
| `POST` | `/v1/documents/presign` | Tenant-scoped 5-minute presigned S3 PUT URL with enforced `Content-Length` bounds |
| `GET` | `/v1/documents` | List documents readable by caller (paginated), filterable by status, batch, and ownership |
| `GET` | `/v1/documents/{document_id}` | Fetch metadata and version summary for a readable document (`404 DOCUMENT_NOT_FOUND` otherwise) |
| `PATCH` | `/v1/documents/{document_id}/accessibility` | Change document `accessibility` (`private` \| `restricted` \| `tenant`; emits `ACL_CHANGED`) |
| `PATCH` | `/v1/documents/{document_id}/owner` | Transfer `owner_principal_id` to an active user in the same tenant (emits `ACL_CHANGED`) |
| `GET` | `/v1/documents/{document_id}/acls` | List `resource_acls` for a document and its sections (Owner, doc `admin`, or `tenant_admin`) |
| `PUT` | `/v1/documents/{document_id}/acls` | Upsert allow/deny document or section ACL grants (`ACL_CHANGED` outbox event) |
| `DELETE` | `/v1/documents/{document_id}/acls/{acl_id}` | Revoke a document or section ACL entry (`ACL_CHANGED` outbox event) |
| `POST` | `/v1/documents/{document_id}/reindex` | Re-enqueue indexing for an active document |
| `DELETE` | `/v1/documents/{document_id}` | Soft-delete (immediate access removal + 30-day restore grace; [ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)) |
| `POST` | `/v1/batches` | Register uploaded objects and enqueue an ingestion batch |
| `GET` | `/v1/batches` | List batches (paginated) |
| `GET` | `/v1/batches/{batch_id}` | Poll batch progress and per-file status |
| `POST` | `/v1/chat/sessions` | Create a session (a thread) |
| `GET` | `/v1/chat/sessions` | List the caller's sessions |
| `GET` | `/v1/chat/sessions/{session_id}` | Fetch session metadata and turn history |
| `DELETE` | `/v1/chat/sessions/{session_id}` | Delete a session and purge its LangGraph checkpoints |
| `POST` | `/v1/chat/sessions/{session_id}/query` | Execute hybrid Q&A over SSE |
| `GET` | `/v1/evidence/{evidence_id}` | Fetch the verified payload for one citation (global UUID) |
| `POST` | `/v1/feedback` | Submit granular user feedback on a turn or claim |
| `POST` | `/v1/admin/invitations` | Create a single-use 72 h user invitation (`tenant_admin` only) |
| `GET` | `/v1/admin/invitations` | List tenant invitations (paginated; `tenant_admin` only) |
| `DELETE` | `/v1/admin/invitations/{invitation_id}` | Revoke a pending invitation (`tenant_admin` only) |
| `GET` | `/v1/admin/users` | List tenant user principals, roles, active state, and owned-doc counts (`tenant_admin` only) |
| `PATCH` | `/v1/admin/users/{principal_id}` | Update a user's `tenant_role` or `is_active` (last-admin protected; `tenant_admin` only) |
| `POST` | `/v1/admin/users/{principal_id}/reset-password` | Issue an admin-initiated 1 h password reset token (`tenant_admin` only) |
| `POST` | `/v1/admin/users/{principal_id}/revoke-sessions` | Immediately revoke all sessions and active JWTs for a user (`tenant_admin` only) |
| `GET` | `/v1/admin/groups` | List tenant-managed ACL groups (`tenant_admin` only) |
| `POST` | `/v1/admin/groups` | Create a tenant ACL group (`tenant_admin` only) |
| `PATCH` | `/v1/admin/groups/{group_id}` | Rename or toggle a tenant ACL group (`tenant_admin` only) |
| `DELETE` | `/v1/admin/groups/{group_id}` | Delete a tenant ACL group (`ACL_CHANGED` outbox event; `tenant_admin` only) |
| `PUT` | `/v1/admin/groups/{group_id}/members/{principal_id}` | Add a user principal to a group (`ACL_CHANGED` outbox event; `tenant_admin` only) |
| `DELETE` | `/v1/admin/groups/{group_id}/members/{principal_id}` | Remove a user principal from a group (`ACL_CHANGED` outbox event; `tenant_admin` only) |
| `GET` | `/v1/admin/documents` | Metadata-only tenant document inventory (no chunk/content text; `tenant_admin` only) |
| `GET` | `/v1/admin/acls` | Tenant-wide `resource_acls` governance listing (paginated; `tenant_admin` only) |
| `GET` | `/v1/admin/auth-provider` | Inspect tenant `auth_mode` and OIDC provider metadata (secrets redacted; `tenant_admin` only) |
| `PUT` | `/v1/admin/auth-provider` | Configure tenant `auth_mode` and OIDC IdP settings (`tenant_admin` only) |
| `GET` | `/v1/admin/audit-logs` | Paginated read-only view of tenant `security_audit_logs` (`tenant_admin` only) |
| `PATCH` | `/v1/admin/feedback/{feedback_id}` | Triage user feedback (`reviewed`, `promoted_to_eval`, `dismissed`; `tenant_admin` only) |
| `GET` | `/v1/admin/entities/review` | List borderline entity-resolution candidates (paginated; `tenant_admin` only) |
| `POST` | `/v1/admin/entities/resolve` | Approve or reject a merge; add a tenant glossary synonym (`tenant_admin` only) |
| `POST` | `/v1/admin/dsar/export` | Export a data subject's profile, turns, claims, citations, and feedback (`tenant_admin` only) |
| `POST` | `/v1/admin/dsar/erase` | Execute formal GDPR tombstone (single doc) or tenant-wide crypto-erasure (`tenant_admin` only) |
| `GET` | `/v1/healthz` | Liveness (no auth, no datastore call) |
| `GET` | `/v1/readyz` | Readiness (checks Postgres, Neo4j, Redis) |
| `GET` | `/v1/metrics` | Prometheus scrape (internal network only) |

## 5.3 Pagination

Every collection endpoint accepts `?limit=` (default 50, max 200) and `?cursor=<opaque>`, and
returns `{ "items": [...], "next_cursor": "<opaque>|null" }`. Cursors are **stable**: they
encode the last sort key, not an offset, so concurrent inserts do not duplicate or skip rows.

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

On `POST /v1/auth/login`: invalid tenant slug, unknown email, wrong password, inactive user, suspended tenant, or locked account **all** return identical `401 INVALID_CREDENTIALS` responses. When `tenant_settings.auth_mode = 'oidc_only'`, `POST /v1/auth/login` unconditionally returns `403 AUTH_MODE_FORBIDDEN` for every email.

On `POST /v1/auth/break-glass/login`: authenticates operator-flagged break-glass `tenant_admin` accounts (`is_break_glass = true` and `break_glass_expires_at > now()`) under `oidc_only` or `hybrid` modes. Returns uniform `401 INVALID_CREDENTIALS` on any failure, issues a non-renewable 1-hour access JWT (`expires_in_seconds: 3600`, no refresh cookie or `refresh_token`), and writes `auth.break_glass.used` to `security_audit_logs`.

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

- **`POST /v1/auth/refresh`:** Browser clients send the `HttpOnly` cookie plus required `Origin` header (fail-closed `403 ORIGIN_FORBIDDEN` if absent/mismatched) and receive a rotated `Set-Cookie` + fresh JSON `access_token` (without `refresh_token` in JSON). Non-browser clients send `X-Aegis-Client-Mode: token` + `{ "refresh_token": "ag_rt_..." }`. Replaying an already-rotated token revokes the entire `family_id`, bumps `REDIS_AUTH_URL` `revoked_before`, writes `auth.session.reuse_detected` to `security_audit_logs`, and returns `401 TOKEN_REVOKED`.
- **`POST /v1/auth/logout`:** Accepts authenticated Bearer + cookie, or cookie + valid `Origin` even after access JWT expiry. Commits `auth_sessions.revoked_at`, records access JWT `jti` (if present) in `REDIS_AUTH_URL` `auth:revoked:jti:{jti}`, clears the cookie, logs `auth.logout`, and returns `204 No Content`.
- **`POST /v1/auth/logout-all`:** Requires authenticated Bearer (plus valid `Origin` if cookie-bearing). Revokes all active `auth_sessions` for the caller, sets `REDIS_AUTH_URL` `auth:revoked:principal:{tenant_id}:{principal_id}` to `now()`, clears the cookie, logs `auth.logout_all`, and returns `204 No Content`.
- **`GET /v1/auth/me`:** Returns `200 OK` `{ "principal_id", "tenant_id", "display_name", "email", "role", "groups": [{ "group_id", "display_name" }], "auth_method", "must_rotate_password" }`.
- **`POST /v1/auth/password/change`:** Request `{ "current_password", "new_password" }`; updates Argon2id hash, clears `must_rotate_password`, revokes all other sessions, and returns `204 No Content`.
- **`POST /v1/auth/password/reset-request` & `reset-confirm`:** `reset-request` accepts `{ "tenant_slug", "email" }`, dispatches a single-use 1 h `ag_rst_*` link via the transactional email adapter (`packages/core/notifications/email.py`), and always returns `202 Accepted`. `reset-confirm` accepts `{ "reset_token": "ag_rst_...", "new_password" }`, updates `local_credentials.password_hash`, clears `must_rotate_password`, revokes all active sessions + bumps `REDIS_AUTH_URL` `revoked_before`, and returns `204 No Content`.
- **`GET /v1/auth/oidc/{tenant_slug}/login` & `callback`:** `login` generates `state`, `nonce`, and PKCE `code_verifier`, stores them in `REDIS_AUTH_URL` (`auth:oidc_state:{state}`, 5 min TTL) bound to an `HttpOnly` state cookie, and returns `302` to the SSRF-validated IdP. `callback` verifies `state`/cookie/`nonce`/PKCE, runs optional JIT sync (`email_verified == true` required for linking; never auto-links to a local `tenant_admin`; emits `ACL_CHANGED` on group change), sets the `HttpOnly` refresh cookie, and returns `302` to an allowlisted `FRONTEND_APP_URL` path.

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

Supply `document_id` when uploading a new revision (`v2`) of an existing document (requires **Document Owner**, document `write`/`admin` permission, or `tenant_admin`; `v2` presigns reject `accessibility`/`initial_grants` changes unless caller holds Owner, `admin`, or `tenant_admin`); omit it (or pass `null`) to allocate a new `document_id` in `status = "draft"` owned by the caller (`created_by_principal_id = owner_principal_id = ctx.user_principal_id`, `document_versions.content_sha256 = NULL` until quarantine computes it). `accessibility` defaults to `"private"` when omitted. `size_bytes` is validated against `QUARANTINE_MAX_UPLOAD_BYTES` at presign (`413 PAYLOAD_TOO_LARGE`) and enforced directly on the presigned S3 upload via signed `Content-Length` bounds as well as at quarantine. If ingestion detects a `content_sha256` matching a soft-deleted document inside the 30-day grace window ([ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)), the existing document re-activates only when the caller is authorized on it; otherwise a fresh caller-owned `document_id` reuses tenant-scoped `artifact_cache` blocks without inheriting prior ACLs or metadata.

### Document listing, inspection, deletion, ownership & accessibility endpoints

- **`GET /v1/documents` & `GET /v1/documents/{document_id}`:** Paginated list or single-document metadata + current `version_id` summary for caller-readable documents (`404 DOCUMENT_NOT_FOUND` if unknown or unauthorized).
- **`DELETE /v1/documents/{document_id}`:** Soft-deletes the document (`status = "deleted"`, `deleted_at = now()`, immediately emits `DOC_DELETED` to retract Neo4j projections and bump `corpus_epoch`, retaining S3/`artifact_cache` for 30 days per [ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)); returns `204 No Content`.
- **`PATCH /v1/documents/{document_id}/accessibility`:** Request `{ "accessibility": "private" | "restricted" | "tenant" }`; returns `200 OK` with updated metadata. Allowed for **Document Owner**, document `admin`, or `tenant_admin`; writes `ACL_CHANGED` in `transactional_outbox` and `document.accessibility.changed` in `security_audit_logs`.
- **`PATCH /v1/documents/{document_id}/owner`:** Request `{ "new_owner_principal_id": "uuid" }`; returns `200 OK`. Allowed for current **Document Owner** or `tenant_admin`; target must be an active user principal in the same tenant; writes `ACL_CHANGED` and `document.owner.transferred` (and notifies the prior owner when performed by a `tenant_admin` on a `private` document).
- **`GET /v1/documents/{document_id}/acls`, `PUT /v1/documents/{document_id}/acls`, `DELETE /v1/documents/{document_id}/acls/{acl_id}`:** List (`{ "items": [...], "next_cursor" }`), upsert (`{ "grants": [{ "principal_id", "section_id": null, "permission": "read" | "write" | "admin", "effect": "allow" | "deny", "expires_at": null }] }` → `200 OK`), or revoke (`204 No Content`) document/section ACL entries (`section_id` constrained to `permission = "read"`). Emits `ACL_CHANGED` and logs to `security_audit_logs`.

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
  "tenant_glossary_id": null
}
```

Response `202 Accepted`:

```json
{ "batch_id": "7c2e...", "status": "queued", "accepted": 1, "rejected": 0 }
```

`GET /v1/batches` returns `{ "items": [{ "batch_id", "status", "item_count", "created_at", "completed_at" }], "next_cursor" }` scoped to the caller's own batches (`analyst`) or all tenant batches (`tenant_admin`).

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

`ingestion_status` ∈ `pending | quarantine_passed | quarantined | parsing | embedding | indexed | failed | superseded`
(see [Database Design.md](Database%20Design.md) §9; `quarantined` denotes a security-rejected upload). A client must treat an unknown value as `pending`.

### GET /v1/evidence/{evidence_id}

Returns the verification payload behind one citation. `evidence_id` is a globally unique UUID in
`evidence_items` and is only readable by a principal authorized for the underlying document.

```json
{
  "evidence_id": "c7f1a410-8a1e-4b3b-92c0-9d0e1a2b3c4d",
  "display_label": "E2",
  "type": "pdf_passage",
  "document_id": "2c8a91ef-...",
  "version_id": "1b9d...",
  "page_number": 7,
  "bbox": [72.4, 310.2, 512.0, 348.8],
  "anchor_quote": "Quarterly SLA penalties shall not exceed $40,000 effective Jan 1, 2026.",
  "nli_score": 0.98
}
```

`type` ∈ `pdf_passage | image_region | sql | graph_path`. A `sql` payload carries `safe_sql` and
the returned `rows`; a `graph_path` payload carries `subgraph.nodes` and `subgraph.edges`.

### Chat sessions & POST /v1/chat/sessions/{session_id}/query

- **`POST /v1/chat/sessions`:** Request `{ "title"?: "Q3 Vendor SLA Review" }` → `201 Created` `{ "session_id", "title", "created_at" }` owned by `ctx.user_principal_id`.
- **`GET /v1/chat/sessions` & `GET /v1/chat/sessions/{session_id}`:** Paginated list of the caller's own sessions, or single session metadata + ordered `turns[]` (`404 SESSION_NOT_FOUND` if unknown or owned by another user).
- **`DELETE /v1/chat/sessions/{session_id}`:** Deletes the caller's session and purges its LangGraph checkpoints; returns `204 No Content`.
- **`POST /v1/chat/sessions/{session_id}/query`:** Accepts optional alias query param `?thread_id=` matching `session_id` (canonical path uses `session_id`). Verifies `qa_sessions.user_principal_id == ctx.user_principal_id` before loading checkpoints.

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
    {"text":"Apex Logistics accrued $42,500 in Q3 SLA penalties [E1].","evidence_ids":["a11b2c3d-0001-4000-8000-000000000001"],"nli_score":0.99},
    {"text":"This exceeds the $40,000 quarterly cap in the 2026 addendum by $2,500 [E1][E2].","evidence_ids":["a11b2c3d-0001-4000-8000-000000000001","c7f1a410-8a1e-4b3b-92c0-9d0e1a2b3c4d"],"nli_score":0.96}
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
| Resume | SSE frames are buffered in a tenant-scoped Redis Cache Stream (`sse:{tenant_id}:{session_id}:{turn_id}`, `300 s` TTL). On reconnect the client sends `Last-Event-ID: {turn_id}:{seq}`; after `SecurityContext` + session-owner verification, the server replays events with a greater `seq`, or emits `error` (`retryable: true`) if expired. |
| Error mid-stream | `event: error` with the RFC 9457 problem-details body below, then the stream closes. A stream that dies without `done` or `error` is a client-visible failure. |

A citation's `evidence_id` is a globally unique UUID fetchable via `GET /v1/evidence/{evidence_id}`.

### Admin, feedback, health & governance endpoints

- **`POST /v1/admin/invitations` & `GET/DELETE /v1/admin/invitations`:** (`tenant_admin` only) Request `{ "email", "invited_role": "tenant_admin" | "analyst" | "viewer", "initial_group_ids": [] }`; response `201 Created` returns `{ "invitation_id", "invite_token", "expires_at" }` (token returned once at creation and stored SHA-256 hashed; expired prior pending invitations for the same email are automatically revoked before insert). `DELETE` returns `204 No Content`.
- **`GET /v1/admin/users` & `PATCH /v1/admin/users/{principal_id}`:** (`tenant_admin` only) `PATCH` accepts `{ "tenant_role"?, "is_active"? }`. Rejects deactivating or demoting the last active `tenant_admin` with `409 LAST_ADMIN_PROTECTED`. Deactivation revokes all `auth_sessions`, bumps `REDIS_AUTH_URL` `revoked_before`, preserves owned documents and collaborator ACLs, and returns `{ "principal_id", "is_active": false, "owned_document_count", "owned_private_document_count" }`.
- **`POST /v1/admin/users/{principal_id}/reset-password` & `revoke-sessions`:** (`tenant_admin` only) `reset-password` returns `201 Created` `{ "reset_token", "expires_at", "delivered_via_email": true | false }` (and dispatches via email adapter if configured); `revoke-sessions` returns `204 No Content`.
- **`GET/POST/PATCH/DELETE /v1/admin/groups` & `PUT/DELETE /v1/admin/groups/{group_id}/members/{principal_id}`:** (`tenant_admin` only) `POST` `{ "display_name" }` → `201 Created`; `PATCH` `{ "display_name"?, "is_active"? }` → `200 OK`; `DELETE` → `204 No Content`; `PUT/DELETE .../members/{principal_id}` rejects group cycles (`409 CONFLICT`) and returns `204 No Content`. Group toggle/deletion and membership edits emit `ACL_CHANGED` in `transactional_outbox`.
- **`GET /v1/admin/documents` & `GET /v1/admin/acls`:** (`tenant_admin` only) Paginated metadata-only tenant document inventory (`document_id`, `title`, `owner_principal_id`, `accessibility`, `status`, `created_at` — zero C2 chunk/passage text) and tenant-wide ACL listing.
- **`GET/PUT /v1/admin/auth-provider`:** (`tenant_admin` only) `PUT` accepts `{ "auth_mode", "oidc"?: { "issuer", "audience", "jwks_url", "client_id", "client_secret"?, "role_claim_path", "group_claim_path", "role_mapping_jsonb", "jit_provisioning_enabled", "is_enabled" } }` → `200 OK` (redacting `client_secret`). Rejects `issuer`/`jwks_url` resolving to RFC1918, loopback, or cloud metadata IPs (`422 VALIDATION_ERROR`).
- **`GET /v1/admin/audit-logs`:** (`tenant_admin` only) Paginated, read-only query over tenant-RLS `security_audit_logs` filterable by `action`, `user_principal_id`, `trace_id`, and `from`/`to` timestamps.
- **`PATCH /v1/admin/feedback/{feedback_id}`:** (`tenant_admin` only) Request `{ "triage_status": "reviewed" | "promoted_to_eval" | "dismissed" }`; returns `200 OK`.
- **`GET /v1/admin/entities/review`:** Returns `{ "items": [{ "candidate_id", "source_entity_id", "source_name", "target_entity_id", "target_name", "entity_type", "similarity_score", "status" }], "next_cursor" }`.
- **`POST /v1/admin/entities/resolve`:** Request `{ "candidate_id", "decision": "approve" | "reject", "synonym_alias": "..." }`; response `200 OK` `{ "candidate_id", "status", "merged_entity_id" }`.
- **`POST /v1/feedback`:** Request `{ "turn_id", "claim_id": null, "feedback_type": "accurate" | "inaccurate" | "unsupported_claim" | "wrong_source" | "missed_conflict" | "unnecessary_refusal", "comment": "..." }`; returns `201 Created`.
- **`POST /v1/documents/{document_id}/reindex`:** Enqueues re-indexing of the current version and returns `202 Accepted`.
- **`POST /v1/admin/dsar/export` & `POST /v1/admin/dsar/erase`:** `export` accepts `{ "subject_principal_id" }` → `202 Accepted` `{ "job_id", "status" }`; `erase` accepts `{ "scope": "document" | "user" | "tenant", "target_id", "ticket_id" }` → `202 Accepted` `{ "job_id", "status" }` ([DATA-PRIVACY.md](DATA-PRIVACY.md) §4–5).
- **`GET /v1/healthz`, `GET /v1/readyz`, `GET /v1/metrics`:** `healthz` returns `200 OK` `{ "status": "ok" }` with no datastore calls; `readyz` checks Postgres, Neo4j, Redis Cache, `REDIS_AUTH_URL`, and `rag-ml-inference` (`200 OK` or `503 DEGRADED_SERVICE`); `metrics` exposes Prometheus text format on the internal network only.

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
| `PASSWORD_ROTATION_REQUIRED` | 403 | Account has `must_rotate_password = true`; only `POST /v1/auth/password/change` is permitted | no |
| `ORIGIN_FORBIDDEN` | 403 | Missing or disallowed `Origin` header on cookie-authenticated auth mutation | no |
| `OWNERSHIP_REQUIRED` | 403 | Action requires **Document Owner**, document `write`/`admin`, or `tenant_admin` | no |
| `DOCUMENT_NOT_FOUND` | 404 | Unknown or not visible to this principal (deliberately indistinguishable, including cross-tenant IDs) | no |
| `EVIDENCE_NOT_FOUND` | 404 | Evidence id unknown, expired, or not authorized | no |
| `SESSION_NOT_FOUND` | 404 | Chat session unknown or owned by another principal | no |
| `RESOURCE_NOT_FOUND` | 404 | Batch, principal, group, invitation, ACL, or feedback resource not found in tenant | no |
| `NOT_ACCEPTABLE` | 406 | Unsupported `Accept` header (e.g., non-SSE request to `/query`) | no |
| `IDEMPOTENCY_CONFLICT` | 409 | Same `Idempotency-Key` with a different body | no |
| `CONFLICT` | 409 | Duplicate email/group/URI or cyclic group membership | no |
| `LAST_ADMIN_PROTECTED` | 409 | Cannot deactivate or demote the last active `tenant_admin` in a tenant | no |
| `PAYLOAD_TOO_LARGE` | 413 | Upload or decompressed size exceeds the ceiling | no |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | Content type not in the parser allowlist | no |
| `VALIDATION_ERROR` | 422 | Semantic/schema validation error (e.g., invalid SSRF URL or field constraint; details in `errors[]`) | no |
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





