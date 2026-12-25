"""Founder path from an ordinary folder through an objection, decision and follow-up."""
from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import department_reviews
import quick_answer
import review_cycle
import suspicious_leads
from test_finance_close import _case, _collection_inputs, _profitability_inputs, _run, _write

Row = dict[str, Any]


@pytest.fixture
def request_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Row:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(workspace))
    records = tmp_path / "records"
    records.mkdir()
    (records / "company.csv").write_text("Item,Value\nCurrency,INR\n")
    (records / "payroll_register.csv").write_text("Emp_Code,Gross_Pay\nE07,30000\nE08,20000\n")
    (records / "bank.csv").write_text("Date,Narration,Withdrawal,Deposit,Balance\n2026-07-01,Rent,100,,900\n2026-07-02,Fuel,50,,850\n")
    return {"question": "Review every department and check every risk for me.", "business": "Asha Traders",
            "period": "2026-07", "currency": "INR", "currency_from": "company.csv", "records": str(records),
            "figures": [{"label": "Gross pay", "from": "payroll_register.csv", "sum": "Gross_Pay"}],
            "answer": "July gross pay was {Gross pay}. I have not seen the bank payment. Check the bank before releasing pay."}


def work() -> Row:
    return {"roles": {
        "payroll": {"finding": "Gross pay agrees with the employee list.", "files": ["payroll_register.csv", "company.csv"]},
        "treasury": {"finding": "Only rent and fuel appear.", "files": ["bank.csv"]}},
        "challenges": [{"from": "treasury", "to": "payroll", "file": "bank.csv", "reply_file": "payroll_register.csv",
                        "question": "Can a pay entry prove settlement?", "response": "The register shows gross pay only.",
                        "result": "disputed"}],
        "strategy": {"gap": "No matching settlement reference", "baseline": "Gross pay",
                     "do_nothing": "Possible duplicate payment", "trial": "Match register and bank references before release",
                     "downside": "Delayed pay", "metric": "Gross pay", "owner": "Controller", "due": "2026-08-01"},
        "cfo": {"rulings": ["Keep pay on hold pending a bank trace."],
                "recommendation": "Check the bank before releasing pay.", "why": "The register cannot prove settlement.",
                "assumption": "Bank export may be incomplete.", "reverse_if": "Bank confirms no settlement."}}


def test_broad_cannot_finish_on_payroll_alone_or_block_narrow_work(request_data: Row) -> None:
    result = quick_answer.run({**request_data, "departments": {"payroll": "Two employees were checked."}})
    assert result["figures_passed"] and not result["passed"] and "saved_file" not in result
    assert "treasury" in str(result["review"]["remaining"])
    narrow = quick_answer.run({**request_data, "question": "What did July payroll cost?"})
    assert narrow["passed"] and "review" not in narrow
    assert not quick_answer.run({**request_data, "question": "Should we expand?"})["passed"]


def test_resume_and_reopen(request_data: Row, tmp_path: Path) -> None:
    data = work()
    first = quick_answer.run({**request_data, "answer": "", "review": {"roles": data.pop("roles")}})
    assert first["review"]["status"] == "in_progress"
    second = quick_answer.run({**request_data, "review": data})
    assert second["passed"], second
    assert second["review"]["complete"]
    state = _run("finance_operations.py", "next", "--brief")["handoff"]["department_history"]["owner_review"]
    assert state["reviews"][0]["status"] == "complete"
    assert state["verify_outcomes"][second["review"]["key"]]["value"] == "50000.00"
    assert not review_cycle.history(tmp_path / "workspace", "Other firm")
    bank = Path(request_data["records"]) / "bank.csv"
    bank.write_text(bank.read_text() + "2026-07-03,Sale,,70,920\n")
    third = quick_answer.run({**request_data, "review": data})
    assert not third["passed"] and third["review"]["reopened"]
    assert "treasury" in str(third["review"]["remaining"])
    assert "treasury" in {r["department"] for r in department_reviews.due(bank.parent, tmp_path / "workspace", "Asha Traders")["due"]}


@pytest.mark.parametrize("problem", ["self", "missing", "wrong_file", "silent", "unruled", "unsupported", "no_baseline", "blocked"])
def test_no_shortcuts(request_data: Row, problem: str) -> None:
    review = work()
    if problem == "self":
        review["challenges"][0]["to"] = "treasury"
    if problem == "wrong_file":
        review["challenges"][0]["file"] = "outside.csv"
    if problem == "missing":
        review.pop("challenges")
    if problem == "silent":
        review.pop("cfo")
    if problem == "unruled":
        review["cfo"]["rulings"] = []
    if problem == "unsupported":
        review["cfo"]["recommendation"] = "Release pay immediately."
    if problem == "no_baseline":
        review["strategy"]["baseline"] = "Not checked"
    if problem == "blocked":
        review["roles"]["controls"] = {"status": "blocked", "reason": "Need approval log", "owner": "Manager", "due": "2026-08-05"}
    result = quick_answer.run_unsaved({**request_data, "review": review})
    assert not result["passed"] and not result["review"]["complete"]
    if problem == "blocked":
        assert result["review"]["status"] == "blocked"


def test_measure_only_later_evidence_and_keep_unknowns_open(request_data: Row, tmp_path: Path) -> None:
    first = quick_answer.run({**request_data, "review": work()})
    assert first["passed"], first
    ref = first["review"]["key"]
    root = tmp_path / "workspace"
    records = Path(request_data["records"])
    august = records / "payroll_2026-08.csv"
    august.write_text("Date,Emp_Code,Gross_Pay\n2026-08-01,E07,30000\n2026-08-01,E08,25000\n")
    request_data.update(period="2026-08", answer=request_data["answer"].replace("July", "August"),
                        figures=[{"label": "Gross pay", "from": august.name, "sum": "Gross_Pay"},
                                 {"label": "Total later", "calc": "{Gross pay}"}])
    review = work()
    review["roles"]["payroll"]["files"].append(august.name)
    review["strategy"]["due"] = "2026-09-05"
    missing = quick_answer.run({**request_data, "review": review})
    assert not missing["passed"] and ref in missing["review"]["outcomes_due"]
    review["outcomes"] = {ref: {"missing": "Still waiting for confirmation"}}
    limited = quick_answer.run({**request_data, "review": review})
    assert limited["passed"], limited.get("fix_all_of_these")
    assert ref in review_cycle.handoff(root, "Asha Traders")["verify_outcomes"]
    review["outcomes"] = {ref: {"figure": "Total later", "assessment": "Gross payroll increased."}}
    result = quick_answer.run({**request_data, "review": review})
    assert result["passed"], result.get("fix_all_of_these")
    assert result["review"]["outcomes"][ref]["actual"] == "55000.00"
    assert ref not in review_cycle.handoff(root, "Asha Traders")["verify_outcomes"]
    retry = quick_answer.run({**request_data, "review": review})
    assert retry["passed"] and retry["review"]["outcomes"] == result["review"]["outcomes"]
    assert ref not in review_cycle.handoff(root, "Asha Traders")["verify_outcomes"]


def test_unresolved_lead_and_stale_peer_reply_prevent_final(request_data: Row, monkeypatch: pytest.MonkeyPatch) -> None:
    def scan(*args: Any, **kwargs: Any) -> Row:
        return {"found": [{"for": "payroll", "check": f"Check employee {i}"} for i in range(5)]}

    monkeypatch.setattr(suspicious_leads, "review", scan)
    result = quick_answer.run({**request_data, "review": work()})
    assert not result["passed"] and len(result["review"]["leads"]) == 5
    leads = dict.fromkeys(result["review"]["leads"], {"file": "payroll_register.csv", "status": "explained",
                                                      "finding": "Each reference is distinct."})
    changed = quick_answer.run({**request_data, "review": {"leads": leads, "cfo": work()["cfo"]}})
    assert not changed["passed"] and not changed["review"]["progress"]["challenges"]
    final = quick_answer.run({**request_data, "review": {**work(), "leads": leads}})
    assert final["passed"], final.get("fix_all_of_these")


def test_recheck_changed_source_on_restart(request_data: Row) -> None:
    passed = quick_answer.run({**request_data, "review": work()})
    assert passed["passed"], passed
    bank = Path(request_data["records"]) / "bank.csv"
    bank.write_text(bank.read_text().replace("Rent", "Revised rent"))
    restart = _run("finance_operations.py", "next", "--brief")["handoff"]
    assert restart["active_sources_changed"]
    row = restart["department_history"]["owner_review"]["reviews"][0]
    assert row["status"] == "recheck_sources" and not row["checked_answer"]


def test_evaluator_refuses_changed_sources_or_missing_peer_reply(request_data: Row, tmp_path: Path) -> None:
    from eval.grade_business_months import inspect_firm

    folder = Path(request_data["records"])
    originals = tmp_path / "originals"
    originals.mkdir()
    (folder / "2026-07.csv").write_text("Item,Value\nCurrency,INR\n")
    for source in folder.glob("*.csv"):
        (originals / source.name).write_bytes(source.read_bytes())
    review = work()
    review["roles"]["treasury"]["files"].append("2026-07.csv")
    result = quick_answer.run({**request_data, "review": review})
    assert result["passed"], result.get("fix_all_of_these")
    report = inspect_firm(tmp_path, originals)
    assert report["reviews"]["2026-07"]["challenge_evidence"]
    review["challenges"][0]["response"] = ""
    assert not quick_answer.run({**request_data, "review": review})["passed"]
    assert not inspect_firm(tmp_path, originals)["reviews"]["2026-07"]["challenge_evidence"]
    (folder / "bank.csv").write_text("Changed source")
    assert inspect_firm(tmp_path, originals)["changed_originals"] == ["bank.csv"]


def test_duplicate_workspace_prefix_recovers_only_the_missing_alias(request_data: Row, tmp_path: Path) -> None:
    assert quick_answer.run({**request_data, "review": work()})["passed"]
    root = tmp_path / "workspace"
    db = root / ".findet-memory" / "index.sqlite3"
    with closing(sqlite3.connect(db)) as conn, conn:
        name, case_id = conn.execute("SELECT path,case_id FROM cases").fetchone()
        conn.execute("INSERT INTO cases SELECT 'workspace/' || path,case_id,company_id,business,period,store,scope,created_at FROM cases")
    before = db.read_bytes()
    args = ("finance_operations.py", "next", "--brief", "--case-id", case_id)
    result = _run(*args)
    assert result["index_status"] == "temporary_from_journal"
    assert result["handoff"]["department_history"]["owner_review"]["reviews"][0]["status"] == "complete"
    assert db.read_bytes() == before
    (root / "workspace" / name).mkdir(parents=True)
    assert "Select one indexed case" in _run(*args, expected=2)["error"]


def test_batches_continue_without_repeating_failed_work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    period = "2026-04"
    case = _case(tmp_path, period)
    plan = _write(tmp_path / "plan.json", {"modules": {
        "profitability": {"inputs": _profitability_inputs(tmp_path, period)},
        "collections": {"inputs": _collection_inputs(tmp_path, period, mismatch=True)},
        "payroll": {"inputs": {"payroll_register": str(tmp_path / "missing.csv")}}}})
    args = ("finance_department.py", "coverage", "--case-dir", case, "--plan", plan, "--batch-size", "1", "--until-blocked")
    result = _run(*args)
    assert len(result["runs"]) == 2 and not result["review_complete"]
    assert {name for r in result["runs"] for name in json.loads(Path(r["receipt"]).read_text())["workstreams"]} == {"profitability", "collections"}
    assert result["roles"]["payroll"]["gaps"] and not result["next_batch"]
    assert not _run(*args)["runs"]
    assert "cfo" not in department_reviews.state(tmp_path)["reviewed"]
