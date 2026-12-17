#!/usr/bin/env python3
"""Regression tests for pre-commit hooks, AST safety guards, and repo hygiene checks."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import check_code_safety  # noqa: E402
from git_hooks import run_precommit_hook  # noqa: E402


class TestPrecommitEnforcements(unittest.TestCase):
    def test_pre_push_uses_utf8_for_nested_python_without_changing_host(self) -> None:
        launcher = str(REPO_ROOT / ".git" / "hooks" / "pre-push")
        with (
            patch.object(run_precommit_hook, "__file__", launcher),
            patch.dict(os.environ, {"PYTHONUTF8": "0"}),
            patch("git_hooks.run_precommit_hook.subprocess.call", return_value=0) as call,
        ):
            self.assertEqual(run_precommit_hook.main(), 0)
            self.assertIn("--hook-type=pre-push", call.call_args.args[0])
            self.assertEqual(call.call_args.kwargs["env"]["PYTHONUTF8"], "1")
            self.assertEqual(os.environ["PYTHONUTF8"], "0")

    def test_code_safety_catches_script_check_and_test_antipatterns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            scripts_dir = tpath / "scripts"
            checks_dir = scripts_dir / "checks"
            tests_dir = tpath / "tests"
            cases_dir = tpath / "cases" / "c1"
            checks_dir.mkdir(parents=True)
            tests_dir.mkdir(parents=True)
            cases_dir.mkdir(parents=True)

            # 1. Bare except, silent broad exception returning {}, and boolean fail-open
            (scripts_dir / "bad_runtime.py").write_text(
                "\n".join(
                    [
                        "def f_bare() -> int:",
                        "    try:",
                        "        return 1",
                        "    except:",
                        "        return 0",
                        "",
                        "def f_silent_dict() -> dict[str, str]:",
                        "    try:",
                        "        return {'ok': '1'}",
                        "    except Exception:",
                        "        return {}",
                        "",
                        "def f_fail_open() -> bool:",
                        "    try:",
                        "        return False",
                        "    except ValueError:",
                        "        return True",
                        "",
                    ]
                ),
                encoding="utf-8",
            )

            # 2. float() inside scripts/checks/
            (checks_dir / "bad_check.py").write_text(
                "def calc(x: str) -> float:\n    return float(x)\n",
                encoding="utf-8",
            )

            # 3. Vacuous assertions in tests/
            (tests_dir / "test_vacuous.py").write_text(
                "\n".join(
                    [
                        "import unittest",
                        "",
                        "def test_bad_asserts() -> None:",
                        "    xs = [1]",
                        "    assert True",
                        "    assert len(xs) >= 0",
                        "",
                        "class T(unittest.TestCase):",
                        "    def test_u(self) -> None:",
                        "        self.assertTrue(True)",
                        "",
                    ]
                ),
                encoding="utf-8",
            )

            # 4. Forbidden sensitive files and merge conflict markers constructed dynamically
            (tpath / "bank.csv").write_text("a,b\n1,2\n", encoding="utf-8")
            (cases_dir / "CASE.md").write_text("# sensitive\n", encoding="utf-8")
            (tpath / ".env").write_text("SECRET=123\n", encoding="utf-8")
            conflict_blob = "\n".join(
                [
                    "<" * 7 + " HEAD",
                    "x = 1",
                    "=" * 7,
                    "x = 2",
                    ">" * 7 + " branch",
                    "",
                ]
            )
            (tpath / "conflict.py").write_text(conflict_blob, encoding="utf-8")

            res = check_code_safety.run_checks(tpath, run_ast=True, run_hygiene=True, all_files=True)
            self.assertFalse(res["passed"])
            kinds_by_file = {(f["file"], f["kind"]) for f in res["findings"]}
            self.assertIn(("scripts/bad_runtime.py", "bare_except"), kinds_by_file)
            self.assertIn(("scripts/bad_runtime.py", "broad_exception_without_raise"), kinds_by_file)
            self.assertIn(("scripts/bad_runtime.py", "boolean_fail_open"), kinds_by_file)
            self.assertIn(("scripts/checks/bad_check.py", "float_in_financial_check"), kinds_by_file)
            self.assertIn(("tests/test_vacuous.py", "vacuous_assert_true"), kinds_by_file)
            self.assertIn(("tests/test_vacuous.py", "vacuous_len_assertion"), kinds_by_file)
            self.assertIn(("tests/test_vacuous.py", "vacuous_unittest_assert_true"), kinds_by_file)
            self.assertIn(("bank.csv", "forbidden_sensitive_path"), kinds_by_file)
            self.assertIn(("cases/c1/CASE.md", "forbidden_sensitive_path"), kinds_by_file)
            self.assertIn((".env", "forbidden_sensitive_path"), kinds_by_file)
            self.assertIn(("conflict.py", "merge_conflict_marker"), kinds_by_file)

    def test_code_safety_passes_on_repository_root(self) -> None:
        res = check_code_safety.run_checks(REPO_ROOT, run_ast=True, run_hygiene=True, all_files=True)
        self.assertTrue(res["passed"], res)
        self.assertEqual(res["finding_count"], 0)
        self.assertGreaterEqual(res["scripts_scanned"], 20)

    def test_hygiene_git_keeps_empty_config_overrides(self) -> None:
        overrides = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": ""}
        with patch.dict(os.environ, overrides):
            with patch.dict(os.environ):
                pass
            lines = check_code_safety._git_lines(REPO_ROOT, ["ls-files", "--", "SKILL.md"])
        self.assertEqual(lines, ["SKILL.md"])

    def test_precommit_autostash_guard_and_committed_security_guard(self) -> None:
        with patch.object(run_precommit_hook, "_unstaged_tracked_changes", return_value=["scripts/finmath.py"]):
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("FINDET_ALLOW_PRECOMMIT_AUTOSTASH", None)
                self.assertEqual(run_precommit_hook._block_precommit_autostash(REPO_ROOT), 1)
            with patch.dict(os.environ, {"FINDET_ALLOW_PRECOMMIT_AUTOSTASH": "1"}):
                self.assertEqual(run_precommit_hook._block_precommit_autostash(REPO_ROOT), 0)

        with patch.object(run_precommit_hook, "_unstaged_tracked_changes", return_value=[]):
            self.assertEqual(run_precommit_hook._block_precommit_autostash(REPO_ROOT), 0)

        self.assertEqual(run_precommit_hook._run_committed_security_guard(REPO_ROOT), 0)


if __name__ == "__main__":
    unittest.main()
