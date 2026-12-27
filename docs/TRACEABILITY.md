# Requirements Traceability Matrix

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-14

ISO/IEC/IEEE 29148 §8.3 requires a traceability matrix from stakeholder need to verification.
This page is that matrix for AegisGraph. **A requirement with no test row is not done; a test
with no requirement is not justified.**

Legend: ✅ designed &middot; ◐ partial &middot; ✗ gap (tracked) &middot; — not applicable

---

## 1. Functional requirements

| FR | Requirement (owner: [SRS.md](SRS.md) §3) | Design | Work packages ([WBS.md](WBS.md)) | Tables | Endpoints | Test tier |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **FR-01** | Secure multi-format ingestion | [TDD.md](TDD.md) §4.2 | `1.1.1`, `2.1.1`, `2.1.2`, `2.1.4`, `6.1.4` | `documents`, `document_versions`, `ingestion_jobs` | `POST /documents/presign`, `POST /batches` | T1, T2 |
| **FR-02** | Multi-store indexing & lifecycle | [TDD.md](TDD.md) §4.2, §4.1B/C | `1.2.1`, `1.2.6`, `2.1.3`, `2.2.1`, `2.2.2`, `2.3.1`, `2.3.2`, `2.3.3`, `2.3.4` | `document_sections`, `document_chunks`, `extracted_tables`, `entities`, `entity_mentions`, `entity_relations`, `entity_merge_candidates`, `document_links`, `transactional_outbox` | `GET /batches/{id}`, `POST /documents/{id}/reindex`, `DELETE /documents/{id}` | T2 |
| **FR-03** | Adaptive hybrid retrieval | [TDD.md](TDD.md) §4.3, [ADR-0004](adr/0004-graph-indexing-strategy.md) | `1.2.2`, `2.3.2`, `2.3.3`, `3.1.1`, `3.1.2`, `3.1.3`, `3.2.1`, `3.2.2`, `3.2.3`, `3.3.1`, `3.3.2` | `document_chunks.search_tsv`, Neo4j `:Passage`, `:Entity`, `:RELATES_TO` | `POST /chat/sessions/{id}/query` | T1, T2, T3 |
| **FR-04** | Sandboxed agentic SQL (Python `3.2.4` deferred) | [TDD.md](TDD.md) §4.3, [ADR-0010](adr/0010-python-sandbox-and-duckdb-isolation.md) | `1.2.2`, `2.1.2`, `3.2.1`, `3.2.2`, `3.2.5` (`3.2.4` deferred) | `extracted_tables.parquet_key` | (internal DuckDB tool) | T1, T2 |
| **FR-05** | Citation auditing & verification UX | [TDD.md](TDD.md) §4.3, [API](API%20Documentation.md) §5.4 | `3.3.3`, `4.1.1`, `4.1.2`, `4.1.3`, `4.2.1`, `4.2.2`, `4.2.3`, `6.1.2`, `6.1.3` | `answer_claims`, `claim_citations`, `evidence_items`, `user_feedback` | `GET /evidence/{id}`, `POST /feedback` | T1, T3 |
| **FR-06** | Multi-turn memory & SSE streaming | [Architecture.md](Architecture.md) §3.2 | `3.1.3`, `3.2.3`, `6.1.1` | `qa_sessions`, `qa_turns`, LangGraph `checkpoints` | `POST /chat/sessions`, `GET/DELETE /chat/sessions/{id}`, SSE stream | T2, T3 |
| **FR-07** | 4-layer caching & invalidation | [TDD.md](TDD.md) §4.1C | `2.2.4`, `2.2.6` | `artifact_cache` (Redis keyspace + `corpus_epoch`) | — | T1, T2 |
| **FR-08** | Zero-trust security, privacy & governance | [THREAT-MODEL.md](THREAT-MODEL.md), [SECURITY.md](../SECURITY.md) | `1.2.4`, `1.2.7`, `2.2.3`, `2.2.5`, `4.1.1`, `4.2.2`, `4.2.3`, `5.2.3`, `6.1.3`, `6.1.4`, `6.2.4` | `tenant_settings`, `principals`, `principal_memberships`, `resource_acls`, `pii_vault_mappings`, `security_audit_logs` | `GET/PUT/DELETE /admin/acls`, `GET/POST /admin/entities/*`, `POST /admin/dsar/*` | T1, T2, T4 |

---

## 2. Non-functional requirements

| NFR | Threshold (owner: [SRS.md](SRS.md) §4) | Design / mechanism | Work packages ([WBS.md](WBS.md)) | Measured by | Gate |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **NFR-01** | Cache hit < 100 ms; first SSE pill < 400 ms; fast-path P95 < 2.0 s; multi-hop P95 < 8.0 s | 4-layer cache, KV-prefix ordering, parallel sub-queries | `1.1.2`, `2.2.4`, `2.2.6`, `5.2.1`, `5.2.2`, `6.1.1` | `eval_runs.p95_latency_ms`; load test | Tier 3 / nightly T4 |
| **NFR-02** | `faithfulness` ≥ 0.90; `citation_precision` ≥ 0.92; `factual_correctness` ≥ 0.80; `multi_hop_recall` ≥ 0.85; canary `nli_pass_rate` ≥ 0.88 | NLI auditor, symbolic guardrails, closed-world prompting, Ragas evals | `1.1.1`, `1.1.2`, `1.1.3`, `1.2.6`, `4.2.1`, `5.1.1`, `5.1.2`, `5.1.3`, `6.2.1`, `6.2.2` | `eval_runs.*_avg`; live canary `nli_pass_rate` | **Tier 3 blocks merge**; canary auto-rollback |
| **NFR-03** | Zero cross-tenant reads; DuckDB 5 s / no external access; container hardening | RLS policies, path-wide ACL, `sqlglot` AST, DuckDB `TEMP TABLE` flags | `1.2.3`, `1.2.5`, `2.1.4`, `2.2.3`, `2.3.3`, `3.2.5`, `5.2.3`, `6.1.4`, `6.2.4` | Testcontainers RLS/ACL suite; red-team corpus; Trivy scan | Tier 1, Tier 2, Tier 4 |
| **NFR-04** | 99.9% availability; degradation ladder; Celery tenant bulkheads | Circuit breakers, `degradation_tier`, `queue_heavy`/`queue_fast` bulkheads, PITR DR | `1.2.3`, `1.2.5`, `2.1.1`, `3.1.1`, `3.3.2`, `6.2.1`, `6.2.4` | [OPERATIONS.md](OPERATIONS.md) SLO burn; chaos & DR drill | Tier 4 / Operational |
| **NFR-05** | `max_iterations=3`, `max_total_tokens=32000`, `max_tool_calls=10`; TPM/RPM quotas; Matryoshka dims | Hard agent ceilings, `LLMGateway` quotas & 6-role pins | `1.1.2`, `1.2.3`, `1.2.4`, `2.3.2`, `3.2.3` | Unit tests on ceiling & pin enforcement; gateway metrics | Tier 1 |
| **NFR-06** | Per-tenant KMS, crypto-shredding, ZDR headers, fail-closed C2/C3 redaction | [DATA-PRIVACY.md](DATA-PRIVACY.md), [ADR-0007](adr/0007-compliance-baseline.md), [ADR-0011](adr/0011-observability-logging-and-trace-correlation.md) | `1.2.3`, `1.2.4`, `1.2.7`, `2.1.3`, `2.2.5`, `4.2.3`, `5.2.1`, `6.1.4`, `6.2.4` | Canary leak tests; DSAR/crypto-shredding drill; audit immutability test | Tier 1, Tier 2, Operational |
| **NFR-07** | WCAG 2.1 AA accessibility across verification and admin UIs | Keyboard-navigable citations, focus-visible highlights, semantic ARIA | `1.2.6`, `6.1.2`, `6.1.3` | Automated axe/Playwright accessibility audit | Tier 1 / UI E2E |
| **NFR-08** | Zero-drift nightly reconciliation; structured C1 JSON logs; W3C `trace_id` correlation; operability | Outbox reconciler, `structlog` `stdout` JSON, W3C `trace_id`, runbooks | `1.1.3`, `1.2.5`, `1.2.7`, `2.3.1`, `2.3.4`, `5.2.1`, `6.2.1`, `6.2.3`, `6.2.4` | Reconciler drift check; Tier-2 async trace propagation test; runbook drill | Tier 2, Tier 4, Operational |

---

## 3. Explicit negative requirements

| NR | Prohibited behaviour (owner: [SRS.md](SRS.md) §3) | Mechanism & invariant | Work packages ([WBS.md](WBS.md)) | Test tier |
| :--- | :--- | :--- | :--- | :--- |
| **NR-01** | No external URL or Markdown image link in answers | Output sanitizer ([SECURITY.md](../SECURITY.md) I-7) | `4.2.3`, `5.2.3` | T1, T4 |
| **NR-02** | No generated SQL other than a single `SELECT` | `sqlglot` AST allowlist + DuckDB sandbox ([SECURITY.md](../SECURITY.md) I-5) | `1.2.2`, `3.2.5`, `5.2.3` | T1, T2, T4 |
| **NR-03** | No `tenant_id` or `roles` in LLM tool schemas or prompt arguments | Frozen server-injected `SecurityContext` ([SECURITY.md](../SECURITY.md) I-1) | `1.2.2`, `3.2.2`, `6.1.4` | T1 |
| **NR-04** | No cached answer predating current `corpus_epoch` | Atomic epoch key namespace & ACL bump ([TDD.md](TDD.md) §4.1C) | `2.2.4`, `2.2.6` | T1, T2 |
| **NR-05** | No cited claim pointing to a non-retrieved `chunk_id` / `evidence_id` | Symbolic validator & `claim_citations` FK lock ([SECURITY.md](../SECURITY.md) I-6) | `4.1.2`, `4.2.2` | T1, T3 |

---

## 4. User interface requirements

| UI | Verification UI contract (owner: [SRS.md](SRS.md) §5.1) | Work packages ([WBS.md](WBS.md)) | Test tier |
| :--- | :--- | :--- | :--- |
| **UI-01** | Keyboard-reachable inline citations announcing document and page | `1.2.6`, `6.1.2` | UI E2E / axe |
| **UI-02** | PDF `bbox` highlight scrolled into view on citation select | `2.1.2`, `6.1.2` | UI E2E |
| **UI-03** | Read-only SQL audit drawer displaying `safe_sql` and result rows | `3.2.5`, `4.1.2`, `6.1.2` | UI E2E |
| **UI-04** | Graph subgraph viewer rendering supporting multi-hop paths | `2.3.3`, `4.1.2`, `6.1.2` | UI E2E |
| **UI-05** | Discrete, ordered SSE reasoning step pills | `6.1.1`, `6.1.2` | T2, UI E2E |
| **UI-06** | Distinct abstention UI state surfacing `missing_facts` | `3.3.3`, `4.2.3`, `6.1.2` | T1, UI E2E |

---

## 5. Design decision → requirement coverage

Every binding decision must trace to at least one requirement, and vice versa.

| ADR | Decision | Satisfies |
| :--- | :--- | :--- |
| [0001](adr/0001-hybrid-multi-store-architecture.md) | Hybrid multi-store ownership | FR-02, FR-03, NFR-03 |
| [0002](adr/0002-queue-and-cross-store-propagation.md) | Celery + transactional outbox | FR-02, FR-07, NFR-04, NFR-08 |
| [0003](adr/0003-schema-of-record.md) | `Database Design.md` is schema of record | FR-02, FR-05, NFR-08 |
| [0004](adr/0004-graph-indexing-strategy.md) | Vector + BM25 + PPR; Leiden opt-in | FR-02, FR-03, NFR-01 |
| [0005](adr/0005-model-pinning-and-provider-policy.md) | Model pinning + `LLMGateway` abstraction | NFR-02, NFR-05, NFR-06 |
| [0006](adr/0006-deployment-baseline.md) | Compose dev / single-cluster k8s prod | NFR-01, NFR-04 |
| [0007](adr/0007-compliance-baseline.md) | GDPR + SOC 2 at v1 | FR-08, NFR-06 |
| [0008](adr/0008-acl-projection-and-pii-vault.md) | Principal graph ACL projection + HMAC PII vault | FR-08, NFR-03, NFR-06 |
| [0009](adr/0009-citation-locking-and-erasure-lifecycle.md) | SQL/table citation FK lock + two-tier delete/erasure | FR-02, FR-05, NFR-06, NR-05 |
| [0010](adr/0010-python-sandbox-and-duckdb-isolation.md) | DuckDB `TEMP TABLE` isolation + Python v1 deferral | FR-04, NFR-03, NR-02 |
| [0011](adr/0011-observability-logging-and-trace-correlation.md) | Structured application logging, W3C `trace_id`, fail-closed redaction & audit | FR-08, NFR-04, NFR-06, NFR-08 |

---

## 6. Traceability integrity rules

1. **No orphan requirement.** Every `FR`, `NFR`, `NR`, and `UI` row names at least one v1 work package and one test tier.
2. **No orphan work package.** All **54 of 54** v1 work packages in [WBS.md](WBS.md) map to at least one `FR`, `NFR`, `NR`, or `UI` row above (`3.2.4` is tracked as Deferred / Post-v1 under `FR-04`); a package with no requirement is scope creep and is either justified in an ADR or deleted.
3. **No unguarded threshold.** Every numeric threshold in [SRS.md](SRS.md) appears in a `Gate` cell here and is asserted somewhere in [TESTING.md](TESTING.md).
4. **Gaps are visible.** A `✗` row is allowed to exist, but never to be silent — it carries an owner and an action.

### Current gaps

| Gap | Action | Owner |
| :--- | :--- | :--- |
| `NFR-04` has no automated SLO-burn test yet | Implement synthetic-load SLO assertion in Tier 4 (`5.1.3`) | Platform / SRE |
| `FR-06` has no multi-turn fidelity metric yet | Add pronoun-resolution cases to the golden set (`5.1.1`) | QA / Eval |
| Cost per query target is unspecified (`eval_runs.total_cost_usd` column exists) | Define `$/query` target model in FinOps charter (`1.1.2`) | Product / FinOps |
