> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-SYRS-002 (2 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-09 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

## **2. System Requirements Specification (SyRS)**

### **2.1 Compute & Storage Infrastructure Matrix (Baseline Production Cluster)**

| Service Tier | Recommended Runtime / Engine | Baseline Sizing | Scaling & Packaging Notes |
| :---- | :---- | :---- | :---- |
| **API & Orchestration (rag-api)** | Python 3.12, FastAPI, Uvicorn, LangGraph | 2+ replicas × 2 vCPU, 4 GB RAM | Stateless; lightweight image (~300 MB); HPA on CPU/SSE concurrency. |
| **Heavy ML Worker (rag-worker)** | Python 3.12, Celery / Procrastinate, Docling, DeBERTa NLI, Presidio | 2+ replicas × 4 vCPU, 16 GB RAM, 1× NVIDIA L4/T4 GPU (optional CPU fallback) | Docling & DeBERTa weights baked into Docker image layer; warm SIGTERM draining; split queue_heavy vs. queue_fast. |
| **Quarantine Scanner** | ClamAV Daemon + python-magic | 2 vCPU, 4 GB RAM | Isolated pre-parse stage; enforces decompression ratio caps. |
| **Relational Metadata Store** | PostgreSQL 16+ | 4 vCPU, 16 GB RAM, 200 GB NVMe SSD | Hosts RLS tables, AsyncPostgresSaver checkpoints, artifact_cache, transactional_outbox, and security_audit_logs. |
| **Graph & Vector Store** | Neo4j 5.20+ (Enterprise / Aura) | 4 vCPU, 32 GB RAM (16 GB heap + 12 GB pagecache), 300 GB SSD | Hosts native vector index, entity/passage graph, and GDS/Personalized PageRank projections. |
| **Cache & Epoch Store** | Redis Stack 7.2+ / Valkey (with RediSearch) | 2 vCPU, 8 GB RAM (AOF persistence enabled) | Hosts corpus_epoch counters, Layer 2 tool cache, and Layer 4 ACL-partitioned HNSW semantic cache. |
| **Object & Tabular Store** | AWS S3 / Self-Hosted MinIO | Elastic storage with SSE-KMS | Stores raw uploaded files, cropped visual assets, and immutable Apache Parquet tables. |
| **Code Execution Sandbox (v2 optional)** | E2B / gVisor ephemeral microVMs (deferred in v1; [ADR-0010](adr/0010-python-sandbox-and-duckdb-isolation.md)) | 1 vCPU, 1 GB RAM per run, 10 s timeout | Strictly --network=none, read-only rootfs, zero host mounts; no in-process fallback. |
| **LLMOps & Telemetry** | Langfuse (Self-Hosted or Cloud) | 2 vCPU, 8 GB RAM + ClickHouse/Postgres | Stores redacted traces, cost metrics, evaluation runs, and versioned prompts. |

### **2.2 Network Topology & Security Boundaries**

* **Public Edge:** TLS 1.3 termination at API Gateway / Ingress Controller with JWT validation, per-tenant RPM/TPM throttling, and strict CORS.  
* **Private Application Subnet:** rag-api and rag-worker run as non-root Linux users with read-only root filesystems.  
* **Egress Allowlisting:** Parser and worker containers can communicate *only* with internal PostgreSQL, Neo4j, Redis, S3/MinIO, and the configured LLM gateway endpoint—blocking SSRF against cloud metadata services (169.254.169.254).  
* **Data-Plane Isolation:** Database subnets accept connections strictly from authenticated internal service principals over mTLS/TLS.

### 2.3 Pinned model & dependency registry

Model pins are owned by [ADR-0005](adr/0005-model-pinning-and-provider-policy.md), which defines six
roles and forbids floating aliases. Startup validation fails closed when a pin is missing or looks
like an alias. Summary:

| Role | Variable | Pin class |
| :--- | :--- | :--- |
| Router / rewriter / entity disambiguation | `LLM_MODEL_FAST` | Dated small-model snapshot |
| Synthesis / complex SQL generation | `LLM_MODEL_SYNTH` | Dated frontier snapshot, KV-prefix caching enabled |
| NLI citation auditor | `NLI_MODEL` | Self-hosted DeBERTa-v3-large-MNLI weights + digest |
| Embeddings | `EMBEDDING_MODEL` | Matryoshka-capable, truncated to 1,024 dims, blue/green index aliases |
| Chart / image captioning | `VLM_MODEL` | Dated snapshot |
| Cross-encoder reranker | `RERANKER_MODEL` | Self-hosted weights + digest |

**CI stability rule.** Production and evaluation pipelines pin all six roles. An unpinned alias is
a defect, not a convenience, and an eval run is only comparable against a baseline recorded with
identical pins (`eval_runs.pipeline_config_jsonb`).

**Dependency registry.** Docling (`PARSER_VERSION`), Microsoft Presidio, sqlglot, Ragas and the
NLI/reranker weights are pinned in the same way; a bump invalidates the Layer-1 artifact cache and
triggers a backfill. See [.env.example](../.env.example) for the authoritative variable list.

### **2.4 Disaster Recovery & Cross-Store Consistency**

* **Recovery Targets:** RPO less than 5 minutes (PostgreSQL WAL archiving + S3 versioning); RTO less than 30 minutes.  
* **Atomic Synchronization:** All document state transitions write to PostgreSQL transactional_outbox in the same ACID transaction as the documents table. An outbox relay propagates mutations to Neo4j and increments Redis corpus_epoch.  
* **Nightly Reconciler:** A scheduled reconciliation job compares PostgreSQL ACTIVE/DELETED manifests against Neo4j source_doc_ids and S3 Parquet prefixes to purge orphaned nodes and repair partial failures.
