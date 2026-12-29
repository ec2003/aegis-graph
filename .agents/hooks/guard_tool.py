"""Antigravity PreToolUse guardrail enforcing AGENTS.md rules for AegisGraph.

Reads camelCase protojson hook input from stdin and writes strict camelCase
PreToolUse JSON decisions to stdout (exiting 0).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

PROTECTED_EXACT = {
    "skills-lock.json",
    "license",
    ".env",
}

PROTECTED_PREFIXES = (
    ".agents/skills/",
)

SENSITIVE_EXACT = {
    "security.md",
    "contributing.md",
    "agents.md",
    "scripts/check-docs.ps1",
    ".env.example",
    "pyproject.toml",
    "uv.lock",
    "packages/core/config.py",
    ".agents/hooks.json",
    "docs/srs.md",
    "docs/syrs.md",
    "docs/tdd.md",
    "docs/operations.md",
    "docs/database design.md",
    "docs/api documentation.md",
    "docs/auth-and-access-control.md",
    "docs/threat-model.md",
    "docs/data-privacy.md",
}

SENSITIVE_PREFIXES = (
    "docs/adr/",
    ".github/workflows/",
    ".agents/hooks/",
    ".agents/rules/",
    ".agents/agents/",
    "packages/core/security/",
    "packages/core/retrievers/",
    "packages/core/observability/",
    "packages/core/db/",
    "packages/core/agent/",
    "packages/core/cache/",
    "packages/core/cli/",
    "apps/api/",
    "apps/ml-inference/",
    "apps/worker/",
)

def _split_command_tokens(raw_segment: str) -> list[tuple[str, bool]]:
    """Tokenize a shell segment into (token, was_quoted) pairs."""
    tokens: list[tuple[str, bool]] = []
    buf: list[str] = []
    quote: str | None = None
    was_quoted = False
    escaped = False

    for ch in raw_segment:
        if quote is not None:
            if escaped:
                buf.append(ch)
                escaped = False
            elif ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            else:
                buf.append(ch)
        elif ch in ('"', "'"):
            quote = ch
            was_quoted = True
        elif ch.isspace():
            if buf or was_quoted:
                tokens.append(("".join(buf), was_quoted))
                buf = []
                was_quoted = False
        else:
            buf.append(ch)

    if buf or was_quoted:
        tokens.append(("".join(buf), was_quoted))
    return tokens


def _split_segments_preserving_quotes(command: str) -> list[str]:
    """Split a command line on &&, ||, ;, |, and newlines outside quotes."""
    segments: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    escaped = False
    i = 0
    n = len(command)

    while i < n:
        ch = command[i]
        if quote is not None:
            buf.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = None
            i += 1
            continue

        if ch in ('"', "'"):
            quote = ch
            buf.append(ch)
            i += 1
        elif command[i : i + 2] in ("&&", "||"):
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            i += 2
        elif ch in (";", "|", "\n", "\r"):
            seg = "".join(buf).strip()
            if seg:
                segments.append(seg)
            buf = []
            i += 1
        else:
            buf.append(ch)
            i += 1

    seg = "".join(buf).strip()
    if seg:
        segments.append(seg)
    return segments


def _repo_root(payload: dict[str, Any]) -> Path:
    workspaces = payload.get("workspacePaths")
    if isinstance(workspaces, list) and workspaces:
        return Path(workspaces[0]).resolve()
    cwd = payload.get("cwd")
    if isinstance(cwd, str) and cwd:
        return Path(cwd).resolve()
    return Path(__file__).resolve().parents[2]


def _rel_posix(path_str: str, repo_root: Path) -> str | None:
    if not path_str:
        return None
    raw = Path(path_str)
    if not raw.is_absolute():
        raw = repo_root / raw
    try:
        resolved = raw.resolve()
        rel = resolved.relative_to(repo_root)
    except ValueError:
        return None
    return rel.as_posix()


def is_protected_path(rel_posix: str) -> bool:
    low = rel_posix.lower().removeprefix("./")
    if low in PROTECTED_EXACT:
        return True
    if low.startswith(".env.") and low != ".env.example":
        return True
    return low == ".agents/skills" or any(low.startswith(p) for p in PROTECTED_PREFIXES)


def is_sensitive_path(rel_posix: str) -> bool:
    low = rel_posix.lower().removeprefix("./")
    if low in SENSITIVE_EXACT:
        return True
    return any(low.startswith(p) for p in SENSITIVE_PREFIXES)


def _git_output(repo_root: Path, *git_args: str) -> str | None:
    try:
        proc = subprocess.run(
            ["git", *git_args],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()


def _current_branch(repo_root: Path) -> str | None:
    return _git_output(repo_root, "rev-parse", "--abbrev-ref", "HEAD")


def _changed_and_deleted_files(repo_root: Path) -> tuple[list[str], list[str]]:
    changed = _git_output(repo_root, "diff", "--name-only", "origin/main...HEAD")
    deleted = _git_output(repo_root, "diff", "--diff-filter=D", "--name-only", "origin/main...HEAD")
    if changed is None:
        changed = _git_output(repo_root, "diff", "--name-only", "HEAD") or ""
        deleted = _git_output(repo_root, "diff", "--diff-filter=D", "--name-only", "HEAD") or ""
    changed_list = [line.strip() for line in changed.splitlines() if line.strip()]
    deleted_list = [line.strip() for line in (deleted or "").splitlines() if line.strip()]
    return changed_list, deleted_list


def evaluate_file_tool(path_str: str, repo_root: Path) -> dict[str, Any]:
    rel = _rel_posix(path_str, repo_root)
    if rel is None:
        return {}
    if is_protected_path(rel):
        return {
            "decision": "deny",
            "reason": f"Blocked by AGENTS.md §3: '{rel}' is a protected file or secret.",
        }
    return {}


def evaluate_command(
    command: str,
    repo_root: Path,
    *,
    current_branch: str | None = None,
    changed_files: list[str] | None = None,
    deleted_files: list[str] | None = None,
) -> dict[str, Any]:
    segments = _split_segments_preserving_quotes(command)
    needs_sensitive_ask = False

    for seg in segments:
        parsed = _split_command_tokens(seg)
        if not parsed:
            continue

        # Normalize leading PowerShell '&' call operator.
        if parsed[0][0] == "&" and not parsed[0][1] and len(parsed) > 1:
            parsed = parsed[1:]

        prog = os.path.basename(parsed[0][0]).lower()
        arg_tokens = parsed[1:]

        if prog in ("python", "python.exe", "python3", "python3.exe", "pip", "pip.exe", "pip3", "pip3.exe", "virtualenv", "virtualenv.exe"):
            return {
                "decision": "deny",
                "reason": "Blocked by AGENTS.md §1: invoke Python tools via 'uv run', never bare python/pip/virtualenv.",
            }

        if prog in ("gh", "gh.exe"):
            unquoted = [tok.lower() for tok, quoted in arg_tokens if not quoted]
            if len(unquoted) >= 2 and unquoted[0] == "pr" and unquoted[1] == "merge":
                return {
                    "decision": "deny",
                    "reason": "Blocked by AGENTS.md §2: humans always merge PRs into main (never run 'gh pr merge').",
                }
            if len(unquoted) >= 2 and unquoted[0] == "pr" and unquoted[1] == "create":
                needs_sensitive_ask = True
            continue

        if prog not in ("git", "git.exe"):
            continue

        # Skip global git flags like `-C <path>` or `-c key=val` to find the subcommand.
        idx = 0
        while idx < len(arg_tokens) and not arg_tokens[idx][1] and arg_tokens[idx][0].startswith("-"):
            flag = arg_tokens[idx][0]
            idx += 2 if flag in ("-C", "-c", "--git-dir", "--work-tree") else 1
        if idx >= len(arg_tokens):
            continue

        subcmd = arg_tokens[idx][0].lower()
        rest = arg_tokens[idx + 1 :]
        unquoted_rest = [tok for tok, quoted in rest if not quoted]

        if subcmd == "add":
            if any(tok in ("-A", "--all", ".") for tok in unquoted_rest):
                return {
                    "decision": "deny",
                    "reason": "Blocked by AGENTS.md §2: stage only task files explicitly (never 'git add -A' or 'git add .').",
                }

        elif subcmd == "commit":
            if any(tok in ("--no-verify", "-n", "--no-gpg-sign") for tok in unquoted_rest):
                return {
                    "decision": "deny",
                    "reason": "Blocked by AGENTS.md §2: respect hooks and signing (never '--no-verify' or '--no-gpg-sign').",
                }
            branch = current_branch if current_branch is not None else _current_branch(repo_root)
            if branch == "main":
                return {
                    "decision": "deny",
                    "reason": "Blocked by AGENTS.md §2: never commit directly on 'main'; cut a feature branch first.",
                }

        elif subcmd == "push":
            if any(
                tok in ("-f", "--force", "--force-with-lease", "--force-if-includes")
                or tok.startswith("--force-with-lease=")
                for tok in unquoted_rest
            ):
                return {
                    "decision": "deny",
                    "reason": "Blocked by AGENTS.md §2: never force-push or rewrite pushed branch history.",
                }
            branch = current_branch if current_branch is not None else _current_branch(repo_root)
            pos_args = [tok for tok, quoted in rest if quoted or not tok.startswith("-")]
            targets_main = any(
                arg == "main" or arg.endswith((":main", ":refs/heads/main"))
                for arg in pos_args
            )
            if targets_main or (branch == "main" and len(pos_args) <= 1):
                return {
                    "decision": "deny",
                    "reason": "Blocked by AGENTS.md §2: never push directly to 'main'; open a PR for human merge.",
                }
            needs_sensitive_ask = True

    if needs_sensitive_ask:
        if changed_files is None or deleted_files is None:
            changed_files, deleted_files = _changed_and_deleted_files(repo_root)
        hits = sorted(f for f in changed_files if is_sensitive_path(f))
        if hits or deleted_files:
            parts: list[str] = []
            if hits:
                preview = ", ".join(hits[:5]) + ("..." if len(hits) > 5 else "")
                parts.append(f"sensitive paths ({preview})")
            if deleted_files:
                parts.append(f"{len(deleted_files)} deleted file(s)")
            detail = " and ".join(parts)
            return {
                "decision": "ask",
                "reason": f"AGENTS.md §2 gate: branch touches {detail}. Confirm before git push / gh pr create.",
            }

    return {}


def handle_payload(payload: dict[str, Any]) -> dict[str, Any]:
    tool_call = payload.get("toolCall") or {}
    name = str(tool_call.get("name") or "")
    args = tool_call.get("args") or {}
    repo_root = _repo_root(payload)

    if name in ("edit_file", "write_file"):
        path_str = str(args.get("Path") or args.get("path") or "")
        return evaluate_file_tool(path_str, repo_root)

    if name == "run_command":
        cmd = str(args.get("CommandLine") or args.get("command") or "")
        return evaluate_command(cmd, repo_root)

    return {}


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
