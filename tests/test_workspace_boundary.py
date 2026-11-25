from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

try:
    import pytest
except ModuleNotFoundError as exc:
    if exc.name != "pytest":
        raise
    raise unittest.SkipTest("The workspace boundary tests use pytest fixtures.") from exc

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _run(workspace: Path | None, script: str, *args: str | Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    env.pop("FINDET_WORKSPACE", None)
    if workspace is not None:
        env["FINDET_WORKSPACE"] = str(workspace)
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / script), *map(str, args)],
        capture_output=True, encoding="utf-8", env=env,
    )


def _init(workspace: Path, authorized_root: Path, *args: str | Path) -> subprocess.CompletedProcess[str]:
    return _run(
        workspace, "case_manager.py", "init", "--case-id", "rec", "--title", "Reconcile",
        "--concern", "Review duplicate invoices", "--period", "2026-04", "--business", "Synthetic",
        "--objective", "Review invoice export", "--authorized-root", authorized_root, *args,
    )


def _assert_denied(result: subprocess.CompletedProcess[str]) -> None:
    assert result.returncode == 2, result.stdout or result.stderr
    assert "outside the FinDet workspace" in result.stderr


def test_case_outputs_stay_inside_selected_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    external = tmp_path / "inputs"
    external.mkdir()
    source = external / "invoices.csv"
    text = "record_id,amount,currency,date,invoice_no,vendor_id\nP-1,100,INR,2026-04-01,INV-1,V-1\n"
    source.write_text(text, encoding="utf-8")
    init = _init(workspace, external)
    assert init.returncode == 0, init.stderr
    case = workspace / "findet-cases" / "rec"
    assert Path(json.loads(init.stdout)["locations"]["case_dir"]) == case
    assert (case / "working").is_dir() and (case / "reports").is_dir()

    check = ("duplicates", "--input", source, "--case-dir", case)
    allowed = _run(workspace, "verify_checks.py", *check, "--out", "working/duplicates.json")
    assert allowed.returncode == 0, allowed.stderr
    assert (case / "working" / "duplicates.json").is_file()
    report = _run(workspace, "case_manager.py", "report", "--case-dir", case, "--xlsx")
    assert report.returncode == 0, report.stderr
    assert (case / "reports" / "rec-report.md").is_file()
    assert (case / "reports" / "rec-report.xlsx").is_file()

    output = external / "outside.json"
    _assert_denied(_run(workspace, "verify_checks.py", *check, "--out", output, "--allow-non-private-dir"))
    _assert_denied(_run(workspace, "verify_checks.py", *check, "--out", "../escaped.json"))
    _assert_denied(_run(workspace, "map_table.py", "map", "--input", source, "--columns-json", '{"amount":"amount"}', "--out", output))
    _assert_denied(_run(workspace, "triage.py", "--input", case / "working" / "duplicates.json", "--case-dir", case, "--out", output))
    _assert_denied(_run(workspace, "export_excel.py", "--case-dir", case, "--out", external / "outside.xlsx"))
    _assert_denied(_run(None, "case_manager.py", "report", "--case-dir", case, "--out", external / "outside.md"))
    _assert_denied(_run(workspace, "case_manager.py", "export-maker-telemetry", "--case-dir", case, "--out", output, "--json"))
    _assert_denied(_run(workspace, "profile_manager.py", "init", "--profile-dir", external / "profile", "--company", "Test", "--currency", "INR"))
    _assert_denied(_init(workspace, external, "--case-dir", external / "new-case"))
    explicit = _init(workspace, external, "--case-dir", workspace / "selected")
    assert explicit.returncode == 0, explicit.stderr
    assert (workspace / "selected" / "evidence-manifest.json").is_file()
    assert source.read_text(encoding="utf-8") == text
    assert set(external.iterdir()) == {source}


def test_case_journal_cannot_append_through_a_hard_link(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    init = _init(workspace, tmp_path)
    assert init.returncode == 0, init.stderr
    case = workspace / "findet-cases" / "rec"
    journal = case / "investigation-log.jsonl"
    external = tmp_path / "linked-journal.jsonl"
    try:
        os.link(journal, external)
    except OSError:
        # Some Windows sandboxes disallow creating links, so exercise the guard with an equivalent stat result.
        monkeypatch.syspath_prepend(str(SCRIPTS))
        from case_manager import CaseError, _append_jsonl

        original_stat = Path.stat
        original_bytes = journal.read_bytes()

        def linked_stat(candidate: Path, *args: Any, **kwargs: Any) -> os.stat_result:
            result = original_stat(candidate, *args, **kwargs)
            return os.stat_result([*result[:3], 2, *result[4:]]) if candidate == journal else result

        monkeypatch.setattr(Path, "stat", linked_stat)
        with pytest.raises(CaseError, match="hard link"):
            _append_jsonl(journal, {"action": "analyze"})
        assert journal.read_bytes() == original_bytes
        return
    before = external.read_bytes()
    result = _run(workspace, "case_manager.py", "log", "--case-dir", case, "--action", "analyze", "--summary", "Attempt to append")
    assert result.returncode == 2 and "hard link" in result.stderr
    assert external.read_bytes() == before


def test_case_output_rejects_a_link_to_an_external_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    external = tmp_path / "outside"
    external.mkdir()
    init = _init(workspace, external)
    assert init.returncode == 0, init.stderr
    case = workspace / "findet-cases" / "rec"
    try:
        (case / "linked").symlink_to(external, target_is_directory=True)
    except OSError:
        monkeypatch.syspath_prepend(str(SCRIPTS))
        from finmath import FinDataError, workspace_output_path

        original_resolve = Path.resolve
        requested = case / "linked" / "leak.md"

        def resolved(candidate: Path, *args: Any, **kwargs: Any) -> Path:
            return external / "leak.md" if candidate == requested else original_resolve(candidate, *args, **kwargs)

        monkeypatch.setattr(Path, "resolve", resolved)
        with pytest.raises(FinDataError, match="outside the FinDet workspace"):
            workspace_output_path("linked/leak.md", case)
        assert not any(external.iterdir())
        return
    _assert_denied(_run(workspace, "case_manager.py", "report", "--case-dir", case, "--out", "linked/leak.md"))
    assert not any(external.iterdir())
