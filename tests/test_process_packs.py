"""Process packs route evidence without granting access or changing approved schedules."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pytest_support import pytest

from test_finance_close import SCRIPTS, _case, _run, _scope, _write


def test_commercial_checks_and_history(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from finance_operations import _selected

    case = _case(tmp_path, "2026-04")
    scope = _scope("2026-04")
    line = {**scope, "po_id": "WO1", "item_code": "HOURS", "po_line_id": "A"}

    plan = _write(tmp_path / "plan.json", {"modules": {
        "delivery_billing": {"inputs": {
            "invoice_lines": _write(tmp_path / "bill.json", [{**line, "invoice_id": "I1", "qty": 8, "unit_price": 100, "line_total": 800}]),
            "goods_receipts": _write(tmp_path / "accepted.json", [{**line, "received_qty": 10}]),
            "po_lines": _write(tmp_path / "order.json", [{**line, "qty": 10, "unit_price": 100}])}},
        "marketplace": {"inputs": {
            "orders": _write(tmp_path / "orders.json", [{**scope, "payout_id": "A", "gmv": 1000, "returns": 100, "fee": 50}]),
            "settlements": _write(tmp_path / "net.json", [{**scope, "payout_id": "A", "net_settlement": 810}])}}}})
    scan = ("finance_department.py", "coverage", "--case-dir", case, "--plan", plan)
    first = _run(*scan, "--run-due")
    receipt = json.loads(Path(first["run"]["receipt"]).read_text(encoding="utf-8"))
    for name, value in [("delivery_billing", "200.00"), ("marketplace", "40.00")]:
        check = receipt["workstreams"][name]
        assert check["status"] == "checked", check
        result = json.loads(Path(check["receipt"]["path"]).read_text(encoding="utf-8"))
        assert [item["excess_amount"] for item in result["findings"]] == [value]
        assert name not in _selected(["commercial"], []) and name not in _selected([], [])
        assert _selected(["commercial"], [name]) == {name}
    assert receipt["roles"]["commercial"]["handover"]["open"]
    assert not _run(*scan)["run_modules"]


def test_bundled_and_private_flow_bindings(tmp_path: Path) -> None:
    listing = _run("propose_hypotheses.py", "--list-packs")["packs"]
    assert {"billing-services", "billing-metered", "payments-marketplace", "operations-manufacturing"} <= set(listing)
    assert _run("propose_hypotheses.py", "--list-packs", "--workflow", "billing")["packs"] == [x for x in listing if x.startswith("billing-")]
    flow = {"workflow": "billing", "id": "north", "process": "Support", "scope": "A",
            "records": {"signed": "approved.csv", "invoice_lines": "bills.csv", "po_lines": "orders.csv"},
            "packs": [{"id": "billing-services", "map": {"goods_receipts": "signed"}}]}
    path = _write(tmp_path / "business.json", {"flows": [
        flow, {**flow, "id": "south", "record_gaps": {"signed": "Only two weeks"}},
        {**flow, "id": "cloud", "packs": [{"id": "billing-metered"}]},
        {**flow, "id": "shop", "workflow": "payments", "packs": [{"id": "payments-marketplace"}]},
        {**flow, "id": "mill", "workflow": "operations", "packs": [{"id": "operations-manufacturing"}]},
    ]})
    result = _run("propose_hypotheses.py", "--business-model", path)
    assert "pack_errors" not in result, result.get("pack_errors")
    north, south, cloud, shop, mill = result["flows"]
    ready, manual = north["pack_reviews"][0]["tests"]
    assert ready["state"] == "review_mapping" and ready["references"]["goods_receipts"] == "approved.csv"
    assert manual["state"] == "missing_evidence" and manual["module"] is None
    assert south["pack_reviews"][0]["tests"][0]["missing"] == [{"role": "signed", "gap": "Only two weeks"}]
    for item in (north, south, cloud, shop, mill):
        assert item["pack_reviews"][0]["planning_only"]
        assert item["deeper_hypotheses"] or item["common_leakage"]


def test_external_pack_is_data_only_pinned_and_optional(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FINDET_WORKSPACE", raising=False)
    target = tmp_path / "skills"
    _run("install_skill.py", "--target", "codex", "--copy", "--codex-dir", target)
    installed = target / "findet"
    script = str(installed / "scripts" / "propose_hypotheses.py")
    workspace = tmp_path / "private"
    workspace.mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(workspace))
    doc = json.loads((installed / "references" / "pack-billing-services.json").read_text())
    doc["id"] = "billing-field-service"
    doc["tests"] = [doc["tests"][1]]
    local = workspace / "extension.json"
    _write(local, doc)
    approved = _run(script, "--inspect-pack", local)["selection"]
    flow: dict[str, Any] = {"workflow": "billing", "id": "repairs", "process": "Field work", "scope": "Shop",
            "records": {"expense_claims": "claim", "engagement_terms": "contract", "expense_recharges": "bill"}}
    path = workspace / "business.json"
    _write(path, {"flows": [flow]})
    initial = _run(script, "--business-model", path)["flows"][0]
    assert "billing-services" in initial["available_packs"] and "pack_reviews" not in initial
    flow["packs"] = [{"id": "billing-services"}, approved]
    _write(path, {"flows": [flow]})
    args = (script, "--business-model", path, "--pack-file", local)
    result = _run(*args)
    assert "pack_errors" not in result
    flow_plan = result["flows"][0]
    assert flow_plan["pack_reviews"][1]["tests"][0]["state"] == "manual_review"
    assert flow_plan["pack_reviews"][1]["origin"] == "untrusted_local"
    assert flow_plan["deeper_hypotheses"] == initial["deeper_hypotheses"]
    for invalid in ({**doc, "source": "https://example.org/data?token=private"}, {**doc, "version": 2}, {**doc, "shell": "run something"},
                    {**doc, "id": "billing-services"}, {**doc, "tests": [{**doc["tests"][0], "role": "unknown"}]}):
        _write(local, invalid)
        replay = _run(*args)
        assert replay["pack_errors"]
        assert [p["id"] for p in replay["flows"][0]["pack_reviews"]] == ["billing-services"]
    local.write_text("{}", encoding="utf-8")
    assert _run(*args)["pack_errors"]
    _write(tmp_path / "outside.json", doc)
    assert _run(script, "--business-model", path, "--pack-file", tmp_path / "outside.json")["pack_errors"]


def test_marketplace_and_service_ordinary_explanations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    scope = _scope("2026-04")
    line = {**scope, "po_id": "WO", "item_code": "HR", "po_line_id": "1"}
    plan = _write(tmp_path / "plan.json", {"modules": {
        "delivery_billing": {"inputs": {
            "invoice_lines": _write(tmp_path / "bill.json", [{**line, "invoice_id": "I1", "qty": 8, "unit_price": 100, "line_total": 800}]),
            "goods_receipts": _write(tmp_path / "accepted.json", [{**line, "received_qty": 8}]),
            "po_lines": _write(tmp_path / "order.json", [{**line, "qty": 10, "unit_price": 100}])}},
        "marketplace": {"inputs": {
            "orders": _write(tmp_path / "orders.json", [{**scope, "payout_id": "A", "gmv": 1000, "returns": -100, "fee": -50}]),
            "settlements": _write(tmp_path / "net.json", [{**scope, "payout_id": "A", "net_settlement": 850}])}}}})
    result = _run("finance_department.py", "run", "--case-dir", case, "--plan", plan,
                  "--module", "delivery_billing", "--module", "marketplace")
    delivery = result["workstreams"]["delivery_billing"]
    assert delivery["status"] == "checked" and delivery["findings"] == 0
    payout = result["workstreams"]["marketplace"]
    assert payout["status"] == "needs_review" and payout["findings"] == 0
    assert any("negative" in gap["detail"] for gap in payout["coverage"])


@pytest.mark.parametrize("explicit", [False, True])
def test_recurring_commercial_scope(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, explicit: bool) -> None:
    from test_finance_operations import _approve

    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    scope = _scope("2026-04")
    inbox = tmp_path / "inbox"
    folder = inbox / "2026-04"
    folder.mkdir(parents=True)
    _write(folder / "orders.json", [{**scope, "payout_id": "P", "gmv": 1000, "fee": 40}])
    _write(folder / "paid.json", [{**scope, "payout_id": "P", "net_settlement": 960}])
    _write(folder / "plan.json", {"modules": {"marketplace": {"inputs": {"orders": "orders.json", "settlements": "paid.json"}}}})
    flags = ["--module", "marketplace", "--review-every", "marketplace=7"] if explicit else []
    _, approval = _approve(case, inbox, "--role", "commercial", *flags)
    _run("finance_operations.py", "enroll", "--case-dir", case, "--approval-ref", approval)
    work, = _run("finance_operations.py", "tick")["work"]
    if explicit:
        assert work["status"] == "advanced", work
        receipt = json.loads(Path(work["receipt"]).read_text(encoding="utf-8"))
        assert list(receipt["workstreams"]) == ["marketplace"]
        assert receipt["review_days"] == {"marketplace": 7}
    else:
        assert "Unknown approved inbox workstream" in work["reason"]
        assert not (case / "working" / "finance-close").exists()


def test_downloaded_logistics_example_is_not_bundled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FINDET_WORKSPACE", raising=False)
    target = tmp_path / "skills"
    _run("install_skill.py", "--target", "codex", "--copy", "--codex-dir", target)
    installed = target / "findet"
    script = str(installed / "scripts" / "propose_hypotheses.py")
    example = SCRIPTS.parent / "docs" / "pack-operations-fastag.json"
    assert not list(installed.rglob(example.name))
    workspace = tmp_path / "private"
    workspace.mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(workspace))
    copied = workspace / example.name
    copied.write_bytes(example.read_bytes())
    selection = _run(script, "--inspect-pack", copied)["selection"]
    assert selection["id"] not in _run(script, "--list-packs")["packs"]
    model = _write(workspace / "model.json", {"flows": [{
        "id": "fleet", "workflow": "operations", "scope": "Fleet A", "process": "Trip reimbursement",
        "packs": [{**selection, "map": {"tag_statement": "toll_debits"}}],
        "records": {"toll_debits": "statement", "cash_receipts": "claims", "trip_log": "dispatch",
                    "vehicle_assignments": "fleet"}
    }]})
    args = (script, "--business-model", model)
    assert _run(*args)["pack_errors"]
    result = _run(*args, "--pack-file", copied)
    payment, route = result["flows"][0]["pack_reviews"][0]["tests"]
    assert payment["missing"][0]["role"] == "posted_reversals"
    assert route["state"] == "manual_review" and route["references"]["tag_statement"] == "statement"
    assert not (workspace / "investigation-log.jsonl").exists()
