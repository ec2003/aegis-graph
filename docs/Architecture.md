> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-ARC-003 (3 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-28 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.


## **3. Architecture Diagrams**

Store ownership — and therefore every arrow into a datastore — is fixed by
[ADR-0001](adr/0001-hybrid-multi-store-architecture.md) and amended by
[ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md): PostgreSQL is the
system of record (42 tables: `tenants` + 41 tenant-scoped RLS tables) and owns lexical (BM25)
search; Neo4j owns traversal, PPR, async `:CommunitySummary`, and per-tenant dense passage
vectors (`passage_vec_<tenant_short_id>`); `REDIS_URL` (`volatile-lru`, no TTL on
`corpus_epoch` & Celery queues, strict TTLs on Layer 2/4 caches & SSE streams; cold-start
`corpus_epoch` seeded from `tenant_settings.corpus_epoch`) owns ephemeral cache/broker state;
`REDIS_AUTH_URL` (`noeviction`, AOF-fsync) owns persistent auth revocation (`jti`/`sid`/`principal`/`tenant`/`global_before`),
lockout, and OIDC PKCE state; S3/MinIO owns versioned bytes; and `rag-ml-inference` (FastAPI
HTTP/JSON) is the single owner of synchronous Presidio NER (`PRESIDIO_SPACY_MODEL`),
`bge-reranker-v2-m3`, and DeBERTa NLI inference so `rag-api` (~300 MB) and `rag-worker-ingest`
hold zero Presidio weights. Async work is split across isolated K8s deployments from
`Dockerfile.worker` (`rag-worker-ingest` vs `rag-worker-outbox`) plus standalone
`quarantine-clamav` ([ADR-0002](adr/0002-queue-and-cross-store-propagation.md),
[ADR-0006](adr/0006-deployment-baseline.md)).

Diagrams use `<br/>` for line breaks inside labels. A lost line break that glues two words
together (`MinIOnRaw`) is a defect, not a typo.


### **3.1 High-Level End-to-End System Architecture**

```mermaid
flowchart TB
    subgraph Client["Client & verification UX (ADR-0014)"]
        UI["React 19 + Vite SPA (web-spa)<br/>Auth · Upload · PDF.js bbox<br/>SQL & subgraph drawers · Admin"]
    end

    subgraph External["External identity, delivery & LLM providers"]
        IdP["Tenant OIDC IdP<br/>(hybrid / oidc_only)"]
        SMTP["Transactional Email<br/>SMTP / webhook relay"]
        LLM["LLMGateway<br/>LLM_MODEL_FAST · LLM_MODEL_SYNTH<br/>EMBEDDING_MODEL · VLM_MODEL"]
    end

    subgraph Edge["API & security gateway"]
        API["rag-api (FastAPI, zero ML weights)<br/>Exchange-only JWT · RBAC · SecurityContext<br/>IP & tenant rate limiter · SSE"]
    end

    subgraph Inference["Synchronous ML tier (ADR-0013)"]
        ML["rag-ml-inference (FastAPI HTTP/JSON)<br/>/internal/v1/ner (2 s, fail-closed)<br/>/rerank (3 s, RRF fallback) · /nli (5 s, fail-closed)"]
    end

    subgraph Ingestion["Asynchronous ingestion & governance plane"]
        ClamAV["quarantine-clamav (standalone)<br/>ClamAV + freshclam mirror only<br/>(zero DB/S3/Redis/LLM access)"]
        Ingest["rag-worker-ingest (queue_heavy)<br/>magic/ratio · Docling · VLM · ER · Parquet<br/>(no Presidio weights, no REDIS_AUTH_URL)"]
        Outbox["rag-worker-outbox (queue_fast)<br/>Outbox relay · Reconciler · DSAR<br/>ACL expiry · async :CommunitySummary"]
    end

    subgraph Query["Adaptive hybrid agent plane (LangGraph)"]
        Router["Session owner check · Revoked-doc scrub<br/>PII query mask -> Coreference rewrite · Router"]
        Cache["4-layer cache manager<br/>retrieval_epoch + effective_principal_scope_hash"]
        FastPath["Fast single-hop path<br/>Neo4j vector + PG BM25 + rerank"]
        MultiHop["Multi-hop planner / verifier loop"]
        Duck["Sandboxed DuckDB SQL<br/>PG table ACL · sqlglot AST · 128 MB TEMP TABLE"]
        GraphRet["Neo4j ACL retriever<br/>per-doc :RELATES_TO explicit-deny · PPR"]
        Synth["Spotlighting synthesizer<br/>NLI audit · fail-closed audit<br/>detokenize · OutputSanitizer"]
    end

    subgraph Stores["Multi-store data layer"]
        S3[("S3 / MinIO<br/>versioned raw · assets · Parquet · SSE-KMS")]
        PG[("PostgreSQL 16 (42 tables, 41 RLS)<br/>metadata · BM25 · checkpoints · outbox · audit · vault")]
        Neo[("Neo4j 5<br/>per-tenant passage_vec · per-doc ACL graph")]
        RedisCache[("Redis Cache (REDIS_URL, volatile-lru)<br/>corpus_epoch (no TTL) · L2/L4 · SSE · Celery")]
        RedisAuth[("Redis Auth (REDIS_AUTH_URL, noeviction)<br/>jti/sid/principal/tenant rev · lockout · PKCE")]
    end

    subgraph Ops["LLMOps & CI/CD control plane"]
        LF["Langfuse & OTLP<br/>prompt registry · redacted C1 traces · canary"]
        CI["GitHub Actions<br/>unit · Testcontainers · Ragas · Playwright/axe"]
    end

    UI -->|HTTPS / SSE / HttpOnly cookie| API
    UI -->|presigned PUT / GET| S3
    API <-->|OIDC PKCE callback| IdP
    API -->|reset & security notices| SMTP
    API <-->|auth / sessions / audit| PG
    API <-->|fail-closed revocation & PKCE| RedisAuth
    API -->|presign versioned PUT / GET| S3
    S3 --> Ingest
    Ingest <-->|malware scan| ClamAV
    Ingest <-->|/internal/v1/ner spans| ML
    Ingest <-->|VLM / embeddings / ER| LLM
    Ingest <-->|artifact_cache, pii_vault & outbox| PG
    Ingest -->|write versioned Parquet| S3
    Outbox <-->|outbox & live PG re-check| PG
    Outbox -->|per-doc upsert / retract / :CommunitySummary| Neo
    Outbox -->|INCR corpus_epoch| RedisCache
    Outbox -->|DSAR revocation| RedisAuth
    Outbox <-->|async :CommunitySummary| LLM

    API --> Router
    Router <-->|AsyncPostgresSaver + owner & scrub| PG
    Router <-->|/internal/v1/ner query mask| ML
    Router <-->|coreference rewrite & route| LLM
    Router --> Cache
    Cache <--> RedisCache
    Cache -->|miss| FastPath
    Cache -->|complex / tabular| MultiHop
    FastPath <-->|BM25 + authoritative PG ACL| PG
    MultiHop <-->|BM25 + authoritative PG ACL| PG
    FastPath --> GraphRet
    MultiHop --> GraphRet
    FastPath <-->|/internal/v1/rerank| ML
    MultiHop <-->|/internal/v1/rerank| ML
    MultiHop --> Duck
    Duck <-->|authorized table_ids| PG
    Duck -->|validated presigned Parquet read| S3
    GraphRet <--> Neo
    FastPath --> Synth
    MultiHop --> Synth
    Synth <-->|synthesis & SQL gen| LLM
    Synth <-->|/internal/v1/nli audit| ML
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
    participant Cache as Redis Cache (volatile-lru)
    participant LG as LangGraph agent
    participant Tools as Neo4j ACL / PG BM25 / DuckDB
    participant LLM as LLMGateway (KV prefix + spotlighting)

    User->>API: POST /v1/chat/sessions/{session_id}/query (JWT)
    API->>AuthR: Verify AegisGraph JWT + fail-closed jti/sid/principal/tenant/global check
    API->>PG: Verify tenant/user active, SecurityContext, qa_sessions owner & load checkpoint
    API->>PG: Scrub prior-turn assistant text/summaries quoting revoked/deleted docs
    API->>ML: POST /internal/v1/ner (2 s, fail-closed 503 if pii_vault_enabled)
    API->>API: PIIVaultClient computes PII_<TYPE>_<hash8> via KMS-wrapped pii_hmac_key_ciphertext
    API->>LG: Coreference rewrite on PII-masked query (LLM_MODEL_FAST; persist masked turns)
    API->>Cache: Snapshot retrieval_epoch (seed from PG tenant_settings.corpus_epoch on cold start)
    API-->>User: SSE event status - checking semantic cache
    API->>Cache: Lookup (tenant_id, effective_principal_scope_hash, retrieval_epoch, mode, masked_query_vec)
    alt Semantic cache hit (similarity >= 0.96 and strict tokens match)
        Cache-->>API: Cached PII-masked audited response
        API->>PG: Re-verify cited document_id ACLs against live PG
        API->>PG: Commit fail-closed security_audit_logs (before release)
        API->>API: Detokenize authorized PII + OutputSanitizer
        API-->>User: SSE events evidence_trace, answer, done (under 100 ms)
    else Cache miss
        LG->>LG: Adaptive complexity router (fast path vs multi-hop)
        loop Up to max_iterations = 3
            API-->>User: SSE event status - executing tool hop
            LG->>Cache: Check Layer 2 tool cache (tenant + effective_principal_scope_hash + retrieval_epoch + args)
            alt Tool cache miss
                LG->>Tools: Execute Neo4j per-doc ACL / PG BM25 / locked DuckDB SELECT
                Tools-->>LG: EvidenceItem list + safe_sql / subgraph
                LG->>Cache: Store normalized evidence bound to retrieval_epoch (TTL 24 h)
            end
        end
        LG->>ML: POST /internal/v1/rerank (3 s; graceful RRF fallback on timeout/5xx)
        LG->>LLM: static prefix + nonce-wrapped evidence & metadata + masked query
        LLM-->>LG: Structured CitedSentence payload
        LG->>ML: POST /internal/v1/nli (5 s, fail-closed 503) + symbolic_guard (revise/strip)
        LG->>Cache: Populate Layer 4 cache bound to retrieval_epoch + buffer PII-masked SSE frames
        LG->>PG: Commit fail-closed security_audit_logs (before evidence_trace & answer)
        LG->>API: Detokenize authorized PII + OutputSanitizer (strip external URLs/images)
        API-->>User: SSE events evidence_trace, answer, done
        API--)API: Async fail-open redacted Langfuse/OTLP export
    end
```

### **3.3 Document Lifecycle, Write-Then-Retract & Cascading Delete Flow**

```mermaid
flowchart LR
    U["Upload / v2 / reindex / ACL edit / delete"] --> PG1[("Postgres transaction<br/>update state + insert transactional_outbox")]
    PG1 --> W{"rag-worker-outbox<br/>per-aggregate order<br/>+ live PG re-check"}
    W -->|DOC_INDEXED| IDX["1. Project per-doc :Passage & :RELATES_TO to Neo4j<br/>2. Mark document_chunks.sync_status = synced"]
    W -->|DOC_SUPERSEDED| WTR["1. Index v2 completely & flip current_version_id<br/>2. Retract v1 version_id from Neo4j<br/>3. Mark v1 chunks is_active = FALSE, sync_status = stale<br/>(preserves claim_citations ON DELETE RESTRICT)"]
    W -->|ACL_CHANGED| ACL["1. Recompute allowed_principals / denied_principals<br/>2. Update Neo4j :Passage & :RELATES_TO projections"]
    W -->|DOC_DELETED| GC["1. Soft-delete: retract Neo4j & set sync_status = deleted (30 d grace)<br/>2. Authorized re-upload reactivates doc, updates batch_items & deletes draft<br/>3. On GDPR erase / expiry: purge S3 VersionIds,<br/>ref-counted vault/cache & tombstone C2 columns"]
    IDX --> EP["Atomic Redis Cache (no TTL)<br/>INCR tenant:{tenant_id}:corpus_epoch<br/>(cold-start seeded from PG tenant_settings)"]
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
    API->>PG: Verify tenants.status=active, auth_mode, reject is_break_glass=TRUE, Argon2id, is_active
    API->>PG: Insert auth_sessions (family_id, client_mode, sha256(ag_rt_*)) + security_audit_logs
    API-->>User: 200 OK (15 min AegisGraph JWT + HttpOnly ag_rt_* cookie only)

    User->>API: POST /v1/auth/refresh (client_mode enforced + Origin check for cookie mode)
    API->>PG: Parse tenant_hex -> SET LOCAL tenant -> lock auth_sessions row
    alt Replayed already-rotated token
        API->>PG: Revoke entire family_id + write auth.session.reuse_detected
        API->>AuthR: SET auth:revoked:principal:{tenant_id}:{principal_id} = now() (TTL >= 3600 s)
        API-->>User: 401 TOKEN_REVOKED
    else Valid unrotated token
        API->>PG: Mark old rotated_at + insert successor in same family_id
        API-->>User: 200 OK (fresh JWT + rotated HttpOnly cookie)
    end

    User->>API: GET /v1/auth/oidc/{tenant_slug}/login & callback
    API->>AuthR: Store/verify state, nonce, PKCE code_verifier (5 min TTL)
    API->>IdP: Exchange code + verify ID token against SSRF-validated endpoints & JWKS
    API->>PG: Optional JIT sync (email_verified=true, never reactivate disabled / auto-link local admin)
    API-->>User: 302 FRONTEND_APP_URL + HttpOnly refresh cookie

    User->>API: Authenticated API call (Authorization: Bearer AegisGraph JWT)
    API->>AuthR: Fail-closed check jti, sid, principal, tenant & global_before
    API->>PG: Verify tenants.status=active, principals.is_active, must_rotate_password & expand effective_principal_ids
    API->>Neo: Per-tenant passage_vec + per-doc :RELATES_TO & :Passage explicit-deny traversal
    Neo-->>API: Authorized passages & subgraph only

    User->>API: POST /v1/auth/logout (cookie+Origin OR token mode Bearer + optional refresh_token)
    API->>PG: Commit auth_sessions.revoked_at + security_audit_logs (first)
    API->>AuthR: SET auth:revoked:jti:{jti} & auth:revoked:sid:{sid} (TTL >= 3600 s; 503 on Redis failure)
    API-->>User: 204 No Content (clear cookie, subsequent JWT calls 401 TOKEN_REVOKED)
```
