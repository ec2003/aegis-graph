> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-API-005 (5 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-13 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

# API Documentation

The HTTP and SSE contract. This document is the **owner** of every endpoint path, request and
response payload, SSE event name, and error code in the suite. A machine-readable `openapi.yaml`
is a tracked gap ([README.md](README.md) §6).

## 5.1 Conventions and authentication

* **Base URL:** `https://api.aegisgraph.internal` — the version segment is part of every path
  (`/v1/...`). Do **not** write the version twice; the v1.0 baseline listed a base URL ending in
  `/v1` *and* paths beginning `/v1`, which composed to `/v1/v1`.
* **Required headers:**

  | Header | When | Semantics |
  | :--- | :--- | :--- |
  | `Authorization: Bearer {jwt}` | every request | Signed by the IdP; claims `sub`, `tenant_id`, `roles` |
  | `Idempotency-Key: {uuid}` | `POST /batches`, `POST /documents/presign` | Replay returns the original result with `Idempotent-Replayed: true`; a different body under the same key returns `409` |
  | `Last-Event-ID` | SSE reconnect | Resumes an interrupted stream from the last delivered event |
  | `Accept: text/event-stream` | query endpoint | Selects streaming mode |

* **Security invariant:** `tenant_id` and `roles` are extracted strictly from verified JWT claims
  into a server-side `SecurityContext`. They are never read from a request body, header, or query
  parameter. (I-1 in [SECURITY.md](../SECURITY.md).)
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
| `POST` | `/v1/documents/presign` | Tenant-scoped 5-minute presigned S3 PUT URL (new doc or v2 revision) |
| `GET` | `/v1/documents` | List documents (paginated), filterable by status and batch |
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
| `GET` | `/v1/admin/acls` | List `resource_acls` for a document or section |
| `PUT` | `/v1/admin/acls` | Upsert allow/deny ACL grants (`ACL_CHANGED` outbox event) |
| `DELETE` | `/v1/admin/acls/{acl_id}` | Revoke an ACL entry (`ACL_CHANGED` outbox event) |
| `GET` | `/v1/admin/entities/review` | List borderline entity-resolution candidates (paginated) |
| `POST` | `/v1/admin/entities/resolve` | Approve or reject a merge; add a tenant glossary synonym |
| `POST` | `/v1/admin/dsar/export` | Export a data subject's turns, claims, citations, and feedback |
| `POST` | `/v1/admin/dsar/erase` | Execute formal GDPR tombstone (single doc) or tenant-wide crypto-erasure |
| `GET` | `/v1/healthz` | Liveness (no auth, no datastore call) |
| `GET` | `/v1/readyz` | Readiness (checks Postgres, Neo4j, Redis) |
| `GET` | `/v1/metrics` | Prometheus scrape (internal network only) |

## 5.3 Pagination

Every collection endpoint accepts `?limit=` (default 50, max 200) and `?cursor=<opaque>`, and
returns an opaque `next_cursor` that is `null` at the end. Cursors are **stable**: they encode the
last sort key, not an offset, so concurrent inserts do not duplicate or skip rows.

## 5.4 Core endpoint contracts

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
  "allowed_roles": ["finance_analyst", "tenant_admin"]
}
```

Response `201 Created`:

```json
{
  "document_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "version_id": "3f7a1c22-0d5e-4f2b-8f11-77a2b6c9e001",
  "upload_url": "https://s3.internal/aegis-store/tenants/...?X-Amz-Signature=...",
  "expires_in_seconds": 300
}
```

Supply `document_id` when uploading a new revision (`v2`) of an existing document; omit it (or pass `null`) to allocate a new `document_id` immediately in `status = "draft"` and convert `allowed_roles` into initial `resource_acls` rows. `size_bytes` is advisory; the authoritative limit is enforced at quarantine (`413`). If `POST /v1/batches` detects a `content_sha256` matching a soft-deleted document still inside the 30-day grace window ([ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)), the worker re-activates the document under the caller's verified ACLs and re-projects to Neo4j without re-running Docling/VLM extraction.

### POST /v1/batches

```json
{
  "document_ids": ["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"],
  "tenant_glossary_id": null
}
```

Response `202 Accepted`:

```json
{ "batch_id": "7c2e...", "status": "queued", "accepted": 1, "rejected": 0 }
```

### GET /v1/batches/{batch_id}

Per-file status uses exactly one vocabulary, owned by [Database Design.md](Database%20Design.md) §7:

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

### POST /v1/chat/sessions/{session_id}/query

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
event: status
data: {"seq":1,"step":"router","label":"Classified as multi-hop relational + tabular","elapsed_ms":210}

event: status
data: {"seq":2,"step":"tool_sql","label":"Queried Q3_Vendor_Invoices.xlsx (cache miss)","elapsed_ms":1140}

event: status
data: {"seq":3,"step":"nli_audit","label":"Verified 4 citations (nli_pass_rate 1.00)","elapsed_ms":3480}

event: evidence_trace
data: {
  "evidence_lookup": {
    "a11b2c3d-0001-4000-8000-000000000001": {"display_label":"E1","type":"sql","document_id":"9b1deb4d-...","safe_sql":"SELECT SUM(penalty_usd) FROM q3_invoices WHERE vendor = 'Apex Logistics' LIMIT 50","rows":[{"sum":42500}]},
    "c7f1a410-8a1e-4b3b-92c0-9d0e1a2b3c4d": {"display_label":"E2","type":"pdf_passage","document_id":"2c8a91ef-...","page_number":7,"bbox":[72.4,310.2,512.0,348.8],"anchor_quote":"Quarterly SLA penalties shall not exceed $40,000 effective Jan 1, 2026."}
  },
  "subgraph": {"nodes":["Apex Logistics","2026 SLA Addendum"],"edges":["GOVERNED_BY"]}
}

event: answer
data: {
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

event: done
data: {"trace_id":"4bf92f3577b34da6a3ce929d0e0e4736","total_ms":3620,"tokens_used":4180}
```

**SSE rules**

| Rule | Detail |
| :--- | :--- |
| Event vocabulary | Exactly `status`, `evidence_trace`, `answer`, `done`, `error`, and `ping`. `done` is always last on success. |
| Ordering | Every event carries a monotonic `seq`. A client must discard out-of-order events rather than render them. |
| `degradation_tier` | ∈ `none \| hybrid \| vector_bm25 \| bm25`. `none` means full hybrid retrieval succeeded. |
| Abstention & clarify | `out_of_domain` or insufficient evidence sets `abstained: true` with `missing_facts: [...]`. `clarify` returns `abstained: false` and `clarification_questions: [...]` with `sentences: []`. |
| Conflicts | Cross-document contradictions set `conflict_detected: true` and surface both dated sources in `sentences` rather than failing the request. |
| Keep-alive | A `ping` event is emitted every 15 s while the agent is thinking, so proxies do not close the stream. |
| Resume | SSE frames are buffered in a tenant-scoped Redis Stream (`300 s` TTL). On reconnect the client sends `Last-Event-ID`; after `SecurityContext` verification, the server replays events with a greater `seq`, or emits `error` (`retryable: true`) if expired. |
| Error mid-stream | `event: error` with the problem-details body below, then the stream closes. A stream that dies without `done` or `error` is a client-visible failure. |

A citation's `evidence_id` is a globally unique UUID fetchable via `GET /v1/evidence/{evidence_id}`.

### Admin, feedback & governance endpoints

- **`GET /v1/admin/entities/review`:** Returns `{ "items": [{ "candidate_id", "source_entity_id", "source_name", "target_entity_id", "target_name", "entity_type", "similarity_score", "status" }], "next_cursor" }`.
- **`POST /v1/admin/entities/resolve`:** Request `{ "candidate_id", "decision": "approve" | "reject", "synonym_alias": "..." }`; response `200 OK` `{ "candidate_id", "status", "merged_entity_id" }`.
- **`PUT /v1/admin/acls` & `DELETE /v1/admin/acls/{acl_id}`:** Upsert or revoke document/section `allow` or `deny` grants for a `principal_id`; emits `ACL_CHANGED` in `transactional_outbox`.
- **`POST /v1/feedback`:** Request `{ "turn_id", "claim_id": null, "feedback_type": "accurate" | "inaccurate" | "unsupported_claim" | "wrong_source" | "missed_conflict" | "unnecessary_refusal", "comment": "..." }`; returns `201 Created`.
- **`POST /v1/documents/{document_id}/reindex`:** Enqueues re-indexing of the current version and returns `202 Accepted`.
- **`POST /v1/admin/dsar/export` & `POST /v1/admin/dsar/erase`:** Initiates subject access export or formal GDPR erasure (single-document tombstoning or tenant-wide crypto-shredding per [DATA-PRIVACY.md](DATA-PRIVACY.md) §4–5).

## 5.5 Error envelope (RFC 9457)

All non-2xx responses — and the SSE `error` event — carry a **problem details** object as defined by
[RFC 9457](https://www.rfc-editor.org/rfc/rfc9457). The v1.0 baseline claimed 9457 conformance but
emitted `{"error":{"code","message",…}}`, which is not that format. The required members are
`type`, `title`, `status`, `detail`, and extension members are namespaced by convention:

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
| `TENANT_MISMATCH` | 403 | Token tenant does not match the addressed resource | no |
| `ROLE_FORBIDDEN` | 403 | Principal lacks the required role | no |
| `DOCUMENT_NOT_FOUND` | 404 | Unknown or not visible to this principal (deliberately indistinguishable) | no |
| `EVIDENCE_NOT_FOUND` | 404 | Evidence id unknown, expired, or not authorized | no |
| `IDEMPOTENCY_CONFLICT` | 409 | Same `Idempotency-Key` with a different body | no |
| `PAYLOAD_TOO_LARGE` | 413 | Upload or decompressed size exceeds the ceiling | no |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | Content type not in the parser allowlist | no |
| `MALWARE_DETECTED` | 422 | ClamAV verdict; object quarantined and never parsed | no |
| `DECOMPRESSION_LIMIT` | 422 | ZIP/XML expansion ratio exceeded | no |
| `SQL_POLICY_VIOLATION` | 422 | Generated SQL rejected by the AST allowlist | no |
| `TABLE_TOO_LARGE` | 422 | Parquet table exceeds DuckDB per-table memory cap | no |
| `EVIDENCE_INSUFFICIENT` | 422 | Request cannot be answered from the corpus; body carries `missing_facts` | no |
| `RATE_LIMITED` | 429 | Tenant TPM/RPM exhausted; `Retry-After` present | yes, after `Retry-After` |
| `BUDGET_EXCEEDED` | 429 | Per-request iteration/token ceiling reached | no |
| `DEGRADED_SERVICE` | 503 | A dependency is circuit-broken; response may still be usable at a lower `degradation_tier` | yes, with backoff |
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





