# Requirements Traceability Matrix

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-28

ISO/IEC/IEEE 29148 §8.3 requires a traceability matrix from stakeholder need to verification.
This page is that matrix for AegisGraph. **A requirement with no test row is not done; a test
with no requirement is not justified.**

---

## 1. Functional requirements

| FR | Requirement (owner: [SRS.md](SRS.md) §3) | Design | Work packages ([WBS.md](WBS.md)) | Tables | Endpoints | Test tier |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **FR-01** | Secure multi-format ingestion | [TDD.md](TDD.md) §4.2 | `1.1.1`, `2.1.1`, `2.1.2`, `2.1.4`, `6.1.2`, `6.1.4` | `documents`, `document_versions`, `ingestion_jobs`, `batches`, `batch_items` | `POST /v1/documents/presign`, `POST /v1/batches`, `GET /v1/batches`, `GET /v1/batches/{id}` | T1, T2, UI |
| **FR-02** | Multi-store indexing & lifecycle | [TDD.md](TDD.md) §4.2, §4.1B/C | `1.2.1`, `1.2.6`, `2.1.3`, `2.2.1`, `2.2.2`, `2.3.1`, `2.3.2`, `2.3.3`, `2.3.4` | `document_sections`, `document_chunks`, `extracted_tables`, `entities`, `entity_mentions`, `entity_relations`, `entity_merge_candidates`, `document_links`, `tenant_glossaries`, `transactional_outbox`, `outbox_dead_letters` | `POST /v1/documents/{id}/reindex`, `DELETE /v1/documents/{id}`, `POST /v1/documents/{id}/restore`, `GET/POST /v1/admin/entities/*`, `GET/POST/PATCH/DELETE /v1/admin/glossaries` | T1, T2 |
| **FR-03** | Adaptive hybrid retrieval | [TDD.md](TDD.md) §4.3, [ADR-0004](adr/0004-graph-indexing-strategy.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md) | `1.2.2`, `2.3.2`, `2.3.3`, `3.1.1`, `3.1.2`, `3.1.3`, `3.2.1`, `3.2.2`, `3.2.3`, `3.3.1`, `3.3.2`, `4.2.1` | `document_chunks.search_tsv`, Neo4j `:Passage`, `:Entity`, `:RELATES_TO`, `:CommunitySummary` | `POST /v1/chat/sessions/{id}/query` | T1, T2, T3 |
| **FR-04** | Sandboxed agentic SQL (Python `3.2.4` deferred) | [TDD.md](TDD.md) §4.3, [ADR-0010](adr/0010-python-sandbox-and-duckdb-isolation.md) | `1.2.2`, `2.1.2`, `3.2.1`, `3.2.2`, `3.2.5` (`3.2.4` deferred) | `extracted_tables.parquet_key` | (internal DuckDB tool) | T1, T2 |
| **FR-05** | Citation auditing, conflicts, feedback & verification UX | [TDD.md](TDD.md) §4.3, [API](API%20Documentation.md) §5.4, [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md) | `2.1.2`, `3.3.3`, `4.1.1`, `4.1.2`, `4.1.3`, `4.2.1`, `4.2.2`, `4.2.3`, `6.1.1`, `6.1.2`, `6.1.3`, `6.1.5` | `answer_claims`, `claim_citations`, `evidence_items`, `user_feedback`, `golden_eval_cases`, `eval_runs`, `eval_case_results` | `GET /v1/evidence/{id}`, `GET /v1/documents/{id}/download`, `GET /v1/documents/{id}/assets/{asset_id}`, `POST /v1/feedback`, `GET /v1/admin/feedback`, `PATCH /v1/admin/feedback/{id}` | T1, T2, T3, UI |
| **FR-06** | Multi-turn memory & SSE streaming | [Architecture.md](Architecture.md) §3.2, [TDD.md](TDD.md) §4.3, [ADR-0014](adr/0014-frontend-spa-architecture.md) | `3.1.3`, `3.2.3`, `5.2.1`, `6.1.1`, `6.1.2` | `qa_sessions`, `qa_turns`, `agent_trace_steps`, LangGraph `checkpoints` | `POST/GET/DELETE /v1/chat/sessions*`, SSE stream | T2, T3, UI |
| **FR-07** | 4-layer caching & invalidation | [TDD.md](TDD.md) §4.1C, [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md) | `2.2.4`, `2.2.6`, `2.2.7` | `artifact_cache`, `artifact_cache_refs`, `tenant_settings.corpus_epoch` (`REDIS_URL` `volatile-lru` keyspace + `corpus_epoch`) | — | T1, T2 |
| **FR-08** | Zero-trust security, privacy & governance | [THREAT-MODEL.md](THREAT-MODEL.md), [SECURITY.md](../SECURITY.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md) | `1.2.4`, `1.2.7`, `2.2.2`, `2.2.3`, `2.2.5`, `2.2.7`, `4.1.1`, `4.2.1`, `4.2.2`, `4.2.3`, `5.2.3`, `6.1.3`, `6.1.4`, `6.1.5`, `6.2.4` | `tenants`, `tenant_settings`, `tenant_glossaries`, `principals`, `principal_memberships`, `resource_acls`, `pii_vault_mappings`, `pii_vault_token_refs`, `dsar_jobs`, `security_audit_logs` | `GET /v1/admin/acls`, `/v1/documents/{id}/acls*`, `/v1/admin/entities/*`, `/v1/admin/glossaries*`, `/v1/admin/settings`, `POST /v1/admin/dsar/*`, `GET /v1/admin/dsar/jobs/{job_id}` | T1, T2, T4 |
| **FR-09** | Identity, hybrid auth, canonical roles & document ownership governance | [auth-and-access-control.md](auth-and-access-control.md), [TDD.md](TDD.md) §4.6, [ADR-0012](adr/0012-identity-authentication-and-access-control.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md) | `1.2.4`, `2.1.3`, `2.2.3`, `2.2.7`, `2.3.1`, `5.2.3`, `6.1.2`, `6.1.3`, `6.1.4` | `tenants`, `tenant_settings`, `documents` (`owner_principal_id`, `accessibility`), `principals`, `principal_memberships`, `local_credentials`, `auth_sessions`, `user_invitations`, `password_reset_tokens`, `tenant_auth_providers`, `resource_acls`, `security_audit_logs` | `/v1/auth/*` (incl. `POST /v1/auth/break-glass/login`), `GET /v1/documents`, `GET /v1/documents/{id}`, `GET /v1/documents/{id}/download`, `GET /v1/documents/{id}/sections`, `POST /v1/documents/{id}/restore`, `PATCH /v1/documents/{id}/accessibility`, `PATCH /v1/documents/{id}/owner`, `/v1/documents/{id}/acls*`, `/v1/admin/invitations/*`, `/v1/admin/users/*`, `/v1/admin/groups/*`, `GET /v1/admin/documents`, `/v1/admin/auth-provider`, `/v1/admin/settings`, `GET /v1/admin/audit-logs` | T1, T2, UI, T4 |

---

## 2. Non-functional requirements

| NFR | Threshold (owner: [SRS.md](SRS.md) §4) | Design / mechanism | Work packages ([WBS.md](WBS.md)) | Measured by | Gate |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **NFR-01** | Cache hit < 100 ms; first SSE pill < 400 ms; `rag-ml-inference` RPC P95 < 250 ms; fast-path P95 < 2.0 s; multi-hop P95 < 8.0 s | 4-layer cache, `rag-ml-inference`, KV-prefix ordering, parallel sub-queries | `1.1.2`, `2.2.4`, `2.2.6`, `4.2.1`, `5.2.1`, `5.2.2`, `6.1.1` | `eval_runs.p95_latency_ms`; Tier-4 load harness (`evals/run_load.py`) | Tier 4 load |
| **NFR-02** | `faithfulness` ≥ 0.90; `citation_precision` ≥ 0.92; `factual_correctness` ≥ 0.80; `multi_hop_recall` ≥ 0.85; canary `nli_pass_rate` ≥ 0.88 (auto-rollback > 3% drop) | `rag-ml-inference` DeBERTa NLI ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)), symbolic guardrails, closed-world prompting, Ragas evals | `1.1.1`, `1.1.2`, `1.1.3`, `1.2.6`, `4.2.1`, `4.2.2`, `5.1.1`, `5.1.2`, `5.1.3`, `6.2.1`, `6.2.2` | `eval_runs.*_avg`; `eval_case_results.required_facts_passed`; live canary `nli_pass_rate` | **Tier 3 blocks merge**; canary auto-rollback |
| **NFR-03** | Zero cross-tenant reads; DuckDB 5 s / no external access; container hardening | RLS (`USING` + `WITH CHECK` on all 41 tenant-scoped tables), composite FKs, per-doc Neo4j path ACL, `sqlglot` AST, DuckDB `TEMP TABLE` flags | `1.2.3`, `1.2.5`, `2.1.4`, `2.2.3`, `2.2.7`, `2.3.3`, `3.2.5`, `5.2.3`, `6.1.4`, `6.2.4` | Testcontainers RLS/ACL suite; red-team corpus; Trivy scan | Tier 1, Tier 2, Tier 4 |
| **NFR-04** | 99.9% availability; degradation ladder (`none` → `vector_bm25` → `bm25`); Celery tenant bulkheads | Circuit breakers, `qa_turns.degradation_tier`, `queue_heavy`/`queue_fast` bulkheads, PITR DR | `1.2.3`, `1.2.5`, `2.1.1`, `3.1.1`, `3.3.2`, `6.2.1`, `6.2.4` | [OPERATIONS.md](OPERATIONS.md) SLO burn; degradation/bulkhead tests; chaos & DR drill; `/v1/healthz`, `/v1/readyz`, `/v1/metrics` | Tier 1, Tier 4 / Operational |
| **NFR-05** | `max_iterations=3`, `max_total_tokens=32000`, `max_tool_calls=10`; TPM/RPM quotas; 1,024-dim Matryoshka embeddings | Hard agent ceilings, `LLMGateway` quotas & 6-role pins, FinOps `/v1/admin/usage` reporting | `1.1.2`, `1.2.3`, `1.2.4`, `2.3.2`, `3.2.3`, `3.3.1`, `6.1.3`, `6.1.5` | Tier-1 unit tests on ceilings, TPM/RPM rate limits, 1,024-dim Matryoshka truncation & pin enforcement ([TESTING.md](TESTING.md) §1); gateway metrics | Tier 1 |
| **NFR-06** | Per-tenant KMS, crypto-shredding, separate `AUDIT_KMS_KEY_ID`, ZDR headers, fail-closed C2/C3 redaction | [DATA-PRIVACY.md](DATA-PRIVACY.md), [ADR-0007](adr/0007-compliance-baseline.md), [ADR-0011](adr/0011-observability-logging-and-trace-correlation.md), [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md) | `1.2.3`, `1.2.4`, `1.2.7`, `2.1.3`, `2.2.5`, `4.2.1`, `4.2.3`, `5.2.1`, `6.1.4`, `6.1.5`, `6.2.4` | Canary leak tests; `dsar_jobs` (`document`/`user`) & `aegis-admin tenant erase` / post-PITR erasure-manifest drills; ZDR header & audit immutability tests | Tier 1, Tier 2, Operational |
| **NFR-07** | WCAG 2.1 AA accessibility across end-user and admin SPAs; tenant `locale` formatting | React 19 + Vite SPA (`apps/web/`), keyboard-navigable citations, focus-visible highlights, semantic ARIA, `tenant_settings.locale` ([ADR-0014](adr/0014-frontend-spa-architecture.md)) | `1.2.5`, `1.2.6`, `6.1.2`, `6.1.3` | Automated Playwright + `axe-core` audit & locale formatting tests ([TESTING.md](TESTING.md) §1) | UI E2E blocks merge |
| **NFR-08** | Zero-drift nightly reconciliation; structured C1 JSON logs; W3C `trace_id` correlation; fail-closed redaction/audit; operability | Outbox reconciler, `structlog` `stdout` JSON, W3C `trace_id`, fail-closed redaction/audit ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)), `/v1/healthz`, `/v1/readyz`, `/v1/metrics`, runbooks | `1.1.3`, `1.2.5`, `1.2.7`, `2.3.1`, `2.3.4`, `5.2.1`, `6.2.1`, `6.2.3`, `6.2.4` | Tier-1 redaction/audit canary tests; Tier-2 async trace propagation test; Tier-4 reconciler drift check; runbook drill | Tier 1, Tier 2, Tier 4, Operational |

---

## 3. Explicit negative requirements

| NR | Prohibited behaviour (owner: [SRS.md](SRS.md) §3) | Mechanism & invariant | Work packages ([WBS.md](WBS.md)) | Test tier |
| :--- | :--- | :--- | :--- | :--- |
| **NR-01** | No external URL or Markdown image link in answers | Output sanitizer running _after_ PII detokenization ([SECURITY.md](../SECURITY.md) I-7) | `4.2.3`, `5.2.3` | T1, T4 |
| **NR-02** | No generated SQL other than a single `SELECT` | `sqlglot` AST allowlist + DuckDB sandbox ([SECURITY.md](../SECURITY.md) I-5) | `1.2.2`, `3.2.5`, `5.2.3` | T1, T2, T4 |
| **NR-03** | No `tenant_id` or `roles` in LLM tool schemas or prompt arguments | Frozen server-injected `SecurityContext` ([SECURITY.md](../SECURITY.md) I-1) | `1.2.2`, `3.2.2`, `6.1.4` | T1 |
| **NR-04** | No cached answer predating current `corpus_epoch` or crossing principal scopes | Atomic epoch + `retrieval_epoch` + `effective_principal_scope_hash` key namespace ([TDD.md](TDD.md) §4.1C) | `2.2.4`, `2.2.6`, `2.2.7` | T1, T2 |
| **NR-05** | No cited claim pointing to a non-retrieved `evidence_id` (`chunk_id` or `table_id`), and no bypassing DeBERTa NLI on `rag-ml-inference` outage | Symbolic validator, fail-closed `MLInferenceClient.nli` & `claim_citations` composite FK lock ([SECURITY.md](../SECURITY.md) I-6, [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | `4.1.2`, `4.2.1`, `4.2.2` | T1, T2, T3 |
| **NR-06** | No plaintext credentials/tokens stored or logged; no cross-tenant auth/`BYPASSRLS` in `rag-api`; no silent `tenant_admin` read bypass on `private`/`restricted` documents | Argon2id + SHA-256 token hashes + fail-closed C2/C3 log/trace redaction + routing-prefixed RLS lookups + pre-retrieval accessibility/ACL policy ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md), [ADR-0012](adr/0012-identity-authentication-and-access-control.md), [SECURITY.md](../SECURITY.md) I-1/I-2/I-3/I-8) | `1.2.7`, `2.2.3`, `2.2.7`, `5.2.3`, `6.1.4` | T1, T2, T4 |

---

## 4. User interface requirements

| UI | Verification & application UI contract (owner: [SRS.md](SRS.md) §5.1) | Work packages ([WBS.md](WBS.md)) | Test tier |
| :--- | :--- | :--- | :--- |
| **UI-01** | Keyboard-reachable inline citations announcing document and page | `1.2.6`, `6.1.2` | UI E2E / axe |
| **UI-02** | PDF `bbox` highlight scrolled into view on citation select | `1.2.6`, `2.1.2`, `6.1.2` | UI E2E / axe |
| **UI-03** | Read-only SQL audit drawer displaying `safe_sql` and result rows | `1.2.6`, `3.2.5`, `4.1.2`, `6.1.2` | UI E2E / axe |
| **UI-04** | Graph subgraph viewer rendering supporting multi-hop paths | `1.2.6`, `2.3.3`, `4.1.2`, `6.1.2` | UI E2E / axe |
| **UI-05** | Discrete, ordered SSE reasoning step pills | `1.2.6`, `6.1.1`, `6.1.2` | T2, UI E2E |
| **UI-06** | Distinct abstention UI state surfacing `missing_facts` | `1.2.6`, `3.3.3`, `4.2.3`, `6.1.2` | T1, UI E2E |
| **UI-07** | Auth & session flows (`HttpOnly` refresh cookies, in-memory JWT, password rotation/reset, OIDC callback) | `1.2.6`, `6.1.2`, `6.1.4` | UI E2E / axe |
| **UI-08** | Document upload, batch status polling, lifecycle actions, ownership/accessibility & section-deny sharing drawers with tenant `locale` formatting | `1.2.6`, `2.1.3`, `6.1.2`, `6.1.4` | UI E2E / axe |
| **UI-09** | 6-type end-user feedback submission attached to turns or `claim_id`s | `1.2.6`, `6.1.1`, `6.1.2` | UI E2E / axe |
| **UI-10** | Tenant Admin & Governance Console (`tenant_admin`-only: users, groups, OIDC, ACLs, ER HITL, glossaries, feedback triage, `dsar_jobs`, audit logs, FinOps `/v1/admin/usage`) | `1.2.6`, `2.2.2`, `6.1.3`, `6.1.4`, `6.1.5` | UI E2E / axe |

---

## 5. Design decision → requirement coverage

Every binding decision must trace to at least one requirement, and vice versa.

| ADR | Decision | Satisfies |
| :--- | :--- | :--- |
| [0001](adr/0001-hybrid-multi-store-architecture.md) | Hybrid multi-store ownership | FR-02, FR-03, FR-05, FR-07, NFR-03 |
| [0002](adr/0002-queue-and-cross-store-propagation.md) | Celery + transactional outbox | FR-02, FR-07, NFR-04, NFR-08 |
| [0003](adr/0003-schema-of-record.md) | `Database Design.md` is schema of record | FR-02, FR-05, NFR-08 |
| [0004](adr/0004-graph-indexing-strategy.md) | Vector + BM25 + PPR; Leiden opt-in | FR-02, FR-03, FR-07, NFR-01, NFR-02 |
| [0005](adr/0005-model-pinning-and-provider-policy.md) | Model pinning + `LLMGateway` abstraction | NFR-02, NFR-05, NFR-06 |
| [0006](adr/0006-deployment-baseline.md) | Compose dev / single-cluster k8s prod | NFR-01, NFR-04 |
| [0007](adr/0007-compliance-baseline.md) | GDPR + SOC 2 at v1 | FR-08, NFR-06 |
| [0008](adr/0008-acl-projection-and-pii-vault.md) | Principal graph ACL projection + HMAC PII vault | FR-08, NFR-03, NFR-06 |
| [0009](adr/0009-citation-locking-and-erasure-lifecycle.md) | SQL/table citation FK lock + two-tier delete/erasure | FR-02, FR-05, NFR-06, NR-05 |
| [0010](adr/0010-python-sandbox-and-duckdb-isolation.md) | DuckDB `TEMP TABLE` isolation + Python v1 deferral | FR-04, NFR-03, NR-02 |
| [0011](adr/0011-observability-logging-and-trace-correlation.md) | Structured application logging, W3C `trace_id`, fail-closed redaction & audit | FR-08, NR-06, NFR-04, NFR-06, NFR-08 |
| [0012](adr/0012-identity-authentication-and-access-control.md) | Hybrid local/OIDC auth, canonical Tenant Roles, Document Owner & 3-tier Accessibility | FR-08, FR-09, NR-06, NFR-03, NFR-06 |
| [0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md) | `rag-ml-inference`, split `REDIS_AUTH_URL`, per-doc `:RELATES_TO` ACLs, principal-scoped caches, BM25-safe PII vault, exchange-only JWTs & email adapter | FR-02, FR-03, FR-05, FR-07, FR-08, FR-09, NR-04, NR-05, NR-06, NFR-01, NFR-02, NFR-03, NFR-06 |
| [0014](adr/0014-frontend-spa-architecture.md) | React 19 + TypeScript + Vite SPA (`apps/web/`), static hosting, v1 UI ownership & Playwright/axe tier | FR-01, FR-05, FR-06, FR-09, NFR-07, UI-01–UI-10 |

---

## 6. Traceability integrity rules

1. **No orphan requirement.** Every `FR`, `NFR`, `NR`, and `UI` row names at least one v1 work package and one test tier.
2. **No orphan work package.** All **56 of 56** v1 work packages in [WBS.md](WBS.md) (delivered across the re-sequenced Sprints 0–7) map to at least one `FR`, `NFR`, `NR`, or `UI` row above (`3.2.4` is tracked as Deferred / Post-v1 under `FR-04`); a package with no requirement is scope creep and is either justified in an ADR or deleted.
3. **No unguarded threshold.** Every numeric threshold in [SRS.md](SRS.md) appears in a `Gate` cell here and is asserted somewhere in [TESTING.md](TESTING.md).
4. **Gaps are visible.** Every tracked gap carries an owner and an action below.

### Current gaps

| Gap | Action | Owner |
| :--- | :--- | :--- |
| `NFR-04` has no automated SLO-burn test yet | Implement synthetic-load SLO assertion in Tier 4 (`5.1.3`) | Platform / SRE |
| `FR-06` has no multi-turn fidelity metric yet | Add pronoun-resolution cases to the golden set (`5.1.1`) | QA / Eval |
| Cost per query target is unspecified (`eval_runs.total_cost_usd` column exists) | Define `$/query` target model in FinOps charter (`1.1.2`) | Product / FinOps |
