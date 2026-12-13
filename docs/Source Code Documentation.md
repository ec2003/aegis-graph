> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-SRC-006 (6 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-13 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

## **6. Source Code Documentation**

**This is the target layout, not the current repository state.** The repository today contains a
single placeholder package at `src/aegis_graph/__init__.py`; WBS 1.2 replaces that placeholder with
a `uv` workspace covering `apps/api`, `apps/worker`, and `packages/core` as drawn below. Nothing in
this section should be read as a claim that code exists.


### **6.1 Monorepo Repository Layout**

```Plaintext  
aegisgraph/  
├── apps/  
│   ├── api/                        # Lightweight FastAPI + SSE service (Dockerfile.api)  
│   │   ├── main.py                 # App factory, JWT middleware, SecurityContext DI  
│   │   ├── middleware.py           # W3C trace_id edge binding, single-boundary ASGI logging  
│   │   ├── routers/                # documents.py, batches.py, chat.py, evidence.py, admin.py  
│   │   └── sse.py                  # LangGraph astream_events -> SSE frame serializer  
│   └── worker/                     # Heavy ML worker with baked models (Dockerfile.worker)  
│       ├── celery_app.py           # queue_heavy / queue_fast bulkheads & warm shutdown  
│       ├── tasks/                  # quarantine.py, ingest.py, outbox_relay.py, reconciler.py  
│       └── parsers/                # docling_parser.py, vlm_captioner.py, presidio_vault.py  
├── packages/  
│   └── core/                       # Shared domain logic, security, caching, agent graph  
│       ├── security/               # context.py, spotlighting.py, output_sanitizer.py, rls.py  
│       ├── observability/          # logging.py, redaction.py, tracing.py, audit.py (ADR-0011)  
│       ├── cache/                  # cache_manager.py (4-layer + corpus_epoch)  
│       ├── retrievers/             # neo4j_acl.py, duckdb_sandbox.py, hybrid_rerank.py  
│       ├── agent/                  # state.py, router.py, graph.py, nli_auditor.py  
│       └── db/                     # models.py, alembic/, cypher_migrations/  
├── prompts/                        # Versioned YAML prompt templates synced to Langfuse  
├── evals/                          # golden_set_smoke_20.jsonl, golden_set_full.jsonl, run_eval.py  
├── tests/  
│   ├── unit/                       # SQL AST guards, spotlighting, sanitizer, VCR mocks  
│   └── integration/                # Testcontainers (Postgres RLS, Neo4j ACL, Redis, MinIO)  
├── docker/                         # Dockerfile.api, Dockerfile.worker, docker-compose.yml  
├── scripts/                        # run_migrations.sh, deploy_canary.sh, verify_canary_health.py  
└── .github/workflows/ci-cd.yml     # 4-tier stratified CI/CD pipeline
```

### **6.2 Core Module & Class Reference**

| Module Path | Primary Class / Function | Responsibility & Key Contract |
| :---- | :---- | :---- |
| core/security/context.py | SecurityContext (frozen dataclass) | Server-injected (tenant_id, user_id, roles). Never exposed in LLM tool JSON schemas; passed explicitly to every DB/storage adapter. |
| core/security/spotlighting.py | SpotlightingGuard.wrap(items) | Generates a cryptographic per-request nonce and encapsulates untrusted evidence strings in <untrusted_data_{nonce}> blocks. |
| core/security/output_sanitizer.py | OutputSanitizer.clean(answer, ctx) | Strips external Markdown image links (![...](http...)) and raw external URLs, validates every cited evidence_id against ctx, and redacts leaked credential/secret patterns (authorized PII vault tokens are re-identified at the trusted API boundary per ADR-0008). |
| core/observability/logging.py | configure_logging(service, settings), get_logger() | Configures `structlog` wrapping Python `stdlib logging` (`ProcessorFormatter`) emitting `stdout`-only JSON in staging/prod (`console` in dev), `contextvars` binding (`trace_id`, `span_id`, `tenant_id`), static dotted event names, and third-party logger clamping (ADR-0011). |
| core/observability/redaction.py | RedactionProcessor, redact_payload(), sanitize_exception() | Shared fail-closed C2/C3 redaction engine for Application Logs, OTel spans, and Langfuse traces: bounded recursive key-denylisting, linear-time secret/URL/PII scrubbing, `show_locals=False` exception sanitization, `[REDACTION_ERROR]` fallback, and `LOG_REDACTION_STRICT` CI enforcement (`mypy --strict`, 100% branch coverage; ADR-0011). |
| core/observability/tracing.py | TraceContext, propagate_celery_headers(), create_outbox_span_links() | Mints/validates canonical W3C 32-hex `trace_id`/`span_id`, passes `trace_id` deterministically to OTel and Langfuse, handles Celery header and `transactional_outbox.trace_id` propagation, and enforces async bounded-queue fail-open telemetry export with fail-closed span drop on redaction error (ADR-0011). |
| core/observability/audit.py | SecurityAuditWriter.record(ctx, action, ...) | Enforces fail-closed, tenant-RLS-scoped writes into `security_audit_logs` (same ACID transaction for mutations, committed before response release on reads; `mypy --strict`, 100% branch coverage; ADR-0011). |
| core/cache/cache_manager.py | AgentCacheManager | Manages get_corpus_epoch, bump_corpus_epoch, @cached_tool decorator (Layer 2), and get/set_semantic_response with _extract_strict_tokens collision guardrails (Layer 4). |
| core/retrievers/duckdb_sandbox.py | execute_duckdb_secure(ctx, table_map, raw_sql) | Validates single SELECT via sqlglot, checks PostgreSQL ACLs, materializes 60s presigned Parquet URLs into memory-capped TEMP TABLEs (`temp_directory=''`, failing with 422 on overflow), runs SET enable_external_access = false, and returns bounded Markdown rows (ADR-0010). |
| core/retrievers/neo4j_acl.py | Neo4jACLRetriever.traverse(ctx, seed_keys) | Executes path-wide principal-filtered explicit-deny Cypher queries (`ANY(p IN rel.allowed_principals ...) AND NONE(p IN rel.denied_principals ...)`), returning authorized triples and passage bbox metadata. |
| core/agent/state.py | HybridAgentState, EvidenceItem, CitedSentence | Typed LangGraph state and Pydantic structured output schemas linking every synthesized sentence to verifiable evidence_ids. |
| core/agent/router.py | AdaptiveComplexityRouter.route(state) | Routes queries to fast single-hop vs. multi-hop Planner/Verifier branches and activates the Degradation Ladder on downstream circuit-breaker trips. |
| core/agent/nli_auditor.py | NLIAuditor.verify(sentences, evidence_lookup) | Runs local DeBERTa entailment scoring on (premise=evidence, hypothesis=sentence); triggers revision or abstention when score is below threshold. |
| worker/tasks/outbox_relay.py | OutboxRelayWorker.process_batch() | Polls PostgreSQL transactional_outbox, applies idempotent Neo4j upserts or reference-counted cascading deletes, and atomically increments Redis corpus_epoch. |

### **6.3 Essential Runtime Environment Variables**

| Variable | Component | Purpose |
| :---- | :---- | :---- |
| DATABASE_URL | api, worker | PostgreSQL connection string (with RLS-enforcing app role). |
| NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD | api, worker | Neo4j Bolt URI and least-privilege credentials. |
| REDIS_URL | api, worker | Redis Stack / Valkey URL for corpus_epoch and Layer 2/4 caches. |
| S3_ENDPOINT, S3_BUCKET, KMS_KEY_POLICY | api, worker | S3/MinIO object storage and per-tenant SSE-KMS configuration. |
| LLM_MODEL_FAST, LLM_MODEL_SYNTH | api, worker | Pinned model snapshot identifiers (floating aliases rejected at startup). |
| PARSER_VERSION, ONTOLOGY_VERSION | worker | Content-addressed artifact cache salt and backfill trigger versions. |

The table above is a summary. **The authoritative, executable environment contract is
[.env.example](../.env.example)** — every variable, its default, and its constraint. It includes
the six pinned model roles required by [ADR-0005](adr/0005-model-pinning-and-provider-policy.md):

| Role | Variable | Notes |
| :--- | :--- | :--- |
| Router / rewriter / entity disambiguation | `LLM_MODEL_FAST` | Dated snapshot; aliases rejected at startup |
| Synthesis / complex SQL | `LLM_MODEL_SYNTH` | Dated snapshot; KV-prefix caching assumed |
| NLI auditor | `NLI_MODEL` | Self-hosted weights plus digest |
| Embeddings | `EMBEDDING_MODEL` + `EMBEDDING_DIMENSIONS` | Matryoshka, truncated to 1,024 |
| Chart captioning | `VLM_MODEL` | Dated snapshot |
| Cross-encoder reranker | `RERANKER_MODEL` | Self-hosted weights plus digest |

Also required and omitted from the v1.0 table: `LOG_LEVEL`, `LOG_FORMAT`, `LOG_TRUST_TRACEPARENT`,
`LOG_REDACTION_STRICT`, `OTEL_EXPORTER_OTLP_ENDPOINT`, `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_BASE_URL`,
`LLM_ZERO_DATA_RETENTION`, `TENANT_TPM_LIMIT`, `TENANT_RPM_LIMIT`, `AGENT_MAX_TOOL_CALLS`,
`CELERY_BROKER_URL`, `QUEUE_HEAVY_CONCURRENCY`, `QUEUE_FAST_CONCURRENCY`, `DUCKDB_ROW_LIMIT`,
`SANDBOX_MICROVM_PROVIDER`, `DUCKDB_MEMORY_LIMIT_MB`, `DUCKDB_MAX_TABLE_BYTES`, `PII_VAULT_ENABLED`, `CLAMAV_HOST`, `JWT_JWKS_URL`,
`CORS_ALLOWED_ORIGINS`.

**Validation rule.** Configuration is validated at startup against a typed schema; an unknown
variable, a missing required value, or a model alias aborts the process rather than degrading
silently. Secrets are supplied by the platform secret manager, never from a committed file.

| AGENT_MAX_ITERATIONS, AGENT_MAX_TOKENS | api | Hard FinOps & Denial-of-Wallet caps (3 and 32000). |
| LANGFUSE_HOST, LANGFUSE_PUBLIC_KEY | api, worker | Observability, Prompt Registry, and canary health telemetry endpoint. |