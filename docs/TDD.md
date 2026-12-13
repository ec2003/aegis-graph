> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-TDD-004 (4 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-13 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

## **4. Technical Design Document (TDD)**

### **4.1 Data Architecture & Storage Schemas**

#### A. PostgreSQL: schema of record

**All table DDL lives in [Database Design.md](Database%20Design.md).** It is the only place a
`CREATE TABLE`, index or policy is defined ([ADR-0003](adr/0003-schema-of-record.md)). This
document does not restate the schema; it records the invariants the schema exists to enforce, so a
reviewer can tell whether a proposed change breaks one.

| # | Invariant | Enforced in the schema by |
| :--- | :--- | :--- |
| I-1 | **Version-first immutability.** Content, chunks and citations bind to `version_id`, never to a mutable `document_id`. | `document_versions` rows are never updated in place; a new revision inserts a new row and sets `superseded_by_version_id` |
| I-2 | **Write-then-retract.** A new version is fully indexed before the old version is retracted, so a document is answerable at every instant. | `documents.current_version_id` is a deferred FK, repointed only after `ingestion_status = 'indexed'` |
| I-3 | **Citation FK lock.** A claim cannot cite a chunk, table, or version that does not exist. | `claim_citations.chunk_id`/`table_id` and `version_id` are real FKs with `ON DELETE RESTRICT` |
| I-4 | **Deterministic tabular storage.** Aggregate figures come from typed rows, not from prose. | `extracted_tables` holds canonical rows; `parquet_key` points at the DuckDB-readable export |
| I-5 | **Zero polymorphism in ACLs.** An ACL binds to exactly one resource type. | `resource_acls` CHECK: exactly one of `document_id`, `section_id` is non-null |
| I-6 | **Tenant isolation in storage.** A buggy query cannot cross tenants. | RLS enabled with a policy on every tenant-scoped table, keyed to `current_setting('app.current_tenant_id')` |
| I-7 | **Append-only audit.** Access records cannot be rewritten. | `security_audit_logs` has revoked `UPDATE`/`DELETE` plus an append-only trigger |
| I-8 | **Vector-store consistency.** Every embedded row declares its sync state. | `document_chunks.vector_store_id`, `embedding_model`, `sync_status` |
| I-9 | **Cross-store atomicity.** Graph and cache mutations cannot diverge from Postgres. | `transactional_outbox` written in the same transaction as the state change |

Status vocabulary is owned by [Database Design.md](Database%20Design.md) §7; do not invent a new
state name in application code.


Neo4j is a **projection**, never the system of record
([ADR-0001](adr/0001-hybrid-multi-store-architecture.md)). Every node is derivable from
PostgreSQL and is rebuilt by the outbox relay or the nightly reconciler.

**ACL projection.** `allowed_principals` and `denied_principals` on a Neo4j node or relationship are *denormalised projections* of `resource_acls` + `principal_memberships` ([ADR-0008](adr/0008-acl-projection-and-pii-vault.md)), materialised at index time and updated on `ACL_CHANGED` so the explicit-deny path predicate can run in one hop. PostgreSQL `resource_acls` remains the final authoritative gate before passage hydration; rebuilding the projection is a remediation step in [OPERATIONS.md](OPERATIONS.md) §6.


#### **B. Neo4j Graph & Vector Schema**

* **Application-Owned Keys:** Never use internal Neo4j id(). Every entity node uses entity_key = f"{tenant_id}:{label}:{normalized_name}".  
* **Node Types:**  
  * :Entity — {entity_key, tenant_id, name, label, allowed_principals, denied_principals, source_doc_ids, source_version_ids, embedding}  
  * :Passage — {chunk_id, document_id, version_id, tenant_id, allowed_principals, denied_principals, text, parent_text, page_number, bbox_json, embedding}  
  * :CommunitySummary (optional when using full GraphRAG mode) — {summary_id, tenant_id, allowed_principals, denied_principals, level, summary_text, embedding}  
* **Bi-Temporal Relationships (:RELATES_TO, :MENTIONED_IN, :RESOLVES_TO):**  
  * Canonical triples live in PostgreSQL `entity_relations` and project to `:RELATES_TO`.
  * Properties: {tenant_id, allowed_principals, denied_principals, source_doc_ids, source_version_ids, relation_type, valid_from, valid_to, recorded_at, confidence}.  
  * Every traversal query enforces path-wide explicit-deny authorization: `ALL(rel IN rels WHERE ANY(p IN rel.allowed_principals WHERE p IN $user_principals) AND NONE(p IN rel.denied_principals WHERE p IN $user_principals))`.

#### **C. S3 / MinIO & Redis Keyspace**

* **S3 Object Layout:**  
  * Raw uploads: tenants/{tenant_id}/raw/{document_id}/{sanitized_filename}  
  * Extracted images/charts: tenants/{tenant_id}/assets/{document_id}/{asset_id}.png  
  * DuckDB Parquet tables: tenants/{tenant_id}/parquet/{document_id}/{table_id}.parquet  
* **Redis Keyspace:**  
  * Corpus Epoch: tenant:{tenant_id}:corpus_epoch (monotonic INT)  
  * Layer 2 Tool Cache: tool:{tenant_id}:v{epoch}:{tool_name}:{sha256_canonical_args} (TTL: 24h)  
  * Layer 4 Semantic Cache: HNSW RediSearch index filtered strictly by @tenant_id, @role_hash, @corpus_epoch (TTL: 12h)
  * SSE Resume Stream: `sse:{tenant_id}:{session_id}:{turn_id}` (TTL: 300s, ordered by `seq`)

### **4.2 Ingestion, Parsing & Entity Resolution Pipeline**

> 1. **Quarantine & Structural Cleaning:** Verify file magic bytes, cap ZIP/XML expansion ratio, run ClamAV, and disable XML external entity resolution (resolve_entities=False). Strip invisible Unicode control chars and zero-font text spans.  
> 2. **Layout Parsing & PII Vaulting:** Docling extracts hierarchical sections, bounding boxes (bbox), and tables. Tables serialize directly to Parquet in S3. If `pii_vault_enabled` is active for the tenant in `tenant_settings`, Microsoft Presidio masks sensitive spans locally into deterministic per-tenant `HMAC-SHA256` tokens (`<PERSON-a1b2c3>`) and stores the KMS-encrypted mapping in PostgreSQL `pii_vault_mappings` before any external VLM/embedding/LLM call; user queries are masked identically before retrieval and re-identified only at the authenticated API response boundary ([ADR-0008](adr/0008-acl-projection-and-pii-vault.md)).  
> 3. **Layer 1 Artifact Cache & Contextual Parent-Child Chunking:** Each parsed block and cropped chart image is hashed within `tenant_id` (`artifact_cache`, never shared across tenants). Cache misses generate concise situational prefixes (Contextual Retrieval) for 256-token `child` chunks linked via `parent_chunk_id` to 1,024-token `parent` passages in `document_chunks`.  
> 4. **Two-Stage Entity Resolution:** Candidate blocking retrieves top-5 same-label entities via normalized Levenshtein + embedding similarity. Exact identifiers (Tax ID, email, domain) auto-merge; high-confidence LLM disambiguation emits `:RESOLVES_TO` links; borderline matches (similarity between 0.80 and 0.90) are inserted into `entity_merge_candidates` for the tenant HITL admin queue.  
> 5. **Write-Then-Retract, Soft-Delete Grace & Epoch Invalidation:** New document versions (v2) finish indexing completely before v1 `version_id` references are removed from `source_version_ids` and `:Passage`. Normal deletes keep S3 and `artifact_cache` for a 30-day anti-DDoS grace window while immediately removing Neo4j projections and incrementing `corpus_epoch` ([ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)).

### **4.3 LangGraph Orchestration, Security Isolation & Degradation Ladder**

* **Adaptive Complexity Router:** Classifies incoming standalone queries into the canonical `routed_intent` enum (`single_hop`, `multi_hop`, `aggregation`, `global_thematic`, `clarify`, `out_of_domain`) before dispatching to the fast path, Planner/Verifier loop, DuckDB SQL, or PPR/Leiden branch.  
* **Prompt KV Prefix Ordering:** Prompts always place static instructions, tool schemas, and ontology definitions at the prefix, appending volatile timestamps and user queries at the end so multi-hop iterations reuse cached KV attention tensors.  
* **Spotlighting Protocol:** Every request generates a cryptographic nonce (e.g., ev_9f3c). All retrieved passages, SQL rows, and graph triples are wrapped inside nonce-delimited tags and treated strictly as passive evidence.  
* **Sandboxed DuckDB Execution:** `sqlglot.parse_one` verifies a single `SELECT` AST with enforced `LIMIT`. Only PostgreSQL-authorized `table_id`s are materialized from 60-second presigned URLs into bounded `TEMP TABLE`s under `DUCKDB_MAX_TABLE_BYTES` / `DUCKDB_MEMORY_LIMIT_MB` (`temp_directory=''`, failing closed with `422 TABLE_TOO_LARGE` on overflow), followed immediately by `SET enable_external_access = false;` prior to executing user/LLM SQL ([ADR-0010](adr/0010-python-sandbox-and-duckdb-isolation.md)). Optional Python execution is deferred out of v1.  
* **Degradation Ladder:** If Neo4j times out or circuit-breaks, LangGraph automatically falls back from Hybrid Graph + Vector + SQL → Vector + BM25 → BM25 Lexical Search, tagging the response metadata and Langfuse span with degradation_tier.  
* **NLI Auditing & Output Sanitization:** DeBERTa scores every CitedSentence against its cited EvidenceItem payloads. Unsupported sentences are revised or abstained. External Markdown image links and raw external URLs are stripped to prevent URL-parameter exfiltration.

### **4.4 Stratified CI/CD & Release Engineering**

* **Tier 1 (Every PR, under 2 min):** ruff, mypy, pytest tests/unit (SQL AST blocks, Spotlighting, Markdown sanitizer, VCR cassettes), Trivy vulnerability scan.  
* **Tier 2 (PRs touching backend/workers, ~4 min):** Testcontainers integration suite spinning up live PostgreSQL (RLS), Neo4j (ACL paths), Redis, and MinIO to validate ingestion, cascading deletes, and DuckDB isolation.  
* **Tier 3 (PRs touching prompts/, agent/, retrievers/, parsers/, ~4 min):** Stratified 20-question Ragas smoke benchmark with pinned judge model (temperature=0), blocking merge below NFR-02 thresholds.  
* **Tier 4 (Nightly 02:00 UTC):** Full 50+ question golden suite, indirect prompt-injection red-team corpus, and 50-file parallel batch load test.  
* **Deployment:** Split rag-api and rag-worker Docker images; backward-compatible Alembic/Cypher migrations; 10% canary rollout monitored for 15 to 30 minutes against Langfuse nli_pass_rate and P95 latency with automated rollback.

### **4.5 Observability, Structured Logging & Audit Mechanics**

Binding policy is owned by [ADR-0011](adr/0011-observability-logging-and-trace-correlation.md); data classification and retention are owned by [DATA-PRIVACY.md](DATA-PRIVACY.md) §2–§3.

* **Canonical W3C Trace Correlation:** `rag-api` mints a cryptographically random 32-hex W3C `trace_id` (paired with `span_id`) at the API edge — ignoring untrusted client `traceparent` headers unless `LOG_TRUST_TRACEPARENT=true` behind a trusted ingress — echoes `X-Trace-Id` and `traceparent` on responses, passes the same `trace_id` deterministically to OpenTelemetry and Langfuse, propagates `traceparent` in Celery task headers, and stores nullable `trace_id` on `transactional_outbox`. Because `outbox_relay` drains multi-trace batches, each relay batch runs under its own root `trace_id` with OTel span links and per-event `origin_trace_id`.
* **Application Logs (`stdout`-only JSON):** `packages/core/observability/logging.py` configures `structlog` wrapping Python `stdlib logging` (`ProcessorFormatter`) emitting JSON to `stdout` in staging/production (`console` in development via `LOG_FORMAT=auto`). Records use static dotted `event` names (`domain.action.outcome`) and bind `tenant_id` (UUID) only — omitting `user_principal_id`, `external_idp_id`, `roles`, raw filenames, SQL literals, and client IPs. Single-boundary ASGI middleware replaces `uvicorn.access`, logs `/v1/healthz`, healthy `/v1/readyz`, and `/v1/metrics` at `DEBUG`, logs boundary summaries and normal `404`/`409`/`422 EVIDENCE_INSUFFICIENT` at `INFO`, security/degradation/retry/redactor events (`401`/`403`/`429`, security `422` refusals, `degradation_tier != none`, `logging.redaction.triggered`) at `WARNING`, `5xx`/unhandled exceptions/`outbox_dead_letters`/audit failures at `ERROR`, and startup/invariant aborts at `CRITICAL`. Chatty third-party loggers (`httpx`, `httpcore`, `botocore`, `urllib3`, `neo4j`, `asyncpg`, `multipart`, `docling`) clamp to `WARNING`.
* **Shared Fail-Closed Redaction:** `packages/core/observability/redaction.py` runs as the mandatory terminal processor for Application Logs, OTel spans, and Langfuse export (zero ML weights in `rag-api`), performing bounded recursive key-denylisting (depth 8, 2,048-char string cap) and linear-time secret/URL/PII scrubbing, stripping raw prompt bodies/chunks/`anchor_quote` from Langfuse, and formatting staging/prod exceptions with `show_locals=False` and scrubbed `str(exc)` (512-char cap). Redactor failures fail closed (`"[REDACTION_ERROR]"` on logs with safe envelope preserved + `log_redaction_errors_total`; span drop on trace redaction error + `telemetry_redaction_errors_total`). In tests, `LOG_REDACTION_STRICT=true` raises on disallowed keys from `aegis.*` loggers.
* **Asymmetric Audit vs. Telemetry Failure Semantics:** `security_audit_logs` records authenticated, tenant-RLS actions **fail-closed** (`core/observability/audit.py`: same ACID transaction for mutations; committed before SSE `answer` or `200 OK` release on reads; aborting with `500 INTERNAL` on failure), while pre-auth `401` rejections emit `WARNING` Application Logs (`auth.jwt.rejected`) and `auth_failures_total`. Conversely, Langfuse and OTLP network export runs asynchronously over a bounded queue (**fail-open**, incrementing `telemetry_export_drops_total` without degrading NFR-04 availability, and clean no-op when unconfigured).
