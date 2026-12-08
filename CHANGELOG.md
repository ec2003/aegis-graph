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

- Nothing yet. The next change is expected to be the repository scaffolding described in
  [docs/WBS.md](docs/WBS.md) §1.2.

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
