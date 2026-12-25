"""A selection for publication is not a disposition of the rest of the analysis."""
from __future__ import annotations

from contextlib import closing
import json
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

from test_finance_close import _run

if TYPE_CHECKING:
    import pytest


def _save(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict[str, Any]]:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    path = tmp_path / "register.csv"
    path.write_text("item,book,paid,currency\nOne,50,52,USD\nTwo,10000,850,USD\nThree,60,60,USD\n")
    cmd = ("transaction_review.py", "--input", path, "--tie", "B2=C2", "--tie", "B3=C3", "--tie", "B4=C4")
    preview = _run(*cmd)
    assert "_exceptions" not in preview
    saved = _run(*cmd, "--pick", next(iter(preview["facts"])), "--request", "Can I close?",
                 "--action", "Check amounts.", "--challenge", "Timing may differ.", "--verify", "Match receipts.")
    return Path(saved["case_dir"]), saved


def test_unselected_leads_restart_and_reopen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case, saved = _save(tmp_path, monkeypatch)
    assert saved["passed"] and "9150" not in saved["answer"]
    assert saved["plain_figures"] == ["USD 50 compared with USD 52. The first amount was USD 2 lower."]
    assert saved["cfo_review"]["open"] == 2
    assert "9150" in saved["review"]["attention"][0]["lead"]
    cmd = ("finance_review.py", "show", "--case-dir", case)
    row = next(r for r in _run(*cmd)["items"] if not r["selected"])
    assess = ("finance_review.py", "assess", "--case-dir", case, "--id", row["id"], "--reason", "Settlement on file")
    assert _run(*assess, "--status", "explained", expected=1)["error"]
    assert _run(*assess, "--status", "resolved", "--evidence", "unknown", expected=1)["error"]
    _run(*assess, "--status", "explained", "--evidence", *row["evidence"])
    _run(*assess, "--status", "material", "--reason", "Credit reversed")
    _run("finance_review.py", "conclude", "--case-dir", case, "--reason", "Risk to production.",
         "--waiting", "Dispatch might slip.", "--alternative", "Confirm a partial release.",
         "--owner", "Purchasing", "--verify", "Inspect next statement.", "--goal", "Keep supply.")
    history = _run(*cmd, "--history", "--id", row["id"])["items"]
    assert [x.get("status") for x in history] == ["material", "explained", None]
    (tmp_path / ".findet-memory" / "index.sqlite3").unlink()
    view = _run("finance_operations.py", "next", "--brief", "--recover")["handoff"]
    assert view["review"]["judgment"]["reason"] == "Risk to production."
    assert view["review"]["open"] == 2 and view["next_authorized_review"]["step"] == "review_leads"
    (tmp_path / "register.csv").write_text("changed")
    view = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert view["review"]["recheck_sources"] and "9150" not in str(view["review"])
    assert "judgment" not in view["review"]
    assert _run(*assess, "--status", "resolved", "--evidence", *row["evidence"], expected=1)["error"]


def test_expanding_query_preserves_new_leads_even_if_the_answer_is_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case, saved = _save(tmp_path, monkeypatch)
    cmd = ("transaction_review.py", "--input", tmp_path / "register.csv", "--tie", "B2=C2",
           "--tie", "B3=C3", "--tie", "B4=C4", "--tie", "B2=B3")
    check = (*cmd, "--case-dir", case, "--pick", next(iter(_run(*cmd)["facts"])),
             "--request", "Can I close?", "--action", "Check amounts.",
             "--challenge", "Timing may differ.", "--verify", "Match receipts.")
    wider = _run(*check)
    assert wider["owner_file"] == saved["owner_file"] and wider["review"]["open"] == 3
    assert _run(*check)["review"]["open"] == 3


def test_private_host_work_survives_versions_and_edits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case, saved = _save(tmp_path, monkeypatch)
    folder = case / "working" / "deliverables"
    folder.mkdir()
    note = folder / "proposed control.txt"
    note.write_text("Check against dispatch.")
    keep = ("finance_review.py", "keep", "--case-dir", case, "--purpose", "Proposed control", "--file")
    assert _run(*keep, tmp_path / "register.csv", expected=1)["error"]
    first = _run(*keep, note)
    assert _run(*keep, note) == first
    note.write_text("Check against receipt.")
    review = _run("transaction_review.py", "--case-dir", case, "--request", "What changed?",
                  "--reuse", *saved["fact_ids"], "--action", "Hold for evidence.",
                  "--challenge", "A credit may apply.", "--verify", "Ask the supplier.")
    latest = case / review["private_work"][0]
    assert latest.read_text() == note.read_text() and (case / first["file"]).read_text() == "Check against dispatch."
    assert review["review"]["private_files"] == 2
    latest.write_text("edited")
    view = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert "review" in view
    assert view["latest_checked_answer"]["question"] == "What changed?"
    assert view["review"]["latest_work"]["status"] == "missing_or_changed"
    assert _run(*keep, note, expected=1)["error"]
    assert _run("finance_review.py", "observe", "--case-dir", case, "--detail", "Possible timing issue")["record"]["kind"] == "hypothesis"


def test_business_label_is_not_narrative(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    path = tmp_path / "register.csv"
    path.write_text("item,book,paid,currency\nOne,50,52,USD\n")
    cmd = ("transaction_review.py", "--input", path, "--tie", "B2=C2")
    key = next(iter(_run(*cmd)["facts"]))
    opts = (*cmd, "--pick", key, "--business", "Forge manufacturing", "--request", "Check payments.",
            "--challenge", "Possible timing.", "--verify", "Check receipts.", "--action")
    assert _run(*opts, "Check settlement.")["passed"]
    assert _run(*opts, "They forge receipts.", expected=1)["error"]


def test_later_month_reuses_task_scoped_evidence_without_changing_owner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json
    case, _ = _save(tmp_path, monkeypatch)
    cmd = ("case_manager.py", "upsert-task", "--case-dir", case, "--id", "waiting", "--title", "Trace credit")
    _run(*cmd, "--status", "blocked", "--blocker", "Await statement")
    later = tmp_path / "may.csv"
    later.write_text("item,book,paid,currency\nTwo,10000,10000,USD\n")
    _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", later, "--period", "2026-05",
         "--source-owner", "Bank", "--independence", "internal_accounting", "--authorize-file", "--task-id", "waiting")
    check = ("transaction_review.py", "--input", later, "--tie", "B2=C2")
    key = next(iter(_run(*check)["facts"]))
    opts = (*check, "--case-dir", case, "--pick", key, "--request", "What changed?", "--action", "Check credits.",
            "--challenge", "Timing.", "--verify", "Recheck next close.", "--wait-for", "Statement", "--draft", "Please check.")
    result = _run(*opts)
    assert result["passed"] and Path(result["unsent_draft"]).is_file()
    assert _run(*opts)["owner_file"] == result["owner_file"]
    original, current = json.loads((case / "evidence-manifest.json").read_text())["evidence"]
    assert "task_ids" not in original and current["source_owner"] == "Bank"
    assert "waiting" in current["task_ids"] and len(current["task_ids"]) == 2


def test_recovery_replays_missing_lead_before_its_assessment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case, saved = _save(tmp_path, monkeypatch)
    lead = saved["review"]["attention"][0]
    _run("finance_review.py", "assess", "--case-dir", case, "--id", lead["id"],
         "--status", "resolved", "--reason", "Correction confirmed", "--evidence", "EV-001")
    with closing(sqlite3.connect(tmp_path / ".findet-memory" / "index.sqlite3")) as db, db:
        db.execute("DELETE FROM review_events WHERE rowid=(SELECT MIN(rowid) FROM review_events)")
    readonly = _run("finance_operations.py", "next", "--brief")["handoff"]["review"]
    assert readonly["open"] == 1
    view = _run("finance_operations.py", "next", "--brief", "--resume")["handoff"]["review"]
    assert view == readonly and view["attention"][0]["id"] != lead["id"]


def test_rejected_wording_can_be_repaired_on_original_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json
    case, _ = _save(tmp_path, monkeypatch)
    opts = ("transaction_review.py", "--case-dir", case, "--challenge", "Pending bank statement.",
            "--verify", "Obtain statement.", "--wait-for", "Bank advice")
    failed = _run(*opts, "--request", "What now?", "--action", "You approved the refund.", expected=1)
    ref = failed["request_ref"]
    tasks = json.loads((case / "tasks.json").read_text())["tasks"]
    assert [t["status"] for t in tasks if t["request_ref"] == ref] == ["in_progress"]
    save = (*opts, "--request-ref", ref, "--action", "Review the proposed refund.")
    result = _run(*save)
    assert result["passed"] and _run(*save)["owner_file"] == result["owner_file"]
    tasks = json.loads((case / "tasks.json").read_text())["tasks"]
    assert sorted(t["status"] for t in tasks if t["request_ref"] == ref) == ["blocked", "done"]


def test_log_evidence_id_working_json_percentages_and_calendar_dates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json
    case, _ = _save(tmp_path, monkeypatch)
    extra = tmp_path / "sep-margin.csv"
    extra.write_text("month,revenue,cost\nSep,1000,423\n", encoding="utf-8")
    _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", extra, "--period", "2026-09",
         "--source-owner", "Books", "--independence", "internal_accounting", "--authorize-file")
    assert _run("case_manager.py", "check-gaps", "--case-dir", case, "--json")["uninspected_evidence"][0]["filename"] == "sep-margin.csv"

    analysis = case / "working" / "margin.json"
    analysis.write_text(json.dumps({
        "currency": "USD", "revenue_cents": 100000, "cost_cents": 42300, "gross_profit_cents": 57700, "gross_margin_pct": "57.7454",
    }), encoding="utf-8")
    logged = _run("case_manager.py", "log", "--case-dir", case, "--action", "analyze",
                  "--summary", "Computed September margin.", "--evidence-id", "EV-002",
                  "--outputs-json", json.dumps({"out_file": "working/margin.json"}))
    assert logged["evidence_ids"] == ["EV-002"] and logged["outputs"]["out_sha256"]
    assert _run("case_manager.py", "check-gaps", "--case-dir", case, "--json")["uninspected_evidence"] == []

    answer = case / "working" / "answer.txt"
    answer.write_text("As of 30 September, gross margin was 57.7% with USD 577.00 gross profit on USD 1,000.00 revenue.", encoding="utf-8")
    _run("case_manager.py", "report", "--case-dir", case)
    ok = _run("review_report.py", "--case-dir", case, "--finish", "--allow-open-tasks", "--summary-file", answer)
    assert ok["passed"], ok["errors"]

    answer.write_text("As of 30 September, gross margin was 57.7% with 50 unverified items.", encoding="utf-8")
    bad = _run("review_report.py", "--case-dir", case, "--finish", "--allow-open-tasks", "--summary-file", answer, expected=1)
    assert "unsupported_quantity" in {e["kind"] for e in bad["errors"]}


def test_finish_blocks_ungrounded_deliverables_and_archives_legacy_reports(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case, saved = _save(tmp_path, monkeypatch)
    deliv = case / "working" / "deliverables"
    deliv.mkdir(exist_ok=True)
    bad_note = deliv / "team-note-2026-11-04.txt"
    bad_note.write_text("Hold USD 9,999.00 pending bank check.", encoding="utf-8")
    answer = case / "working" / "answer.txt"
    answer.write_text("Bank balance is still needed before release.", encoding="utf-8")
    _run("case_manager.py", "report", "--case-dir", case)
    blocked = _run("review_report.py", "--case-dir", case, "--finish", "--allow-open-tasks", "--summary-file", answer, expected=1)
    assert "ungrounded_deliverable_amount" in {e["kind"] for e in blocked["errors"]}
    assert any("working/<analysis>.json" in h for h in blocked.get("next_step_hints", []))
    import json
    log_entries = [json.loads(line) for line in (case / "investigation-log.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert log_entries[-1]["error_kinds"]["ungrounded_deliverable_amount"] >= 1

    bad_note.write_text("Hold payment release pending bank check.", encoding="utf-8")
    legacy = case / "reports" / "manager-note-2026-11-04.txt"
    legacy.write_text("Keep bank details unchanged until callback.", encoding="utf-8")
    passed = _run("review_report.py", "--case-dir", case, "--finish", "--allow-open-tasks", "--summary-file", answer)
    assert passed["passed"], passed["errors"]
    assert "legacy_report_deliverable" in {w["kind"] for w in passed["warnings"]}
    import hashlib
    digest = hashlib.sha256(legacy.read_bytes()).hexdigest()
    assert (case / "reports" / "history" / f"{digest}.txt").is_file()


def test_procedure_draft_keeps_evidence_and_separates_adoption(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    case, _ = _save(tmp_path, monkeypatch)
    evidence = json.loads((case / "evidence-manifest.json").read_text())["evidence"][0]["evidence_id"]
    spec = {
        "process": "Supplier payments",
        "version": "1",
        "owner": "Controller",
        "observed": "Register row 3 has different book and payment amounts.",
        "gap": "Possible partial settlement or missing credit.",
        "trigger": "Before approving a batch",
        "steps": [
            {
                "role": "Payables",
                "action": "Match invoice to acceptance and prior payments.",
                "proof": "the signed match and payment reference."
            },
            {
                "role": "Controller",
                "action": "Review exceptions before release.",
                "proof": "the dated decision."
            }
        ],
        "exception": "Pause unmatched lines and refer them to the Controller.",
        "approval": "Owner to confirm limits and alternate approver.",
        "normal_test": "Replay a matched line and inspect the retained proof.",
        "exception_test": "Replay a duplicate and verify the second release stops.",
        "measure": "Unmatched amount per batch. Baseline pending full export.",
        "review": "Controller to retest after the next two batches."
    }
    source = case / "working" / "procedure.json"
    source.write_text(json.dumps(spec))
    cmd: tuple[str, ...] = ("finance_review.py", "draft-sop", "--case-dir", str(case), "--file", str(source))
    assert _run(*cmd, expected=1)["error"]
    assert _run(*cmd, "--evidence", "foreign", expected=1)["error"]
    cmd += ("--evidence", evidence)
    first = _run(*cmd)
    assert first["status"] == "private_unchecked" and first["evidence"] == [evidence]
    saved = (case / first["file"]).read_text(encoding="utf-8")
    assert "DRAFT FOR REVIEW ONLY" in saved and "duplicate" in saved
    assert first == _run(*cmd)
    (case / first["origin"]).write_text("Edits")
    assert _run(*cmd, expected=1)["error"]
    spec["version"] = "2"
    source.write_text(json.dumps(spec))
    assert _run(*cmd)["file"] != first["file"]
    assert (case / first["file"]).read_text(encoding="utf-8") == saved
    spec["steps"] = [{"role": "Controller"}]
    source.write_text(json.dumps(spec))
    assert "proof" in _run(*cmd, expected=1)["error"]
    (tmp_path / "register.csv").write_text("changed")
    assert "changed" in _run(*cmd, expected=1)["error"]
