> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-SYRS-002 (2 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-27 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

# System Requirements Specification (SyRS)

### **2.1 Compute & Storage Infrastructure Matrix (Baseline Production Cluster)**

| Service Tier | Recommended Runtime / Engine | Baseline Sizing | Scaling & Packaging Notes |
| :---- | :---- | :---- | :---- |
| **Web Frontend (`web-spa`)** | React 19 + TypeScript + Vite SPA ([ADR-0014](adr/0014-frontend-spa-architecture.md)) | Static CDN / Ingress NGINX | Immutable static bundle; zero SSR Node.js runtime; talks to `/v1/*` with `HttpOnly` refresh cookies. |
| **API & Orchestration (`rag-api`)** | Python 3.12, FastAPI, Uvicorn, LangGraph | 2+ replicas × 2 vCPU, 4 GB RAM | Stateless; lightweight image (~300 MB, **zero ML weights**); HPA on CPU/SSE concurrency; owns JWT verification & Redis Auth revocation. |
| **Synchronous ML Inference (`rag-ml-inference`)** | Python 3.12, FastAPI / Triton, DeBERTa NLI, `bge-reranker-v2-m3`, Presidio NER ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | 2+ replicas × 4 vCPU, 16 GB RAM, 1× NVIDIA L4/T4 GPU (or CPU-quantized pool) | Stateless internal RPC tier serving query-time PII masking, reranking, and NLI verification independently of Celery `queue_heavy`. |
| **Heavy ML Worker (`rag-worker`)** | Python 3.12, Celery, Docling, Presidio ([ADR-0002](adr/0002-queue-and-cross-store-propagation.md)) | 2+ replicas × 4 vCPU, 16 GB RAM, 1× NVIDIA L4/T4 GPU (optional CPU fallback) | Docling & Presidio weights baked into Docker image layer; warm SIGTERM draining; split `queue_heavy` vs. `queue_fast` (Procrastinate rejected for v1). |
| **Quarantine Scanner** | ClamAV Daemon + `python-magic` | 2 vCPU, 4 GB RAM | Isolated pre-parse stage; enforces decompression ratio caps; scheduled `freshclam` signature updates. |
| **Relational Metadata Store** | PostgreSQL 16+ | 4 vCPU, 16 GB RAM, 200 GB NVMe SSD | Hosts RLS tables, `AsyncPostgresSaver` checkpoints, `artifact_cache`, `transactional_outbox`, and `security_audit_logs`. |
| **Graph & Vector Store** | Neo4j 5.20+ (Enterprise / Aura) | 4 vCPU, 32 GB RAM (16 GB heap + 12 GB pagecache), 300 GB SSD | Hosts native vector index, per-document ACL entity/passage graph, and GDS/Personalized PageRank projections. |
| **Cache & Broker Store (`REDIS_URL`)** | Redis Stack 7.2+ / Valkey (with RediSearch) | 2 vCPU, 8 GB RAM (`allkeys-lru` for cache DB) | Ephemeral cache/broker role: hosts `corpus_epoch`, Layer 2 tool cache, Layer 4 ACL-scoped HNSW semantic cache, Celery broker, and SSE resume streams. |
| **Auth State Store (`REDIS_AUTH_URL`)** | Redis 7.2+ / Valkey ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | 2 vCPU, 2 GB RAM (`appendonly yes`, `appendfsync everysec`, `maxmemory-policy noeviction`) | Dedicated persistent security-critical store for `auth:revoked:jti:*`, `auth:revoked:principal:*`, `auth:login_fail:*`, and `auth:oidc_state:*`. |
| **Object & Tabular Store** | AWS S3 / Self-Hosted MinIO | Elastic storage with per-tenant SSE-KMS (plus separate platform `AUDIT_KMS_KEY_ID` WORM bucket) | Versioning enabled; stores versioned raw uploads, cropped visual assets, and immutable Apache Parquet tables. |
| **Transactional Email Relay** | Pluggable SMTP / webhook relay (dev: Mailpit/console stub) | Managed SMTP / SaaS relay | Delivers single-use `ag_rst_*` password reset links and high-priority admin security notifications ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)). |
| **Code Execution Sandbox (v2 optional)** | E2B / gVisor ephemeral microVMs (deferred in v1; [ADR-0010](adr/0010-python-sandbox-and-duckdb-isolation.md)) | 1 vCPU, 1 GB RAM per run, 10 s timeout | Strictly `--network=none`, read-only rootfs, zero host mounts; no in-process fallback. |
| **LLMOps & Telemetry** | Langfuse (Self-Hosted or Cloud) + OTLP collector | 2 vCPU, 8 GB RAM + ClickHouse/Postgres | Stores redacted C1 traces, cost metrics, evaluation runs, and versioned prompts. |

### **2.2 Network Topology & Security Boundaries**

* **Public Edge:** TLS 1.3 termination at API Gateway / Ingress Controller, serving `web-spa` static assets, enforcing pre-auth IP/CIDR rate limits on `/v1/auth/*` and strict CORS, and forwarding `/v1/*` to `rag-api` (which owns exchange-only asymmetric JWT verification, per-tenant OIDC callback flows, and fail-closed `REDIS_AUTH_URL` revocation checks).
* **Private Application Subnet:** `rag-api`, `rag-ml-inference`, and `rag-worker` run as non-root Linux users with read-only root filesystems.
* **Egress Allowlisting:**
  * `rag-worker` and quarantine containers communicate _only_ with internal PostgreSQL, Neo4j, Redis Cache, S3/MinIO, ClamAV (plus `freshclam` mirror for ClamAV only), Langfuse/OTLP, and the configured LLM gateway endpoint.
  * `rag-api` communicates _only_ with internal PostgreSQL, Neo4j, Redis Cache, `REDIS_AUTH_URL`, S3/MinIO, `rag-ml-inference`, Langfuse/OTLP, the LLM gateway, the configured SMTP/email relay, and SSRF-validated HTTPS external OIDC IdP endpoints (explicitly denying RFC 1918, loopback, link-local, and cloud metadata `169.254.169.254` destinations).
  * `rag-ml-inference` has zero external internet egress (internal cluster traffic only).
* **Data-Plane Isolation:** Database subnets accept connections strictly from authenticated internal service principals over mTLS/TLS.

### 2.3 Pinned model & dependency registry

Model pinning policy is owned by [ADR-0005](adr/0005-model-pinning-and-provider-policy.md) and
executable pin values are owned by [.env.example](../.env.example). Startup validation fails
closed when a pin is missing or looks like an alias. Six required roles (single canonical
1,024-dim Matryoshka truncation for embeddings):

| Role | Variable | Pin class |
| :--- | :--- | :--- |
| Router / rewriter / entity disambiguation | `LLM_MODEL_FAST` | Dated small-model snapshot |
| Synthesis / complex SQL generation | `LLM_MODEL_SYNTH` | Dated frontier snapshot, KV-prefix caching enabled |
| NLI citation auditor | `NLI_MODEL` | Self-hosted DeBERTa-v3-large-MNLI weights + digest (hosted on `rag-ml-inference`) |
| Embeddings | `EMBEDDING_MODEL` | Matryoshka-capable, truncated to 1,024 dims, blue/green index aliases |
| Chart / image captioning | `VLM_MODEL` | Dated snapshot |
| Cross-encoder reranker | `RERANKER_MODEL` | Self-hosted weights + digest (hosted on `rag-ml-inference`) |

**CI stability rule.** Production and evaluation pipelines pin all six roles. An unpinned alias is
a defect, not a convenience, and an eval run is only comparable against a baseline recorded with
identical pins (`eval_runs.pipeline_config_jsonb`).

**Dependency registry.** Docling (`PARSER_VERSION`), Microsoft Presidio, `sqlglot`, Ragas and the
NLI/reranker weights are pinned in the same way; a bump invalidates the Layer-1 artifact cache and
triggers a backfill. See [.env.example](../.env.example) for the authoritative variable list.

### **2.4 Disaster Recovery & Cross-Store Consistency**

* **Recovery Targets:** RPO less than 5 minutes (PostgreSQL WAL archiving + S3 versioning); RTO less than 30 minutes via PostgreSQL PITR plus 7-day `transactional_outbox` replay (a full Neo4j corpus re-index from scratch if the outbox is also lost exceeds 30 minutes and is documented as a degraded-rebuild path in [OPERATIONS.md](OPERATIONS.md) §4).
* **Atomic Synchronization:** All document and ACL state transitions write to PostgreSQL `transactional_outbox` in the same ACID transaction as the mutating table. The `aegis_outbox_relay` worker propagates mutations to Neo4j and increments `REDIS_URL` `corpus_epoch`.
* **Nightly Reconciler:** A scheduled reconciliation job compares PostgreSQL `active`/`deleted` document manifests and current `version_id`s against Neo4j `source_doc_ids` / `source_version_ids` and versioned S3 Parquet prefixes to purge orphaned nodes, expire 30-day soft-delete grace windows, sweep expired `resource_acls.expires_at` rows, and repair partial failures.
