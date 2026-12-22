"""Verify that successful scans account for every resolved optional dependency."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from run_osv_scan import _check_coverage, _copy_ignore_config, _pin


class TestIgnoreConfigCopy(unittest.TestCase):
    def test_copies_config_when_present_and_noops_when_absent(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root, snaps = Path(tmp) / "root", Path(tmp) / "snaps"
            root.mkdir()
            snaps.mkdir()
            _copy_ignore_config(root, snaps)
            self.assertFalse((snaps / "osv-scanner.toml").exists())
            (root / "osv-scanner.toml").write_text('[[IgnoredVulns]]\nid = "X"\n', encoding="utf-8")
            _copy_ignore_config(root, snaps)
            self.assertTrue((snaps / "osv-scanner.toml").is_file())


class TestDependencyCoverage(unittest.TestCase):
    def test_canonical_pypi_name(self) -> None:
        self.assertEqual(_pin("pdfminer.six", "20260107"), "pdfminer-six==20260107")
        self.assertEqual(_pin("Mixed__.-Name", "1.2"), "mixed-name==1.2")

    def test_require_exact_version_in_correct_manifest(self) -> None:
        expected = {"docs.txt": {"pdfminer-six==20260107"}}
        package = {"name": "pdfminer.six", "version": "20260107", "ecosystem": "PyPI"}
        result = {"source": {"path": "snapshot/docs.txt"}, "packages": [{"package": package}]}
        _check_coverage(expected, json.dumps({"results": [result]}).encode())
        for wrong in ({"version": "20250101"}, {"ecosystem": "npm"}, {"name": "another"}):
            altered = dict(result, packages=[{"package": {**package, **wrong}}])
            other = dict(result, source={"path": "other.txt"})
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "pdfminer-six==20260107"):
                _check_coverage(expected, json.dumps({"results": [other, altered]}).encode())
        with self.assertRaises(ValueError):
            _check_coverage(expected, b'{"results": []}')
