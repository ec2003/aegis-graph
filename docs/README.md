# AegisGraph Documentation Index

> **Status:** Design Baseline v1.0 — Sprint 0 Scaffolded · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-30
>
> Sprint 0 scaffolding (`WBS 1.2.3`, `1.2.5`, `1.2.6`) is complete; domain runtime pipelines remain not implemented (see [Roadmap](../README.md#roadmap)).

This directory is the **single entry point** to the AegisGraph documentation suite. Read this
page first. It tells you what each document owns, in what order to read them, and the rules
that keep them from drifting apart.

**AegisGraph** is an enterprise hybrid Graph RAG and agentic analytics platform: it ingests
heterogeneous document batches (PDF, DOCX, XLSX, PPTX, CSV, images) and answers multi-hop
analytical questions across unstructured text, entities, and tabular figures with
sentence-level verifiable provenance and strict tenant isolation.

---

## 1. Document map

Every document has one job. `Owns` is authoritative: if two documents disagree, the one that
owns the fact wins and the other is a defect.

| Doc ID | Document | Type¹ | Owns (authoritative for) | Audience |
| :--- | :--- | :--- | :--- | :--- |
| AG-000 | [AegisGraph.md](AegisGraph.md) | Explanation | Product intent, suite scope, decision register, reading order | Everyone |
| AG-SRS-001 | [SRS.md](SRS.md) | Reference | **What** the system must do: FR/NFR IDs, thresholds, acceptance criteria | Product, QA, eng |
| AG-SYRS-002 | [SyRS.md](SyRS.md) | Reference | **Where** it runs: infrastructure matrix, network boundaries, model registry, DR targets | Platform, SRE, security |
| AG-ARC-003 | [Architecture.md](Architecture.md) | Explanation | **How the parts fit**: component diagram, request flow, lifecycle flow | All engineers |
| AG-TDD-004 | [TDD.md](TDD.md) | Explanation | **How each mechanism works**: ingestion, ER, orchestration, guardrails, CI tiers | Backend, ML |
| AG-API-005 | [API Documentation.md](API%20Documentation.md) | Reference | HTTP/SSE contract, error envelope, status codes | Frontend, integrators |
| AG-SRC-006 | [Source Code Documentation.md](Source%20Code%20Documentation.md) | Reference | Target repository layout, module contracts, runtime config | Contributors |
| AG-DB-007 | [Database Design.md](Database%20Design.md) | Reference | **Schema of record** — every table, index and policy | Backend, data |
| AG-WBS-008 | [WBS.md](WBS.md) | Reference | Delivery plan: epics, work packages, sprints, acceptance | Delivery, PM |

¹ Diátaxis classification: _Explanation_ teaches why; _Reference_ states facts dryly. No
tutorial or how-to exists yet — see [Roadmap gaps](#6-known-documentation-gaps).

### Supporting documents

| Document | Owns |
| :--- | :--- |
| [auth-and-access-control.md](auth-and-access-control.md) | Endpoint RBAC capability matrix, 3-tier document ownership/accessibility rules, hybrid auth & offboarding lifecycle |
| [GLOSSARY.md](GLOSSARY.md) | Every domain term and acronym, defined once |
| [TRACEABILITY.md](TRACEABILITY.md) | FR/NFR ↔ design ↔ WBS ↔ table ↔ endpoint ↔ test matrix |
| [TESTING.md](TESTING.md) | Test strategy, how to run each tier, golden-set schema |
| [OPERATIONS.md](OPERATIONS.md) | Runbooks: deploy, rollback, restore, incident response |
| [THREAT-MODEL.md](THREAT-MODEL.md) | Assets, trust boundaries, STRIDE, prompt-injection catalogue |
| [DATA-PRIVACY.md](DATA-PRIVACY.md) | Data classification, retention, DSAR, crypto-shredding |
| [adr/](adr/README.md) | Architecture Decision Records — every binding decision and its rationale |

---

## 2. Single-source-of-truth matrix

The v1.0 baseline contained four documents that each redefined the data model. That class of
defect is now closed by this table: **the owning document is the only place the fact lives;
every other document links to it.**

| Fact | Home (only place it is defined) |
| :--- | :--- |
| Table DDL, columns, constraints, indexes, RLS policies, status/enum vocabulary | [Database Design.md](Database%20Design.md) |
| Chunk sizing, ER algorithm, degradation ladder, multi-turn & DuckDB mechanics | [TDD.md](TDD.md) §4.2–4.3 |
| Cache key formats, `corpus_epoch` semantics, split Redis Cache/Auth keyspace | [TDD.md](TDD.md) §4.1C |
| Graph node/relationship shapes, per-document ACL traversal predicate | [TDD.md](TDD.md) §4.1B |
| Endpoint RBAC capability matrix, 3-tier Document Accessibility & Ownership lifecycle, auth/audit action map | [auth-and-access-control.md](auth-and-access-control.md) |
| Request/response payloads, SSE event names, error codes | [API Documentation.md](API%20Documentation.md) |
| Env var names and defaults | [.env.example](../.env.example) (summarized in [Source Code Documentation.md](Source%20Code%20Documentation.md) §6.3) |
| Infrastructure sizing, network zones, DR targets | [SyRS.md](SyRS.md) |
| Model pinning policy & executable pins | [ADR-0005](adr/0005-model-pinning-and-provider-policy.md) + [.env.example](../.env.example) |
| Numeric thresholds, release gates, and system acceptance criteria (`AC-FR-*`, `AC-NFR-*`, `AC-NR`) | [SRS.md](SRS.md) §4 & §7.2 |
| Work scope and deliverable-level acceptance | [WBS.md](WBS.md) |
| Test tiers, coverage, golden-set schema, and local test commands | [TESTING.md](TESTING.md) |
| Data classification (`C0`–`C4`), retention, DSAR, erasure & crypto-shredding | [DATA-PRIVACY.md](DATA-PRIVACY.md) |
| Security invariants (`I-1`–`I-10`), assets, trust boundaries, and STRIDE threats | [SECURITY.md](../SECURITY.md), [THREAT-MODEL.md](THREAT-MODEL.md) |
| SLO alerts, deploy/rollback, DR restore, and incident runbooks | [OPERATIONS.md](OPERATIONS.md) |
| Four observability planes, W3C `trace_id`, and fail-closed redaction/audit | [ADR-0011](adr/0011-observability-logging-and-trace-correlation.md), [TDD.md](TDD.md) §4.5 |
| Frontend SPA stack (`apps/web/`) and UI E2E/accessibility verification | [ADR-0014](adr/0014-frontend-spa-architecture.md) |
| Ubiquitous domain terminology and acronyms | [GLOSSARY.md](GLOSSARY.md) |
| The _why_ behind a binding technical choice | [adr/](adr/README.md) |

> **Rule:** never restate a fact owned by another document. Link to it. If you need a
> one-line gloss for readability, mark it `(see <link>)` and keep it under one line.

---

## 3. Reading order by role

| You are | Read in this order |
| :--- | :--- |
| **New to the product** | [AegisGraph.md](AegisGraph.md) → [GLOSSARY.md](GLOSSARY.md) → [SRS.md](SRS.md) §1.1 → [Architecture.md](Architecture.md) |
| **Frontend engineer** | [SRS.md](SRS.md) FR-05/FR-06/FR-09 → [ADR-0014](adr/0014-frontend-spa-architecture.md) → [auth-and-access-control.md](auth-and-access-control.md) → [API Documentation.md](API%20Documentation.md) → [Database Design.md](Database%20Design.md) §9 |
| **Backend engineer** | [Architecture.md](Architecture.md) → [auth-and-access-control.md](auth-and-access-control.md) → [TDD.md](TDD.md) → [Database Design.md](Database%20Design.md) → [Source Code Documentation.md](Source%20Code%20Documentation.md) |
| **ML / retrieval engineer** | [TDD.md](TDD.md) §4.2–4.3 → [SRS.md](SRS.md) NFR-02 → [TESTING.md](TESTING.md) → [WBS.md](WBS.md) (`2.0`–`5.0`) |
| **Platform / SRE** | [SyRS.md](SyRS.md) → [OPERATIONS.md](OPERATIONS.md) → [Architecture.md](Architecture.md) §3.1 |
| **Security / compliance** | [auth-and-access-control.md](auth-and-access-control.md) → [THREAT-MODEL.md](THREAT-MODEL.md) → [DATA-PRIVACY.md](DATA-PRIVACY.md) → [SRS.md](SRS.md) FR-08/FR-09/NFR-03/NFR-06 → [SECURITY.md](../SECURITY.md) |
| **Delivery / PM** | [WBS.md](WBS.md) → [TRACEABILITY.md](TRACEABILITY.md) → [SRS.md](SRS.md) |

---

## 4. Documentation conventions

These rules are enforced by `scripts/check-docs.ps1` in CI where marked **[checked]**.

1. **[checked] Document-control banner & naming.** Every `docs/*.md` document starts with
   `**Status:**`, `**Owner:**`, and `**Last reviewed:**` (and ADRs carry `- **Status:**`). New
   files under `docs/` must use kebab-case with no spaces (grandfathered spaced filenames are
   allowlisted). A change to normative content must update `Last reviewed`.
2. **[checked] No leaked escapes.** Write `document_id`, never the backslash-escaped form that
   a Markdown-to-Markdown converter produces (checked outside code fences and inline code spans
   across root, `docs/`, and `docs/adr/`).
3. **[checked] Balanced fenced code blocks with language tags.** Every code block in `docs/`
   and `docs/adr/` is balanced and carries a language tag (`sql`, `json`, `plaintext`, `mermaid`,
   `bash`, `text`, `markdown`).
4. **[checked] Working relative links & `#anchor` targets.** Every relative file link and
   `#anchor` fragment across root `*.md`, `docs/*.md`, and `docs/adr/*.md` must resolve. For
   grandfathered spaced filenames, percent-encode spaces (`Database%20Design.md`).
5. **[checked] Index coverage.** Every `docs/*.md` file is listed in §1 of this file, and every
   `docs/adr/NNNN-*.md` file is listed in [adr/README.md](adr/README.md).
6. **[checked] Single schema of record (`ADR-0003`).** `CREATE TABLE` is permitted only inside
   [Database Design.md](Database%20Design.md).
7. **[checked] Two-way environment contract parity.** Every variable defined in
   [.env.example](../.env.example) is documented in
   [Source Code Documentation.md](Source%20Code%20Documentation.md) §6.3, and every variable
   listed in §6.3 exists in [.env.example](../.env.example).
8. **No duplicate facts.** See the ownership matrix in §2. Cross-link instead of restating.
9. **No conversational text.** Documents are specifications. Do not ship session transcripts,
   unanswered questions as body prose, or references to UI artifacts that do not exist in
   this repository. Open questions live in [adr/](adr/README.md) with an owner and a date.
10. **Diagrams are Mermaid and must parse.** Prefer `<br/>` inside labels over `\n`.
11. **Numbers carry units and a verification method.** "P95 < 2.0 s" is a requirement;
    "fast" is not.

### Validating the suite

```bash
pwsh -File scripts/check-docs.ps1
```

Runs offline with the PowerShell standard library only and fails the build on any of the seven
checked rules above. It runs on every change under `docs/`, `*.md`, or `.env.example` via
[.github/workflows/docs.yml](../.github/workflows/docs.yml).

---

## 5. Change control

| Change | Required |
| :--- | :--- |
| Typo, formatting, link fix | PR, no review requirement beyond CI |
| Any normative change (requirement, threshold, schema, endpoint, decision) | PR + review by the owning document's reviewer + a `CHANGELOG.md` entry |
| New binding technical decision | A new ADR in [adr/](adr/README.md); supersede, never silently rewrite |
| Renaming or moving a document | Update §1 and §2 here in the same commit; leave a redirect note in the old page |

Document status values:

- **Design Baseline** — reviewed, agreed, not implemented.
- **Implemented** — code exists and matches the document (set the review date at merge).
- **Superseded** — replaced by a newer document or ADR; link to the replacement.
- **Draft** — under review, not binding.

---

## 6. Known documentation gaps

Tracked openly so they are not mistaken for completeness:

| Gap | Why it matters | Owner |
| :--- | :--- | :--- |
| No **tutorial** or **quick start** | Diátaxis requires a learning path; deferred until the first vertical slice runs | Eng, at first vertical slice |
| **Detailed UI/UX wireframes** | Frontend stack and Playwright/axe tier are fixed by [ADR-0014](adr/0014-frontend-spa-architecture.md); high-fidelity screen wireframes (Auth, Upload/Sharing, `UI-01`–`UI-06`, Admin Console) need sign-off before Sprint 6 | Frontend |
| **Cost model** | NFR-05 caps spend and `eval_runs.total_cost_usd` logs it; `$/query` target model still needed (`1.1.2`) | Product/FinOps |

_Closed in Sprint 0 (`WBS 1.2.6`):_ machine-readable [../openapi.yaml](../openapi.yaml),
[../ontology.yaml](../ontology.yaml), and the [../prompts/README.md](../prompts/README.md)
YAML-to-Langfuse sync contract (`prompts/sync.py`).

---

## 7. Related repository documents

- [../README.md](../README.md) — project front door, status, and local setup
- [../CONTRIBUTING.md](../CONTRIBUTING.md) — branch, commit, review and definition of done
- [../SECURITY.md](../SECURITY.md) — vulnerability disclosure and security invariants
- [../CHANGELOG.md](../CHANGELOG.md) — released changes
- [../CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) — community expectations
- [../.env.example](../.env.example) — the environment contract in executable form

