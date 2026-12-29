# Changelog

All notable changes to this project are documented here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

**Two version numbers, deliberately:**

- **Package version** (`pyproject.toml`, semantic, starts at `0.1.0`) tracks released software.
- **Documentation baseline** (`Design Baseline v1.0`) tracks the specification revision. The
  suite is at `v1.0` while the package is `0.1.0` because the specification precedes the code.

---

## [Unreleased]

### Added

- **Agent operational contract & canonical GitHub Flow workflow (`AGENTS.md`, `CONTRIBUTING.md`, `.github/pull_request_template.md`)**: compacted `AGENTS.md` to a lean pointer-first contract with tiered agent autonomy (sensitive vs. routine push/PR boundaries), codified GitHub Flow branching, unpushed-rebase vs. pushed-merge syncing, scoped staging, `uv.lock` rules, squash-and-merge PR policy, and SemVer releases in `CONTRIBUTING.md` §3–§4, and added `.github/pull_request_template.md`.
- **Pass 2 adversarial audit hardening (42-table DDL, auth/ACL/PII/cache/runtime, CI parity, and re-sequenced WBS)**:
  - **Database & DSAR (`docs/Database Design.md`, `docs/DATA-PRIVACY.md`):** fixed all 13 composite `(tenant_id, id)` FKs to PostgreSQL 15+ column-scoped `ON DELETE SET NULL (<col>)`; added explicit `outbox_relay_access` RLS policies for `aegis_outbox_relay`, `BEFORE TRUNCATE` protection on `security_audit_logs`, `dsar_jobs` (42nd table / 41st tenant-scoped RLS table), `tenant_settings.{pii_hmac_key_ciphertext,locale,corpus_epoch}`, `document_versions.reindex_of_version_id` & `pending_acl_review`, `auth_sessions.client_mode`, `resource_acls.expiry_processed_at` + deny-only section ACL CHECK, unique `batches` idempotency + `request_sha256`, `evidence_items.{section_id,source_document_ids,asset_id,created_at}`, `golden_eval_cases.{expected_missing_facts,expected_conflict}`, `CASE`-guarded `document_chunks.search_tsv`, nullable `user_invitations.email` for GDPR erasure, 3-scope (`document`/`user`/`tenant`) post-PITR erasure manifest, and reclassified `pii_vault_token_refs` (C3) / `artifact_cache_refs` (C2).
  - **Auth, API & Access Control (`docs/auth-and-access-control.md`, `docs/API Documentation.md`):** added `auth:revoked:sid:{sid}` and `auth:revoked:tenant:{tenant_id}` with `>= 3600 s` revocation TTLs (eliminating 1-hour break-glass JWT resurrection), excluded break-glass from `LAST_ADMIN_PROTECTED` & standard `/v1/auth/login`, clamped break-glass `exp <= break_glass_expires_at`, bound `/v1/auth/refresh` to `auth_sessions.client_mode`, added section-deny `v2` carry-over gate (`409 SECTION_DENY_REVIEW_REQUIRED`) & raw PDF `/download` block (`403 SECTION_DENY_DOWNLOAD_BLOCKED`), added `GET /v1/documents/{id}/download|assets|sections`, `POST /v1/documents/{id}/restore`, `GET /v1/admin/feedback|settings|usage|dsar/jobs/{job_id}`, `/v1/admin/glossaries` CRUD, `claim_id` on SSE `event: answer`, and restricted HTTP DSAR erase to `document | user` (`aegis-admin tenant erase` for tenant offboarding).
  - **Runtime, ML Inference, Redis & Neo4j (`docs/Architecture.md`, `docs/TDD.md`, `docs/SyRS.md`, `docs/Source Code Documentation.md`, `.env.example`, `docs/adr/`):** moved Presidio query PII masking **before** coreference rewriting (`I-8`), standardized `rag-ml-inference` FastAPI HTTP/JSON fail-closed/fallback semantics and single-owner NER, switched `REDIS_URL` to `volatile-lru` with PG-seeded `corpus_epoch` & pre-retrieval `retrieval_epoch` binding, added per-tenant Neo4j vector indexes (`passage_vec_<tenant_short_id>`), expanded `:RELATES_TO` key to `(source, target, relation_type, document_id, section_id, valid_from)` + provenance IDs, moved `:CommunitySummary` builds to async Celery `queue_fast` with `$denied_doc_ids` filtering, split `rag-worker-ingest`/`rag-worker-outbox`/`quarantine-clamav` egress & `Settings` classes, gated Layer 4 hits & `evidence_trace` through `OutputSanitizer`, and added `EVAL_JUDGE_MODEL`/`PRESIDIO_SPACY_MODEL`/`ML_INFERENCE_PORT`/`ACL_EXPIRY_POLL_INTERVAL_SECONDS`/`EMAIL_WEBHOOK_*`/`SMTP_USE_TLS`/`EMBEDDING_*` while removing vestigial `JWT_ISSUER`/`JWT_AUDIENCE`/`JWT_JWKS_URL`.
  - **WBS, Testing, Security, Ops & Two-Way CI Gate (`docs/WBS.md`, `docs/SRS.md`, `docs/TRACEABILITY.md`, `docs/GLOSSARY.md`, `docs/THREAT-MODEL.md`, `docs/OPERATIONS.md`, `docs/TESTING.md`, `scripts/check-docs.ps1`, `.github/workflows/docs.yml`):** re-sequenced the 8-sprint WBS to eliminate all forward sprint dependencies (`4.2.1` `rag-ml-inference` in Sprint 1; checkpoints, UUID citations, and sanitizer before Sprint 5 Q&A/DSAR/Ragas), expanded `THREAT-MODEL.md` (`I-8`, `rag-ml-inference`, SPA), `OPERATIONS.md` (`rag-ml-inference`/`web-spa` deploy/rollback & §6 runbooks), and `TESTING.md` (5 tiers, `NFR-05` & `rag-ml-inference` coverage), triggered `.github/workflows/docs.yml` on `.env.example`, and upgraded `scripts/check-docs.ps1` Check 7 to two-way `.env.example ↔ Source Code Documentation.md §6.3` parity.

- **Architecture Decision Records `0013` and `0014`** (`docs/adr/0013-synchronous-ml-inference-and-auth-redis-topology.md`, `docs/adr/0014-frontend-spa-architecture.md`): introduces the dedicated stateless internal `rag-ml-inference` service (hosting DeBERTa NLI, `bge-reranker-v2-m3`, and Presidio NER so `rag-api` stays ~300 MB / zero ML weights), splits persistent `noeviction` auth-state Redis (`REDIS_AUTH_URL`) from ephemeral LRU cache Redis (`REDIS_URL`) with cold-start revocation recovery and an explicit ADR-0001/0002 carve-out, specifies per-document Neo4j `:RELATES_TO` ACL edges + passage-backed `:Entity` visibility, keys Layer 2/4 caches on `(tenant_id, effective_principal_scope_hash, corpus_epoch)` after coreference rewrite and PII masking, adopts BM25-safe `PII_<TYPE>_<hash8>` vault tokens + `pii_vault_token_refs` / `artifact_cache_refs` + dedicated platform `AUDIT_KMS_KEY_ID` for WORM `security_audit_logs`, standardizes exchange-only API JWTs, dedicated `POST /v1/auth/break-glass/login` with `break_glass_expires_at`, `HttpOnly`-only browser cookie mode, pluggable transactional email adapter (`packages/core/notifications/email.py`), and the React 19 + TypeScript + Vite SPA (`apps/web/`) with Playwright + `axe-core` WCAG 2.1 AA UI E2E testing.
- **Identity, authentication, roles & document access governance (`docs/adr/0012-identity-authentication-and-access-control.md`, `docs/auth-and-access-control.md`)**: specifies hybrid per-tenant authentication (`local_only` / `hybrid` / `oidc_only`), Argon2id password policy and anti-enumeration lockout, asymmetric 15-minute access JWTs with rotating hashed refresh tokens and family-wide reuse detection, immediate fail-closed Redis revocation on logout/deactivation/role change, routing-prefixed opaque pre-auth tokens preserving zero `BYPASSRLS` in `rag-api`, invite-only registration and out-of-band `aegis-admin` initial `tenant_admin` bootstrap/break-glass recovery, three canonical Tenant Roles (`tenant_admin`, `analyst`, `viewer`) with last-admin protection plus tenant-managed ACL Groups, transferable Document Ownership (`owner_principal_id`) + immutable creator (`created_by_principal_id`), 3-tier Document Accessibility (`private` default / `restricted` / `tenant` via Neo4j `tenant:<tenant_id>:all_users` projection), `read`/`write`/`admin` document ACLs (`read`-only section ACLs), unconditional explicit-deny, and zero silent `tenant_admin` read bypass.
- **Auth, ownership & audit-remediation schema, API, requirements & test contracts**: added RLS-protected PostgreSQL tables (`local_credentials`, `auth_sessions`, `user_invitations`, `password_reset_tokens`, `tenant_auth_providers`, `pii_vault_token_refs`, `artifact_cache_refs`, `tenant_glossaries`), composite `(tenant_id, id)` FKs, `tenants.status`, `break_glass_expires_at`, `qa_turns.degradation_tier`, `evidence_items.nli_score`, `security_audit_logs` target/detail columns + `REVOKE UPDATE, DELETE`, and hot-query/upsert indexes in `docs/Database Design.md`; added `/v1/auth/*` (including `/v1/auth/break-glass/login`), `GET /v1/documents/{id}`, `/v1/documents/{id}/accessibility|owner|acls`, `PATCH /v1/admin/feedback/{id}`, and `/v1/admin/invitations|users|groups|documents|auth-provider|audit-logs` endpoints plus RFC 9457 error codes in `docs/API Documentation.md`; added `FR-09`, `NR-06`, `AC-FR-09`, and `AC-NFR-01`–`AC-NFR-08` in `docs/SRS.md` and `docs/TRACEABILITY.md` (covering all 56/56 v1 WBS work packages with zero orphans); updated `docs/Source Code Documentation.md`, `.env.example`, `docs/OPERATIONS.md`, `docs/THREAT-MODEL.md`, `docs/DATA-PRIVACY.md` (all 41 tables classified), `docs/TESTING.md` (expanded Tier-2 triggers, `neo4j_acl.py` 100% branch coverage, UI E2E/axe), and `docs/GLOSSARY.md`.
- **Hardened documentation integrity gate (`scripts/check-docs.ps1`)**: expanded offline PowerShell validation to 7 checks covering root `*.md`, `docs/*.md`, and `docs/adr/*.md` (escaped Markdown outside fences/inline code, balanced fences with language tags, relative file links + `#anchor` targets, `docs/` + `docs/adr/` index coverage, control banners + kebab-case filename enforcement, `ADR-0003` single `CREATE TABLE` file rule, and 100% `.env.example` ↔ `Source Code Documentation.md` parity).
- **WBS v1.1 scope completions & dependency fixes (`docs/WBS.md`)**: expanded to 56 dependency-ordered v1 work packages across Sprints 0–7 (splitting `2.2.7` Neo4j per-doc ACL projection + expiry sweeper and `6.1.5` lifecycle/ER/DSAR governance APIs into Sprint 2, moving `5.2.1` trajectory persistence to Sprint 3, and moving end-user feedback + Auth/Upload/Sharing UI into `6.1.2`) plus a dedicated **Deferred / Post-v1 Backlog** (`3.2.4` microVM Python sandbox, air-gap packaging, and local TOTP MFA).
- **Architecture Decision Record `0011`** (`docs/adr/0011-observability-logging-and-trace-correlation.md`): defines four canonical observability planes in `docs/GLOSSARY.md` (**Application Log**, **Security Audit Record**, **Agent Trajectory**, **Telemetry Trace**), unifies `trace_id` to W3C Trace Context 32-hex across HTTP/SSE/logs/audit/Celery/outbox/OTel/Langfuse, specifies `structlog` + `stdlib` `stdout`-only JSON logging, shared fail-closed C2/C3 redaction (`packages/core/observability/`), fail-closed tenant-RLS `security_audit_logs` vs. fail-open async telemetry export, and Tier-1/Tier-2 observability test suites in `docs/TESTING.md`.
- **Observability contracts & schema additions**: nullable `trace_id TEXT` column on `transactional_outbox` (`docs/Database Design.md`), `LOG_FORMAT`, `LOG_TRUST_TRACEPARENT`, and `LOG_REDACTION_STRICT` in `.env.example` and `docs/Source Code Documentation.md` §6.3, `packages/core/observability/` + `apps/api/middleware.py` in §6.1–6.2, `C4 — Derived sensitive / Restricted Audit` classification for `security_audit_logs`, and 30-day Application Log retention in `docs/DATA-PRIVACY.md` §2–3.
- **Architecture Decision Records `0008`–`0010`** closing gaps found in the v1.0 baseline review:
  principal-based Neo4j ACL projection (`allowed_principals`/`denied_principals`) and keyed
  `HMAC-SHA256` PII vault (`0008`), SQL/table citation FK locking plus two-tier 30-day
  soft-delete grace and GDPR tombstoning (`0009`), and DuckDB bounded `TEMP TABLE` isolation with
  v1 Python sandbox deferral (`0010`).
- **Schema completions in `docs/Database Design.md`**: `tenant_settings`, `entity_relations`,
  `entity_merge_candidates`, `pii_vault_mappings`, parent-child `document_chunks` columns,
  global UUID `evidence_items` + `table_id` support in `claim_citations`, `eval_runs`
  `factual_correctness_avg` / `total_cost_usd`, and RLS coverage across all tenant-scoped tables.
- **API & operational contracts**: v2 upload on `POST /v1/documents/presign`, missing feedback,
  re-index, session, ACL, entity-review, and DSAR endpoints in `docs/API Documentation.md`;
  tenant-scoped Redis Stream (`300 s` TTL) for SSE `Last-Event-ID` resume; restored WBS `4.2.2`
  and `4.2.3`.

### Changed

- **Replaced legacy `allowed_roles` on `POST /v1/documents/presign`** with `accessibility` (default `"private"`) and `initial_grants[]` in `docs/API Documentation.md` §5.4, moved document ACL mutations to `/v1/documents/{document_id}/acls` (keeping `GET /v1/admin/acls` and metadata-only `GET /v1/admin/documents` for `tenant_admin`), aligned `SECURITY.md` invariants I-1/I-2/I-3, `docs/Architecture.md`, `docs/TDD.md`, and `docs/WBS.md` (`1.2.4`, `2.2.3`, `6.1.3`, `6.1.4`, plus deferred local TOTP MFA).
- **Rebalanced WBS delivery cadence & specification alignment (`docs/WBS.md`, `README.md`, `docs/README.md`, `docs/adr/0011-observability-logging-and-trace-correlation.md`)**: standardized `docs/WBS.md` on Levels 0–3, resolved ADR-0001/0004/0005/0010/0011 and ubiquitous-language contradictions, unscheduled deferred `3.2.4` from Sprint 3, re-sequenced delivery into a dependency-valid 8-sprint cadence (`Sprint 0` + `Sprints 1–7`), aligned squad roles with `docs/README.md` §3, clarified system (`SRS.md` §7.2) vs. deliverable (`WBS.md`) acceptance ownership, and synchronized `README.md` Roadmap and `ADR-0011` `Affects:`.
- Replaced Langfuse-owned `trace_id` (`lf_trace_...`) with canonical W3C 32-hex `trace_id` + `X-Trace-Id`/`traceparent` response headers in `docs/API Documentation.md` §5.1–5.5; fixed `security_audit_logs` invariant reference (`I-7` → `I-9`) in `docs/Database Design.md` §7.
- Unified `routed_intent` / `mode` routing taxonomy, ingestion status `CHECK` constraints
  (`quarantine_passed` vs security-rejected `quarantined`, `draft` on `documents`), `doc_type`
  allowlist, `NEO4J_USER`/`NEO4J_PASSWORD` env contract, and `uv` workspace layout (`apps/api`,
  `apps/worker`, `packages/core`).
- Removed `422 CONFLICT_UNRESOLVED` (`?resolve=`) in favour of inline dated conflict surfacing;
  added `422 TABLE_TOO_LARGE` for DuckDB memory-cap overflow.
- Scoped `artifact_cache` by `tenant_id` with RLS, and aligned `SRS.md` NFR-02 gates with
  `factual_correctness >= 0.80` and `multi_hop_recall >= 0.85`.

---

## [0.1.0] — 2026-12-07 — Documentation baseline v1.0

The first commit of the specification suite: nine design documents, seven architecture decision
records, and the supporting reference documents. **No functional code.**

### Added

- **Specification suite** in `docs/`: SRS, SyRS, Architecture, TDD, API Documentation,
  Source Code Documentation, Database Design, WBS, and a cover/decision register.
- **Supporting documents**: documentation index with a single-source-of-truth matrix, glossary,
  requirements traceability matrix, test strategy, operations runbook, threat model, and
  data-privacy policy.
- **Architecture Decision Records** `0001`–`0007`, closing the four architectural questions the
  baseline had left open: store ownership, queue technology, schema of record, graph indexing,
  model pinning, deployment target, and compliance baseline.
- **Repository hygiene**: `README.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`,
  `CHANGELOG.md`, `.env.example`, `.gitattributes`, `.editorconfig`, `.markdownlint.json`.
- **Documentation CI** `.github/workflows/docs.yml`: runs the integrity gate on every change
  under `docs/`.
- **Documentation gate** `scripts/check-docs.ps1`: fails on leaked Markdown escapes, unbalanced
  code fences, broken relative links, a document missing from the index, or a missing
  document-control banner.

### Fixed

- **Corrupted Markdown in `docs/Database Design.md`** — 644 leaked `\_` escapes, 24 leaked `\--`
  and one `\&`; the entire 25 KB DDL also had **zero code fences**, so it was unhighlighted and
  not copy-pasteable. De-escaped and the eight DDL blocks are now fenced `sql`.
- **Corrupted Markdown in `docs/WBS.md`** — nine leaked `\&` escapes plus collapsed `\\+`
  sequences.
- **Corrupted Mermaid in `docs/Architecture.md`** — lost line breaks glued node labels
  (`MinIOnRaw`, `Valkeyncorpus_epoch`, `Neo4j 5nVector`, `Transaction:nUpdate`) and misspelled
  store names; all three diagrams now use explicit `<br/>` breaks and correct labels.
- **Two conflicting schemas of record.** `TDD.md` §4.1A and `Database Design.md` defined
  incompatible `documents` tables. Resolved by
  [ADR-0003](docs/adr/0003-schema-of-record.md): `Database Design.md` is the only place DDL
  lives.
- **Three conflicting access-control models** (`allowed_roles TEXT[]` vs principals/ACLs vs
  `role_hash`) collapsed into one authoritative model with `allowed_roles` demoted to a
  documented Neo4j projection.
- **Two conflicting graph implementations** resolved by
  [ADR-0001](docs/adr/0001-hybrid-multi-store-architecture.md).
- **Two conflicting cache-invalidation designs** (`corpus_epoch` vs `is_active`/`sync_status`)
  resolved in favour of `corpus_epoch`, with `sync_status` kept as vector-store sync state.
- **Self-contradiction in `SyRS.md` §2.3** — it banned floating model aliases and then
  specified one ("Frontier reasoning model"). Resolved by
  [ADR-0005](docs/adr/0005-model-pinning-and-provider-policy.md).
- **`API Documentation.md` §5.4** claimed RFC 9457 alignment while emitting a non-conforming
  envelope; the endpoint list also double-prefixed `/v1`. Both corrected.
- **`pyproject.toml`** description replaced the scaffolder placeholder.

### Removed

- Unresolved architectural questions from the cover page (moved to ADRs).
- Conversational artefacts from `WBS.md` ("because you have not yet locked timeline…") and a
  reference to an interactive WBS explorer that does not exist in this repository.
- A stray `****` artefact at the top of `SRS.md`.

---

## Versioning policy

| Change | Version bump |
| :--- | :--- |
| Breaking API, schema, or documented behaviour change | MAJOR |
| Backward-compatible capability | MINOR |
| Documentation correction, typo, link, internal refactor | PATCH |

A schema migration that is not backward compatible is a MAJOR change and requires the
expand/contract procedure in [docs/OPERATIONS.md](docs/OPERATIONS.md).
