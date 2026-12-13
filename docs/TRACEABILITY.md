# Requirements Traceability Matrix

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-13

ISO/IEC/IEEE 29148 §8.3 requires a traceability matrix from stakeholder need to verification.
This page is that matrix for AegisGraph. **A requirement with no test row is not done; a test
with no requirement is not justified.**

Legend: ✅ designed &middot; ◐ partial &middot; ✗ gap (tracked) &middot; — not applicable

---

## 1. Functional requirements

| FR | Requirement (owner: [SRS.md](SRS.md)) | Design | Work packages | Tables | Endpoints | Test tier |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **FR-01** | Secure multi-format ingestion | [TDD.md](TDD.md) §4.2 | 2.1.1, 2.1.2 | `documents`, `document_versions`, `ingestion_jobs` | `POST /documents/presign`, `POST /batches` | T1, T2 |
| **FR-02** | Multi-store indexing & lifecycle | [TDD.md](TDD.md) §4.2, §4.1B/C | 2.1.3, 2.2.1, 2.3.1–2.3.3 | `document_sections`, `document_chunks`, `extracted_tables`, `entities`, `entity_mentions`, `entity_relations`, `entity_merge_candidates`, `document_links`, `transactional_outbox` | `GET /batches/{id}`, `DELETE /documents/{id}` | T2 |
| **FR-03** | Adaptive hybrid retrieval | [TDD.md](TDD.md) §4.3, [ADR-0004](adr/0004-graph-indexing-strategy.md) | 3.1.1, 3.1.2, 3.2.1, 3.2.2 | `document_chunks.search_tsv`, Neo4j `:Passage` | `POST /chat/sessions/{id}/query` | T3 |
| **FR-04** | Sandboxed agentic SQL (Python deferred) | [TDD.md](TDD.md) §4.3, [ADR-0010](adr/0010-python-sandbox-and-duckdb-isolation.md) | 3.2.1, 3.2.2, 3.2.4 | `extracted_tables.parquet_key` | (internal tool) | T1, T2 |
| **FR-05** | Citation auditing & verification UX | [TDD.md](TDD.md) §4.3, [API](API%20Documentation.md) §5.4 | 4.1.1–4.2.3 | `answer_claims`, `claim_citations`, `evidence_items` | `GET /evidence/{id}`, `POST /feedback` | T1, T3 |
| **FR-06** | Multi-turn memory & SSE streaming | [Architecture.md](Architecture.md) §3.2 | 6.1.1 | `qa_sessions`, `qa_turns` | `POST /chat/sessions`, `GET/DELETE /chat/sessions/{id}`, SSE stream | T2, T3 |
| **FR-07** | 4-layer caching & invalidation | [TDD.md](TDD.md) §4.1C | **◐ 2.2.4 (added)** | `artifact_cache` (Redis keyspace) | — | T2 |
| **FR-08** | Zero-trust security, privacy, governance | [THREAT-MODEL.md](THREAT-MODEL.md), [SECURITY.md](../SECURITY.md) | 2.2.3, 2.2.5, 4.2.2, 5.2.3 | `tenant_settings`, `principals`, `principal_memberships`, `resource_acls`, `pii_vault_mappings`, `security_audit_logs` | `PUT/DELETE /admin/acls`, `POST /admin/entities/resolve`, `POST /admin/dsar/*` | T1, T2, T4 |

> **Note on FR-07:** the v1.0 WBS had **no work package** for the 4-layer cache. It was added as
> **2.2.4** during this pass; see [WBS.md](WBS.md).

---

## 2. Non-functional requirements

| NFR | Threshold (owner: [SRS.md](SRS.md) §1.3) | Design / mechanism | Measured by | Gate |
| :--- | :--- | :--- | :--- | :--- |
| **NFR-01** | Cache hit < 100 ms; first SSE pill < 400 ms; fast-path P95 < 2.0 s; multi-hop P95 < 8.0 s | 4-layer cache, KV-prefix ordering, parallel sub-queries | `eval_runs.p95_latency_ms`; load test | Tier 3 / nightly T4 |
| **NFR-02** | faithfulness ≥ 0.90; citation_precision ≥ 0.92; factual_correctness ≥ 0.80; multi_hop_recall ≥ 0.85; canary `nli_pass_rate` ≥ 0.88 | NLI auditor, symbolic guardrails, closed-world prompting | `eval_runs.faithfulness_avg`, `citation_precision_avg`, `factual_correctness_avg`, `multi_hop_recall_avg`; canary metric | **Tier 3 blocks merge** |
| **NFR-03** | Zero cross-tenant reads; DuckDB 5 s / no external access | RLS policies, path-wide ACL, sqlglot AST, sandbox flags | Testcontainers RLS suite; red-team corpus | Tier 2, Tier 4 |
| **NFR-04** | 99.9% availability; degradation ladder; tenant bulkheads | Circuit breakers, `degradation_tier`, Celery bulkheads | [OPERATIONS.md](OPERATIONS.md) SLO burn; chaos drill | Operational |
| **NFR-05** | `max_iterations=3`, `max_total_tokens=32000`, `max_tool_calls=10`; TPM/RPM quotas | Hard agent ceilings, gateway quotas | Unit tests on ceiling enforcement; gateway metrics | Tier 1 |
| **NFR-06** | Per-tenant KMS, crypto-shredding, ZDR, PII scrubbing | [DATA-PRIVACY.md](DATA-PRIVACY.md), [ADR-0007](adr/0007-compliance-baseline.md) | DSAR drill; audit-log immutability test | Operational |

---

## 3. Design decision → requirement coverage

Every binding decision must trace to at least one requirement, and vice versa.

| ADR | Decision | Satisfies |
| :--- | :--- | :--- |
| [0001](adr/0001-hybrid-multi-store-architecture.md) | Hybrid multi-store ownership | FR-02, FR-03, NFR-03 |
| [0002](adr/0002-queue-and-cross-store-propagation.md) | Celery + transactional outbox | FR-02, FR-07, NFR-04 |
| [0003](adr/0003-schema-of-record.md) | `Database Design.md` is schema of record | FR-02, FR-05 |
| [0004](adr/0004-graph-indexing-strategy.md) | Vector + BM25 + PPR; Leiden opt-in | FR-03, NFR-01 |
| [0005](adr/0005-model-pinning-and-provider-policy.md) | Model pinning + provider gateway | NFR-02, NFR-05, NFR-06 |
| [0006](adr/0006-deployment-baseline.md) | Compose dev / single-cluster k8s prod | NFR-04 |
| [0007](adr/0007-compliance-baseline.md) | GDPR + SOC 2 at v1 | NFR-06 |
| [0008](adr/0008-acl-projection-and-pii-vault.md) | Principal graph ACL projection + HMAC PII vault | FR-08, NFR-03, NFR-06 |
| [0009](adr/0009-citation-locking-and-erasure-lifecycle.md) | SQL/table citation FK lock + two-tier delete/erasure | FR-02, FR-05, NFR-06 |
| [0010](adr/0010-python-sandbox-and-duckdb-isolation.md) | DuckDB TEMP TABLE isolation + Python v1 deferral | FR-04, NFR-03 |
| [0011](adr/0011-observability-logging-and-trace-correlation.md) | Structured application logging, W3C `trace_id`, fail-closed redaction & audit | FR-08, NFR-04, NFR-06, NFR-08 |

---

## 4. Traceability integrity rules

1. **No orphan requirement.** Every FR/NFR row names at least one work package and one test tier.
2. **No orphan work package.** Every WBS package maps to an FR/NFR; a package with no
   requirement is scope creep, and is either justified in an ADR or deleted.
3. **No unguarded threshold.** Every numeric threshold in [SRS.md](SRS.md) appears in a `Gate`
   cell here and is asserted somewhere in [TESTING.md](TESTING.md).
4. **Gaps are visible.** A `✗` row is allowed to exist, but never to be silent — it carries an
   owner and an action.

### Current gaps

| Gap | Action | Owner |
| :--- | :--- | :--- |
| NFR-04 has no automated SLO-burn test | Add a synthetic-load SLO assertion in Tier 4 | SRE |
| FR-06 has no multi-turn fidelity metric | Add pronoun-resolution cases to the golden set | QA/Eval |
| Cost per query target is unspecified (tracking column `eval_runs.total_cost_usd` added) | Define $/query target model in FinOps spec | FinOps |
