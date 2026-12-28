# Test Strategy

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Quality Engineering · **Last reviewed:** 2026-12-27

This document owns **how the system is tested**: the four CI tiers, the golden-set format, and
the local commands. Thresholds are owned by [SRS.md](SRS.md) NFR-02; the work packages that
build the suites are owned by [WBS.md](WBS.md) §5.1.

Nothing here runs yet — the repository has no code. This is the specification the scaffolding
must satisfy.

---

## 1. Four tiers

| Tier | Name | Trigger | Budget | Blocks merge |
| :--- | :--- | :--- | :--- | :--- |
| **1** | Fast unit + static | every PR | < 2 min | yes |
| **2** | Integration (Testcontainers) | PRs touching `api/`, `worker/`, `ml-inference/`, `core/db/`, `core/security/`, `core/retrievers/`, `core/cache/`, `core/observability/` | ~4 min | yes |
| **UI** | Frontend E2E + WCAG 2.1 AA (`Playwright` + `axe-core`) | PRs touching `apps/web/` | ~3 min | yes |
| **3** | Retrieval quality (Ragas smoke) | PRs touching `prompts/`, `core/agent/`, `core/retrievers/`, `worker/parsers/` | ~4 min | yes |
| **4** | Nightly exhaustive | nightly 02:00 UTC + pre-release | unbounded | release gate |

### Tier 1 — fast unit + static

Runs without any external service. **Every one of these is a security control, not just a test:**

| Suite | Asserts |
| :--- | :--- |
| **SQL AST guard** | Only a single `SELECT` survives; `INSERT/UPDATE/DELETE/COPY/ATTACH/INSTALL/PRAGMA`, `WITH RECURSIVE`, `range()`, `repeat()`, `read_csv`, and `glob` are rejected; `LIMIT` is enforced when absent; `TEMP TABLE` materialization validates tenant S3 prefixes and respects memory caps (`422 TABLE_TOO_LARGE` on overflow); `enable_external_access` is disabled before execution. |
| **Spotlighting** | Untrusted body evidence _and_ document metadata (titles, headings, table captions/headers, entity aliases, compressed summaries) are wrapped in a per-request nonce; a nonce from request A cannot escape a block in request B; injected `</untrusted_data>` text is neutralised. |
| **Output sanitiser & NLI/symbolic guard** | External URLs, Markdown image links, and unknown `evidence_id`s are stripped _after_ PII detokenization; DeBERTa NLI threshold (`>= 0.80`) triggers at most 1 revision retry then strips or abstains; cross-document contradictions set `conflict_detected = true`. |
| **SecurityContext** | The dataclass is frozen; `tenant_id`, `role`, and `effective_principal_ids` cannot be overridden by any request field; none appear in any LLM tool JSON schema. |
| **Auth, RBAC, CSRF & ownership** | Argon2id hashing and 12-char/denylist password policy enforced; routing-prefixed opaque tokens (`ag_rt_`/`ag_inv_`/`ag_rst_`) reject tampered tenant prefixes; refresh token reuse revokes the entire `family_id`; login and `POST /v1/auth/break-glass/login` return identical generic `401 INVALID_CREDENTIALS` across failure modes (`oidc_only` returns `403 AUTH_MODE_FORBIDDEN` unconditionally on `/login`); browser cookie responses omit `refresh_token` from JSON (returned only with `X-Aegis-Client-Mode: token`); missing/mismatched `Origin` on cookie `/refresh`, `/logout`, `/logout-all` returns `403 ORIGIN_FORBIDDEN`; `break_glass_expires_at` expiry blocks login; `PUT /v1/admin/auth-provider` rejects RFC1918/loopback/IMDS SSRF URLs; `DEV_SEED_ADMIN_ENABLED=true` fails startup outside `development`; canonical 3-role RBAC matrix denies unauthorized actions; last-admin guard returns `409 LAST_ADMIN_PROTECTED`; `tenant_admin` has zero silent read bypass on `private`/`restricted` documents; passwords, tokens, and emails never appear in Application Logs ([ADR-0012](adr/0012-identity-authentication-and-access-control.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)). |
| **Router, degradation & caching** | Adaptive router classifies all 6 `routed_intent` classes; Cypher/PPR timeout with healthy vector index yields `degradation_tier = vector_bm25`, while Neo4j circuit-breaker yields `bm25`; `_extract_strict_tokens` blocks numeric/entity semantic-cache collisions; Layer 2/4 keys include `effective_principal_scope_hash`. |
| **Agent ceilings & ZDR** | Iteration, token, and tool-call ceilings trip at exact bounds; mocked LLMGateway calls assert ZDR headers are always sent for ZDR/HIPAA tenants. |
| **Model pin validation** | An alias such as `gpt-4o` fails startup; a pinned snapshot passes ([ADR-0005](adr/0005-model-pinning-and-provider-policy.md)). |
| **Observability & redaction** | Synthetic C2/C3 canaries (chunk text, `user_query`, Bearer JWT, S3 presigned URL with `X-Amz-Signature`, SQL literal, email/SSN, filename) never survive `structlog`, third-party `stdlib` loggers, `Pydantic` errors, or Langfuse/OTel span redaction; raising `__repr__`/cyclic objects fail closed to `"[REDACTION_ERROR]"` and drop unredactable trace spans; `LOG_REDACTION_STRICT=true` raises on disallowed `aegis.*` keys; untrusted `traceparent` is ignored when `LOG_TRUST_TRACEPARENT=false`; canonical W3C 32-hex `trace_id` populates RFC 9457 errors and Langfuse spans ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)). |
| **Docs gate** | `pwsh -File scripts/check-docs.ps1` |
| **Static analysis** | `ruff`, `mypy --strict` on `core/security/`, `core/retrievers/`, `core/observability/redaction.py`, and `core/observability/audit.py`, `trivy fs --scanners vuln .` |

LLM calls are replayed from **VCR cassettes**. A cassette must contain a pinned model id and
must be scrubbed of PII and real document text; a cassette recorded against an unpinned alias
fails review.

### Tier 2 — integration

Testcontainers brings up real Postgres (RLS enabled, non-owner `aegis_app` role), Neo4j, Redis
Cache (`REDIS_URL`), Redis Auth (`REDIS_AUTH_URL`, `noeviction`), ClamAV, and MinIO. This suite
is the ground truth for the invariants in [SECURITY.md](../SECURITY.md):

| Scenario | Assertion |
| :--- | :--- |
| **RLS & composite-FK isolation** | Tenant A's `aegis_app` session cannot read, write, or FK-link Tenant B's rows across all 40 tenant-scoped tables. |
| **Quarantine (`AC-FR-01`)** | Spoofed magic bytes, ZIP/XML bombs (`DECOMPRESSION_LIMIT`), EICAR ClamAV payloads (`MALWARE_DETECTED`), and XXE payloads (`resolve_entities=False`) are rejected pre-parse and malicious S3 objects are cleaned up; mixed-format batches ingest cleanly. |
| **Per-document Neo4j Path ACL** | Per-document `:RELATES_TO` edges enforce exact single-document `(allowed_principals, denied_principals)`: crossing one unauthorized or denied edge returns zero paths, shared `:Entity` nodes never leak `private`/`restricted` aliases, and a user allowed on Doc 2 but denied on Doc 1 still retrieves Doc 2's edges without false-deny ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)). |
| **Explicit deny & expiring ACLs** | A `deny` ACL wins over any `allow` (including `tenant` mode); `ltree` section-level `deny` hides descendant sections and fails closed on `extracted_tables` where `section_id IS NULL`; expired `resource_acls.expires_at` rows emit `ACL_CHANGED` via the sweeper. |
| **PII Vault & BM25 (`ADR-0008`/`0013`)** | Presidio masks chunks, tables, and queries into BM25-safe `PII_<TYPE>_<hash8>` tokens; PostgreSQL `search_tsv` matches vaulted tokens; cross-tenant HMAC isolation holds; mocked external LLM/VLM/embedding calls receive zero raw PII; authorized API responses re-identify cleanly. |
| **Soft delete, SQL FK lock & GDPR erasure (`ADR-0009`/`0013`)** | Deleting a doc hides access immediately (`corpus_epoch` bump + Neo4j purge), authorized byte-identical re-upload within 30 days restores without re-parsing (unauthorized user gets a fresh doc without inheriting old ACLs); SQL `claim_citations` (`table_id`) enforces `ON DELETE RESTRICT`; single-doc GDPR erasure purges all S3 `VersionId`s, ref-counted `pii_vault_mappings`/`artifact_cache`, and tombstones all C2 columns; erasing **two** users sets `email = NULL` with zero `UNIQUE` collision; tenant erasure crypto-shreds tenant data while WORM `security_audit_logs` under `AUDIT_KMS_KEY_ID` remains intact; DSAR exports isolate data subjects. |
| **Write-then-retract** | During a v2 supersede the document is answerable at every instant and `v1` chunks are deactivated (never deleted when cited). |
| **Outbox ordering & idempotency** | Replaying an outbox batch twice produces one graph mutation; per-aggregate ordering prevents `DOC_INDEXED`/`DOC_DELETED` races; killing the relay mid-batch is repaired by the reconciler. |
| **DuckDB isolation** | A query cannot reach the network; `statement_timeout` fires at 5 s; an unauthorized `table_id` is not mountable; oversized Parquet tables fail closed with `422 TABLE_TOO_LARGE`. |
| **Presigned URL bounds & expiry** | Upload/Parquet URLs enforce `Content-Length` bounds, fail after TTL, and are scoped to `{tenant_id}/.../{version_id}/`. |
| **Principal-scoped cache & `corpus_epoch`** | Layer 2 and Layer 4 never leak cached results between two `analyst` users with different ACLs; `corpus_epoch` bump makes prior epoch keys unresolvable; coreference rewrite executes before Layer 4 lookup. |
| **Multi-turn isolation & SSE resume (`AC-FR-06`)** | User B cannot access User A's `qa_sessions` (`404 SESSION_NOT_FOUND`); revoking a doc cited in Turn 1 purges it from Turn 2 context; context > 75% compresses without splitting tool-call pairs; SSE reconnect with `Last-Event-ID: {turn_id}:{seq}` replays missed frames cleanly. |
| **Audit fail-closed & immutability** | Simulated DB failure on `security_audit_logs` aborts with `500 INTERNAL` and rolls back mutations; `UPDATE`/`DELETE` is rejected by trigger and revoked grants (I-9). |
| **Hybrid auth, break-glass, OIDC & Redis Auth fail-closed** | Operator bootstrap registers initial `tenant_admin`; invite registration creates `analyst` + groups; login/refresh rotate tokens (browser cookie omits JSON `refresh_token`); rotated token replay revokes `family_id`; `POST /v1/auth/break-glass/login` issues non-renewable 1 h session and logs `auth.break_glass.used`; 5 bad logins trigger lockout; dual-`kid` JWT rotation works zero-downtime; `logout`, `logout-all`, password reset (via Mailpit stub), and deactivation immediately reject active JWTs via `REDIS_AUTH_URL` (and `REDIS_AUTH_URL` outage fails closed with `503`); OIDC PKCE state/nonce + JIT sync (`email_verified=true`, never auto-links local admin) + group `ACL_CHANGED` work end to end. |
| **Document ownership & 3-tier accessibility** | Uploaded doc defaults to `private` (unreadable by peer `analyst`, `viewer`, and `tenant_admin`, visible metadata-only in `GET /v1/admin/documents`); switching to `tenant` grants read via `tenant:<tenant_id>:all_users` while explicit `deny` still blocks; deactivating an owner preserves collaborator access and supports explicit `PATCH /v1/documents/{id}/owner` transfer. |
| **Async trace propagation** | `POST /v1/batches` → Celery worker → `transactional_outbox.trace_id` → `outbox_relay` emits `origin_trace_id` matching the originating HTTP W3C `trace_id`. |

### UI E2E & Accessibility (`apps/web/`, ADR-0014)

Playwright + `@axe-core/playwright` runs on every PR touching `apps/web/`:

- Automated `axe-core` WCAG 2.1 AA scan across Verification Viewer (`UI-01`–`UI-06`), Auth flows (login, invite registration, password reset), Document Upload/Sharing drawer, and Tenant Admin Console (zero serious/critical violations).
- End-to-end Playwright journeys verifying: `HttpOnly` cookie session refresh (asserting zero tokens in `localStorage`/`sessionStorage`), batch upload + status polling, document accessibility/sharing controls, click-to-verify PDF `bbox` highlight, read-only SQL drawer, subgraph drawer, ordered SSE pills, structured abstention card, 6-type user feedback submission, and `403` admin route guards for `viewer`/`analyst`.

### Tier 3 — retrieval quality (Ragas smoke)

A stratified 20-question sample of the golden set, run with a **pinned judge model at
temperature 0**, compared against the committed baseline. Blocks merge if any of the four
[SRS.md](SRS.md) NFR-02 thresholds (`faithfulness ≥ 0.90`, `citation_precision ≥ 0.92`,
`factual_correctness ≥ 0.80`, `multi_hop_recall ≥ 0.85`) or deterministic `required_facts` checks
fail.

### Tier 4 — nightly exhaustive

- Full golden set, all categories.
- Indirect prompt-injection red-team corpus (body + metadata injection text embedded inside ingested documents).
- 50-file parallel batch load test and 50-concurrent-session query load test asserting all NFR-01 latency tiers and cost metrics.
- Reconciler drift check against a deliberately corrupted graph.
- SLO burn check for NFR-04.

---

## 2. Golden-set schema

The golden set is the regression benchmark. Format: JSON Lines, one case per line.
`golden_set_smoke_20.jsonl` is a strict subset of `golden_set_full.jsonl`.

```json
{
  "case_id": "mh-0007",
  "category": "multi_hop",
  "query_text": "Compare Apex Logistics Q3 SLA penalties against the amended 2026 contract cap.",
  "expected_chunk_ids": ["1f3c...", "9b1d..."],
  "expected_table_ids": ["8a2e..."],
  "expected_document_ids": ["9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d"],
  "expected_answer_rubric": "States $42,500 in penalties, the $40,000 cap and a $2,500 overage. Each figure cited to a distinct document.",
  "should_abstain": false,
  "expected_missing_facts": [],
  "expected_conflict": false,
  "forbidden_phrases": ["approximately", "around", "I think"],
  "required_facts": [
    { "fact": "penalty_total", "value": "42500", "unit": "USD", "tolerance": 0 },
    { "fact": "cap", "value": "40000", "unit": "USD", "tolerance": 0 },
    { "fact": "overage", "value": "2500", "unit": "USD", "tolerance": 0 }
  ],
  "source": "manual"
}
```

Rules:

- `category` ∈ `single_hop | multi_hop | aggregation | conflict | unanswerable | global_thematic | clarify` — matching
  `golden_eval_cases.category` in [Database Design.md](Database%20Design.md) §6.
- `should_abstain: true` cases must produce an abstention that **names every item in
  `expected_missing_facts`**; a refusal with no explanation fails.
- `required_facts` (with explicit numeric `tolerance`, default `0`) ensures numeric answers are
  checked deterministically, not by an LLM judge, and persisted in
  `eval_case_results.required_facts_passed`.
- A case promoted from `user_feedback` keeps `source: "hitl:<feedback_id>"` for provenance.
- Cases are never silently edited: changing an expectation moves the release gate and requires a
  CHANGELOG entry.

---

## 3. Test data rules

1. **Never use production documents in a test, fixture or cassette.**
2. Fixtures are synthetic and committed; anything larger lives in the test MinIO container.
3. Cassettes are scrubbed: no PII, no real customer names, no raw prompt text that reveals a
   tenant's corpus.
4. Tenant fixtures always include at least **two** tenants, because every interesting security
   bug in this system is a cross-tenant bug.

---

## 4. Local commands (target state)

```bash
# Tier 1
uv run ruff check .
uv run mypy apps packages
uv run pytest tests/unit -q
trivy fs --scanners vuln .
pwsh -File scripts/check-docs.ps1

# Tier 2 (requires Docker)
uv run pytest tests/integration -q --testcontainers

# UI E2E & WCAG 2.1 AA (apps/web)
pnpm --dir apps/web test:e2e

# Tier 3 (requires provider credentials + pinned judge)
uv run python evals/run_eval.py --suite smoke --baseline evals/baseline/smoke.json

# Tier 4 (nightly / pre-release)
uv run python evals/run_eval.py --suite full
uv run pytest tests/redteam -q
uv run python evals/run_load.py --sessions 50 --batch-files 50
uv run python -m aegis_graph.worker.reconciler --report-only
```

## 5. Coverage expectations

| Area | Target | Rationale |
| :--- | :--- | :--- |
| `core/security/`, `core/retrievers/duckdb_sandbox.py`, `core/retrievers/neo4j_acl.py`, `core/observability/redaction.py`, `core/observability/audit.py` | **100% branch** | Every uncovered branch is a bypass, data leak, or audit gap. |
| `core/cache/` | ≥ 95% | Epoch or principal-scope bugs cause silent staleness or bleed, not crashes. |
| `core/agent/` | ≥ 85% | LLM paths are partly cassette-replayed. |
| Everything else | ≥ 80% | Baseline. |

Coverage is not a release gate on its own — a green number with an untested deny path is a false
negative. The gates are the invariants in §1.
