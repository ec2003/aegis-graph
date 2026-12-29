# ruff: noqa: F704, F821, PLE1142
"""Diff-aware pre-PR multi-agent audit workflow for Antigravity `run_workflow`.

Usage (via Antigravity `run_workflow` tool):
    run_workflow(
        ScriptPath="D:/Projects/aegis-graph/scripts/agent_workflows/pre_pr_audit.py",
        Description="Pre-PR multi-angle audit",
        Args={"base_ref": "origin/main"},
    )
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

BASE_REF = str(args.get("base_ref", "origin/main")) if isinstance(args, dict) else "origin/main"
INCLUDE_UNTRACKED = bool(args.get("include_untracked", True)) if isinstance(args, dict) else True
MAX_TOKENS = int(args.get("max_tokens", 400_000)) if isinstance(args, dict) else 400_000
MAX_AGENTS = int(args.get("max_agents", 5)) if isinstance(args, dict) else 5
MAX_SECONDS = int(args.get("max_seconds", 300)) if isinstance(args, dict) else 300
MAX_DIFF_CHARS = 80_000

REPO_ROOT = Path(WORKSPACES[0]).resolve() if WORKSPACES else Path.cwd().resolve()

AUDIT_SCHEMA = {
    "type": "object",
    "required": ["auditor", "status", "summary", "findings"],
    "properties": {
        "auditor": {"type": "string"},
        "status": {"type": "string", "enum": ["PASS", "WARN", "BLOCK"]},
        "summary": {"type": "string"},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["severity", "path", "issue", "recommendation"],
                "properties": {
                    "severity": {"type": "string", "enum": ["BLOCKER", "WARNING", "INFO"]},
                    "path": {"type": "string"},
                    "issue": {"type": "string"},
                    "recommendation": {"type": "string"},
                },
            },
        },
    },
}


def _run_cmd(cmd: list[str], timeout: int = 30) -> tuple[int, str, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _collect_changed_files() -> list[str]:
    files: set[str] = set()
    queries = [
        ["git", "diff", "--name-only", f"{BASE_REF}...HEAD"],
        ["git", "diff", "--cached", "--name-only"],
        ["git", "diff", "--name-only"],
    ]
    if INCLUDE_UNTRACKED:
        queries.append(["git", "ls-files", "--others", "--exclude-standard"])

    for cmd in queries:
        rc, out, _ = _run_cmd(cmd)
        if rc == 0:
            for line in out.splitlines():
                cleaned = line.strip().replace("\\", "/")
                if cleaned:
                    files.add(cleaned)
    return sorted(files)


def _collect_diff_text() -> str:
    parts: list[str] = []
    for label, cmd in (
        (f"Branch diff ({BASE_REF}...HEAD)", ["git", "diff", f"{BASE_REF}...HEAD"]),
        ("Staged diff", ["git", "diff", "--cached"]),
        ("Unstaged diff", ["git", "diff"]),
    ):
        rc, out, _ = _run_cmd(cmd)
        if rc == 0 and out.strip():
            parts.append(f"### {label}\n{out.strip()}")
    combined = "\n\n".join(parts)
    if len(combined) > MAX_DIFF_CHARS:
        combined = (
            combined[:MAX_DIFF_CHARS]
            + "\n\n...[diff truncated; use read_file on specific paths from the changed-file list]"
        )
    return combined


def _select_auditors(changed_files: list[str]) -> list[dict[str, str]]:
    low_files = [f.lower() for f in changed_files]

    def any_match(prefixes: tuple[str, ...] = (), exact: set[str] | None = None, suffixes: tuple[str, ...] = ()) -> bool:
        exact = exact or set()
        for f in low_files:
            if f in exact:
                return True
            if any(f.startswith(p) for p in prefixes):
                return True
            if any(f.endswith(s) for s in suffixes):
                return True
        return False

    selected: list[dict[str, str]] = []

    if any_match(
        prefixes=("apps/", "packages/core/", "infra/", "docker/", ".github/workflows/", ".agents/hooks", "docs/adr/"),
        exact={
            "security.md",
            ".env.example",
            "docs/auth-and-access-control.md",
            "docs/threat-model.md",
            "docs/data-privacy.md",
            "docs/database design.md",
        },
    ):
        selected.append(
            {
                "name": "security-invariant-auditor",
                "model": "inherit",
                "role": "Security Invariant Auditor",
            }
        )

    if any_match(
        prefixes=("apps/", "packages/core/", "infra/", "docker/"),
        exact={
            ".env.example",
            "openapi.yaml",
            "ontology.yaml",
            "docs/database design.md",
            "docs/api documentation.md",
            "docs/source code documentation.md",
        },
    ):
        selected.append(
            {
                "name": "contract-drift-auditor",
                "model": "flash",
                "role": "Contract Drift Auditor",
            }
        )

    if any_match(
        prefixes=("tests/", "evals/", ".github/workflows/", ".agents/hooks/"),
        suffixes=(".py", ".ts", ".tsx"),
    ):
        selected.append(
            {
                "name": "test-coverage-auditor",
                "model": "flash",
                "role": "Test Coverage Auditor",
            }
        )

    if any_match(exact={".env.example"}, suffixes=(".md",)):
        selected.append(
            {
                "name": "docs-ssot-auditor",
                "model": "flash",
                "role": "Docs SSOT Auditor",
            }
        )

    return selected


phase("Collect diff and run deterministic checks")
changed_files = _collect_changed_files()
log(f"Found {len(changed_files)} changed file(s) relative to {BASE_REF}.")

if not changed_files:
    summary = {
        "verdict": "PASS",
        "changed_files": [],
        "local_checks": {},
        "audits": [],
        "note": f"No changes detected relative to {BASE_REF}.",
    }
    print(json.dumps(summary, indent=2))
else:
    diff_text = _collect_diff_text()
    local_checks: dict[str, dict[str, object]] = {}

    py_files = [f for f in changed_files if f.endswith(".py") and (REPO_ROOT / f).is_file()]
    if py_files:
        rc, out, err = _run_cmd(["uv", "run", "--no-sync", "ruff", "check", *py_files])
        local_checks["ruff"] = {
            "passed": rc == 0,
            "files": py_files,
            "output": (out or err).strip()[:2000],
        }
        log(f"ruff check on {len(py_files)} Python file(s): {'PASS' if rc == 0 else 'FAIL'}")

    auditors = _select_auditors(changed_files)
    log(f"Selected {len(auditors)} auditor(s): {[a['name'] for a in auditors]}")

    phase("Run parallel specialist audits")
    file_list_md = "\n".join(f"- {f}" for f in changed_files)

    def _build_prompt(auditor_name: str) -> str:
        return (
            f"Run your {auditor_name} checklist against this AegisGraph change set.\n\n"
            f"Changed files ({len(changed_files)}):\n{file_list_md}\n\n"
            f"Diff excerpt:\n```diff\n{diff_text}\n```\n\n"
            "Use `read_file` to verify full file contents or owning specs whenever needed. "
            "Return JSON matching the required schema with `auditor` set to your agent name."
        )

    async def _run_audits(scope):
        results = await parallel(
            auditors,
            lambda a: agent(
                _build_prompt(a["name"]),
                schema=AUDIT_SCHEMA,
                role=a["role"],
                type_name=a["name"],
                workspace="inherit",
                model=a["model"],
            ),
        )
        log("Workflow audit tokens:", tokens_used(scope))
        return results

    budget_error: str | None = None
    audit_results: list[dict[str, object]] = []

    if auditors:
        try:
            audit_results = await with_budget(
                _run_audits,
                max_tokens=MAX_TOKENS,
                max_agents=MAX_AGENTS,
                max_seconds=MAX_SECONDS,
            )
        except BudgetExceeded as exc:
            budget_error = str(exc)
            log(f"Audit halted by budget cap: {budget_error}")

    phase("Aggregate verdict")
    has_blocker = (
        budget_error is not None
        or any(not check["passed"] for check in local_checks.values())
        or any(
            res.get("status") == "BLOCK"
            or any(f.get("severity") == "BLOCKER" for f in res.get("findings", []))
            for res in audit_results
        )
    )
    has_warning = any(
        res.get("status") == "WARN"
        or any(f.get("severity") == "WARNING" for f in res.get("findings", []))
        for res in audit_results
    )
    verdict = "BLOCK" if has_blocker else ("WARN" if has_warning else "PASS")

    report = {
        "verdict": verdict,
        "base_ref": BASE_REF,
        "changed_files": changed_files,
        "local_checks": local_checks,
        "budget_error": budget_error,
        "tokens_used": tokens_used(),
        "audits": audit_results,
    }
    log(f"Final pre-PR audit verdict: {verdict}")
    print(json.dumps(report, indent=2))
