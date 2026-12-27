"""Founder path from an ordinary folder through an objection, decision and follow-up."""
from __future__ import annotations

import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

from pytest_support import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import department_reviews
import quick_answer
import review_cycle
import suspicious_leads
from finmath import FinDataError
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
    exclusions = {"controller": "No company accounts supplied", "payables": "No supplier documents",
                  "receivables": "No customer register", "tax": "No tax statement", "ca-cs": "No filing records",
                  "commercial": "No pricing records", "analytics": "No comparative periods", "planning": "No operating plan",
                  "strategy": "No proposed investment", "controls": "No approval population", "finance-systems": "No system log"}
    return {"roles": {
        **{key: {"status": "excluded", "reason": why} for key, why in exclusions.items()},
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


@pytest.mark.parametrize("span", ["2026-08", "2026-07 to 2026-08"])
@pytest.mark.parametrize("missing_index", [False, True])
def test_measure_only_later_evidence_and_keep_unknowns_open(
    request_data: Row, tmp_path: Path, span: str, missing_index: bool,
) -> None:
    first = quick_answer.run({**request_data, "review": work()})
    assert first["passed"], first
    ref = first["review"]["key"]
    root = tmp_path / "workspace"
    if missing_index:
        (root / ".findet-memory" / "index.sqlite3").rename(tmp_path / "july-index.sqlite3")
    records = Path(request_data["records"])
    august = records / "payroll_2026-08.csv"
    august.write_text("Date,Emp_Code,Gross_Pay\n2026-08-01,E07,30000\n2026-08-01,E08,25000\n")
    request_data.update(period=span, answer=request_data["answer"].replace("July", "August"),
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

@pytest.mark.parametrize("issue", ["placeholder", "no_reply", "currency_only", "unrelated_metric"])
def test_substantive_exchange(request_data: Row, issue: str) -> None:
    data = work()
    if issue == "placeholder":
        data["cfo"]["rulings"] = ["Not reviewed."]
    if issue == "no_reply":
        data["challenges"][0]["response"] = "Still investigating."
    if issue == "currency_only":
        data["roles"]["treasury"]["files"].append("company.csv")
        data["challenges"][0].update(file="company.csv", reply_file="company.csv")
    if issue == "unrelated_metric":
        data["strategy"]["metric"] = "Days outstanding"
    result = quick_answer.run_unsaved({**request_data, "review": data})
    assert not result["passed"]
    assert {"treasury", "payroll", "cfo"} <= set(result["review"]["role_checks"])
    for checks in result["review"]["role_checks"].values():
        assert checks["proactive_check"].strip()


def test_natural_decision_requests() -> None:
    assert review_cycle.scope({"question": "Review our finances end to end and find risks."}) == "full"
    for question in ("Can we close the books?", "Should we hire two developers?", "Can we make payroll?",
                     "Is it safe to pay the new bank account?"):
        assert review_cycle.scope({"question": question}) == "decision"


@pytest.mark.parametrize("ask", ["Leave me a short note for the manager.",
                                 "Leave me something the team can use to keep this under control."])
def test_requested_work_is_part_of_the_review(request_data: Row, ask: str) -> None:
    result = quick_answer.run_unsaved({**request_data, "review": work(), "question": request_data["question"] + " " + ask})
    assert not result["passed"] and "deliverables" in str(result["review"]["remaining"])


def test_private_note_must_be_preserved_before_signoff(request_data: Row, tmp_path: Path) -> None:
    request_data["question"] += " Also save a separate manager note."
    data = work()
    request_data["review"] = data
    assert not quick_answer.run_unsaved(request_data)["passed"]
    preview = quick_answer.run({**request_data, "answer": ""})
    case = Path(preview["case_dir"])
    data["deliverables"] = {"Manager note": "../escape.md"}
    with pytest.raises(FinDataError):
        quick_answer.run(request_data)
    data["deliverables"] = {"Manager note": "note.md"}
    assert not quick_answer.run(request_data)["passed"]
    note = case / "working" / "deliverables" / "note.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("  ")
    assert not quick_answer.run(request_data)["passed"]
    note.write_text("Manager draft. Trace the bank batch before paying.")
    result = quick_answer.run(request_data)
    assert result["passed"], result
    kept = result["review"]["preserved"]["Manager note"]
    assert kept["status"] == "private_unchecked" and kept["evidence"]
    note.write_text("Edited")
    assert (case / kept["file"]).read_text().startswith("Manager draft")
    root = tmp_path / "workspace"
    assert review_cycle.handoff(root, "Asha Traders")["reviews"][0]["status"] == "complete"
    (case / kept["file"]).write_text("Modified private copy")
    assert review_cycle.handoff(root, "Asha Traders")["reviews"][0]["status"] == "recheck_sources"


@pytest.mark.parametrize("change", ["different_label", "different_column", "different_filter"])
def test_other_amount_cannot_discharge_payroll_review(request_data: Row, tmp_path: Path, change: str) -> None:
    ref = quick_answer.run({**request_data, "review": work()})["review"]["key"]
    august = Path(request_data["records"]) / "payroll_2026-08.csv"
    august.write_text("Date,Emp_Code,Gross_Pay,Travel_Allowance\n2026-08-01,E07,30000,800\n2026-08-01,E08,25000,400\n")
    data = work()
    data["roles"]["payroll"]["files"].append(august.name)
    data["strategy"]["due"] = "2026-09-01"
    item = request_data["figures"][0]
    item["from"] = august.name
    if change == "different_column":
        item["sum"] = "Travel_Allowance"
    if change == "different_filter":
        item["where"] = {"Emp_Code": "E07"}
    request_data["figures"].append({"label": "Travel", "from": august.name, "sum": "Travel_Allowance"})
    label = "Travel" if change == "different_label" else "Gross pay"
    data["outcomes"] = {ref: {"figure": label, "assessment": "Different amount"}}
    result = quick_answer.run({**request_data, "period": "2026-08", "review": data,
                               "answer": request_data["answer"].replace("July", "August")})
    assert not result["passed"] and "same measure" in str(result["review"]["remaining"])
    assert ref in review_cycle.handoff(tmp_path / "workspace", "Asha Traders")["verify_outcomes"]


def test_broad_review_requires_a_disposition_for_unrouted_roles(request_data: Row) -> None:
    data = work()
    data["roles"].pop("strategy")
    failed = quick_answer.run_unsaved({**request_data, "review": data})
    assert not failed["passed"] and "strategy" in str(failed["review"]["remaining"])
    assert "strategy" in failed["review"]["role_checks"]
    complete = quick_answer.run_unsaved({**request_data, "review": work()})
    assert complete["passed"] and "strategy" in complete["review"]["excluded"]
    assert "strategy" in complete["review"]["not_assessed"] and "strategy" not in complete["departments"]["reviewed"]
    data["roles"] = {k: data["roles"][k] for k in ("payroll", "treasury")}
    data["scope"] = "decision"
    assert quick_answer.run_unsaved({**request_data, "question": "Can we make payroll?", "review": data})["passed"]


def test_earlier_rows_do_not_count_as_later_evidence(request_data: Row) -> None:
    prior = quick_answer.run({**request_data, "review": work()})["review"]["key"]
    wrong = Path(request_data["records"]) / "updated.csv"
    wrong.write_text("Date,Emp_Code,Gross_Pay\n2026-07-30,E07,30000\n2026-08-01,E08,25000\n")
    data = work()
    data["roles"]["payroll"]["files"].append(wrong.name)
    data["strategy"]["due"] = "2026-09-01"
    data["outcomes"] = {prior: {"figure": "Gross pay", "assessment": "Mixed periods included"}}
    result = quick_answer.run({**request_data, "period": "2026-07 to 2026-08",
                               "figures": [{"label": "Gross pay", "from": wrong.name, "sum": "Gross_Pay"}],
                               "review": data})
    assert not result["passed"] and prior in result["review"]["outcomes_due"]


def test_recover_due_work_from_journals_without_expanding_a_selected_case(
    request_data: Row, tmp_path: Path,
) -> None:
    import workspace_memory

    root = tmp_path / "workspace"
    july = quick_answer.run({**request_data, "review": work()})
    assert july["passed"]
    key = july["review"]["key"]
    (root / ".findet-memory" / "index.sqlite3").rename(tmp_path / "prior-index.sqlite3")
    assert not workspace_memory.case_directory(root)
    assert key in review_cycle.handoff(root, "Asha Traders")["verify_outcomes"]
    assert not review_cycle.history(root, "Other firm")
    assert not workspace_memory.case_directory(root)
    other = quick_answer.run({**request_data, "business": "Other firm", "review": work()})
    assert other["passed"]
    assert key in review_cycle.history(root, "Asha Traders")
    selected = [root / row["path"] for row in workspace_memory.case_directory(root)]
    assert len(selected) == 1
    with workspace_memory.journal_view(root, selected):
        assert not review_cycle.history(root, "Asha Traders")


def test_team_report_keeps_scope_drafts_and_independent_objections(request_data: Row) -> None:
    data = work()
    request_data["review"] = data
    preview = quick_answer.run({**request_data, "answer": ""})
    case = Path(preview["case_dir"])
    note = case / "working" / "deliverables" / "hand.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("Trace payroll before any release.")
    data["deliverables"] = {"Manager draft": note.name}
    data["assurance"] = {"mode": "host_peer", "coverage": "Bank and register tested",
                         "dissent": "Settlement still unclear", "resolution": "Obtain trace",
                         "open": ["No batch evidence"]}
    stopped = quick_answer.run(request_data)
    assert not stopped["passed"] and stopped["team"]["open_full_reviews"]
    assert (case / stopped["review"]["drafts"]["Manager draft"]["file"]).read_text() == note.read_text()
    narrowed = quick_answer.run({**request_data, "question": "Can I release payroll?",
                                 "review": {**work(), "scope": "decision"}})
    assert narrowed["passed"] and narrowed["team"]["open_full_reviews"] == [stopped["review"]["key"]]
    report = Path(narrowed["team"]["report"]).read_text(encoding="utf8")
    assert all(x in report for x in ("No batch evidence", "Manager draft", "Decision only", "Full review", "payroll_register.csv"))
    data["assurance"]["open"] = []
    data["assurance"]["resolution"] = "Hold until settlement is proven"
    final = quick_answer.run(request_data)
    assert final["passed"] and not final["team"]["open_full_reviews"]
    data.pop("assurance")
    data["roles"]["payroll"]["finding"] = "Changed gross amount interpretation"
    assert not quick_answer.run(request_data)["passed"]


def test_issue_must_name_a_checked_source_and_remain_in_the_report(request_data: Row) -> None:
    data = work()
    request_data["review"] = data
    issue = {"file": "invented.csv", "locator": "E07", "finding": "Settlement needs tracing",
             "next": "Find a bank reference"}
    data["roles"]["payroll"]["issues"] = [issue]
    assert not quick_answer.run(request_data)["passed"]
    issue["file"] = "payroll_register.csv"
    result = quick_answer.run(request_data)
    assert result["passed"]
    assert issue["finding"] in Path(result["team"]["report"]).read_text(encoding="utf8")


def test_compact_output_keeps_blockers_and_file_needs(request_data: Row, tmp_path: Path,
                                                      capsys: pytest.CaptureFixture[str]) -> None:
    req = tmp_path / "request.json"
    data = work()
    data["roles"]["tax"] = {"status": "blocked", "reason": "Missing tax exports", "owner": "Accountant", "due": "2026-08-15"}
    req.write_text(json.dumps({**request_data, "answer": "", "review": data}))
    for flag in ([], ["--brief"]):
        quick_answer.main(["--file", str(req), *flag])
        out = json.loads(capsys.readouterr().out)
        assert out["review"]["blocked"]["tax"] == "Missing tax exports"
        assert out["review"]["files"] and Path(out["team"]["report"]).is_file()
        assert ("role_checks" in out["review"]) == (not flag)


def test_saved_report_includes_standalone_notes_only_for_this_company(request_data: Row) -> None:
    preview = quick_answer.run({**request_data, "review": work(), "answer": ""})
    case = Path(preview["case_dir"])
    records = Path(request_data["records"])
    separate = department_reviews.save(case, {"payroll": "Recheck departing staff"}, records)
    assert separate["reviewed"] == ["payroll"]
    other = quick_answer.run({**request_data, "business": "Other concern", "review": work()})
    assert "Recheck departing staff" not in Path(other["team"]["report"]).read_text(encoding="utf8")
    same = quick_answer.run({**request_data, "review": work()})
    assert "Recheck departing staff" in Path(same["team"]["report"]).read_text(encoding="utf8")


def test_department_display_resolves_only_completed_figures(request_data: Row) -> None:
    data = work()
    data["roles"]["payroll"]["finding"] = "Gross pay {Gross pay}. Seek evidence for {missing item}."
    result = quick_answer.run({**request_data, "review": data})
    assert result["passed"] and result["review"]["complete"]
    path = Path(result["team"]["report"])
    shown = path.read_text(encoding="utf-8")
    assert "{Gross pay}" not in shown and "50,000" in shown
    assert "[unresolved figure: missing item]" in shown
    assert "{Gross pay}" in (path.parents[1] / "investigation-log.jsonl").read_text(encoding="utf-8")
    assert quick_answer.run({**request_data, "business": "Elsewhere", "review": work()})["passed"]
    assert path.read_text(encoding="utf-8") == shown


def test_short_review_reuses_one_report_and_preserves_next_steps(request_data: Row) -> None:
    data = {**request_data, "review": {"scope": "full"}, "answer": ""}
    first = quick_answer.run(data)
    second = quick_answer.run(data, brief=True)
    assert first["review"]["role_checks"] and "role_checks" not in second["review"]
    assert first["team"]["report"] == second["team"]["report"]
    for field in ("key", "leads", "files", "remaining", "blocked", "not_assessed", "outcomes_due"):
        assert first["review"][field] == second["review"][field]
    ephemeral = quick_answer.run_unsaved(data)
    assert "team" not in ephemeral and "case_dir" not in ephemeral
    assert ephemeral["review"]["role_checks"]


def test_review_journal_rejects_redirected_log(request_data: Row) -> None:
    import os

    first = quick_answer.run({**request_data, "review": work()})
    case = Path(first["team"]["report"]).parents[1]
    original = case / "investigation-log.jsonl"
    try:
        os.link(original, case / "second-name")
    except OSError:
        pytest.skip("Hard links unavailable in this workspace")
    with pytest.raises(FinDataError, match="original case journal"):
        review_cycle.history(case.parents[1], request_data["business"])
