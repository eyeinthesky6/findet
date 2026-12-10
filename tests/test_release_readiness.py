"""Regression tests for #31 P0 release readiness and CI fixes."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import build_skill_release  # noqa: E402


class TestReleaseReadiness(unittest.TestCase):
    def test_root_license_exists_and_is_mit(self) -> None:
        lic = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", lic)

    def test_release_files_reads_install_readme_from_commit_and_includes_linked_docs(self) -> None:
        files = build_skill_release.release_files("HEAD", "1.6.0-rc.1")
        self.assertIn("LICENSE", files)
        self.assertIn("README.md", files)
        self.assertIn("docs/EVIDENCE-AND-CAPABILITY-MAP.md", files)
        self.assertNotIn("docs/INSTALL-SKILL-PACKAGE.md", files)
        # Ensure packaged README.md matches the committed docs/INSTALL-SKILL-PACKAGE.md
        committed_install_doc = build_skill_release.git("show", "HEAD:docs/INSTALL-SKILL-PACKAGE.md")
        self.assertEqual(files["README.md"], committed_install_doc)

    def test_packaged_markdown_relative_links_resolve_within_archive(self) -> None:
        files = build_skill_release.release_files("HEAD", "1.6.0-rc.1")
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


if __name__ == "__main__":
    unittest.main()
