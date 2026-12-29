> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-SYRS-002 (2 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-28 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

# System Requirements Specification (SyRS)

## 2. System Topology, Security & Pinned Models

### **2.1 Compute & Storage Infrastructure Matrix (Baseline Production Cluster)**

| Service Tier | Recommended Runtime / Engine | Baseline Sizing | Scaling & Packaging Notes |
| :---- | :---- | :---- | :---- |
| **Web Frontend (`web-spa`)** | React 19 + TypeScript + Vite SPA ([ADR-0014](adr/0014-frontend-spa-architecture.md)) | Static CDN / Ingress NGINX | Immutable static bundle; zero SSR Node.js runtime; talks to `/v1/*` with `HttpOnly` refresh cookies. |
| **API & Orchestration (`rag-api`)** | Python 3.12, FastAPI, Uvicorn, LangGraph | 2+ replicas × 2 vCPU, 4 GB RAM | Stateless; lightweight image (~300 MB, **zero ML weights**); HPA on CPU/SSE concurrency; owns JWT verification & `REDIS_AUTH_URL` revocation. |
| **Synchronous ML Inference (`rag-ml-inference`)** | Python 3.12, FastAPI HTTP/JSON (`/internal/v1/ner` 2 s, `/internal/v1/rerank` 3 s, `/internal/v1/nli` 5 s), Presidio NER (`PRESIDIO_SPACY_MODEL`), `bge-reranker-v2-m3`, DeBERTa NLI ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | 2+ replicas × 4 vCPU, 16 GB RAM, 1× NVIDIA L4/T4 GPU (or CPU-quantized pool) | Stateless internal HTTP/JSON RPC tier; single owner of Presidio NER weights (serves both `rag-api` query masking and `rag-worker-ingest` ingestion NER); fail-closed `503 DEGRADED_SERVICE` on Presidio NER (`pii_vault_enabled`) & DeBERTa NLI, graceful RRF fallback on `bge-reranker-v2-m3`. |
| **Ingestion Worker (`rag-worker-ingest`)** | Python 3.12, Celery (`queue_heavy`), Docling ([ADR-0002](adr/0002-queue-and-cross-store-propagation.md), [ADR-0006](adr/0006-deployment-baseline.md)) | 2+ replicas × 4 vCPU, 16 GB RAM, 1× NVIDIA L4/T4 GPU (optional CPU fallback) | Built from `Dockerfile.worker` and deployed as its own K8s Deployment with `WorkerIngestSettings`; Docling weights baked into image (**zero Presidio weights** — calls `rag-ml-inference` for NER); warm SIGTERM draining; connects to `DATABASE_URL` (`aegis_app`), S3/KMS, `quarantine-clamav`, `rag-ml-inference`, `REDIS_URL`; **no `DATABASE_OUTBOX_URL` or `REDIS_AUTH_URL`**. |
| **Outbox & Governance Worker (`rag-worker-outbox`)** | Python 3.12, Celery (`queue_fast`), Outbox Relay, Reconciler, DSAR Purge, ACL Expiry Sweeper, async `:CommunitySummary` ([ADR-0002](adr/0002-queue-and-cross-store-propagation.md), [ADR-0006](adr/0006-deployment-baseline.md)) | 2+ replicas × 2 vCPU, 4 GB RAM | Same `Dockerfile.worker` deployed as a separate K8s Deployment with `WorkerOutboxSettings`; zero untrusted document parsing; connects to `DATABASE_OUTBOX_URL` (`aegis_outbox_relay`), Neo4j, `REDIS_URL`, `REDIS_AUTH_URL`, S3/KMS, Email relay. |
| **Quarantine Scanner (`quarantine-clamav`)** | ClamAV Daemon (standalone) | 2 vCPU, 4 GB RAM | Standalone isolated deployment; accepts ingress strictly from `rag-worker-ingest` and reaches `freshclam` signature mirror only — zero DB, S3/MinIO, Redis, KMS, or LLM access. Magic-byte and zip-bomb ratio checks run pre-parse in `rag-worker-ingest`. |
| **Relational Metadata Store** | PostgreSQL 16+ | 4 vCPU, 16 GB RAM, 200 GB NVMe SSD | Hosts 42 tables (`tenants` + 41 tenant-scoped RLS tables), `AsyncPostgresSaver` checkpoints, `artifact_cache`, `transactional_outbox`, `dsar_jobs`, and `security_audit_logs`. |
| **Graph & Vector Store** | Neo4j 5.20+ (Enterprise / Aura) | 4 vCPU, 32 GB RAM (16 GB heap + 12 GB pagecache), 300 GB SSD | Hosts per-tenant vector indexes (`passage_vec_<tenant_short_id>`), per-document ACL entity/passage graph, and async `:CommunitySummary` / Personalized PageRank projections. |
| **Cache & Broker Store (`REDIS_URL`)** | Redis Stack 7.2+ / Valkey (with RediSearch) | 2 vCPU, 8 GB RAM (`maxmemory-policy volatile-lru`) | Ephemeral cache/broker role: `tenant:{tenant_id}:corpus_epoch` & Celery queues have **no TTL** (never evicted under `volatile-lru`; cold-start `corpus_epoch` seeded from `tenant_settings.corpus_epoch`); strict TTLs on Layer 2 tool cache, Layer 4 ACL-scoped HNSW semantic cache, and SSE resume streams. |
| **Auth State Store (`REDIS_AUTH_URL`)** | Redis 7.2+ / Valkey ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | 2 vCPU, 2 GB RAM (`appendonly yes`, `appendfsync everysec`, `maxmemory-policy noeviction`) | Dedicated persistent security-critical store for `auth:revoked:jti:*`, `auth:revoked:sid:*`, `auth:revoked:principal:*`, `auth:revoked:tenant:*`, `auth:revoked:global_before`, `auth:login_fail:*`, `auth:login_fail:break_glass:*`, and `auth:oidc_state:*`. |
| **Object & Tabular Store** | AWS S3 / Self-Hosted MinIO | Elastic storage with per-tenant SSE-KMS (plus separate platform `AUDIT_KMS_KEY_ID` WORM bucket) | Versioning enabled; stores versioned raw uploads, cropped visual assets, and immutable Apache Parquet tables. |
| **Transactional Email Relay** | Pluggable SMTP / webhook relay (dev: Mailpit/console stub) | Managed SMTP / SaaS relay | Delivers single-use `ag_rst_*` password reset links and high-priority admin security notifications ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)). |
| **Code Execution Sandbox (v2 optional)** | E2B / gVisor ephemeral microVMs (deferred in v1; [ADR-0010](adr/0010-python-sandbox-and-duckdb-isolation.md)) | 1 vCPU, 1 GB RAM per run, 10 s timeout | Strictly `--network=none`, read-only rootfs, zero host mounts; no in-process fallback. |
| **LLMOps & Telemetry** | Langfuse (Self-Hosted or Cloud) + OTLP collector | 2 vCPU, 8 GB RAM + ClickHouse/Postgres | Stores redacted C1 traces, cost metrics, evaluation runs, and versioned prompts. |

### **2.2 Network Topology & Security Boundaries**

* **Public Edge:** TLS 1.3 termination at API Gateway / Ingress Controller, serving `web-spa` static assets, enforcing pre-auth IP/CIDR rate limits on `/v1/auth/*` and strict CORS, and forwarding `/v1/*` to `rag-api` (which owns exchange-only asymmetric JWT verification, per-tenant OIDC callback flows, and fail-closed `REDIS_AUTH_URL` revocation checks).
* **Private Application Subnet:** `rag-api`, `rag-ml-inference`, `rag-worker-ingest`, `rag-worker-outbox`, and `quarantine-clamav` run as non-root Linux users with read-only root filesystems.
* **Egress Allowlisting:**
  * `quarantine-clamav` accepts ingress _only_ from `rag-worker-ingest` and allows outbound egress _only_ to the configured `freshclam` signature mirror (zero PostgreSQL, Neo4j, Redis, S3/MinIO, KMS, or LLM access).
  * `rag-worker-ingest` communicates _only_ with PostgreSQL (`DATABASE_URL` / `aegis_app`), `REDIS_URL`, S3/MinIO, `KMS_ENDPOINT`, `quarantine-clamav`, `rag-ml-inference` (`/internal/v1/ner`), Langfuse/OTLP, and the configured LLM/embedding gateway — explicitly blocked from `DATABASE_OUTBOX_URL`, `REDIS_AUTH_URL`, Neo4j, and SMTP/email relays.
  * `rag-worker-outbox` communicates _only_ with PostgreSQL (`DATABASE_OUTBOX_URL` / `aegis_outbox_relay`), Neo4j, `REDIS_URL`, `REDIS_AUTH_URL` (for DSAR revocation), S3/MinIO, `KMS_ENDPOINT`, the configured SMTP/webhook email relay, Langfuse/OTLP, and the configured LLM gateway (for async `:CommunitySummary` builds on `queue_fast`) — zero untrusted document parsing.
  * `rag-api` communicates _only_ with PostgreSQL (`DATABASE_URL`), Neo4j, `REDIS_URL`, `REDIS_AUTH_URL`, S3/MinIO, `KMS_ENDPOINT`, `rag-ml-inference`, Langfuse/OTLP, the configured LLM/embedding gateway, the configured SMTP/webhook email relay, and SSRF-validated HTTPS external OIDC IdP endpoints (explicitly denying RFC 1918, loopback, link-local, and cloud metadata `169.254.169.254` destinations).
  * `rag-ml-inference` has zero external internet egress (internal cluster traffic only, accepting ingress strictly from `rag-api` and `rag-worker-ingest`).
  * `aegis-admin` (out-of-band operator CLI) communicates with PostgreSQL (`DATABASE_ADMIN_URL`), Neo4j, `REDIS_AUTH_URL`, S3/MinIO, `KMS_ENDPOINT`, and the configured email relay.
* **Data-Plane Isolation:** Database subnets accept connections strictly from authenticated internal service principals over mTLS/TLS.

### 2.3 Pinned model & dependency registry

Model pinning policy is owned by [ADR-0005](adr/0005-model-pinning-and-provider-policy.md) and
executable pin values are owned by [.env.example](../.env.example). Startup validation fails
closed when a pin is missing or looks like an alias. Eight pinned model variables (six core
runtime LLM/ML/embedding roles using a single canonical 1,024-dim Matryoshka truncation for
embeddings, plus pinned Presidio NER and Ragas evaluation judge models):

| Role | Variable | Pin class |
| :--- | :--- | :--- |
| Router / rewriter / entity disambiguation | `LLM_MODEL_FAST` | Dated small-model snapshot |
| Synthesis / complex SQL generation | `LLM_MODEL_SYNTH` | Dated frontier snapshot, KV-prefix caching enabled |
| NLI citation auditor | `NLI_MODEL` | Self-hosted DeBERTa-v3-large-MNLI weights + digest (hosted on `rag-ml-inference`) |
| Embeddings | `EMBEDDING_MODEL` | Matryoshka-capable, truncated to 1,024 dims, blue/green index aliases |
| Chart / image captioning | `VLM_MODEL` | Dated snapshot |
| Cross-encoder reranker | `RERANKER_MODEL` | Self-hosted weights + digest (hosted on `rag-ml-inference`) |
| PII NER detector (Presidio) | `PRESIDIO_SPACY_MODEL` | Self-hosted spaCy model weights + digest (hosted on `rag-ml-inference`) |
| Ragas evaluation judge | `EVAL_JUDGE_MODEL` | Dated frontier snapshot (`temperature=0`, used by Tier 3/4 evals) |

**CI stability rule.** Production and evaluation pipelines pin all eight model variables. An
unpinned alias is a defect, not a convenience, and an eval run is only comparable against a
baseline recorded with identical pins (`eval_runs.pipeline_config_jsonb`).

**Dependency registry.** Docling (`PARSER_VERSION`) and the extraction ontology
(`ONTOLOGY_VERSION`) are pinned in [.env.example](../.env.example); a bump invalidates the
Layer-1 artifact cache and triggers a backfill. Python library pins (`presidio-analyzer`,
`sqlglot`, `ragas`) live in `pyproject.toml` and `uv.lock` rather than `.env.example`.

### **2.4 Disaster Recovery & Cross-Store Consistency**

* **Recovery Targets:** RPO less than 5 minutes (PostgreSQL WAL archiving + S3 versioning); RTO less than 30 minutes via PostgreSQL PITR plus 7-day `transactional_outbox` replay (a full Neo4j corpus re-index from scratch if the outbox is also lost exceeds 30 minutes and is documented as a degraded-rebuild path in [OPERATIONS.md](OPERATIONS.md) §4).
* **Atomic Synchronization:** All document and ACL state transitions write to PostgreSQL `transactional_outbox` in the same ACID transaction as the mutating table. `rag-worker-outbox` (`aegis_outbox_relay`) propagates mutations to Neo4j and increments `REDIS_URL` `corpus_epoch` (seeded from PostgreSQL `tenant_settings.corpus_epoch` on cold restart).
* **Nightly Reconciler:** A scheduled reconciliation job on `rag-worker-outbox` compares PostgreSQL `active`/`deleted` document manifests and current `version_id`s against Neo4j `:Passage` / `:RELATES_TO` singular `document_id` / `version_id` properties (plus `:CommunitySummary.source_doc_ids`) and versioned S3 Parquet prefixes to purge orphaned nodes, expire 30-day soft-delete grace windows, sweep expired `resource_acls.expires_at` rows, and repair partial failures.
