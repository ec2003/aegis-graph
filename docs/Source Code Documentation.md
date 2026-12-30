> **Status:** Design Baseline v1.0 — Sprint 0 Scaffolded · **Doc ID:** AG-SRC-006 (6 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-30 · **Index:** [docs/README.md](README.md)
>
> Sprint 0 (`WBS 1.2.3`, `1.2.5`, `1.2.6`) scaffolded the `uv` workspace, split containers, local Compose stack, K8s base manifests, CI workflows, `core/config.py`, `core/llm/gateway.py`, `openapi.yaml`, `ontology.yaml`, and `prompts/`. Domain pipelines and routers remain target design; see the [roadmap](../README.md#roadmap) for current state.

## **6. Source Code Documentation**

**This is the target layout.** Sprint 0 (`WBS 1.2.5`) established the `uv` workspace covering
`apps/api`, `apps/ml-inference`, `apps/worker`, `apps/web`, `packages/core`, `infra/`, `prompts/`,
`docker/`, and `tests/unit/`. Modules not yet listed as implemented in the
[roadmap](../README.md#roadmap) (such as `core/security/`, `core/retrievers/`, `core/agent/`,
`core/db/`, and domain routers) remain target design until their owning sprints land.


### **6.1 Monorepo Repository Layout**

```plaintext
aegis-graph/
├── apps/
│   ├── api/                        # Lightweight FastAPI + SSE service (Dockerfile.api, zero ML weights)
│   │   ├── main.py                 # App factory, exchange-only JWT middleware, SecurityContext DI
│   │   ├── middleware.py           # W3C trace_id edge binding, single-boundary ASGI logging, rate limiter
│   │   ├── routers/                # auth.py, documents.py, batches.py, chat.py, evidence.py, feedback.py, admin.py, health.py
│   │   └── sse.py                  # LangGraph astream_events -> SSE frame serializer (id: {turn_id}:{seq})
│   ├── ml-inference/               # Dedicated stateless synchronous ML tier (Dockerfile.inference; ADR-0013)
│   │   ├── main.py                 # FastAPI HTTP/JSON RPC (/internal/v1/ner, /rerank, /nli)
│   │   └── models.py               # Pinned weight loader (Presidio NER, bge-reranker-v2-m3, DeBERTa NLI) & health checks
│   ├── worker/                     # Single Dockerfile.worker deployed as rag-worker-ingest & rag-worker-outbox
│   │   ├── celery_app.py           # queue_heavy (ingest) / queue_fast (outbox/governance) bulkheads & warm shutdown
│   │   ├── tasks/                  # quarantine.py, ingest.py, outbox_relay.py, reconciler.py, dsar_purge.py, acl_expiry.py, community_summary.py
│   │   └── parsers/                # docling_parser.py, vlm_captioner.py (zero Presidio weights; calls rag-ml-inference)
│   └── web/                        # React 19 + TypeScript + Vite SPA (ADR-0014)
│       ├── src/                    # Auth, Upload/Sharing, Verification Viewer (UI-01..10), Admin Console & FinOps
│       └── tests/e2e/              # Playwright + axe-core WCAG 2.1 AA suite
├── packages/
│   └── core/                       # Shared domain logic, security, caching, agent graph
│       ├── config.py               # Per-service/role Pydantic BaseSettings subclasses (extra="ignore" for OS/K8s vars)
│       ├── llm/                    # gateway.py (LLMGateway: provider abstraction, KV prefix, embedding fallback, TPM/RPM)
│       ├── ml/                     # client.py (MLInferenceClient: FastAPI HTTP/JSON client + timeouts + circuit breaker)
│       ├── storage/                # s3.py (S3StorageClient: versioned SSE-KMS raw/asset/Parquet I/O + URL validation)
│       ├── ingestion/              # entity_resolver.py (two-stage ER blocking, HITL candidates, :RESOLVES_TO isolation)
│       ├── graph/                  # community_summary.py (async queue_fast Leiden :CommunitySummary builder; ADR-0004)
│       ├── security/               # context.py, auth.py, rbac.py, rls.py, kms.py, pii_vault.py, spotlighting.py, output_sanitizer.py
│       ├── notifications/          # email.py (pluggable console/SMTP/webhook adapter; ADR-0013)
│       ├── cli/                    # admin.py (out-of-band `aegis-admin` tenant, suspension, bootstrap & erase CLI)
│       ├── observability/          # logging.py, redaction.py, tracing.py, audit.py (ADR-0011)
│       ├── cache/                  # cache_manager.py (4-layer effective_principal_scope_hash + corpus_epoch)
│       ├── retrievers/             # neo4j_acl.py, bm25.py, duckdb_sandbox.py, hybrid_rerank.py
│       ├── agent/                  # state.py, router.py, graph.py, nli_auditor.py
│       └── db/                     # models.py, alembic/, cypher_migrations/
├── prompts/                        # Versioned YAML prompt templates synced to Langfuse
├── evals/                          # golden_set_smoke_20.jsonl, golden_set_full.jsonl, run_eval.py, run_load.py
├── infra/                          # IaC manifests: K8s Deployments (rag-worker-ingest, rag-worker-outbox, quarantine-clamav), NetworkPolicies (ADR-0006)
├── tests/
│   ├── unit/                       # SQL AST guards, spotlighting, sanitizer, auth/RBAC, VCR mocks
│   ├── integration/                # Testcontainers (Postgres RLS, Neo4j per-doc ACL, Redis Cache/Auth, ML Inference, ClamAV, MinIO)
│   └── redteam/                    # Indirect prompt-injection & cross-tenant adversarial suite
├── docker/                         # Dockerfile.api, Dockerfile.inference, Dockerfile.worker (ingest & outbox workloads), docker-compose.yml
├── scripts/                        # check-docs.ps1, run_migrations.sh, deploy_canary.sh, verify_canary_health.py
└── .github/workflows/              # docs.yml, ci-cd.yml (4-tier + UI E2E stratified CI/CD pipeline)
```

### **6.2 Core Module & Class Reference**

| Module Path | Primary Class / Function | Responsibility & Key Contract |
| :--- | :--- | :--- |
| `core/config.py` | `ApiSettings`, `WorkerIngestSettings`, `WorkerOutboxSettings`, `MlInferenceSettings`, `AdminCliSettings` | Per-service/role Pydantic `BaseSettings` subclasses loaded from [.env.example](../.env.example) using `extra="ignore"` for standard OS/K8s env vars; validates role-scoped secrets, immutable ADR-0005 model pins, `AUTH_COOKIE_SECURE=true` in `staging`/`production`, `DEV_SEED_ADMIN_ENABLED=false` outside `development`, and `SANDBOX_MICROVM_PROVIDER=disabled` in v1. |
| `core/llm/gateway.py` | `LLMGateway` | Provider-agnostic LLM & embedding adapter (`LLM_PROVIDER`, optional `EMBEDDING_PROVIDER`/`EMBEDDING_API_KEY` fallback), KV-prefix prompt ordering, per-tenant TPM/RPM rate limiting, ZDR enforcement, and immutable ADR-0005 pin validation. |
| `core/ml/client.py` | `MLInferenceClient` | FastAPI HTTP/JSON client to `rag-ml-inference` (`/internal/v1/ner` 2 s, `/internal/v1/rerank` 3 s, `/internal/v1/nli` 5 s) with circuit breaker, fail-closed `503 DEGRADED_SERVICE` on Presidio NER (`pii_vault_enabled`) & DeBERTa NLI, and graceful RRF fallback on `bge-reranker-v2-m3`. |
| `core/storage/s3.py` | `S3StorageClient` | Versioned S3/MinIO object store adapter enforcing per-tenant SSE-KMS, presigned PUT/GET generation, scheme/host/bucket & tenant prefix validation, and ref-counted version purging. |
| `core/ingestion/entity_resolver.py` | `EntityResolver` | Two-stage entity blocking (normalized Levenshtein + embeddings), exact-ID auto-merge, LLM disambiguation, HITL `entity_merge_candidates` queueing, and ACL-isolated `:RESOLVES_TO` projection. |
| `core/graph/community_summary.py` | `CommunitySummaryBuilder` | Asynchronous Celery `queue_fast` builder (on `rag-worker-outbox`) for lazy Leiden `:CommunitySummary` nodes stamped with `corpus_epoch` and scoped to `accessibility = 'tenant'` or single ACL buckets (ADR-0004). |
| `core/security/context.py` | `SecurityContext` (frozen dataclass) | Server-injected `(tenant_id, user_principal_id, role, effective_principal_ids, auth_session_id, auth_method)`. Never exposed in LLM tool JSON schemas; passed explicitly to every DB/storage adapter. |
| `core/security/rls.py` | `tenant_session(ctx)` | Binds `SET LOCAL app.current_tenant_id = :tenant_id` on every `aegis_app` PostgreSQL transaction and enforces zero-`BYPASSRLS` tenant scoping (`mypy --strict`, 100% branch coverage). |
| `core/security/auth.py` | `AuthService`, `TokenService`, `OIDCProviderClient` | Exchange-only asymmetric `EdDSA`/`RS256` JWT minting/verification, Argon2id (under `ARGON2_MAX_CONCURRENCY`), dedicated break-glass login (`break_glass_expires_at` clamp, rejected on `/login`), `client_mode` (`cookie` vs `token`) enforcement, `HttpOnly`-only browser cookie + `Origin` CSRF validation, routing-prefixed opaque tokens (`ag_rt_`/`ag_inv_`/`ag_rst_`), refresh family reuse detection, SSRF-validated OIDC PKCE, and fail-closed `REDIS_AUTH_URL` revocation (`jti`/`sid`/`principal`/`tenant`/`global_before`; `mypy --strict`, 100% branch coverage; ADR-0012, ADR-0013). |
| `core/security/rbac.py` | `RBACAuthorizer`, `DocumentAccessPolicy` | Enforces the canonical 3-role RBAC matrix (`tenant_admin`, `analyst`, `viewer`), last-admin protection (excluding break-glass admins), transferable `owner_principal_id` (`409 TARGET_DENIED`), 3-tier `accessibility` (`private`/`restricted`/`tenant`; `restricted -> private` deletes `allow` grants), `read`/`write`/`admin` + `deny`-only `ltree` section ACLs (`v2` carry-over gate & PDF `/download` block), unconditional explicit-deny, and zero silent `tenant_admin` read bypass (`mypy --strict`, 100% branch coverage; ADR-0012). |
| `core/security/kms.py` | `KMSClient` | Envelope encryption/decryption wrapper for per-tenant data keys (`tenant_settings.kms_key_id`), `tenant_settings.pii_hmac_key_ciphertext`, and platform WORM audit key (`AUDIT_KMS_KEY_ID`). |
| `core/security/pii_vault.py` | `PIIVaultClient` | Calls `rag-ml-inference` (`/internal/v1/ner`, single NER weight owner) for span detection, computes deterministic BM25-safe `PII_<TYPE>_<hash8>` tokens via KMS-wrapped `tenant_settings.pii_hmac_key_ciphertext`, persists encrypted mappings in `pii_vault_mappings` + `pii_vault_token_refs`, and performs boundary detokenization (ADR-0008, ADR-0013). |
| `core/notifications/email.py` | `EmailNotifier` | Pluggable transactional email adapter (`console` / `smtp` with `SMTP_USE_TLS` / HMAC-signed `webhook`) delivering single-use `ag_rst_*` password reset links and high-priority admin security alerts (ADR-0013). |
| `core/cli/admin.py` | `TenantAdminCLI` (`aegis-admin`) | Out-of-band operator CLI (`DATABASE_ADMIN_URL`) for tenant creation, suspension, KMS binding, single-use 24 h bootstrap admin invite issuance, time-boxed break-glass enablement, and tenant-wide crypto-shredding offboarding (`aegis-admin tenant erase`; ADR-0012, ADR-0013). |
| `core/security/spotlighting.py` | `SpotlightingGuard.wrap(items)` | Generates a cryptographic per-request nonce and encapsulates untrusted evidence strings and document metadata in `<untrusted_data_{nonce}>` blocks. |
| `core/security/output_sanitizer.py` | `OutputSanitizer.clean(answer, ctx)` | Runs _after_ authorized PII detokenization and _before_ emitting both `event: evidence_trace` and `event: answer`: strips external Markdown image links (`![...](http...)`) and raw external URLs, validates every cited `evidence_id` against `ctx`, and redacts leaked credential/secret patterns. |
| `core/observability/logging.py` | `configure_logging(service, settings)`, `get_logger()` | Configures `structlog` wrapping Python `stdlib logging` (`ProcessorFormatter`) emitting `stdout`-only JSON in staging/prod (`console` in dev), `contextvars` binding (`trace_id`, `span_id`, `tenant_id`), static dotted event names, and third-party logger clamping (ADR-0011). |
| `core/observability/redaction.py` | `RedactionProcessor`, `redact_payload()`, `sanitize_exception()` | Shared fail-closed C2/C3 redaction engine for Application Logs, OTel spans, and Langfuse traces: bounded recursive key-denylisting, linear-time secret/URL/PII scrubbing, `show_locals=False` exception sanitization, `[REDACTION_ERROR]` fallback, and `LOG_REDACTION_STRICT` CI enforcement (`mypy --strict`, 100% branch coverage; ADR-0011). |
| `core/observability/tracing.py` | `TraceContext`, `propagate_celery_headers()`, `create_outbox_span_links()` | Mints/validates canonical W3C 32-hex `trace_id`/`span_id`, passes `trace_id` deterministically to OTel and Langfuse, handles Celery header and `transactional_outbox.trace_id` propagation, and enforces async bounded-queue fail-open telemetry export with fail-closed span drop on redaction error (ADR-0011). |
| `core/observability/audit.py` | `SecurityAuditWriter.record(ctx, action, ...)` | Enforces fail-closed, tenant-RLS-scoped writes into `security_audit_logs` with redacted/parameterized SQL templates and target/details metadata (`mypy --strict`, 100% branch coverage; ADR-0011, ADR-0013). |
| `core/cache/cache_manager.py` | `AgentCacheManager` | Manages `volatile-lru` `REDIS_URL` `corpus_epoch` (no TTL, cold-start seeded from `tenant_settings.corpus_epoch`, writes bound to pre-retrieval `retrieval_epoch`), `effective_principal_scope_hash`-scoped `@cached_tool` (Layer 2), and `(tenant_id, effective_principal_scope_hash, corpus_epoch, mode, masked_query_vec)` Layer 4 semantic cache with `_extract_strict_tokens` guardrails and hit-time ACL re-verification (ADR-0013). |
| `core/retrievers/duckdb_sandbox.py` | `execute_duckdb_secure(ctx, table_map, raw_sql)` | Validates single `SELECT` via `sqlglot` (blocking DDL/DML/`WITH RECURSIVE`/`range()`/`repeat()`/`read_csv`/`glob`), enforces PostgreSQL + `ltree` section ACLs (fail-closed on nullable `section_id`), validates presigned URL host/bucket/tenant prefix, runs off-thread/subprocess with watchdog `conn.interrupt()` and disabled `autoinstall`/`autoload`, materializes into `128 MB`-capped `TEMP TABLE`s (`temp_directory=''`, `422 TABLE_TOO_LARGE`), runs `SET enable_external_access = false`, and returns bounded rows (`mypy --strict`, 100% branch coverage; ADR-0010). |
| `core/retrievers/neo4j_acl.py` | `Neo4jACLRetriever.traverse(ctx, seed_keys)` | Queries per-tenant vector indexes `passage_vec_<tenant_short_id>` (`3x` oversampling, cap 200) and executes path-wide per-document `:RELATES_TO` (keyed by `(source, target, relation_type, document_id, section_id, valid_from)` with `relation_id` & `source_chunk_ids`) / `:Passage` explicit-deny Cypher queries, `:CommunitySummary` `NONE(d IN cs.source_doc_ids WHERE d IN $denied_doc_ids)` filtering, and `:RESOLVES_TO` alias isolation (`mypy --strict`, 100% branch coverage; ADR-0008, ADR-0013). |
| `core/retrievers/bm25.py` | `PostgresBM25Retriever` | Tenant-RLS PostgreSQL `search_tsv` lexical retriever enforcing authoritative 3-tier `accessibility`, explicit-deny, and `ltree` section-deny ACLs (also serves as `bm25` degradation fallback and vector recall fallback). |
| `core/retrievers/hybrid_rerank.py` | `HybridReranker` | Reciprocal Rank Fusion (RRF) combining Neo4j vector and PostgreSQL BM25 candidates with `MLInferenceClient` `bge-reranker-v2-m3` cross-encoder reranking (graceful RRF fallback on reranker timeout/5xx). |
| `core/agent/state.py` | `HybridAgentState`, `EvidenceItem`, `CitedSentence` | Typed LangGraph state and Pydantic structured output schemas linking every synthesized sentence to globally unique `evidence_ids`. |
| `core/agent/router.py` | `AdaptiveComplexityRouter.route(state)` | Routes queries to fast single-hop vs. multi-hop Planner/Verifier branches and activates the Degradation Ladder (`none` → `vector_bm25` → `bm25`). |
| `core/agent/graph.py` | `HybridAgentGraph` | Compiled LangGraph state machine enforcing session-owner check, prior-turn revoked-doc scrubbing, pre-rewrite PII query masking (`AsyncPostgresSaver` stores masked turns), Adaptive Complexity Router, Planner/Verifier loop, Spotlighting synthesis, NLI audit, fail-closed audit commit, boundary detokenization, and `OutputSanitizer`. |
| `core/agent/nli_auditor.py` | `NLIAuditor.verify(sentences, evidence_lookup)` | Calls `MLInferenceClient` `/internal/v1/nli` DeBERTa NLI (`>= 0.80` threshold, 5 s fail-closed `503`, max 1 revision retry) plus `symbolic_guard` before fail-closed audit commit and SSE emission. |
| `worker/tasks/outbox_relay.py` | `OutboxRelayWorker.process_batch()` | Runs on `rag-worker-outbox` (`aegis_outbox_relay`): drains `transactional_outbox` in per-aggregate order (`idx_outbox_agg_order`), re-checks live PG `documents.status`/`current_version_id`, applies `acks_late`-idempotent Neo4j upserts/retracts (`sync_status = 'deleted'` on deletes), moves `attempts >= 5` to `outbox_dead_letters`, and atomically increments `REDIS_URL` `corpus_epoch`. |

### **6.3 Runtime Environment Contract Summary**

**The single authoritative, executable environment contract is [.env.example](../.env.example)** —
every variable name, default, and constraint lives there and is verified for 100% two-way parity
with this index by `scripts/check-docs.ps1`.

| Group | Components | Variables (authoritative defaults in [.env.example](../.env.example)) |
| :--- | :--- | :--- |
| **Runtime & URLs** | `api`, `worker-ingest`, `worker-outbox`, `ml-inference`, `cli`, `web` | `ENVIRONMENT`, `LOG_LEVEL`, `LOG_FORMAT`, `LOG_TRUST_TRACEPARENT`, `LOG_REDACTION_STRICT`, `API_PORT`, `API_PUBLIC_BASE_URL`, `FRONTEND_APP_URL` |
| **PostgreSQL** | `api`, `worker-ingest`, `worker-outbox`, `cli` | `DATABASE_URL` (`api`, `worker-ingest`), `DATABASE_OUTBOX_URL` (`worker-outbox`), `DATABASE_MIGRATION_URL` (migrations/CI), `DATABASE_ADMIN_URL` (`cli`), `DATABASE_POOL_SIZE`, `DATABASE_STATEMENT_TIMEOUT_MS` |
| **Neo4j** | `api`, `worker-outbox`, `cli` | `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` |
| **Redis Cache & Broker (`volatile-lru`)** | `api`, `worker-ingest`, `worker-outbox` | `REDIS_URL`, `CACHE_TOOL_TTL_SECONDS`, `CACHE_SEMANTIC_TTL_SECONDS`, `CACHE_SEMANTIC_SIMILARITY_THRESHOLD` |
| **Redis Auth (`noeviction`)** | `api`, `worker-outbox`, `cli` | `REDIS_AUTH_URL` |
| **S3 / MinIO & KMS** | `api`, `worker-ingest`, `worker-outbox`, `cli` | `S3_ENDPOINT`, `S3_BUCKET`, `S3_REGION`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `PRESIGN_UPLOAD_TTL_SECONDS`, `PRESIGN_PARQUET_TTL_SECONDS`, `KMS_PROVIDER`, `KMS_ENDPOINT`, `KMS_KEY_POLICY`, `AUDIT_KMS_KEY_ID` |
| **Synchronous ML Inference** | `api`, `worker-ingest`, `ml-inference` | `ML_INFERENCE_URL`, `ML_INFERENCE_PORT`, `ML_INFERENCE_TIMEOUT_SECONDS` |
| **Pinned Model Roles (ADR-0005)** | `api`, `ml-inference`, `worker-ingest`, `worker-outbox` | `LLM_MODEL_FAST`, `LLM_MODEL_SYNTH`, `NLI_MODEL`, `EMBEDDING_MODEL`, `VLM_MODEL`, `RERANKER_MODEL`, `PRESIDIO_SPACY_MODEL`, `EVAL_JUDGE_MODEL`, `EMBEDDING_DIMENSIONS` |
| **LLM Gateway** | `api`, `worker-ingest`, `worker-outbox` | `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_REQUEST_TIMEOUT_SECONDS`, `LLM_ZERO_DATA_RETENTION`, `EMBEDDING_PROVIDER`, `EMBEDDING_API_KEY` |
| **Agent Budgets & FinOps** | `api` | `AGENT_MAX_ITERATIONS`, `AGENT_MAX_TOKENS`, `AGENT_MAX_TOOL_CALLS`, `TENANT_TPM_LIMIT`, `TENANT_RPM_LIMIT` |
| **Ingestion & PII Vault** | `api`, `worker-ingest` | `PARSER_VERSION`, `ONTOLOGY_VERSION`, `QUARANTINE_DECOMPRESSION_RATIO_MAX`, `QUARANTINE_MAX_UPLOAD_BYTES` (`api`, `worker-ingest`), `CLAMAV_HOST` (`worker-ingest`), `CLAMAV_PORT` (`worker-ingest`), `PII_VAULT_ENABLED` (`api`, `worker-ingest`), `PII_VAULT_KMS_KEY_ID` (`api`, `worker-ingest`) |
| **Celery & Outbox Workers** | `worker-ingest`, `worker-outbox` | `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `QUEUE_HEAVY_CONCURRENCY` (`worker-ingest`), `QUEUE_FAST_CONCURRENCY` (`worker-outbox`), `OUTBOX_POLL_INTERVAL_SECONDS` (`worker-outbox`), `ACL_EXPIRY_POLL_INTERVAL_SECONDS` (`worker-outbox`), `RECONCILER_CRON` (`worker-outbox`) |
| **DuckDB SQL Sandbox** | `api` | `DUCKDB_STATEMENT_TIMEOUT_MS`, `DUCKDB_ROW_LIMIT`, `DUCKDB_MEMORY_LIMIT_MB`, `DUCKDB_MAX_TABLE_BYTES`, `SANDBOX_MICROVM_PROVIDER` |
| **Observability** | `api`, `worker-ingest`, `worker-outbox`, `ml-inference` | `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `OTEL_EXPORTER_OTLP_ENDPOINT` |
| **Transactional Email (ADR-0013)** | `api`, `worker-outbox`, `cli` | `EMAIL_PROVIDER`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_USE_TLS`, `SMTP_FROM_ADDRESS`, `EMAIL_WEBHOOK_URL`, `EMAIL_WEBHOOK_SECRET` |
| **Authentication & CORS (ADR-0012/0013)** | `api`, `cli` | `JWT_LOCAL_ALGORITHM`, `JWT_LOCAL_ISSUER`, `JWT_LOCAL_AUDIENCE`, `JWT_LOCAL_KEY_ID`, `JWT_LOCAL_PRIVATE_KEY_PEM`, `JWT_LOCAL_PUBLIC_JWKS_JSON`, `JWT_ACCESS_TTL_SECONDS`, `BREAK_GLASS_SESSION_TTL_SECONDS`, `REFRESH_TOKEN_TTL_SECONDS`, `REFRESH_TOKEN_ABSOLUTE_TTL_SECONDS`, `INVITE_TOKEN_TTL_SECONDS`, `BOOTSTRAP_INVITE_TTL_SECONDS`, `PASSWORD_RESET_TTL_SECONDS`, `LOGIN_MAX_FAILED_ATTEMPTS`, `LOGIN_LOCKOUT_SECONDS`, `PREAUTH_IP_RPM_LIMIT`, `ARGON2_MAX_CONCURRENCY`, `AUTH_HMAC_PEPPER`, `AUTH_COOKIE_SECURE`, `AUTH_COOKIE_SAMESITE`, `DEV_SEED_ADMIN_ENABLED`, `CORS_ALLOWED_ORIGINS`, `OIDC_ALLOWED_REDIRECT_ORIGINS` |

**Validation rule.** `packages/core/config.py` validates each service or worker role at startup
against its dedicated Pydantic `BaseSettings` subclass (`ApiSettings`, `WorkerIngestSettings`,
`WorkerOutboxSettings`, `MlInferenceSettings`, `AdminCliSettings`) with `extra="ignore"` so
standard OS and Kubernetes environment variables do not crash boot. Missing role-required values,
`DEV_SEED_ADMIN_ENABLED=true` outside `ENVIRONMENT=development`, `AUTH_COOKIE_SECURE=false` in
`staging`/`production`, `SANDBOX_MICROVM_PROVIDER` set to anything other than `disabled` in v1, or
a floating model alias abort startup rather than degrading silently. Secrets are supplied by the
platform secret manager and scoped strictly to the workloads listed above, never from a committed
file.
