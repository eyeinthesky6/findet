"""Decisions that cross roles, sessions, evidence revisions and legal scopes."""
from __future__ import annotations
from pathlib import Path
import json
from typing import Any

from pytest_support import pytest

from test_finance_close import _case, _run, _scope, _write
from test_finance_tasks import _approve, _draft, _task, _tasks
from test_company_year import _plan


@pytest.fixture
def april(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    return _case(tmp_path, "2026-04")


def _source(case: Path, name: str, *flags: str | Path) -> str:
    doc = case.parent / name
    doc.write_text(name, encoding="utf-8")
    value = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", doc,
                "--source-owner", "Supplier", "--independence", "unverified", "--period", "2026-04", *flags)["evidence_id"]
    assert isinstance(value, str)
    return value


@pytest.mark.parametrize("change", ["none", "other_task", "brief", "source", "new_record", "linked"])
def test_recheck_before_supplier_contact(april: Path, change: str) -> None:
    _task(april, "send", "--owner", "Payables")
    eid = _source(april, "supplier")
    data = {"observation": "Credit appears open.", "recommendation": "Check allocation.",
            "alternative": "Wait for the statement.", "audience": "Supplier", "draft": "Please confirm receipt.",
            "follow_up": "Trace the posting.", "evidence_ids": [eid]}

    def brief(role: str) -> None:
        _tasks(april, "brief", "--role", role, "--task-id", "send", "--payload-file",
               _write(april / "working" / "note.json", data))

    brief("payables")
    approval = _approve(april, _draft(april))
    if change == "source":
        (april.parent / "supplier").write_text("Applied already", encoding="utf-8")
    elif change == "other_task":
        _task(april, "training")
        _source(april, "training-schedule", "--task-id", "training")
    elif change == "new_record":
        _source(april, "unallocated-credit")
    elif change == "linked":
        _source(april, "offset", "--task-id", "send")
    elif change == "brief":
        data["recommendation"] = "Wait for the allocation. Do not contact the supplier."
        brief("controller")
    agenda = _tasks(april, "agenda")
    proposal = next(item["proposal"] for item in agenda["items"] if item["id"] == "send")
    if change in ("new_record", "linked"):
        assert proposal["status"] == "refresh_brief" and proposal["file"] is None
    if change in ("none", "other_task"):
        assert proposal["status"] == "draft_recheck_sources" and proposal["file"]
        assert _tasks(april, "claim", "--approval-ref", approval)["status"] == "claimed"
        assert "error" in _tasks(april, "claim", "--approval-ref", approval, expected=2)
    else:
        assert "changed" in _tasks(april, "claim", "--approval-ref", approval, expected=2)["error"]
        assert not _tasks(april, "agenda")["handoffs"]


def _propose(case: Path, owner: str, action: str, due: str, evidence: str, *flags: str | Path) -> dict[str, Any]:
    return _run("finance_decisions.py", "propose", "--case-dir", case, "--key", "pune", "--title", "Pune branch",
                "--action", action, "--owner-role", owner, "--due-date", due, "--evidence-id", evidence, *flags)


def _record(case: Path, choice: dict[str, Any], status: str, note: str, expected: int = 0) -> dict[str, Any]:
    ref = _approve(case, {"decision_id": choice["decision_id"], "status": status, "note": note})
    return _run("finance_decisions.py", "record", "--case-dir", case, "--approval-ref", ref, expected=expected)


def test_brief_keeps_decision_on_resume_even_without_prepare_flag(april: Path) -> None:
    _task(april, "send", "--owner", "Commercial")
    eid = _source(april, "terms")
    choice = _propose(april, "Commercial", "Ask for the breakdown", "2026-05-01", eid)
    _record(april, choice, "accepted", "Request a breakdown. No claim yet.")
    data = {"observation": "Allocation remains unclear.", "recommendation": "Ask for details.",
            "alternative": "Wait for statement.", "audience": "Supplier", "draft": "Please confirm allocation.",
            "follow_up": "Match the response.", "evidence_ids": [eid]}
    args = ("brief", "--role", "commercial", "--task-id", "send", "--payload-file",
            _write(april / "working" / "note.json", data))
    _tasks(april, *args, "--decision-id", choice["decision_id"])
    assert "original decision" in _tasks(april, *args, expected=2)["error"]
    prepared = _draft(april)
    assert prepared["decision_id"] == choice["decision_id"]
    before = _tasks(april, "agenda")["items"][0]
    assert before["ready"] and before["proposal"]["file"]
    ref = _approve(april, prepared)
    _record(april, choice, "rejected", "No follow-up needed")
    after = _tasks(april, "agenda")["items"][0]
    assert not after["ready"] and after["proposal"]["file"] is None
    assert after["proposal"]["status"] == "recheck_decision"
    assert "decision" in _tasks(april, "claim", "--approval-ref", ref, expected=2)["error"]
    assert not _tasks(april, "agenda")["handoffs"]


def test_new_treasury_objection_stops_approved_strategy_handoff(april: Path) -> None:
    _task(april, "send", "--owner", "Strategy")
    decision = _propose(april, "Strategy", "Request terms", "2026-05-01", _source(april, "request"))
    _record(april, decision, "accepted", "Request a quote only")
    payload = _write(april / "working" / "quote.json", {"account": "office@example.org", "to": "agent@example.org",
                                                        "subject": "Quote", "body": "Please confirm terms."})
    action = _tasks(april, "prepare", "--task-id", "send", "--kind", "email", "--payload-file", payload,
                    "--decision-id", decision["decision_id"])
    ref = _approve(april, action)
    other = _propose(april, "Treasury", "Check the deposit first", "2026-04-30", _source(april, "deposit"))
    assert "competing" in _tasks(april, "claim", "--approval-ref", ref, expected=2)["error"]
    assert not _tasks(april, "agenda")["handoffs"]
    _record(april, other, "rejected", "Quote has no commitment")
    may = _case(april.parent, "2026-05")
    _record(may, decision, "rejected", "Cancel the request")
    historical = _run("finance_decisions.py", "list", "--case-dir", april)["items"]
    assert next(item for item in historical if item["decision_id"] == decision["decision_id"])["status"] == "accepted"
    assert "decision" in _tasks(april, "claim", "--approval-ref", ref, expected=2)["error"]


def test_returnable_assets_control_proposal_survives_new_close(april: Path) -> None:
    record = april.parent / "returns.csv"
    record.write_text("crate,returned,refund\nC17,yes,pending\nC18,no,paid\n", encoding="utf-8")
    source = _run("case_manager.py", "add-evidence", "--case-dir", april, "--file", record,
                  "--source-owner", "Depot", "--period", "2026-04", "--independence", "internal_accounting")["evidence_id"]
    topic = ("--topic", "depot/refunds")
    cmd = ("finance_memory.py", "note", "--case-dir", april, *topic, "--kind", "proposal",
           "--text", "Refunds may be released before return confirmation.", "--owner", "Depot lead",
           "--evidence-id", source, "--step", source, "C18 shows paid with no return recorded.",
           "--step", "reported", "Drivers hand the crates back at the dock.",
           "--step", "inferred", "The dock log may arrive after the refund.",
           "--step", "control", "Match the signed return to the crate before releasing the deposit.",
           "--step", "exception", "Escalate missing signatures to the depot lead.",
           "--next-check", "Compare unmatched paid refunds at the next close.")
    assert "error" in _run(*cmd, "--step", "invalid", "Invented step", expected=2)
    proposal = _run(*cmd)
    assert _run(*cmd) == proposal and not proposal["execution_authorized"]
    doc = Path(proposal["document"])
    text = doc.read_text(encoding="utf-8")
    assert all(word in text for word in ("C18", "Reported", "To verify", "If the check fails", "returns.csv", "Depot lead"))
    may = _case(april.parent, "2026-05")
    recall = ("finance_memory.py", "recall", "--case-dir", may, *topic)
    full = _run(*recall)
    assert "owner_baseline" not in full and full["history"][0]["event"]["document"] == doc.relative_to(april).as_posix()
    assert full["history"][0]["document_file"] == str(doc)
    assert _run(*recall, "--brief")["history"][0]["process_steps"] == 5
    doc.write_text("local change", encoding="utf-8")
    changed = _run(*recall)["history"][0]
    assert changed["revalidate"] and changed["document_status"] == "review_required" and "document_file" not in changed
    assert "changed" in _run(*cmd, expected=2)["error"]
    record.write_text("revised", encoding="utf-8")
    assert _run(*recall)["history"][0]["revalidate"]


@pytest.mark.parametrize("reverse", [True, False])
def test_owner_can_compare_opposing_views_across_restart(april: Path, reverse: bool) -> None:
    for category, title in [("controls", "Check vendor details"), ("growth", "Open Pune")]:
        _run("case_manager.py", "set-goal", "--case-dir", april, "--goal-id", category,
             "--category", category, "--title", title)
    options = [("Strategy", "Reserve", "2026-06-30", _source(april, "offer"), "--goal-id", "growth"),
               ("Treasury", "Wait for funding", "2026-04-30", _source(april, "bank"))]
    if reverse:
        options.reverse()
    one, two = [_propose(april, *option) for option in options]
    assert two["compare_with"] == [one["decision_id"]]
    compare = ("finance_decisions.py", "compare", "--case-dir", april, "--decision-id")
    assert "error" in _run(*compare, "unknown", expected=2)
    options_view = _run(*compare, one["decision_id"])
    assert set(options_view["unresolved_options"]) == {one["decision_id"], two["decision_id"]}
    assert not options_view["execution_authorized"]
    assert _propose(april, *options[0])["decision_id"] == one["decision_id"]
    listing = _run("finance_decisions.py", "list", "--case-dir", april)["items"]
    assert len(listing) == 2 and len({r["citations"][0]["evidence_id"] for r in listing}) == 2
    first, second = _run("case_manager.py", "inbox", "--case-dir", april)["items"]
    assert first["owner"] == "Treasury" and first["goal_aligned"] == []
    assert second["owner"] == "Strategy" and second["goal_aligned"] == ["Open Pune"]
    assert "competing" in _record(april, listing[1], "accepted", "Try", 2)["error"]
    _record(april, listing[0], "rejected", "Paid trial covers the reserve")
    _record(april, listing[1], "accepted", "Only after signed trial")
    resolved = _run(*compare, one["decision_id"])
    assert resolved["unresolved_options"] == []
    assert {item["history"][0]["status"] for item in resolved["items"]} == {"accepted", "rejected"}
    inbox = _run("case_manager.py", "resume", "--case-dir", april, "--json")["inbox_summary"]
    accepted, = inbox["top_items"]
    assert accepted["decision_status"] == "accepted" and accepted["owner_response"] == "Only after signed trial"
    assert accepted["state"] == "waiting_for_info"
    resumed = _run("finance_operations.py", "next")["workspace_memory"]["company_context"]
    assert "Only after signed trial" in resumed["open_decisions"][0]["recommended_action"]
    changed = _propose(april, "Treasury", "Negotiate a deposit cap", "2026-05-07", _source(april, "terms"))
    assert changed["decision_status"] == "proposed" and changed["compare_with"] == [listing[1]["decision_id"]]
    resumed = _run("finance_operations.py", "next")["workspace_memory"]["company_context"]
    assert all("Compare the alternatives" in row["recommended_action"] for row in resumed["open_decisions"])


def test_commercial_credit_counted_once_only_after_proven_outcome(april: Path) -> None:
    agreement = _source(april, "rebate-terms")
    statement = april.parent / "credit-statement.txt"
    statement.write_text("Supplier statement V1, CN42 applied INR 90.50", encoding="utf-8")
    receipt = _run("case_manager.py", "add-evidence", "--case-dir", april, "--file", statement, "--period", "2026-04",
                   "--source-owner", "Supplier", "--independence", "independent_operational")["evidence_id"]
    def summary() -> dict[str, Any]:
        return _run("state_store.py", "value-summary", "--store-dir", april.parent / "state", "--company-id", "IN-MAKER")

    def propose(key: str) -> dict[str, Any]:
        return _run("finance_decisions.py", "propose", "--case-dir", april, "--key", key, "--title", "Check rebate",
                    "--action", "Reconcile CN42", "--owner-role", "Commercial", "--due-date", "2026-05-01",
                    "--evidence-id", agreement)

    def apply(choice: dict[str, Any], status: str = "completed", expected: int = 0, **changes: object) -> tuple[dict[str, Any], str]:
        benefit = {"event_ref": "V1/CN42", "category": "actual_realized", "amount": "90.50", "currency": "INR",
                   "evidence_id": receipt, **changes}
        ref = _approve(april, {"decision_id": choice["decision_id"], "status": status, "note": "Offset applied",
                                "evidence_ids": [benefit["evidence_id"]], "benefit": benefit})
        return _run("finance_decisions.py", "record", "--case-dir", april, "--approval-ref", ref, expected=expected), ref

    choice = propose("rebate")
    assert "completed" in apply(choice, "accepted", expected=2)[0]["error"]
    _record(april, choice, "accepted", "Ask about the outstanding credit")
    assert "independent" in apply(choice, expected=2, evidence_id=agreement)[0]["error"]
    assert "minor units" in apply(choice, expected=2, amount="90.505")[0]["error"]
    assert "currency" in apply(choice, expected=2, currency="USD")[0]["error"]
    assert "currency" in apply(choice, expected=2, amount="USD 90.50")[0]["error"]
    assert not summary()["totals_by_currency"]
    result, ref = apply(choice)
    assert _run("finance_decisions.py", "record", "--case-dir", april, "--approval-ref", ref) == result
    duplicate = propose("renewal")
    _record(april, duplicate, "accepted", "Recheck the commercial terms")
    assert "already recorded" in apply(duplicate, expected=2, event_ref=" v1/cn42 ")[0]["error"]
    assert summary()["totals_by_currency"] == {"INR": {"actual_realized": "90.50"}}
    from test_finance_close import _profitability_inputs
    plan = _write(april.parent / "plan.json", {"modules": {"profitability": {
        "inputs": _profitability_inputs(april.parent, "2026-04")}}})
    run = _run("finance_department.py", "run", "--role", "commercial", "--module", "profitability",
               "--case-dir", april, "--plan", plan)
    assert "Realized benefit · INR 90.50" in Path(run["management_pack"]).read_text(encoding="utf-8")
    listing = _run("finance_decisions.py", "list", "--case-dir", april)["items"]
    assert {item["key"]: item["status"] for item in listing if item["key"].startswith("review/")} == {
        "review/rebate": "completed", "review/renewal": "accepted"}
    compare = ("finance_decisions.py", "compare", "--case-dir", april, "--decision-id", choice["decision_id"])
    assert _run(*compare)["items"][0]["recorded_benefit"]["amount"] == "90.50"
    statement.write_text("Credit reversed", encoding="utf-8")
    assert _run(*compare)["items"][0]["recheck_benefit"]
    assert not summary()["totals_by_currency"]
    assert summary()["excluded_from_totals"][0]["reason"] == "recheck_outcome_evidence"
    statement.write_text("Supplier statement V1, CN42 applied INR 90.50", encoding="utf-8")
    assert summary()["totals_by_currency"]["INR"]["actual_realized"] == "90.50"
    may = _case(april.parent, "2026-05")
    later = april.parent / "may-statement.txt"
    later.write_text("V1 reversed the CN42 offset", encoding="utf-8")
    reversal = _run("case_manager.py", "add-evidence", "--case-dir", may, "--file", later, "--period", "2026-05",
                    "--source-owner", "Supplier", "--independence", "independent_operational")["evidence_id"]
    ref = _approve(may, {"decision_id": choice["decision_id"], "status": "reversed", "note": "Offset reversed",
                         "evidence_ids": [reversal]})
    for _ in range(2):
        assert _run("finance_decisions.py", "record", "--case-dir", may, "--approval-ref", ref)["status"] == "reversed"
    for case, label in ((april, "completed"), (may, "reversed")):
        latest = _run(*compare)["items"][0]
        assert [entry["status"] for entry in latest["history"]] == ["accepted", "completed", "reversed"]
        assert latest["status"] == "reversed" and "recorded_benefit" not in latest
        history = _run("finance_decisions.py", "list", "--case-dir", case)["items"]
        assert next(row["status"] for row in history if row["decision_id"] == choice["decision_id"]) == label
    assert not summary()["totals_by_currency"]
    assert summary()["excluded_from_totals"][0]["reason"] == "reversed"


def test_registration_bound_financial_history_and_plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    def branch(period: str, reg: str, country: str = "IN") -> Path:
        case = tmp_path / f"{country}-{reg}-{period}"
        scope = {**_scope(period), "jurisdiction": country, "registration_id": reg}
        _run("case_manager.py", "init", "--case-dir", case, "--case-id", case.name, "--title", case.name,
             "--concern", "Cash", "--period", period, "--business", "Maker", "--objective", "Check profit",
             "--authorized-root", tmp_path, "--company-id", "IN-MAKER", "--store-dir", tmp_path / "state",
             "--scope-json", json.dumps(scope))
        return case

    def close(case: Path, period: str, amounts: list[tuple[str, str, str]]) -> dict[str, Any]:
        rows = [{**_scope(period), "jurisdiction": country, "filing_registration_id": reg, "revenue": value,
                 "cogs": "20", "opex": "10"} for country, reg, value in amounts]
        return _run("cfo_brief.py", "--case-dir", case, "--company-id", "IN-MAKER", "--entity", "IN-MAKER",
                    "--period", period, "--currency", "INR", "--pnl", _write(tmp_path / (case.name + ".json"), rows))

    east, west = branch("2026-04", "EAST"), branch("2026-04", "WEST")
    foreign = branch("2026-04", "EAST", "US")
    may = branch("2026-05", "EAST")
    rows = [("IN", "EAST", "100"), ("IN", "WEST", "300"), ("US", "EAST", "900"), ("IN", "", "500")]
    report = close(east, "2026-04", rows)
    assert report["kpis"]["revenue"] == "100.00"
    assert "IN EAST" in report["markdown"]
    assert close(west, "2026-04", rows)["kpis"]["revenue"] == "300.00"
    assert close(foreign, "2026-04", rows)["kpis"]["revenue"] == "900.00"
    facts = _run("workspace_memory.py", "recent", "--company-id", "IN-MAKER", "--case-id", east.name)["saved_facts"]
    assert {item["value_decimal"] for item in facts if item["metric_key"] == "revenue"} == {"100.00"}
    history = _run("finance_memory.py", "versions", "--case-dir", east, "--metric", "revenue")["items"]
    assert [row["value_decimal"] for row in history] == ["100.00"]
    assert _run("finance_plan.py", "--case-dir", may)["budget"]["projected"]["revenue"] == "100.00"
    assert close(may, "2026-05", [("IN", "EAST", "109")])["prior_period_deltas"]["revenue"] == "9.00"
    unrelated = _write(tmp_path / "unrelated.json", [{"registration_id": "WEST"}])
    plan = _write(tmp_path / "tax.json", {"modules": {"purchase_gst": {
        "registration_id": "WEST", "inputs": {"books": unrelated, "gstr2b": unrelated}}}})
    preview = _run("finance_department.py", "plan", "--case-dir", east, "--role", "tax", "--plan", plan)
    assert "registration" in preview["workstreams"]["purchase_gst"]["reason"]


def test_filing_registration_isolates_decisions_including_resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    east, west = tmp_path / "east", tmp_path / "west"
    for case in (east, west):
        _run("case_manager.py", "init", "--case-dir", case, "--case-id", case.name, "--title", case.name,
             "--concern", "Tax credit", "--period", "2026-04", "--business", "Maker", "--objective", "Check credit",
             "--authorized-root", tmp_path, "--company-id", "IN-MAKER", "--store-dir", tmp_path / "state",
             "--scope-json", json.dumps({**_scope("2026-04"), "registration_id": case.name.upper()}))
    choice = _propose(east, "Tax", "Check the East credit", "2026-05-07", _source(east, "invoice"))
    assert not _run("finance_decisions.py", "list", "--case-dir", west)["items"]
    assert not _run("case_manager.py", "inbox", "--case-dir", west)["items"]
    recent = _run("workspace_memory.py", "recent", "--case-id", "west", "--company-id", "IN-MAKER")
    assert not recent["company_context"]["open_decisions"]
    assert "registration" in _record(west, choice, "accepted", "Incorrect case", 2)["error"]
    assert _record(east, choice, "accepted", "Review with CA")["status"] == "accepted"


def test_strategy_does_not_reopen_treasurys_forecast(april: Path) -> None:
    plan = _plan(april.parent, april, 10_000_000, 40_000_000, "")
    for role in ("treasury", "strategy"):
        result = _run("finance_department.py", "run", "--case-dir", april, "--plan", plan, "--role", role)
        assert result["workstreams"]["forecast"]["status"] == "checked"
    narrow = _run("finance_department.py", "run", "--case-dir", april, "--role", "strategy", "--module", "forecast")
    assert narrow["workstreams"]["forecast"]["dependency"] == "cash"
    assert "cash" not in narrow["workstreams"]
    tasks = json.loads((april / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    assert [t["status"] for t in tasks if t["id"] == "finance-close-forecast"] == ["done"]


def test_late_policy_entry_preserves_the_rule_applicable_on_each_date(april: Path) -> None:
    def memory(command: str, *flags: str | Path) -> dict[str, Any]:
        return _run("finance_memory.py", command, "--case-dir", april, *flags)
    for day, text, flags in [("20", "Two reviewers", ()), ("01", "One reviewer", ("--expires", "2026-04-19"))]:
        payload = memory("prepare", "--topic", "purchase/check", "--kind", "accepted", "--owner", "Finance",
                         "--effective", "2026-04-" + day, "--text", text, *flags)
        memory("confirm", "--approval-ref", _approve(april, payload))
    for day, expected in [("19", "One reviewer"), ("20", "Two reviewers")]:
        result = memory("recall", "--topic", "purchase/check", "--as-of", "2026-04-" + day)
        assert result["owner_baseline"]["event"]["text"] == expected
        assert result["owner_baseline"]["status"] == "accepted"


def test_simple_inbox_keeps_earliest_decision_visible(april: Path) -> None:
    evidence = _source(april, "contracts")
    for i in range(8):
        _run("finance_decisions.py", "propose", "--case-dir", april, "--key", f"option-{i}",
             "--title", f"Offer {i}", "--owner-role", "Finance", "--action", "Check expiry",
             "--due-date", "2026-04-30" if i == 6 else "2026-06-30", "--evidence-id", evidence)
    simple = _run("case_manager.py", "inbox", "--case-dir", april, "--mode", "simple")
    assert simple["total_count"] == 8 and simple["shown_count"] == 5
    assert simple["items"][0]["title"] == "Offer 6"


def test_materiality_can_follow_company_policy_without_inventing_a_cause(april: Path) -> None:
    def brief(period: str, cost: str, *flags: str) -> dict[str, Any]:
        doc = _write(april / (period + ".json"), [{**_scope(period), "revenue": "1000000",
                                                   "cogs": cost, "opex": "200000"}])
        return _run("cfo_brief.py", "--entity", "IN-MAKER", "--company-id", "IN-MAKER", "--currency", "INR",
                    "--period", period, "--store-dir", april.parent / "state", "--pnl", doc, *flags)
    brief("2026-03", "500000")
    action, = brief("2026-04", "519900")["actions"]
    assert action["impact"] == "19900.00" and "subcontractor" not in action["action"]
    assert not brief("2026-04", "519900", "--margin-drop-pp", "2")["actions"]
    assert brief("2026-04", "520000", "--margin-drop-pp", "2")["actions"][0]["impact"] == "20000.00"


def test_maintenance_can_include_goods_or_services(april: Path) -> None:
    receipt = _write(april / "receipts.json", [{"grn_id": "R", "vendor_id": "V", "po_id": "other"}])
    for role in ("", "goods", "service"):
        invoices = _write(april / "bill.json", [{"invoice_id": "I", "po_id": "P", "category": "maintenance",
                                                "category_role": role, "vendor_id": "V", "amount": "500",
                                                "currency": "INR", "date": "2026-04-02"}])
        result = _run("verify_checks.py", "completeness", "--invoices", invoices, "--goods-receipts", receipt,
                      "--default-currency", "INR")
        assert any(r["kind"] == "delivery_basis_unconfirmed" for r in result["coverage_limitations"]) == (not role)
        assert any(r["kind"] == "missing_independent_delivery_proof" for r in result["findings"]) == (role == "goods")


def test_decisions_list_is_read_only_without_creating_db(april: Path) -> None:
    db = april.parent / "state" / "findet_state.sqlite3"
    before = db.read_bytes()
    assert _run("finance_decisions.py", "list", "--case-dir", april) == {"items": []}
    assert db.read_bytes() == before
    db.unlink()
    assert _run("finance_decisions.py", "list", "--case-dir", april) == {"items": []}
    assert not db.exists()
