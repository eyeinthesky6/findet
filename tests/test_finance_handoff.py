"""Fresh CLI sessions over one private workspace. No chat state or implicit consent."""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import _case, _collection_inputs, _run, _write
from test_finance_operations import _approve, _dashboard
from test_finance_tasks import _task
from test_statement_claims import _preview, _save


def _next(*flags: str | Path) -> dict[str, Any]:
    return _run("finance_operations.py", "next", "--brief", *flags)


def test_older_payroll_dependency_remains_visible_and_clears(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    jan = _case(tmp_path, "2026-01")
    _task(jan, "bank", "--handling", "agent")
    _task(jan, "payroll", "--depends-on", "bank", "--due-at", "2026-02-02T12:00:00+05:30")
    feb = _case(tmp_path, "2026-02")
    inbox = _run("case_manager.py", "inbox", "--case-dir", feb)
    assert inbox["total_count"] == 2
    view = _next()
    assert view["workspace_memory"]["active_case"]["case_id"] == "close-2026-02"
    first = view["handoff"]["next_authorized_review"]
    assert first["id"] == "bank" and first["needed_by"].startswith("2026-02-02")
    assert not _next("--since", view["handoff"]["revision"])["changed"]
    with closing(sqlite3.connect(tmp_path / "state" / "findet_state.sqlite3")) as conn, conn:
        conn.execute("DELETE FROM information_needs WHERE case_id='close-2026-01'")
    interrupted = _next()["handoff"]
    assert interrupted["next_authorized_review"] == first
    assert interrupted["projection"]["out_of_sync"] == 1
    assert _run("case_manager.py", "inbox", "--case-dir", feb)["total_count"] == 0
    assert _next("--resume")["handoff"]["projection"]["repaired"] == 1
    assert _next("--recover")["handoff"]["projection"]["out_of_sync"] == 0
    assert _run("case_manager.py", "inbox", "--case-dir", feb)["total_count"] == 2
    _task(jan, "bank", "--outcome", "Confirmed returned credit", status="done")
    assert _next("--since", view["handoff"]["revision"])["changed"]
    queue = _next()["handoff"]
    assert queue["last_completed"]["id"] == "bank" and queue["status"] == "waiting"
    assert queue["items"][0]["id"] == "payroll"
    _task(jan, "payroll", "--outcome", "Settled credit confirmed", status="done")
    assert _run("case_manager.py", "inbox", "--case-dir", feb)["total_count"] == 0
    assert _next()["handoff"]["status"] == "clear"


def test_statement_link_replay_and_correction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source, keys = _preview(tmp_path, monkeypatch)
    review = _save(source, keys[:2])
    assert "Resume" in _save(source, keys[:2][::-1], 1)["error"]
    assert _next()["handoff"]["items"][0]["step"] == "confirm_company"
    args = ("statement_review.py", "--bind-case", review["case_dir"], "--business", "Harbour Group",
            "--company-id", "Harbour", "--entity-id", "Harbour", "--jurisdiction", "UK")
    linked = _run(*args)["proposal"]
    assert linked == _run(*args)["proposal"]
    assert _run(*args, "--company-id", "Another", expected=1)["error"]
    view = _next()["handoff"]
    assert view["total"] == 1 and view["items"][0]["id"] == linked["decision_id"]
    assert view["items"][0]["step"] == "review_decision"
    assert view["items"][0]["decision_status"] == "proposed" and view["items"][0]["evidence_ids"]
    focus = _next("--focus", view["questions"][0]["id"])["handoff"]
    assert focus["objective"] == "How are we doing?"
    assert focus["questions"][0]["decision_id"] == linked["decision_id"]
    source.write_text(source.read_text().replace("125", "126"))
    view = _next()["handoff"]
    assert view["next_authorized_review"]["step"] == "refresh_evidence"
    assert view["items"][1]["requires_refresh"]


def test_preapproved_inbox_sees_new_month_without_new_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    _dashboard(inbox / "2026-04", "2026-04")
    policy, ref = _approve(case, inbox, "--module", "dashboard_review", "--reuse-plan",
                           "--question", "Are depot totals current?", "--challenge", "Check the reporting cutoff.",
                           "--verify", "Compare with posted credits.")
    assert "template" in policy
    _run("finance_operations.py", "enroll", "--case-dir", case, "--approval-ref", ref)
    tick = ("finance_operations.py", "tick", "--check-now")
    assert _run(*tick)["work"][0]["status"] == "advanced"
    may = inbox / "2026-05"
    _dashboard(may, may.name)
    (may / "plan.json").unlink()
    work, = _run(*tick)["work"]
    assert work["status"] == "advanced" and Path(work["receipt"]).is_file()
    assert json.loads(Path(work["receipt"]).read_text(encoding="utf8"))["objectives"]["custom"]["question"] == policy["inquiry"]["question"]
    topic = _next()["handoff"]["questions"][0]
    assert topic["case_id"] == Path(work["case_dir"]).name
    assert _run(*tick)["work"] == []
    assert _next("--case-id", "close-2026-04")["workspace_memory"]["active_case"]["case_dir"] == str(case)
    _write(may / "plan.json", {"modules": {}})
    denied, = _run(*tick)["work"]
    assert "differs" in denied["reason"] and "receipt" not in denied
    assert "template" not in json.dumps(_next())


def test_owner_questions_use_real_modules_and_open_an_investigation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    catalog = _run("finance_department.py", "catalog", "--objectives")["objectives"]
    for key, spec in catalog.items():
        plan = _run("finance_department.py", "plan", "--case-dir", case, "--objective", key)
        assert set(plan["workstreams"]) == set(spec["checks"])
        assert plan["objectives"][key]["unresolved"]
        assert plan["objectives"][key]["next_check"]
    mapped = _collection_inputs(tmp_path, "2026-04", mismatch=True)
    file = _write(tmp_path / "confirmed.json", {"modules": {"collections": {"inputs": mapped}}})
    result = _run("finance_department.py", "run", "--case-dir", case, "--plan", file,
                  "--objective", "collections", "--brief")
    assert result["objectives"]["collections"]["workstream"] == "collections"
    first = _next()["handoff"]["next_authorized_review"]
    assert first["step"] == "review_exceptions" and first["id"] == "finance-close-collections"
    _task(case, first["id"], "--outcome", "Reviewed mismatch, settlement file required",
          "--blocker", "Missing settlement", status="blocked")
    assert all(item["step"] != "review_exceptions" for item in _next()["handoff"]["items"])
    source = tmp_path / "settlement.txt"
    source.write_text("Batch correction received")
    _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source, "--task-id", first["id"],
         "--source-owner", "Accounts", "--period", "2026-04", "--independence", "internal_accounting")
    assert _next()["handoff"]["next_authorized_review"]["step"] == "review_new_evidence"


def test_entity_choice_precedes_paging_and_older_work_survives(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    jan = _case(tmp_path, "2026-01")
    for number in range(7):
        _task(jan, f"invoice-{number}", "--handling", "agent")
    for month in range(2, 8):
        _case(tmp_path, f"2026-0{month}")
    _run("case_manager.py", "init", "--case-id", "other", "--title", "Other",
         "--concern", "Review payment", "--period", "2025-01", "--business", "Other",
         "--objective", "Review payment", "--authorized-root", tmp_path)
    assert _next()["status"] == "select_case"
    first = _next("--company-id", "IN-MAKER")["handoff"]
    second = _next("--company-id", "IN-MAKER", "--offset", str(first["next_offset"]))["handoff"]
    assert len({row["id"] for row in first["items"] + second["items"]}) == first["total"] == 7
    assert second["next_offset"] is None
    assert _next("--case-id", "other")["handoff"]["total"] == 0
    board = tmp_path / "2026-02" / "tasks.json"
    board.rename(board.with_suffix(".unavailable"))
    degraded = _next("--company-id", "IN-MAKER")["handoff"]
    assert degraded["evidence_alerts"] == 1
    assert degraded["next_authorized_review"]["case_id"] == "close-2026-01"


def test_unlisted_question_recovered_outside_latest_month(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    args = ("finance_department.py", "run", "--case-dir", case, "--module", "collections",
            "--question", "Did the festival rebate reach our dealers?", "--brief")
    assert _run(*args, expected=2)["error"]
    response = _run(*args, "--verify", "Match the credit to the dealer statement.",
                    "--challenge", "Could a later invoice already include the rebate?")
    result = response["objectives"]["custom"]
    assert result["unresolved"] and result["checks"] == ["collections"]
    assert "dealer" in result["verify"] and "invoice" in result["challenge"]
    _case(tmp_path, "2026-05")
    view = _next()
    topic = view["handoff"]["questions"][0]
    assert topic["case_id"] == "close-2026-04" and topic["question"] == result["question"]
    assert view["workspace_memory"]["active_case"]["case_id"] == "close-2026-05"
    focused = _next("--focus", topic["id"])
    assert focused["workspace_memory"]["active_case"]["case_id"] == "close-2026-04"
    assert focused["handoff"]["questions"][0]["challenge"] == result["challenge"]
    assert _run("finance_operations.py", "next", "--company-id", "OTHER", "--focus", topic["id"], expected=2)["error"]


def test_decision_outcome_follows_the_company_across_months(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    original = _case(tmp_path, "2026-01")
    def proof(case: Path, note: str) -> str:
        path = tmp_path / (case.name + ".txt")
        path.write_text(note)
        value = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", path,
                    "--source-owner", "Bank", "--period", case.name, "--independence", "independent_financial")["evidence_id"]
        assert isinstance(value, str)
        return value
    ref = proof(original, "Supplier credit pending")
    chosen = _run("finance_decisions.py", "propose", "--case-dir", original, "--key", "return",
                  "--title", "Supplier credit", "--action", "Match the refund to the bank",
                  "--owner-role", "Payables", "--due-date", "2026-02-10", "--evidence-id", ref)
    def update(case: Path, status: str, note: str, evidence: list[str]) -> None:
        payload = {"status": status, "note": note, "decision_id": chosen["decision_id"], "evidence_ids": evidence}
        approval = _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "approval",
                        "--source", "user", "--text", json.dumps(payload))
        _run("finance_decisions.py", "record", "--case-dir", case, "--approval-ref", approval["id"])
    update(original, "accepted", "Check incoming credits", [])
    _task(original, "credit", "--owner", "Payables", "--handling", "agent")
    data = {"observation": "The credit is still open.", "recommendation": "Match the bank before outreach.",
            "alternative": "Wait for the next statement.", "audience": "Accounts",
            "draft": "Please confirm whether the supplier credit reached our bank.",
            "follow_up": "Match the posting to the invoice.", "evidence_ids": [ref]}
    draft = _run("finance_tasks.py", "brief", "--role", "payables", "--case-dir", original, "--task-id", "credit",
                 "--payload-file", _write(original / "working" / "request.json", data), "--decision-id", chosen["decision_id"])
    assert Path(draft["file"]).suffix == ".txt"
    _task(original, "payroll", "--handling", "agent", "--due-at", "2026-01-31T17:00:00+05:30")
    feb = _case(tmp_path, "2026-02")
    assert _next()["handoff"]["next_authorized_review"]["id"] == "payroll"
    _task(original, "payroll", "--outcome", "Reviewed salary deadline", status="done")
    waiting = _next()["handoff"]
    assert waiting["items"][0]["step"] == "verify_outcome"
    assert waiting["next_authorized_review"]["step"] == "draft_recheck_sources"
    ref = proof(feb, "Credit received and matched")
    update(feb, "completed", "Bank reference matched", [ref])
    _case(tmp_path, "2026-03")
    assert _next()["handoff"]["next_authorized_review"]["step"] == "recheck_decision"
    _task(original, "credit", "--outcome", "Cancelled draft after matching credit", status="done")
    view = _next()["handoff"]
    assert view["total"] == 0
    assert view["last_decision_outcome"]["status"] == "completed"
    assert view["last_decision_outcome"]["case_id"] == "close-2026-02"
    (tmp_path / "2026-02.txt").write_text("Credit reversed")
    assert _next()["handoff"]["last_decision_outcome"]["requires_refresh"]
