from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _csv(path: Path, rows: list[dict[str, str]]) -> Path:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=sorted({key for row in rows for key in row}) or ["id"])
        writer.writeheader()
        writer.writerows(rows)
    return path


def _run(script: str, *args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-X", "utf8", str(_SCRIPTS / script), *map(str, args)], capture_output=True, encoding="utf-8")


def _check(*args: str | Path) -> dict:
    result = _run("verify_checks.py", *args)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_connected_evidence_preserves_approval_scope_and_partial_coverage(tmp_path: Path) -> None:
    case = tmp_path / "case"

    def cm(action: str, *args: str | Path, exit_code: int = 0) -> dict:
        result = _run("case_manager.py", action, "--case-dir", case, *args)
        assert result.returncode == exit_code, result.stderr or result.stdout
        return json.loads(result.stderr if exit_code else result.stdout)

    cm("init", "--case-id", "discovery", "--title", "Export review", "--concern", "Obtain purchasing records",
       "--period", "2026-04", "--business", "Synthetic", "--objective", "Trace scoped purchase approvals", "--authorized-root", tmp_path)
    request = cm("record-input", "--kind", "request", "--text", "Inspect the April purchase report.")
    cm("upsert-task", "--id", "T-1", "--title", "Inspect April purchase records", "--status", "in_progress", "--request-ref", request["id"])
    evidence = _csv(tmp_path / "purchases.csv", [{"record_id": "PUR-1", "amount": "12500"}])
    receipt_file = tmp_path / "retrieval.json"
    receipt = {
        "mode": "computer_use", "system": "TallyPrime", "workspace": "Company A", "source_locator": "Purchase Register",
        "scope": "April 2026, selected warehouse", "retrieved_at": request["timestamp"],
        "approval_ref": request["id"], "coverage": "partial", "coverage_detail": "One page is unavailable.",
    }

    def save(change: dict[str, str]) -> None:
        receipt_file.write_text(json.dumps({**receipt, **change}), encoding="utf-8")

    args = ("--file", evidence, "--source-owner", "Purchasing", "--period", "2026-04", "--independence", "internal_accounting", "--task-id", "T-1")
    receipt_args = (*args, "--retrieval-json-file", receipt_file)
    save({})
    assert "recorded case approval" in cm("add-evidence", *receipt_args, exit_code=2)["error"]
    approval = cm("record-input", "--kind", "approval", "--text", "I authorize read and export of Company A's April warehouse purchase report.")
    receipt.update(approval_ref=approval["id"], retrieved_at=approval["timestamp"])
    save({"retrieved_at": "unknown date"})
    assert "ISO 8601" in cm("add-evidence", *receipt_args, exit_code=2)["error"]
    save({"retrieved_at": "2026-04-01T10:00:00+05:30"})
    assert "precedes the recorded approval" in cm("add-evidence", *receipt_args, exit_code=2)["error"]
    save({"coverage_detail": ""})
    assert "requires a coverage_detail" in cm("add-evidence", *receipt_args, exit_code=2)["error"]
    save({})
    record = cm("add-evidence", *receipt_args)
    assert record["retrieval"] == receipt
    assert "One page is unavailable." in record["coverage_gaps"]
    assert cm("add-evidence", *args)["retrieval"] == receipt
    save({"workspace": "Company B"})
    assert "keep its retrieval record" in cm("add-evidence", *receipt_args, exit_code=2)["error"]

    state = cm("resume", "--json")
    assert state["evidence_integrity"][0]["retrieval"] == receipt
    assert any(row.get("task_id") == "T-1" and row.get("retrieval") == receipt for row in state["recent_journal"])
    cm("log", "--action", "analyze", "--summary", "Compared the available purchase rows.", "--task-id", "T-1", "--inputs-json", json.dumps([str(evidence)]))
    cm("upsert-task", "--id", "T-1", "--title", "Inspect April purchase records", "--status", "insufficient_evidence",
       "--outcome", "The available pages were reviewed. One unavailable page limits coverage.")
    report = case / "reports" / "scope-report.md"
    cm("report", "--out", report)
    content = report.read_text(encoding="utf-8")
    assert "Scoped coverage partial" in content and f"Case approval {approval['id']}" in content
    review_args = ("--case-dir", case, "--report", report, "--allow-open-tasks")
    result = _run("review_report.py", *review_args)
    assert result.returncode == 0, result.stderr or result.stdout
    report.write_text(content.replace("Scoped coverage partial", "Scoped coverage complete"), encoding="utf-8")
    result = _run("review_report.py", *review_args)
    assert result.returncode != 0 and "retrieval_report_drift" in result.stdout

    export = _csv(tmp_path / "delivery.csv", [{"record_id": "GRN-1"}])
    receipt.pop("approval_ref")
    save({"mode": "user_export", "source_locator": "Warehouse receipt export", "coverage": "unknown", "coverage_detail": "Export filters were unavailable."})
    supplied = cm("add-evidence", "--file", export, "--source-owner", "Warehouse", "--period", "2026-04",
                  "--independence", "independent_operational", "--retrieval-json-file", receipt_file)
    assert supplied["retrieval"]["mode"] == "user_export" and "approval_ref" not in supplied["retrieval"]


def test_indian_tender_shared_portal_and_repeat_rotation(tmp_path: Path) -> None:
    bids = []
    awards = []
    for index, winner in enumerate("ABAB", start=1):
        scope = {"buyer_id": "B1", "tender_id": f"T-{index}", "lot_id": "01"}
        for bidder in ("A", "B", "C"):
            bids.append({
                **scope, "bidder_id": bidder, "bid_status": "withdrawn" if bidder == "C" else "qualified",
                "submission_ip": "192.0.2.1" if index == 1 and bidder in {"A", "C"} else "",
                "submission_account": "portal-acct" if index == 1 and bidder in {"A", "B"} else "",
            })
        awards.append({
            **scope, "category_id": "TUBES", "winner_id": winner,
            "award_date": f"2026-04-0{index}", "award_basis": "competitive",
        })
    bids_path = _csv(tmp_path / "bids.csv", bids)
    awards_path = _csv(tmp_path / "awards.csv", awards)
    args = ("procurement", "--bids", bids_path, "--awards", awards_path)
    results = _check(*args)
    findings = {item["kind"]: item for item in results["findings"]}
    assert set(findings) == {"procurement_shared_submission_account", "procurement_repeated_award_rotation", "procurement_shared_submission_ip"}
    assert findings["procurement_shared_submission_ip"]["bidder_ids"] == ["A", "C"]
    assert findings["procurement_shared_submission_ip"]["evidence_confidence"] == "low"
    assert findings["procurement_repeated_award_rotation"]["tender_ids"] == ["T-1", "T-2", "T-3", "T-4"]
    assert {Path(source["file"]).name for source in findings["procurement_repeated_award_rotation"]["citations"]} == {"bids.csv", "awards.csv"}
    assert all("excess_amount" not in finding for finding in findings.values())

    for bid in bids[:3]:
        bid.update(approved_submission_agent_id="agent-01", agent_approval_ref="approved-01")
    for award in awards:
        award.update(award_basis="framework_rotation", approval_ref="RF-02")
    _csv(bids_path, bids)
    _csv(awards_path, awards)
    clean = _check(*args)
    assert not clean["findings"]
    assert len(clean["lookalikes_filtered"]) == 6

    _csv(bids_path, [bid for bid in bids if bid["bidder_id"] == "A"])
    incomplete = _check(*args)
    assert not incomplete["findings"]
    assert {row["kind"] for row in incomplete["coverage_limitations"]} >= {
        "procurement_missing_competitor_bids", "procurement_award_history_unresolved",
    }
    assert _run("verify_checks.py", *args, "--out", bids_path).returncode == 2


def test_register_unrecorded_sales_and_settled_refund_support(tmp_path: Path) -> None:
    def movement(event_id: str, kind: str, amount: str, day: str, **extra: str) -> dict[str, str]:
        return {"location_id": "PUNE-1", "event_id": event_id, "event_type": kind, "amount": amount, "date": f"2026-04-{day}", "currency": "INR", **extra}

    sale = movement("S1", "sale", "1200", "01", tender_token="UPI-A")
    refund1 = movement("R1", "refund", "400", "06", original_sale_id="S1", actor_id="clerk01")
    refund2 = movement("R2", "refund", "850", "07", original_sale_id="S1", actor_id="clerk01")
    sale2 = movement("S2", "sale", "200", "03")
    sale3 = movement("S3", "sale", "90", "03")
    recent = movement("S4", "sale", "100", "19")
    void = movement("V1", "void", "0", "06")
    events = _csv(tmp_path / "pos.csv", [sale, refund1, refund2, sale2, recent, void])
    books = _csv(tmp_path / "books.csv", [sale, refund1, refund2])
    settlements = _csv(tmp_path / "settlements.csv", [sale, {**refund1, "tender_token": "UPI-B"}, refund2, sale2, sale3, movement("V1", "sale", "80", "06")])
    returns = _csv(tmp_path / "returns.csv", [{**refund2, "evidence_type": "return", "document_ref": "re-02"}])
    args = ("register", "--pos-events", events, "--bookings", books, "--settlements", settlements,
            "--scope-start", "2026-04-01", "--as-of-date", "2026-04-20")
    results = _check(*args, "--return-evidence", returns)
    findings = {item["kind"]: item for item in results["findings"]}
    assert set(findings) == {
        "register_sale_missing_from_books", "register_settled_sale_missing_from_register", "register_settled_refund_support_gap",
        "register_cumulative_refund_exceeds_sale", "register_void_with_financial_movement",
    }
    assert findings["register_cumulative_refund_exceeds_sale"]["excess_amount"] == "50.00"
    support = findings["register_settled_refund_support_gap"]
    assert (support["event_id"], support["excess_amount"], support["recorded_actor"]) == ("R1", "400.00", "clerk01")
    assert {Path(item["file"]).name for item in support["citations"]} == {"pos.csv", "settlements.csv"}
    assert not any(item["kind"] == "register_settled_refund_support_gap" for item in _check(*args)["findings"])
    assert any(limit["kind"] == "register_independent_input_missing" for limit in _check(*args)["coverage_limitations"])

    refund2["amount"] = "800"
    _csv(events, [sale, refund1, refund2, sale2, recent, void])
    _csv(books, [sale, refund1, refund2, sale2])
    _csv(settlements, [sale, {**refund1, "tender_token": "UPI-B"}, refund2, sale2])
    _csv(returns, [{**refund1, "evidence_type": "approved_exception", "document_ref": "approval-11", "approved_by": "manager01"},
                   {**refund2, "evidence_type": "return", "document_ref": "return-11"}])
    assert not _check(*args, "--return-evidence", returns)["findings"]
    assert _run("verify_checks.py", *args, "--return-evidence", settlements).returncode == 2

    _csv(books, [{**sale, "amount": "1100"}, refund1, refund2])
    _csv(settlements, [
        sale, {**refund1, "amount": "0"}, refund2,
        {**sale2, "event_id": "", "payout_id": "BATCH-01"},
    ])
    partial = _check(*args, "--return-evidence", returns)
    assert {(f["kind"], f["event_id"]) for f in partial["findings"]} == {
        ("register_gross_amount_mismatch", "S1"), ("register_sale_missing_from_books", "S2"),
    }
    assert any(g["kind"] == "register_unlinked_movement_rows" and g["table"] == "settlements" for g in partial["coverage_limitations"])
    assert any(g["kind"] == "register_invalid_movement_rows" and g["table"] == "settlements" for g in partial["coverage_limitations"])


def test_itc_claim_uses_dated_independent_receipt_in_addition_to_gstr2b(tmp_path: Path) -> None:
    invoice = {"supplier_gstin": "27ABCDE1234F1Z0", "recipient_gstin": "27AAACA1234F1ZA", "invoice_no": "INV-01", "invoice_date": "2026-04-01"}
    tax = {**invoice, "taxable_value": "10000", "igst": "1800", "currency": "INR"}
    claim = {**tax, "itc_claim_date": "2026-04-20", "itc_availed_amount": "1800"}
    missing = {**invoice, "receipt_status": "not_received", "evidence_date": "2026-04-18", "document_ref": "warehouse-register-01"}
    received = {**missing, "receipt_status": "received", "evidence_date": "2026-04-22", "document_ref": "grn-111"}
    books = _csv(tmp_path / "purchases.csv", [claim])
    portal = _csv(tmp_path / "2b.csv", [tax])
    evidence = _csv(tmp_path / "receipt_evidence.csv", [missing, received])
    args = ("gst-itc", "--books", books, "--gstr2b", portal, "--receipt-evidence", evidence)
    results = _check(*args)
    assert results["input_summary"]["exact_matches"] == 1
    findings = [item for item in results["findings"] if item["kind"] == "gst_itc_claim_receipt_exception"]
    assert len(findings) == 1 and findings[0]["excess_amount"] == "1800.00"
    assert {(Path(item["file"]).name, item["row"]) for item in findings[0]["citations"]} == {("purchases.csv", 2), ("receipt_evidence.csv", 2)}

    _csv(evidence, [missing, {**received, "receipt_status": "deemed_received", "evidence_date": "2026-04-19"}])
    assert not _check(*args)["findings"]
    _csv(evidence, [{**missing, "recipient_gstin": "OTHER-BRANCH"}, received])
    incomplete = _check(*args)
    assert not incomplete["findings"]
    assert any(limit["kind"] == "gst_itc_receipt_evidence_unresolved" for limit in incomplete["coverage_limitations"])
    _csv(books, [tax])
    assert any(limit["kind"] == "gst_itc_explicit_claims_missing" for limit in _check(*args)["coverage_limitations"])


def test_related_party_funding_uses_independent_group_and_approval_records(tmp_path: Path) -> None:
    group = {"entity_id": "SUB-1", "counterparty_id": "HOLDCO-2"}
    scope = {**group, "transaction_id": "ADVANCE-11", "currency": "INR"}
    bank = {**scope, "txn_type": "intercorporate_advance", "date": "2026-04-10", "amount": "250000", "is_related_party": "false"}
    relation = {**group, "effective_from": "2026-04-01", "relationship_ref": "group-register-1", "approval_required": "yes"}
    approval = {**scope, "status": "approved", "approved_amount": "300000", "approval_date": "2026-04-12", "approval_ref": "board-minutes-2"}
    transactions = _csv(tmp_path / "transactions.csv", [bank])
    relationships = _csv(tmp_path / "relationships.csv", [relation])
    approvals = _csv(tmp_path / "approvals.csv", [approval])
    args = ("statutory-audit", "--transactions", transactions, "--relationship-register", relationships)
    with_approvals = (*args, "--rpt-approvals", approvals)

    (finding,) = _check(*with_approvals)["findings"]
    assert (finding["kind"], finding["excess_amount"]) == ("rpt_funding_governance_exception", "250000.00")
    assert "no matching effective approval" in finding["calculation"]
    assert {(Path(item["file"]).name, item["row"]) for item in finding["citations"]} == {
        (transactions.name, 2), (relationships.name, 2), (approvals.name, 2),
    }

    _csv(transactions, [{**bank, "is_related_party": "true"}])
    approved_before = {**approval, "approval_date": "2026-04-08"}
    _csv(approvals, [approved_before])
    assert not _check(*with_approvals)["findings"]
    _csv(approvals, [approved_before, {**approval, "approval_date": "2026-04-09", "status": "revoked"}])
    assert _check(*with_approvals)["findings"][0]["kind"] == "rpt_funding_governance_exception"
    incomplete = _check(*args)
    assert not incomplete["findings"]
    assert any(limit["kind"] == "rpt_funding_approval_register_missing" for limit in incomplete["coverage_limitations"])


def test_register_finding_survives_strict_case_report_review(tmp_path: Path) -> None:
    case = tmp_path / "case"
    scripts = ("case_manager.py", "triage.py", "review_report.py")

    def run_json(script: str, *args: str | Path) -> dict:
        result = _run(script, *args)
        assert result.returncode == 0, result.stderr or result.stdout
        return json.loads(result.stdout)

    movement = {"location_id": "PUNE-2", "event_id": "S-1", "date": "2026-04-02", "event_type": "sale", "amount": "200", "currency": "INR"}
    register = _csv(tmp_path / "pos.csv", [movement])
    books = _csv(tmp_path / "bookings.csv", [{**movement, "amount": "165"}])
    tender = _csv(tmp_path / "settlements.csv", [movement])
    returns = _csv(tmp_path / "return_evidence.csv", [])
    run_json(scripts[0], "init", "--case-dir", case, "--case-id", "register-stress", "--title", "Register discrepancy",
             "--concern", "Sale posting difference", "--period", "2026-04", "--business", "Synthetic retailer",
             "--objective", "Reconcile register settlement and books", "--authorized-root", tmp_path)
    for path, owner in ((register, "Register"), (books, "Books"), (tender, "Acquirer"), (returns, "Store operations")):
        run_json(scripts[0], "add-evidence", "--case-dir", case, "--file", path, "--source-owner", owner,
                 "--period", "2026-04", "--independence", "independent_financial")
    run_json(scripts[0], "add-hypothesis", "--case-dir", case, "--id", "H-1", "--statement", "A booked sale amount differs from the register",
             "--alternative", "Excluded fees", "--required-evidence", "Register and sales ledger", "--status", "supported")
    output = case / "working" / "register-check.json"
    _check("register", "--pos-events", register, "--bookings", books, "--settlements", tender, "--return-evidence", returns,
           "--scope-start", "2026-04-01", "--as-of-date", "2026-04-15", "--case-dir", case, "--out", output)
    result = run_json(scripts[1], "--input", output, "--case-dir", case)
    (finding,) = result["findings"]
    assert finding["financial_impact"] == "35.00"
    finding["hypothesis_ids"] = ["H-1"]
    item = tmp_path / "finding.json"
    item.write_text(json.dumps(finding), encoding="utf-8")
    run_json(scripts[0], "upsert-finding", "--case-dir", case, "--json-file", item)
    run_json(scripts[0], "report", "--case-dir", case, "--xlsx")
    assert run_json(scripts[2], "--case-dir", case, "--strict-evidence")["passed"]


def test_founder_queue_consolidates_and_reassesses_operational_incidents(tmp_path: Path) -> None:
    case = tmp_path / "case"

    def run_json(script: str, *args: str | Path) -> dict:
        result = _run(script, *args)
        assert result.returncode == 0, result.stderr or result.stdout
        return json.loads(result.stdout)

    def review_row(incident_type: str, scenario: str, value: str, **fields: str) -> dict[str, str]:
        return {
            "entity_id": "COMP-A", "incident_type": incident_type, "incident_id": "ITEM-1",
            "scenario": scenario, "claimed_value": value, "decision_date": "2026-04-20", **fields,
        }

    def proof_row(review: dict[str, str], value: str, day: str = "2026-04-09") -> dict[str, str]:
        return {**review, "supported_value": value, "proof_date": day, "document_ref": "Independent record"}

    lease = review_row("lease", "lease_authority", "approved")
    fuel = review_row("fuel_event", "fuel_vehicle", "FLEET-A")
    repair = review_row("repair", "repair_rate", "1100", unit="job excluding GST", currency="INR")
    payroll = review_row("payroll_period", "payroll_hours", "10", unit="overtime hours")
    charging = review_row("charge_session", "charging_vehicle", "TEMP-UNIT")
    review_rows = _csv(tmp_path / "reviews.csv", [lease, fuel, repair, payroll, charging])
    proof = _csv(tmp_path / "proof.csv", [
        proof_row(fuel, "FLEET-B"), proof_row(repair, "850"), proof_row(payroll, "8"),
        proof_row(charging, "TEMP-UNIT"), proof_row(lease, "approved", "2026-04-11"),
    ])
    invoice = _csv(tmp_path / "lines.csv", [{
        "invoice_id": "INV-1", "po_id": "PO-1", "item_code": "REPAIR", "qty": "1", "unit_price": "1100",
        "tax_amount": "0", "line_total": "1100", "currency": "INR",
    }])
    rates = _csv(tmp_path / "orders.csv", [{
        "po_id": "PO-1", "item_code": "REPAIR", "qty": "1", "unit_price": "850", "currency": "INR",
    }])
    index = _csv(tmp_path / "links.csv", [
        {**repair, "function": "Procurement", "flow": "Payables", "check_kind": "rate_overbilling",
         "citation_file": "lines.csv", "citation_row": "2", "link_basis": "shared_approval", "link_ref": "PRIVATE-APPROVER"},
        {**fuel, "function": "Operations", "flow": "Payables", "check_kind": "fuel_vehicle",
         "citation_file": "reviews.csv", "citation_row": "3", "link_basis": "shared_approval", "link_ref": "PRIVATE-APPROVER"},
    ])
    run_json("case_manager.py", "init", "--case-dir", case, "--case-id", "founder-review", "--title", "Synthetic review",
             "--concern", "Upcoming commitments", "--period", "2026-04", "--business", "Synthetic operator",
             "--objective", "Verify commitments and related payouts", "--authorized-root", tmp_path)
    for path, owner in ((review_rows, "Requestors"), (proof, "Independent verifier"), (invoice, "Buyers"),
                        (rates, "Contracts"), (index, "Case reviewer")):
        run_json("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", owner,
                 "--period", "2026-04", "--independence", "independent_operational" if path == proof else "internal_accounting")
    run_json("case_manager.py", "add-hypothesis", "--case-dir", case, "--id", "H-1", "--statement", "Check the basis for upcoming commitments and payouts",
             "--alternative", "Approved changes", "--required-evidence", "Independent operational records", "--status", "supported")

    def operational(as_of: str) -> tuple[Path, dict]:
        path = case / "working" / f"operations-{as_of}.json"
        return path, _check("operational-review", "--reviews", review_rows, "--operational-proof", proof,
                            "--as-of-date", as_of, "--case-dir", case, "--out", path)

    ops, results = operational("2026-04-10")
    statuses = {f["kind"]: f["status"] for f in results["findings"]}
    assert statuses == {
        "lease_authority": "insufficient_evidence", "fuel_vehicle": "verified_discrepancy",
        "repair_rate": "verified_discrepancy", "payroll_hours": "verified_discrepancy",
    }
    assert [r["check_kind"] for r in results["cleared_reviews"]] == ["charging_vehicle"]
    finance = case / "working" / "finance.json"
    _check("discrepancies", "--invoice-lines", invoice, "--po-lines", rates, "--case-dir", case, "--out", finance)
    triaged = run_json("triage.py", "--input", ops, "--input", finance, "--incident-links", index, "--case-dir", case)
    for finding in triaged["findings"]:
        if finding["status"] != "insufficient_evidence":
            item = tmp_path / "finding.json"
            finding["hypothesis_ids"] = ["H-1"]
            item.write_text(json.dumps(finding), encoding="utf-8")
            run_json("case_manager.py", "upsert-finding", "--case-dir", case, "--json-file", item)

    result = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    report = Path(result["report_path"])
    markdown = report.read_text(encoding="utf-8")
    overview = markdown.split("<details>", 1)[0]
    assert "4 open incidents from 5 findings" in overview, (overview, [f["check_kind"] for f in triaged["findings"]])
    assert "Procurement · Payables" in overview and "Payroll · Payroll payouts" in overview
    assert "Shared approval record" in overview and "```mermaid" in overview
    assert "PRIVATE-APPROVER" not in overview
    assert "Intent remains undetermined." in overview
    assert run_json("review_report.py", "--case-dir", case, "--strict-evidence")["passed"]

    report.write_text(markdown.replace("4 open incidents", "5 open incidents"), encoding="utf-8")
    rejected = _run("review_report.py", "--case-dir", case, "--strict-evidence")
    assert rejected.returncode != 0 and "founder_overview_drift" in rejected.stdout

    same_day_gap = case / "working" / "same-day-gap.json"
    _check("operational-review", "--reviews", review_rows, "--as-of-date", "2026-04-11", "--case-dir", case,
           "--out", same_day_gap)
    run_json("triage.py", "--input", same_day_gap, "--case-dir", case)
    updated, _ = operational("2026-04-11")
    run_json("triage.py", "--input", updated, "--case-dir", case)
    run_json("triage.py", "--input", ops, "--case-dir", case)
    run_json("triage.py", "--input", same_day_gap, "--case-dir", case)
    result = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    markdown = Path(result["report_path"]).read_text(encoding="utf-8")
    assert "3 open incidents from 4 findings" in markdown
    assert "Resolved from supporting records on 2026-04-11" in markdown
    assert "Shared approval record" in markdown.split("<details>", 1)[0]
    assert run_json("review_report.py", "--case-dir", case, "--strict-evidence")["passed"]


def test_paid_assets_usage_and_critical_payables_reach_one_report(tmp_path: Path) -> None:
    case = tmp_path / "case"
    entity = {"entity_id": "CO-A"}
    current = {**entity, "snapshot_date": "2026-04-15"}
    assets = _csv(tmp_path / "assets.csv", [
        {**current, "asset_id": asset_id, "asset_state": state, "in_service_since": commissioned}
        for asset_id, state, commissioned in (
            ("A1", "in_service", "2025-12-01"), ("A2", "standby", ""),
            ("A3", "in_service", "2025-12-01"), ("A4", "in_service", "2026-04-01"),
        )
    ])
    purchases = _csv(tmp_path / "settled.csv", [
        {**entity, "acquisition_id": "AC1", "asset_id": "A1", "settled_date": "2025-12-01"},
        {**entity, "acquisition_id": "AC2", "asset_id": "", "settled_date": "2026-04-01"},
        {"entity_id": "CO-B", "acquisition_id": "AC1", "asset_id": "A1", "settled_date": "2026-04-01"},
    ])
    window = {**entity, "window_start": "2026-01-01", "window_end": "2026-04-15", "activity_count": "0"}
    usage = _csv(tmp_path / "usage.csv", [
        {**window, "asset_id": "A1", "coverage_complete": "true"},
        {**window, "asset_id": "A2", "coverage_complete": "true"},
        {**window, "asset_id": "A3", "coverage_complete": "false"},
        {**window, "asset_id": "A4", "coverage_complete": "true"},
    ])
    ap = _csv(tmp_path / "payables.csv", [
        {**current, "payable_id": "AP1", "open_balance": "24000", "currency": "INR", "due_date": "2026-04-28"},
        {**current, "payable_id": "AP2", "open_balance": "200000", "currency": "INR", "due_date": "2026-04-01"},
    ])
    terms = _csv(tmp_path / "terms.csv", [
        {**entity, "payable_id": "AP1", "confirmed_date": "2026-04-13", "settle_by": "2026-04-19",
         "continuity_impact": "service_suspension", "payment_lead_days": "2"},
    ])

    def run_json(script: str, *args: str | Path) -> dict:
        result = _run(script, *args)
        assert result.returncode == 0, result.stderr or result.stdout
        return json.loads(result.stdout)

    run_json("case_manager.py", "init", "--case-dir", case, "--case-id", "asset-review", "--title", "Asset and continuity review",
             "--concern", "Check settled equipment purchases and essential payments", "--period", "2026-04",
             "--business", "Synthetic operator", "--objective", "Assess assets and operating deadlines", "--authorized-root", tmp_path)
    for path, owner, source_type in (
        (assets, "Asset custodian", "independent_operational"),
        (purchases, "Finance", "internal_accounting"),
        (usage, "Fleet dispatch", "independent_operational"),
        (ap, "Payables", "internal_accounting"),
        (terms, "Facilities", "independent_operational"),
    ):
        run_json("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", owner,
                 "--period", "2026-04", "--independence", source_type)
    output = case / "working" / "asset-continuity.json"
    result = _check("asset-continuity", "--case-dir", case, "--out", output,
                    "--asset-purchases", purchases, "--asset-register", assets, "--asset-usage", usage,
                    "--open-payables", ap, "--operating-dependencies", terms, "--as-of-date", "2026-04-15")
    findings = result["findings"]
    assert [f["incident"]["entity_id"] for f in findings if f["kind"] == "paid_asset_register_link"] == ["CO-A", "CO-B"]
    assert {i["asset_id"]: i["usage_assessment"] for i in result["asset_inventory"]} == {
        "A1": "idle_candidate", "A2": "declared_exception", "A3": "usage_unverified", "A4": "recently_in_service",
    }
    assert result["asset_inventory"][0]["linked_settled_acquisitions"] == 1
    (operating,) = [f for f in findings if f["kind"] == "critical_payable_clearance"]
    assert operating["decision"]["due_date"] == "2026-04-17"
    assert operating["decision"]["open_balance"] == "24000.00"
    assert "excess_amount" not in operating
    triaged = run_json("triage.py", "--input", output, "--case-dir", case)
    assert triaged["substantive_count"] == 1
    report_result = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    markdown = Path(report_result["report_path"]).read_text(encoding="utf-8")
    overview = markdown.split("<details>", 1)[0]
    assert "Issue 1 · Confirm settlement for a critical payable" in overview
    assert "Act by 2026-04-17" in overview and "Service could be suspended" in overview
    assert "Open balance INR 24,000.00" in overview and "200,000" not in overview
    assert "Review an idle operating asset" in overview
    assert run_json("review_report.py", "--case-dir", case)["passed"]

    payroll = tmp_path / "payroll-followup.json"
    payroll.write_text(json.dumps({
        "id": "F-900", "check_kind": "payroll_eligibility", "title": "Verify eligibility for this payout",
        "status": "insufficient_evidence", "evidence_confidence": "low", "summary": "Payroll cutoff needs an eligibility check.",
        "alternative_explanations": ["The payout may be an approved settlement."],
        "incident": {**entity, "incident_type": "payroll", "incident_id": "PY1", "function": "Payroll", "flow": "Payroll payouts"},
        "decision": {"as_of": "2026-04-15", "due_date": "2026-04-16", "owner_role": "HR reviewer"},
    }), encoding="utf-8")
    run_json("case_manager.py", "upsert-finding", "--case-dir", case, "--json-file", payroll)
    focus = next(f["id"] for f in triaged["findings"] if f["check_kind"] == "paid_asset_register_link")
    focused = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx", "--queue-limit", "3", "--focus-finding", focus)
    report = Path(focused["report_path"])
    overview = report.read_text(encoding="utf-8").split("<details>", 1)[0]
    assert "Showing 3 incidents" in overview
    assert "Issue 1 · Verify eligibility for this payout" in overview
    assert "Issue 2 · Confirm settlement for a critical payable" in overview
    assert f"Issue 3 · Locate the paid asset.** Needs evidence. Verify the asset tag, receiving record and register entry. ({focus})" in overview
    assert run_json("review_report.py", "--case-dir", case)["passed"]

    outside = case / "working" / "outside-lookahead.json"
    _check("asset-continuity", "--case-dir", case, "--out", outside,
           "--open-payables", ap, "--operating-dependencies", terms, "--as-of-date", "2026-04-15", "--horizon-days", "0")
    run_json("triage.py", "--input", outside, "--case-dir", case)
    deferred = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    markdown = Path(deferred["report_path"]).read_text(encoding="utf-8")
    assert "Confirm settlement for a critical payable" not in markdown.split("<details>", 1)[0]
    assert "Outside the current lookahead on 2026-04-15" in markdown
    assert run_json("review_report.py", "--case-dir", case)["passed"]

    closed_ap = _csv(tmp_path / "closed-ap.csv", [
        {**current, "snapshot_date": "2026-04-16", "payable_id": "AP1", "open_balance": "0", "currency": "INR"},
    ])
    closed_terms = _csv(tmp_path / "closed-terms.csv", [
        {**entity, "payable_id": "AP1", "confirmed_date": "2026-04-16", "continuity_impact": "service_suspension",
         "settlement_ref": "ACK-1", "settled_date": "2026-04-16"},
    ])
    for path, owner, source_type in (
        (closed_ap, "Payables", "internal_accounting"), (closed_terms, "Facilities", "independent_operational"),
    ):
        run_json("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--source-owner", owner,
                 "--period", "2026-04", "--independence", source_type)
    closed = case / "working" / "closed-continuity.json"
    _check("asset-continuity", "--case-dir", case, "--out", closed,
           "--open-payables", closed_ap, "--operating-dependencies", closed_terms, "--as-of-date", "2026-04-16")
    run_json("triage.py", "--input", closed, "--case-dir", case)
    run_json("triage.py", "--input", output, "--case-dir", case)
    report_result = run_json("case_manager.py", "report", "--case-dir", case, "--xlsx")
    markdown = Path(report_result["report_path"]).read_text(encoding="utf-8")
    assert "Confirm settlement for a critical payable" not in markdown.split("<details>", 1)[0]
    assert "Resolved from supporting records on 2026-04-16" in markdown
    assert run_json("review_report.py", "--case-dir", case)["passed"]


def test_asset_continuity_windows_use_profile_and_allow_case_override(tmp_path: Path) -> None:
    profile = tmp_path / "profile"
    created = _run("profile_manager.py", "init", "--profile-dir", profile, "--company", "Synthetic operator", "--currency", "INR")
    assert created.returncode == 0, created.stderr
    config = tmp_path / "thresholds.json"
    config.write_text('{"asset_idle_days": 30, "critical_payable_horizon_days": 21}', encoding="utf-8")
    configured = _run("profile_manager.py", "set-thresholds", "--profile-dir", profile, "--thresholds-json", config)
    assert configured.returncode == 0, configured.stderr
    register = _csv(tmp_path / "assets.csv", [
        {"entity_id": "A", "asset_id": "1", "asset_state": "standby", "snapshot_date": "2026-04-15"},
    ])
    args = ("asset-continuity", "--asset-register", register, "--as-of-date", "2026-04-15")
    assert _check(*args)["parameters"] == {"as_of": "2026-04-15", "idle_days": 90, "horizon_days": 14}
    assert _check(*args, "--profile-dir", profile)["parameters"] == {
        "as_of": "2026-04-15", "idle_days": 30, "horizon_days": 21,
    }
    assert _check(*args, "--profile-dir", profile, "--horizon-days", "0")["parameters"]["horizon_days"] == 0
    config.write_text('{"asset_idle_days": 1.5}', encoding="utf-8")
    rejected = _run("profile_manager.py", "set-thresholds", "--profile-dir", profile, "--thresholds-json", config)
    assert rejected.returncode != 0 and "a whole number" in rejected.stderr
    assert _check(*args, "--profile-dir", profile)["parameters"]["idle_days"] == 30


def test_case_taskboard_keeps_blockers_dependencies_and_outcomes(tmp_path: Path) -> None:
    case = tmp_path / "case"

    def run_json(script: str, *args: str | Path, wanted: int = 0) -> dict:
        result = _run(script, *args)
        assert result.returncode == wanted, result.stderr or result.stdout
        return json.loads(result.stdout if script == "review_report.py" or wanted == 0 else result.stderr)

    def cm(command: str, *args: str, wanted: int = 0) -> dict:
        return run_json("case_manager.py", command, "--case-dir", case, *args, wanted=wanted)

    run_json("case_manager.py", "init", "--case-dir", case, "--case-id", "taskboard", "--title", "Review delivery",
             "--concern", "Receipt needed", "--period", "2026-04", "--business", "Synthetic buyer",
             "--objective", "Join receiving evidence", "--authorized-root", tmp_path)
    request = cm("record-input", "--kind", "request", "--text", "Check whether the paid equipment arrived.")
    assert any(g["kind"] == "untracked_request" for g in cm("check-gaps", "--json")["gaps"])
    cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "blocked",
       "--request-ref", request["id"], "--blocker", "Await receiving log from the warehouse.")
    cm("upsert-task", "--id", "T-2", "--title", "Verify delivery", "--status", "pending", "--depends-on", "T-1")
    cm("upsert-task", "--id", "T-3", "--title", "Check vendor age", "--status", "pending")
    assert "requires --blocker" in cm("upsert-task", "--id", "T-4", "--title", "Wait for approval", "--status", "blocked", wanted=2)["error"]
    cm("upsert-task", "--id", "T-4", "--title", "Review delivery finding", "--status", "pending", "--depends-on", "T-2")
    resumed = cm("resume", "--json")
    assert [t["id"] for t in resumed["ready_tasks"]] == ["T-3"]
    assert [t["unmet_dependencies"] for t in resumed["waiting_on_tasks"]] == [["T-1"], ["T-2"]]
    assert any(g["kind"] == "blocked_task" for g in cm("check-gaps", "--json")["gaps"])
    assert "waiting for: T-1" in cm("upsert-task", "--id", "T-2", "--title", "Verify delivery", "--status", "done", wanted=2)["error"]
    assert "cycle" in cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "pending",
                         "--depends-on", "T-2", wanted=2)["error"]

    register = _csv(tmp_path / "task-assets.csv", [
        {"entity_id": "A", "asset_id": "1", "asset_state": "standby", "snapshot_date": "2026-04-15"},
    ])
    run_json("case_manager.py", "add-evidence", "--case-dir", case, "--file", register,
             "--source-owner", "Asset custodian", "--period", "2026-04", "--independence", "internal_accounting")
    output = case / "working" / "task-check.json"
    verify_args = ("asset-continuity", "--asset-register", register, "--as-of-date", "2026-04-15", "--case-dir", case, "--out", output)
    assert "waiting for: T-1" in run_json("verify_checks.py", *verify_args, "--task-id", "T-2", wanted=2)["error"]
    assert "Unknown task ID" in run_json("verify_checks.py", *verify_args, "--task-id", "T-404", wanted=2)["error"]
    assert not output.exists()
    run_json("verify_checks.py", *verify_args, "--task-id", "T-3")
    run_json("triage.py", "--input", output, "--case-dir", case, "--task-id", "T-3")
    cm("log", "--task-id", "T-1", "--action", "evidence_request", "--summary", "Requested the dated receiving log.")
    actions = cm("resume", "--json")["recent_journal"]
    assert {(a["action"], a["task_id"]) for a in actions if a.get("task_id")} >= {
        ("verify_asset-continuity", "T-3"), ("triage", "T-3"), ("evidence_request", "T-1"),
    }

    report = cm("report", "--xlsx")
    markdown = Path(report["report_path"]).read_text(encoding="utf-8")
    assert "Await receiving log" in markdown and "| T-2 | pending | Verify delivery | - | T-1 | T-1 |" in markdown
    assert any(g["gap_kind"] == "blocked_task" for g in run_json("review_report.py", "--case-dir", case, wanted=1)["errors"])
    assert run_json("review_report.py", "--case-dir", case, "--allow-open-tasks")["passed"]

    completed = cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "done", "--outcome", "Receipt received.")
    assert completed["request_ref"] == request["id"] and completed["outcome"] == "Receipt received."
    assert completed["newly_ready_task_ids"] == ["T-2"]
    assert [t["id"] for t in cm("resume", "--json")["ready_tasks"]] == ["T-2", "T-3"]
    stale = run_json("review_report.py", "--case-dir", case, "--allow-open-tasks", wanted=1)["errors"]
    assert {"taskboard_report_drift", "taskboard_xlsx_drift"} <= {entry["kind"] for entry in stale}
    cm("report")
    stale = run_json("review_report.py", "--case-dir", case, "--allow-open-tasks", wanted=1)["errors"]
    assert {entry["kind"] for entry in stale} == {"taskboard_xlsx_drift"}
    cm("report", "--xlsx")
    assert run_json("review_report.py", "--case-dir", case, "--allow-open-tasks")["passed"]
    completed_check = cm("upsert-task", "--id", "T-2", "--title", "Verify delivery", "--status", "done")
    assert completed_check["depends_on"] == ["T-1"]
    cm("upsert-task", "--id", "T-3", "--title", "Check vendor age", "--status", "done")
    cm("upsert-task", "--id", "T-4", "--title", "Review delivery finding", "--status", "done")
    assert cm("check-gaps", "--json")["ready_for_checkpoint"]

    revised = cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "done", "--outcome", "Receipt date corrected.")
    assert revised["requeued_task_ids"] == ["T-2", "T-4"]
    assert revised["newly_ready_task_ids"] == ["T-2"]
    assert cm("resume", "--json")["waiting_on_tasks"][0]["id"] == "T-4"
    cm("upsert-task", "--id", "T-2", "--title", "Verify delivery", "--status", "done")
    cm("upsert-task", "--id", "T-4", "--title", "Review delivery finding", "--status", "done")
    reopened = cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "blocked",
                  "--blocker", "A revised receiving log is needed.")
    assert reopened["requeued_task_ids"] == ["T-2", "T-4"]
    assert cm("resume", "--json")["waiting_on_tasks"][0]["status"] == "pending"
    cm("upsert-task", "--id", "T-1", "--title", "Obtain receipt", "--status", "done", "--outcome", "Revised log received.")
    assert [task["id"] for task in cm("resume", "--json")["ready_tasks"]] == ["T-2"]
    assert not cm("check-gaps", "--json")["ready_for_checkpoint"]
