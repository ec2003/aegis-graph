> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-ARC-003 (3 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-27 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.


## **3. Architecture Diagrams**

Store ownership — and therefore every arrow into a datastore — is fixed by
[ADR-0001](adr/0001-hybrid-multi-store-architecture.md) and amended by
[ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md): PostgreSQL is the
system of record and owns lexical (BM25) search; Neo4j owns traversal, PPR, and dense passage
vectors; `REDIS_URL` owns ephemeral `corpus_epoch`, caches, Celery broker, and SSE streams;
`REDIS_AUTH_URL` owns persistent `noeviction` auth revocation, lockout, and OIDC PKCE state;
S3/MinIO owns versioned bytes; and `rag-ml-inference` owns synchronous Presidio, reranker, and
DeBERTa NLI inference so `rag-api` stays ~300 MB with zero ML weights. Async work and cross-store
propagation are fixed by [ADR-0002](adr/0002-queue-and-cross-store-propagation.md).

Diagrams use `<br/>` for line breaks inside labels. A lost line break that glues two words
together (`MinIOnRaw`) is a defect, not a typo.


### **3.1 High-Level End-to-End System Architecture**

```mermaid
flowchart TB
    subgraph Client["Client & verification UX (ADR-0014)"]
        UI["React 19 + Vite SPA (web-spa)<br/>Auth · Upload · PDF.js bbox<br/>SQL & subgraph drawers · Admin"]
    end

    subgraph External["External identity & delivery"]
        IdP["Tenant OIDC IdP<br/>(hybrid / oidc_only)"]
        SMTP["Transactional Email<br/>SMTP / webhook relay"]
    end

    subgraph Edge["API & security gateway"]
        API["rag-api (FastAPI, zero ML weights)<br/>Exchange-only JWT · RBAC · SecurityContext<br/>IP & tenant rate limiter · SSE"]
    end

    subgraph Inference["Synchronous ML tier (ADR-0013)"]
        ML["rag-ml-inference (stateless)<br/>Presidio NER · bge-reranker-v2-m3 · DeBERTa NLI"]
    end

    subgraph Ingestion["Asynchronous ingestion & governance plane"]
        QScan["Quarantine worker<br/>magic bytes · zip-bomb ratio · ClamAV"]
        Parse["Heavy ML worker (rag-worker)<br/>Docling layout · Presidio PII vault · VLM captions"]
        Index["Indexer & entity resolver<br/>parent-child chunks · Parquet export · bi-temporal ER"]
        Outbox["Outbox relay & nightly reconciler"]
    end

    subgraph Query["Adaptive hybrid agent plane (LangGraph)"]
        Router["Session owner check · Checkpoint load<br/>Coreference rewrite · PII query mask · Router"]
        Cache["4-layer cache manager<br/>epoch + principal-scoped tool & semantic cache"]
        FastPath["Fast single-hop path<br/>Neo4j vector + PG BM25 + rerank"]
        MultiHop["Multi-hop planner / verifier loop"]
        Duck["Sandboxed DuckDB SQL<br/>PG table ACL · sqlglot AST · TEMP TABLE cap"]
        GraphRet["Neo4j ACL retriever<br/>per-doc :RELATES_TO explicit-deny · PPR"]
        Synth["Spotlighting synthesizer<br/>NLI audit · fail-closed audit · detokenize · sanitizer"]
    end

    subgraph Stores["Multi-store data layer"]
        S3[("S3 / MinIO<br/>versioned raw · assets · Parquet · SSE-KMS")]
        PG[("PostgreSQL 16 (RLS)<br/>metadata · BM25 · checkpoints · outbox · audit · vault")]
        Neo[("Neo4j 5<br/>vector index · per-doc ACL bi-temporal graph")]
        RedisCache[("Redis Cache (REDIS_URL)<br/>corpus_epoch · L2/L4 caches · SSE · Celery")]
        RedisAuth[("Redis Auth (REDIS_AUTH_URL, noeviction)<br/>JWT revocation · lockout · OIDC PKCE state")]
    end

    subgraph Ops["LLMOps & CI/CD control plane"]
        LF["Langfuse & OTLP<br/>prompt registry · redacted C1 traces · canary"]
        CI["GitHub Actions<br/>unit · Testcontainers · Ragas · Playwright/axe"]
    end

    UI -->|HTTPS / SSE / HttpOnly cookie| API
    API <-->|OIDC PKCE callback| IdP
    API -->|reset & security notices| SMTP
    API <-->|auth / sessions / audit| PG
    API <-->|fail-closed revocation & PKCE| RedisAuth
    API -->|presign versioned PUT| S3
    S3 --> QScan --> Parse --> Index
    Parse <-->|artifact_cache & pii_vault| PG
    Index -->|write metadata + outbox| PG
    Index -->|write versioned Parquet| S3
    Outbox -->|per-doc upsert / retract| Neo
    Outbox -->|INCR corpus_epoch| RedisCache

    API --> Router
    Router <-->|AsyncPostgresSaver + owner check| PG
    Router <-->|Presidio query mask| ML
    Router --> Cache
    Cache <--> RedisCache
    Cache -->|miss| FastPath
    Cache -->|complex / tabular| MultiHop
    FastPath <-->|BM25 + authoritative PG ACL| PG
    MultiHop <-->|BM25 + authoritative PG ACL| PG
    FastPath --> GraphRet
    MultiHop --> GraphRet
    FastPath <-->|bge-reranker-v2-m3| ML
    MultiHop <-->|bge-reranker-v2-m3| ML
    MultiHop --> Duck
    Duck <-->|authorized table_ids| PG
    Duck -->|presigned Parquet read| S3
    GraphRet <--> Neo
    FastPath --> Synth
    MultiHop --> Synth
    Synth <-->|DeBERTa NLI audit| ML
    Synth -->|fail-closed PG audit + SSE stream| API
    Synth -.->|fail-open redacted telemetry| LF
    CI -.->|deploy & verify| API
```

### **3.2 Hybrid Query Execution & 4-Layer Cache Sequence**

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant API as rag-api (SecurityContext)
    participant AuthR as Redis Auth (noeviction)
    participant PG as PostgreSQL 16 (RLS)
    participant ML as rag-ml-inference
    participant Cache as Redis Cache + epoch
    participant LG as LangGraph agent
    participant Tools as Neo4j ACL / PG BM25 / DuckDB
    participant LLM as Synthesizer (KV prefix + spotlighting)

    User->>API: POST /v1/chat/sessions/{session_id}/query (JWT)
    API->>AuthR: Verify AegisGraph JWT + fail-closed revocation check
    API->>PG: Resolve SecurityContext + verify qa_sessions owner + load checkpoint
    API->>LG: Rewrite coreferences (drop any revoked prior-turn doc refs)
    LG->>ML: Mask query PII into PII_<TYPE>_<hash8> (when pii_vault_enabled)
    API-->>User: SSE event status - checking semantic cache
    API->>Cache: Lookup (tenant_id, principal_scope_hash, corpus_epoch, masked_query_vec)
    alt Semantic cache hit (similarity >= 0.96 and strict tokens match)
        Cache-->>API: Cached PII-masked audited response
        API->>PG: Commit fail-closed security_audit_logs + detokenize PII
        API-->>User: SSE events answer + done (under 100 ms)
    else Cache miss
        LG->>LG: Adaptive complexity router (fast path vs multi-hop)
        loop Up to max_iterations = 3
            API-->>User: SSE event status - executing tool hop
            LG->>Cache: Check Layer 2 tool cache (tenant + principal_scope_hash + epoch + args)
            alt Tool cache miss
                LG->>Tools: Execute Neo4j per-doc ACL / PG BM25 / locked DuckDB SELECT
                Tools-->>LG: EvidenceItem list + safe_sql / subgraph
                LG->>Cache: Store normalized evidence (TTL 24 h)
            end
        end
        LG->>ML: Cross-encoder rerank (bge-reranker-v2-m3)
        LG->>LLM: static prefix + nonce-wrapped evidence & metadata + query
        LLM-->>LG: Structured CitedSentence payload
        LG->>ML: DeBERTa NLI audit + symbolic guard (revise/strip unsupported)
        LG->>Cache: Populate Layer 4 semantic cache (PII-masked only)
        LG->>PG: Commit fail-closed security_audit_logs (before response release)
        LG->>API: Detokenize authorized PII + OutputSanitizer (strip URLs/images)
        API-->>User: SSE events evidence_trace, answer, done
        API--)API: Async fail-open redacted Langfuse/OTLP export
    end
```

### **3.3 Document Lifecycle, Write-Then-Retract & Cascading Delete Flow**

```mermaid
flowchart LR
    U["Upload / v2 / ACL edit / delete"] --> PG1[("Postgres transaction<br/>update state + insert transactional_outbox")]
    PG1 --> W{"Event type?"}
    W -->|DOC_INDEXED| IDX["1. Project per-doc :Passage & :RELATES_TO to Neo4j<br/>2. Mark document_chunks.sync_status = synced"]
    W -->|DOC_SUPERSEDED| WTR["1. Index v2 completely & flip current_version_id<br/>2. Retract v1 version_id from Neo4j<br/>3. Mark v1 chunks is_active = FALSE, sync_status = stale<br/>(preserves claim_citations ON DELETE RESTRICT)"]
    W -->|ACL_CHANGED| ACL["1. Recompute allowed_principals / denied_principals<br/>2. Update Neo4j :Passage & :RELATES_TO projections"]
    W -->|DOC_DELETED| GC["1. Soft-delete: hide access & retract Neo4j (30-day grace)<br/>2. Authorized re-upload re-activates without re-parse<br/>3. On GDPR erase / expiry: purge S3 VersionIds,<br/>ref-counted vault/cache & tombstone C2 columns"]
    IDX --> EP["Atomic Redis Cache<br/>INCR tenant:{tenant_id}:corpus_epoch"]
    WTR --> EP
    ACL --> EP
    GC --> EP
    EP --> DONE["Stale Layer 2 & Layer 4 caches<br/>invalidated in O(1)"]
```

### **3.4 Authentication, Refresh Rotation, OIDC PKCE & Document Access Resolution**

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant API as rag-api (auth & SecurityContext)
    participant IdP as Tenant OIDC IdP
    participant PG as PostgreSQL 16 (RLS)
    participant AuthR as Redis Auth (noeviction)
    participant Neo as Neo4j (per-doc ACL)

    User->>API: POST /v1/auth/login (tenant_slug, email, password)
    API->>PG: Resolve tenant_id by slug, SET LOCAL app.current_tenant_id
    API->>PG: Verify status=active, auth_mode, Argon2id hash, is_active
    API->>PG: Insert auth_sessions (family_id, sha256(ag_rt_*)) + security_audit_logs
    API-->>User: 200 OK (15 min AegisGraph JWT + HttpOnly ag_rt_* cookie only)

    User->>API: POST /v1/auth/refresh (HttpOnly cookie + Origin check)
    API->>PG: Parse tenant_hex -> SET LOCAL tenant -> lock auth_sessions row
    alt Replayed already-rotated token
        API->>PG: Revoke entire family_id + write auth.session.reuse_detected
        API->>AuthR: SET auth:revoked:principal:{tenant_id}:{principal_id} = now()
        API-->>User: 401 TOKEN_REVOKED
    else Valid unrotated token
        API->>PG: Mark old rotated_at + insert successor in same family_id
        API-->>User: 200 OK (fresh JWT + rotated HttpOnly cookie)
    end

    User->>API: GET /v1/auth/oidc/{tenant_slug}/login & callback
    API->>AuthR: Store/verify state, nonce, PKCE code_verifier (5 min TTL)
    API->>IdP: Exchange code + verify ID token against SSRF-validated JWKS
    API->>PG: Optional JIT sync (email_verified=true, never auto-link local admin)
    API-->>User: 302 FRONTEND_APP_URL + HttpOnly refresh cookie

    User->>API: Authenticated API call (Authorization: Bearer AegisGraph JWT)
    API->>AuthR: Fail-closed check auth:revoked:jti and auth:revoked:principal
    API->>PG: Expand effective_principal_ids (cycle-safe active groups + all_users)
    API->>Neo: Per-doc :RELATES_TO & :Passage explicit-deny traversal
    Neo-->>API: Authorized passages & subgraph only

    User->>API: POST /v1/auth/logout (Origin verified)
    API->>PG: Commit auth_sessions.revoked_at + security_audit_logs (first)
    API->>AuthR: SET auth:revoked:jti:{jti} (fail-closed, TTL = remaining JWT life)
    API-->>User: 204 No Content (clear cookie, subsequent JWT calls 401 TOKEN_REVOKED)
```
