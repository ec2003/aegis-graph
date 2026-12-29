# Multi-Agent Workflow Playbook (Antigravity)

Operational playbook for running Antigravity multi-agent workflows on **AegisGraph** while upholding [`AGENTS.md`](../AGENTS.md) and [`SECURITY.md`](../SECURITY.md).

## 1. Customizations Installed

| Layer | Path | Role |
| :--- | :--- | :--- |
| **Scoped rules** | [`.agents/rules/`](rules/) | Glob-triggered rules (`python-uv`, `security-strict`, `web-spa`, `docs-ssot`); dormant until matching files exist. |
| **Lifecycle hooks** | [`.agents/hooks.json`](hooks.json) | `PreToolUse` ([`guard_tool.py`](hooks/guard_tool.py)) enforces `AGENTS.md` git/uv/protected-file rules + `ask` on Sensitive pushes/PRs; `PostToolUse` ([`post_edit_ruff.py`](hooks/post_edit_ruff.py)) runs `ruff` on edited `.py` files. |
| **Specialist subagents** | [`.agents/agents/`](agents/) | Read-only auditors: `security-invariant-auditor` (`inherit`), `contract-drift-auditor` (`flash`), `test-coverage-auditor` (`flash`), `docs-ssot-auditor` (`flash`). |
| **Pre-PR workflow** | [`scripts/agent_workflows/pre_pr_audit.py`](../scripts/agent_workflows/pre_pr_audit.py) | Diff-aware `run_workflow` script fanning out relevant auditors in parallel under `with_budget(max_tokens=400_000, max_agents=5, max_seconds=300)`. |

Run hook unit tests anytime (zero external dependencies):

```powershell
uv run --no-sync python .agents/hooks/test_hooks.py
```

## 2. Choosing the Right Mode

- **Sprint increment across 2–4 packages:** `/swarm` (coordinator + isolated `share` workers + read-only verifier).
- **Pre-PR verification gate:** `run_workflow(ScriptPath="D:/Projects/aegis-graph/scripts/agent_workflows/pre_pr_audit.py", Description="Pre-PR multi-angle audit")`.
- **Single deep security/algorithmic task** (e.g., `duckdb_sandbox.py`, `neo4j_acl.py`): `/boost`.
- **Ambiguous architecture or ADR decision:** `/grill-me` + `/plan` before writing code.
- **Quick targeted lookup or single-file check:** `invoke_subagent` (`research` or one of the `.agents/agents/*.md` auditors).

## 3. Swarm Roster & Exclusive File Ownership

Assign disjoint paths per worker so parallel edits never collide. Workers never edit shared lockfiles/contracts or push directly.

| Worker | Workspace | Exclusive Paths | Suggested Model |
| :--- | :--- | :--- | :--- |
| **`coordinator`** | `inherit` | `pyproject.toml`, `uv.lock`, `.env.example`, `packages/core/config.py`, `CHANGELOG.md`, integration merges, git commits/PRs | Gemini Neon (High) / Orchestrator |
| **`platform-db`** | `share` | `packages/core/db/`, `infra/`, `docker/`, `scripts/` | Gemini Neon (Med) / Helium |
| **`security-core`** | `share` | `packages/core/security/`, `packages/core/observability/`, `packages/core/cli/` | Gemini Neon (High) |
| **`backend-api`** | `share` | `apps/api/`, `packages/core/cache/`, `packages/core/notifications/` | Gemini Neon (Med) / Helium |
| **`ml-rag`** | `share` | `apps/ml-inference/`, `apps/worker/`, `packages/core/{ml,llm,ingestion,graph,retrievers,agent,storage}/`, `prompts/` | Gemini Neon (Med/High) |
| **`web-spa`** | `share` | `apps/web/` | Gemini Helium |
| **`qa-verifier`** | `inherit` | Read-only diff review, `ruff`, `mypy --strict`, `pytest`, `check-docs.ps1`, `SECURITY.md` I-1..I-10 | Gemini Neon (High) |

## 4. Execution Protocol (Sprints 0–7)

1. **Contract-first:** Coordinator lands interface contracts (`openapi.yaml`, `ontology.yaml`, `packages/core/config.py`, `packages/core/security/context.py`, SQLAlchemy models) before spawning parallel workers.
2. **One PR per sprint increment / vertical slice:** Cut `<type>/<short-slug>` from updated `origin/main` (see [`docs/WBS.md`](../docs/WBS.md) Agile Sprint Mapping).
3. **Centralized landing & gates:** Coordinator integrates worker branches, runs `uv run ruff check .`, `pwsh -File scripts/check-docs.ps1`, applicable unit/integration tests, and `pre_pr_audit.py`.
4. **Tiered autonomy:** Ask the user before `git push` or `gh pr create` whenever Sensitive paths in [`AGENTS.md`](../AGENTS.md) §2 are modified. Humans always merge PRs into `main`.
5. **Windows caveats:** Keep git write operations (`checkout`, `add`, `commit`, `push`), `pwsh -File scripts/check-docs.ps1`, `pnpm install`/`pnpm add`, and `& 'C:\Program Files\GitHub CLI\gh.exe'` centralized in the coordinator (they require unsandboxed execution on Windows and would stall unattended parallel workers).
