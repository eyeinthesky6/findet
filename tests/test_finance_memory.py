from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import _case, _run, _scope, _write
from test_finance_tasks import _approve, _task, _tasks

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from state_store import FinDetStateStore  # noqa: E402
from checks.process_gaps import check_process_gaps


def test_receipt_reference_alone_or_different_supplier_cannot_prove_delivery() -> None:
    payment = {**_scope("2026-04"), "payment_id": "P", "invoice_id": "I", "supplier_id": "S",
               "amount": "5000", "item_type": "service"}
    proof = {**_scope("2026-04"), "invoice_id": "I", "supplier_id": "S"}
    for changes in ({}, {"accepted_by": "Customer", "supplier_id": "Other"},
                    {"accepted_by": "Customer", "accepted": False}, {"grn_id": "G"}):
        report = check_process_gaps(payments=[payment], receipts=[{**proof, **changes}])
        assert report["control_coverage"]["receipt_verified"] == 0
        assert report["findings"][0]["kind"] == "process_gap_missing_independent_receipt"
    good = check_process_gaps(payments=[payment], receipts=[{**proof, "accepted_by": "Customer"}])
    assert good["control_coverage"]["receipt_verified"] == 1


def test_conflicting_approval_rows_do_not_clear_payment_or_hide_a_late_self_approval() -> None:
    payment = {"payment_id": "P1", "amount": "1000", "currency": "INR", "date": "2026-04-10", "released_by": "Sam"}
    early = {"payment_id": "P1", "approved_date": "2026-04-08", "approved_by": "Pat", "currency": "INR"}
    late = {**early, "approved_date": "2026-04-11", "approved_by": "Sam"}
    for chain in ([early, late], [late, early], [{**early, "approved": False}],
                  [{**early, "approval_status": "rejected"}], [{**early, "approved_by": ""}],
                  [{**early, "approved_date": "2026-04-10"}]):
        result = check_process_gaps(payments=[payment], approvals=chain)
        assert result["control_coverage"]["approval_verified"] == 0
        assert any("P1" in gap["detail"] for gap in result["coverage_limitations"])
    result = check_process_gaps(payments=[payment], approvals=[late])
    assert {f["kind"] for f in result["findings"]} == {
        "process_gap_same_actor_approval_release", "process_gap_post_payment_approval"}
    assert sum(f["excess_amount"] is not None for f in result["findings"]) == 1
    assert check_process_gaps(payments=[payment], approvals=[early])["control_coverage"]["approval_verified"] == 1


def test_independent_service_coverage_across_two_closes() -> None:
    for month, total in (("2026-04", 10), ("2026-05", 12)):
        payments = [{**_scope(month), "payment_id": f"P{i}", "invoice_id": f"I{i}", "assigned_by": "Dispatcher",
                     "amount": "2000", "item_type": "service"} for i in range(1, total + 1)]
        proof = [{**_scope(month), "invoice_id": f"I{i}", "accepted_by": "Customer" if i <= total - 2 else "Dispatcher"}
                 for i in range(1, total + 1)]
        if total == 12:
            for item in proof[-2:]:
                item.update(exception_due="2026-05-30", exception_allowed="true")
            proof[-2].update(reviewed_by="Owner", reviewed_on="2026-05-29", review_reference="signed-register:11")
        review = check_process_gaps(payments=payments, receipts=proof)
        assert review["control_coverage"]["receipt_verified"] == (8 if total == 10 else 11)
        assert review["control_coverage"]["reviewed_exceptions"] == (0 if total == 10 else 1)
        assert len(review["findings"]) == (2 if total == 10 else 1)
        assert all(f["status"] == "unexplained_anomaly" for f in review["findings"])
        assert f"P{total}" in review["findings"][-1]["calculation"]
        if total == 12:
            proof[-2]["reviewed_by"] = "Dispatcher"
            assert check_process_gaps(payments=payments, receipts=proof)["control_coverage"]["receipt_verified"] == 10


def _inbox(case: Path, mode: str = "advanced") -> list[dict[str, Any]]:
    _run("case_manager.py", "resume", "--case-dir", case, "--json")
    value = _run("case_manager.py", "inbox", "--case-dir", case, "--mode", mode)["items"]
    assert isinstance(value, list)
    return value


def _check(case: Path, payment: str = "P-1", approved: bool = False, complete: bool = True) -> None:
    scope = _scope("2026-04")
    p = _write(case / "working/payments.json", [{**scope, "payment_id": payment, "date": "2026-04-10", "amount": "1000"}])
    a = _write(case / "working/approval.json", [{**scope, "payment_id": payment if approved else "other",
                                                "approved_date": "2026-04-08", "approved_by": "Pat"}])
    policy = _write(case / "working/policy.json", [{**scope, "payment_id": payment,
                    "policy_status": "pre_payment_required", "approval_records_complete": complete}])
    out = case / "working/gaps.json"
    _run("verify_checks.py", "process-gaps", "--payments", p, "--approvals", a, "--case-dir", case,
         "--out", out, "--default-currency", "INR", *(["--approval-evidence", policy] if approved else []))
    _run("triage.py", "--input", out, "--case-dir", case)


def test_uncertain_approval_and_correction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    _check(case)
    item, = _inbox(case)
    assert item["state"] == "waiting_for_info" and item["trust_status"] == "unknown"
    assert item["citations"] and "P-1" in item["recommended_action"]
    _check(case, "P-2", approved=True)
    assert _inbox(case)
    _check(case, approved=True, complete=False)
    assert _inbox(case)
    _check(case, approved=True)
    assert not _inbox(case)
    _check(case)
    assert _inbox(case)[0]["trust_status"] == "unknown"


def test_resume_keeps_owner_review(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    _check(case)
    store = FinDetStateStore(tmp_path / "state")
    with store._connect() as conn:
        row = dict(conn.execute("SELECT * FROM control_gaps").fetchone())
    store.upsert_control_gap(**{k: row[k] for k in ("company_id", "gap_id", "case_id", "process_name",
                                                    "gap_type", "applicable_control")},
                             sop_notes="prior decision", compensating_control="weekly review", remediation_status="closed")
    assert not _inbox(case)
    with store._connect() as conn:
        saved = conn.execute("SELECT sop_notes, compensating_control, remediation_status FROM control_gaps").fetchone()
        assert tuple(saved) == ("prior decision", "weekly review", "closed")
    recalled = _memory(case, "recall", "--search", "prior decision")
    assert recalled["matching_controls"][0]["remediation_status"] == "closed"
    assert "owner_baseline" not in recalled


def test_inbox_follows_task_agenda(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    _task(case, "salary-return", "--owner", "Payroll", "--due-at", "2020-01-01T10:00+05:30")
    _task(case, "follow-up", "--depends-on", "salary-return")
    agenda = _tasks(case, "agenda")["items"]
    for mode in ("simple", "advanced"):
        first, second = _inbox(case, mode)
        assert first["state"] == "needs_you" and first["due"] and first["owner"] == "Payroll"
        assert first["due_at"] == agenda[0]["due_at"]
        assert second["state"] == "waiting_for_info" and second["waiting_for"] == ["salary-return"]
    _task(case, "salary-return", status="done")
    assert _inbox(case)[0]["state"] == "needs_you"


def _memory(case: Path, command: str, *args: str | Path, expected: int = 0) -> dict[str, Any]:
    return _run("finance_memory.py", command, "--case-dir", case, *args, expected=expected)


def test_strategy_advice_is_not_an_outcome_or_owner_direction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    april = _case(tmp_path, "2026-04")
    topic = ("--topic", "growth/distribution")
    trial = (*topic, "--kind", "proposal", "--text", "Offer a cancellable trial before leasing.",
             "--perspective", "strategy", "A dealer trial could preserve the sales window.",
             "--perspective", "treasury", "Protect the payroll dates before paying a deposit.",
             "--next-check", "Reconsider after a funded order.")
    assert "error" in _memory(april, "note", *trial, "--basis", "case_evidence", expected=2)
    assert "error" in _memory(april, "note", *trial, "--perspective", "strategy", "Duplicate", expected=2)
    assert "error" in _memory(april, "note", *topic, "--kind", "outcome", "--text", "Improved",
                              "--basis", "practice", expected=2)
    _memory(april, "note", *trial, "--basis", "practice")
    may = _case(tmp_path, "2026-05")
    preview = _memory(may, "recall", *topic, "--brief")
    row, = preview["history"]
    assert preview["preview_only"] and "owner_baseline" not in preview
    assert row["roles"] == ["strategy", "treasury"] and row["source_status"] == "unverified"
    assert row["basis"] == "practice" and "event" not in row and "payroll" not in str(row)
    proposal = _memory(may, "recall", *topic)["history"][0]["event"]
    assert "payroll" in proposal["perspectives"]["treasury"] and "funded order" in proposal["next_check"]
    choice = _memory(may, "prepare", *topic, "--kind", "accepted", "--text", "Trial with a deposit cap",
                     "--owner", "Founder", "--effective", "2026-05-01")
    _memory(may, "confirm", "--approval-ref", _approve(may, choice))
    _memory(may, "note", *topic, "--kind", "proposal", "--text", "Consider a lease later.")
    later = _memory(may, "recall", *topic, "--brief", "--limit", "1")
    assert later["owner_baseline"]["summary"] == "Trial with a deposit cap"
    assert later["history"][0]["basis"] == "hypothesis" and not later["execution_authorized"]


def test_scoped_control_pages_beyond_startup_preview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    april = _case(tmp_path, "2026-04")
    store = FinDetStateStore(tmp_path / "state")
    for i in range(14):
        store.upsert_control_gap(company_id="IN-MAKER", case_id="close-2026-04", gap_id=f"g{i:02d}",
                                 process_name="Supplier refunds", gap_type="evidence_incomplete",
                                 applicable_control="Confirm credits", sop_notes=f"Private note {i}",
                                 remediation_status="closed" if i == 12 else "open",
                                 review_scope=_scope("2026-05" if i == 13 else "2026-04"))
    ctx = store.load_control_context("IN-MAKER")
    assert len(ctx["open_control_gaps"]) == 10 and ctx["open_control_gap_count"] == 13
    assert all(r["has_sop_notes"] for r in ctx["open_control_gaps"]) and "Private note" not in str(ctx)
    page = _memory(april, "recall", "--controls", "--brief")
    assert page["next_control_offset"] == 10 and "Private note" not in str(page)
    tail = _memory(april, "recall", "--controls", "--offset", "10")
    assert "next_control_offset" not in tail and not tail["history"]
    assert [r["sop_notes"] for r in tail["matching_controls"]] == [f"Private note {i}" for i in (10, 11, 12)]
    assert tail["matching_controls"][-1]["remediation_status"] == "closed"
    assert "error" in _memory(april, "recall", "--controls", "--limit", "-1", expected=2)


def test_decisions_across_two_closes_and_changed_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    april = _case(tmp_path, "2026-04")
    topic = ("--topic", "supplier/trips")
    doc = tmp_path / "procedure.md"
    doc.write_text("Owner reviews exceptions weekly", encoding="utf-8")
    evidence = _run("case_manager.py", "add-evidence", "--case-dir", april, "--file", doc,
                    "--source-owner", "Owner", "--period", "2026-04", "--independence", "internal_accounting")["evidence_id"]
    assert _memory(april, "note", *topic, "--kind", "proposal", "--text", "Check each trip")["revision"] == 1
    def confirm(case: Path, data: dict[str, Any]) -> dict[str, Any]:
        ref = _approve(case, data)
        return _memory(case, "confirm", "--approval-ref", ref)
    declined = _memory(april, "prepare", *topic, "--kind", "declined", "--text", "Daily review is not feasible")
    assert confirm(april, declined)["revision"] == 2
    change = _memory(april, "prepare", *topic, "--kind", "accepted", "--text", "Weekly review",
                     "--owner", "Founder", "--effective", "2026-05-01", "--review-on", "2026-06-01",
                     "--evidence-id", evidence, "--next-check", "Count unsupported trips")
    fake = _approve(april, change, source="assistant")
    assert "error" in _memory(april, "confirm", "--approval-ref", fake, expected=2)
    assert confirm(april, change)["execution_authorized"] is False
    assert "owner_baseline" not in _memory(april, "recall", *topic)
    may = _case(tmp_path, "2026-05")
    current = _memory(may, "recall", *topic)
    assert current["owner_baseline"]["status"] == "accepted"
    assert current["history"][1]["event"]["kind"] == "declined"
    assert _run("case_manager.py", "resume", "--case-dir", may, "--json")["finance_topics"][0]["revision"] == 3
    assert _run("finance_operations.py", "next")["workspace_memory"]["finance_topics"][0]["revision"] == 3
    assert "error" in _memory(may, "note", *topic, "--kind", "outcome", "--text", "No issues", expected=2)
    _memory(may, "note", *topic, "--kind", "lesson", "--text", "Watch night shifts")
    assert _memory(may, "recall", *topic)["owner_baseline"]["revision"] == 3
    assert _memory(may, "recall", "--search", "feasible")["history"][0]["revision"] == 2
    doc.write_text("Changed the reviewer", encoding="utf-8")
    assert _memory(may, "recall", *topic)["owner_baseline"]["status"] == "revalidate"
    withdrawal = _memory(may, "prepare", *topic, "--kind", "withdrawn", "--text", "Stop", "--effective", "2026-05-20")
    confirm(may, withdrawal)
    assert _memory(may, "recall", *topic)["owner_baseline"]["status"] == "withdrawn"
    assert len(_memory(april, "recall", *topic)["history"]) == 3


def test_older_store_migration_and_scoped_recall(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    store = FinDetStateStore(tmp_path / "state")
    _check(case)
    with store._connect() as conn:
        conn.execute("DROP TABLE finance_history")
        conn.execute("ALTER TABLE control_gaps DROP COLUMN observation_hash")
        conn.execute("ALTER TABLE information_needs DROP COLUMN task_json")
        conn.execute("DROP TABLE previous_values")
        conn.execute("DROP TABLE resource_directory")
        conn.execute("ALTER TABLE decisions DROP COLUMN followup_goal_id")
        conn.execute("ALTER TABLE financial_facts DROP COLUMN registration_id")
        conn.execute("ALTER TABLE financial_facts DROP COLUMN jurisdiction")
        conn.execute("DELETE FROM schema_migrations WHERE version>=7")
    assert _inbox(case)[0]["trust_status"] == "unknown"
    assert store.schema_version() == 12
    scope = _scope("2026-04")
    assert store.recall("IN-MAKER", scope)
    assert not store.recall("another", scope)
    for key, value in (("currency", "USD"), ("entity_id", "OTHER"), ("registration_id", "TX-OTHER")):
        assert not store.recall("IN-MAKER", {**scope, key: value})
    store.backup_state(tmp_path / "backup")
    FinDetStateStore.restore_state(tmp_path / "backup", tmp_path / "restored")
    assert FinDetStateStore(tmp_path / "restored").recall("IN-MAKER", scope) == store.recall("IN-MAKER", scope)


def test_late_response_cannot_replace_newer_decision_or_revive_expired_rule(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    key = ("--topic", "collections/credits")
    original = _memory(case, "prepare", *key, "--kind", "accepted", "--text", "Check remittance",
                       "--effective", "2026-04-02", "--expires", "2026-04-20", "--owner", "Finance")
    stale = _memory(case, "prepare", *key, "--kind", "declined", "--text", "No change")
    ref = _approve(case, original)
    for _ in range(2):
        assert _memory(case, "confirm", "--approval-ref", ref)["revision"] == 1
    assert "changed" in _memory(case, "confirm", "--approval-ref", _approve(case, stale), expected=2)["error"]
    assert "owner_baseline" not in _memory(case, "recall", *key, "--as-of", "2026-04-01")
    assert _memory(case, "recall", *key, "--as-of", "2026-04-15")["owner_baseline"]["status"] == "accepted"
    assert _memory(case, "recall", *key)["owner_baseline"]["status"] == "expired"
