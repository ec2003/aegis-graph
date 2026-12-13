> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-DB-007 (7 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-13 · **Index:** [docs/README.md](README.md)
>
> This document specifies a target design. No part of it is implemented in this repository yet; see the [roadmap](../README.md#roadmap) for current state.

This relational database schema targets **PostgreSQL 16+** and enforces the core reliability invariants of your multi-document AI Agent Q&A platform directly at the database layer: **immutable document versioning** to surface cross-document conflicts, **strict foreign-key citation binding** to eliminate fabricated chunk references, **pre-retrieval RBAC/ACL filtering** to prevent unauthorized context leakage, and **full trajectory logging** to power your automated evaluation and HITL flywheel.

## **Core Design Principles**

* **Version-First Immutability:** Every section, chunk, extracted table, and citation binds to a specific version_id rather than a mutable document_id. When a newer revision arrives, old versions remain queryable for audit trails and conflict detection without polluting active retrieval.  
* **Dual-Layer Hierarchy (ltree + Self-Referencing FK):** document_sections stores parent-child document structure, allowing the agent to retrieve a pinpoint child chunk (document_chunks) and deterministically expand to its parent section or sibling chunks via SQL.  
* **Deterministic Tabular Storage:** Tables extracted from PDFs or spreadsheets live in extracted_tables as structured JSONB (headers, rows, typed units) so aggregation tools compute exact values instead of relying on LLM text-chunk estimation.  
* **Zero-Polymorphism Referential Integrity:** resource_acls uses mutually exclusive foreign keys (document_id or section_id) enforced by a CHECK constraint rather than untyped polymorphic IDs, preserving automatic cascading deletes and FK validation.  
* **Hybrid Vector Store Sync:** The RDB acts as the **System of Record**. Each row in `document_chunks` holds a `vector_store_id` and `sync_status` to keep the external vector index in Neo4j strictly consistent during delta updates and soft deletes ([ADR-0001](adr/0001-hybrid-multi-store-architecture.md)). PostgreSQL is **not** a vector store: dense vectors live in Neo4j, and BM25 lexical search lives here (`search_tsv`). `pgvector` is not used.

## **Domain Overview**

| Domain | Tables | Primary Responsibility | Mapped WBS |
| :---- | :---- | :---- | :---- |
| **1. Document Registry & Versioning** | tenants, tenant_settings, documents, document_versions, ingestion_jobs | Multi-tenant isolation, per-tenant profiles, SHA-256 deduplication, version lineage, delta-sync tracking | 1.2.4, 2.1.3, 2.3.1 |
| **2. Structural Chunks & Tables** | document_sections, document_chunks, extracted_tables | Parent-child hierarchy, bounding-box coordinates for UI highlighting, structured tables | 2.1.2, 2.2.1, 2.3.1 |
| **3. Cross-Document Graph** | entities, entity_mentions, entity_relations, entity_merge_candidates, document_links | Canonical entities, bi-temporal triples, HITL ER queue, explicit citation/amendment/conflict edges | 2.2.2, 2.3.3 |
| **4. Access Control & Privacy** | principals, principal_memberships, resource_acls, pii_vault_mappings | User/group resolution, Allow/Deny security filtering, per-tenant HMAC PII vault | 2.2.3, 2.2.5, 4.2.2 |
| **5. Agent Execution & Citations** | qa_sessions, qa_turns, agent_trace_steps, answer_claims, claim_citations | Stateful multi-hop logs, retry audits, claim-level verification, FK-locked citations | 3.2.3, 4.1.2, 5.2.1 |
| **6. Evals & HITL Flywheel** | user_feedback, golden_eval_cases, eval_runs, eval_case_results | User hallucination reports, golden test benchmarks, CI/CD regression gates | 5.1.1–5.1.3, 6.2.2 |

**This document is the single schema of record** ([ADR-0003](adr/0003-schema-of-record.md)). No other
document defines a table; [TDD.md](TDD.md) §4.1 records only the invariants the schema enforces.
Dense vectors are **not** stored here — they live in Neo4j ([ADR-0001](adr/0001-hybrid-multi-store-architecture.md)).


## **Complete PostgreSQL DDL**

### **Prerequisites & Extensions**

```sql
CREATE EXTENSION IF NOT EXISTS pgcrypto;   -- gen_random_uuid()  
CREATE EXTENSION IF NOT EXISTS ltree;      -- hierarchical section paths  
CREATE EXTENSION IF NOT EXISTS pg_trgm;    -- fuzzy entity/alias matching

```
### **1. Document Registry & Versioning**

```sql
CREATE TABLE tenants (  
    tenant_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    slug            TEXT NOT NULL UNIQUE,  
    name            TEXT NOT NULL,  
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE tenant_settings (
    tenant_id         UUID PRIMARY KEY REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    kms_key_id        TEXT NOT NULL,
    hipaa_profile     BOOLEAN NOT NULL DEFAULT FALSE,
    pii_vault_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    leiden_enabled    BOOLEAN NOT NULL DEFAULT FALSE,
    retention_days    INTEGER NOT NULL DEFAULT 2555 CHECK (retention_days > 0),
    tpm_limit         INTEGER NOT NULL DEFAULT 100000 CHECK (tpm_limit > 0),
    rpm_limit         INTEGER NOT NULL DEFAULT 600 CHECK (rpm_limit > 0),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE documents (
    document_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    external_source_uri TEXT NOT NULL,  
    source_system       TEXT NOT NULL, -- 'sharepoint', 's3', 'confluence', 'upload'  
    title               TEXT NOT NULL,  
    doc_type            TEXT NOT NULL
                        CHECK (doc_type IN ('pdf', 'docx', 'xlsx', 'pptx', 'csv', 'png', 'jpeg')),
    current_version_id  UUID,          -- FK added below (deferrable)
    status              TEXT NOT NULL DEFAULT 'draft'
                        CHECK (status IN ('draft', 'active', 'archived', 'deleted')),
    metadata_jsonb      JSONB NOT NULL DEFAULT '{}'::jsonb,  
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),  
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),  
    deleted_at          TIMESTAMPTZ,  
    UNIQUE (tenant_id, external_source_uri)  
);

CREATE TABLE document_versions (  
    version_id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id                UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    document_id              UUID NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,  
    version_number           INTEGER NOT NULL CHECK (version_number > 0),  
    version_label            TEXT,       -- e.g., 'v2.1-final', '2026-Q1'  
    content_sha256           CHAR(64) NOT NULL,  
    storage_uri              TEXT NOT NULL,  
    author                   TEXT,  
    effective_date           DATE,       -- critical for resolving temporal conflicts  
    page_count               INTEGER CHECK (page_count >= 0),  
    ingestion_status         TEXT NOT NULL DEFAULT 'pending'
                             CHECK (ingestion_status IN (
                                 'pending', 'quarantine_passed', 'quarantined',
                                 'parsing', 'embedding', 'indexed', 'failed', 'superseded'
                             )),
    superseded_by_version_id UUID REFERENCES document_versions(version_id),  
    ingested_at              TIMESTAMPTZ,  
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),  
    UNIQUE (document_id, version_number),  
    UNIQUE (document_id, content_sha256) -- prevents duplicate re-ingestion of identical bytes  
);

ALTER TABLE documents  
    ADD CONSTRAINT fk_documents_current_version  
    FOREIGN KEY (current_version_id) REFERENCES document_versions(version_id)  
    DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE ingestion_jobs (  
    job_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    version_id      UUID NOT NULL REFERENCES document_versions(version_id) ON DELETE CASCADE,  
    stage           TEXT NOT NULL
                    CHECK (stage IN ('quarantine', 'parse', 'chunk', 'extract_entities', 'embed_sync', 'complete')),
    status          TEXT NOT NULL  
                    CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),  
    parser_version  TEXT NOT NULL,  
    metrics_jsonb   JSONB NOT NULL DEFAULT '{}'::jsonb,  
    error_payload   JSONB,  
    started_at      TIMESTAMPTZ,  
    completed_at    TIMESTAMPTZ,  
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()  
);

```
### **2. Structural Chunks, Layout & Extracted Tables**

```sql
CREATE TABLE document_sections (  
    section_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    version_id        UUID NOT NULL REFERENCES document_versions(version_id) ON DELETE CASCADE,  
    parent_section_id UUID REFERENCES document_sections(section_id) ON DELETE CASCADE,  
    section_path      LTREE NOT NULL,   -- e.g., 'sec_1.sec_2.sec_4' for instant subtree queries  
    heading_title     TEXT NOT NULL,  
    hierarchy_level   SMALLINT NOT NULL CHECK (hierarchy_level >= 1),  
    ordinal           INTEGER NOT NULL,  
    page_start        INTEGER,  
    page_end          INTEGER,  
    full_text         TEXT NOT NULL,  
    token_count       INTEGER NOT NULL CHECK (token_count >= 0),  
    UNIQUE (version_id, section_path)  
);

CREATE TABLE document_chunks (  
    chunk_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    version_id        UUID NOT NULL REFERENCES document_versions(version_id) ON DELETE CASCADE,  
    section_id        UUID NOT NULL REFERENCES document_sections(section_id) ON DELETE CASCADE,
    parent_chunk_id   UUID REFERENCES document_chunks(chunk_id) ON DELETE CASCADE,
    chunk_tier        TEXT NOT NULL DEFAULT 'child'
                      CHECK (chunk_tier IN ('parent', 'child')),
    chunk_index       INTEGER NOT NULL CHECK (chunk_index >= 0),
    chunk_type        TEXT NOT NULL DEFAULT 'paragraph'  
                      CHECK (chunk_type IN ('paragraph', 'list', 'table_summary', 'footnote', 'header')),  
    content_text      TEXT NOT NULL,  
    token_count       INTEGER NOT NULL CHECK (token_count > 0),  
    page_number       INTEGER,  
    char_start        INTEGER CHECK (char_start >= 0),  
    char_end          INTEGER CHECK (char_end >= char_start),  
    -- Exact PDF/DOM coordinates for side-by-side citation highlighting in the UI  
    bbox_jsonb        JSONB NOT NULL DEFAULT '[]'::jsonb,  
    vector_store_id   TEXT UNIQUE,  
    embedding_model   TEXT,  
    sync_status       TEXT NOT NULL DEFAULT 'pending'  
                      CHECK (sync_status IN ('pending', 'synced', 'stale', 'deleted')),  
    is_active         BOOLEAN NOT NULL DEFAULT TRUE,  
    -- Built-in lexical search column complementing dense vector retrieval  
    search_tsv        TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content_text)) STORED,  
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),  
    UNIQUE (version_id, chunk_index)  
);

CREATE TABLE extracted_tables (  
    table_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    version_id        UUID NOT NULL REFERENCES document_versions(version_id) ON DELETE CASCADE,  
    section_id        UUID REFERENCES document_sections(section_id) ON DELETE SET NULL,  
    page_number       INTEGER,  
    table_caption     TEXT,  
    headers_jsonb     JSONB NOT NULL,   -- ["Metric", "FY2025", "FY2026"]  
    rows_jsonb        JSONB NOT NULL,   -- [{"Metric": "Revenue", "FY2025": 12.4, ...}]  
    row_count         INTEGER NOT NULL CHECK (row_count >= 0),  
    summary_chunk_id  UUID REFERENCES document_chunks(chunk_id) ON DELETE SET NULL,  
    -- Canonical rows above are the audit copy; this is the export DuckDB reads.
    parquet_key       TEXT NOT NULL,
    bbox_jsonb        JSONB NOT NULL DEFAULT '[]'::jsonb,  
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()  
);

```
### **3. Cross-Document Entities & Relationship Graph**

```sql
CREATE TABLE entities (  
    entity_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    canonical_name    TEXT NOT NULL,  
    entity_type       TEXT NOT NULL, -- 'policy', 'product', 'organization', 'regulation', 'clause'  
    aliases_jsonb     JSONB NOT NULL DEFAULT '[]'::jsonb,  
    attributes_jsonb  JSONB NOT NULL DEFAULT '{}'::jsonb,  
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),  
    UNIQUE (tenant_id, entity_type, canonical_name)  
);

CREATE TABLE entity_mentions (  
    mention_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    entity_id         UUID NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,  
    version_id        UUID NOT NULL REFERENCES document_versions(version_id) ON DELETE CASCADE,  
    chunk_id          UUID NOT NULL REFERENCES document_chunks(chunk_id) ON DELETE CASCADE,  
    surface_form      TEXT NOT NULL,  
    char_start        INTEGER,
    char_end          INTEGER,  
    confidence_score  REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0)
);

-- Canonical bi-temporal triples projected to Neo4j :RELATES_TO (ADR-0001)
CREATE TABLE entity_relations (
    relation_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    subject_entity_id  UUID NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
    predicate          TEXT NOT NULL,
    object_entity_id   UUID NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
    source_version_ids UUID[] NOT NULL DEFAULT '{}',
    source_chunk_ids   UUID[] NOT NULL DEFAULT '{}',
    valid_from         TIMESTAMPTZ,
    valid_to           TIMESTAMPTZ,
    recorded_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    confidence_score   REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, subject_entity_id, predicate, object_entity_id, valid_from)
);

-- HITL entity-resolution queue for borderline similarity matches (0.80 - 0.90)
CREATE TABLE entity_merge_candidates (
    candidate_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id                UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    source_entity_id         UUID NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
    target_entity_id         UUID NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
    similarity_score         REAL NOT NULL CHECK (similarity_score >= 0.0 AND similarity_score <= 1.0),
    status                   TEXT NOT NULL DEFAULT 'pending'
                             CHECK (status IN ('pending', 'approved', 'rejected')),
    reviewed_by_principal_id UUID REFERENCES principals(principal_id),
    reviewed_at              TIMESTAMPTZ,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (source_entity_id <> target_entity_id),
    UNIQUE (tenant_id, source_entity_id, target_entity_id)
);

CREATE TABLE document_links (
    link_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    source_version_id   UUID NOT NULL REFERENCES document_versions(version_id) ON DELETE CASCADE,  
    source_chunk_id     UUID REFERENCES document_chunks(chunk_id) ON DELETE SET NULL,  
    target_document_id  UUID NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,  
    target_version_id   UUID REFERENCES document_versions(version_id) ON DELETE SET NULL,  
    link_type           TEXT NOT NULL  
                        CHECK (link_type IN ('cites', 'amends', 'supersedes', 'contradicts', 'implements', 'related')),  
    evidence_snippet    TEXT,  
    confidence_score    REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),  
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),  
    UNIQUE (source_version_id, source_chunk_id, target_document_id, link_type)  
);

```
### **4. Security & Granular RBAC / ACL**

```sql
CREATE TABLE principals (  
    principal_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    external_idp_id TEXT NOT NULL,  
    principal_type  TEXT NOT NULL CHECK (principal_type IN ('user', 'group', 'role', 'service')),  
    display_name    TEXT NOT NULL,  
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,  
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),  
    UNIQUE (tenant_id, external_idp_id)  
);

CREATE TABLE principal_memberships (  
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    member_principal_id UUID NOT NULL REFERENCES principals(principal_id) ON DELETE CASCADE,  
    group_principal_id  UUID NOT NULL REFERENCES principals(principal_id) ON DELETE CASCADE,  
    granted_at          TIMESTAMPTZ NOT NULL DEFAULT now(),  
    PRIMARY KEY (member_principal_id, group_principal_id),  
    CHECK (member_principal_id <> group_principal_id)  
);

CREATE TABLE resource_acls (  
    acl_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    principal_id    UUID NOT NULL REFERENCES principals(principal_id) ON DELETE CASCADE,  
    document_id     UUID REFERENCES documents(document_id) ON DELETE CASCADE,  
    section_id      UUID REFERENCES document_sections(section_id) ON DELETE CASCADE,  
    permission      TEXT NOT NULL CHECK (permission IN ('read', 'admin')),  
    effect          TEXT NOT NULL CHECK (effect IN ('allow', 'deny')),  
    expires_at      TIMESTAMPTZ,  
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),  
    -- Strict mutual exclusivity: an ACL binds to either a Document OR a specific Section  
    CHECK ((document_id IS NOT NULL)::int + (section_id IS NOT NULL)::int = 1)  
);

```
### **5. Agent Sessions, Trajectory Tracing & Verifiable Citations**

```sql
CREATE TABLE qa_sessions (  
    session_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    user_principal_id UUID NOT NULL REFERENCES principals(principal_id),  
    title             TEXT,  
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()  
);

CREATE TABLE qa_turns (  
    turn_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id              UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    session_id             UUID NOT NULL REFERENCES qa_sessions(session_id) ON DELETE CASCADE,  
    turn_index             INTEGER NOT NULL CHECK (turn_index >= 1),  
    user_query             TEXT NOT NULL,  
    routed_intent          TEXT NOT NULL
                           CHECK (routed_intent IN (
                               'single_hop', 'multi_hop', 'aggregation',
                               'global_thematic', 'clarify', 'out_of_domain'
                           )),
    final_answer           TEXT NOT NULL,  
    abstention_flag        BOOLEAN NOT NULL DEFAULT FALSE,  
    conflict_detected_flag BOOLEAN NOT NULL DEFAULT FALSE,  
    grounding_confidence   REAL CHECK (grounding_confidence >= 0.0 AND grounding_confidence <= 1.0),  
    model_version          TEXT NOT NULL,  
    prompt_version         TEXT NOT NULL,  
    total_hops             SMALLINT NOT NULL DEFAULT 0,  
    total_latency_ms       INTEGER NOT NULL CHECK (total_latency_ms >= 0),  
    prompt_tokens          INTEGER NOT NULL DEFAULT 0,  
    completion_tokens      INTEGER NOT NULL DEFAULT 0,  
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),  
    UNIQUE (session_id, turn_index)  
);

CREATE TABLE agent_trace_steps (  
    step_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    turn_id             UUID NOT NULL REFERENCES qa_turns(turn_id) ON DELETE CASCADE,  
    step_ordinal        SMALLINT NOT NULL CHECK (step_ordinal >= 1),  
    hop_number          SMALLINT NOT NULL DEFAULT 0,  
    step_type           TEXT NOT NULL  
                        CHECK (step_type IN (  
                            'route', 'decompose', 'tool_call', 'sufficiency_check',  
                            'retry', 'synthesize', 'fact_verify', 'symbolic_guard'  
                        )),  
    tool_name           TEXT,  
    tool_input_jsonb    JSONB,  
    retrieved_chunk_ids UUID[] NOT NULL DEFAULT '{}',  
    step_output_jsonb   JSONB NOT NULL DEFAULT '{}'::jsonb,  
    status              TEXT NOT NULL CHECK (status IN ('ok', 'retried', 'failed', 'abstained')),  
    latency_ms          INTEGER NOT NULL CHECK (latency_ms >= 0),  
    tokens_used         INTEGER NOT NULL DEFAULT 0,  
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),  
    UNIQUE (turn_id, step_ordinal)  
);

CREATE TABLE answer_claims (  
    claim_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id             UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    turn_id               UUID NOT NULL REFERENCES qa_turns(turn_id) ON DELETE CASCADE,  
    claim_index           SMALLINT NOT NULL CHECK (claim_index >= 1),  
    claim_text            TEXT NOT NULL,  
    verification_status   TEXT NOT NULL  
                          CHECK (verification_status IN ('supported', 'conflicting', 'unsupported_stripped')),  
    verifier_score        REAL CHECK (verifier_score >= 0.0 AND verifier_score <= 1.0),  
    symbolic_check_passed BOOLEAN NOT NULL DEFAULT TRUE,  
    UNIQUE (turn_id, claim_index)  
);

-- Strict FK lock: prevents citing any chunk_id or table_id that does not exist (ADR-0009)
CREATE TABLE claim_citations (
    citation_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    claim_id        UUID NOT NULL REFERENCES answer_claims(claim_id) ON DELETE CASCADE,
    evidence_id     UUID,
    chunk_id        UUID REFERENCES document_chunks(chunk_id) ON DELETE RESTRICT,
    table_id        UUID REFERENCES extracted_tables(table_id) ON DELETE RESTRICT,
    version_id      UUID NOT NULL REFERENCES document_versions(version_id) ON DELETE RESTRICT,
    citation_label  TEXT NOT NULL, -- e.g., '[E1]', '[E2]' rendered in UI
    quoted_span     TEXT NOT NULL,
    char_start      INTEGER,
    char_end        INTEGER,
    CHECK ((chunk_id IS NOT NULL)::int + (table_id IS NOT NULL)::int >= 1),
    CHECK (chunk_id IS NULL OR char_start IS NOT NULL)
);

```
### **6. Evaluation Harness & HITL Feedback Flywheel**

```sql
CREATE TABLE user_feedback (  
    feedback_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    turn_id           UUID NOT NULL REFERENCES qa_turns(turn_id) ON DELETE CASCADE,  
    claim_id          UUID REFERENCES answer_claims(claim_id) ON DELETE SET NULL,  
    user_principal_id UUID NOT NULL REFERENCES principals(principal_id),  
    feedback_type     TEXT NOT NULL  
                      CHECK (feedback_type IN (  
                          'accurate', 'inaccurate', 'unsupported_claim',  
                          'wrong_source', 'missed_conflict', 'unnecessary_refusal'  
                      )),  
    comment           TEXT,  
    triage_status     TEXT NOT NULL DEFAULT 'new'  
                      CHECK (triage_status IN ('new', 'reviewed', 'promoted_to_eval', 'dismissed')),  
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()  
);

CREATE TABLE golden_eval_cases (  
    eval_case_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id             UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    source_feedback_id    UUID REFERENCES user_feedback(feedback_id) ON DELETE SET NULL,  
    category              TEXT NOT NULL  
                          CHECK (category IN ('single_hop', 'multi_hop', 'aggregation', 'conflict', 'unanswerable')),  
    query_text            TEXT NOT NULL,  
    expected_chunk_ids    UUID[] NOT NULL DEFAULT '{}',
    expected_document_ids UUID[] NOT NULL DEFAULT '{}',
    expected_answer_rubric TEXT NOT NULL,
    required_facts_jsonb  JSONB NOT NULL DEFAULT '[]'::jsonb,
    forbidden_phrases_jsonb JSONB NOT NULL DEFAULT '[]'::jsonb,
    should_abstain        BOOLEAN NOT NULL DEFAULT FALSE,
    source                TEXT NOT NULL DEFAULT 'manual',
    is_active             BOOLEAN NOT NULL DEFAULT TRUE,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now()  
);

CREATE TABLE eval_runs (  
    run_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    tenant_id              UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,  
    git_commit_sha         TEXT NOT NULL,  
    pipeline_config_jsonb  JSONB NOT NULL, -- model IDs, prompt hash, chunking/reranker params  
    faithfulness_avg       REAL NOT NULL,
    citation_precision_avg REAL NOT NULL,
    factual_correctness_avg REAL NOT NULL,
    multi_hop_recall_avg   REAL NOT NULL,
    abstention_accuracy    REAL NOT NULL,
    p95_latency_ms         INTEGER NOT NULL,
    total_cost_usd         NUMERIC(12, 6) NOT NULL DEFAULT 0,
    gate_passed            BOOLEAN NOT NULL,
    executed_at            TIMESTAMPTZ NOT NULL DEFAULT now()  
);

CREATE TABLE eval_case_results (  
    result_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),  
    run_id             UUID NOT NULL REFERENCES eval_runs(run_id) ON DELETE CASCADE,  
    eval_case_id       UUID NOT NULL REFERENCES golden_eval_cases(eval_case_id) ON DELETE CASCADE,  
    turn_id            UUID REFERENCES qa_turns(turn_id) ON DELETE SET NULL,  
    faithfulness_score REAL NOT NULL,  
    citation_precision REAL NOT NULL,  
    recall_score       REAL NOT NULL,  
    abstained_correctly BOOLEAN NOT NULL,  
    judge_rationale    TEXT,  
    UNIQUE (run_id, eval_case_id)  
);

```
### **7. Cross-Store Consistency, Audit, Artifact & Operational Tables**

These tables are required by [SyRS.md](SyRS.md) §2.1, [TDD.md](TDD.md) §4.1 and
[API Documentation.md](API%20Documentation.md), but were missing from the v1.0 DDL.

```sql
-- Batch registration: the unit the client polls. One batch fans out to many documents.
CREATE TABLE batches (
    batch_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    created_by_principal_id UUID NOT NULL REFERENCES principals(principal_id),
    idempotency_key         TEXT NOT NULL,
    status                  TEXT NOT NULL DEFAULT 'queued'
                            CHECK (status IN ('queued','running','partial','succeeded','failed')),
    item_count              INTEGER NOT NULL DEFAULT 0 CHECK (item_count >= 0),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at            TIMESTAMPTZ,
    UNIQUE (tenant_id, idempotency_key)
);

CREATE TABLE batch_items (
    batch_id         UUID NOT NULL REFERENCES batches(batch_id) ON DELETE CASCADE,
    document_id      UUID NOT NULL REFERENCES documents(document_id) ON DELETE CASCADE,
    version_id       UUID REFERENCES document_versions(version_id) ON DELETE CASCADE,
    ingestion_status TEXT NOT NULL DEFAULT 'pending'
                     CHECK (ingestion_status IN (
                         'pending', 'quarantine_passed', 'quarantined',
                         'parsing', 'embedding', 'indexed', 'failed', 'superseded'
                     )),
    error_code       TEXT,
    error_detail     TEXT,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (batch_id, document_id)
);

-- Transactional outbox (ADR-0002). Written in the SAME transaction as the state change;
-- the relay drains it to Neo4j and Redis. This is what keeps the graph a rebuildable
-- projection instead of a second source of truth.
CREATE TABLE transactional_outbox (
    event_id     BIGSERIAL PRIMARY KEY,
    tenant_id    UUID NOT NULL,
    aggregate_id UUID NOT NULL,
    event_type   TEXT NOT NULL
                 CHECK (event_type IN ('DOC_INDEXED','DOC_SUPERSEDED','DOC_DELETED','ACL_CHANGED')),
    payload      JSONB NOT NULL DEFAULT '{}'::jsonb,
    trace_id     TEXT, -- originating W3C 32-hex trace_id for outbox_relay span links (ADR-0011)
    attempts     SMALLINT NOT NULL DEFAULT 0,
    last_error   TEXT,
    available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at TIMESTAMPTZ,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- A poison event is moved here with a reason; it is never silently skipped.
CREATE TABLE outbox_dead_letters (
    event_id  BIGINT PRIMARY KEY,
    tenant_id UUID NOT NULL,
    reason    TEXT NOT NULL,
    payload   JSONB NOT NULL,
    moved_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Immutable security audit trail (FR-08, invariant I-9, SECURITY.md; ADR-0011).
-- Authenticated, tenant-RLS events only (pre-auth 401 failures log to Application Logs + metrics).
-- Writes are fail-closed: same ACID transaction for mutations, committed before response release on reads.
CREATE TABLE security_audit_logs (
    audit_id              BIGSERIAL PRIMARY KEY,
    occurred_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    tenant_id             UUID NOT NULL,
    user_principal_id     UUID NOT NULL,
    trace_id              TEXT NOT NULL,
    action                TEXT NOT NULL,
    accessed_document_ids UUID[] NOT NULL DEFAULT '{}',
    executed_sql          TEXT[] NOT NULL DEFAULT '{}',
    blocked_flags         TEXT[] NOT NULL DEFAULT '{}',
    client_ip             INET
);

CREATE OR REPLACE FUNCTION reject_audit_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'security_audit_logs is append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_no_update BEFORE UPDATE OR DELETE ON security_audit_logs
    FOR EACH ROW EXECUTE FUNCTION reject_audit_mutation();

-- Layer 1 content-addressed artifact cache (tenant-scoped; never shared across tenants).
CREATE TABLE artifact_cache (
    tenant_id     UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    content_hash  CHAR(64) NOT NULL,
    model_version TEXT NOT NULL,
    artifact_type TEXT NOT NULL
                  CHECK (artifact_type IN ('DOCLING_BLOCK','VLM_CAPTION','EMBEDDING','ENTITIES')),
    payload_json  JSONB NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, content_hash, model_version, artifact_type)
);

-- Deterministic HMAC-SHA256 PII vault mapping (ADR-0008). Encrypted per tenant.
CREATE TABLE pii_vault_mappings (
    tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    token           TEXT NOT NULL,
    entity_type     TEXT NOT NULL,
    encrypted_value BYTEA NOT NULL,
    kms_key_id      TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, token)
);

-- The payload behind GET /v1/evidence/{evidence_id} (ADR-0009).
CREATE TABLE evidence_items (
    evidence_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    turn_id             UUID NOT NULL REFERENCES qa_turns(turn_id) ON DELETE CASCADE,
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    display_label       TEXT NOT NULL, -- turn-local label e.g. 'E1', 'E2'
    evidence_type       TEXT NOT NULL
                        CHECK (evidence_type IN ('pdf_passage','image_region','sql','graph_path')),
    document_id         UUID REFERENCES documents(document_id) ON DELETE CASCADE,
    version_id          UUID REFERENCES document_versions(version_id) ON DELETE CASCADE,
    chunk_id            UUID REFERENCES document_chunks(chunk_id) ON DELETE SET NULL,
    table_id            UUID REFERENCES extracted_tables(table_id) ON DELETE SET NULL,
    entity_relation_ids UUID[] NOT NULL DEFAULT '{}',
    page_number         INTEGER,
    bbox_jsonb          JSONB NOT NULL DEFAULT '[]'::jsonb,
    anchor_quote        TEXT,
    safe_sql            TEXT,
    rows_jsonb          JSONB,
    subgraph_jsonb      JSONB,
    UNIQUE (turn_id, display_label)
);

ALTER TABLE claim_citations
    ADD CONSTRAINT fk_claim_citations_evidence
    FOREIGN KEY (evidence_id) REFERENCES evidence_items(evidence_id)
    ON DELETE SET NULL;
```

**Provenance note.** `claim_citations` (section 5) references `chunk_id` + `version_id` directly, so
a claim stays FK-locked even after `evidence_items` is pruned. `evidence_items` is the *display*
payload; `claim_citations` is the *proof*.


### **8. Row-Level Security policies**

The v1.0 DDL described RLS as a guideline but shipped no policies, which made NFR-03 unenforceable
from this document. Every tenant-scoped table gets the same policy shape:

```sql
-- app.current_tenant_id is set from the verified SecurityContext at the start of each
-- transaction. It is NEVER derived from client input.
DO $$
DECLARE t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'tenant_settings','documents','document_versions','ingestion_jobs','batches','batch_items',
        'document_sections','document_chunks','extracted_tables',
        'entities','entity_mentions','entity_relations','entity_merge_candidates','document_links',
        'principals','principal_memberships','resource_acls','pii_vault_mappings',
        'qa_sessions','qa_turns','agent_trace_steps','answer_claims','claim_citations','evidence_items',
        'user_feedback','golden_eval_cases','eval_runs','artifact_cache','security_audit_logs'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I USING (tenant_id = current_setting(''app.current_tenant_id'')::uuid)',
            t);
    END LOOP;
END $$;
```

The application role **must not** be able to bypass these: no `BYPASSRLS`, no `SUPERUSER`, and it
must not own the tables. A test asserts this by attempting a cross-tenant read as the app role.

> **LangGraph checkpoint isolation:** `AsyncPostgresSaver` tables (`checkpoints`, `checkpoint_writes`, `checkpoint_blobs`) must include `tenant_id` with the same `tenant_isolation` RLS policy, store evidence IDs rather than raw C2 passage text where practical, and be purged on tenant or single-document GDPR erasure ([DATA-PRIVACY.md](DATA-PRIVACY.md) §4).

### **9. Status vocabulary**

One vocabulary per state machine. The API reports these names verbatim
([API Documentation.md](API%20Documentation.md) §5.4); application code must not invent new ones.

| Entity | Column | Values |
| :--- | :--- | :--- |
| `documents` | `status` | `draft` (presigned, not yet uploaded), `active`, `archived`, `deleted` |
| `document_versions` | `ingestion_status` | `pending`, `quarantine_passed`, `quarantined` (security rejected), `parsing`, `embedding`, `indexed`, `failed`, `superseded` |
| `ingestion_jobs` | `status` | `queued`, `running`, `succeeded`, `failed` |
| `batches` | `status` | `queued`, `running`, `partial`, `succeeded`, `failed` |
| `document_chunks` | `sync_status` | `pending`, `synced`, `stale`, `deleted` |

`documents.status` and `document_versions.ingestion_status` are different questions: the first is
the document's lifecycle, the second is the latest version's pipeline progress. The v1.0 baseline
conflated them into `QUARANTINED / INDEXING / ACTIVE / DELETING / DELETED / FAILED`, which is why
the API and the schema disagreed about what `GET /batches/{id}` should return.
## Indexing, Partitioning & Security Strategy

### High-Impact Indexes

```sql
-- 1. Active chunk retrieval & hybrid lexical search
CREATE INDEX idx_chunks_active_version ON document_chunks (tenant_id, version_id, chunk_index)
    WHERE is_active = TRUE;
CREATE INDEX idx_chunks_parent ON document_chunks (parent_chunk_id)
    WHERE parent_chunk_id IS NOT NULL;
CREATE INDEX idx_chunks_tsv_gin ON document_chunks USING GIN (search_tsv)
    WHERE is_active = TRUE;

-- 2. Hierarchical parent-child section expansion (ltree GIST)
CREATE INDEX idx_sections_path_gist ON document_sections USING GIST (section_path);
CREATE INDEX idx_sections_version_parent ON document_sections (version_id, parent_section_id);

-- 3. Multi-hop cross-document traversal & ER queue
CREATE INDEX idx_entity_mentions_entity ON entity_mentions (tenant_id, entity_id, version_id);
CREATE INDEX idx_entities_name_trgm ON entities USING GIN (canonical_name gin_trgm_ops);
CREATE INDEX idx_entity_relations_sub ON entity_relations (tenant_id, subject_entity_id, predicate);
CREATE INDEX idx_entity_relations_obj ON entity_relations (tenant_id, object_entity_id, predicate);
CREATE INDEX idx_entity_merge_pending ON entity_merge_candidates (tenant_id, status, created_at)
    WHERE status = 'pending';
CREATE INDEX idx_doc_links_source ON document_links (source_version_id, link_type);
CREATE INDEX idx_doc_links_target ON document_links (target_document_id, link_type);

-- 4. Fast pre-retrieval ACL resolution (covering indexes)
CREATE INDEX idx_acls_doc_lookup ON resource_acls (tenant_id, principal_id, document_id, effect)
    WHERE document_id IS NOT NULL;
CREATE INDEX idx_acls_sec_lookup ON resource_acls (tenant_id, principal_id, section_id, effect)
    WHERE section_id IS NOT NULL;

-- 5. Traceability, citation uniqueness & HITL triage
CREATE UNIQUE INDEX idx_claim_citations_chunk_unique ON claim_citations (claim_id, chunk_id, char_start)
    WHERE chunk_id IS NOT NULL;
CREATE UNIQUE INDEX idx_claim_citations_table_unique ON claim_citations (claim_id, table_id)
    WHERE table_id IS NOT NULL;
CREATE INDEX idx_trace_turn_step ON agent_trace_steps (turn_id, step_ordinal);
CREATE INDEX idx_trace_retrieved_chunks_gin ON agent_trace_steps USING GIN (retrieved_chunk_ids);
CREATE INDEX idx_feedback_triage ON user_feedback (tenant_id, triage_status, created_at DESC);

-- 6. Outbox drain & audit forensics
CREATE INDEX idx_outbox_pending ON transactional_outbox (available_at)
    WHERE processed_at IS NULL;
CREATE INDEX idx_audit_tenant_time ON security_audit_logs (tenant_id, occurred_at DESC);
```

### **Operational Hardening Guidelines**

* **Explicit-Deny ACL Resolution:** Every retrieval tool resolves the user's effective principal_id set (direct user ID + recursive principal_memberships groups) and filters allowed document_id / section_id pairs where at least one active allow exists and **zero** active deny rules match. Pass the allowed IDs as a metadata filter into the Vector Store *before* similarity search runs.  
* **Row-Level Security (RLS):** Enable PostgreSQL RLS (ENABLE ROW LEVEL SECURITY) on all tenant-scoped tables keyed to current_setting('app.current_tenant_id')::uuid so a buggy SQL tool parameter cannot cross tenant boundaries.  
* **Time-Based Partitioning:** Partition qa_turns and agent_trace_steps monthly by created_at once trace volume exceeds roughly 10 million rows, keeping recent traces hot in RAM while archiving older partitions to object storage.  
* **Soft-Delete Grace Window & GDPR Tombstoning:** Never hard-delete a `document_version` referenced by `claim_citations` (`ON DELETE RESTRICT` enforces this). Standard `DELETE` ([ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)) sets `documents.status = 'deleted'`, `deleted_at = now()`, `document_chunks.is_active = FALSE`, and `sync_status = 'stale'` so the outbox removes Neo4j nodes immediately while retaining S3 objects and `artifact_cache` for a 30-day anti-DDoS grace window (allowing re-activation on identical `content_sha256` re-upload under re-verified caller ACLs). On grace expiry or formal single-document GDPR erasure, purge S3/Neo4j/`pii_vault_mappings` and tombstone `document_chunks.content_text = '[ERASED]'`, `bbox_jsonb = '[]'`, and `claim_citations.quoted_span = '[ERASED]'`.
