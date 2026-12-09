# Contributing to AegisGraph

Thanks for contributing. This project is currently at the **design-baseline** stage: the
documents in [`docs/`](docs/README.md) are the deliverable, and the first engineering work is
scaffolding the target layout described in
[`docs/Source Code Documentation.md`](docs/Source%20Code%20Documentation.md) §6.1.

Read [`docs/README.md`](docs/README.md) before your first change — it holds the index, the
single-source-of-truth matrix, and the documentation conventions.

---

## 1. Definition of Ready

A work item can be *started* only when it has:

1. A requirement or work-package ID (`FR-05`, `WBS 3.2.2`) traceable in
   [`docs/TRACEABILITY.md`](docs/TRACEABILITY.md).
2. Explicit acceptance criteria that are observable from outside the process.
3. A named owner and a linked ADR if it makes a binding technical choice.
4. No unresolved blocking question — open questions go to `docs/adr/` first, not into the sprint.

## 2. Definition of Done

A work item is *done* only when:

1. Code is merged, with tests at the tier the change warrants (see §5).
2. The owning document is updated **in the same PR** — a behaviour change and its
   specification never land separately.
3. `CHANGELOG.md` has an entry under `Unreleased` if the change is user-visible or normative.
4. `pwsh -File scripts/check-docs.ps1` passes.
5. Any new binding decision has an ADR, and the ADR index table is updated.
6. No new secret, credential or customer data appears in a diff, a fixture, or a cassette.

---

## 3. Branching and commits

| Branch | Purpose |
| :--- | :--- |
| `main` | Always releasable. Protected. |
| `feat/<short-slug>` | Feature work |
| `fix/<short-slug>` | Defect repair |
| `docs/<short-slug>` | Documentation-only |
| `chore/<short-slug>` | Tooling, deps, CI |

Commits follow **Conventional Commits**:

```plaintext
<type>(<scope>): <imperative summary>

<body: why, not what>

Refs: FR-05, WBS 3.2.2
```

Types: `feat`, `fix`, `docs`, `refactor`, `test`, `perf`, `build`, `ci`, `chore`, `revert`.
Scopes mirror the target layout: `api`, `worker`, `core`, `agent`, `retrievers`, `cache`,
`security`, `db`, `docs`.

Rules:

- One logical change per commit. A schema change and its DDL doc edit are one commit.
- Never commit generated artefacts, model weights, `.env` files, or traces containing prompts.
- Sign your commits if you can.

---

## 4. Pull requests

Every PR must contain:

- **What and why** — link the requirement/work-package ID.
- **Blast radius** — which documents, tables, endpoints and queues are touched.
- **Verification** — what you ran, and the observed result. "Tests pass" is not evidence; the
  command and its output is.
- **Documentation impact** — which document you changed, or an explicit `no doc impact` with a
  reason.

Review checklist for the reviewer:

1. Does the change match its requirement, and is the requirement still unambiguous?
2. Is any fact restated that another document already owns? (See the ownership matrix.)
3. Does the change weaken a security invariant in [`SECURITY.md`](SECURITY.md)?
4. Are thresholds still numeric and verifiable, or has a number drifted into prose?
5. Is there a test that fails if this change is reverted?

A PR that changes behaviour without changing its document is rejected.

---

## 5. Test tiers

The four tiers are specified in [`docs/TDD.md`](docs/TDD.md) §4.4 and operationalised in
[`docs/TESTING.md`](docs/TESTING.md). Summary of what a PR must satisfy:

| Tier | Trigger | Budget |
| :--- | :--- | :--- |
| 1 — unit + docs + lint + vuln scan | every PR | < 2 min |
| 2 — Testcontainers integration (Postgres RLS, Neo4j ACL, Redis, MinIO) | backend/worker changes | ~4 min |
| 3 — stratified Ragas smoke (20 questions, pinned judge) | prompts, agent, retrievers, parsers | ~4 min |
| 4 — full golden set, red-team corpus, load test | nightly | unbounded |

A change that lowers `faithfulness`, `citation_precision`, `factual_correctness` or `multi_hop_recall` below the
[`SRS.md`](docs/SRS.md) NFR-02 thresholds cannot merge.

---

## 6. Documentation changes

Documentation is a first-class deliverable and is machine-checked:

1. Every document keeps its control banner; update `Last reviewed` on any normative change.
2. Never restate a fact owned by another document — link to it.
3. No conversational text, no unanswered questions as body prose, no references to artefacts
   that do not exist in this repository.
4. Code blocks are fenced with a language tag; diagrams are Mermaid and must parse.
5. Filenames are kebab-case with no spaces; existing spaced filenames are grandfathered and
   must be percent-encoded in links.
6. Never leak Markdown escapes (`document\_id`) — this corrupted 668 occurrences in the v1.0
   baseline.

Run the gate before pushing:

```bash
pwsh -File scripts/check-docs.ps1
```

## 7. Vendored agent skills

`.agents/skills/` contains third-party agent skills pinned by `skills-lock.json`. They are
tooling, not project documentation: do not edit them by hand and do not cite them from
`docs/`. To change one, update its source and the lock file together.

## 8. License

Contributions are accepted under [Apache-2.0](LICENSE). By submitting a pull request you
confirm you have the right to license the contribution under those terms.
