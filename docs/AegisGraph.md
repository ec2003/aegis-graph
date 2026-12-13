> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-000 (0 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-13 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

# AegisGraph

**Enterprise Hybrid Graph RAG & Agentic Analytics Platform**

Design Baseline v1.0 - comprehensive product and engineering specification.

| Metadata Field | Baseline Value |
| :---- | :---- |
| **Product Name** | AegisGraph — Enterprise Hybrid Graph RAG & Agentic Analytics Platform |
| **Document Scope** | SRS, SyRS, Architecture, TDD, API, Source Code, Database Design, WBS (+ glossary, traceability, testing, operations, threat model, privacy, ADRs) |
| **Architectural Stack** | FastAPI, LangGraph, Docling, PostgreSQL 16 (RLS + Outbox), Neo4j 5.20, DuckDB, S3/MinIO, Redis Stack/Valkey, Celery, Langfuse |
| **Status** | Design Baseline v1.0 — agreed, not implemented |
| **Index** | [docs/README.md](README.md) |

---

## 1. What this is

AegisGraph ingests heterogeneous enterprise document batches and answers multi-hop analytical
questions across unstructured text, related entities and tabular figures — with sentence-level
verifiable provenance and zero cross-tenant leakage.

It is a **specification**, not an implementation. The suite below is the contract the code must
satisfy; [`../README.md`](../README.md) tracks implementation state.

### Scope

**In scope for v1:** multi-format ingestion with quarantine and layout-aware parsing; hybrid
vector + lexical + graph retrieval; adaptive routing between fast and multi-hop paths;
sandboxed SQL over extracted tables; claim-level citations with NLI verification and abstention;
4-layer caching with O(1) invalidation; multi-tenant isolation with pre-retrieval ACLs;
evaluation harness and canary release.

**Out of scope for v1** (see [ADR-0006](adr/0006-deployment-baseline.md),
[ADR-0007](adr/0007-compliance-baseline.md)):

- A self-service cloud SaaS control plane (signup, metered billing, regional sharding).
- Model training or fine-tuning on tenant data.
- Real-time collaborative editing, or non-document data sources (tickets, chat logs, live DBs).
- Cross-region active-active failover.
- Mobile clients.

## 2. Document map

Read [docs/README.md](README.md) for the full index, reading order by role, and the
single-source-of-truth matrix. Summary of the normative documents:

| # | Document | Owns |
| :--- | :--- | :--- |
| 1 | [SRS.md](SRS.md) | Requirements, thresholds, acceptance criteria |
| 2 | [SyRS.md](SyRS.md) | Infrastructure, network boundaries, model registry, DR |
| 3 | [Architecture.md](Architecture.md) | Component and flow diagrams |
| 4 | [TDD.md](TDD.md) | Mechanism designs |
| 5 | [API Documentation.md](API%20Documentation.md) | HTTP/SSE contract |
| 6 | [Source Code Documentation.md](Source%20Code%20Documentation.md) | Layout and module contracts |
| 7 | [Database Design.md](Database%20Design.md) | Schema of record |
| 8 | [WBS.md](WBS.md) | Delivery plan |

## 3. Decision register

The v1.0 baseline left four architectural questions unresolved inside this page. They, plus three
contradictions discovered during review, are now closed by ADRs. **Nothing in the suite is
permitted to contradict these.**

| Question or contradiction in v1.0 | Resolution |
| :--- | :--- |
| Does the graph live in Neo4j or in Postgres? Which store owns dense vectors and BM25? | [ADR-0001](adr/0001-hybrid-multi-store-architecture.md): Neo4j for traversal/PPR and dense vectors; Postgres for BM25 and as system of record |
| Celery + Redis, or a Postgres-native queue (Procrastinate/Hatchet)? How is cross-store consistency guaranteed? | [ADR-0002](adr/0002-queue-and-cross-store-propagation.md): Celery + Redis, with a Postgres transactional outbox |
| Which document defines the schema? `TDD.md` and `Database Design.md` defined incompatible tables. | [ADR-0003](adr/0003-schema-of-record.md): `Database Design.md` only |
| HippoRAG 2 / LazyGraphRAG, or full Leiden community summaries? | [ADR-0004](adr/0004-graph-indexing-strategy.md): vector + BM25 + PPR by default; Leiden summaries opt-in per tenant |
| Which LLM/VLM providers, and is "pin every model" enforceable? | [ADR-0005](adr/0005-model-pinning-and-provider-policy.md): six pinned model roles behind one gateway; aliases fail startup |
| Docker Compose / single-cluster Kubernetes, or multi-tenant cloud SaaS? At what scale? | [ADR-0006](adr/0006-deployment-baseline.md): Compose for dev, single-cluster Kubernetes for prod v1; ≤50 tenants, ≤50 concurrent sessions |
| Which compliance regimes shape the SyRS: SOC 2, GDPR, HIPAA, air-gapped? | [ADR-0007](adr/0007-compliance-baseline.md): GDPR + SOC 2 at v1; HIPAA and air-gap as tenant profiles |
| How do explicit-deny ACLs project to Neo4j, and how does the PII vault avoid breaking ER/retrieval? | [ADR-0008](adr/0008-acl-projection-and-pii-vault.md): `allowed_principals` + `denied_principals` in Neo4j; keyed `HMAC-SHA256` tokens backed by `pii_vault_mappings` |
| How are SQL/graph citations FK-locked, and how do anti-DDoS delete retention and GDPR erasure coexist? | [ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md): global `evidence_id` UUIDs + `claim_citations` FK to chunk/table; 30-day soft-delete grace vs in-place GDPR tombstoning |
| How does DuckDB disable external access over presigned Parquet, and is in-process Python permitted? | [ADR-0010](adr/0010-python-sandbox-and-duckdb-isolation.md): bounded `TEMP TABLE` materialization before `enable_external_access=false`; DuckDB-only v1 (no in-process Python) |
| How are application logs, `trace_id` correlation, C2/C3 redaction, and audit/telemetry failure modes structured? | [ADR-0011](adr/0011-observability-logging-and-trace-correlation.md): 4 observability planes; canonical W3C 32-hex `trace_id`; `structlog` `stdout` JSON + shared fail-closed redaction; fail-closed audit vs. fail-open telemetry export |

## 4. What "done" means

v1 is complete when every FR in [SRS.md](SRS.md) §1.2 has an acceptance criterion that passes, the
NFR-02 gates hold in CI against the pinned models, and
[TRACEABILITY.md](TRACEABILITY.md) contains no unresolved gap. Delivery sequencing is owned by
[WBS.md](WBS.md).


