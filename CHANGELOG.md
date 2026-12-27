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

- **WBS v1.1 scope completions (`docs/WBS.md`)**: added seven Level-3 work packages (`1.2.5` monorepo `uv` workspace scaffolding/split containers/Tier 1–2 CI, `1.2.6` DoR prerequisite contracts, `1.2.7` `ADR-0011` structured logging/W3C `trace_id`/fail-closed redaction & audit core, `2.2.6` runtime Layers 2–4 caching, `3.2.5` v1 sandboxed DuckDB SQL analytics engine, `6.1.4` core Auth/`SecurityContext`/ingestion/governance APIs, and `6.2.4` GDPR/SOC 2 compliance lifecycle, WAL PITR DR drills & network hardening), deliverable-level acceptance criteria on all 54 v1 work packages, and a dedicated **Deferred / Post-v1 Backlog** (`3.2.4` microVM Python sandbox and air-gap tenant profile).
- **Full requirement traceability (`docs/TRACEABILITY.md`) & glossary terms (`docs/GLOSSARY.md`)**: added `Work packages` coverage plus `NFR-07`/`NFR-08` to §2, added `NR-01`–`NR-05` and `UI-01`–`UI-06` tables so all 54/54 v1 WBS work packages trace with zero orphans, and added `NR / UI` and `LLMGateway` to `docs/GLOSSARY.md`.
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
