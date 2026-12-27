from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import SCRIPTS, _case, _profitability_inputs, _run, _scope, _write


def test_analytics_distinguishes_cost_allocation_from_exit_savings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    inputs = _profitability_inputs(tmp_path, "2026-04")
    # Channel B loses more even before allocation. A still contributes 58 but absorbs 60 of HQ.
    for name, index, amount in (("profitability_entries", 5, "120.00"), ("profitability_controls", 2, "132.00")):
        path = Path(inputs[name])
        rows = json.loads(path.read_text(encoding="utf-8"))
        rows[index]["amount"] = amount
        _write(path, rows)
    plan = _write(tmp_path / "plan.json", {"modules": {"profitability": {"inputs": inputs}}})
    run = _run("finance_department.py", "run", "--case-dir", case, "--plan", plan,
               "--role", "analytics", "--role", "planning", "--module", "profitability")
    assert list(run["workstreams"]) == ["profitability"]
    result = run["roles"]["analytics"]["owner_review"]
    lead, = result["checked"]
    assert "Channel A contributes INR 58.00 before shared costs and reports INR -2.00" in lead["checked_summary"]
    assert "Channel B" in lead["checked_summary"]
    assert run["roles"]["planning"]["owner_review"]["checked"] == [lead]
    actions = {item["title"]: item["action"] for item in run["decision_followthrough"]["items"]}
    assert len(actions) == 2
    assert "actually stop" in actions["Review the operating loss for Channel A"]
    assert "actually stop" not in actions["Review the operating loss for Channel B"]


def test_installed_role_catalog_and_scoped_source_inspection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path / "workspace"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    case = _case(workspace, "2026-04")
    valid = _write(workspace / "f1.json", [{"Ordinary label": "No role inferred", "Value": "52"}])
    outside = _write(tmp_path / "private.json", [{"secret": "outside case scope"}])
    listing = _run("finance_department.py", "catalog")["roles"]
    assert {"cfo", "controller", "treasury", "payables", "receivables", "payroll", "tax", "ca-cs",
            "analytics", "commercial", "planning", "strategy", "controls", "finance-systems"} == listing.keys()
    short = _run("finance_department.py", "catalog", "--brief")["roles"]
    assert short == {key: {"goal": role["goal"]} for key, role in listing.items()}
    assert len(json.dumps(short)) < len(json.dumps(listing)) // 2
    pair = _run("finance_department.py", "catalog", "--brief", "--role", "treasury", "--role", "strategy")["roles"]
    assert set(pair) == {"treasury", "strategy"}
    assert all(pair[key]["tradeoff"] == listing[key]["tradeoff"] for key in pair)
    assert all("playbooks" not in role for role in listing.values())
    assert len({role["owner_question"] for role in listing.values()}) == len(listing)
    assert all(role["challenge"] for role in listing.values())
    assert all("review_guidance" not in role for role in listing.values())
    role = _run("finance_department.py", "catalog", "--role", "finance-systems")["roles"]["finance-systems"]
    assert role["inputs"]["dashboard_review"]["required"] == ["reported_metrics", "metric_controls"]
    packets = _run("finance_department.py", "inspect", "--case-dir", case, "--input", valid, "--input", outside)
    assert packets["files"][0]["headers"] == ["Ordinary label", "Value"]
    assert packets["blocked"][0]["file"] == "private.json"
    assert "outside case scope" not in json.dumps(packets)


def test_compact_cross_role_run_keeps_full_evidence_and_distinct_objectives(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    index = _run("finance_department.py", "run", "--case-dir", case, "--brief",
                 "--role", "strategy", "--role", "treasury", "--role", "cfo", "--module", "working_capital")
    full = json.loads(Path(index["receipt"]).read_text(encoding="utf-8"))
    assert index["preview_only"] and len(json.dumps(index)) < len(json.dumps(full)) // 2
    assert list(index["workstreams"]) == ["working_capital"]
    assert index["attention_by_workstream"]["working_capital"] == 1
    assert full["report"] is None and index["report_status"] == "unavailable"
    assert index["warning_count"] is None and index["review_passed"] is None
    reviews = [full["roles"][key]["owner_review"] for key in ("treasury", "strategy", "cfo")]
    assert len({review["goal"] for review in reviews}) == 3
    assert all(review["tradeoff"] and review["needs_attention"] for review in reviews)


def test_cfo_uses_authorized_partial_evidence_then_resumes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    scope = _scope("2026-04")
    pl = _write(tmp_path / "mapped.json", [{**scope, "revenue": "1100", "cogs": "800", "opex": "175"}])
    missing = tmp_path / "items.json"
    plan = _write(tmp_path / "plan.json", {"brief": {"ar_ap": str(missing), "pnl": pl}})
    args = ("--case-dir", case, "--plan", plan, "--role", "cfo", "--module", "cash")
    first = _run("finance_department.py", "run", *args)
    brief = first["cfo_brief"]
    assert brief["status"] == "needs_review", brief
    assert "items.json" in brief["next_input"]
    assert "125.00" in Path(brief["markdown"]).read_text(encoding="utf-8")
    assert "items.json" in Path(first["management_pack"]).read_text(encoding="utf-8")
    _write(missing, [{**scope, "ledger_side": "AR", "amount": "200", "days_overdue": "6"}])
    resumed = _run("finance_department.py", "run", *args)
    assert resumed["cfo_brief"]["snapshot_version"] != brief["snapshot_version"]
    assert "Collect overdue" in Path(resumed["management_pack"]).read_text(encoding="utf-8")
    assert "items.json" not in resumed["cfo_brief"]["next_input"]
    assert Path(brief["file"]).is_file()
    evidence = json.loads((case / "evidence-manifest.json").read_text(encoding="utf-8"))["evidence"]
    assert [(row["filename"], row["independence"]) for row in evidence] == [
        ("mapped.json", "unverified"), ("items.json", "unverified")]
    _write(missing, [{**scope, "ledger_side": "AR", "amount": "800", "days_overdue": "6"}])
    changed = _run("finance_department.py", "run", *args)
    assert changed["cfo_brief"]["status"] == "error"
    assert "changed" in changed["cfo_brief"]["reason"]
    assert json.loads((case / "evidence-manifest.json").read_text(encoding="utf-8"))["evidence"] == evidence


def test_dashboard_review_works_alone_and_as_part_of_the_department(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    common = {**_scope("2026-04"), "basis": "Posted receipts net of reversals", "unit": "INR"}
    shown = _write(tmp_path / "existing-dashboard.json", [
        {**common, "metric_key": "cash_collected", "data_through": "2026-04-20", "value": "90"},
        {**common, "metric_key": "receipts_for_project", "data_through": "2026-04-30", "value": "49"},
        {**common, "metric_key": "receipts_for_other_project", "data_through": "2026-04-30", "value": "80"},
    ])
    controls = _write(tmp_path / "independent-ledger.json", [
        {**common, "metric_key": key, "data_through": "2026-04-30", "required_through": "2026-04-30", "value": value}
        for key, value in [("cash_collected", "100"), ("receipts_for_project", "50"), ("receipts_for_other_project", "80")]
    ])
    plan = _write(tmp_path / "plan.json", {"modules": {
        "dashboard_review": {"inputs": {"reported_metrics": shown, "metric_controls": controls}},
        "profitability": {"not_applicable": "The supplied records cover one project in this check."},
    }})
    preview = _run("finance_department.py", "plan", "--case-dir", case, "--plan", plan,
                   "--role", "finance-systems", "--role", "payroll")
    assert preview["workstreams"]["dashboard_review"]["status"] == "inputs_present"
    assert preview["attention"] == [{"workstream": "payroll", "status": "waiting_for_evidence", "missing": ["payroll_register", "bank_payments"]}]
    assert not (case / "working" / "finance-close").exists()

    single = _run("finance_department.py", "run", "--case-dir", case, "--plan", plan, "--role", "finance-systems")
    assert set(single["workstreams"]) == {"dashboard_review"}
    assert single["cfo_brief"]["status"] == "not_requested"
    assert single["report"]["status"] == "reviewed", single["report"]
    assert "cash_collected" in Path(single["management_pack"]).read_text(encoding="utf-8")
    metrics = {row["metric_key"]: row["status"] for row in single["workstreams"]["dashboard_review"]["dashboard_metrics"]}
    assert metrics == {"cash_collected": "stale", "receipts_for_project": "differs", "receipts_for_other_project": "agrees"}
    proposals = {row["decision_id"] for row in single["decision_followthrough"]["items"]}
    assert len(proposals) == 2

    whole = _run("finance_department.py", "run", "--case-dir", case, "--plan", plan)
    assert set(whole["workstreams"]) > {"dashboard_review", "payroll", "profitability"}
    assert whole["workstreams"]["payroll"]["status"] == "waiting_for_evidence"
    assert whole["workstreams"]["profitability"]["status"] == "not_applicable"
    assert whole["workstreams"]["dashboard_review"]["status"] == "needs_review"
    assert {row["decision_id"] for row in whole["decision_followthrough"]["items"]} == proposals
    assert Path(whole["receipt"]).is_file()
    assert Path(whole["management_pack"]).is_file()
    assert whole["pending_workstreams"] == []
    assert whole["report"]["status"] == "reviewed"


def test_dashboard_never_compares_unconfirmed_metric_definitions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    base = {**_scope("2026-04"), "metric_key": "operating_margin", "basis": "fully loaded", "unit": "percent",
            "data_through": "2026-04-30", "required_through": "2026-04-30", "value": "30"}
    shown = _write(tmp_path / "mis.json", [base])
    control = _write(tmp_path / "accounting-control.json", [{**base, "basis": "gross", "value": "16"}])
    result = _run("verify_checks.py", "dashboard-review", "--reported-metrics", shown, "--metric-controls", control,
                  "--scope-json", json.dumps(_scope("2026-04")))
    assert result["dashboard_metrics"] == [] and result["findings"] == []
    assert result["coverage_limitations"][0]["kind"] == "dashboard_metric_definition"


def test_copy_installed_department_runs_outside_the_source_checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FINDET_WORKSPACE", raising=False)
    target = tmp_path / "agent-skills"
    result = _run("install_skill.py", "--target", "codex", "--copy", "--codex-dir", target)
    assert result["status"] == "installed", result
    installed = target / "findet"
    script = installed / "scripts" / "finance_department.py"
    assert script.is_file() and SCRIPTS not in script.parents
    assert (installed / "playbooks" / "finance-department.md").is_file()
    assert (installed / "playbooks" / "tasks-and-workflows.md").is_file()
    listing = _run(str(script), "catalog")["roles"]
    roles = _run(str(script), "catalog", *[s for key in listing for s in ("--role", key)])["roles"]
    assert roles.keys() == listing.keys()
    assert not (installed / "eval").exists()
    assert (installed / "references" / "department-analysis.md").exists()
    assert all(any(s.startswith("department_analysis.py ") for s in role["native_tools"]) for role in roles.values())
    assert "references/capabilities.md#department-index" in (installed / "SKILL.md").read_text(encoding="utf-8")
    index = (installed / "references/capabilities.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| .*?\(department-reviews\.md#([\w-]+)\).*?\| ([^|]+)\| ([^|]+)\|$", index, re.M)
    assert sorted(name for name, _, _ in rows) == sorted(roles)
    for name, tools, handoff in rows:
        commands = re.findall(r"`([\w-]+\.py[^`]*)`", tools)
        assert commands and handoff.strip(), name
        assert set(commands) <= set(roles[name]["native_tools"]), name
    for key, role in roles.items():
        guide, heading = role["procedure"].split("#")
        assert heading == key and f"## {heading}" in (installed / guide).read_text(encoding="utf-8").splitlines()
        for command in role["native_tools"]:
            assert (installed / "scripts" / command.split()[0]).is_file(), command
    assert "department_analysis.py loan" in roles["treasury"]["native_tools"]
    assert "department_analysis.py variance" in roles["planning"]["native_tools"]
    assert "department_analysis.py timeline" in roles["receivables"]["native_tools"]
    decision = tmp_path / "pilot.json"
    decision.write_text(json.dumps({"scope": {"entity": "Test", "period": "2026-07", "unit": "INR", "basis": "quote"},
                                    "price": 50, "variable_cost": 30, "fixed_cost": 111, "capacity": 5,
                                    "demand": 12, "basis": "assumption"}))
    pilot = _run(str(script.with_name("department_analysis.py")), "pilot", "--plan", decision)
    assert pilot["break_even_units"] == 6 and not pilot["covers_fixed_cost"] and not pilot["execution_authorized"]
    for name in ("competitor-research.md", "operator-practices.md"):
        assert (installed / "references" / name).is_file()
    bank = json.loads((installed / "references/role-questions.json").read_text(encoding="utf-8"))
    for name, role in roles.items():
        assert role["review_guidance"]["proactive_check"] == bank[name]["proactive_check"]
    for field in ("workpaper", "hold_if", "peer_check", "proactive_check"):
        assert len({r["review_guidance"][field] for r in roles.values()}) == len(roles)
    baseline = tmp_path / "plan.json"
    baseline.write_text(json.dumps({"opening_cash": "100", "currency": "INR", "monthly_operating_expenses": "20",
                                   "start_month": "2026-12", "prior_receipts": [0, 0, 0],
                                   "sales_plan": [{"name": "Jobs", "basis": "Owner estimate", "units": [2, 3, 4],
                                                   "price": "100", "unit_cost": "40", "lag_months": 1}]}))
    stress = tmp_path / "stress.json"
    stress.write_text('[{"name":"Slow","extra_collection_months":1}]')
    report = _run(str(script.with_name("scenario_plan.py")), "--baseline", baseline, "--scenarios", stress)
    assert report["baseline"][-1]["cash_end"] == "180.00"
    assert report["scenarios"][0]["months"][-1]["cash_end"] == "-120.00"
    for key, detail in roles.items():
        assert detail["owner_question"] == listing[key]["owner_question"]
        assert all(detail["review_guidance"][k] for k in (
            "investigate", "challenge", "follow_up", "owner_choice", "team_work", "prepare", "verify_outcome"))
        assert all((installed / path).is_file() for path in detail["playbooks"])
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    completed = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(script), "plan", "--case-dir", str(case), "--role", "payroll"],
        cwd=tmp_path, capture_output=True, encoding="utf-8", check=True,
    )
    plan = json.loads(completed.stdout)
    assert plan["attention"] == [{"workstream": "payroll", "status": "waiting_for_evidence", "missing": ["payroll_register", "bank_payments"]}]
    memory = subprocess.run([sys.executable, "-B", "-X", "utf8", str(script.with_name("workspace_memory.py")), "recent"],
                            cwd=tmp_path, capture_output=True, encoding="utf-8", check=True)
    assert json.loads(memory.stdout)["cases"][0]["case_dir"] == str(case)
    operations = subprocess.run([sys.executable, "-B", "-X", "utf8", str(script.with_name("finance_operations.py")), "next"],
                                cwd=tmp_path, capture_output=True, encoding="utf-8", check=True)
    assert json.loads(operations.stdout)["workspace_memory"]["active_case"]["case_dir"] == str(case)
    agenda = _run(str(script.with_name("finance_tasks.py")), "agenda", "--case-dir", case)
    assert not agenda["reminders_enabled"] and not agenda["handoffs"]
    _write(installed / "references" / "role-questions.json", {})
    failed = _run(str(script), "catalog", expected=2)
    assert "Incomplete finance guidance" in failed["error"]


def test_installed_specialists_return_receipts_for_their_existing_checks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "skills"
    _run("install_skill.py", "--target", "codex", "--copy", "--codex-dir", target)
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")

    def source(name: str, *rows: dict[str, Any]) -> str:
        return _write(tmp_path / f"{name}.json", [{**_scope("2026-04"), **row} for row in rows])

    vendors = source("vendors", {"vendor_id": "V1", "vendor_name": "Example Logistics", "bank_account": "B5"})
    payments = source("payments", {"payment_id": "P1", "vendor_id": "V1", "amount": "100", "date": "2026-04-06"})
    fee = source("fees", {"record_id": "F1", "account_id": "A", "fee_code": "TRANSFER", "tariff_ref": "T",
                          "amount": "150", "allowed_amount": "100", "date": "2026-04-08"})
    asset = source("assets", {"asset_id": "1", "asset_state": "standby", "snapshot_date": "2026-04-30"})
    bids = source("bids", *[{"buyer_id": "B", "tender_id": "T1", "lot_id": "01", "bidder_id": bidder,
                             "bid_status": "qualified"} for bidder in ("C", "D")])
    reviews = source("reviews", {"incident_type": "lease", "incident_id": "L1", "scenario": "lease_authority",
                                 "claimed_value": "approved", "decision_date": "2026-04-20"})
    inputs = {"duplicate_payments": {"input": payments}, "vendor_controls": {"vendors": vendors},
              "procurement": {"bids": bids}, "expense_channels": {"bank_charges": fee},
              "asset_continuity": {"asset_register": asset}, "forensics": {"payments": payments},
              "operational_controls": {"reviews": reviews}}
    plan = _write(tmp_path / "specialists.json", {"modules": {key: {"inputs": files} for key, files in inputs.items()}})
    script = target / "findet" / "scripts" / "finance_department.py"
    flags = [arg for name in inputs for arg in ("--module", name)]
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(script), "run", "--case-dir", str(case),
                             "--plan", plan, "--role", "controls", "--role", "payables", *flags],
                            cwd=tmp_path, capture_output=True, encoding="utf-8", check=True)
    run = json.loads(result.stdout)
    for name in inputs:
        module = run["workstreams"][name]
        assert module["status"] in {"checked", "needs_review"}, (name, module)
        assert module["answer"] and Path(module["receipt"]["path"]).is_file()
    assert run["workstreams"]["expense_channels"]["findings"] == 1
    assert run["report"]["status"] == "reviewed", run["report"]["review"].get("errors")
    assert "50.00" in Path(run["management_pack"]).read_text(encoding="utf-8")


def test_objective_returns_evidence_options_without_composing_correspondence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from finance_department import Objective, objective_review

    question = Objective("Can we buy?", ("cash", "payroll"), "Check the bank", "Confirm pay dates")
    rows = [{"workstream": "cash", "any_of": ["bank_statement", "bank_export"]},
            {"workstream": "payroll", "missing": ["payroll_register"]}]
    result = {"attention": rows, "status": "preview",
              "workstreams": {k: {"status": "blocked"} for k in question.checks}}
    review = objective_review({"purchase": question}, result)["purchase"]
    assert review["evidence_gaps"] == rows
    assert review["next_input"] == "bank statement"
    assert "internal_draft" not in review
