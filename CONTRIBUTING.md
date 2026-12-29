# Contributing to AegisGraph

Thanks for contributing. This project is currently at the **design-baseline** stage: the
documents in [`docs/`](docs/README.md) are the deliverable, and the first engineering work is
scaffolding the target layout described in
[`docs/Source Code Documentation.md`](docs/Source%20Code%20Documentation.md) §6.1.

Read [`docs/README.md`](docs/README.md) before your first change — it holds the index, the
single-source-of-truth matrix, and the documentation conventions.

---

## 1. Definition of Ready

A work item can be _started_ only when it has:

1. A requirement or work-package ID (`FR-05`, `WBS 3.2.2`) traceable in
   [`docs/TRACEABILITY.md`](docs/TRACEABILITY.md).
2. Explicit acceptance criteria that are observable from outside the process.
3. A named owner and a linked ADR if it makes a binding technical choice.
4. No unresolved blocking question — open questions go to `docs/adr/` first, not into the sprint.

## 2. Definition of Done

A work item is _done_ only when:

1. Code is merged, with tests at the tier the change warrants (see §5).
2. The owning document is updated **in the same PR** — a behaviour change and its
   specification never land separately.
3. `CHANGELOG.md` has an entry under `Unreleased` if the change is user-visible or normative.
4. `pwsh -File scripts/check-docs.ps1` passes.
5. Any new binding decision has an ADR, and the ADR index table is updated.
6. No new secret, credential or customer data appears in a diff, a fixture, or a cassette.

---

## 3. Git workflow

AegisGraph follows **GitHub Flow** (trunk-based development): `main` is protected and always
releasable. All changes land through short-lived branches and pull requests.

### 3.1 Branching and naming

Cut every branch from an up-to-date `origin/main` (`git fetch origin && git checkout -b <branch> origin/main`):

| Branch | Purpose |
| :--- | :--- |
| `main` | Always releasable. Protected — never commit or push directly. |
| `feat/<short-slug>` | New feature or capability |
| `fix/<short-slug>` | Defect repair |
| `docs/<short-slug>` | Documentation-only changes |
| `chore/<short-slug>` | Tooling, dependencies, CI, housekeeping |
| `refactor/<short-slug>` | Internal restructuring without behaviour change |
| `test/<short-slug>` | Test-only additions or fixes |

### 3.2 Keeping a branch up to date

- **Before pushing (unpushed branch):** rebase onto `origin/main` (`git fetch origin && git rebase origin/main`) to keep branch history linear.
- **After pushing (open PR):** merge `origin/main` into the PR branch (`git fetch origin && git merge origin/main`). Do not force-push or rewrite pushed PR history; the intermediate merge commit disappears when the PR is squash-merged.

### 3.3 Commits and working-tree hygiene

Commits follow **Conventional Commits**:

```plaintext
<type>(<scope>): <imperative summary>

<body: why, not what>

Refs: FR-05, WBS 3.2.2
```

Types: `feat`, `fix`, `docs`, `refactor`, `test`, `perf`, `build`, `ci`, `chore`, `revert`.
Scopes mirror the target layout: `api`, `ml-inference`, `worker`, `web`, `core`, `agent`,
`retrievers`, `cache`, `security`, `auth`, `observability`, `cli`, `db`, `docs`.

Rules:

- **One logical change per commit.** A schema change and its DDL doc edit are one commit; a behaviour change and its specification never land separately.
- **Scoped staging:** stage only files belonging to the current task — avoid `git add -A` or `git add .` when unrelated dirty files exist in the working tree.
- **Lock file (`uv.lock`):** committed to Git for reproducible builds. Regenerate it only via `uv lock` or `uv sync` inside a `build(deps)` commit, and never hand-edit it.
- **No secrets or artefacts:** never commit generated artefacts, model weights, `.env` files, or traces/fixtures containing prompts or PII.
- **Hooks and signing:** sign commits when configured and never bypass local git hooks or signing (`--no-verify`, `--no-gpg-sign`).

### 3.4 Merging, cleanup, and releases

- **Squash-and-merge:** PRs merge into `main` via **squash-and-merge** using a Conventional Commit PR title, keeping `main` linear with one logical commit per PR. Humans always review and merge PRs.
- **Post-merge cleanup:** delete the merged remote branch on GitHub, fast-forward local `main` (`git pull --ff-only`), and remove the merged local branch (`git branch -d <branch>`).
- **Releases:** cut releases directly on `main` using annotated SemVer tags (`git tag -a vX.Y.Z -m "Release vX.Y.Z"`) paired with promoting `CHANGELOG.md` entries from `Unreleased`.

---

## 4. Pull requests

PR titles must follow **Conventional Commits** (`<type>(<scope>): <imperative summary>`) because
they become the squash commit message on `main`. Use
[`.github/pull_request_template.md`](.github/pull_request_template.md); every PR must contain:

- **What and why** — link the requirement/work-package ID.
- **Blast radius** — which documents, tables, endpoints and queues are touched.
- **Verification** — what you ran, and the observed result. "Tests pass" is not evidence; the
  command and its output is.
- **Documentation impact** — which document you changed, or an explicit `no doc impact` with a
  reason.

Agent-assisted PRs follow the tiered autonomy boundary in [`AGENTS.md`](AGENTS.md) §2 (routine
changes may push and open a PR after local checks; sensitive changes require human approval
before push/PR; humans always merge).

Review checklist for the reviewer:

1. Does the change match its requirement, and is the requirement still unambiguous?
2. Is any fact restated that another document already owns? (See the ownership matrix.)
3. Does the change weaken a security invariant in [`SECURITY.md`](SECURITY.md)?
4. Are thresholds still numeric and verifiable, or has a number drifted into prose?
5. Is there a test that fails if this change is reverted?

A PR that changes behaviour without changing its document is rejected.

---

## 5. Test tiers

The five tiers are specified in [`docs/TDD.md`](docs/TDD.md) §4.4 and operationalised in
[`docs/TESTING.md`](docs/TESTING.md). Summary of what a PR must satisfy:

| Tier | Trigger | Budget |
| :--- | :--- | :--- |
| 1 — unit + docs + lint + `mypy` + vuln scan | every PR | < 2 min |
| 2 — Testcontainers integration (Postgres RLS, Neo4j ACL, Redis Cache/Auth, ClamAV, MinIO) | `api/`, `worker/`, `ml-inference/`, `core/db/`, `core/security/`, `core/retrievers/`, `core/cache/`, `core/observability/` | ~4 min |
| UI — Playwright E2E + `axe-core` WCAG 2.1 AA | `apps/web/` | ~3 min |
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
