> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Doc ID:** AG-DB-007 (7 of 8) · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-28 · **Index:** [docs/README.md](README.md)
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
| **1. Document Registry & Versioning** | tenants, tenant_settings, tenant_glossaries, documents, document_versions, ingestion_jobs | Multi-tenant isolation, per-tenant profiles & glossaries, SHA-256 deduplication, version lineage, delta-sync tracking | 1.2.4, 2.1.3, 2.3.1 |
| **2. Structural Chunks & Tables** | document_sections, document_chunks, extracted_tables | Parent-child hierarchy, bounding-box coordinates for UI highlighting, structured tables | 2.1.2, 2.2.1, 2.3.1 |
| **3. Cross-Document Graph** | entities, entity_mentions, entity_relations, entity_merge_candidates, document_links | Canonical entities, bi-temporal triples, HITL ER queue, explicit citation/amendment/conflict edges | 2.2.2, 2.3.3 |
| **4. Identity, Access Control & Privacy** | principals, principal_memberships, local_credentials, auth_sessions, user_invitations, password_reset_tokens, tenant_auth_providers, resource_acls, pii_vault_mappings, pii_vault_token_refs | Hybrid local/OIDC auth, rotating sessions, invite-only registration, canonical Tenant Roles, Groups, Allow/Deny security filtering, ref-counted per-tenant HMAC PII vault | 1.2.4, 2.2.3, 2.2.5, 4.2.2, 6.1.4 |
| **5. Agent Execution & Citations** | qa_sessions, qa_turns, agent_trace_steps, answer_claims, claim_citations, evidence_items | Stateful multi-hop logs, retry audits, claim-level verification, FK-locked citations, evidence display payloads | 3.2.3, 4.1.2, 5.2.1 |
| **6. Evals & HITL Flywheel** | user_feedback, golden_eval_cases, eval_runs, eval_case_results | User hallucination reports, golden test benchmarks, CI/CD regression gates | 5.1.1–5.1.3, 6.2.2 |
| **7. Consistency, Audit & Cache** | batches, batch_items, dsar_jobs, transactional_outbox, outbox_dead_letters, security_audit_logs, artifact_cache, artifact_cache_refs | Batch polling, async DSAR export/erasure jobs, transactional cross-store outbox + DLQ, append-only WORM audit trail, ref-counted Layer-1 parse cache | 1.2.4, 2.1.3, 2.3.4, 4.2.2, 5.2.2, 6.1.5 |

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
    slug            TEXT NOT NULL UNIQUE
                    CHECK (slug ~ '^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$'),
    name            TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'suspended', 'erasing')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE tenant_settings (
    tenant_id               UUID PRIMARY KEY REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    kms_key_id              TEXT NOT NULL,
    pii_hmac_key_ciphertext BYTEA, -- KMS-wrapped 32-byte per-tenant HMAC key for PII_<TYPE>_<hash8> (ADR-0008, ADR-0013)
    locale                  TEXT NOT NULL DEFAULT 'en-US',
    corpus_epoch            BIGINT NOT NULL DEFAULT 1 CHECK (corpus_epoch >= 1), -- monotonic seed for REDIS_URL cold-start recovery
    auth_mode               TEXT NOT NULL DEFAULT 'local_only'
                            CHECK (auth_mode IN ('local_only', 'hybrid', 'oidc_only')),
    hipaa_profile           BOOLEAN NOT NULL DEFAULT FALSE,
    pii_vault_enabled       BOOLEAN NOT NULL DEFAULT FALSE,
    leiden_enabled          BOOLEAN NOT NULL DEFAULT FALSE,
    retention_days          INTEGER NOT NULL DEFAULT 2555 CHECK (retention_days > 0),
    tpm_limit               INTEGER NOT NULL DEFAULT 100000 CHECK (tpm_limit > 0),
    rpm_limit               INTEGER NOT NULL DEFAULT 600 CHECK (rpm_limit > 0),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (pii_vault_enabled = FALSE OR pii_hmac_key_ciphertext IS NOT NULL)
);

CREATE TABLE tenant_glossaries (
    glossary_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    terms_jsonb     JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, name),
    UNIQUE (tenant_id, glossary_id)
);

CREATE TABLE documents (
    document_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    created_by_principal_id UUID NOT NULL, -- composite FK to principals added in §4
    owner_principal_id      UUID NOT NULL, -- transferable Document Owner; composite FK added in §4
    accessibility           TEXT NOT NULL DEFAULT 'private'
                            CHECK (accessibility IN ('private', 'restricted', 'tenant')),
    external_source_uri     TEXT NOT NULL,
    source_system           TEXT NOT NULL, -- 'sharepoint', 's3', 'confluence', 'upload'
    filename                TEXT NOT NULL,
    content_type            TEXT NOT NULL,
    size_bytes              BIGINT NOT NULL CHECK (size_bytes >= 0),
    title                   TEXT NOT NULL,
    doc_type                TEXT NOT NULL
                            CHECK (doc_type IN ('pdf', 'docx', 'xlsx', 'pptx', 'csv', 'png', 'jpeg')),
    current_version_id      UUID,          -- composite FK added below (deferrable)
    status                  TEXT NOT NULL DEFAULT 'draft'
                            CHECK (status IN ('draft', 'active', 'archived', 'deleted')),
    metadata_jsonb          JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at              TIMESTAMPTZ,
    CHECK ((status = 'deleted') = (deleted_at IS NOT NULL)),
    UNIQUE (tenant_id, document_id)
    -- Partial uniqueness on (tenant_id, external_source_uri) for connector uploads in indexes below
);

CREATE TABLE document_versions (
    version_id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id                UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    document_id              UUID NOT NULL,
    version_number           INTEGER NOT NULL CHECK (version_number > 0),
    version_label            TEXT,       -- e.g., 'v2.1-final', '2026-Q1'
    filename                 TEXT NOT NULL,
    content_type             TEXT NOT NULL,
    size_bytes               BIGINT NOT NULL CHECK (size_bytes >= 0),
    content_sha256           CHAR(64),   -- NULL while 'pending' after presign; populated at quarantine
    storage_uri              TEXT NOT NULL,
    author                   TEXT,
    effective_date           DATE,       -- critical for resolving temporal conflicts
    page_count               INTEGER CHECK (page_count >= 0),
    ingestion_status         TEXT NOT NULL DEFAULT 'pending'
                             CHECK (ingestion_status IN (
                                 'pending', 'quarantine_passed', 'quarantined',
                                 'parsing', 'embedding', 'pending_acl_review',
                                 'indexed', 'failed', 'superseded'
                             )),
    reindex_of_version_id    UUID,       -- non-NULL when created by POST /v1/documents/{id}/reindex (write-then-retract)
    superseded_by_version_id UUID,
    ingested_at              TIMESTAMPTZ,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (superseded_by_version_id IS DISTINCT FROM version_id),
    CHECK (reindex_of_version_id IS DISTINCT FROM version_id),
    UNIQUE (tenant_id, version_id),
    UNIQUE (document_id, version_number),
    FOREIGN KEY (tenant_id, document_id) REFERENCES documents(tenant_id, document_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, reindex_of_version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE SET NULL (reindex_of_version_id),
    FOREIGN KEY (tenant_id, superseded_by_version_id) REFERENCES document_versions(tenant_id, version_id)
    -- Partial uniqueness on (document_id, content_sha256) for non-reindex active versions in indexes below
);

ALTER TABLE documents
    ADD CONSTRAINT fk_documents_current_version
    FOREIGN KEY (tenant_id, current_version_id) REFERENCES document_versions(tenant_id, version_id)
    DEFERRABLE INITIALLY DEFERRED;

CREATE TABLE ingestion_jobs (
    job_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    version_id      UUID NOT NULL,
    stage           TEXT NOT NULL
                    CHECK (stage IN ('quarantine', 'parse', 'chunk', 'extract_entities', 'embed_sync', 'complete')),
    status          TEXT NOT NULL
                    CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    parser_version  TEXT NOT NULL,
    metrics_jsonb   JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_payload   JSONB,
    started_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE CASCADE
);

```
### **2. Structural Chunks, Layout & Extracted Tables**

```sql
CREATE TABLE document_sections (
    section_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    version_id        UUID NOT NULL,
    parent_section_id UUID,
    section_path      LTREE NOT NULL,   -- e.g., 'sec_1.sec_2.sec_4' for instant subtree queries
    heading_title     TEXT NOT NULL,
    hierarchy_level   SMALLINT NOT NULL CHECK (hierarchy_level >= 1),
    ordinal           INTEGER NOT NULL,
    page_start        INTEGER CHECK (page_start IS NULL OR page_start >= 1),
    page_end          INTEGER CHECK (page_end IS NULL OR page_start IS NULL OR page_end >= page_start),
    full_text         TEXT NOT NULL,
    token_count       INTEGER NOT NULL CHECK (token_count >= 0),
    UNIQUE (tenant_id, section_id),
    UNIQUE (version_id, section_path),
    FOREIGN KEY (tenant_id, version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, parent_section_id) REFERENCES document_sections(tenant_id, section_id) ON DELETE CASCADE
);

CREATE TABLE document_chunks (
    chunk_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    version_id        UUID NOT NULL,
    section_id        UUID NOT NULL,
    parent_chunk_id   UUID,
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
    -- Built-in lexical search column complementing dense vector retrieval (indexes PII_<TYPE>_<hash8> verbatim; empties automatically on erasure)
    search_tsv        TSVECTOR GENERATED ALWAYS AS (
                          CASE WHEN is_active THEN to_tsvector('english', content_text) ELSE ''::tsvector END
                      ) STORED,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (chunk_tier = 'child' OR parent_chunk_id IS NULL),
    UNIQUE (tenant_id, chunk_id),
    UNIQUE (version_id, chunk_index),
    FOREIGN KEY (tenant_id, version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, section_id) REFERENCES document_sections(tenant_id, section_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, parent_chunk_id) REFERENCES document_chunks(tenant_id, chunk_id) ON DELETE CASCADE
);

CREATE TABLE extracted_tables (
    table_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    version_id        UUID NOT NULL,
    section_id        UUID,
    page_number       INTEGER,
    table_caption     TEXT,
    headers_jsonb     JSONB NOT NULL,   -- ["Metric", "FY2025", "FY2026"]
    rows_jsonb        JSONB NOT NULL,   -- [{"Metric": "Revenue", "FY2025": 12.4, ...}]
    row_count         INTEGER NOT NULL CHECK (row_count >= 0),
    summary_chunk_id  UUID,
    -- Canonical rows above are the audit copy; this is the export DuckDB reads.
    parquet_key       TEXT NOT NULL,
    bbox_jsonb        JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, table_id),
    FOREIGN KEY (tenant_id, version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, section_id) REFERENCES document_sections(tenant_id, section_id) ON DELETE SET NULL (section_id),
    FOREIGN KEY (tenant_id, summary_chunk_id) REFERENCES document_chunks(tenant_id, chunk_id) ON DELETE SET NULL (summary_chunk_id)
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
    UNIQUE (tenant_id, entity_id),
    UNIQUE (tenant_id, entity_type, canonical_name)
);

CREATE TABLE entity_mentions (
    mention_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    entity_id         UUID NOT NULL,
    version_id        UUID NOT NULL,
    chunk_id          UUID NOT NULL,
    surface_form      TEXT NOT NULL,
    char_start        INTEGER CHECK (char_start IS NULL OR char_start >= 0),
    char_end          INTEGER CHECK (char_end IS NULL OR char_start IS NULL OR char_end >= char_start),
    confidence_score  REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    FOREIGN KEY (tenant_id, entity_id) REFERENCES entities(tenant_id, entity_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, chunk_id) REFERENCES document_chunks(tenant_id, chunk_id) ON DELETE CASCADE
);

-- Canonical bi-temporal triples projected per-document to Neo4j :RELATES_TO (ADR-0001, ADR-0013)
CREATE TABLE entity_relations (
    relation_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id          UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    subject_entity_id  UUID NOT NULL,
    predicate          TEXT NOT NULL,
    object_entity_id   UUID NOT NULL,
    source_version_ids UUID[] NOT NULL DEFAULT '{}',
    source_chunk_ids   UUID[] NOT NULL DEFAULT '{}',
    valid_from         TIMESTAMPTZ,
    valid_to           TIMESTAMPTZ,
    recorded_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    confidence_score   REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to >= valid_from),
    UNIQUE NULLS NOT DISTINCT (tenant_id, subject_entity_id, predicate, object_entity_id, valid_from),
    FOREIGN KEY (tenant_id, subject_entity_id) REFERENCES entities(tenant_id, entity_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, object_entity_id) REFERENCES entities(tenant_id, entity_id) ON DELETE CASCADE
);

-- HITL entity-resolution queue for borderline similarity matches (0.80 - 0.90)
CREATE TABLE entity_merge_candidates (
    candidate_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id                UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    source_entity_id         UUID NOT NULL,
    target_entity_id         UUID NOT NULL,
    similarity_score         REAL NOT NULL CHECK (similarity_score >= 0.0 AND similarity_score <= 1.0),
    status                   TEXT NOT NULL DEFAULT 'pending'
                             CHECK (status IN ('pending', 'approved', 'rejected')),
    reviewed_by_principal_id UUID, -- composite FK to principals added in §4
    reviewed_at              TIMESTAMPTZ,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (source_entity_id < target_entity_id),
    UNIQUE (tenant_id, source_entity_id, target_entity_id),
    FOREIGN KEY (tenant_id, source_entity_id) REFERENCES entities(tenant_id, entity_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, target_entity_id) REFERENCES entities(tenant_id, entity_id) ON DELETE CASCADE
);

CREATE TABLE document_links (
    link_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    source_version_id   UUID NOT NULL,
    source_chunk_id     UUID,
    target_document_id  UUID NOT NULL,
    target_version_id   UUID,
    link_type           TEXT NOT NULL
                        CHECK (link_type IN ('cites', 'amends', 'supersedes', 'contradicts', 'implements', 'related')),
    evidence_snippet    TEXT,
    confidence_score    REAL NOT NULL CHECK (confidence_score >= 0.0 AND confidence_score <= 1.0),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE NULLS NOT DISTINCT (source_version_id, source_chunk_id, target_document_id, link_type),
    FOREIGN KEY (tenant_id, source_version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, source_chunk_id) REFERENCES document_chunks(tenant_id, chunk_id) ON DELETE SET NULL (source_chunk_id),
    FOREIGN KEY (tenant_id, target_document_id) REFERENCES documents(tenant_id, document_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, target_version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE SET NULL (target_version_id)
);

```
### **4. Identity, Authentication & Granular RBAC / ACL**

```sql
CREATE TABLE principals (
    principal_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id              UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    external_idp_id        TEXT, -- nullable for local-only accounts; partial UNIQUE index below
    principal_type         TEXT NOT NULL CHECK (principal_type IN ('user', 'group', 'role', 'service')),
    email                  TEXT CHECK (email IS NULL OR email = lower(email)), -- normalized lowercase for 'user'; NULL when erased; C3 Restricted
    tenant_role            TEXT CHECK (tenant_role IN ('tenant_admin', 'analyst', 'viewer')),
    display_name           TEXT NOT NULL,
    is_active              BOOLEAN NOT NULL DEFAULT TRUE,
    is_break_glass         BOOLEAN NOT NULL DEFAULT FALSE,
    break_glass_expires_at TIMESTAMPTZ,
    created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, principal_id),
    CHECK ((principal_type = 'user' AND tenant_role IS NOT NULL)
           OR (principal_type <> 'user' AND tenant_role IS NULL)),
    CHECK (is_break_glass = FALSE OR (tenant_role = 'tenant_admin' AND break_glass_expires_at IS NOT NULL))
);

ALTER TABLE documents
    ADD CONSTRAINT fk_documents_created_by
    FOREIGN KEY (tenant_id, created_by_principal_id) REFERENCES principals(tenant_id, principal_id),
    ADD CONSTRAINT fk_documents_owner
    FOREIGN KEY (tenant_id, owner_principal_id) REFERENCES principals(tenant_id, principal_id);

ALTER TABLE entity_merge_candidates
    ADD CONSTRAINT fk_entity_merge_reviewed_by
    FOREIGN KEY (tenant_id, reviewed_by_principal_id) REFERENCES principals(tenant_id, principal_id);

CREATE TABLE principal_memberships (
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    member_principal_id UUID NOT NULL,
    group_principal_id  UUID NOT NULL,
    granted_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, member_principal_id, group_principal_id),
    CHECK (member_principal_id <> group_principal_id),
    FOREIGN KEY (tenant_id, member_principal_id) REFERENCES principals(tenant_id, principal_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, group_principal_id) REFERENCES principals(tenant_id, principal_id) ON DELETE CASCADE
);

-- First-party local password credentials (C3 Restricted; Argon2id hash only; ADR-0012)
CREATE TABLE local_credentials (
    principal_id         UUID PRIMARY KEY,
    tenant_id            UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    password_hash        TEXT NOT NULL,
    password_updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    failed_attempts      SMALLINT NOT NULL DEFAULT 0 CHECK (failed_attempts >= 0),
    locked_until         TIMESTAMPTZ,
    must_rotate_password BOOLEAN NOT NULL DEFAULT FALSE,
    FOREIGN KEY (tenant_id, principal_id) REFERENCES principals(tenant_id, principal_id) ON DELETE CASCADE
);

-- Rotating refresh token sessions with family-wide reuse detection (ADR-0012, ADR-0013)
-- Break-glass sessions are non-renewable (expires_at = absolute_expires_at, max 1 h, no refresh token).
CREATE TABLE auth_sessions (
    session_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    principal_id        UUID NOT NULL,
    family_id           UUID NOT NULL,
    refresh_token_hash  CHAR(64) UNIQUE, -- SHA-256 of ag_rt_* token; NULL for non-renewable break_glass sessions
    auth_method         TEXT NOT NULL CHECK (auth_method IN ('local', 'oidc', 'break_glass')),
    client_mode         TEXT NOT NULL DEFAULT 'cookie' CHECK (client_mode IN ('cookie', 'token')),
    user_agent          TEXT,
    created_ip          INET,
    expires_at          TIMESTAMPTZ NOT NULL,
    absolute_expires_at TIMESTAMPTZ NOT NULL,
    rotated_at          TIMESTAMPTZ,
    revoked_at          TIMESTAMPTZ,
    revoke_reason       TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (expires_at <= absolute_expires_at),
    CHECK ((auth_method = 'break_glass' AND refresh_token_hash IS NULL)
           OR (auth_method <> 'break_glass' AND refresh_token_hash IS NOT NULL)),
    FOREIGN KEY (tenant_id, principal_id) REFERENCES principals(tenant_id, principal_id) ON DELETE CASCADE
);

-- Single-use tenant-scoped invitations and operator-bootstrapped admin tokens (ADR-0012)
CREATE TABLE user_invitations (
    invitation_id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    email                   TEXT CHECK (email IS NULL OR email = lower(email)), -- NULL when scrubbed on user GDPR erasure
    invited_role            TEXT NOT NULL CHECK (invited_role IN ('tenant_admin', 'analyst', 'viewer')),
    initial_group_ids       UUID[] NOT NULL DEFAULT '{}',
    token_hash              CHAR(64) NOT NULL UNIQUE, -- SHA-256 of routing-prefixed ag_inv_* token
    invited_by_principal_id UUID,
    is_bootstrap            BOOLEAN NOT NULL DEFAULT FALSE,
    expires_at              TIMESTAMPTZ NOT NULL,
    accepted_at             TIMESTAMPTZ,
    revoked_at              TIMESTAMPTZ,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (NOT (accepted_at IS NOT NULL AND revoked_at IS NOT NULL)),
    FOREIGN KEY (tenant_id, invited_by_principal_id) REFERENCES principals(tenant_id, principal_id) ON DELETE SET NULL (invited_by_principal_id)
);

-- Single-use password reset tokens (1 h TTL; revokes all sessions on consumption; ADR-0012)
CREATE TABLE password_reset_tokens (
    reset_token_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id                 UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    principal_id              UUID NOT NULL,
    token_hash                CHAR(64) NOT NULL UNIQUE, -- SHA-256 of routing-prefixed ag_rst_* token
    initiated_by_principal_id UUID,
    expires_at                TIMESTAMPTZ NOT NULL,
    consumed_at               TIMESTAMPTZ,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, principal_id) REFERENCES principals(tenant_id, principal_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, initiated_by_principal_id) REFERENCES principals(tenant_id, principal_id) ON DELETE SET NULL (initiated_by_principal_id)
);

-- Optional per-tenant external OIDC SSO provider configuration (ADR-0012)
CREATE TABLE tenant_auth_providers (
    provider_id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id                     UUID NOT NULL UNIQUE REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    issuer                        TEXT NOT NULL,
    audience                      TEXT NOT NULL,
    jwks_url                      TEXT NOT NULL,
    client_id                     TEXT NOT NULL,
    client_secret_kms_ciphertext  BYTEA, -- encrypted with tenant KMS key (C3 Restricted)
    role_claim_path               TEXT NOT NULL DEFAULT 'roles',
    group_claim_path              TEXT NOT NULL DEFAULT 'groups',
    role_mapping_jsonb            JSONB NOT NULL DEFAULT '{}'::jsonb,
    jit_provisioning_enabled      BOOLEAN NOT NULL DEFAULT TRUE,
    is_enabled                    BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at                    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE resource_acls (
    acl_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    principal_id        UUID NOT NULL,
    document_id         UUID,
    section_id          UUID,
    permission          TEXT NOT NULL CHECK (permission IN ('read', 'write', 'admin')),
    effect              TEXT NOT NULL CHECK (effect IN ('allow', 'deny')),
    expires_at          TIMESTAMPTZ,
    expiry_processed_at TIMESTAMPTZ, -- stamped by acl_expiry sweeper after emitting ACL_CHANGED (idempotent sweep)
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- Strict mutual exclusivity: an ACL binds to either a Document OR a specific Section
    CHECK ((document_id IS NOT NULL)::int + (section_id IS NOT NULL)::int = 1),
    -- Section-level ACLs are read-deny overrides only (ADR-0012)
    CHECK (section_id IS NULL OR (permission = 'read' AND effect = 'deny')),
    FOREIGN KEY (tenant_id, principal_id) REFERENCES principals(tenant_id, principal_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, document_id) REFERENCES documents(tenant_id, document_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, section_id) REFERENCES document_sections(tenant_id, section_id) ON DELETE CASCADE
    -- Partial unique upsert keys on (tenant_id, principal_id, document_id|section_id, permission) in indexes below
);

```
### **5. Agent Sessions, Trajectory Tracing & Verifiable Citations**

```sql
CREATE TABLE qa_sessions (
    session_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    user_principal_id UUID NOT NULL,
    title             TEXT,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, session_id),
    FOREIGN KEY (tenant_id, user_principal_id) REFERENCES principals(tenant_id, principal_id)
);

CREATE TABLE qa_turns (
    turn_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id              UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    session_id             UUID NOT NULL,
    turn_index             INTEGER NOT NULL CHECK (turn_index >= 1),
    user_query             TEXT NOT NULL,
    routed_intent          TEXT NOT NULL
                           CHECK (routed_intent IN (
                               'single_hop', 'multi_hop', 'aggregation',
                               'global_thematic', 'clarify', 'out_of_domain'
                           )),
    degradation_tier       TEXT NOT NULL DEFAULT 'none'
                           CHECK (degradation_tier IN ('none', 'vector_bm25', 'bm25')),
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
    UNIQUE (tenant_id, turn_id),
    UNIQUE (session_id, turn_index),
    FOREIGN KEY (tenant_id, session_id) REFERENCES qa_sessions(tenant_id, session_id) ON DELETE CASCADE
);

CREATE TABLE agent_trace_steps (
    step_id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    turn_id             UUID NOT NULL,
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
    UNIQUE (turn_id, step_ordinal),
    FOREIGN KEY (tenant_id, turn_id) REFERENCES qa_turns(tenant_id, turn_id) ON DELETE CASCADE
);

CREATE TABLE answer_claims (
    claim_id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id             UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    turn_id               UUID NOT NULL,
    claim_index           SMALLINT NOT NULL CHECK (claim_index >= 1),
    claim_text            TEXT NOT NULL,
    verification_status   TEXT NOT NULL
                          CHECK (verification_status IN ('supported', 'conflicting', 'unsupported_stripped')),
    verifier_score        REAL CHECK (verifier_score >= 0.0 AND verifier_score <= 1.0),
    symbolic_check_passed BOOLEAN NOT NULL DEFAULT TRUE,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, claim_id),
    UNIQUE (turn_id, claim_index),
    FOREIGN KEY (tenant_id, turn_id) REFERENCES qa_turns(tenant_id, turn_id) ON DELETE CASCADE
);

-- Strict FK lock: prevents citing any chunk_id or table_id that does not exist (ADR-0009)
CREATE TABLE claim_citations (
    citation_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    claim_id        UUID NOT NULL,
    evidence_id     UUID,
    chunk_id        UUID,
    table_id        UUID,
    version_id      UUID NOT NULL,
    citation_label  TEXT NOT NULL, -- turn-local label e.g. 'E1', 'E2' (matches evidence_items.display_label)
    quoted_span     TEXT NOT NULL,
    char_start      INTEGER CHECK (char_start IS NULL OR char_start >= 0),
    char_end        INTEGER CHECK (char_end IS NULL OR char_start IS NULL OR char_end >= char_start),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((chunk_id IS NOT NULL)::int + (table_id IS NOT NULL)::int >= 1),
    CHECK (chunk_id IS NULL OR char_start IS NOT NULL),
    FOREIGN KEY (tenant_id, claim_id) REFERENCES answer_claims(tenant_id, claim_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, chunk_id) REFERENCES document_chunks(tenant_id, chunk_id) ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id, table_id) REFERENCES extracted_tables(tenant_id, table_id) ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id, version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE RESTRICT
);

```
### **6. Evaluation Harness & HITL Feedback Flywheel**

```sql
CREATE TABLE user_feedback (
    feedback_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id         UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    turn_id           UUID NOT NULL,
    claim_id          UUID,
    user_principal_id UUID NOT NULL,
    feedback_type     TEXT NOT NULL
                      CHECK (feedback_type IN (
                          'accurate', 'inaccurate', 'unsupported_claim',
                          'wrong_source', 'missed_conflict', 'unnecessary_refusal'
                      )),
    comment           TEXT,
    triage_status     TEXT NOT NULL DEFAULT 'new'
                      CHECK (triage_status IN ('new', 'reviewed', 'promoted_to_eval', 'dismissed')),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, feedback_id),
    FOREIGN KEY (tenant_id, turn_id) REFERENCES qa_turns(tenant_id, turn_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, claim_id) REFERENCES answer_claims(tenant_id, claim_id) ON DELETE SET NULL (claim_id),
    FOREIGN KEY (tenant_id, user_principal_id) REFERENCES principals(tenant_id, principal_id)
);

CREATE TABLE golden_eval_cases (
    eval_case_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    source_feedback_id      UUID,
    category                TEXT NOT NULL
                            CHECK (category IN ('single_hop', 'multi_hop', 'aggregation', 'conflict', 'unanswerable', 'global_thematic', 'clarify')),
    query_text              TEXT NOT NULL,
    expected_chunk_ids      UUID[] NOT NULL DEFAULT '{}',
    expected_table_ids      UUID[] NOT NULL DEFAULT '{}',
    expected_document_ids   UUID[] NOT NULL DEFAULT '{}',
    expected_answer_rubric  TEXT NOT NULL,
    required_facts_jsonb    JSONB NOT NULL DEFAULT '[]'::jsonb,
    expected_missing_facts  JSONB NOT NULL DEFAULT '[]'::jsonb,
    expected_conflict       BOOLEAN NOT NULL DEFAULT FALSE,
    forbidden_phrases_jsonb JSONB NOT NULL DEFAULT '[]'::jsonb,
    should_abstain          BOOLEAN NOT NULL DEFAULT FALSE,
    source                  TEXT NOT NULL DEFAULT 'manual',
    is_active               BOOLEAN NOT NULL DEFAULT TRUE,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, eval_case_id),
    FOREIGN KEY (tenant_id, source_feedback_id) REFERENCES user_feedback(tenant_id, feedback_id) ON DELETE SET NULL (source_feedback_id)
);

CREATE TABLE eval_runs (
    run_id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    git_commit_sha          TEXT NOT NULL,
    pipeline_config_jsonb   JSONB NOT NULL, -- model IDs, prompt hash, chunking/reranker params
    faithfulness_avg        REAL NOT NULL,
    citation_precision_avg  REAL NOT NULL,
    factual_correctness_avg REAL NOT NULL,
    multi_hop_recall_avg    REAL NOT NULL,
    abstention_accuracy     REAL NOT NULL,
    p95_latency_ms          INTEGER NOT NULL,
    total_cost_usd          NUMERIC(12, 6) NOT NULL DEFAULT 0,
    gate_passed             BOOLEAN NOT NULL,
    executed_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, run_id)
);

CREATE TABLE eval_case_results (
    result_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id                 UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    run_id                    UUID NOT NULL,
    eval_case_id              UUID NOT NULL,
    turn_id                   UUID,
    faithfulness_score        REAL NOT NULL,
    citation_precision        REAL NOT NULL,
    factual_correctness_score REAL NOT NULL,
    recall_score              REAL NOT NULL,
    required_facts_passed     BOOLEAN NOT NULL,
    abstained_correctly       BOOLEAN NOT NULL,
    judge_rationale           TEXT,
    UNIQUE (run_id, eval_case_id),
    FOREIGN KEY (tenant_id, run_id) REFERENCES eval_runs(tenant_id, run_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, eval_case_id) REFERENCES golden_eval_cases(tenant_id, eval_case_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, turn_id) REFERENCES qa_turns(tenant_id, turn_id) ON DELETE SET NULL (turn_id)
);

```
### **7. Cross-Store Consistency, Audit, Artifact & Operational Tables**

These tables are required by [SyRS.md](SyRS.md) §2.1, [TDD.md](TDD.md) §4.1 and
[API Documentation.md](API%20Documentation.md), but were missing from the v1.0 DDL.

```sql
-- Batch registration: the unit the client polls. One batch fans out to many documents.
-- Idempotency keys expire after 24 h (enforced by expires_at + cleanup; see API Documentation.md).
CREATE TABLE batches (
    batch_id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    created_by_principal_id UUID NOT NULL,
    glossary_id             UUID,
    idempotency_key         TEXT NOT NULL,
    request_sha256          CHAR(64) NOT NULL,
    idempotency_expires_at  TIMESTAMPTZ NOT NULL DEFAULT (now() + INTERVAL '24 hours'),
    status                  TEXT NOT NULL DEFAULT 'queued'
                            CHECK (status IN ('queued','running','partial','succeeded','failed')),
    item_count              INTEGER NOT NULL DEFAULT 0 CHECK (item_count >= 0),
    accepted_count          INTEGER NOT NULL DEFAULT 0 CHECK (accepted_count >= 0),
    rejected_count          INTEGER NOT NULL DEFAULT 0 CHECK (rejected_count >= 0),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at            TIMESTAMPTZ,
    UNIQUE (tenant_id, batch_id),
    FOREIGN KEY (tenant_id, created_by_principal_id) REFERENCES principals(tenant_id, principal_id),
    FOREIGN KEY (tenant_id, glossary_id) REFERENCES tenant_glossaries(tenant_id, glossary_id) ON DELETE SET NULL (glossary_id)
);

CREATE TABLE batch_items (
    tenant_id        UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    batch_id         UUID NOT NULL,
    document_id      UUID NOT NULL,
    version_id       UUID,
    ingestion_status TEXT NOT NULL DEFAULT 'pending'
                     CHECK (ingestion_status IN (
                         'pending', 'quarantine_passed', 'quarantined',
                         'parsing', 'embedding', 'pending_acl_review',
                         'indexed', 'failed', 'superseded'
                     )),
    error_code       TEXT,
    error_detail     TEXT,
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (batch_id, document_id),
    FOREIGN KEY (tenant_id, batch_id) REFERENCES batches(tenant_id, batch_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, document_id) REFERENCES documents(tenant_id, document_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE CASCADE
);

-- Async GDPR DSAR export & erasure job state (scope 'document' | 'user'; tenant offboarding is aegis-admin CLI only)
CREATE TABLE dsar_jobs (
    dsar_job_id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id                 UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    job_type                  TEXT NOT NULL CHECK (job_type IN ('export', 'erase')),
    scope                     TEXT NOT NULL CHECK (scope IN ('document', 'user')),
    target_id                 UUID NOT NULL,
    requested_by_principal_id UUID,
    status                    TEXT NOT NULL DEFAULT 'queued'
                              CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    export_s3_uri             TEXT,
    export_expires_at         TIMESTAMPTZ,
    error_detail              TEXT,
    created_at                TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at              TIMESTAMPTZ,
    FOREIGN KEY (tenant_id, requested_by_principal_id) REFERENCES principals(tenant_id, principal_id) ON DELETE SET NULL (requested_by_principal_id)
);

-- Transactional outbox (ADR-0002, ADR-0013). Written in the SAME transaction as the state change;
-- the dedicated aegis_outbox_relay worker role drains it to Neo4j and Redis Cache.
-- Retained for 7 days after processed_at to support PITR + outbox replay (< 30 min RTO).
CREATE TABLE transactional_outbox (
    event_id     BIGSERIAL PRIMARY KEY,
    tenant_id    UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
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

-- A poison event (attempts >= 5) is moved here with a reason; it is never silently skipped.
CREATE TABLE outbox_dead_letters (
    event_id  BIGINT PRIMARY KEY,
    tenant_id UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    reason    TEXT NOT NULL,
    payload   JSONB NOT NULL,
    moved_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Immutable security audit trail (FR-08, invariant I-9, SECURITY.md; ADR-0011, ADR-0013).
-- Authenticated, tenant-RLS events only (pre-auth 401 failures log to Application Logs + metrics).
-- Encrypted at rest / WORM archive under platform AUDIT_KMS_KEY_ID; NEVER stores C2 text,
-- raw PII, or raw SQL literals (executed_sql stores parameterized/redacted AST templates).
CREATE TABLE security_audit_logs (
    audit_id              BIGSERIAL PRIMARY KEY,
    occurred_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    tenant_id             UUID NOT NULL,
    user_principal_id     UUID NOT NULL,
    target_principal_id   UUID,
    target_resource_id    UUID,
    trace_id              TEXT NOT NULL,
    action                TEXT NOT NULL,
    accessed_document_ids UUID[] NOT NULL DEFAULT '{}',
    executed_sql          TEXT[] NOT NULL DEFAULT '{}',
    blocked_flags         TEXT[] NOT NULL DEFAULT '{}',
    details_jsonb         JSONB NOT NULL DEFAULT '{}'::jsonb,
    client_ip             INET
);

CREATE OR REPLACE FUNCTION reject_audit_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'security_audit_logs is append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_audit_no_update BEFORE UPDATE OR DELETE ON security_audit_logs
    FOR EACH ROW EXECUTE FUNCTION reject_audit_mutation();

CREATE TRIGGER trg_audit_no_truncate BEFORE TRUNCATE ON security_audit_logs
    FOR EACH STATEMENT EXECUTE FUNCTION reject_audit_mutation();

-- Prerequisite: roles aegis_app and aegis_outbox_relay exist prior to migration grant step.
-- Application role can INSERT/SELECT only; UPDATE/DELETE/TRUNCATE revoked in addition to triggers (I-9).
REVOKE UPDATE, DELETE, TRUNCATE ON security_audit_logs FROM aegis_app, PUBLIC;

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

-- Document-version reference tracking enabling exact single-document GDPR erasure (ADR-0013).
CREATE TABLE artifact_cache_refs (
    tenant_id     UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    content_hash  CHAR(64) NOT NULL,
    model_version TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    version_id    UUID NOT NULL,
    PRIMARY KEY (tenant_id, content_hash, model_version, artifact_type, version_id),
    FOREIGN KEY (tenant_id, content_hash, model_version, artifact_type)
        REFERENCES artifact_cache(tenant_id, content_hash, model_version, artifact_type) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE CASCADE
);

-- Deterministic HMAC-SHA256 PII vault mapping (ADR-0008, ADR-0013).
-- Token format: BM25-safe PII_<TYPE>_<hash8> (e.g., PII_PERSON_a1b2c3d4). Encrypted per tenant.
CREATE TABLE pii_vault_mappings (
    tenant_id       UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    token           TEXT NOT NULL,
    entity_type     TEXT NOT NULL,
    encrypted_value BYTEA NOT NULL,
    kms_key_id      TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, token)
);

-- Document-version reference tracking for safe single-document GDPR erasure of unreferenced tokens (ADR-0013).
CREATE TABLE pii_vault_token_refs (
    tenant_id  UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    token      TEXT NOT NULL,
    version_id UUID NOT NULL,
    PRIMARY KEY (tenant_id, token, version_id),
    FOREIGN KEY (tenant_id, token) REFERENCES pii_vault_mappings(tenant_id, token) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE CASCADE
);

-- The payload behind GET /v1/evidence/{evidence_id} (ADR-0009).
CREATE TABLE evidence_items (
    evidence_id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    turn_id             UUID NOT NULL,
    tenant_id           UUID NOT NULL REFERENCES tenants(tenant_id) ON DELETE CASCADE,
    display_label       TEXT NOT NULL, -- turn-local label e.g. 'E1', 'E2'
    evidence_type       TEXT NOT NULL
                        CHECK (evidence_type IN ('pdf_passage','image_region','sql','graph_path')),
    document_id         UUID,
    version_id          UUID,
    section_id          UUID,
    source_document_ids UUID[] NOT NULL DEFAULT '{}', -- all contributing docs (required for multi-doc graph_path auth)
    asset_id            UUID,          -- cropped visual asset ID for image_region citations
    chunk_id            UUID,
    table_id            UUID,
    entity_relation_ids UUID[] NOT NULL DEFAULT '{}',
    page_number         INTEGER,
    bbox_jsonb          JSONB NOT NULL DEFAULT '[]'::jsonb,
    anchor_quote        TEXT,
    safe_sql            TEXT,
    rows_jsonb          JSONB,
    subgraph_jsonb      JSONB,
    nli_score           REAL CHECK (nli_score IS NULL OR (nli_score >= 0.0 AND nli_score <= 1.0)),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, evidence_id),
    UNIQUE (turn_id, display_label),
    FOREIGN KEY (tenant_id, turn_id) REFERENCES qa_turns(tenant_id, turn_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, document_id) REFERENCES documents(tenant_id, document_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, version_id) REFERENCES document_versions(tenant_id, version_id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, section_id) REFERENCES document_sections(tenant_id, section_id) ON DELETE SET NULL (section_id),
    FOREIGN KEY (tenant_id, chunk_id) REFERENCES document_chunks(tenant_id, chunk_id) ON DELETE SET NULL (chunk_id),
    FOREIGN KEY (tenant_id, table_id) REFERENCES extracted_tables(tenant_id, table_id) ON DELETE SET NULL (table_id)
);

ALTER TABLE claim_citations
    ADD CONSTRAINT fk_claim_citations_evidence
    FOREIGN KEY (tenant_id, evidence_id) REFERENCES evidence_items(tenant_id, evidence_id)
    ON DELETE SET NULL (evidence_id);
```

**Provenance note.** `claim_citations` (section 5) references `chunk_id` + `version_id` directly, so
a claim stays FK-locked even after `evidence_items` is pruned. `evidence_items` is the _display_
payload; `claim_citations` is the _proof_.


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
        'tenant_settings','tenant_glossaries','documents','document_versions','ingestion_jobs',
        'batches','batch_items','dsar_jobs','document_sections','document_chunks','extracted_tables',
        'entities','entity_mentions','entity_relations','entity_merge_candidates','document_links',
        'principals','principal_memberships','local_credentials','auth_sessions',
        'user_invitations','password_reset_tokens','tenant_auth_providers',
        'resource_acls','pii_vault_mappings','pii_vault_token_refs',
        'qa_sessions','qa_turns','agent_trace_steps','answer_claims','claim_citations','evidence_items',
        'user_feedback','golden_eval_cases','eval_runs','eval_case_results',
        'artifact_cache','artifact_cache_refs','transactional_outbox','outbox_dead_letters',
        'security_audit_logs'
    ]
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
        EXECUTE format(
            'CREATE POLICY tenant_isolation ON %I USING (tenant_id = current_setting(''app.current_tenant_id'')::uuid) WITH CHECK (tenant_id = current_setting(''app.current_tenant_id'')::uuid)',
            t);
    END LOOP;
END $$;

-- Explicit cross-tenant queue policies for aegis_outbox_relay (NO BYPASSRLS; scoped strictly to outbox/DLQ tables).
CREATE POLICY outbox_relay_access ON transactional_outbox
    FOR ALL TO aegis_outbox_relay USING (true) WITH CHECK (true);
CREATE POLICY outbox_relay_dlq_access ON outbox_dead_letters
    FOR ALL TO aegis_outbox_relay USING (true) WITH CHECK (true);
```

**Database role boundaries (Invariant I-2):**

- **`aegis_app` (`DATABASE_URL` — `rag-api` & `rag-worker-ingest`):** Non-owner, no `BYPASSRLS`, no `SUPERUSER`. Every tenant query executes inside `SET LOCAL app.current_tenant_id`. Has `SELECT`-only access on `tenants(tenant_id, slug, status)` for pre-auth login slug lookup.
- **`aegis_outbox_relay` (`DATABASE_OUTBOX_URL` — `rag-worker-outbox` only):** Non-owner, no `BYPASSRLS`, no `SUPERUSER`. Uses `outbox_relay_access` / `outbox_relay_dlq_access` policies to claim cross-tenant batches from `transactional_outbox` and `outbox_dead_letters`, plus `SELECT` on `tenants(tenant_id, status)` to iterate active tenants for the reconciler and ACL-expiry sweeper. For all tenant payload hydration and status updates (`documents`, `document_versions`, `document_chunks`, `document_sections`, `resource_acls`, `entities`, `entity_relations`, `dsar_jobs`, `tenant_settings`, `principals`, `principal_memberships`, `pii_vault_mappings`, `pii_vault_token_refs`, `artifact_cache`, `artifact_cache_refs`), it MUST open a transaction with `SET LOCAL app.current_tenant_id` subject to `tenant_isolation` RLS.
- **`aegis_migrator` / `aegis_admin` (`DATABASE_MIGRATION_URL` / `DATABASE_ADMIN_URL` — Alembic & `aegis-admin` CLI only):** Never deployed to `rag-api` or `rag-worker-*` pods; owns DDL migrations and operator-driven tenant provisioning, suspension, break-glass management, and tenant-wide offboarding (`aegis-admin tenant erase`).

A Tier-2 test asserts `aegis_app` has no `BYPASSRLS` and fails any cross-tenant read or write.

> **LangGraph checkpoint isolation:** `AsyncPostgresSaver` tables (`checkpoints`, `checkpoint_writes`, `checkpoint_blobs`) must include `tenant_id` with the same `tenant_isolation` RLS policy, store evidence IDs rather than raw C2 passage text where practical, and be purged on tenant or single-document GDPR erasure ([DATA-PRIVACY.md](DATA-PRIVACY.md) §4).

### **9. Status & Enum Vocabulary**

One vocabulary per state machine and constrained domain. The API reports these names verbatim
([API Documentation.md](API%20Documentation.md) §5.4); application code must not invent new ones.

| Entity | Column | Values |
| :--- | :--- | :--- |
| `tenants` | `status` | `active`, `suspended`, `erasing` |
| `tenant_settings` | `auth_mode` | `local_only` (default), `hybrid`, `oidc_only` |
| `documents` | `status` | `draft` (presigned, not yet uploaded), `active`, `archived`, `deleted` |
| `documents` | `accessibility` | `private` (owner only, default), `restricted` (owner + explicit `resource_acls`), `tenant` (all active tenant users minus explicit denies) |
| `documents` | `doc_type` | `pdf`, `docx`, `xlsx`, `pptx`, `csv`, `png`, `jpeg` |
| `document_versions` | `ingestion_status` | `pending`, `quarantine_passed`, `quarantined` (security rejected), `parsing`, `embedding`, `pending_acl_review` (v2 unmatched section-deny review gate), `indexed`, `failed`, `superseded` |
| `ingestion_jobs` | `stage` | `quarantine`, `parse`, `chunk`, `extract_entities`, `embed_sync`, `complete` |
| `ingestion_jobs` | `status` | `queued`, `running`, `succeeded`, `failed` |
| `batches` | `status` | `queued`, `running`, `partial`, `succeeded`, `failed` |
| `dsar_jobs` | `job_type` / `scope` / `status` | `export`, `erase` / `document`, `user` / `queued`, `running`, `completed`, `failed` |
| `document_chunks` | `chunk_tier` / `chunk_type` | `parent`, `child` / `paragraph`, `list`, `table_summary`, `footnote`, `header` |
| `document_chunks` | `sync_status` | `pending`, `synced`, `stale`, `deleted` |
| `entity_merge_candidates` | `status` | `pending`, `approved`, `rejected` |
| `document_links` | `link_type` | `cites`, `amends`, `supersedes`, `contradicts`, `implements`, `related` |
| `principals` | `principal_type` | `user`, `group`, `role`, `service` |
| `principals` | `tenant_role` | `tenant_admin`, `analyst`, `viewer` (required on `principal_type = 'user'`; `NULL` otherwise) |
| `resource_acls` | `permission` / `effect` | `read`, `write`, `admin` / `allow`, `deny` (`section_id` rows constrained to `permission = 'read'` and `effect = 'deny'` only) |
| `auth_sessions` | `auth_method` / `client_mode` | `local`, `oidc`, `break_glass` / `cookie`, `token` |
| `qa_turns` | `routed_intent` | `single_hop`, `multi_hop`, `aggregation`, `global_thematic`, `clarify`, `out_of_domain` |
| `qa_turns` | `degradation_tier` | `none`, `vector_bm25`, `bm25` |
| `agent_trace_steps` | `step_type` / `status` | `route`, `decompose`, `tool_call`, `sufficiency_check`, `retry`, `synthesize`, `fact_verify`, `symbolic_guard` / `ok`, `retried`, `failed`, `abstained` |
| `answer_claims` | `verification_status` | `supported`, `conflicting`, `unsupported_stripped` |
| `evidence_items` | `evidence_type` | `pdf_passage`, `image_region`, `sql`, `graph_path` |
| `user_feedback` | `feedback_type` / `triage_status` | `accurate`, `inaccurate`, `unsupported_claim`, `wrong_source`, `missed_conflict`, `unnecessary_refusal` / `new`, `reviewed`, `promoted_to_eval`, `dismissed` |
| `golden_eval_cases` | `category` | `single_hop`, `multi_hop`, `aggregation`, `conflict`, `unanswerable`, `global_thematic`, `clarify` |
| `transactional_outbox` | `event_type` | `DOC_INDEXED`, `DOC_SUPERSEDED`, `DOC_DELETED`, `ACL_CHANGED` |
| `artifact_cache` | `artifact_type` | `DOCLING_BLOCK`, `VLM_CAPTION`, `EMBEDDING`, `ENTITIES` |

`documents.status` and `document_versions.ingestion_status` are different questions: the first is
the document's lifecycle, the second is the latest version's pipeline progress. The v1.0 baseline
conflated them into `QUARANTINED / INDEXING / ACTIVE / DELETING / DELETED / FAILED`, which is why
the API and the schema disagreed about what `GET /v1/batches/{id}` should return.

## Indexing, Partitioning & Security Strategy

### High-Impact Indexes

```sql
-- 1. Document registry, active chunks & hybrid lexical search
CREATE UNIQUE INDEX idx_documents_active_source_uri ON documents (tenant_id, external_source_uri)
    WHERE status <> 'deleted' AND source_system <> 'upload';
CREATE INDEX idx_documents_list_active ON documents (tenant_id, status, created_at DESC, document_id);
CREATE INDEX idx_documents_accessibility ON documents (tenant_id, accessibility)
    WHERE status = 'active';
CREATE INDEX idx_documents_owner ON documents (tenant_id, owner_principal_id)
    WHERE status <> 'deleted';
CREATE UNIQUE INDEX idx_doc_versions_active_sha256 ON document_versions (document_id, content_sha256)
    WHERE content_sha256 IS NOT NULL AND reindex_of_version_id IS NULL
      AND ingestion_status NOT IN ('failed', 'quarantined', 'superseded');
CREATE INDEX idx_doc_versions_tenant_sha256 ON document_versions (tenant_id, content_sha256)
    WHERE content_sha256 IS NOT NULL;
CREATE INDEX idx_ingestion_jobs_version ON ingestion_jobs (tenant_id, version_id, created_at DESC);
CREATE INDEX idx_batches_creator ON batches (tenant_id, created_by_principal_id, created_at DESC);
CREATE UNIQUE INDEX idx_batches_idempotency ON batches (tenant_id, idempotency_key);
CREATE INDEX idx_dsar_jobs_status ON dsar_jobs (tenant_id, status, created_at DESC);
CREATE INDEX idx_chunks_active_version ON document_chunks (tenant_id, version_id, chunk_index)
    WHERE is_active = TRUE;
CREATE INDEX idx_chunks_parent ON document_chunks (parent_chunk_id)
    WHERE parent_chunk_id IS NOT NULL;
CREATE INDEX idx_chunks_sync_pending ON document_chunks (tenant_id, sync_status)
    WHERE sync_status <> 'synced';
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

-- 4. Identity, auth sessions, groups & pre-retrieval ACL resolution
CREATE UNIQUE INDEX idx_principals_tenant_external_idp ON principals (tenant_id, external_idp_id)
    WHERE external_idp_id IS NOT NULL;
CREATE UNIQUE INDEX idx_principals_tenant_email ON principals (tenant_id, lower(email))
    WHERE principal_type = 'user' AND email IS NOT NULL;
CREATE UNIQUE INDEX idx_principals_group_name ON principals (tenant_id, lower(display_name))
    WHERE principal_type = 'group';
CREATE INDEX idx_memberships_group ON principal_memberships (tenant_id, group_principal_id);
CREATE INDEX idx_memberships_member ON principal_memberships (tenant_id, member_principal_id);
CREATE INDEX idx_auth_sessions_active_principal ON auth_sessions (tenant_id, principal_id)
    WHERE revoked_at IS NULL;
CREATE INDEX idx_auth_sessions_family ON auth_sessions (tenant_id, family_id);
CREATE UNIQUE INDEX idx_invitations_pending_email ON user_invitations (tenant_id, lower(email))
    WHERE email IS NOT NULL AND accepted_at IS NULL AND revoked_at IS NULL;
CREATE INDEX idx_password_reset_active ON password_reset_tokens (tenant_id, principal_id)
    WHERE consumed_at IS NULL;
CREATE UNIQUE INDEX idx_acls_unique_doc_perm ON resource_acls (tenant_id, principal_id, document_id, permission)
    WHERE document_id IS NOT NULL;
CREATE UNIQUE INDEX idx_acls_unique_sec_perm ON resource_acls (tenant_id, principal_id, section_id, permission)
    WHERE section_id IS NOT NULL;
CREATE INDEX idx_acls_doc_lookup ON resource_acls (tenant_id, principal_id, document_id, effect)
    WHERE document_id IS NOT NULL;
CREATE INDEX idx_acls_doc_reverse ON resource_acls (tenant_id, document_id)
    WHERE document_id IS NOT NULL;
CREATE INDEX idx_acls_sec_lookup ON resource_acls (tenant_id, principal_id, section_id, effect)
    WHERE section_id IS NOT NULL;
CREATE INDEX idx_acls_sec_reverse ON resource_acls (tenant_id, section_id)
    WHERE section_id IS NOT NULL;
CREATE INDEX idx_acls_expires_at ON resource_acls (expires_at)
    WHERE expires_at IS NOT NULL AND expiry_processed_at IS NULL;

-- 5. Sessions, traceability, citation uniqueness & HITL triage
CREATE INDEX idx_qa_sessions_user ON qa_sessions (tenant_id, user_principal_id, created_at DESC);
CREATE INDEX idx_evidence_items_created ON evidence_items (tenant_id, created_at);
CREATE UNIQUE INDEX idx_claim_citations_chunk_unique ON claim_citations (claim_id, chunk_id, char_start)
    WHERE chunk_id IS NOT NULL;
CREATE UNIQUE INDEX idx_claim_citations_table_unique ON claim_citations (claim_id, table_id)
    WHERE table_id IS NOT NULL;
CREATE INDEX idx_claim_citations_version ON claim_citations (version_id);
CREATE INDEX idx_claim_citations_chunk ON claim_citations (chunk_id)
    WHERE chunk_id IS NOT NULL;
CREATE INDEX idx_claim_citations_table ON claim_citations (table_id)
    WHERE table_id IS NOT NULL;
CREATE INDEX idx_trace_retrieved_chunks_gin ON agent_trace_steps USING GIN (retrieved_chunk_ids);
CREATE INDEX idx_feedback_triage ON user_feedback (tenant_id, triage_status, created_at DESC);

-- 6. Outbox drain, GDPR refs & audit forensics
CREATE INDEX idx_outbox_pending ON transactional_outbox (available_at)
    WHERE processed_at IS NULL;
CREATE INDEX idx_outbox_agg_order ON transactional_outbox (tenant_id, aggregate_id, event_id)
    WHERE processed_at IS NULL;
CREATE INDEX idx_pii_refs_version ON pii_vault_token_refs (tenant_id, version_id);
CREATE INDEX idx_artifact_refs_version ON artifact_cache_refs (tenant_id, version_id);
CREATE INDEX idx_audit_tenant_time ON security_audit_logs (tenant_id, occurred_at DESC);
CREATE INDEX idx_audit_tenant_trace ON security_audit_logs (tenant_id, trace_id);
CREATE INDEX idx_audit_tenant_principal ON security_audit_logs (tenant_id, user_principal_id, occurred_at DESC);
CREATE INDEX idx_audit_tenant_action ON security_audit_logs (tenant_id, action, occurred_at DESC);
```

### **Operational Hardening Guidelines**

* **3-Tier Document Accessibility & Explicit-Deny ACL Resolution:** Every retrieval tool resolves the caller's `effective_principal_ids` (direct `user_principal_id`, cycle-safe active recursive `principal_memberships` groups, and synthetic `tenant:<tenant_id>:all_users`). A document is readable if and only if **zero** active `effect = 'deny'` (`permission = 'read'`) rows match on the document (or ancestor section for `ltree` section reads) **and** at least one of the following holds: (a) caller is `documents.owner_principal_id`, (b) `documents.accessibility = 'tenant'`, or (c) an active `effect = 'allow'` row matches for `documents.accessibility = 'restricted'` ([auth-and-access-control.md](auth-and-access-control.md) §4). `tenant_admin` has **no** silent read bypass on `private` or `restricted` documents. Pass the authorized scope to Neo4j and DuckDB _before_ retrieval executes.
* **Row-Level Security (RLS) & Composite Tenant FKs:** PostgreSQL RLS (`ENABLE` + `FORCE ROW LEVEL SECURITY` with `USING` and `WITH CHECK`) plus composite `(tenant_id, id)` foreign keys enforce tenant isolation at both row and referential layers.
* **Time-Based Partitioning & Archival:** When trace volume exceeds roughly 10 million rows, partition `qa_turns`, `agent_trace_steps`, and `evidence_items` monthly by `created_at` (including `created_at` in composite PK/UNIQUE constraints on partitioned tables); until partitioned, scheduled 90-day archival/purge jobs operate on `created_at` indexes across `qa_sessions`, `qa_turns`, `answer_claims`, `claim_citations`, `agent_trace_steps`, and `evidence_items` ([DATA-PRIVACY.md](DATA-PRIVACY.md) §3).
* **Soft-Delete Grace Window & GDPR Tombstoning:** Never hard-delete a `document_version` referenced by `claim_citations` (`ON DELETE RESTRICT` enforces this). Standard `DELETE` ([ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)) sets `documents.status = 'deleted'`, `deleted_at = now()`, `document_chunks.is_active = FALSE`, and `sync_status = 'stale'` so the outbox removes Neo4j nodes immediately while retaining S3 objects and `artifact_cache` for a 30-day anti-DDoS grace window. On grace expiry or formal single-document GDPR erasure ([DATA-PRIVACY.md](DATA-PRIVACY.md) §4, [ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)), purge all S3 `VersionId`s (`raw/`, `assets/`, `parquet/`), Neo4j projections, and unreferenced `pii_vault_mappings` / `artifact_cache` rows (via `pii_vault_token_refs` / `artifact_cache_refs`), and tombstone all C2/C3 columns in place (`document_chunks`, `document_sections`, `extracted_tables`, `evidence_items`, `claim_citations.quoted_span`, `documents`/`document_versions` metadata, graph mentions/relations, and referencing QA turns).
