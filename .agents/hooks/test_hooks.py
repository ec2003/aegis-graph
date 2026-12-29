"""Unit tests for Antigravity PreToolUse and PostToolUse lifecycle hooks."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HOOKS_DIR = Path(__file__).resolve().parent
REPO_ROOT = HOOKS_DIR.parents[1]


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


guard_tool = _load_module("guard_tool", HOOKS_DIR / "guard_tool.py")
post_edit_ruff = _load_module("post_edit_ruff", HOOKS_DIR / "post_edit_ruff.py")


class GuardToolFileTests(unittest.TestCase):
    def test_denies_protected_files_and_secrets(self) -> None:
        for rel in (
            ".agents/skills/grilling/SKILL.md",
            "skills-lock.json",
            "LICENSE",
            ".env",
            ".env.local",
        ):
            res = guard_tool.evaluate_file_tool(str(REPO_ROOT / rel), REPO_ROOT)
            self.assertEqual(res.get("decision"), "deny", f"Expected deny for {rel}")

    def test_allows_env_example_and_rules(self) -> None:
        for rel in (
            ".env.example",
            ".agents/rules/python-uv.md",
            ".agents/agents/security-invariant-auditor.md",
            "docs/README.md",
        ):
            res = guard_tool.evaluate_file_tool(str(REPO_ROOT / rel), REPO_ROOT)
            self.assertEqual(res, {}, f"Expected allow for {rel}")


class GuardToolCommandTests(unittest.TestCase):
    def test_denies_bare_python_and_pip(self) -> None:
        for cmd in ("python script.py", "python3 -m pytest", "pip install ruff", "virtualenv .venv"):
            res = guard_tool.evaluate_command(cmd, REPO_ROOT, current_branch="feat/x")
            self.assertEqual(res.get("decision"), "deny", f"Expected deny for {cmd}")

    def test_allows_uv_run_python(self) -> None:
        res = guard_tool.evaluate_command(
            "uv run --no-sync python -m unittest .agents/hooks/test_hooks.py",
            REPO_ROOT,
            current_branch="feat/x",
        )
        self.assertEqual(res, {})

    def test_denies_forbidden_git_and_gh_commands(self) -> None:
        cases = [
            ("git add -A", "feat/x"),
            ("git add .", "feat/x"),
            ("git commit --no-verify -m 'msg'", "feat/x"),
            ("git commit -n -m 'msg'", "feat/x"),
            ("git commit --no-gpg-sign -m 'msg'", "feat/x"),
            ("git commit -m 'msg'", "main"),
            ("git push origin main", "feat/x"),
            ("git push origin HEAD:main", "feat/x"),
            ("git push", "main"),
            ("git push --force origin feat/x", "feat/x"),
            ("git push --force-with-lease origin feat/x", "feat/x"),
            ("gh pr merge 6 --squash", "feat/x"),
        ]
        for cmd, branch in cases:
            res = guard_tool.evaluate_command(cmd, REPO_ROOT, current_branch=branch)
            self.assertEqual(res.get("decision"), "deny", f"Expected deny for {cmd} on {branch}")

    def test_quoted_commit_message_does_not_false_trigger(self) -> None:
        cmd = 'git commit -m "chore(core): guard against git add -A and --no-verify"'
        res = guard_tool.evaluate_command(cmd, REPO_ROOT, current_branch="chore/hooks")
        self.assertEqual(res, {})

    def test_sensitive_paths_prompt_ask_on_push_and_pr(self) -> None:
        for changed in (
            ["AGENTS.md"],
            [".agents/hooks.json"],
            [".agents/rules/python-uv.md"],
            [".github/workflows/docs.yml"],
            [".env.example"],
        ):
            for cmd in (
                "git push -u origin chore/hooks",
                "& 'C:\\Program Files\\GitHub CLI\\gh.exe' pr create --fill",
            ):
                res = guard_tool.evaluate_command(
                    cmd,
                    REPO_ROOT,
                    current_branch="chore/hooks",
                    changed_files=changed,
                    deleted_files=[],
                )
                self.assertEqual(res.get("decision"), "ask", f"Expected ask for {cmd} with {changed}")

    def test_deleted_file_prompts_ask_on_push(self) -> None:
        res = guard_tool.evaluate_command(
            "git push -u origin feat/web",
            REPO_ROOT,
            current_branch="feat/web",
            changed_files=["apps/web/src/App.tsx"],
            deleted_files=["apps/web/src/old.tsx"],
        )
        self.assertEqual(res.get("decision"), "ask")

    def test_routine_branch_push_allows_without_prompt(self) -> None:
        res = guard_tool.evaluate_command(
            "git push -u origin feat/web-ui",
            REPO_ROOT,
            current_branch="feat/web-ui",
            changed_files=["apps/web/src/App.tsx", "tests/unit/test_ui.py"],
            deleted_files=[],
        )
        self.assertEqual(res, {})


class PostEditRuffTests(unittest.TestCase):
    def test_ignores_non_python_or_errored_calls(self) -> None:
        self.assertEqual(
            post_edit_ruff.handle_payload(
                {"error": "boom", "toolCall": {"name": "edit_file", "args": {"Path": "a.py"}}}
            ),
            {},
        )
        self.assertEqual(
            post_edit_ruff.handle_payload(
                {"toolCall": {"name": "edit_file", "args": {"Path": "docs/README.md"}}}
            ),
            {},
        )

    def test_reports_ruff_failure_and_passes_clean_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            py_file = Path(tmp) / "sample.py"
            py_file.write_text("x = 1\n", encoding="utf-8")
            payload = {
                "workspacePaths": [tmp],
                "toolCall": {"name": "write_file", "args": {"Path": str(py_file)}},
            }
            with mock.patch.object(post_edit_ruff, "run_ruff_for_file", return_value=None):
                self.assertEqual(post_edit_ruff.handle_payload(payload), {})

            with mock.patch.object(
                post_edit_ruff, "run_ruff_for_file", return_value="sample.py:1:1: F401 unused"
            ):
                res = post_edit_ruff.handle_payload(payload)
                self.assertIn("overwriteResult", res)
                self.assertIn("F401", res["overwriteResult"])


if __name__ == "__main__":
    unittest.main()
