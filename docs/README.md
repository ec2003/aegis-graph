# AegisGraph Documentation Index

> **Status:** Design Baseline v1.0 — NOT IMPLEMENTED · **Owner:** Platform Engineering · **Last reviewed:** 2026-12-07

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

¹ Diátaxis classification: *Explanation* teaches why; *Reference* states facts dryly. No
tutorial or how-to exists yet — see [Roadmap gaps](#6-known-documentation-gaps).

### Supporting documents

| Document | Owns |
| :--- | :--- |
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
| Table DDL, columns, constraints, indexes, RLS policies, status enums | [Database Design.md](Database%20Design.md) |
| Chunk sizing (256-token child / 1,024-token parent), ER algorithm, degradation ladder | [TDD.md](TDD.md) §4.2–4.3 |
| Cache key formats, `corpus_epoch` semantics, Redis keyspace | [TDD.md](TDD.md) §4.1C |
| Graph node/relationship shapes, ACL traversal predicate | [TDD.md](TDD.md) §4.1B |
| Request/response payloads, SSE event names, error codes | [API Documentation.md](API%20Documentation.md) |
| Env var names and defaults | [Source Code Documentation.md](Source%20Code%20Documentation.md) §6.3 + [.env.example](../.env.example) |
| Infrastructure sizing, network zones, model pins, RPO/RTO | [SyRS.md](SyRS.md) |
| Numeric thresholds and release gates | [SRS.md](SRS.md) §1.3 |
| Work scope and acceptance | [WBS.md](WBS.md) |
| The *why* behind a binding technical choice | [adr/](adr/README.md) |

> **Rule:** never restate a fact owned by another document. Link to it. If you need a
> one-line gloss for readability, mark it `(see <link>)` and keep it under one line.

---

## 3. Reading order by role

| You are | Read in this order |
| :--- | :--- |
| **New to the product** | [AegisGraph.md](AegisGraph.md) → [GLOSSARY.md](GLOSSARY.md) → [SRS.md](SRS.md) §1.1 → [Architecture.md](Architecture.md) |
| **Frontend engineer** | [SRS.md](SRS.md) FR-05/FR-06 → [API Documentation.md](API%20Documentation.md) → [Database Design.md](Database%20Design.md) §2 |
| **Backend engineer** | [Architecture.md](Architecture.md) → [TDD.md](TDD.md) → [Database Design.md](Database%20Design.md) → [Source Code Documentation.md](Source%20Code%20Documentation.md) |
| **ML / retrieval engineer** | [TDD.md](TDD.md) §4.2–4.3 → [SRS.md](SRS.md) NFR-02 → [TESTING.md](TESTING.md) → [WBS.md](WBS.md) §3–5 |
| **Platform / SRE** | [SyRS.md](SyRS.md) → [OPERATIONS.md](OPERATIONS.md) → [Architecture.md](Architecture.md) §3.1 |
| **Security / compliance** | [THREAT-MODEL.md](THREAT-MODEL.md) → [DATA-PRIVACY.md](DATA-PRIVACY.md) → [SRS.md](SRS.md) FR-08/NFR-03/NFR-06 → [SECURITY.md](../SECURITY.md) |
| **Delivery / PM** | [WBS.md](WBS.md) → [TRACEABILITY.md](TRACEABILITY.md) → [SRS.md](SRS.md) |

---

## 4. Documentation conventions

These rules are enforced by `scripts/check-docs.ps1` in CI where marked **[checked]**.

1. **[checked] Document-control banner.** Every document starts with the status block used
   throughout this suite: `**Status:**`, `Doc ID`, `Owner`, `Last reviewed:`.
   A change to a document's normative content must update `Last reviewed`.
2. **[checked] No leaked escapes.** Write `document_id`, never the backslash-escaped form that
   a Markdown-to-Markdown converter produces. Escaping of this kind corrupted 668 occurrences
   across two files in the v1.0 baseline.
3. **[checked] Balanced code fences.** Every code block is fenced and carries a language tag
   (`sql`, `json`, `plaintext`, `mermaid`, `bash`).
4. **[checked] Working relative links.** Use `[text](path)` or `[text](path#anchor)`. For
   filenames containing spaces, percent-encode the space (`Database%20Design.md`) — that is
   the portable form and satisfies both GitHub and link checkers. New files must use
   kebab-case and contain no spaces.
5. **[checked] Index coverage.** Every document in `docs/` is listed in §1 of this file.
6. **No duplicate facts.** See the ownership matrix in §2. Cross-link instead of restating.
7. **No conversational text.** Documents are specifications. Do not ship session transcripts,
   unanswered questions as body prose, or references to UI artifacts that do not exist in
   this repository. Open questions live in [adr/](adr/README.md) with an owner and a date.
8. **Diagrams are Mermaid and must parse.** Labels containing literal `n` where a line break
   was intended (a v1.0 defect in [Architecture.md](Architecture.md)) are treated as broken.
   Prefer `<br/>` inside labels over `\n`.
9. **Numbers carry units and a verification method.** "P95 < 2.0 s" is a requirement;
   "fast" is not.

### Validating the suite

```bash
pwsh -File scripts/check-docs.ps1
```

Runs offline with the PowerShell standard library only and fails the build on any of the five
checked rules above. It runs on every change under `docs/` via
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
| No **tutorial** or **quick start** | Diátaxis requires a learning path; today none exists because nothing runs | Eng, at first vertical slice |
| No **UI/UX specification** | FR-05 (bbox highlighter, SQL drawer, subgraph drawer) is a requirement with no design | Frontend |
| No **machine-readable `openapi.yaml`** | API contract is prose; blocks codegen and contract tests | Backend |
| **Eval dataset schema** undocumented | `golden_set_*.jsonl` referenced by TDD §4.4, format undefined | QA/Eval |
| **Ontology versioning** undocumented | `ONTOLOGY_VERSION` gates backfills; the ontology itself has no spec | ML |
| **Prompt registry contract** undocumented | `prompts/` is a layout entry with no versioning or Langfuse sync rule | ML |
| **Cost model** absent | NFR-05 caps spend; there is no $/query or tenant quota model | Product/FinOps |

---

## 7. Related repository documents

- [../README.md](../README.md) — project front door, status, and local setup
- [../CONTRIBUTING.md](../CONTRIBUTING.md) — branch, commit, review and definition of done
- [../SECURITY.md](../SECURITY.md) — vulnerability disclosure and security invariants
- [../CHANGELOG.md](../CHANGELOG.md) — released changes
- [../CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) — community expectations
- [../.env.example](../.env.example) — the environment contract in executable form

