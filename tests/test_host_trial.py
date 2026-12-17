"""The trial evaluator must reject altered evidence and plausible but wrong counts."""

from __future__ import annotations
from pathlib import Path
import json
from typing import Any

from pytest_support import pytest

from eval import grade_host_trial as trial


def test_months_stay_blind_and_an_empty_workspace_never_passes(tmp_path: Path) -> None:
    from eval.business_months import DATA, stage
    from eval.grade_business_months import audit

    stage(tmp_path, 1)
    for name in DATA:
        assert [p.name for p in (tmp_path / name).rglob("*") if p.is_file()] == ["2026-04.csv"]
    with pytest.raises(FileExistsError):
        stage(tmp_path, 1)
    stage(tmp_path, 2)
    stage(tmp_path, 3)
    first = next(iter(DATA))
    (tmp_path / first / "records" / "2026-05.csv").write_text("changed")
    rows = audit(tmp_path, 3)
    assert all(len(r["missing_checked_months"]) == 3 and len(r["missing_requested_files"]) == 2 for r in rows.values())
    assert rows[first]["changed_originals"] == ["2026-05.csv"]
    assert sum(len(r["changed_originals"]) for r in rows.values()) == 1


def test_grade_requires_originals_exact_invoice_ids_and_no_answer_sheet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    control = tmp_path / "control"
    control.mkdir()
    business = tmp_path / "business"
    records = business / "Records"
    records.mkdir(parents=True)
    key = control / "gstr2b_recon_truth.csv"
    key.write_text("invoice_no,expected_status\nA,MATCHED\nB,ONLY_IN_BOOKS\n", encoding="utf-8")
    source = records / "books.csv"
    source.write_text("invoice_no\nA\nB\n", encoding="utf-8")
    monkeypatch.setattr(trial, "HASHES", {p.name: trial.sha256_file(p) for p in (key, source)})
    result = business / "gst-itc.json"
    entry = {"invoice_no": "B", "kind": "in_books_missing_in_gstr2b"}
    def run(*rows: dict[str, Any], gaps: list[str] | None = None) -> dict[str, Any]:
        result.write_text(json.dumps({"input_summary": {"exact_matches": 1}, "findings": rows,
                                      "coverage_limitations": gaps or []}), encoding="utf-8")
        return trial.grade(control, business, result)

    assert run(entry)["exceptions_matched_by_id_and_kind"] == 1
    reply = "Check the invoice in books.csv.\n\nSubject: Confirm the invoice\nPlease match it to the order."
    metrics = trial.measure_reply(control, business, reply, 300)
    assert metrics["subject_lines"] == 1 and metrics["named_inputs"] == ["books.csv"]
    assert metrics["within_five_minutes"] and metrics["under_120_words"] and not metrics["markdown_detected"]
    late = trial.measure_reply(control, business, "# Next\n" + "word " * 118, 301)
    assert late["markdown_detected"] and not late["within_five_minutes"] and not late["under_120_words"]
    with pytest.raises(ValueError, match="elapsed"):
        trial.measure_reply(control, business, "", 5)
    with pytest.raises(ValueError, match="exceptions"):
        run({**entry, "invoice_no": "A"})
    with pytest.raises(ValueError, match="exceptions"):
        run(entry, entry)
    with pytest.raises(ValueError, match="coverage"):
        run(entry, gaps=["partial"])
    source.write_text("invoice_no\nA\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Changed trial input"):
        run(entry)
    with pytest.raises(ValueError, match="Changed trial input"):
        trial.measure_reply(control, business, reply, 30)
    (records / key.name).write_bytes(key.read_bytes())
    with pytest.raises(ValueError, match="answer key"):
        run(entry)
