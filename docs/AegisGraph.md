> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-000 (0 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-28 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

# AegisGraph

**Enterprise Hybrid Graph RAG & Agentic Analytics Platform**

Design Baseline v1.0 - comprehensive product and engineering specification.

| Metadata Field | Baseline Value |
| :---- | :---- |
| **Product Name** | AegisGraph — Enterprise Hybrid Graph RAG & Agentic Analytics Platform |
| **Document Scope** | SRS, SyRS, Architecture, TDD, API, Source Code, Database Design, WBS (+ `auth-and-access-control.md`, glossary, traceability, testing, operations, threat model, privacy, ADRs `0001`–`0014`) |
| **Architectural Stack** | React 19 + Vite SPA, FastAPI, `rag-ml-inference`, LangGraph, Docling, PostgreSQL 16 (RLS + Outbox), Neo4j 5.20, DuckDB, S3/MinIO, Split Redis (Cache + Auth State), Celery, Langfuse |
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
4-layer caching with O(1) invalidation; hybrid local + per-tenant OIDC authentication,
invite-only user registration, canonical Tenant Roles, Document Ownership, 3-tier Document
Accessibility, and multi-tenant isolation with pre-retrieval explicit-deny ACLs; evaluation
harness and canary release.

**Out of scope for v1** (see [ADR-0006](adr/0006-deployment-baseline.md),
[ADR-0007](adr/0007-compliance-baseline.md)):

- A self-service cloud SaaS control plane (signup, metered billing, regional sharding).
- Model training or fine-tuning on tenant data.
- Real-time collaborative editing, or non-document data sources (tickets, chat logs, live DBs).
- Cross-region active-active failover.
- Mobile clients.

## 2. Document map

Read [docs/README.md](README.md) for the full index, reading order by role, supporting
compliance/operations/testing documents, and the single-source-of-truth matrix. Summary of the
core specification suite, distinguishing **Normative / Reference** specifications from
**Explanation** documents:

| # | Document | Type | Owns |
| :--- | :--- | :--- | :--- |
| 1 | [SRS.md](SRS.md) | Normative / Reference | Requirements (`FR`, `NR`, `NFR`, `UI`), thresholds, acceptance criteria |
| 2 | [SyRS.md](SyRS.md) | Normative / Reference | Infrastructure, network boundaries, model registry, DR |
| 3 | [Architecture.md](Architecture.md) | Explanation | Component and flow diagrams |
| 4 | [TDD.md](TDD.md) | Explanation | Mechanism designs |
| 5 | [API Documentation.md](API%20Documentation.md) | Normative / Reference | HTTP/SSE contract |
| 6 | [Source Code Documentation.md](Source%20Code%20Documentation.md) | Normative / Reference | Layout, module contracts, runtime configuration |
| 7 | [Database Design.md](Database%20Design.md) | Normative / Reference | Schema of record (42 tables, RLS, indexes, status enums) |
| 8 | [WBS.md](WBS.md) | Normative / Reference | Delivery plan and sprint sequencing |
| — | [auth-and-access-control.md](auth-and-access-control.md) | Normative / Reference | Endpoint RBAC matrix, 3-tier document ownership/accessibility, hybrid auth & offboarding lifecycle |

## 3. Decision register

Every binding architectural decision and resolved v1.0 review contradiction is recorded in
[docs/adr/](adr/README.md) (`ADR-0001` through `ADR-0014`). **Nothing in the suite is permitted
to contradict these.**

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
| How do login, logout, invite-only registration, user roles, document ownership/accessibility, and tenant admin governance work? | [ADR-0012](adr/0012-identity-authentication-and-access-control.md): per-tenant hybrid local + OIDC auth, asymmetric 15 min JWT + rotating refresh with reuse detection + fail-closed Redis revocation, routing-prefixed pre-auth RLS tokens, 3 canonical Tenant Roles + Groups, transferable Document Owner + 3-tier `private`/`restricted`/`tenant` accessibility, no silent `tenant_admin` read bypass |
| How do zero-ML-weight `rag-api`, fail-closed revocation, per-document Neo4j ACLs, intra-tenant caches, BM25-safe PII tokens, and email resets fit together? | [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md): stateless `rag-ml-inference`, split `REDIS_AUTH_URL` (`noeviction`) vs `REDIS_URL`, per-doc `:RELATES_TO` ACLs, principal-scoped caches, `PII_<TYPE>_<hash8>`, ref-counted GDPR erasure, platform `AUDIT_KMS_KEY_ID`, exchange-only JWTs, dedicated break-glass endpoint, `HttpOnly`-only cookie mode, and pluggable email adapter |
| What frontend architecture, hosting tier, UI ownership, and accessibility test tier govern the v1 web apps? | [ADR-0014](adr/0014-frontend-spa-architecture.md): React 19 + TypeScript + Vite SPA (`apps/web/`) served as static assets behind Ingress/CDN (zero SSR Node tier), complete Auth/Upload/Sharing/Viewer/Admin UI ownership, and Playwright + `axe-core` WCAG 2.1 AA tests |

## 4. What "done" means

v1 is complete when every functional requirement (`FR-01`–`FR-09`) and negative requirement
(`NR-01`–`NR-06`) in [SRS.md](SRS.md) §3 passes its acceptance and adversarial tests
(`AC-FR-*`, `AC-NR`), every user interface requirement (`UI-01`–`UI-10`) in [SRS.md](SRS.md)
§5.1 passes Playwright E2E and WCAG 2.1 AA (`axe-core`) checks, every non-functional requirement
(`NFR-01`–`NFR-08`) in [SRS.md](SRS.md) §4 meets its CI, load, security, and operational gates
(`AC-NFR-01`–`AC-NFR-08`, including `NFR-02` against the pinned models), and
[TRACEABILITY.md](TRACEABILITY.md) contains no unresolved gap. Delivery sequencing is owned by
[WBS.md](WBS.md).


