# AGENTS.md

Operational contract for coding agents. Humans should read [`CONTRIBUTING.md`](CONTRIBUTING.md).

> **Authority & State.** [`docs/`](docs/README.md) is authoritative and wins any conflict with this file. Baseline is **design v1.0** (`src/aegis_graph/__init__.py` is a placeholder). Unimplemented target-state checks in [`docs/TESTING.md`](docs/TESTING.md) do not run yet — state plainly that they did not run, never report them as passing, and add them below only once working.

## 1. Environment & working commands

- **Python 3.12 via `uv` only** (`.python-version`); never invoke bare `python`, `pip`, or `virtualenv`. Frontend (`apps/web/`, once scaffolded) uses `pnpm`. Copy `.env.example` to `.env` (gitignored); `.env.example` is authoritative for variable names.
- **Formatting & naming:** follow [`.editorconfig`](.editorconfig) and [`.markdownlint.json`](.markdownlint.json) (`_underscore_` italics, backtick fences, Markdown keeps trailing spaces). Name new files kebab-case; percent-encode grandfathered spaced links.
- **Runnable commands today** (no external services needed):
  - `uv sync` — create/update `.venv` (re-run after `pyproject.toml` changes)
  - `uv run aegis-graph` — placeholder CLI entry point
  - `uv run ruff check .` — Python lint (`dev` group; defaults apply until `[tool.ruff]` is scaffolded)
  - `uv tree --depth 1` — list direct dependencies
  - `pwsh -File scripts/check-docs.ps1` — **mandatory docs gate** (PowerShell 7+); must print `check-docs: PASS`

## 2. Git workflow

Full repo policy lives in [`CONTRIBUTING.md`](CONTRIBUTING.md) §3–§4. Execute every git task with these rules:

- **Branching (GitHub Flow):** Keep `main` releasable. Cut `<type>/<short-slug>` (`feat/`, `fix/`, `docs/`, `chore/`, `refactor/`, `test/`) from updated `origin/main` before editing; never work or commit on `main`.
- **Scoped staging & lockfile:** Stage only files touched for the current task (never `git add -A` or `git add .` on a dirty tree) and leave unrelated user edits untouched. Commit `uv.lock` via `build(deps)` commits when dependencies change; never hand-edit it.
- **Commits:** Conventional Commits — `<type>(<scope>): <imperative summary>`, body explaining _why_, and `Refs: <FR/WBS/ADR>` trailer when applicable (no mandatory AI `Co-authored-by`). Respect local hooks and signing (never `--no-verify` or `--no-gpg-sign`).
  - **Types:** `feat`, `fix`, `docs`, `refactor`, `test`, `perf`, `build`, `ci`, `chore`, `revert`.
  - **Scopes:** `api`, `ml-inference`, `worker`, `web`, `core`, `agent`, `retrievers`, `cache`, `security`, `auth`, `observability`, `cli`, `db`, `docs`.
- **Syncing:** Rebase unpushed branches onto `origin/main`. On an already-pushed PR branch, merge `origin/main` into the branch (never force-push or rewrite pushed history; PRs squash-merge onto `main`).
- **Tiered autonomy (push & PR):**
  - **Sensitive — ask the user before `git push` or `gh pr create`:** `SECURITY.md`, `CONTRIBUTING.md`, `AGENTS.md`, `scripts/check-docs.ps1`, `docs/adr/`, normative specs (`SRS.md`, `SyRS.md`, `TDD.md`, `OPERATIONS.md`, `Database Design.md`, `API Documentation.md`, `auth-and-access-control.md`, `THREAT-MODEL.md`, `DATA-PRIVACY.md`), `packages/core/{security,retrievers,observability,db,agent,cache,cli}/`, `packages/core/config.py`, `apps/{api,ml-inference,worker}/` auth/core logic, `.env.example`, `pyproject.toml`, `uv.lock`, `.github/workflows/`, `.agents/{hooks.json,hooks/,rules/,agents/}`, or any file deletion.
  - **Routine — autonomous commit, push, and PR:** `apps/web/`, non-normative docs, unit tests/fixtures, and UI styling. Run applicable fast local checks (`check-docs.ps1`, `ruff`, unit tests) first, then push the branch and open a PR using [`.github/pull_request_template.md`](.github/pull_request_template.md).
- **Merge & cleanup:** Humans always merge PRs into `main` (never push to `main` or run `gh pr merge`). After human merge, fast-forward local `main` (`git pull --ff-only`) and delete merged local branches (`git branch -d`).

## 3. Guardrails & escalations

- **Escalate before:** adding _any_ dependency (justify why stdlib/existing/`uv` cannot cover it, list transitives, use bounded versions like `>=x,<y`; verify unused deps and vulnerability scan status before committing), changing model pins ([ADR-0005](docs/adr/0005-model-pinning-and-provider-policy.md)), editing normative specs (add a `CHANGELOG.md` entry in the same PR), deleting files, or mutating any datastore/bucket/cluster.
- **Security invariants:** Uphold I-1…I-10 in [`SECURITY.md`](SECURITY.md) — never weaken RLS, Neo4j ACLs, `SecurityContext` freeze, `sqlglot` allowlist, citation locking, or PII redaction. Never commit secrets, `.env`, model weights, or real customer data/PII in fixtures or cassettes. Report vulnerabilities only via [`SECURITY.md`](SECURITY.md).
- **Protected files:** Never edit `.agents/skills/`, `skills-lock.json`, `LICENSE`, or weaken `.github/workflows/` for a green check.
- **Change completeness:** Ship behaviour and its owning doc in the same PR, link to fact owners instead of restating facts ([`docs/README.md`](docs/README.md) §2), record binding architectural choices as new ADRs, and name the test covering each code change (or state plainly why none runs yet).

## 4. Context pointers

Read the owning document before editing its area:

| When touching | Read first |
| :--- | :--- |
| Any doc, fact ownership, or new `docs/*.md` | [`docs/README.md`](docs/README.md) (index, SSOT matrix, banner rules) |
| Git policy, DoR/DoD, PR review rules | [`CONTRIBUTING.md`](CONTRIBUTING.md) |
| Auth, roles, ACLs, security invariants, privacy | [`SECURITY.md`](SECURITY.md), [`docs/auth-and-access-control.md`](docs/auth-and-access-control.md), [`docs/THREAT-MODEL.md`](docs/THREAT-MODEL.md), [`docs/DATA-PRIVACY.md`](docs/DATA-PRIVACY.md) |
| Database schema, RLS, migrations | [`docs/Database Design.md`](docs/Database%20Design.md) (only file with `CREATE TABLE`) |
| HTTP/SSE contracts, error codes | [`docs/API Documentation.md`](docs/API%20Documentation.md) |
| Runtime mechanics, infra sizing, ops runbooks | [`docs/TDD.md`](docs/TDD.md), [`docs/SyRS.md`](docs/SyRS.md), [`docs/OPERATIONS.md`](docs/OPERATIONS.md) |
| Target layout, module contracts, env vars | [`docs/Source Code Documentation.md`](docs/Source%20Code%20Documentation.md), [`.env.example`](.env.example) |
| Requirements, NFR thresholds, WBS | [`docs/SRS.md`](docs/SRS.md), [`docs/WBS.md`](docs/WBS.md), [`docs/TRACEABILITY.md`](docs/TRACEABILITY.md) |
| Test tiers, coverage, evals, fixtures | [`docs/TESTING.md`](docs/TESTING.md) |
| Binding decisions & model pins | [`docs/adr/README.md`](docs/adr/README.md) (ADRs 0001–0014) |
| Multi-agent swarms, hooks, auditors, pre-PR workflow | [`.agents/README.md`](.agents/README.md) (roster, ownership, `pre_pr_audit.py`) |
