"""Antigravity PostToolUse hook running fast ruff checks on edited Python files.

Reads camelCase protojson hook input from stdin and outputs `{}` when clean or
`{"overwriteResult": ...}` when ruff reports diagnostics.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_DIAGNOSTIC_CHARS = 1500


def _repo_root(payload: dict[str, Any]) -> Path:
    workspaces = payload.get("workspacePaths")
    if isinstance(workspaces, list) and workspaces:
        return Path(workspaces[0]).resolve()
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        return Path(cwd).resolve()
    return Path(__file__).resolve().parents[2]


def run_ruff_for_file(file_path: Path, repo_root: Path) -> str | None:
    try:
        proc = subprocess.run(
            ["uv", "run", "--no-sync", "ruff", "check", str(file_path)],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    if proc.returncode == 0:
        return None

    output = (proc.stdout or proc.stderr or "").strip()
    if not output:
        return None
    if len(output) > MAX_DIAGNOSTIC_CHARS:
        output = output[:MAX_DIAGNOSTIC_CHARS] + "\n...[truncated]"
    return output


def handle_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("error"):
        return {}

    tool_call = payload.get("toolCall") or {}
    name = str(tool_call.get("name") or "")
    if name not in ("edit_file", "write_file"):
        return {}

    args = tool_call.get("args") or {}
    path_str = str(args.get("Path") or args.get("path") or "")
    if not path_str.lower().endswith(".py"):
        return {}

    repo_root = _repo_root(payload)
    target = Path(path_str)
    if not target.is_absolute():
        target = repo_root / target
    if not target.is_file():
        return {}

    diagnostics = run_ruff_for_file(target, repo_root)
    if not diagnostics:
        return {}

    try:
        label = target.resolve().relative_to(repo_root).as_posix()
    except ValueError:
        label = target.name

    return {
        "overwriteResult": f"Edit applied to {label}, but ruff reported issues:\n{diagnostics}",
    }


def main() -> int:
    raw = sys.stdin.read().lstrip("\ufeff")
    if not raw.strip():
        print("{}")
        return 0
    try:
        payload = json.loads(raw)
        result = handle_payload(payload)
    except (json.JSONDecodeError, TypeError, ValueError, KeyError, OSError):
        result = {}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
