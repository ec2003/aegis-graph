---
trigger: glob
globs: "docs/**, .env.example, *.md"
description: "SSOT documentation ownership, Markdown formatting, CHANGELOG governance, and check-docs gate."
---

# Documentation & Environment Contract Rules

Read [`docs/README.md`](../../docs/README.md) before adding or editing documentation.

- **Single source of truth:** Edit the owning document and link to it from other docs instead of duplicating facts, thresholds, schemas, or env defaults. Only [`docs/Database Design.md`](../../docs/Database%20Design.md) may contain `CREATE TABLE` DDL.
- **Env contract parity:** Keep [`.env.example`](../../.env.example) and [`docs/Source Code Documentation.md`](../../docs/Source%20Code%20Documentation.md) §6.3 in exact two-way parity.
- **Normative specs & ADRs:** Escalate before editing normative specs (`SRS.md`, `SyRS.md`, `TDD.md`, `OPERATIONS.md`, `Database Design.md`, `API Documentation.md`, `auth-and-access-control.md`, `THREAT-MODEL.md`, `DATA-PRIVACY.md`) or `docs/adr/`. Record normative changes in [`CHANGELOG.md`](../../CHANGELOG.md) in the same PR, and record new binding architectural decisions as numbered ADRs under `docs/adr/`.
- **Formatting:** Follow [`.editorconfig`](../../.editorconfig) and [`.markdownlint.json`](../../.markdownlint.json) (`_underscore_` italics, backtick fences with explicit language tags in `docs/` and `docs/adr/`, kebab-case for new files, percent-encoded links for grandfathered spaced filenames).
- **Mandatory gate:** Run `pwsh -File scripts/check-docs.ps1` and verify `check-docs: PASS` before committing doc or `.env.example` changes.
