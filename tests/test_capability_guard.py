"""Exercise the deletion guard against a real disposable Git index."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUARD = "tools/check_capability_guard.py"
CONFIG = ".pre-commit-config.yaml"


@unittest.skipUnless(
    shutil.which("git") and all(importlib.util.find_spec(name) for name in ("yaml", "pydantic")),
    "Requires Git and the developer hook dependencies",
)
class TestCapabilityGuard(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # A parent hook may export its own repository and index.
        self.env = {k: v for k, v in os.environ.items() if k not in {
            "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR",
        }}
        self.env["PRE_COMMIT_HOME"] = str(self.root / ".hook-cache")
        self.git("init", "--quiet")
        if self.run_cmd("git", "var", "GIT_AUTHOR_IDENT").returncode:
            self.skipTest("Git identity unavailable for the temporary repository")
        for name in (GUARD, CONFIG):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, self.root / name)
        self.source = self.root / "scripts" / "finmath.py"
        self.source.parent.mkdir()
        self.source.write_text("class Old:\n    def check(self):\n        return True\n" * 30)
        self.other = self.root / "references" / "finance notes.md"
        self.other.parent.mkdir()
        self.other.write_text("Private fixture\n")
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "Fixture for deletion checks")

    def run_cmd(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(args, cwd=self.root, env=self.env, capture_output=True, text=True, check=False)

    def git(self, *args: str) -> None:
        result = self.run_cmd("git", *args)
        self.assertEqual(result.returncode, 0, result.stderr)

    def guard(self, *args: str, expected: int = 0) -> subprocess.CompletedProcess[str]:
        result = self.run_cmd(sys.executable, GUARD, *args)
        self.assertEqual(result.returncode, expected, result.stderr)
        return result

    def test_nonempty_replacements_and_renames_pass(self) -> None:
        self.source.write_text("if False:\n    pass\n")
        self.other.write_text("Updated notes\n")
        self.git("add", "-u")
        self.guard("--staged")
        self.guard()
        self.git("mv", "scripts/finmath.py", "scripts/new.py")
        # Restore the original text so Git identifies a rename.
        (self.source.parent / "new.py").write_text("class Old:\n    def check(self):\n        return True\n" * 30)
        self.git("add", "-u")
        self.guard("--staged")

    def test_empty_and_whitespace_only_files_are_blocked(self) -> None:
        self.source.write_bytes(b"")
        self.other.write_bytes(b"\xef\xbb\xbf \t\r\n")
        self.guard("--staged")
        result = self.guard(expected=1)
        self.assertIn("scripts/finmath.py", result.stderr)
        self.assertIn("references/finance notes.md", result.stderr)
        self.git("add", "-u")
        self.source.write_text("restored locally")
        self.other.write_text("restored locally")
        self.guard()
        result = self.guard("--staged", "--show-template", expected=1)
        self.assertEqual(result.stderr.count("emptied_capability_file"), 2)
        self.assertNotIn("Approval Template", result.stdout)

    @unittest.skipUnless(importlib.util.find_spec("pre_commit"), "Requires pre-commit")
    def test_hook_blocks_empty_files_including_the_guard_itself(self) -> None:
        for path in (self.other, self.root / GUARD):
            with self.subTest(path=path.name):
                path.write_text(" \n")
                self.git("add", "-u")
                result = self.run_cmd(sys.executable, "-m", "pre_commit", "run", "findet-capability-guard")
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                if path == self.other:
                    self.assertIn("emptied_capability_file", result.stdout + result.stderr)
                    self.other.write_text("Private fixture\n")

    def test_staged_and_working_tree_deletions_are_distinct(self) -> None:
        self.source.unlink()
        self.guard("--staged")
        self.assertIn("statutory_file_deletion", self.guard(expected=1).stderr)
        self.git("add", "-u")
        self.source.write_text("restored only in the working folder")
        self.assertIn("scripts/finmath.py", self.guard("--staged", expected=1).stderr)

    def test_only_deletions_affect_the_approval_fingerprint(self) -> None:
        self.other.unlink()
        self.git("add", "-u")
        result = self.guard("--staged", "--show-template", "--compact", expected=1)
        self.assertIn("capability_file_deletion", result.stderr)
        template = json.loads(result.stdout.partition("Approval Template:")[2])
        template["user_approval_quote"] = "Synthetic approval for the disposable test repository only."
        self.assertEqual([item["path"] for item in template["capability_audit"]], ["references/finance notes.md"])
        approvals = self.root / "docs/audit/capability-change-approvals"
        approvals.mkdir(parents=True)
        (approvals / "fixture.json").write_text(json.dumps(template))
        self.source.write_text("ENABLED = False\n")
        self.git("add", "-u")
        self.guard("--staged")
        self.source.unlink()
        self.git("add", "-u")
        self.assertIn("fingerprint mismatch", self.guard("--staged", expected=1).stderr)

    @unittest.skipUnless(importlib.util.find_spec("pre_commit"), "Requires pre-commit")
    def test_hook_runs_when_only_a_deletion_is_staged(self) -> None:
        self.other.unlink()
        self.git("add", "-u")
        result = self.run_cmd(sys.executable, "-m", "pre_commit", "run", "findet-capability-guard")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("capability_file_deletion", result.stdout + result.stderr)
