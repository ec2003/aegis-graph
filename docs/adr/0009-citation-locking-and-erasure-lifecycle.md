# 0009. Citation locking and two-tier document deletion lifecycle

- **Status:** Accepted (amended by [ADR-0013](0013-synchronous-ml-inference-and-auth-redis-topology.md) — adds `pii_vault_token_refs` / `artifact_cache_refs` for single-doc erasure and clarifies soft-delete re-activation ownership)
- **Date:** 2026-12-09
- **Deciders:** Platform Engineering, Data, Security
- **Affects:** [Database Design.md](../Database%20Design.md), [API Documentation.md](../API%20Documentation.md), [DATA-PRIVACY.md](../DATA-PRIVACY.md), [TDD.md](../TDD.md), [TESTING.md](../TESTING.md)

## Context

The v1.0 baseline had three coupled provenance and lifecycle contradictions:

1. `claim_citations` required `chunk_id NOT NULL` and `version_id NOT NULL`, making DuckDB SQL (`sql`) and Neo4j (`graph_path`) citations impossible to store, while `evidence_items` used turn-local IDs (`"E1"`) incompatible with `GET /v1/evidence/{evidence_id}`.
2. [DATA-PRIVACY.md](../DATA-PRIVACY.md) §3 required 7-year retention of `claim_citations`, yet `claim_citations` enforced `ON DELETE RESTRICT` on `document_chunks` and §4 instructed deleting `claim_citations` during erasure — creating a conflict for single-document GDPR erasure requests.
3. Immediate hard deletion of raw uploads and parse artifacts on `DELETE /v1/documents/{document_id}` left the ingestion pipeline exposed to delete-and-reupload cost DDoS attacks.

## Decision

1. **Make `evidence_items.evidence_id` a globally unique UUID** (retaining `"E1"` as a turn-local `display_label`), and allow `claim_citations` to FK-lock to either `document_chunks(chunk_id)` or `extracted_tables(table_id)` (`version_id` required for both, `ON DELETE RESTRICT`).
2. **Separate soft-delete (with a 30-day anti-DDoS grace window) from formal GDPR erasure:**
   - **`DELETE /v1/documents/{document_id}` (soft delete):** Immediately sets `documents.status = 'deleted'`, `deleted_at = now()`, and `document_chunks.is_active = FALSE`, removes Neo4j projections, and bumps `corpus_epoch` so users lose access at once. Raw S3 objects, PostgreSQL rows, and tenant-scoped `artifact_cache` entries are retained for 30 days; re-uploading byte-identical `content_sha256` within the grace window re-activates the existing document _only_ when the caller is its Document Owner, holds document `write`/`admin` permission, or is `tenant_admin` (otherwise a fresh `document_id` owned by the caller is created that reuses tenant-scoped `artifact_cache` blocks without inheriting or exposing the prior owner's document metadata/ACLs) and re-projects to Neo4j via `transactional_outbox` without re-running Docling/VLM/LLM extraction.
   - **Single-document GDPR erasure (`POST /v1/admin/dsar/erase`):** Immediately purges S3 objects, Neo4j projections, and `pii_vault_mappings`, and **tombstones** `document_chunks`/`document_versions` in place (`content_text = '[ERASED]'`, `bbox_jsonb = '[]'`, `search_tsv` cleared, `is_active = FALSE`) while scrubbing `claim_citations.quoted_span` and `evidence_items.anchor_quote`. Full row deletion plus KMS key destruction is used for tenant-wide erasure.

## Consequences

- **Easier:** SQL and graph citations share the same FK-locked provenance guarantee as text chunks; repeated delete/re-upload cycles cannot force expensive GPU/LLM re-ingestion; single-document GDPR erasure satisfies both content erasure and 7-year `ON DELETE RESTRICT` audit retention.
- **Harder:** Re-activation on re-upload must re-check tenant/caller ACLs so one user cannot inherit another user's deleted document ACLs; scheduled grace-window expiry must run tombstoning/purge automatically after 30 days.
- **Forbidden:** Cross-tenant artifact sharing in `artifact_cache` (`tenant_id` + RLS is mandatory); restoring a document after formal GDPR erasure.
- **Verified by:** Tier-2 integration tests for SQL `claim_citations` FK locking, soft-delete immediate invisibility plus re-upload re-activation, and single-document tombstone erasure.

## Alternatives considered

- **Make `claim_citations.chunk_id` `ON DELETE CASCADE`.** Rejected: silently destroys audit history when a version is purged.
- **Purge raw S3 objects and `artifact_cache` immediately on `DELETE`.** Rejected: enables trivial delete-and-reupload DDoS against Docling/VLM workers.
