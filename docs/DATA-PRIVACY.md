# Data Privacy & Retention

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Security · **Last reviewed:** 2026-12-27

Operationalises NFR-06 in [SRS.md](SRS.md) under the compliance baseline fixed by
[ADR-0007](adr/0007-compliance-baseline.md): **GDPR as a processor, SOC 2 Type II readiness**;
HIPAA and air-gapped operation are tenant profiles.

---

## 1. Roles

AegisGraph is a **data processor** for its tenants. The tenant is the controller and decides what
is uploaded and why. Two consequences shape the design:

1. The tenant, not AegisGraph, answers the data subject's request. AegisGraph provides the
   mechanism (export, erasure) and the evidence (audit log).
2. AegisGraph must not repurpose tenant content. No cross-tenant training, no shared embeddings,
   no corpus-wide analytics that expose one tenant's content to another.

## 2. Data classification

Every table in [Database Design.md](Database%20Design.md) (41 tables) and every auxiliary store is classified below:

| Class | Examples (tables & stores) | Stores | Handling |
| :--- | :--- | :--- | :--- |
| **C0 — Public** | Product docs, this repository | Git | Unrestricted |
| **C1 — Internal** | Aggregate metrics, cost data, model pins, Application Logs (`tenant_id` + W3C `trace_id` only), `tenants`, `tenant_settings`, `ingestion_jobs`, `batches`, `batch_items`, `eval_runs`, `transactional_outbox` (metadata envelope), `outbox_dead_letters`, `pii_vault_token_refs`, `artifact_cache_refs`, redacted Langfuse traces | PostgreSQL, Langfuse, metrics, cluster log store (`stdout`) | No tenant content or user identifiers; access-logged |
| **C2 — Confidential** | Tenant document text, metadata, chunks, tables, graph nodes/edges, and parse caches: `documents`, `document_versions`, `document_sections`, `document_chunks`, `extracted_tables`, `entities`, `entity_mentions`, `entity_relations`, `entity_merge_candidates`, `document_links`, `tenant_glossaries`, `artifact_cache`, `golden_eval_cases`, `eval_case_results`, `resource_acls`, `principal_memberships`, S3 `raw/` & `assets/` & `parquet/`, Neo4j graph/vectors, Redis Cache (Layer 2/4, PII-masked only) | S3, PostgreSQL (RLS), Neo4j, Redis Cache | Tenant-scoped; encrypted at rest with tenant KMS key; never logged |
| **C3 — Restricted** | PII spans and identity secrets: `pii_vault_mappings`, `principals` (`email`, `external_idp_id`, `display_name`), `local_credentials` (Argon2id hashes), `auth_sessions` (`refresh_token_hash`, `created_ip`, `user_agent`), `user_invitations` (`email`, `token_hash`), `password_reset_tokens` (`token_hash`), `tenant_auth_providers` (`client_secret_kms_ciphertext`), local JWT signing private keys, plaintext refresh/invite/reset tokens, `REDIS_AUTH_URL` revocation/lockout/PKCE state | PostgreSQL (RLS + tenant KMS), `REDIS_AUTH_URL`, secret manager | Encrypted; named-role access; never logged or exported unredacted |
| **C4 — Derived sensitive / Restricted Audit** | Answer text, trajectories, feedback, evidence, and citations: `qa_sessions`, `qa_turns`, `agent_trace_steps`, `answer_claims`, `claim_citations`, `evidence_items`, `user_feedback`, LangGraph checkpoints; authenticated security audit trail (`security_audit_logs`, storing parameterized/redacted SQL templates and `client_ip` — **zero** C2 text, zero raw PII, zero raw SQL literals) | PostgreSQL (RLS), WORM audit bucket encrypted under dedicated platform `AUDIT_KMS_KEY_ID` ([ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)) | Treated as C2 for retention, C3 for export; WORM `security_audit_logs` is decoupled from tenant KMS key destruction |

**Rule:** anything in C2 or above — as well as `user_principal_id`, `external_idp_id`, raw filenames, SQL literals, and client IPs — is never written to an Application Log, a Telemetry Trace, an error message, a test fixture or a Git commit. Application Logs and Langfuse/OTel traces pass through the shared fail-closed redactor before emission ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)).

## 3. Retention schedule

| Data / Tables | Retention | Mechanism | Basis |
| :--- | :--- | :--- | :--- |
| `tenants`, `tenant_settings`, `tenant_glossaries`, `tenant_auth_providers` | Life of tenant | Cascade / crypto-shred on tenant offboarding | Tenant contract |
| `principals`, `principal_memberships`, `local_credentials`, `resource_acls` | Life of principal / document | Scrubbed or deleted on user/tenant erasure (§4–§5) | Access governance |
| S3 raw uploads (`raw/`), extracted charts (`assets/`), Parquet (`parquet/`) | Life of document/version + 30-day soft-delete grace | S3 versioning + scheduled purge of **all `VersionId`s** on GDPR erasure or grace expiry | Tenant instruction |
| `documents`, `document_versions`, `document_sections`, `document_chunks`, `extracted_tables` | Life of version (tombstoned in place when referenced by `claim_citations` `ON DELETE RESTRICT`) | 30-day grace soft-delete → scheduled tombstoning / purge ([ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)) | Tenant instruction + citation lock |
| `entities`, `entity_mentions`, `entity_relations`, `entity_merge_candidates`, `document_links`, Neo4j graph/vectors | While referenced by an active version | Reconciler + outbox retract; scrubbed on single-doc GDPR erasure | Derived from C2 |
| `ingestion_jobs`, `batches`, `batch_items` | 90 days | Scheduled retention purge job | Operational diagnostics |
| `transactional_outbox`, `outbox_dead_letters` | 7 days post-`processed_at` (dead letters 90 days after triage) | Scheduled retention purge job; 7-day window enables PITR + outbox replay | Cross-store consistency |
| `qa_sessions`, `qa_turns`, `answer_claims`, `claim_citations` | **7 years** (configurable per tenant via `tenant_settings.retention_days`, default `2555`, governing QA evidentiary records only) | Monthly partitions; scheduled cold archival after 90 days | Audit / dispute defence |
| `agent_trace_steps`, `evidence_items` | 90 days hot, then partition drop | Scheduled partition-drop job | Debugging / UI verification |
| `user_feedback`, `golden_eval_cases` | Life of tenant (scrubbed on user/doc erasure) | Tenant RLS + scheduled triage cleanup | Quality flywheel |
| `eval_runs`, `eval_case_results` | 2 years | Scheduled retention purge job | Reproducibility |
| LangGraph checkpoints | 30 days (or immediately on session/doc/user erasure) | `tenant_id` RLS + scheduled purge job | Multi-turn resume only |
| `security_audit_logs` | **7 years, append-only** (not shortened by `tenant_settings.retention_days`) | `REVOKE UPDATE, DELETE` + append-only trigger + WORM bucket under `AUDIT_KMS_KEY_ID` | SOC 2 / legal obligation |
| Langfuse traces | 30 days, redacted C1 only | Provider TTL (contains zero C2/C3 data; excluded from DSAR content export) | Troubleshooting |
| Application Logs | **30 days**, C1 only | `stdout` JSON → cluster log store TTL ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)) | Operational diagnostics |
| `pii_vault_mappings`, `pii_vault_token_refs` | Life of referencing document versions | Per-tenant KMS-encrypted `PII_<TYPE>_<hash8>`; unreferenced tokens deleted on single-doc erasure | Re-identification for display only |
| `artifact_cache`, `artifact_cache_refs` | Life of referencing versions + 30-day soft-delete grace | Tenant-scoped + RLS; unreferenced blocks deleted on single-doc erasure or grace expiry | Anti-DDoS re-upload cache |
| `auth_sessions` | Active session (`7 d` sliding / `30 d` max; 1 h break-glass) + 30-day post-revocation retention | Scheduled purge of expired/revoked rows; tenant RLS | Session security & reuse forensics |
| `user_invitations` | 72 h active (24 h bootstrap); metadata retained 90 days | Scheduled purge; only SHA-256 `token_hash` stored | Onboarding audit |
| `password_reset_tokens` | 1 h active; purged after 24 h | Scheduled purge; only SHA-256 `token_hash` stored | Credential recovery hygiene |
| Redis Cache (`REDIS_URL`) & Redis Auth (`REDIS_AUTH_URL`) | TTL-bound (12–24 h caches; `JWT_ACCESS_TTL_SECONDS` revocation keys; 300 s OIDC PKCE) | Native TTL + `corpus_epoch` + immediate cache key eviction on GDPR erasure | Disposable / fail-closed revocation |

Two retention clocks exist on purpose: **content** follows the tenant's instruction, while
**evidentiary records** (audit, claims) outlive it, because a deleted document may still need to be
defensible. A tenant's erasure request must therefore distinguish "erase the content" from "erase
the record that we answered a question about it" — the second is normally retained under a
legal-obligation basis, and this must be stated in the DPA.

## 4. Erasure: crypto-shredding & tombstoning procedure

Because every tenant has its own data KMS key ([ADR-0007](adr/0007-compliance-baseline.md))
separate from the platform WORM audit KMS key (`AUDIT_KMS_KEY_ID`,
[ADR-0013](adr/0013-synchronous-ml-inference-and-auth-redis-topology.md)), tenant-wide erasure
destroys tenant backup recoverability without destroying 7-year WORM audit evidence. **Order
matters** — snapshot the audit manifest before erasing, and destroy the tenant KMS key last. See
[ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md) for the distinction between normal
soft-delete (30-day anti-DDoS grace) and formal GDPR erasure.

1. **Confirm scope** in writing: `document`, `user`, or `tenant` scope, with a tracked `ticket_id`.
2. **Snapshot the evidence**: export the matching `security_audit_logs` rows and the document
   manifest. This export is the proof of the action.
3. **Erase content while respecting `ON DELETE RESTRICT`:**
   - **Single-document erasure:**
     1. Purge **all S3 `VersionId`s** under `tenants/{tenant_id}/raw/{document_id}/`, `assets/{document_id}/`, and `parquet/{document_id}/`.
     2. Retract all Neo4j `:Passage`, `:RELATES_TO`, `:MENTIONED_IN`, and orphaned `:Entity` nodes referencing the document's `version_id`s.
     3. Delete `pii_vault_token_refs` and `artifact_cache_refs` for the document's `version_id`s, then delete every `pii_vault_mappings` and `artifact_cache` row whose reference count drops to zero.
     4. Purge LangGraph checkpoints referencing the document, delete `entity_mentions` / `document_links` / exclusive `entity_relations` / `entities` (and scrub aliases/attributes on surviving shared entities), and scrub any `golden_eval_cases` referencing the document.
     5. **Tombstone in place** so 7-year `ON DELETE RESTRICT` citation chains stay intact without retaining C2/C3 text: scrub `documents` (`title = '[ERASED]'`, `filename = '[ERASED]'`, `metadata_jsonb = '{}'`, `status = 'deleted'`), `document_versions` (`author = NULL`, `filename = '[ERASED]'`), `document_sections` (`heading_title = '[ERASED]'`, `full_text = '[ERASED]'`), `document_chunks` (`content_text = '[ERASED]'`, `bbox_jsonb = '[]'`, `search_tsv` recomputed empty, `is_active = FALSE`), `extracted_tables` (`table_caption = '[ERASED]'`, `headers_jsonb = '[]'`, `rows_jsonb = '[]'`), `claim_citations.quoted_span = '[ERASED]'`, `evidence_items` (`anchor_quote = '[ERASED]'`, `safe_sql = NULL`, `rows_jsonb = NULL`, `subgraph_jsonb = NULL`), and referencing `qa_turns.final_answer` / `answer_claims.claim_text` / `agent_trace_steps` (`tool_input_jsonb`/`step_output_jsonb`).
     6. Append the erased `document_id` to the durable **post-PITR erasure manifest** so any PostgreSQL backup restore automatically replays step 3 before serving traffic ([OPERATIONS.md](OPERATIONS.md) §4).
   - **Tenant-wide erasure:**
     1. Set `tenants.status = 'erasing'` and revoke all tenant sessions/JWTs on `REDIS_AUTH_URL`.
     2. Delete all tenant rows in dependency order across **all tenant-scoped tables**: `claim_citations` → `answer_claims` → `evidence_items` → `agent_trace_steps` → `eval_case_results` → `eval_runs` → `golden_eval_cases` → `user_feedback` → `qa_turns` → `qa_sessions` → `batch_items` → `batches` → `ingestion_jobs` → `entity_merge_candidates` → `entity_relations` → `entity_mentions` → `document_links` → `entities` → `pii_vault_token_refs` → `pii_vault_mappings` → `artifact_cache_refs` → `artifact_cache` → `resource_acls` → `extracted_tables` → `document_chunks` → `document_sections` → `document_versions` → `documents` → `tenant_glossaries` → `password_reset_tokens` → `user_invitations` → `auth_sessions` → `local_credentials` → `principal_memberships` → `tenant_auth_providers` → `principals` → `transactional_outbox` → `outbox_dead_letters` → `tenant_settings` → `tenants` (plus LangGraph checkpoints).
     3. Purge all S3 `VersionId`s under `tenants/{tenant_id}/`, all Neo4j nodes/edges with `tenant_id`, and all Redis Cache keys under `tenant_id`.
     4. **Destroy the tenant data KMS key** so every historical backup copy of tenant C2/C3 data becomes cryptographically unrecoverable, while WORM `security_audit_logs` (encrypted under platform `AUDIT_KMS_KEY_ID` and free of C2/PII literals) remains intact for 7-year SOC 2 compliance.
4. **Bump `corpus_epoch` and purge matching Redis Cache keys** (do not wait 12–24 h for TTL expiry on formal GDPR erasure).
5. **Record completion** in `security_audit_logs` with `ticket_id`, and confirm the deletion to the tenant.

**Verification:** a post-erasure test asserts that a query containing a distinctive erased phrase
returns an abstention, not a citation.

## 5. DSAR (subject access) and export

| Request | Mechanism | SLA |
| :--- | :--- | :--- |
| Access / portability | Export the subject's `principals` profile (`display_name`, `email`, `tenant_role`), `principal_memberships`, `auth_sessions` metadata, `qa_sessions`, `qa_turns`, `answer_claims`, `claim_citations`, and `user_feedback` as JSON plus cited document ids. Redacted C1 Langfuse traces contain no personal data and are excluded (documented in response). | 30 days |
| Rectification | User display name/email updated by `tenant_admin`; not applicable to immutable provenance (the tenant corrects the source document and re-ingests it as a new version) | — |
| Erasure | §4 for document/tenant erasure; for **individual user erasure**, set `principals.email = NULL` (avoiding `idx_principals_tenant_email` unique collisions on multiple erased users), `display_name = '[ERASED]'`, `external_idp_id = NULL`, `is_active = FALSE`, `is_break_glass = FALSE`, `break_glass_expires_at = NULL`; bump `REDIS_AUTH_URL` `revoked_before`; delete `local_credentials`, `auth_sessions`, `principal_memberships`, `resource_acls`, `password_reset_tokens`, and user LangGraph checkpoints; scrub `user_invitations.email = '[ERASED]'`, `user_feedback.comment = '[ERASED]'`, and `qa_sessions.title = '[ERASED]'`; emit `ACL_CHANGED` and reassign owned documents while preserving append-only `security_audit_logs` | 30 days |
| Restriction | Disable the principal (`is_active = false`), immediately revoke all sessions/JWTs on `REDIS_AUTH_URL`, and revoke `resource_acls`; content becomes unreachable without being destroyed | 7 days |

An export **never includes another data subject's data**, even when they appear in the same
document — which is exactly why `principals` is separate from document content, and why answers
are recorded per turn rather than per thread.

## 6. Subprocessors

Any external model provider is a subprocessor. Before a provider is enabled for a tenant:

1. A DPA (and a BAA for HIPAA-profile tenants) must be on file.
2. ZDR must be enforced by the gateway — verified by a header-assertion test, not by policy.
3. The provider's data-residency region must be recorded, and the tenant's own region constraint
   respected.
4. The provider is added to a published subprocessor list, with a change-notification commitment.

A provider that cannot meet ZDR is available only to tenants whose profile permits it; the
configuration is per-tenant, not global
([ADR-0005](adr/0005-model-pinning-and-provider-policy.md)).

## 7. Privacy-by-design checklist for new features

Before merging a feature that touches C2/C3 data, answer all six:

1. Does the new store or field have a `tenant_id` and an RLS policy?
2. Is the new field classified in §2, and is its retention stated in §3?
3. Can the tenant erase it through §4 without a manual database session?
4. Does it appear in any log, trace, metric label or error message?
5. Does it cross the provider boundary, and is it masked or redacted first?
6. Can the data subject obtain it through §5?

A "no" to any of these is a blocking review comment.
