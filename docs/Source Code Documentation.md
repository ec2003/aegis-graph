> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-SRC-006 (6 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-27 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

## **6. Source Code Documentation**

**This is the target layout, not the current repository state.** The repository today contains a
single placeholder package at `src/aegis_graph/__init__.py`; WBS 1.2 replaces that placeholder with
a `uv` workspace covering `apps/api`, `apps/ml-inference`, `apps/worker`, `apps/web`, and
`packages/core` as drawn below. Nothing in this section should be read as a claim that code exists.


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
│   │   ├── main.py                 # Internal RPC service for Presidio NER, bge-reranker-v2-m3, DeBERTa NLI
│   │   └── models.py               # Pinned weight loader & health checks
│   ├── worker/                     # Heavy ML & governance worker (Dockerfile.worker)
│   │   ├── celery_app.py           # queue_heavy / queue_fast bulkheads & warm shutdown
│   │   ├── tasks/                  # quarantine.py, ingest.py, outbox_relay.py, reconciler.py, dsar_purge.py, acl_expiry.py
│   │   └── parsers/                # docling_parser.py, vlm_captioner.py
│   └── web/                        # React 19 + TypeScript + Vite SPA (ADR-0014)
│       ├── src/                    # Auth, Upload/Sharing, Verification Viewer (UI-01..06), Admin Console
│       └── tests/e2e/              # Playwright + axe-core WCAG 2.1 AA suite
├── packages/
│   └── core/                       # Shared domain logic, security, caching, agent graph
│       ├── config.py               # Typed startup settings validator (rejects aliases & unknown vars)
│       ├── security/               # context.py, auth.py, rbac.py, rls.py, kms.py, pii_vault.py, spotlighting.py, output_sanitizer.py
│       ├── notifications/          # email.py (pluggable console/SMTP/webhook adapter; ADR-0013)
│       ├── cli/                    # admin.py (out-of-band `aegis-admin` tenant, suspension & bootstrap CLI)
│       ├── observability/          # logging.py, redaction.py, tracing.py, audit.py (ADR-0011)
│       ├── cache/                  # cache_manager.py (4-layer principal-scoped + corpus_epoch)
│       ├── retrievers/             # neo4j_acl.py, duckdb_sandbox.py, hybrid_rerank.py
│       ├── agent/                  # state.py, router.py, graph.py, nli_auditor.py
│       └── db/                     # models.py, alembic/, cypher_migrations/
├── prompts/                        # Versioned YAML prompt templates synced to Langfuse
├── evals/                          # golden_set_smoke_20.jsonl, golden_set_full.jsonl, run_eval.py, run_load.py
├── tests/
│   ├── unit/                       # SQL AST guards, spotlighting, sanitizer, auth/RBAC, VCR mocks
│   ├── integration/                # Testcontainers (Postgres RLS, Neo4j per-doc ACL, Redis Cache/Auth, ClamAV, MinIO)
│   └── redteam/                    # Indirect prompt-injection & cross-tenant adversarial suite
├── docker/                         # Dockerfile.api, Dockerfile.inference, Dockerfile.worker, docker-compose.yml
├── scripts/                        # check-docs.ps1, run_migrations.sh, deploy_canary.sh, verify_canary_health.py
└── .github/workflows/              # docs.yml, ci-cd.yml (4-tier + UI E2E stratified CI/CD pipeline)
```

### **6.2 Core Module & Class Reference**

| Module Path | Primary Class / Function | Responsibility & Key Contract |
| :--- | :--- | :--- |
| `core/config.py` | `Settings` (Pydantic BaseSettings) | Validates all runtime env vars from [.env.example](../.env.example) at startup; rejects floating model aliases, `DEV_SEED_ADMIN_ENABLED=true` outside `development`, and missing required secrets. |
| `core/security/context.py` | `SecurityContext` (frozen dataclass) | Server-injected `(tenant_id, user_principal_id, role, effective_principal_ids, auth_session_id, auth_method)`. Never exposed in LLM tool JSON schemas; passed explicitly to every DB/storage adapter. |
| `core/security/rls.py` | `tenant_session(ctx)` | Binds `SET LOCAL app.current_tenant_id = :tenant_id` on every `aegis_app` PostgreSQL transaction and enforces zero-`BYPASSRLS` tenant scoping (`mypy --strict`, 100% branch coverage). |
| `core/security/auth.py` | `AuthService`, `TokenService`, `OIDCProviderClient` | Exchange-only asymmetric `EdDSA`/`RS256` JWT minting/verification, Argon2id (under `ARGON2_MAX_CONCURRENCY`), dedicated break-glass login (`break_glass_expires_at`), `HttpOnly`-only browser cookie + `Origin` CSRF validation, routing-prefixed opaque tokens (`ag_rt_`/`ag_inv_`/`ag_rst_`), refresh family reuse detection, SSRF-validated OIDC PKCE, and fail-closed `REDIS_AUTH_URL` revocation (`mypy --strict`, 100% branch coverage; ADR-0012, ADR-0013). |
| `core/security/rbac.py` | `RBACAuthorizer`, `DocumentAccessPolicy` | Enforces the canonical 3-role RBAC matrix (`tenant_admin`, `analyst`, `viewer`), last-admin protection, transferable `owner_principal_id`, 3-tier `accessibility` (`private`/`restricted`/`tenant`), `read`/`write`/`admin` + `read`-only `ltree` section ACLs, unconditional explicit-deny, and zero silent `tenant_admin` read bypass (`mypy --strict`, 100% branch coverage; ADR-0012). |
| `core/security/kms.py` | `KMSClient` | Envelope encryption/decryption wrapper for per-tenant data keys (`tenant_settings.kms_key_id`) and platform WORM audit key (`AUDIT_KMS_KEY_ID`). |
| `core/security/pii_vault.py` | `PIIVaultClient` | Shared KMS-backed vault mapping lookup and deterministic BM25-safe `PII_<TYPE>_<hash8>` tokenization/detokenization (calling `rag-ml-inference` for NER span detection; ADR-0008, ADR-0013). |
| `core/notifications/email.py` | `EmailNotifier` | Pluggable transactional email adapter (`console` / `smtp` / `webhook`) delivering single-use `ag_rst_*` password reset links and high-priority admin security alerts (ADR-0013). |
| `core/cli/admin.py` | `TenantAdminCLI` (`aegis-admin`) | Out-of-band operator CLI (`DATABASE_ADMIN_URL`) for tenant creation, suspension, KMS binding, single-use 24 h bootstrap admin invite issuance, time-boxed break-glass enablement, and crypto-shredding offboarding (ADR-0012, ADR-0013). |
| `core/security/spotlighting.py` | `SpotlightingGuard.wrap(items)` | Generates a cryptographic per-request nonce and encapsulates untrusted evidence strings and document metadata in `<untrusted_data_{nonce}>` blocks. |
| `core/security/output_sanitizer.py` | `OutputSanitizer.clean(answer, ctx)` | Runs _after_ authorized PII detokenization: strips external Markdown image links (`![...](http...)`) and raw external URLs, validates every cited `evidence_id` against `ctx`, and redacts leaked credential/secret patterns. |
| `core/observability/logging.py` | `configure_logging(service, settings)`, `get_logger()` | Configures `structlog` wrapping Python `stdlib logging` (`ProcessorFormatter`) emitting `stdout`-only JSON in staging/prod (`console` in dev), `contextvars` binding (`trace_id`, `span_id`, `tenant_id`), static dotted event names, and third-party logger clamping (ADR-0011). |
| `core/observability/redaction.py` | `RedactionProcessor`, `redact_payload()`, `sanitize_exception()` | Shared fail-closed C2/C3 redaction engine for Application Logs, OTel spans, and Langfuse traces: bounded recursive key-denylisting, linear-time secret/URL/PII scrubbing, `show_locals=False` exception sanitization, `[REDACTION_ERROR]` fallback, and `LOG_REDACTION_STRICT` CI enforcement (`mypy --strict`, 100% branch coverage; ADR-0011). |
| `core/observability/tracing.py` | `TraceContext`, `propagate_celery_headers()`, `create_outbox_span_links()` | Mints/validates canonical W3C 32-hex `trace_id`/`span_id`, passes `trace_id` deterministically to OTel and Langfuse, handles Celery header and `transactional_outbox.trace_id` propagation, and enforces async bounded-queue fail-open telemetry export with fail-closed span drop on redaction error (ADR-0011). |
| `core/observability/audit.py` | `SecurityAuditWriter.record(ctx, action, ...)` | Enforces fail-closed, tenant-RLS-scoped writes into `security_audit_logs` with redacted/parameterized SQL templates and target/details metadata (`mypy --strict`, 100% branch coverage; ADR-0011, ADR-0013). |
| `core/cache/cache_manager.py` | `AgentCacheManager` | Manages `get_corpus_epoch`, `bump_corpus_epoch`, principal-scoped `@cached_tool` decorator (Layer 2), and principal-scoped PII-masked `get/set_semantic_response` with `_extract_strict_tokens` collision guardrails (Layer 4; ADR-0013). |
| `core/retrievers/duckdb_sandbox.py` | `execute_duckdb_secure(ctx, table_map, raw_sql)` | Validates single `SELECT` via `sqlglot` (blocking DDL/DML/`WITH RECURSIVE`/`range()`/`repeat()`/`read_csv`/`glob`), enforces PostgreSQL + `ltree` section ACLs (fail-closed on nullable `section_id`), validates tenant S3 prefixes, materializes 60 s presigned Parquet URLs into memory-capped `TEMP TABLE`s (`temp_directory=''`, `422 TABLE_TOO_LARGE`), runs `SET enable_external_access = false`, and returns bounded rows (`mypy --strict`, 100% branch coverage; ADR-0010). |
| `core/retrievers/neo4j_acl.py` | `Neo4jACLRetriever.traverse(ctx, seed_keys)` | Executes path-wide per-document `:RELATES_TO` / `:Passage` explicit-deny Cypher queries and gates `:Entity` attributes via authorized `:MENTIONED_IN` edges (`mypy --strict`, 100% branch coverage; ADR-0008, ADR-0013). |
| `core/agent/state.py` | `HybridAgentState`, `EvidenceItem`, `CitedSentence` | Typed LangGraph state and Pydantic structured output schemas linking every synthesized sentence to globally unique `evidence_ids`. |
| `core/agent/router.py` | `AdaptiveComplexityRouter.route(state)` | Routes queries to fast single-hop vs. multi-hop Planner/Verifier branches and activates the Degradation Ladder (`none` → `vector_bm25` → `bm25`). |
| `core/agent/nli_auditor.py` | `NLIAuditor.verify(sentences, evidence_lookup)` | Calls `rag-ml-inference` DeBERTa NLI (`>= 0.80` threshold, max 1 revision retry) plus `symbolic_guard` before fail-closed audit commit and SSE emission. |
| `worker/tasks/outbox_relay.py` | `OutboxRelayWorker.process_batch()` | Drains `transactional_outbox` via `aegis_outbox_relay` in per-aggregate order, applies idempotent per-doc Neo4j upserts/retracts, moves `attempts >= 5` to `outbox_dead_letters`, and atomically increments `REDIS_URL` `corpus_epoch`. |

### **6.3 Runtime Environment Contract Summary**

**The single authoritative, executable environment contract is [.env.example](../.env.example)** —
every variable name, default, and constraint lives there and is verified for 100% parity with
this index by `scripts/check-docs.ps1`.

| Group | Components | Variables (authoritative defaults in [.env.example](../.env.example)) |
| :--- | :--- | :--- |
| **Runtime & URLs** | `api`, `worker`, `web` | `ENVIRONMENT`, `LOG_LEVEL`, `LOG_FORMAT`, `LOG_TRUST_TRACEPARENT`, `LOG_REDACTION_STRICT`, `API_PORT`, `API_PUBLIC_BASE_URL`, `FRONTEND_APP_URL` |
| **PostgreSQL** | `api`, `worker`, `cli` | `DATABASE_URL` (`aegis_app`), `DATABASE_OUTBOX_URL` (`aegis_outbox_relay`), `DATABASE_MIGRATION_URL` (`aegis_migrator`), `DATABASE_ADMIN_URL` (`aegis_admin`), `DATABASE_POOL_SIZE`, `DATABASE_STATEMENT_TIMEOUT_MS` |
| **Neo4j** | `api`, `worker` | `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` |
| **Split Redis (ADR-0013)** | `api`, `worker` | `REDIS_URL` (ephemeral cache/broker), `REDIS_AUTH_URL` (persistent `noeviction` auth state), `CACHE_TOOL_TTL_SECONDS`, `CACHE_SEMANTIC_TTL_SECONDS`, `CACHE_SEMANTIC_SIMILARITY_THRESHOLD` |
| **S3 / MinIO & KMS** | `api`, `worker` | `S3_ENDPOINT`, `S3_BUCKET`, `S3_REGION`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `PRESIGN_UPLOAD_TTL_SECONDS`, `PRESIGN_PARQUET_TTL_SECONDS`, `KMS_PROVIDER`, `KMS_ENDPOINT`, `KMS_KEY_POLICY`, `AUDIT_KMS_KEY_ID` |
| **Synchronous ML Inference** | `api`, `ml-inference` | `ML_INFERENCE_URL`, `ML_INFERENCE_TIMEOUT_SECONDS` |
| **Six Pinned Model Roles (ADR-0005)** | `api`, `ml-inference`, `worker` | `LLM_MODEL_FAST`, `LLM_MODEL_SYNTH`, `NLI_MODEL`, `EMBEDDING_MODEL`, `VLM_MODEL`, `RERANKER_MODEL`, `EMBEDDING_DIMENSIONS` |
| **LLM Gateway** | `api`, `worker` | `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_REQUEST_TIMEOUT_SECONDS`, `LLM_ZERO_DATA_RETENTION` |
| **Agent Budgets & FinOps** | `api` | `AGENT_MAX_ITERATIONS`, `AGENT_MAX_TOKENS`, `AGENT_MAX_TOOL_CALLS`, `TENANT_TPM_LIMIT`, `TENANT_RPM_LIMIT` |
| **Ingestion & PII Vault** | `worker`, `ml-inference` | `PARSER_VERSION`, `ONTOLOGY_VERSION`, `QUARANTINE_DECOMPRESSION_RATIO_MAX`, `QUARANTINE_MAX_UPLOAD_BYTES`, `CLAMAV_HOST`, `CLAMAV_PORT`, `PII_VAULT_ENABLED`, `PII_VAULT_KMS_KEY_ID` |
| **Celery & Outbox Workers** | `worker` | `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`, `QUEUE_HEAVY_CONCURRENCY`, `QUEUE_FAST_CONCURRENCY`, `OUTBOX_POLL_INTERVAL_SECONDS`, `RECONCILER_CRON` |
| **DuckDB SQL Sandbox** | `api` | `DUCKDB_STATEMENT_TIMEOUT_MS`, `DUCKDB_ROW_LIMIT`, `DUCKDB_MEMORY_LIMIT_MB`, `DUCKDB_MAX_TABLE_BYTES`, `SANDBOX_MICROVM_PROVIDER` |
| **Observability** | `api`, `worker`, `ml-inference` | `LANGFUSE_HOST`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `OTEL_EXPORTER_OTLP_ENDPOINT` |
| **Transactional Email (ADR-0013)** | `api`, `worker` | `EMAIL_PROVIDER`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_ADDRESS` |
| **Authentication & CORS (ADR-0012/0013)** | `api` | `JWT_LOCAL_ALGORITHM`, `JWT_LOCAL_ISSUER`, `JWT_LOCAL_AUDIENCE`, `JWT_LOCAL_KEY_ID`, `JWT_LOCAL_PRIVATE_KEY_PEM`, `JWT_LOCAL_PUBLIC_JWKS_JSON`, `JWT_ACCESS_TTL_SECONDS`, `BREAK_GLASS_SESSION_TTL_SECONDS`, `REFRESH_TOKEN_TTL_SECONDS`, `REFRESH_TOKEN_ABSOLUTE_TTL_SECONDS`, `INVITE_TOKEN_TTL_SECONDS`, `BOOTSTRAP_INVITE_TTL_SECONDS`, `PASSWORD_RESET_TTL_SECONDS`, `LOGIN_MAX_FAILED_ATTEMPTS`, `LOGIN_LOCKOUT_SECONDS`, `PREAUTH_IP_RPM_LIMIT`, `ARGON2_MAX_CONCURRENCY`, `AUTH_HMAC_PEPPER`, `AUTH_COOKIE_SECURE`, `AUTH_COOKIE_SAMESITE`, `DEV_SEED_ADMIN_ENABLED`, `JWT_ISSUER`, `JWT_AUDIENCE`, `JWT_JWKS_URL`, `CORS_ALLOWED_ORIGINS`, `OIDC_ALLOWED_REDIRECT_ORIGINS` |

**Validation rule.** `packages/core/config.py` validates every variable at startup against a typed
schema; an unknown variable, a missing required value, `DEV_SEED_ADMIN_ENABLED=true` outside
`ENVIRONMENT=development`, or a floating model alias aborts the process rather than degrading
silently. Secrets are supplied by the platform secret manager, never from a committed file.
