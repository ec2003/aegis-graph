> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-SRS-001 (1 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-28 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

# Software Requirements Specification

Structure follows ISO/IEC/IEEE 29148.

---

## 1. Introduction

### 1.1 Purpose

This document specifies **what** AegisGraph must do, in terms a third party can verify. It is the
authoritative source for functional requirements (FR) and non-functional requirements (NFR), their
numeric thresholds, and their acceptance criteria. It does not describe how the system is built —
that is [TDD.md](TDD.md) — nor where it runs — that is [SyRS.md](SyRS.md).

### 1.2 Scope

**In scope.** Multi-format document ingestion with quarantine; hybrid retrieval across text,
entities and tabular data; adaptive routing between a fast single-hop path and a bounded
multi-hop planner; sandboxed SQL over extracted tables; claim-level citations verified by
entailment; structured abstention; 4-layer caching with O(1) invalidation; hybrid local/OIDC
authentication, invite-only registration, canonical Tenant Roles, Document Ownership, and 3-tier
accessibility governance (`FR-09`); multi-tenant isolation enforced before retrieval; evaluation
gates in CI; canary release.

**Out of scope for v1.** Self-service SaaS control plane; model training or fine-tuning on tenant
data; non-document sources (tickets, chat, live databases); cross-region active-active failover;
mobile clients; document authoring or collaborative editing. Rationale in
[AegisGraph.md](AegisGraph.md) §1 and [ADR-0006](adr/0006-deployment-baseline.md).

### 1.3 Intended audience and how to use this document

| Audience | Use |
| :--- | :--- |
| Product / delivery | Define scope and release gates; read §1, §2.2, §7 |
| Engineering | Implement against §3 and §4; read §5 for interface constraints |
| QA / evaluation | Derive test cases from §7; thresholds from §4 |
| Security / compliance | Verify §4 and §6 are enforced; cross-check [THREAT-MODEL.md](THREAT-MODEL.md) |

### 1.4 References

| Reference | Version / pin | Used for |
| :--- | :--- | :--- |
| ISO/IEC/IEEE 29148 | 2018 | This document's structure |
| [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) | — | API problem-details envelope ([API Documentation.md](API%20Documentation.md) §5.5) |
| [RFC 9110](https://www.rfc-editor.org/rfc/rfc9110) | — | HTTP semantics and idempotency |
| Ragas | pinned judge + library | NFR-02 metrics ([TESTING.md](TESTING.md)) |
| DeBERTa-v3-large-mnli-fever-anli | pinned weights + digest | NLI audit (FR-05) |
| Docling | `PARSER_VERSION` | Layout-aware parsing (FR-01) |
| Microsoft Presidio | pinned release | PII vaulting (FR-08) |
| sqlglot | pinned release | SQL AST allowlisting (FR-04) |
| HippoRAG 2 / LazyGraphRAG | [ADR-0004](adr/0004-graph-indexing-strategy.md) | Graph retrieval strategy (FR-03) |
| OWASP Top 10 for LLM Applications | 2025 | Threat coverage ([THREAT-MODEL.md](THREAT-MODEL.md)) |

Every pin above is enforced by [ADR-0005](adr/0005-model-pinning-and-provider-policy.md); a
floating alias is a defect, not a convenience.

### 1.5 Definitions, acronyms and abbreviations

See [GLOSSARY.md](GLOSSARY.md). Terms are defined once there and never redefined here.

### 1.6 Document overview

§2 gives the overall description and constraints. §3 lists functional requirements. §4 lists
non-functional requirements. §5 covers external interfaces. §6 covers legal, data and
localisation requirements. §7 defines verification and acceptance. §8 points to traceability.

---

## 2. Overall description

### 2.1 Product perspective and user personas

AegisGraph enables enterprise teams to ingest heterogeneous, multi-format document batches (PDFs,
Word documents, spreadsheets, slide decks, CSVs and embedded charts/images) and ask complex,
multi-hop analytical questions across unstructured text, relational entities and tabular figures —
with sentence-level, verifiable provenance and zero cross-tenant leakage.

* **Viewer (read-only end user, `viewer` role):** queries permitted documents, inspects streaming agent reasoning steps, verifies inline citations, and submits feedback without uploading or mutating documents.
* **Business Analyst (end user, `analyst` role):** uploads project folders (20 to 50+ files), manages accessibility, sharing, revisions, and deletion on owned documents, conducts multi-turn Q&A, inspects streaming agent reasoning steps, and clicks inline citations to verify exact PDF bounding boxes, SQL tables and graph paths.
* **Tenant Administrator (`tenant_admin` role):** strictly tenant-scoped administrator who invites and manages users, canonical roles, and ACL groups, manages document metadata, ownership transfers, and audited ACLs (without silent read bypass on `private`/`restricted` documents), configures tenant auth/OIDC settings, reviews borderline entity-resolution merges in the HITL queue, maintains domain synonym glossaries, inspects tenant audit logs, and triggers document deletions or compliance purges.
* **Platform / AI Engineer:** operates cluster infrastructure and out-of-band operator CLI (`aegis-admin`) tenant/admin provisioning, manages prompt versions in Langfuse, monitors Ragas and NLI faithfulness telemetry, runs CI/CD regression gates, and oversees canary deployments and embedding migrations.

### 2.2 Functional overview

| FR | Capability in one line | Priority |
| :--- | :--- | :--- |
| FR-01 | Secure, quarantined, multi-format ingestion | Must |
| FR-02 | Multi-store indexing with versioned lifecycle | Must |
| FR-03 | Adaptive hybrid retrieval (fast path vs multi-hop) | Must |
| FR-04 | Sandboxed agentic SQL analytics (Python deferred to v2/microVM) | Must |
| FR-05 | Claim-level citation audit, verification payloads, abstention | Must |
| FR-06 | Multi-turn memory and SSE streaming | Must |
| FR-07 | 4-layer caching with O(1) invalidation | Must |
| FR-08 | Zero-trust isolation, privacy and governance | Must |
| FR-09 | Identity, hybrid authentication, roles & document ownership governance | Must |

### 2.3 Constraints, assumptions and dependencies

**Assumptions** — if any is false, the requirements must be renegotiated:

1. Tenants supply documents in supported formats and accept that scanned pages require OCR.
2. An external LLM/VLM provider is reachable through the gateway; air-gapped deployments
   substitute self-hosted weights ([ADR-0007](adr/0007-compliance-baseline.md)).
3. Users authenticate via AegisGraph's built-in first-party authentication (`local_only` / `hybrid`) or an optional per-tenant OIDC-compatible IdP (`hybrid` / `oidc_only`) exchanged at callback for AegisGraph-minted asymmetric JWTs inside operator-provisioned tenants ([ADR-0012](adr/0012-identity-authentication-and-access-control.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)).
4. The deployment is a single Kubernetes cluster sized per [SyRS.md](SyRS.md) §2.1, serving at
   most 50 tenants and 50 concurrent sessions ([ADR-0006](adr/0006-deployment-baseline.md)).
5. Documents are largely English-language; multilingual retrieval is not a v1 requirement.

**Constraints:**

1. Tenant isolation is non-negotiable and must be enforced in storage, not only in application
   filters.
2. Every generated SQL statement must be read-only and bounded.
3. No external URL or image link may be emitted in an answer — that is an exfiltration channel.
4. Hard spend ceilings (NFR-05) may not be raised per tenant without an ADR.

**Dependencies:** PostgreSQL 16, Neo4j 5.20, Redis Stack/Valkey (Cache + Auth State), S3/MinIO,
ClamAV, `rag-ml-inference` (DeBERTa NLI, `bge-reranker-v2-m3`, Presidio NER), an LLM/VLM
provider (or self-hosted equivalents), Langfuse / OTLP, a transactional email/SMTP relay (dev
stub supported), and an optional per-tenant OIDC IdP (`hybrid` / `oidc_only`).

### 2.4 Operational environment

Browser client over TLS 1.3; API on Kubernetes; workers with optional GPU; all datastores in a
private subnet. Network zones, egress allowlisting and sizing are owned by
[SyRS.md](SyRS.md) §2.2.

---

## 3. Functional requirements

Each requirement is a `shall` statement with a stable ID. Acceptance criteria and verification
methods are in §7 — a requirement without a passing criterion is not met.

| ID | Category | Requirement |
| :--- | :--- | :--- |
| **FR-01** | Secure multi-format ingestion | The system **shall** issue tenant-scoped presigned S3 upload URLs, verify file magic bytes, enforce file-size and ZIP/XML decompression ceilings ([.env.example](../.env.example)), scan uploads with ClamAV, and parse PDF, DOCX, XLSX, PPTX, CSV, PNG, and JPEG files using layout-aware Docling extraction and VLM chart captioning. |
| **FR-02** | Multi-store indexing & lifecycle | The system **shall** deduplicate files by SHA-256, create contextual parent-child chunks, export tabular sheets to S3 Parquet, extract bi-temporal graph entities and triples into PostgreSQL `entity_relations` (with `source_version_ids`/`source_chunk_ids` provenance) and project per-document `:Passage` and `:RELATES_TO` records into Neo4j keyed by `document_id` and `version_id`, execute write-then-retract updates (including explicit `reindex` via a new `document_versions` row carrying `reindex_of_version_id`), and perform soft-delete 30-day grace retention (with restore endpoint and restore-on-reupload) plus reference-counted / tombstone GDPR erasure. |
| **FR-03** | Adaptive hybrid retrieval | The system **shall** classify query complexity (`single_hop`, `multi_hop`, `aggregation`, `global_thematic`, `clarify`, `out_of_domain`) and route simple lookups to a fast single-hop Vector + BM25 + `bge-reranker-v2-m3` (`rag-ml-inference`, degrading gracefully to RRF-fused scores on reranker outage) path, and cross-document, thematic, or quantitative queries to a bounded multi-hop planner/verifier loop across Neo4j, DuckDB SQL and PPR-based graph retrieval. |
| **FR-04** | Sandboxed agentic SQL | The system **shall** validate LLM-generated DuckDB queries via a `sqlglot` read-only AST allowlist, materialize only authorized Parquet tables into memory-capped `TEMP TABLE`s via short-lived presigned URLs, and disable all DuckDB external access before execution ([ADR-0010](adr/0010-python-sandbox-and-duckdb-isolation.md)); optional Python analytics is deferred from v1 and never runs in-process. |
| **FR-05** | Citation auditing, conflicts, feedback & verification UX | The system **shall** produce structured per-sentence claims, verify entailment with the local DeBERTa NLI model on `rag-ml-inference` (failing closed with `503 DEGRADED_SERVICE` on NLI timeout or outage so unverified claims are never emitted, while `bge-reranker-v2-m3` degrades gracefully to RRF), surface cross-document and bi-temporal contradictions inline with both sources and validity dates rather than silently picking one, strip external URLs and Markdown image links, abstain with a named list of missing facts when evidence is insufficient, return `bbox`, `anchor_quote`, `safe_sql` and subgraph payloads for click-to-verify UI, and support 6-type end-user feedback submission (`user_feedback`) with `tenant_admin` triage into the HITL evaluation flywheel. |
| **FR-06** | Multi-turn memory & SSE streaming | The system **shall** persist thread state, resolve ambiguous pronouns from recent turns, compress context above 75% of budget without splitting a tool-call pair, and stream step-status events over SSE with resume support. |
| **FR-07** | 4-layer caching & invalidation | The system **shall** implement content-addressed ingestion caching, deterministic tool micro-caching, KV-prefix-ordered prompts, and ACL-partitioned semantic response caching with numeric/entity collision guardrails — all invalidated in O(1) via a per-tenant monotonic `corpus_epoch`. |
| **FR-08** | Zero-trust security, privacy & governance | The system **shall** enforce pre-retrieval ACLs across PostgreSQL (RLS), Neo4j (path-wide checks) and DuckDB; wrap retrieved data in randomized spotlighting tags; mask PII locally via `rag-ml-inference` Presidio NER before any external model call (failing closed with `503 DEGRADED_SERVICE` on NER timeout or outage for `pii_vault_enabled = TRUE` tenants); write immutable security audit records fail-closed; track asynchronous GDPR DSAR export and `document`/`user` erasure jobs in `dsar_jobs` (with tenant-wide erasure executed strictly out-of-band via `aegis-admin`); and support HITL entity curation and tenant synonym glossaries (`tenant_glossaries`). |
| **FR-09** | Identity, authentication, roles & document ownership | The system **shall** support per-tenant hybrid authentication (`local_only`, `hybrid`, `oidc_only`) with Argon2id password hashing, anti-enumeration lockout, single-use password reset, asymmetric 15-minute access JWTs, rotating hashed refresh tokens with family-wide reuse detection, `HttpOnly`-only browser refresh cookies with persisted `client_mode` isolation and `Origin` CSRF validation, dedicated break-glass admin login (`POST /v1/auth/break-glass/login` with 1-hour session `exp` clamped to `break_glass_expires_at`, excluded from `LAST_ADMIN_PROTECTED` and rejected on standard `/login`), OIDC `Authorization Code + PKCE` with SSRF-validated endpoints/JWKS and JIT provisioning, and immediate fail-closed `REDIS_AUTH_URL` revocation (`auth:revoked:sid:{sid}`, `principal`, `tenant`, `global_before`, failing closed with `503` on `REDIS_AUTH_URL` outage); enforce invite-only user registration and out-of-band operator CLI bootstrap of the initial `tenant_admin`; enforce three canonical Tenant Roles (`tenant_admin`, `analyst`, `viewer`) with last-admin protection plus tenant-managed ACL Groups; and bind every document to an immutable creator, a transferable Document Owner (restricted to an active `analyst` or `tenant_admin` on a non-`deleted` document, rejecting `deny`-matched targets with `409 TARGET_DENIED` and revoking the prior owner's implicit access immediately), a 3-tier accessibility mode (`private`, `restricted`, `tenant`, deleting existing `allow` grants on `restricted` → `private`), and section-level `effect = 'deny'` ACLs with `v2` `section_path` auto-carry (`409 SECTION_DENY_REVIEW_REQUIRED` for unmatched paths) and raw PDF `/download` blocking (`403 SECTION_DENY_DOWNLOAD_BLOCKED`) where explicit-deny unconditionally wins and `tenant_admin` has no silent read bypass ([ADR-0012](adr/0012-identity-authentication-and-access-control.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)). |

**Explicit negative requirements** (what the system shall _not_ do — these are testable too):

| ID | Requirement |
| :--- | :--- |
| NR-01 | The system **shall not** emit an external URL or Markdown image link in any answer. |
| NR-02 | The system **shall not** execute a generated SQL statement that is not a single `SELECT`. |
| NR-03 | The system **shall not** include `tenant_id` or `roles` in any LLM tool schema or prompt body. |
| NR-04 | The system **shall not** serve a cached answer whose key predates the current `corpus_epoch` or belongs to a different principal scope. |
| NR-05 | The system **shall not** return a claim whose cited `evidence_id` (`chunk_id` or `table_id`) does not exist in the retrieved authorized set, nor emit unverified claims by bypassing DeBERTa NLI verification when `rag-ml-inference` is unavailable. |
| NR-06 | The system **shall not** store or log plaintext passwords or refresh/invite/reset tokens, allow cross-tenant authentication or `BYPASSRLS` in `rag-api`, or grant a `tenant_admin` silent read access to `private`/`restricted` documents without an explicit audited ACL grant. |

---

## 4. Non-functional requirements

| ID | Quality attribute | Target threshold |
| :--- | :--- | :--- |
| **NFR-01** | Query latency | Semantic cache hit < 100 ms; first SSE status event < 400 ms; `rag-ml-inference` RPC P95 < 250 ms; fast-path P95 < 2.0 s; multi-hop P95 < 8.0 s. |
| **NFR-02** | Retrieval & grounding quality | CI merge gates: Ragas faithfulness ≥ 0.90, citation_precision ≥ 0.92, factual_correctness ≥ 0.80, multi_hop_recall ≥ 0.85. Live canary `nli_pass_rate` ≥ 0.88, with automatic rollback on a drop > 3%. |
| **NFR-03** | Security & isolation | Zero cross-tenant reads across all stores; DuckDB `statement_timeout = 5s`, memory cap (`DUCKDB_MEMORY_LIMIT_MB`), `temp_directory=''`, and `enable_external_access = false`; if Python microVM execution is enabled post-v1, `--network=none`, `--cap-drop=ALL`. |
| **NFR-04** | Resilience & degradation | 99.9% API availability; automatic degradation ladder (`none` → `vector_bm25` on Cypher/PPR timeout → `bm25` on Neo4j outage); per-tenant worker bulkheads preventing batch starvation. |
| **NFR-05** | FinOps & budget controls | Hard agent ceilings (`max_iterations = 3`, `max_total_tokens = 32,000`, `max_tool_calls = 10`); per-tenant TPM/RPM limits; Matryoshka embeddings truncated to 1,024 dims ([ADR-0005](adr/0005-model-pinning-and-provider-policy.md)). |
| **NFR-06** | Compliance & erasure | Per-tenant KMS key enabling cryptographic erasure (separate platform `AUDIT_KMS_KEY_ID` for WORM audit); ZDR headers on every external provider call; automated PII scrubbing on logs/traces/evals and Presidio vaulting for HIPAA/PII-vault tenants. |
| **NFR-07** | Accessibility | The verification and admin SPAs meet WCAG 2.1 AA: keyboard-navigable citations, focus-visible highlight regions, and a text alternative for every bbox highlight ([ADR-0014](adr/0014-frontend-spa-architecture.md)). |
| **NFR-08** | Operability | Every failure mode in [OPERATIONS.md](OPERATIONS.md) §6 is detectable from a metric or alert; structured C1-only JSON `stdout` logging, canonical W3C 32-hex `trace_id` propagation across HTTP/Celery/outbox/telemetry, and fail-closed C2/C3 redaction and `security_audit_logs` writes hold per [ADR-0011](adr/0011-observability-logging-and-trace-correlation.md); the nightly reconciler reports zero drift at steady state. |

**Measurement.** NFR-01 is asserted by the Tier-4 load harness; NFR-02, NFR-05 and NFR-07 are
asserted in CI/UI E2E per [TESTING.md](TESTING.md); NFR-03 and NFR-06 are asserted by the
Tier-1/Tier-2/Tier-4 security suites; NFR-04 and NFR-08 combine automated verification
(`AC-NFR-04` degradation fallback, bulkhead, and Tier-4 synthetic SLO-burn tests; `AC-NFR-08`
Tier-1 redaction/audit tests, Tier-2 W3C `trace_id` propagation, and Tier-4 reconciler drift
checks) with monthly operational SLO reviews. See [TRACEABILITY.md](TRACEABILITY.md) §2.

---

## 5. External interface requirements

### 5.1 User interfaces

The verification UI must present, for every answer: the sentence text, its citation markers, and
on click a side-by-side source view highlighting the exact region.

- **UI-01** Citation markers are keyboard-reachable and announce their source document and page.
- **UI-02** A PDF citation renders the highlighted `bbox` region, scrolled into view.
- **UI-03** A SQL citation renders the `safe_sql` statement and its rows in a read-only drawer,
  with the statement visibly marked read-only.
- **UI-04** A graph citation renders the subgraph (nodes and edge types) behind the claim.
- **UI-05** Streaming status events render as discrete step pills, in order, with no reordering.
- **UI-06** An abstention renders as a distinct state naming the missing facts — never as an empty
  answer or a generic error.
- **UI-07** Authentication and session flows (tenant discovery, local login, invite registration,
  password rotation/reset, OIDC callback) use `HttpOnly` refresh cookies and in-memory access
  JWTs only (zero tokens persisted in `localStorage` or `sessionStorage`).
- **UI-08** Document upload, batch status polling, lifecycle actions (reindex, soft-delete,
  restore), ownership transfer, 3-tier accessibility controls, and document/section-deny sharing
  drawers reflect caller permissions and format dates, numbers, and monetary values from
  `tenant_settings.locale`.
- **UI-09** End-user 6-type feedback submission attaches to a turn or specific `claim_id` with
  keyboard-accessible controls and explicit confirmation state.
- **UI-10** The Tenant Administrator & Governance Console (`tenant_admin`-only; `403`-guarded for
  `viewer`/`analyst`) surfaces user invitations, user/role/group/OIDC management, metadata-only
  document inventory and ACL controls, HITL entity-merge review, tenant glossary CRUD, feedback
  triage, DSAR job status/download (`dsar_jobs`), read-only audit logs, and FinOps usage
  reporting (`/v1/admin/usage`).

A full UI/UX specification is a tracked gap ([README.md](README.md) §6).

### 5.2 Hardware interfaces

None beyond standard server hardware. GPU is optional for the worker tier
([SyRS.md](SyRS.md) §2.1).

### 5.3 Software interfaces

| Interface | Direction | Contract |
| :--- | :--- | :--- |
| Web Frontend (`web-spa`) | inbound | React 19 + TypeScript + Vite static SPA calling `/v1/*` with `HttpOnly` refresh cookies ([ADR-0014](adr/0014-frontend-spa-architecture.md)) |
| Identity & OIDC authentication | inbound / outbound | Exchange-only AegisGraph asymmetric JWT issuance (`EdDSA`/`RS256`) + optional per-tenant OIDC IdP (`Authorization Code + PKCE`, SSRF-validated JWKS) |
| Synchronous ML Inference (`rag-ml-inference`) | internal | Stateless internal RPC hosting DeBERTa NLI, `bge-reranker-v2-m3`, and Presidio NER ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) |
| LLM / VLM provider | outbound | Through the internal gateway only; ZDR enforced; pinned model id |
| S3 / MinIO | bidirectional | Versioned presigned PUT (`Content-Length`-bounded) for upload, presigned GET for Parquet, SSE-KMS |
| ClamAV | internal | Pre-parse malware scanning daemon |
| DuckDB (in-process sandbox) | internal | `sqlglot` AST-validated single `SELECT`, `TEMP TABLE` memory cap, `enable_external_access=false` |
| PostgreSQL | internal | `aegis_app` RLS-enforced non-owner role (no `BYPASSRLS`); `aegis_outbox_relay` restricted to outbox tables; `aegis_migrator`/`aegis_admin` out-of-band |
| Neo4j | internal | Least-privilege role; tenant-scoped keys; per-document `:RELATES_TO` explicit-deny projection |
| Redis Cache (`REDIS_URL`) & Redis Auth (`REDIS_AUTH_URL`) | internal | Split topology: ephemeral LRU caches/`corpus_epoch`/SSE/Celery vs persistent `noeviction` JWT revocation, lockout & OIDC PKCE state |
| Transactional Email / SMTP Relay | outbound | Pluggable adapter (`core/notifications/email.py`) delivering single-use reset tokens and security notices |
| Langfuse & OTLP Collector | outbound | Fail-open redacted C1 traces, W3C `trace_id` spans, and prompt registry |

### 5.4 Communications interfaces

HTTPS with TLS 1.3 for all client traffic; SSE over HTTP with `text/event-stream`; Bolt over TLS
for Neo4j; mTLS or TLS for internal datastore connections. Payload shapes are owned by
[API Documentation.md](API%20Documentation.md).

---

## 6. Other requirements

### 6.1 Legal and regulatory

GDPR (processor role) and SOC 2 Type II readiness at v1; HIPAA and air-gapped operation as tenant
profiles ([ADR-0007](adr/0007-compliance-baseline.md)). Retention, DSAR and crypto-shredding are
owned by [DATA-PRIVACY.md](DATA-PRIVACY.md).

### 6.2 Data requirements

The schema of record is [Database Design.md](Database%20Design.md)
([ADR-0003](adr/0003-schema-of-record.md)). Data classification and retention are owned by
[DATA-PRIVACY.md](DATA-PRIVACY.md) §2–§3.

### 6.3 Packaging, installation and deployment

Containerised services on a single Kubernetes cluster; Docker Compose for local development; all
infrastructure from Infrastructure as Code ([ADR-0006](adr/0006-deployment-baseline.md),
[OPERATIONS.md](OPERATIONS.md) §2).

### 6.4 Internationalisation and localisation

v1 supports English-language corpora and an English UI. Parser and embedding configuration for
other languages is out of scope; the architecture does not preclude it. Dates, numbers and
currency render from `tenant_settings.locale` (configurable via `/v1/admin/settings` and returned
in `GET /v1/auth/me`), and every monetary figure carries its unit.

---

## 7. Verification and acceptance

### 7.1 Verification methods

| Method | Meaning | Applied to |
| :--- | :--- | :--- |
| **Test** | Executed automated assertion | FR-01 … FR-09, NR-01 … NR-06, UI-01 … UI-10, NFR-01 … NFR-08 |
| **Demonstration** | Observed behaviour in a running system | UI-01 … UI-10, FR-05 verification UX |
| **Inspection** | Review of an artifact against a named document | NFR-03 (RLS policies), NFR-06 (key policy), NR-03, NR-06 |
| **Analysis** | Computed from measurements over a period | NFR-04 availability SLO, NFR-08 operability & alert review |

### 7.2 Acceptance criteria

| ID | Acceptance criterion |
| :--- | :--- |
| **AC-FR-01** | A 50-file mixed-format batch (PDF, DOCX, XLSX, PPTX, CSV, PNG, JPEG) ingests end to end within `.env.example` upload size and decompression bounds; a file with a spoofed extension/MIME is rejected at quarantine; a zip bomb exceeding the ratio cap is rejected without decompression; an EICAR payload is rejected by ClamAV into `quarantined` status. |
| **AC-FR-02** | Re-uploading byte-identical content creates no duplicate; uploading v2 or triggering `POST /v1/documents/{id}/reindex` (creating a new `document_versions` row with `reindex_of_version_id`) keeps v1 answerable and citation-locked until v2 is fully indexed; soft-deleting v1 hides it immediately while restoring via `POST /v1/documents/{id}/restore` or an authorized byte-identical re-upload within 30 days restores access without re-parsing; GDPR erasure tombstones content while preserving audit lineage. |
| **AC-FR-03** | The router classifies all six canonical intents (`single_hop`, `multi_hop`, `aggregation`, `global_thematic`, `clarify`, `out_of_domain`), routing single-fact questions to the fast path, cross-document/quantitative/thematic queries to the bounded multi-hop path (never exceeding `max_iterations`), ambiguous queries to `clarify`, and out-of-scope queries to `out_of_domain`; a `rag-ml-inference` reranker outage degrades gracefully to RRF-fused scores; a forced Cypher/PPR timeout with healthy Neo4j vector index yields `degradation_tier = vector_bm25`, and an open Neo4j circuit breaker yields `degradation_tier = bm25`, not an error. |
| **AC-FR-04** | A `DROP TABLE`, `ATTACH`, `WITH RECURSIVE`, `range()`, second statement, or `COPY` in generated SQL is rejected before execution; an unauthorized `table_id` cannot be mounted; a 10 s query is terminated at 5 s. |
| **AC-FR-05** | Every emitted sentence has at least one valid `evidence_id`; an answer containing `![](http…)` has that element stripped; a question about absent facts returns an abstention listing those facts; conflicting or superseded documents surface both claims with validity dates and citations; PDF, SQL (`safe_sql` + rows), and graph (`graph_path` subgraph) citations resolve to verifiable payloads; 6-type user feedback persists on turns/claims and supports admin triage; a `rag-ml-inference` DeBERTa NLI outage fails closed with `503 DEGRADED_SERVICE` without emitting unverified claims. |
| **AC-FR-06** | A pronoun in turn 3 resolves against turn 2; revoked prior-turn documents do not leak into subsequent turns; context above 75% compresses without orphaning a tool-call pair; a dropped SSE connection resumes from `Last-Event-ID`. |
| **AC-FR-07** | A repeated identical query by the same principal scope hits Layer 4 in under 100 ms; two same-role users with different ACLs never share cached results; any document/ACL mutation makes the prior key unresolvable; a near-identical query with different numbers does not return the cached answer. |
| **AC-FR-08** | A tenant A user cannot retrieve, cite or infer tenant B content through any path; an explicit deny overrides an allow; no `tenant_id` appears in any tool schema; retrieved evidence and metadata are wrapped in per-request spotlighting nonces; Presidio NER masking via `rag-ml-inference` runs before external model calls and fails closed (`503 DEGRADED_SERVICE`) on outage for `pii_vault_enabled` tenants; `security_audit_logs` writes fail closed on DB failure; HITL entity-merge curation, `tenant_glossaries` CRUD, and `dsar_jobs` export/erasure work end to end. |
| **AC-FR-09** | An invited user registers via a single-use token, logs in under `(tenant_slug, email, password)` or OIDC PKCE + SSRF-validated JWKS + JIT sync, refreshes strictly matching session `client_mode` (`HttpOnly` cookie with `Origin` CSRF check vs explicit token mode), and immediately loses API access on `POST /v1/auth/logout`, `password/change` (`auth:revoked:sid:{sid}`), admin deactivation (`auth:revoked:principal:...`), or tenant suspension (`auth:revoked:tenant:{tenant_id}`), while a `REDIS_AUTH_URL` outage fails closed with `503`; replaying a rotated refresh token revokes the entire session family; break-glass login via `POST /v1/auth/break-glass/login` clamps JWT `exp <= break_glass_expires_at` (max 1 h), is rejected on `/v1/auth/login`, and is excluded from `409 LAST_ADMIN_PROTECTED`; a newly uploaded document defaults to `private`, switching `restricted` → `private` removes existing `allow` grants, ownership transfer requires an active `analyst`/`tenant_admin` on a non-`deleted` doc and rejects `deny`-matched targets (`409 TARGET_DENIED`), and section-level `deny` ACLs auto-carry on `v2` by `section_path` (`409 SECTION_DENY_REVIEW_REQUIRED` for unmatched paths) and block raw PDF `/download` (`403 SECTION_DENY_DOWNLOAD_BLOCKED`). |
| **AC-NR** | Each of NR-01 … NR-06 has an adversarial test that fails if the prohibition is violated. |
| **AC-NFR-01** | Tier-4 load benchmarks meet semantic cache < 100 ms, first SSE < 400 ms, `rag-ml-inference` RPC P95 < 250 ms, fast-path P95 < 2.0 s, and multi-hop P95 < 8.0 s at 50 concurrent sessions. |
| **AC-NFR-02** | The Tier-3 smoke suite passes all four quality thresholds (`faithfulness`, `citation_precision`, `factual_correctness`, `multi_hop_recall`) against the pinned judge and committed baseline, and canary rehearsal auto-rolls back on a > 3% `nli_pass_rate` drop. |
| **AC-NFR-03** | The Tier-2 isolation suite passes with a non-superuser `aegis_app` role, RLS enabled on all 41 tenant-scoped tables (42 tables total including `tenants` and `dsar_jobs`), composite tenant FKs, and DuckDB sandbox isolation tests green. |
| **AC-NFR-04** | Monthly availability meets 99.9%, degradation fallback tests pass without 500s, Tier-4 synthetic SLO-burn check passes, and a 50-file batch from Tenant A does not starve Tenant B's interactive queries. |
| **AC-NFR-05** | Unit tests trip `max_iterations=3`, `max_total_tokens=32000`, `max_tool_calls=10`, per-tenant TPM/RPM rate limits, and 1,024-dim Matryoshka truncation at exact bounds, and startup rejects any unpinned model alias. |
| **AC-NFR-06** | Single-document and user GDPR DSAR export/erasure jobs (`dsar_jobs`, `GET /v1/admin/dsar/jobs/{job_id}`) and out-of-band tenant-wide erasure (`aegis-admin tenant erase`) pass post-erasure abstention and post-PITR erasure-manifest replay checks across all three scopes, WORM audit logs survive tenant KMS key destruction under `AUDIT_KMS_KEY_ID`, ZDR headers are verified, and synthetic PII never leaks into logs/traces or mocked external providers for PII-vault tenants. |
| **AC-NFR-07** | Automated Playwright + `axe-core` UI E2E checks pass WCAG 2.1 AA with zero serious/critical violations across `UI-01`–`UI-10`, and UI tests verify dates, numbers, and monetary units render from `tenant_settings.locale`. |
| **AC-NFR-08** | Every failure mode in [OPERATIONS.md](OPERATIONS.md) §6 maps to an active metric/alert, Tier-1 redaction/audit canary tests confirm zero C2/C3 or identity leakage in `ADR-0011` structured C1 JSON logs, nightly reconciler reports zero orphans, and end-to-end W3C `trace_id` correlation passes Tier-2 verification. |

An acceptance criterion is satisfied only by a test that **fails when the behaviour is reverted**.

---

## 8. Traceability

Requirement → design → work package → table → endpoint → test mapping is maintained in
[TRACEABILITY.md](TRACEABILITY.md). That matrix, not this document, is the audit artifact for
coverage.

