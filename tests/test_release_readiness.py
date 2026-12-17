"""Regression tests for #31 P0 release readiness and CI fixes."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from decimal import Decimal
from pathlib import Path
from typing import Any
from zipfile import ZipFile

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_skill_release  # noqa: E402
import skill_package

LIFECYCLE_BASE = os.environ.get("FINDET_LIFECYCLE_BASE", "")
LIFECYCLE_ARCHIVE = os.environ.get("FINDET_LIFECYCLE_ARCHIVE", "")


class TestReleaseReadiness(unittest.TestCase):
    def test_archive_bytes_ignore_windows_checkout_line_endings(self) -> None:
        script = """\
from build_skill_release import git, release_files
files = release_files('HEAD', '1.6.0-rc.1')
assert b'\\r\\n' not in files['SKILL.md']
assert files['README.md'] == git('show', 'HEAD:docs/INSTALL-SKILL-PACKAGE.md')
"""
        env = {**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.autocrlf", "GIT_CONFIG_VALUE_0": "true"}
        result = subprocess.run(
            [sys.executable, "-B", "-c", script], cwd=TOOLS_DIR, env=env,
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_release_git_keeps_an_empty_config_value_after_environment_restore(self) -> None:
        script = """\
import os
from unittest.mock import patch
from build_skill_release import git

with patch.dict(os.environ):
    pass
print(git('rev-parse', 'HEAD').decode('ascii').strip())
"""
        env = {**os.environ, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "credential.helper", "GIT_CONFIG_VALUE_0": ""}
        result = subprocess.run(
            [sys.executable, "-B", "-c", script], cwd=TOOLS_DIR, env=env,
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), build_skill_release.git("rev-parse", "HEAD").decode("ascii").strip())

    def test_root_license_exists_and_is_mit(self) -> None:
        lic = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", lic)

    def test_release_files_reads_install_readme_from_commit_and_includes_linked_docs(self) -> None:
        files = build_skill_release.release_files("HEAD", "1.6.0-rc.1")
        self.assertIn("LICENSE", files)
        self.assertIn("README.md", files)
        self.assertIn("docs/EVIDENCE-AND-CAPABILITY-MAP.md", files)
        self.assertIn("docs/INSTALL-SKILL-PACKAGE.md", files)
        # Ensure packaged README.md matches the committed docs/INSTALL-SKILL-PACKAGE.md
        committed_install_doc = build_skill_release.git("show", "HEAD:docs/INSTALL-SKILL-PACKAGE.md")
        self.assertEqual(files["README.md"], committed_install_doc)

    def test_historical_guide_inventory_accepts_only_literal_document_paths(self) -> None:
        read = build_skill_release._revision_docs
        self.assertEqual(read(b'RELEASE_DOCS = ("docs/OLD.md",)'), {"docs/OLD.md"})
        for content in (b'RELEASE_DOCS = ("docs/../private.md",)', b'RELEASE_DOCS = get_docs()'):
            with self.assertRaises(ValueError):
                read(content)

    def test_packaged_markdown_relative_links_resolve_within_archive(self) -> None:
        files = build_skill_release.release_files("HEAD", "1.6.0-rc.1")
        self._check_links(files)

    def test_working_runtime_links_before_release(self) -> None:
        files = {name: (REPO_ROOT / name).read_bytes() for name in
                 (*build_skill_release.RELEASE_FILES, *build_skill_release.RELEASE_DOCS)}
        install = skill_package.PACKAGED_README_SOURCE
        files["README.md"] = files[install] = (REPO_ROOT / install).read_bytes()
        for pattern in build_skill_release.RUNTIME_PATTERNS:
            files.update({p.relative_to(REPO_ROOT).as_posix(): p.read_bytes() for p in REPO_ROOT.glob(pattern)})
        tracked = [p.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / "docs").glob("*.md")]
        skill_package.link_development_notes(files, tracked, "a" * 40)
        self.assertIn("scripts/finance_memory.py", files)
        self.assertIn("playbooks/company-history.md", files)
        self._check_links(files)

    def _check_links(self, files: dict[str, bytes]) -> None:
        link_re = re.compile(r"\[[^\]]+\]\(([^)#]+)(?:#[^)]+)?\)")
        missing: list[str] = []
        for rel_path, content in files.items():
            if not rel_path.endswith(".md"):
                continue
            parent = Path(rel_path).parent
            text = content.decode("utf-8")
            for match in link_re.finditer(text):
                target = match.group(1).strip()
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                resolved = (parent / target).as_posix()
                # Normalize '..' manually
                parts: list[str] = []
                for part in resolved.split("/"):
                    if part in ("", "."):
                        continue
                    if part == "..":
                        if parts:
                            parts.pop()
                    else:
                        parts.append(part)
                norm = "/".join(parts)
                if norm not in files:
                    missing.append(f"{rel_path} -> {target} ({norm})")
        self.assertEqual(missing, [], f"Broken relative links in release archive: {missing}")

    def test_install_skill_preserves_rollback_snapshot_and_restores_without_losing_cases(self) -> None:
        with tempfile.TemporaryDirectory(prefix="findet-rb-") as directory:
            root = Path(directory).resolve()
            codex_dir = root / "codex-skills"
            claude_dir = root / "claude-skills"
            workspace = root / "private-ws"
            workspace.mkdir()
            install_env = {**os.environ, "PYTHONUTF8": "1"}
            install_env.pop("FINDET_WORKSPACE", None)
            case_env = {**install_env, "FINDET_WORKSPACE": str(workspace)}

            install_script = REPO_ROOT / "scripts" / "install_skill.py"
            # 1. Initial copy install
            p1 = subprocess.run(
                [sys.executable, "-B", str(install_script), "--target", "codex", "--copy", "--codex-dir", str(codex_dir), "--claude-dir", str(claude_dir)],
                capture_output=True, text=True, env=install_env, check=True,
            )
            out1 = json.loads(p1.stdout)
            self.assertEqual(out1["status"], "installed")
            self.assertFalse(out1["targets"][0]["rollback_snapshot_saved"])

            # Tag installed v1 SKILL.md with a distinct marker version to prove overwrite + rollback
            skill_dest = codex_dir / "findet"
            skill_md = skill_dest / "SKILL.md"
            # Simulate an older installation that predates local install records.
            (skill_dest / "INSTALLATION.json").unlink()
            orig_skill = skill_md.read_text(encoding="utf-8")
            opening, fm, body = orig_skill.split("---\n", 2)
            self.assertEqual(opening, "")
            skill_md.write_text(f'---\n{fm}metadata:\n  version: "1.5.9"\n  source-revision: "old-rev"\n---\n{body}', encoding="utf-8")

            # Create a real local case to confirm rollback never touches user workspace/cases
            case_dir = workspace / "findet-cases" / "keep-me"
            ev = workspace / "bills.csv"
            ev.write_text("invoice_no,amount,currency\nINV-1,500.00,INR\n", encoding="utf-8")
            subprocess.run(
                [
                    sys.executable, "-B", str(skill_dest / "scripts" / "case_manager.py"),
                    "init", "--case-dir", str(case_dir), "--case-id", "keep-me",
                    "--title", "Preserve", "--concern", "Dup", "--period", "2026-05",
                    "--business", "Acme", "--objective", "Preserve", "--authorized-root", str(workspace),
                ],
                capture_output=True, text=True, env=case_env, check=True,
            )
            saved_case = {p: p.read_bytes() for p in [*case_dir.glob("*.json*"), case_dir / "CASE.md"]}

            # 2. Second copy install saves rollback snapshot of 1.5.9
            p2 = subprocess.run(
                [sys.executable, "-B", str(install_script), "--target", "codex", "--copy", "--codex-dir", str(codex_dir), "--claude-dir", str(claude_dir)],
                capture_output=True, text=True, env=install_env, check=True,
            )
            out2 = json.loads(p2.stdout)
            self.assertTrue(out2["targets"][0]["rollback_snapshot_saved"])
            self.assertEqual(list(codex_dir.rglob("SKILL.md")), [skill_md])
            self.assertTrue((codex_dir / ".findet-rollback" / "findet" / "SKILL.md.saved").is_file())
            self.assertNotIn("1.5.9", skill_md.read_text(encoding="utf-8"))

            # 3. Rollback restores 1.5.9 cleanly while leaving case files byte-identical
            backup = codex_dir / ".findet-rollback" / "findet"
            for artifact in (backup / "SKILL.md.saved", backup / "INSTALLATION.json"):
                original = artifact.read_bytes()
                if artifact.name == "INSTALLATION.json":
                    artifact.unlink()
                else:
                    artifact.write_bytes(original + b"\nchanged\n")
                rejected = subprocess.run(
                    [sys.executable, "-B", str(install_script), "--rollback", "--target", "codex", "--codex-dir", str(codex_dir)],
                    capture_output=True, text=True, env=install_env, check=False,
                )
                self.assertEqual(rejected.returncode, 2)
                self.assertIn("install record", rejected.stderr)
                self.assertNotIn("1.5.9", skill_md.read_text(encoding="utf-8"))
                self.assertEqual({p: p.read_bytes() for p in saved_case}, saved_case)
                artifact.write_bytes(original)
            p_rb = subprocess.run(
                [sys.executable, "-B", str(install_script), "--rollback", "--target", "codex", "--codex-dir", str(codex_dir), "--claude-dir", str(claude_dir)],
                capture_output=True, text=True, env=install_env, check=True,
            )
            rb_out = json.loads(p_rb.stdout)
            self.assertEqual(rb_out["status"], "rolled_back")
            self.assertEqual(rb_out["targets"][0]["rolled_back_to_version"], "1.5.9")
            self.assertEqual(rb_out["targets"][0]["source_revision"], "old-rev")
            self.assertIn('version: "1.5.9"', skill_md.read_text(encoding="utf-8"))
            self.assertEqual({p: p.read_bytes() for p in saved_case}, saved_case)

    def test_install_skill_check_update_offline_cached_and_prerelease_gating(self) -> None:
        with tempfile.TemporaryDirectory(prefix="findet-upd-") as directory:
            root = Path(directory).resolve()
            codex_dir = root / "codex-skills"
            claude_dir = root / "claude-skills"
            cache_file = root / "upd-cache.json"
            rel_file = root / "release.json"
            install_script = REPO_ROOT / "scripts" / "install_skill.py"
            env = {**os.environ, "PYTHONUTF8": "1"}
            env.pop("FINDET_WORKSPACE", None)

            # 1. Offline without release-file does not fail
            p_off = subprocess.run(
                [sys.executable, "-B", str(install_script), "--check-update", "--codex-dir", str(codex_dir), "--claude-dir", str(claude_dir)],
                capture_output=True, text=True, env=env, check=True,
            )
            off = json.loads(p_off.stdout)
            self.assertEqual(off["status"], "offline_unknown")
            self.assertFalse(off["update_available"])

            # 2. Prerelease ignored unless --include-prerelease
            rel_file.write_text(json.dumps({"tag_name": "v9.0.0-rc.1", "prerelease": True, "body": "RC build"}), encoding="utf-8")
            p_pre_skip = subprocess.run(
                [sys.executable, "-B", str(install_script), "--check-update", "--release-file", str(rel_file), "--codex-dir", str(codex_dir), "--claude-dir", str(claude_dir)],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertFalse(json.loads(p_pre_skip.stdout)["update_available"])

            p_pre_ok = subprocess.run(
                [sys.executable, "-B", str(install_script), "--check-update", "--include-prerelease", "--release-file", str(rel_file), "--codex-dir", str(codex_dir), "--claude-dir", str(claude_dir)],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertTrue(json.loads(p_pre_ok.stdout)["update_available"])

            # 3. Stable update populates cache and avoids noisy re-fetch until --force-check
            rel_file.write_text(json.dumps({"tag_name": "v9.1.0", "prerelease": False, "body": "Fixes AR forecasting"}), encoding="utf-8")
            p_upd1 = subprocess.run(
                [sys.executable, "-B", str(install_script), "--check-update", "--release-file", str(rel_file), "--cache-file", str(cache_file), "--codex-dir", str(codex_dir), "--claude-dir", str(claude_dir)],
                capture_output=True, text=True, env=env, check=True,
            )
            upd1 = json.loads(p_upd1.stdout)
            self.assertEqual(upd1["status"], "update_available")
            self.assertEqual(upd1["latest_version"], "9.1.0")
            self.assertFalse(upd1["from_cache"])
            self.assertTrue(upd1["requires_user_opt_in"])

            p_upd2 = subprocess.run(
                [sys.executable, "-B", str(install_script), "--check-update", "--release-file", str(rel_file), "--cache-file", str(cache_file), "--codex-dir", str(codex_dir), "--claude-dir", str(claude_dir)],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertTrue(json.loads(p_upd2.stdout)["from_cache"])

            p_upd_force = subprocess.run(
                [sys.executable, "-B", str(install_script), "--check-update", "--force-check", "--release-file", str(rel_file), "--cache-file", str(cache_file), "--codex-dir", str(codex_dir), "--claude-dir", str(claude_dir)],
                capture_output=True, text=True, env=env, check=True,
            )
            self.assertFalse(json.loads(p_upd_force.stdout)["from_cache"])


@unittest.skipUnless(LIFECYCLE_BASE, "Set FINDET_LIFECYCLE_BASE to the earlier package revision")
class TestPackageLifecycle(unittest.TestCase):
    def _package(self, root: Path, version: str, ref: str) -> tuple[Path, str]:
        revision = build_skill_release.git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode("ascii").strip()
        archive = build_skill_release.build_release(version, revision)
        checksum = archive.with_suffix(".zip.sha256")
        self.addCleanup(archive.unlink, missing_ok=True)
        self.addCleanup(checksum.unlink, missing_ok=True)
        return self._unpack(archive, root, revision)

    def _unpack(self, archive: Path, root: Path, revision: str) -> tuple[Path, str]:
        checksum = archive.with_suffix(".zip.sha256")
        expected, filename = checksum.read_text(encoding="ascii").split()
        self.assertEqual(filename, archive.name)
        self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), expected)
        with ZipFile(archive) as package:
            package.extractall(root)
        return root / "findet", revision

    def _run(self, script: Path, env: dict[str, str], cwd: Path, *args: str) -> dict[str, Any]:
        result = subprocess.run(
            [sys.executable, "-B", str(script), *args], cwd=cwd, env=env,
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 0, f"{script.name}: {result.stderr or result.stdout}")
        document = json.loads(result.stdout)
        self.assertIsInstance(document, dict)
        return dict(document)

    def test_install_update_and_rollback_preserve_case(self) -> None:
        with tempfile.TemporaryDirectory(prefix="findet-lifecycle-") as directory:
            root = Path(directory).resolve()
            build_id = uuid.uuid4().int
            base = self._package(root / "old package", f"0.0.0-rc.{build_id}", LIFECYCLE_BASE)
            if LIFECYCLE_ARCHIVE:
                revision = build_skill_release.git("rev-parse", "HEAD").decode("ascii").strip()
                candidate = self._unpack(Path(LIFECYCLE_ARCHIVE), root / "new package", revision)
            else:
                candidate = self._package(root / "new package", f"0.0.1-rc.{build_id}", "HEAD")
            self.assertNotEqual(base[1], candidate[1])

            workspace = root / "case workspace"
            workspace.mkdir()
            install_env = {**os.environ, "PYTHONUTF8": "1"}
            install_env.pop("FINDET_WORKSPACE", None)
            case_env = {**install_env, "FINDET_WORKSPACE": str(workspace)}
            codex, claude = root / "Codex skills", root / "Claude skills"
            case = workspace / "findet-cases" / "package-lifecycle"
            evidence = workspace / "sample invoices.csv"
            evidence.write_text(
                "invoice_id,invoice_no,vendor_id,date,amount,currency\n"
                "INV-001,BILL-123,V-001,2026-04-02,1000.00,INR\n"
                "INV-002,BILL-123,V-001,2026-04-02,1000.00,INR\n", encoding="utf-8",
            )

            saved: dict[Path, bytes] = {}
            for step, (package, revision) in (("install", base), ("update", candidate), ("rollback", base)):
                with self.subTest(step=step, revision=revision):
                    installer = candidate[0] if step == "rollback" else package
                    action = "--rollback" if step == "rollback" else "--copy"
                    receipt = self._run(installer / "scripts" / "install_skill.py", install_env, workspace,
                                        "--target", "all", action, "--codex-dir", str(codex), "--claude-dir", str(claude))
                    self.assertEqual(receipt["status"], "rolled_back" if step == "rollback" else "installed")
                    for destination in (codex, claude):
                        skill = destination / "findet"
                        self.assertIn(f'source-revision: "{revision}"', (skill / "SKILL.md").read_text(encoding="utf-8"))
                        manager = skill / "scripts" / "case_manager.py"
                        if step == "install" and destination == codex:
                            self._run(manager, case_env, workspace, "init", "--case-dir", str(case),
                                      "--case-id", case.name, "--title", "Package smoke", "--concern", "Review a duplicate",
                                      "--period", "2026-04", "--business", "Smoke fixture", "--objective", "Trace an invoice",
                                      "--authorized-root", str(workspace))
                            self._run(manager, case_env, workspace, "add-evidence", "--case-dir", str(case), "--file", str(evidence),
                                      "--source-owner", "Smoke fixture", "--period", "2026-04", "--independence", "internal_accounting")
                            self._run(manager, case_env, workspace, "upsert-task", "--case-dir", str(case), "--id", "BANK-FOLLOWUP",
                                      "--title", "Verify the bank debit", "--status", "blocked", "--blocker", "Get the bank statement")
                            saved = {path: path.read_bytes() for path in [evidence, *case.glob("*.json*"), case / "CASE.md"]}
                        resumed = self._run(manager, case_env, workspace, "resume", "--case-dir", str(case), "--json")
                        self.assertEqual(resumed["case_id"], case.name)
                        self.assertEqual(resumed["integrity_ok_count"], 1)
                        self.assertEqual([task["id"] for task in resumed["blocked_tasks"]], ["BANK-FOLLOWUP"])
                        checked = self._run(skill / "scripts" / "verify_checks.py", case_env, workspace,
                                            "duplicates", "--input", str(evidence))
                        finding, = checked["findings"]
                        self.assertEqual(Decimal(finding["excess_amount"]), Decimal("1000.00"))
                        self.assertEqual({str(source["row"]) for source in finding["citations"]}, {"2", "3"})
                        if step == "update" and LIFECYCLE_ARCHIVE:
                            sample = skill / "references" / "sample-invoices.json"
                            copied_sample = workspace / "bundled-sample-invoices.json"
                            copied_sample.write_bytes(sample.read_bytes())
                            checked_sample = self._run(skill / "scripts" / "verify_checks.py", case_env, workspace,
                                                       "duplicates", "--input", str(copied_sample))
                            bundled_finding, = checked_sample["findings"]
                            self.assertEqual(Decimal(bundled_finding["excess_amount"]), Decimal("1000.00"))
                            self.assertEqual({str(source["row"]) for source in bundled_finding["citations"]}, {"1", "2"})
                    self.assertEqual({path: path.read_bytes() for path in saved}, saved)


if __name__ == "__main__":
    unittest.main()
