> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-SRS-001 (1 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-09 · **Index:** [docs/README.md](README.md)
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
entailment; structured abstention; 4-layer caching with O(1) invalidation; multi-tenant isolation
enforced before retrieval; evaluation gates in CI; canary release.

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
| [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) | — | API problem-details envelope ([API Documentation.md](API%20Documentation.md) §5.4) |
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

* **Business Analyst (end user):** uploads project folders (20 to 50+ files), conducts multi-turn
  Q&A, inspects streaming agent reasoning steps, and clicks inline citations to verify exact PDF
  bounding boxes, SQL tables and graph paths.
* **Tenant Administrator:** manages access-control policies, reviews borderline entity-resolution
  merges in the HITL queue, maintains domain synonym glossaries, and triggers document deletions
  or compliance purges.
* **Platform / AI Engineer:** manages prompt versions in Langfuse, monitors Ragas and NLI
  faithfulness telemetry, runs CI/CD regression gates, and oversees canary deployments and
  embedding migrations.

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

### 2.3 Constraints, assumptions and dependencies

**Assumptions** — if any is false, the requirements must be renegotiated:

1. Tenants supply documents in supported formats and accept that scanned pages require OCR.
2. An external LLM/VLM provider is reachable through the gateway; air-gapped deployments
   substitute self-hosted weights ([ADR-0007](adr/0007-compliance-baseline.md)).
3. Users authenticate through an OIDC-compatible IdP issuing JWTs with `sub`, `tenant_id` and
   `roles` claims.
4. The deployment is a single Kubernetes cluster sized per [SyRS.md](SyRS.md) §2.1, serving at
   most 50 tenants and 50 concurrent sessions ([ADR-0006](adr/0006-deployment-baseline.md)).
5. Documents are largely English-language; multilingual retrieval is not a v1 requirement.

**Constraints:**

1. Tenant isolation is non-negotiable and must be enforced in storage, not only in application
   filters.
2. Every generated SQL statement must be read-only and bounded.
3. No external URL or image link may be emitted in an answer — that is an exfiltration channel.
4. Hard spend ceilings (NFR-05) may not be raised per tenant without an ADR.

**Dependencies:** PostgreSQL 16, Neo4j 5.20, Redis Stack/Valkey, S3/MinIO, an OIDC IdP, an
LLM/VLM provider (or self-hosted equivalents), Langfuse.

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
| **FR-01** | Secure multi-format ingestion | The system **shall** issue tenant-scoped presigned S3 upload URLs, verify file magic bytes, enforce ZIP/XML decompression ceilings, scan uploads with ClamAV, and parse PDF/DOCX/XLSX/PPTX/CSV/image files using layout-aware Docling extraction and VLM chart captioning. |
| **FR-02** | Multi-store indexing & lifecycle | The system **shall** deduplicate files by SHA-256, create contextual parent-child chunks, export tabular sheets to S3 Parquet, extract bi-temporal graph entities and triples into PostgreSQL `entity_relations` and Neo4j with `source_version_ids` provenance, execute write-then-retract updates, and perform soft-delete 30-day grace retention (with restore-on-reupload) plus reference-counted / tombstone GDPR erasure. |
| **FR-03** | Adaptive hybrid retrieval | The system **shall** classify query complexity (`single_hop`, `multi_hop`, `aggregation`, `global_thematic`, `clarify`, `out_of_domain`) and route simple lookups to a fast single-hop Vector + BM25 + rerank path, and cross-document, thematic, or quantitative queries to a bounded multi-hop planner/verifier loop across Neo4j, DuckDB SQL and PPR-based graph retrieval. |
| **FR-04** | Sandboxed agentic SQL | The system **shall** validate LLM-generated DuckDB queries via a `sqlglot` read-only AST allowlist, materialize only authorized Parquet tables into memory-capped `TEMP TABLE`s via short-lived presigned URLs, and disable all DuckDB external access before execution ([ADR-0010](adr/0010-python-sandbox-and-duckdb-isolation.md)); optional Python analytics is deferred from v1 and never runs in-process. |
| **FR-05** | Citation auditing & verification UX | The system **shall** produce structured per-sentence claims, verify entailment with a local NLI model, strip external URLs and Markdown image links, abstain with a named list of missing facts when evidence is insufficient, and return `bbox`, `anchor_quote`, `safe_sql` and subgraph payloads for click-to-verify UI. |
| **FR-06** | Multi-turn memory & SSE streaming | The system **shall** persist thread state, resolve ambiguous pronouns from recent turns, compress context above 75% of budget without splitting a tool-call pair, and stream step-status events over SSE with resume support. |
| **FR-07** | 4-layer caching & invalidation | The system **shall** implement content-addressed ingestion caching, deterministic tool micro-caching, KV-prefix-ordered prompts, and ACL-partitioned semantic response caching with numeric/entity collision guardrails — all invalidated in O(1) via a per-tenant monotonic `corpus_epoch`. |
| **FR-08** | Zero-trust security, privacy & governance | The system **shall** enforce pre-retrieval ACLs across PostgreSQL (RLS), Neo4j (path-wide checks) and DuckDB; wrap retrieved data in randomized spotlighting tags; mask PII locally before any external model call; write immutable security audit records; and support HITL entity curation. |

**Explicit negative requirements** (what the system shall *not* do — these are testable too):

| ID | Requirement |
| :--- | :--- |
| NR-01 | The system **shall not** emit an external URL or Markdown image link in any answer. |
| NR-02 | The system **shall not** execute a generated SQL statement that is not a single `SELECT`. |
| NR-03 | The system **shall not** include `tenant_id` or `roles` in any LLM tool schema or prompt body. |
| NR-04 | The system **shall not** serve a cached answer whose key predates the current `corpus_epoch`. |
| NR-05 | The system **shall not** return a claim whose cited `chunk_id` does not exist in the retrieved authorized set. |

---

## 4. Non-functional requirements

| ID | Quality attribute | Target threshold |
| :--- | :--- | :--- |
| **NFR-01** | Query latency | Semantic cache hit < 100 ms; first SSE status event < 400 ms; fast-path P95 < 2.0 s; multi-hop P95 < 8.0 s. |
| **NFR-02** | Retrieval & grounding quality | CI merge gates: Ragas faithfulness ≥ 0.90, citation_precision ≥ 0.92, factual_correctness ≥ 0.80, multi_hop_recall ≥ 0.85. Live canary `nli_pass_rate` ≥ 0.88, with automatic rollback on a drop > 3%. |
| **NFR-03** | Security & isolation | Zero cross-tenant reads across all stores; DuckDB `statement_timeout = 5s`, memory cap (`DUCKDB_MEMORY_LIMIT_MB`), `temp_directory=''`, and `enable_external_access = false`; if Python microVM execution is enabled post-v1, `--network=none`, `--cap-drop=ALL`. |
| **NFR-04** | Resilience & degradation | 99.9% API availability; automatic degradation ladder (Hybrid Graph+Vector+SQL → Vector+BM25 → BM25); per-tenant worker bulkheads preventing batch starvation. |
| **NFR-05** | FinOps & budget controls | Hard agent ceilings (`max_iterations = 3`, `max_total_tokens = 32,000`, `max_tool_calls = 10`); per-tenant TPM/RPM limits; Matryoshka embeddings (512 → 1,024 dims). |
| **NFR-06** | Compliance & erasure | Per-tenant KMS key enabling cryptographic erasure; ZDR headers on every external provider call; automated PII scrubbing on traces. |
| **NFR-07** | Accessibility | The verification UI meets WCAG 2.1 AA: keyboard-navigable citations, focus-visible highlight regions, and a text alternative for every bbox highlight. |
| **NFR-08** | Operability | Every failure mode in [OPERATIONS.md](OPERATIONS.md) §6 is detectable from a metric or alert; the reconciler reports zero drift at steady state. |

**Measurement.** NFR-01, NFR-02 and NFR-05 are asserted in CI per [TESTING.md](TESTING.md);
NFR-03 and NFR-06 are asserted by the Tier-2 security suite; NFR-04 and NFR-08 are operational
SLOs reviewed monthly. See [TRACEABILITY.md](TRACEABILITY.md) §2.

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

A full UI/UX specification is a tracked gap ([README.md](README.md) §6).

### 5.2 Hardware interfaces

None beyond standard server hardware. GPU is optional for the worker tier
([SyRS.md](SyRS.md) §2.1).

### 5.3 Software interfaces

| Interface | Direction | Contract |
| :--- | :--- | :--- |
| OIDC identity provider | inbound | JWT with `sub`, `tenant_id`, `roles`; JWKS rotation supported |
| LLM / VLM provider | outbound | Through the internal gateway only; ZDR enforced; pinned model id |
| S3 / MinIO | bidirectional | Presigned PUT for upload, presigned GET for Parquet, SSE-KMS |
| PostgreSQL | internal | RLS-enforced app role, no `BYPASSRLS` |
| Neo4j | internal | Least-privilege role; tenant-scoped node keys |
| Redis | internal | Epoch counters and cache layers |
| Langfuse | outbound | Redacted traces and prompt registry |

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
currency render from the tenant locale, and every monetary figure carries its unit.

---

## 7. Verification and acceptance

### 7.1 Verification methods

| Method | Meaning | Applied to |
| :--- | :--- | :--- |
| **Test** | Executed automated assertion | FR-01 … FR-08, NFR-01 … NFR-06 |
| **Demonstration** | Observed behaviour in a running system | UI-01 … UI-06, FR-05 verification UX |
| **Inspection** | Review of an artifact against a named document | NFR-03 (RLS policies), NFR-06 (key policy), NR-03 |
| **Analysis** | Computed from measurements over a period | NFR-04 availability, NFR-08 operability |

### 7.2 Acceptance criteria

| ID | Acceptance criterion |
| :--- | :--- |
| **AC-FR-01** | A 50-file mixed-format batch (PDF, DOCX, XLSX, PPTX, CSV, PNG) ingests end to end; a file with a spoofed extension is rejected at quarantine; a zip bomb exceeding the ratio cap is rejected without decompression. |
| **AC-FR-02** | Re-uploading byte-identical content creates no duplicate; uploading v2 keeps v1 answerable until v2 is fully indexed; soft-deleting v1 hides it immediately while a byte-identical re-upload within 30 days restores access without re-parsing; GDPR erasure tombstones content while preserving audit lineage. |
| **AC-FR-03** | The router sends a single-fact question to the fast path and a cross-document comparison to the multi-hop path; the multi-hop path never exceeds `max_iterations`; a forced Neo4j timeout yields `degradation_tier = vector_bm25`, not an error. |
| **AC-FR-04** | A `DROP TABLE`, `ATTACH`, second statement or `COPY` in generated SQL is rejected before execution; an unauthorized `table_id` cannot be mounted; a 10 s query is terminated at 5 s. |
| **AC-FR-05** | Every emitted sentence has at least one valid `evidence_id`; an answer containing `![](http…)` has that element stripped; a question about absent facts returns an abstention listing those facts; a PDF citation resolves to a bbox on the correct page. |
| **AC-FR-06** | A pronoun in turn 3 resolves against turn 2; context above 75% compresses without orphaning a tool-call pair; a dropped SSE connection resumes from `Last-Event-ID`. |
| **AC-FR-07** | A repeated identical query hits Layer 4 in under 100 ms; any document mutation makes the prior key unresolvable; a near-identical query with different numbers does not return the cached answer. |
| **AC-FR-08** | A tenant A user cannot retrieve, cite or infer tenant B content through any path; an explicit deny overrides an allow; no `tenant_id` appears in any tool schema. |
| **AC-NR** | Each of NR-01 … NR-05 has an adversarial test that fails if the prohibition is violated. |
| **AC-NFR-02** | The Tier-3 smoke suite passes all three quality thresholds against the pinned judge and the committed baseline. |
| **AC-NFR-03** | The Tier-2 isolation suite passes with a non-superuser app role and RLS enabled on every tenant-scoped table. |

An acceptance criterion is satisfied only by a test that **fails when the behaviour is reverted**.

---

## 8. Traceability

Requirement → design → work package → table → endpoint → test mapping is maintained in
[TRACEABILITY.md](TRACEABILITY.md). That matrix, not this document, is the audit artifact for
coverage.






