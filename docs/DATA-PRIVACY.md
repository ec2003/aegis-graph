# Data Privacy & Retention

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Security · **Last reviewed:** 2026-12-13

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

| Class | Examples | Stores | Handling |
| :--- | :--- | :--- | :--- |
| **C0 — Public** | Product docs, this repository | Git | Unrestricted |
| **C1 — Internal** | Aggregate metrics, cost data, model pins, Application Logs (`tenant_id` + W3C `trace_id` only) | Langfuse, metrics, cluster log store (`stdout`) | No tenant content or user identifiers; access-logged |
| **C2 — Confidential** | Tenant document text, chunks, embeddings, graph nodes | S3, PostgreSQL, Neo4j, Redis | Tenant-scoped; encrypted at rest; never logged |
| **C3 — Restricted** | PII spans, the PII vault mapping, credentials, JWT signing keys | PostgreSQL (encrypted), secret manager | Encrypted; named-role access; never exported |
| **C4 — Derived sensitive / Restricted Audit** | Answer text and citations (`qa_turns`, `answer_claims`, `claim_citations`); authenticated security audit trail (`security_audit_logs`, including `executed_sql` and `client_ip`) | PostgreSQL (RLS), encrypted WORM bucket (`security_audit_logs`) | Treated as C2 for retention, C3 for export; `security_audit_logs` keeps masked tokens for PII-vault tenants and is never mirrored to Application Logs |

**Rule:** anything in C2 or above — as well as `user_principal_id`, `external_idp_id`, raw filenames, SQL literals, and client IPs — is never written to an Application Log, a Telemetry Trace, an error message, a test fixture or a Git commit. Application Logs and Langfuse/OTel traces pass through the shared fail-closed redactor before emission ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)).

## 3. Retention schedule

| Data | Retention | Mechanism | Basis |
| :--- | :--- | :--- | :--- |
| Raw uploaded objects | Life of the document, then a 30-day grace | Versioning + lifecycle rule | Tenant instruction |
| Parquet exports | Life of the version | Deleted with the version | Tenant instruction |
| Graph nodes/edges | While referenced by an active version | Reference-counted delete | Derived from C2 |
| Chunks, sections, tables | Life of the version | `ON DELETE CASCADE` from `document_versions` | Derived |
| `qa_turns`, `answer_claims`, `claim_citations` | **7 years** (configurable per tenant in `tenant_settings`) | Monthly partitions; cold storage after 90 days | Audit / dispute defence |
| `agent_trace_steps`, `evidence_items` | 90 days hot, then partition archive | Partition drop | Debugging only |
| LangGraph checkpoints | 30 days (or on session/doc erasure) | `tenant_id` RLS + purge job | Multi-turn resume only |
| `security_audit_logs` | **7 years, append-only** | No `UPDATE`/`DELETE` grant; WORM bucket export | SOC 2 / audit |
| `eval_runs`, `eval_case_results` | 2 years | Standard | Reproducibility |
| Langfuse traces | 30 days, redacted | Provider TTL | Troubleshooting |
| Application Logs | **30 days**, C1 only | `stdout` JSON → cluster log store TTL ([ADR-0011](adr/0011-observability-logging-and-trace-correlation.md)) | Operational diagnostics |
| `pii_vault_mappings` | Life of the document + retention window | KMS-encrypted per tenant (`HMAC-SHA256` tokens); deleted on erasure | Re-identification for display only |
| `artifact_cache` | Life of the version + 30-day soft-delete grace | Tenant-scoped + RLS; purged on GDPR erasure or grace expiry | Anti-DDoS re-upload cache |
| Redis caches | TTL-bound (12–24 h) | Native TTL + `corpus_epoch` | Disposable |

Two retention clocks exist on purpose: **content** follows the tenant's instruction, while
**evidentiary records** (audit, claims) outlive it, because a deleted document may still need to be
defensible. A tenant's erasure request must therefore distinguish "erase the content" from "erase
the record that we answered a question about it" — the second is normally retained under a
legal-obligation basis, and this must be stated in the DPA.

## 4. Erasure: crypto-shredding procedure

Because every tenant has its own KMS key ([ADR-0007](adr/0007-compliance-baseline.md)), erasure
does not require rewriting backups. **Order matters** — destroy the key last, or you lose the
ability to prove what was erased. See [ADR-0009](adr/0009-citation-locking-and-erasure-lifecycle.md)
for the distinction between normal soft-delete (30-day anti-DDoS grace) and formal GDPR erasure.

1. **Confirm scope** in writing: tenant-wide, or a specific `document_id` set.
2. **Snapshot the evidence**: export the matching `security_audit_logs` rows and the document
   manifest. This export is the proof of the action.
3. **Erase content while respecting `ON DELETE RESTRICT`:**
   - **Single-document erasure:** purge S3 objects/Parquet, Neo4j nodes/edges (where `source_version_ids` becomes empty), `artifact_cache` entries, `pii_vault_mappings`, and session LangGraph checkpoints; **tombstone** `document_chunks` (`content_text = '[ERASED]'`, `bbox_jsonb = '[]'`, `search_tsv` cleared, `is_active = FALSE`), `document_sections`, and scrub `claim_citations.quoted_span` / `evidence_items.anchor_quote` in place so the 7-year `ON DELETE RESTRICT` audit chain stays intact without retaining C2 text.
   - **Tenant-wide erasure:** delete in dependency order (`claim_citations` → `answer_claims` → `evidence_items` → `document_chunks` / `document_sections` / `extracted_tables` → `document_versions` → `documents`), purge S3/Neo4j/checkpoints/`pii_vault_mappings`/`artifact_cache`, and then **destroy the tenant KMS key** so every backup copy becomes unrecoverable.
4. **Bump `corpus_epoch`** so every cached answer referencing the content is invalidated.
5. **Record completion** in the audit log with a ticket id, and confirm the deletion to the tenant.

**Verification:** a post-erasure test asserts that a query containing a distinctive erased phrase
returns an abstention, not a citation.

## 5. DSAR (subject access) and export

| Request | Mechanism | SLA |
| :--- | :--- | :--- |
| Access / portability | Export the subject's `qa_turns`, `answer_claims`, `claim_citations` and `user_feedback` as JSON plus the cited document ids | 30 days |
| Rectification | Not applicable to immutable provenance; the tenant corrects the source document and re-ingests it as a new version | — |
| Erasure | §4 | 30 days |
| Restriction | Disable the principal (`is_active = false`) and revoke `resource_acls`; content becomes unreachable without being destroyed | 7 days |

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
