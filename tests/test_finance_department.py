import json
import subprocess
import sys
from pathlib import Path

from test_finance_close import SCRIPTS, _case, _run, _scope, _write


def test_installed_role_catalog_and_scoped_source_inspection(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path / "workspace"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    case = _case(workspace, "2026-04")
    valid = _write(workspace / "f1.json", [{"Ordinary label": "No role inferred", "Value": "52"}])
    outside = _write(tmp_path / "private.json", [{"secret": "outside case scope"}])
    listing = _run("finance_department.py", "catalog")["roles"]
    assert {"cfo", "controller", "treasury", "payables", "receivables", "payroll", "tax", "planning", "controls", "finance-systems"} == listing.keys()
    assert all("playbooks" not in role for role in listing.values())
    role = _run("finance_department.py", "catalog", "--role", "finance-systems")["roles"]["finance-systems"]
    assert role["inputs"]["dashboard_review"]["required"] == ["reported_metrics", "metric_controls"]
    packets = _run("finance_department.py", "inspect", "--case-dir", case, "--input", valid, "--input", outside)
    assert packets["files"][0]["headers"] == ["Ordinary label", "Value"]
    assert packets["blocked"][0]["file"] == "private.json"
    assert "outside case scope" not in json.dumps(packets)


def test_dashboard_review_works_alone_and_as_part_of_the_department(tmp_path, monkeypatch) -> None:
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


def test_dashboard_never_compares_unconfirmed_metric_definitions(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    base = {**_scope("2026-04"), "metric_key": "operating_margin", "basis": "fully loaded", "unit": "percent",
            "data_through": "2026-04-30", "required_through": "2026-04-30", "value": "30"}
    shown = _write(tmp_path / "mis.json", [base])
    control = _write(tmp_path / "accounting-control.json", [{**base, "basis": "gross", "value": "16"}])
    result = _run("verify_checks.py", "dashboard-review", "--reported-metrics", shown, "--metric-controls", control,
                  "--scope-json", json.dumps(_scope("2026-04")))
    assert result["dashboard_metrics"] == [] and result["findings"] == []
    assert result["coverage_limitations"][0]["kind"] == "dashboard_metric_definition"


def test_copy_installed_department_runs_outside_the_source_checkout(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("FINDET_WORKSPACE", raising=False)
    target = tmp_path / "agent-skills"
    result = _run("install_skill.py", "--target", "codex", "--copy", "--codex-dir", target)
    assert result["status"] == "installed", result
    installed = target / "findet"
    script = installed / "scripts" / "finance_department.py"
    assert script.is_file() and SCRIPTS not in script.parents
    assert (installed / "playbooks" / "finance-department.md").is_file()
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
