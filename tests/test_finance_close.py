from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _run(script: str, *args: str | Path, expected: int = 0) -> dict[str, Any]:
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPTS / script), *map(str, args)],
                            capture_output=True, encoding="utf-8", check=False)
    assert result.returncode == expected, result.stderr or result.stdout
    response = json.loads(result.stdout or result.stderr)
    assert isinstance(response, dict)
    return response


def _write(path: Path, value: dict[str, Any] | list[dict[str, Any]]) -> str:
    path.write_text(json.dumps(value), encoding="utf-8")
    return str(path)


def _scope(period: str) -> dict[str, str]:
    return {"entity_id": "IN-MAKER", "currency": "INR", "jurisdiction": "IN", "period": period}


def _case(root: Path, period: str) -> Path:
    case = root / period
    _run("case_manager.py", "init", "--case-dir", case, "--case-id", f"close-{period}", "--title", "Monthly close",
         "--concern", "Review the month", "--period", period, "--business", "Test maker", "--objective", "Review collections and liquidity",
         "--authorized-root", root, "--scope-json", json.dumps(_scope(period)), "--company-id", "IN-MAKER", "--store-dir", root / "state")
    return case


def _profitability_inputs(root: Path, period: str) -> dict[str, str]:
    scope = _scope(period)
    entries = [
        {"entry_id": "L1", "business_line": "Channel A", "account_role": "revenue", "amount": "100.00"},
        {"entry_id": "L2", "business_line": "Channel A", "account_role": "cogs", "amount": "30.00"},
        {"entry_id": "L3", "business_line": "Channel A", "account_role": "opex", "amount": "12.00"},
        {"entry_id": "L4", "business_line": "Channel B", "account_role": "revenue", "amount": "30.00"},
        {"entry_id": "L5", "business_line": "Channel B", "account_role": "cogs", "amount": "40.00"},
        {"entry_id": "L6", "pool_id": "HQ", "account_role": "opex", "amount": "0.01"},
    ]
    return {
        "profitability_entries": _write(root / f"{period}-detailed-ledger.json", [
            *[{**scope, **row} for row in entries], {**scope, **entries[0], "entity_id": "OUTSIDE"},
        ]),
        "profitability_controls": _write(root / f"{period}-company-pnl.json", [
            {**scope, "account_role": role, "amount": amount}
            for role, amount in (("revenue", "130"), ("cogs", "70"), ("opex", "12.01"))
        ]),
        "shared_allocations": _write(root / f"{period}-approved-splits.json", [
            {**scope, "pool_id": "HQ", "business_line": line, "share_bps": "5000",
             "approval_status": "approved", "approval_ref": "Signed allocation A7"}
            for line in ("Channel B", "Channel A")
        ]),
    }


def test_india_profitability_and_evidence_backed_followthrough_in_monthly_close(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    april = _case(tmp_path, "2026-04")
    inputs = _profitability_inputs(tmp_path, "2026-04")
    plan = _write(tmp_path / "profitability-plan.json", {"modules": {"profitability": {"inputs": inputs}}})

    def close(case: Path, plan_file: str) -> dict[str, Any]:
        return _run("finance_close.py", "--case-dir", case, "--plan", plan_file)

    def decision(case: Path, operation: str, *flags: str) -> dict[str, Any]:
        return _run("finance_decisions.py", operation, "--case-dir", case, *flags)

    def approval(case: Path, status: str, note: str, evidence: list[str] | None = None) -> str:
        value = _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "approval", "--text",
                    json.dumps({"decision_id": loss_id, "status": status, "note": note, "evidence_ids": evidence or []}))["id"]
        assert isinstance(value, str)
        return value

    first = close(april, plan)
    module = first["modules"]["profitability"]
    assert module["status"] == "checked", module
    assert first["report"]["status"] == "reviewed", first["report"]
    a, b = module["profitability"]["lines"]
    assert (a["gross_profit"], a["direct_contribution"], a["allocated_shared_cost"], a["operating_profit"]) == (
        "70.00", "58.00", "0.01", "57.99",
    )
    assert (b["operating_profit"], b["operating_margin_pct"]) == ("-10.00", "-33.33")
    item, = first["decision_followthrough"]["items"]
    loss_id = item["decision_id"]
    assert item["status"] == "proposed" and item["due_date"] == "2026-05-07"
    assert decision(april, "record", "--approval-ref", approval(april, "accepted", "Finance will review."))["status"] == "accepted"
    assert close(april, plan)["decision_followthrough"]["items"][0]["decision_id"] == loss_id
    assert json.loads(Path(first["file"]).read_text(encoding="utf-8"))["decision_followthrough"]["items"][0]["status"] == "proposed"

    may = _case(tmp_path, "2026-05")
    may_plan = _write(tmp_path / "may-plan.json", {"modules": {"profitability": {"inputs": _profitability_inputs(tmp_path, "2026-05")}}})
    carry, = close(may, may_plan)["decision_followthrough"]["items"]
    assert (carry["decision_id"], carry["status"], carry["overdue"]) == (loss_id, "accepted", True)
    outcome = _write(tmp_path / "may-dashboard-review.json", {"result": "Reviewed price and shared-cost drivers"})
    evidence = _run("case_manager.py", "add-evidence", "--case-dir", may, "--file", outcome, "--source-owner", "Finance",
                    "--period", "2026-05", "--independence", "internal_accounting")["evidence_id"]
    dashboard = decision(may, "propose", "--key", "dashboard-currency", "--title", "Confirm dashboard currency",
                         "--action", "Show the approved INR reporting basis on the dashboard.", "--owner-role", "Reporting",
                         "--due-date", "2026-06-07", "--evidence-id", evidence)["decision_id"]
    premature = approval(may, "completed", "Reviewed price and cost drivers.")
    _run("finance_decisions.py", "record", "--case-dir", may, "--approval-ref", premature, expected=2)
    approved = approval(may, "completed", "Reviewed price and cost drivers.", [evidence])
    assert decision(may, "record", "--approval-ref", approved) == decision(may, "record", "--approval-ref", approved)
    final = close(may, may_plan)
    items = {row["decision_id"]: row for row in final["decision_followthrough"]["items"]}
    assert set(items) == {dashboard, loss_id}
    assert items[loss_id]["status"] == "completed" and items[loss_id]["outcome_review"]["evidence"][0]["sha256"]
    assert items[dashboard]["status"] == "proposed"
    assert "Reviewed price and cost drivers." in Path(final["management_pack"]).read_text(encoding="utf-8")
    historical, = decision(april, "list")["items"]
    assert historical["status"] == "accepted"


def test_profitability_distinguishes_contribution_from_profit_until_costs_are_approved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    inputs = _profitability_inputs(tmp_path, "2026-04")
    splits = inputs.pop("shared_allocations")

    def run(name: str) -> dict[str, Any]:
        plan = _write(tmp_path / f"{name}.json", {"modules": {"profitability": {"inputs": inputs}}})
        return _run("finance_close.py", "--case-dir", case, "--plan", plan, "--module", "profitability")

    first = run("pending")
    module = first["modules"]["profitability"]
    assert module["status"] == "needs_review" and first["report"]["status"] == "reviewed"
    result = module["profitability"]
    assert result["status"] == "evidence_needed"
    a, b = result["lines"]
    assert (a["gross_profit"], a["direct_contribution"], b["direct_contribution"]) == ("70.00", "58.00", "-10.00")
    assert result["company_operating_profit"] == "47.99"
    assert result["unallocated_pools"] == {"HQ": "0.01"}
    assert all(line[k] is None for line in (a, b) for k in ("allocated_shared_cost", "operating_profit", "operating_margin_pct"))
    assert not any(line["loss_making"] for line in (a, b))
    assert not first["decision_followthrough"]["items"]
    pending = Path(first["management_pack"]).read_text(encoding="utf-8")
    assert "Channel B" in module["answer"] and "-10.00" in module["answer"]
    assert "before shared costs" in pending and "HQ" in pending and "0.01" in pending
    assert "47.99" in pending and "58.00" in pending and "Review the operating loss" not in pending

    inputs["shared_allocations"] = splits
    original = inputs["profitability_entries"]
    changed = json.loads(Path(original).read_text(encoding="utf-8"))
    changed[2]["business_line"] = "Channel B"
    inputs["profitability_entries"] = _write(tmp_path / "different-ledger.json", changed)
    other = run("reassigned")
    assert other["modules"]["profitability"]["status"] == "checked"
    assert "Supply approved shares" in Path(other["management_pack"]).read_text(encoding="utf-8")
    inputs["profitability_entries"] = original
    reviewed = run("approved")
    final = reviewed["modules"]["profitability"]["profitability"]
    assert final["status"] == "reconciled" and final["company_operating_profit"] == "47.99"
    assert [line["operating_profit"] for line in final["lines"]] == ["57.99", "-10.00"]
    assert len(reviewed["decision_followthrough"]["items"]) == 1
    assert "Supply approved shares" not in Path(reviewed["management_pack"]).read_text(encoding="utf-8")
    assert Path(first["management_pack"]).read_text(encoding="utf-8") == pending
    assert reviewed["report"]["status"] == "reviewed"
    history = json.loads((case / "findings.json").read_text(encoding="utf-8"))
    request, = [item for item in history["findings"] if item["check_kind"] == "profitability_pool_unallocated"]
    assert request["allocation_evidence"] == reviewed["modules"]["profitability"]["receipt"]
    request["allocation_evidence"]["sha256"] = "wrong"
    _write(case / "findings.json", history)
    rejected = _run("review_report.py", "--case-dir", case, "--report", reviewed["report"]["file"],
                    "--markdown-only", "--allow-open-tasks", expected=1)
    assert "allocation_request_proof_mismatch" in json.dumps(rejected)


def test_profitability_credits_round_once_and_bad_controls_block_contribution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    inputs = _profitability_inputs(tmp_path, "2026-04")
    entries, controls, splits = (Path(value) for value in inputs.values())

    def check() -> dict[str, Any]:
        response = _run("verify_checks.py", "profitability", "--profitability-entries", entries,
                    "--profitability-controls", controls, "--shared-allocations", splits,
                    "--scope-json", json.dumps(_scope("2026-04")), "--default-currency", "INR")["profitability"]
        assert isinstance(response, dict)
        return response

    rows = json.loads(entries.read_text(encoding="utf-8"))
    rows[5]["amount"] = "-0.01"
    _write(entries, list(reversed(rows)))
    totals = json.loads(controls.read_text(encoding="utf-8"))
    totals[2]["amount"] = "11.99"
    _write(controls, totals)
    result = check()
    a, b = result["lines"]
    assert result["company_operating_profit"] == "48.01"
    assert (a["allocated_shared_cost"], b["allocated_shared_cost"]) == ("-0.01", "0.00")
    assert (a["operating_profit"], b["operating_profit"]) == ("58.01", "-10.00")
    rules = json.loads(splits.read_text(encoding="utf-8"))
    rules[0]["approval_status"] = "draft"
    _write(splits, rules)
    draft = check()
    assert draft["lines"][0]["direct_contribution"] == "58.00"
    assert draft["lines"][0]["operating_profit"] is None
    totals[2]["amount"] = "12.00"
    _write(controls, totals)
    mismatch = check()
    assert mismatch["company_operating_profit"] is None and mismatch["allocation_basis"] is None
    assert all(line["direct_contribution"] is None and line["gross_profit"] is None for line in mismatch["lines"])


def test_india_profitability_withholds_margins_when_coverage_is_unknown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    inputs = _profitability_inputs(tmp_path, "2026-04")
    path = Path(inputs["profitability_entries"])
    entries = json.loads(path.read_text(encoding="utf-8"))
    _write(path, [*entries, {"entry_id": "UNKNOWN", "business_line": "Channel A", "account_role": "revenue", "amount": "1000"}])
    plan = _write(tmp_path / "profitability-plan.json", {"modules": {"profitability": {"inputs": inputs}}})
    pack = _run("finance_close.py", "--case-dir", case, "--plan", plan, "--module", "profitability")
    module = pack["modules"]["profitability"]
    assert module["status"] == "needs_review", module
    assert module["profitability"]["status"] == "evidence_needed"
    assert module["profitability"]["company_operating_profit"] is None
    assert all(row["direct_contribution"] is None for row in module["profitability"]["lines"])
    assert all(row["operating_profit"] is None for row in module["profitability"]["lines"])
    assert not pack["decision_followthrough"]["items"]


def _collection_inputs(root: Path, period: str, *, mismatch: bool = False) -> dict[str, str]:
    scope = _scope(period)
    link = {"bank_account_id": "A", "bank_reference": "BATCH-2"}
    return {
        "ar_invoices": _write(root / f"{period}-invoices.json", [
            {**scope, "invoice_id": "INV-1", "available_to_allocate": "150.00"},
            {**scope, "invoice_id": "INV-2", "available_to_allocate": "100.00"},
        ]),
        "ar_receipts": _write(root / f"{period}-receipts.json", [
            {**scope, **link, "receipt_id": "R1", "gross_receipt": "120.00", "expected_bank_amount": "120.00"},
            {**scope, **link, "receipt_id": "R2", "gross_receipt": "130.00", "expected_bank_amount": "130.00"},
        ]),
        "receipt_allocations": _write(root / f"{period}-allocations.json", [
            {**scope, "allocation_id": "L1", "receipt_id": "R1", "invoice_id": "INV-1", "allocated_amount": "120.00"},
            {**scope, "allocation_id": "L2", "receipt_id": "R2", "invoice_id": "INV-1", "allocated_amount": "30.00"},
            {**scope, "allocation_id": "L3", "receipt_id": "R2", "invoice_id": "INV-2", "allocated_amount": "100.00"},
        ]),
        "bank_credits": _write(root / f"{period}-credits.json", [
            {**scope, **link, "movement_id": "M2", "entry_id": "M2", "bank_ref": "BATCH-2", "date": f"{period}-18",
             "amount": "248.00" if mismatch else "250.00"},
        ]),
    }


def test_india_close_builds_one_pack_and_carries_comparable_months(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    cash_id = ""
    first_receipt = ""
    prior_close_path = ""
    prior_case = ""
    for period, previous_revenue, revenue, last_day in (("2026-04", "", "1000", "30"), ("2026-05", "1000", "1300", "31")):
        case = _case(tmp_path, period)
        inputs = _collection_inputs(tmp_path, period)
        opening, closing = ("1250.00", "1500.00") if previous_revenue else ("1000.00", "1250.00")
        book = _write(tmp_path / f"{period}-book.json", [{**_scope(period), "bank_account_id": "A", "entry_id": "BOOK-1",
                       "bank_ref": "BATCH-2", "date": f"{period}-18", "amount": "250"}])
        bank = inputs["bank_credits"]
        bank_id = None
        for path, owner, independence in ((bank, "Bank", "independent_financial"), (book, "Finance", "internal_accounting")):
            source = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", owner,
                          "--period", period, "--independence", independence)
            if path == bank:
                bank_id = source["evidence_id"]
        assert bank_id
        bank_close_inputs = {"bank_statement": bank, "cash_book": book,
                             "close_balances": _write(tmp_path / f"{period}-close-balances.json", [{
                                 **_scope(period), "bank_account_id": "A", "bank_source_file": Path(bank).name,
                                 "book_source_file": Path(book).name, "period_from": f"{period}-01", "period_through": f"{period}-{last_day}",
                                 "bank_opening": opening, "bank_closing": closing, "book_opening": opening, "book_closing": closing,
                                 "bank_balance_row": "totals", "book_balance_row": "totals",
                             }])}
        if previous_revenue:
            bank_close_inputs["previous_close"] = prior_close_path
        plan = _write(tmp_path / f"{period}-plan.json", {"modules": {
            "bank_to_books": {"inputs": bank_close_inputs, **({"previous_case_dir": prior_case} if previous_revenue else {})},
            "cash": {"inputs": {
                "bank_statements": [inputs["bank_credits"]],
                "owned_accounts": _write(tmp_path / f"{period}-owners.json", [
                    {"entity_id": "IN-MAKER", "bank_account_id": "A", "account_type": "bank"},
                ]),
                "statement_controls": _write(tmp_path / f"{period}-controls.json", [{
                    **_scope(period), "bank_account_id": "A", "statement_file": Path(inputs["bank_credits"]).name,
                    "period_from": f"{period}-01", "period_through": f"{period}-{last_day}",
                    "opening_balance": opening, "closing_balance": closing,
                }]),
            }, "options": {"positive_means": "inflow"}},
            "collections": {"inputs": inputs},
            "forecast": {"options": {"min_cash_buffer": "1300"}},
            "inventory": {"not_applicable": "No stock is held."},
        }, "brief": {"pnl": _write(tmp_path / f"{period}-pnl.json", [
            {**_scope(period), "revenue": revenue, "cogs": "350", "opex": "200"},
        ])}})
        result = _run("finance_close.py", "--case-dir", case, "--plan", plan)
        assert result["status"] == "open", result
        assert result["task_errors"] == {}, result
        assert result["modules"]["inventory"]["status"] == "not_applicable"
        assert result["modules"]["controller"]["status"] == "waiting_for_evidence"
        assert result["modules"]["collections"]["status"] == "checked", result
        assert "1 matched" in result["modules"]["collections"]["answer"]
        receipt = result["modules"]["collections"]["receipt"]["path"]
        assert receipt != first_receipt
        first_receipt = receipt
        settlements = json.loads(Path(receipt).read_text(encoding="utf-8"))["customer_settlements"]
        assert settlements[0]["receipt_ids"] == ["R1", "R2"] and settlements[0]["amount"] == "250.00"
        assert result["modules"]["cash"]["status"] == "checked", result
        prior_close_path = result["modules"]["bank_to_books"]["receipt"]["path"]
        prior_case = str(case)
        bank_result = json.loads(Path(prior_close_path).read_text(encoding="utf-8"))
        bank_close = bank_result["bank_close_review"]
        assert bank_close["state"] == "reconciled", bank_result["coverage_limitations"]
        assert bank_close["previous_close_verified"] == bool(previous_revenue)
        assert result["modules"]["forecast"]["status"] in {"checked", "needs_review"}, result
        assert result["report"]["status"] == "reviewed", result["report"]
        brief = json.loads(Path(result["cfo_brief"]["file"]).read_text(encoding="utf-8"))
        assert brief["snapshot_version"] and brief["kpis"]["cash_balance"] == closing
        treasury, = [d for d in result["decision_followthrough"]["items"] if d["key"].startswith("treasury/")]
        assert treasury["due_date"] == "2026-04-30"
        assert result["modules"]["forecast"]["decision_id"] == treasury["decision_id"]
        if not previous_revenue:
            cash_id = treasury["decision_id"]
            assert treasury["status"] == "proposed"
            assert {c["sha256"] for c in treasury["citations"]} == {
                result["modules"][name]["receipt"]["sha256"] for name in ("cash", "forecast")}
            assert result["modules"]["forecast"]["liquidity"]["current_gap"] == "50.00"
            ref = _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "approval", "--text",
                       json.dumps({"decision_id": cash_id, "status": "accepted", "note": "Review upcoming payments."}))["id"]
            _run("finance_decisions.py", "record", "--case-dir", case, "--approval-ref", ref)
            assert brief["actions"][0]["impact"] == "50.00"
            assert brief["actions"][0]["confidence"] == "verified"
            assert "current cash shortfall" in Path(result["management_pack"]).read_text(encoding="utf-8")
        if previous_revenue:
            assert brief["prior_period_deltas"]["revenue"] == "300.00"
            assert treasury["decision_id"] == cash_id and treasury["status"] == "accepted" and treasury["overdue"]
            assert result["modules"]["forecast"]["liquidity"]["current_gap"] == "0.00"
            assert all("current cash shortfall" not in a["title"] for a in brief["actions"])
            ref = _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "approval", "--text",
                       json.dumps({"decision_id": cash_id, "status": "completed", "note": "Reviewed bank receipts and payment dates.",
                                   "evidence_ids": [bank_id]}))["id"]
            outcome = _run("finance_decisions.py", "record", "--case-dir", case, "--approval-ref", ref)
            assert outcome["status"] == "completed"
        assert "Waiting for evidence" in Path(result["management_pack"]).read_text(encoding="utf-8")
        assert Path(result["file"]).is_file()


def test_bills_then_checked_cash_propose_one_review_before_the_low_point(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    period = "2026-04"
    case = _case(tmp_path, period)
    bills = _write(tmp_path / "due.json", [
        {**_scope(period), "date": "2026-04-20", "due_date": due, "amount": amount, "ledger_side": "AP"}
        for due, amount in (("2026-05-08", "300"), ("2026-05-22", "200"))
    ])
    forecast = {"inputs": {"open_invoices": bills}, "options": {"min_cash_buffer": "1000"}}
    plan = _write(tmp_path / "bills.json", {"modules": {"forecast": forecast}})
    first = _run("finance_close.py", "--case-dir", case, "--plan", plan, "--module", "forecast")
    assert first["modules"]["forecast"]["status"] == "needs_review", first["modules"]["forecast"]
    assert "INR -500.00" in first["modules"]["forecast"]["answer"]
    gaps = json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]
    assert gaps and all(gap["status"] == "insufficient_evidence" and not gap.get("financial_impact") for gap in gaps)
    assert not first["decision_followthrough"]["items"]
    assert "2026-04-30" in first["cfo_brief"]["next_input"]
    before = Path(first["management_pack"]).read_bytes()
    bank = _collection_inputs(tmp_path, period)["bank_credits"]
    cash = {"inputs": {
        "bank_statements": [bank],
        "owned_accounts": _write(tmp_path / "accounts.json", [
            {"entity_id": "IN-MAKER", "bank_account_id": "A", "account_type": "bank"}]),
        "statement_controls": _write(tmp_path / "controls.json", [{
            **_scope(period), "bank_account_id": "A", "statement_file": Path(bank).name,
            "period_from": "2026-04-01", "period_through": "2026-04-30",
            "opening_balance": "1000", "closing_balance": "1250",
        }]),
    }, "options": {"positive_means": "inflow"}}
    recovery = _write(tmp_path / "review.json", {"modules": {"forecast": forecast, "cash": cash}})
    decision_id = ""
    result = None
    for _ in range(2):
        result = _run("finance_close.py", "--case-dir", case, "--plan", recovery, "--module", "forecast", "--module", "cash")
        assert not result["task_errors"] and result["report"]["status"] == "reviewed", result.get("report")
        module = result["modules"]["forecast"]
        assert module["status"] == "checked", module
        assert module["liquidity"]["projected_gap"] == "250.00"
        assert module["liquidity"]["first_below_week"] == 2 and module["liquidity"]["trough_week"] == 4
        decision, = result["decision_followthrough"]["items"]
        assert decision["confidence"] == "forecast" and decision["due_date"] == "2026-05-07"
        assert not decision_id or decision_id == decision["decision_id"]
        decision_id = decision["decision_id"]
        assert result["cfo_brief"]["actions"][0]["impact"] == "250.00"
        assert "week 2" in result["cfo_brief"]["actions"][0]["title"]
        assert result["cfo_brief"]["actions"][0]["decision_id"] == decision_id
        assert not any(a["title"] == decision["title"] for a in result["cfo_brief"]["actions"])
        assert "2026-05-07" in result["cfo_brief"]["next_input"]
        report = Path(result["management_pack"]).read_text(encoding="utf-8")
        assert "Cash forecast" in report and "Unexplained anomaly" not in report
        assert "Supply the INR bank balance" not in report
    assert result is not None
    assert Path(first["management_pack"]).read_bytes() == before
    history = json.loads((case / "findings.json").read_text(encoding="utf-8"))
    answered, = [row for row in history["findings"] if row["check_kind"] == "opening_cash_balance_missing"]
    assert answered["id"] == gaps[0]["id"] and answered["balance_evidence"]["bank"]["sha256"]
    answered["balance_evidence"]["bank"]["sha256"] = "altered"
    _write(case / "findings.json", history)
    rejected = _run("review_report.py", "--case-dir", case, "--report", result["report"]["file"],
                    "--markdown-only", "--allow-open-tasks", expected=1)
    assert "cash_request_proof_mismatch" in json.dumps(rejected)


def test_module_retries_keep_the_old_pack_and_route_exceptions_into_the_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    period = "2026-04"
    case = _case(tmp_path, period)
    inputs = _collection_inputs(tmp_path, period, mismatch=True)
    plan = _write(tmp_path / "plan.json", {"modules": {"collections": {"inputs": inputs}}})
    first = _run("finance_close.py", "--case-dir", case, "--plan", plan, "--module", "collections")
    first_pack = Path(first["file"]).read_bytes()
    findings = json.loads((case / "findings.json").read_text(encoding="utf-8"))["findings"]
    assert any(row["check_kind"] == "collections_bank_credit_difference" and row["financial_impact"] == "2.00" for row in findings)
    tasks = json.loads((case / "tasks.json").read_text(encoding="utf-8"))["tasks"]
    assert any(task["id"] == "finance-close-collections" and task["status"] == "blocked" for task in tasks)
    alien = _write(tmp_path / "other-credits.json", [
        {**_scope("2026-05"), "bank_account_id": "A", "bank_reference": "BATCH-2", "movement_id": "M3", "amount": "250"},
    ])
    next_plan = _write(tmp_path / "plan-b.json", {"modules": {"collections": {"inputs": {**inputs, "bank_credits": alien}}}})
    next_run = _run("finance_close.py", "--case-dir", case, "--plan", next_plan, "--module", "collections")
    assert next_run["modules"]["collections"]["status"] == "waiting_for_evidence", next_run
    assert Path(first["file"]).read_bytes() == first_pack


def test_india_plan_dispatches_operations_controller_tax_and_budget_modules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    period = "2026-04"
    scope = _scope(period)
    case = _case(tmp_path, period)

    def table(name: str, *rows: dict[str, Any], filing: str = "") -> str:
        registration = {"registration_id": filing} if filing else {}
        return _write(tmp_path / f"{name}.json", [{**scope, **registration, **row} for row in rows])

    supplier_invoice = table("ap", {"invoice_id": "I1", "vendor_id": "V1", "date": "2026-04-01", "amount": "100"})
    supplier_payment = table("payments", {"payment_id": "P1", "invoice_ref": "I1", "vendor_id": "V1", "date": "2026-04-02", "amount": "100"})
    modules = {
        "supplier_payments": {"inputs": {"invoices": supplier_invoice, "payments": supplier_payment}},
        "supplier_controls": {"inputs": {"invoices": supplier_invoice, "payments": supplier_payment,
                             "approvals": table("approval", {"payment_id": "P1", "approved_by": "reviewer", "approved_date": "2026-04-01"})}},
        "customer_controls": {"inputs": {"ar_invoices": table("ar", {"invoice_id": "C1", "customer_id": "A"}),
                             "ar_receipts": table("received", {"invoice_id": "C1", "customer_id": "A", "amount": "15"})}},
        "payroll": {"inputs": {"payroll_register": table("payroll", {"employee_id": "E1", "gross_pay": "120", "net_pay": "110"}),
                     "bank_payments": table("payouts", {"employee_id": "E1", "amount": "110"})}},
        "inventory": {"inputs": {"inventory": table("stock", {"sku": "S1", "carrying_cost": "120", "nrv": "115"})}},
        "controller": {"inputs": {"trial_balance": table("tb", {"account_name": "Bank", "account_role": "cash_bank", "account_type": "asset", "debit": "100"},
                                                           {"account_name": "Capital", "account_type": "equity", "credit": "100"}),
                        "pnl": table("pl", {"account_name": "Sales", "account_type": "revenue", "credit": "100"}),
                        "balance_sheet": table("bs", {"account_name": "Cash", "account_type": "asset", "amount": "100"},
                                               {"account_name": "Capital", "account_type": "equity", "amount": "100"})}},
        "purchase_gst": {"registration_id": "GST-IN-MAKER", "inputs": {
            "books": table("purchase-gst", {"invoice_no": "G1", "supplier_gstin": "29AABCS1234E1ZP", "igst": "18"}, filing="GST-IN-MAKER"),
            "gstr2b": table("portal-2b", {"invoice_no": "G1", "supplier_gstin": "29AABCS1234E1ZP", "igst": "18"}, filing="GST-IN-MAKER")}},
        "sales_gst": {"registration_id": "GST-IN-MAKER", "inputs": {
            "sales_register": table("sales-gst", {"invoice_id": "S1", "taxable_value": "100", "igst": "18"}, filing="GST-IN-MAKER"),
            "gstr1": table("portal-1", {"invoice_id": "S1", "taxable_value": "100", "igst": "18"}, filing="GST-IN-MAKER"),
            "gstr3b": table("portal-3b", {"taxable_value": "100", "igst": "18"}, filing="GST-IN-MAKER")}},
        "tds": {"registration_id": "BLRA12345B", "inputs": {
            "books_tds": table("books-tds", {"deductor_tan": "BLRA12345B", "tds_receivable": "100"}, filing="BLRA12345B"),
            "portal_26as": table("portal-26as", {"deductor_tan": "BLRA12345B", "tds_deposited": "100"}, filing="BLRA12345B")}},
        "budget": {"inputs": {"budget": table("budget", {"account_name": "Stock", "amount": "100"}),
                    "actual": table("actual", {"account_name": "Stock", "amount": "101"})}},
    }
    plan = _write(tmp_path / "operations.json", {"modules": modules})
    output = _run("finance_close.py", "--case-dir", case, "--plan", plan)
    assert not output["task_errors"], output
    for name in modules:
        result = output["modules"][name]
        assert result["status"] in {"checked", "needs_review"} and Path(result["receipt"]["path"]).is_file(), (name, result)
    assert output["modules"]["inventory"]["findings"] == 1
    review = Path(output["management_pack"]).read_text(encoding="utf-8")
    assert output["report"]["status"] == "reviewed", output["report"]["review"].get("errors")
    assert "1 exact" in output["modules"]["supplier_payments"]["answer"]
    assert "1 exact" in output["modules"]["purchase_gst"]["answer"]
    assert output["tax_review"]["purpose"] == "investigation_only"
    assert output["tax_review"]["filing_enabled"] is False
    assert output["tax_review"]["note"] in review
    assert "1 payroll" in review and "1 bank payout" in review
    assert "Review queue" in review and "INR" in review
    assert "1 trial" not in review and "2 trial" in review


def test_first_budget_and_scenarios_use_the_previous_month_without_filling_unknown_cash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    may = _case(tmp_path, "2026-05")
    missing = _run("finance_plan.py", "--case-dir", may)
    assert missing["status"] == "waiting_for_evidence" and "2026-04" in missing["next_evidence"]
    april_pnl = _write(tmp_path / "actual-pnl.json", [{**_scope("2026-04"), "revenue": "1000", "cogs": "400", "opex": "100"}])
    actual = _run("cfo_brief.py", "--company-id", "IN-MAKER", "--entity", "IN-MAKER", "--period", "2026-04",
                  "--currency", "INR", "--pnl", april_pnl, "--store-dir", tmp_path / "state")
    assumptions = _write(tmp_path / "assumptions.json", {
        "base": {"name": "Expected orders", "revenue_delta_pct": "10"},
        "alternatives": [{"name": "Hire and buy equipment", "new_hire_monthly_cost": "50", "capital_cash_outlay": "80"}],
    })
    draft = _run("finance_plan.py", "--case-dir", may, "--assumptions", assumptions)
    assert draft["status"] == "draft" and draft["source_snapshot"]["version_id"] == actual["snapshot_version"]
    assert draft["budget"]["projected"]["revenue"] == "1100.00"
    assert draft["budget"]["projected"]["direct_costs"] == "440.00"
    assert draft["budget"]["projected"]["operating_profit"] == "560.00"
    alternative = draft["scenarios"][0]
    assert alternative["projected"]["operating_profit"] == "510.00"
    assert alternative["projected"]["cash_balance"] is None
    assert alternative["deltas"]["cash_balance_delta"] == "-70.00"
    assert _run("finance_plan.py", "--case-dir", may, "--assumptions", assumptions)["file"] == draft["file"]
    foreign = _write(tmp_path / "other-unit.json", {"base": {"name": "Equipment", "capital_cash_outlay": "USD 80"}})
    assert "currency" in _run("finance_plan.py", "--case-dir", may, "--assumptions", foreign, expected=2)["error"]
    assert "Unknown" in Path(draft["markdown"]).read_text(encoding="utf-8")
    changed = _run("finance_plan.py", "--case-dir", may, "--source-snapshot-version", "superseded")
    assert changed["status"] == "waiting_for_evidence" and "snapshot changed" in changed["next_evidence"]
    june = _case(tmp_path, "2026-06")
    assert _run("finance_plan.py", "--case-dir", june)["status"] == "waiting_for_evidence"


def test_india_budget_discovery_through_evidence_backed_followup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))

    def mapped(case: Path, ref: str, rows: str, heading: str) -> str:
        source = tmp_path / f"{case.name}-{ref}.csv"
        source.write_text(f"Line,{heading}\n{rows}", encoding="utf-8")
        inspected = _run("discover.py", "inspect", "--input", source)
        assert heading in json.dumps(inspected)
        _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source,
             "--source-owner", "Planning" if heading == "Approved Rs" else "Accounting",
             "--period", case.name, "--independence", "internal_accounting")
        target = case / "working" / f"{ref}.csv"
        _run("map_table.py", "map", "--input", source, "--out", target, "--case-dir", case,
             "--columns-json", json.dumps({"category": "Line", "amount": heading}),
             "--static-json", json.dumps(_scope(case.name)))
        return str(target)

    def approval(case: Path, status: str, evidence_ids: list[str]) -> dict[str, Any]:
        user = _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "approval", "--text",
                    json.dumps({"decision_id": decision_id, "status": status,
                                "note": "Finance checked the source and approved the review update.", "evidence_ids": evidence_ids}))
        return _run("finance_decisions.py", "record", "--case-dir", case, "--approval-ref", user["id"],
                    expected=2 if status == "completed" and not evidence_ids else 0)

    def run(case: Path, budget: str, actual: str, *, with_outlook: bool) -> dict[str, Any]:
        plan: dict[str, dict[str, object]] = {"modules": {"budget": {"inputs": {"budget": budget, "actual": actual}}}}
        if with_outlook:
            plan["draft_outlook"] = {"assumptions": _write(tmp_path / "outlook-drivers.json", {
                "base": {"name": "Confirmed demand assumption", "revenue_delta_pct": "10"},
            })}
            plan["brief"] = {"pnl": _write(tmp_path / "april-close-pnl.json", [
                {**_scope(case.name), "revenue": "500000", "cogs": "100000", "opex": "130000"},
            ])}
        path = _write(tmp_path / f"{case.name}-fpna-plan.json", plan)
        return _run("finance_department.py", "run", "--case-dir", case, "--plan", path,
                    "--role", "planning", "--module", "budget")

    april = _case(tmp_path, "2026-04")
    budget = mapped(april, "x7", "Logistics,100000\nPremises,80000\nLicences,70000\n", "Approved Rs")
    actual = mapped(april, "p2", "Logistics,130000\nLicences,\n", "Booked Rs")
    original = Path(budget).read_bytes()
    first = run(april, budget, actual, with_outlook=True)
    module = first["workstreams"]["budget"]
    assert first["report"]["status"] == "reviewed", json.dumps(first["report"]["review"].get("errors"))
    assert module["status"] == "needs_review"
    assert [gap["kind"] for gap in module["coverage"]].count("bva_budget_pair_incomplete") == 2
    variance, = module["material_variances"]
    assert (variance["category"], variance["variance_amount"], len(variance["citations"])) == ("logistics", "30000.00", 2)
    decision_id = variance["decision_id"]
    assert first["decision_followthrough"]["items"][0]["decision_id"] == decision_id
    assert first["draft_outlook"]["scope"]["period"] == "2026-05"
    assert first["draft_outlook"]["budget"]["projected"]["revenue"] == "550000.00"
    assert first["draft_outlook"]["budget"]["projected"]["cash_balance"] is None
    assert Path(budget).read_bytes() == original
    assert approval(april, "accepted", [])["status"] == "accepted"

    may = _case(tmp_path, "2026-05")
    next_budget = mapped(may, "x7", "Logistics,100000\n", "Approved Rs")
    next_actual = mapped(may, "p2", "Logistics,102000\n", "Booked Rs")
    followup = run(may, next_budget, next_actual, with_outlook=False)
    assert followup["workstreams"]["budget"]["material_variances"] == []
    carried, = followup["decision_followthrough"]["items"]
    assert (carried["decision_id"], carried["status"]) == (decision_id, "accepted")
    assert approval(may, "completed", []).get("error")
    note = _write(tmp_path / "freight-support.json", {"review": "April expedited freight invoice and May standard rates checked"})
    evidence = _run("case_manager.py", "add-evidence", "--case-dir", may, "--file", note, "--source-owner", "Finance",
                    "--period", "2026-05", "--independence", "internal_accounting")["evidence_id"]
    assert approval(may, "completed", [evidence])["status"] == "completed"
    result, = _run("finance_decisions.py", "list", "--case-dir", may)["items"]
    assert result["decision_id"] == decision_id and result["status"] == "completed"
    assert result["outcome_review"]["evidence"][0]["evidence_id"] == evidence


def test_prior_close_superseded_message_guides_rerun(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """gate-09: bank_close_previous_receipt_invalid message must explain cascade re-run after adding evidence."""
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-05")
    # Inject a journal entry that simulates a bank-close with a stale prior receipt
    stale_receipt_path = tmp_path / "stale_receipt.json"
    stale_receipt_path.write_text("{}", encoding="utf-8")
    fake_sha = "aabbccdd" * 8
    # Directly write to the investigation-log to inject a stale prior receipt scenario
    import sys
    sys.path.insert(0, str(SCRIPTS))
    from case_manager import _append_jsonl
    _append_jsonl(case / "investigation-log.jsonl", {
        "action": "verify_bank-close",
        "outputs": {"bank_close_review": {
                        "entity_id": "IN-MAKER", "bank_account_id": "A", "currency": "INR",
                        "period_from": "2026-05-01", "period_through": "2026-05-31",
                        "state": "reconciled",
                        "previous_close_verified": True,
                        "previous_close_receipt": {"path": str(stale_receipt_path), "sha256": fake_sha}},
                    "out_file": str(stale_receipt_path), "out_sha256": fake_sha}
    })
    # Run review (no --finish to avoid report regeneration failure on stub data)
    result = _run("review_report.py", "--case-dir", case, "--allow-open-tasks", expected=1)
    errors = result.get("errors", [])
    receipt_errors = [e for e in errors if e.get("kind") == "bank_close_previous_receipt_invalid"]
    assert receipt_errors, f"expected bank_close_previous_receipt_invalid; got: {[e['kind'] for e in errors]}"
    msg = receipt_errors[0]["detail"]
    assert "re-run" in msg.lower() or "rerun" in msg.lower(), (
        f"message should guide re-running the prior close; got: {msg!r}")


def test_in_process_runner_preserves_json_errors_and_sibling_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import finance_close

    case = _case(tmp_path, "2026-04")
    resumed, code = finance_close._run("case_manager.py", "resume", "--case-dir", case, "--json")
    assert code == 0 and resumed["case_id"] == "close-2026-04"

    bad_cli, bad_code = finance_close._run("case_manager.py", "--unknown-flag")
    assert bad_code == 2 and "error" in bad_cli

    assert finance_close._in_process_main("nonexistent_script.py") is None
    monkeypatch.setattr(sys.modules["case_manager"], "__file__", str(tmp_path / "other" / "case_manager.py"))
    assert finance_close._in_process_main("case_manager.py") is None
