> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-ARC-003 (3 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-09 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.


## **3. Architecture Diagrams**

Store ownership — and therefore every arrow into a datastore — is fixed by
[ADR-0001](adr/0001-hybrid-multi-store-architecture.md): PostgreSQL is the system of record and
owns lexical (BM25) search; Neo4j owns traversal, PPR and the dense passage vectors; Redis owns
`corpus_epoch` and the cache layers; S3/MinIO owns bytes. Async work and cross-store propagation
are fixed by [ADR-0002](adr/0002-queue-and-cross-store-propagation.md): Celery queues plus a
Postgres transactional outbox.

Diagrams use `<br/>` for line breaks inside labels. A lost line break that glues two words
together (`MinIOnRaw`) is a defect, not a typo.


### **3.1 High-Level End-to-End System Architecture**

```mermaid
flowchart TB
    subgraph Client["Client & verification UX"]
        UI["Web App<br/>PDF.js bbox highlighter<br/>SQL & subgraph audit drawers"]
    end

    subgraph Edge["API & security gateway"]
        API["FastAPI service<br/>JWT auth · SecurityContext injection · rate limiter"]
    end

    subgraph Ingestion["Asynchronous ingestion & governance plane"]
        QScan["Quarantine worker<br/>magic bytes · zip-bomb ratio · ClamAV"]
        Parse["Heavy ML worker<br/>Docling layout · VLM captions · HMAC PII vault"]
        Index["Indexer & entity resolver<br/>parent-child chunks · Parquet export · bi-temporal ER"]
        Outbox["Outbox relay & nightly reconciler"]
    end

    subgraph Query["Adaptive hybrid agent plane (LangGraph)"]
        Cache["4-layer cache manager<br/>epoch + tool + ACL semantic cache"]
        Router["Adaptive complexity router & query rewriter"]
        FastPath["Fast single-hop path<br/>vector + BM25 + rerank"]
        MultiHop["Multi-hop planner / verifier loop"]
        Duck["Sandboxed DuckDB SQL<br/>sqlglot AST · TEMP TABLE cap · external_access=false"]
        GraphRet["Neo4j ACL retriever<br/>principal explicit-deny · PPR"]
        Synth["Spotlighting synthesizer<br/>DeBERTa NLI auditor · output sanitizer"]
    end

    subgraph Stores["Multi-store data layer"]
        S3[("S3 / MinIO<br/>raw files · Parquet · SSE-KMS")]
        PG[("PostgreSQL 16 (RLS)<br/>metadata · checkpoints · outbox · audit · artifact cache")]
        Neo[("Neo4j 5<br/>vector index · bi-temporal graph")]
        Redis[("Redis Stack / Valkey<br/>corpus_epoch · tool & semantic cache")]
    end

    subgraph Ops["LLMOps & CI/CD control plane"]
        LF["Langfuse<br/>prompt registry · redacted traces · canary metrics"]
        CI["GitHub Actions<br/>unit · Testcontainers · Ragas gate · canary"]
    end

    UI -->|presigned upload / SSE query| API
    API -->|presign PUT| S3
    S3 --> QScan --> Parse --> Index
    Parse <-->|SHA-256 artifact cache| PG
    Index -->|write metadata + outbox| PG
    Index -->|write Parquet| S3
    Outbox -->|upsert / delete graph & vectors| Neo
    Outbox -->|INCR corpus_epoch| Redis

    API --> Cache
    Cache <--> Redis
    Cache -->|miss| Router
    Router <-->|AsyncPostgresSaver| PG
    Router -->|simple lookup| FastPath
    Router -->|complex / tabular| MultiHop
    FastPath --> GraphRet
    MultiHop --> GraphRet
    MultiHop --> Duck
    Duck -->|presigned Parquet read| S3
    GraphRet <--> Neo
    FastPath --> Synth
    MultiHop --> Synth
    Synth -->|SSE stream + audit log| API
    Synth -.->|redacted telemetry| LF
    CI -.->|deploy & verify| API
```

### **3.2 Hybrid Query Execution & 4-Layer Cache Sequence**

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant API as FastAPI (SecurityContext)
    participant Cache as Redis cache + epoch
    participant LG as LangGraph agent
    participant Tools as Neo4j ACL / sandboxed DuckDB
    participant LLM as Synthesizer (KV prefix + spotlighting)
    participant NLI as DeBERTa NLI + output sanitizer

    User->>API: POST /v1/chat/sessions/{session_id}/query (JWT)
    API->>API: Resolve immutable SecurityContext (tenant_id, roles)
    API-->>User: SSE event status - checking semantic cache
    API->>Cache: Lookup (tenant_id, role_hash, corpus_epoch, query_vec)
    alt Semantic cache hit (similarity >= 0.96 and strict tokens match)
        Cache-->>API: Cached audited response
        API-->>User: SSE events answer + done (under 100 ms)
    else Cache miss
        API->>LG: Load checkpoint and rewrite coreferences
        LG->>LG: Adaptive complexity router (fast path vs multi-hop)
        loop Up to max_iterations = 3
            API-->>User: SSE event status - executing tool hop
            LG->>Cache: Check Layer 2 tool micro-cache (tenant + epoch + canonical args)
            alt Tool cache miss
                LG->>Tools: Execute Neo4j path-ACL query or locked DuckDB SELECT
                Tools-->>LG: EvidenceItem list + safe_sql / subgraph
                LG->>Cache: Store normalized evidence (TTL 24 h)
            end
        end
        LG->>LLM: static prefix + nonce-wrapped evidence + query
        LLM-->>LG: Structured CitedSentence payload
        LG->>NLI: Verify entailment and strip external links
        NLI-->>LG: Audited response + nli_pass_rate
        LG->>Cache: Populate Layer 4 semantic cache
        LG->>API: Write immutable security_audit_logs + Langfuse span
        API-->>User: SSE events evidence_trace, answer, done
    end
```

### **3.3 Document Lifecycle, Write-Then-Retract & Cascading Delete Flow**

```mermaid
flowchart LR
    U["Upload v2 / delete request"] --> PG1[("Postgres transaction<br/>update documents + insert outbox")]
    PG1 --> W{"Event type?"}
    W -->|DOC_SUPERSEDED| WTR["1. Ingest and index v2 completely<br/>2. Retract v1 version_id from Neo4j<br/>3. Delete v1 Parquet and chunks"]
    W -->|DOC_DELETED| GC["1. Soft-delete: hide access & purge Neo4j (30-day grace)<br/>2. Re-upload identical SHA-256 restores without re-parse<br/>3. On GDPR erase / expiry: purge S3 & tombstone chunks"]
    WTR --> EP["Atomic Redis<br/>INCR tenant:id:corpus_epoch"]
    GC --> EP
    EP --> DONE["Stale tool and semantic caches<br/>invalidated in O(1)"]
```
