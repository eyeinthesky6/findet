from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import _case, _run, _scope, _write


def _approve(case: Path, inbox: Path, *flags: str) -> tuple[dict[str, Any], str]:
    policy = _run("finance_operations.py", "prepare", "--case-dir", case, "--inbox", inbox,
                  "--interval-minutes", "15", *flags)
    recorded = _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "approval",
                    "--source", "user", "--text", json.dumps(policy))
    return policy, recorded["id"]


def _dashboard(folder: Path, period: str) -> None:
    folder.mkdir()
    common = {**_scope(period), "basis": "Posted receipts", "unit": "INR", "metric_key": "cash_collected"}
    _write(folder / "dashboard.json", [{**common, "data_through": f"{period}-20", "value": "90"}])
    _write(folder / "ledger.json", [
        {**common, "data_through": f"{period}-28", "required_through": f"{period}-28", "value": "100"},
    ])
    _write(folder / "plan.json", {"modules": {"dashboard_review": {
        "inputs": {"reported_metrics": "dashboard.json", "metric_controls": "ledger.json"},
    }}})


def test_approved_tick_creates_next_period_and_resumes_without_case_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    anchor = _case(tmp_path, "2026-04")
    inbox = tmp_path / "company-inbox"
    inbox.mkdir()
    _dashboard(inbox / "2026-04", "2026-04")
    _dashboard(inbox / "2026-05", "2026-05")
    assert _run("finance_operations.py", "tick")["work"] == []
    _, approval = _approve(anchor, inbox, "--role", "finance-systems")
    enrollment = _run("finance_operations.py", "enroll", "--case-dir", anchor, "--approval-ref", approval)

    spec = _run("finance_operations.py", "schedule-spec", "--workflow-id", enrollment["workflow_id"])
    config = {key: value for key, value in os.environ.items() if key != "FINDET_WORKSPACE"}
    scheduled = subprocess.run(spec["argv"], cwd=spec["working_directory"], env=config, check=True,
                               capture_output=True, encoding="utf-8")
    first = json.loads(scheduled.stdout)
    assert [(row["period"], row["status"]) for row in first["work"]] == [("2026-04", "advanced"), ("2026-05", "advanced")], first
    april, may = first["work"]
    assert april["case_dir"] == str(anchor)
    assert may["case_dir"] != str(anchor)
    assert may["report_status"] == "reviewed"
    assert Path(may["management_pack"]).is_file()
    assert may["open_followups"] >= 1
    assert _run("finance_operations.py", "tick", "--check-now")["work"] == []

    # Recover an interrupted scheduler receipt write without creating a second department run.
    db = tmp_path / ".findet-operations" / "operations.sqlite3"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("DELETE FROM runs WHERE period=?", ("2026-05",))
    recovered, = _run("finance_operations.py", "tick", "--check-now")["work"]
    assert recovered["receipt"] == may["receipt"]
    assert list((Path(may["case_dir"]) / "working" / "finance-close").glob("*/department.json")) == [Path(may["receipt"])]

    followup_id = may["decisions_due"][0]["decision_id"]
    approval_record = _run("case_manager.py", "record-input", "--case-dir", may["case_dir"], "--kind", "approval", "--source", "user",
                           "--text", json.dumps({"decision_id": followup_id, "status": "accepted", "note": "Review the posting source."}))
    updated, = _run("finance_operations.py", "tick", "--check-now")["work"]
    assert updated["status"] == "approvals_checked"
    assert updated["approval_updates"][0]["approval_ref"] == approval_record["id"]
    assert updated["receipt"] == may["receipt"]
    assert any(item["decision_id"] == followup_id and item["status"] == "accepted" for item in updated["decisions_due"])
    assert _run("finance_operations.py", "tick", "--check-now")["work"] == []

    resumed = _run("finance_operations.py", "next", "--company-id", "IN-MAKER")
    assert resumed["workspace_memory"]["active_case"]["case_dir"] == may["case_dir"]
    assert resumed["workflows"][0]["last_work"]["management_pack"] == may["management_pack"]
    assert list(resumed["workflows"][0]["last_work"]["owner_questions"]) == ["finance-systems"]
    _run("finance_operations.py", "pause", "--workflow-id", enrollment["workflow_id"])
    _dashboard(inbox / "2026-06", "2026-06")
    assert _run("finance_operations.py", "tick", "--check-now")["work"] == []
    replay = _run("finance_operations.py", "enroll", "--case-dir", anchor, "--approval-ref", approval, expected=2)
    assert "new user approval" in replay["error"]
    assert _run("finance_operations.py", "schedule-spec", "--workflow-id", enrollment["workflow_id"], expected=2)["error"]
    db.rename(db.with_name("simulated-lost-operations.sqlite3"))
    lost_state = _run("finance_operations.py", "enroll", "--case-dir", anchor, "--approval-ref", approval, expected=2)
    assert "new user approval" in lost_state["error"]


def test_partial_inbox_advances_independent_role_then_reuses_same_tasks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    anchor = _case(tmp_path, "2026-04")
    inbox = tmp_path / "company-inbox"
    inbox.mkdir()
    period = inbox / "2026-04"
    _dashboard(period, "2026-04")
    plan_path = period / "plan.json"
    plan = json.loads(plan_path.read_text())
    plan["modules"]["duplicate_payments"] = {"inputs": {"input": "payments.json"}}
    _write(plan_path, plan)
    _, approval = _approve(anchor, inbox, "--module", "dashboard_review", "--module", "duplicate_payments")
    enrolled = _run("finance_operations.py", "enroll", "--case-dir", anchor, "--approval-ref", approval)
    advance = ("finance_operations.py", "next", "--advance", "--workflow-id", enrolled["workflow_id"])
    assert "workflow-id" in _run("finance_operations.py", "next", "--advance", expected=2)["error"]
    assert _run(*advance, "--company-id", "unrelated", expected=2)["error"]
    resumed = _run(*advance)
    first, = resumed["progress"]["work"]
    assert resumed["workflows"][0]["last_work"]["receipt"] == first["receipt"]
    assert _run(*advance)["progress"]["work"] == []
    assert first["report_status"] == "reviewed"
    assert any(item["workstream"] == "duplicate_payments" and item["status"] == "waiting_for_evidence"
               for item in first["next_work"])
    first_tasks = json.loads((anchor / "tasks.json").read_text())["tasks"]
    assert any(task["id"] == "finance-close-duplicate_payments" and task["status"] == "blocked" for task in first_tasks)
    _write(period / "payments.json", [{**_scope("2026-04"), "date": "2026-04-16", "amount": "100.00", "voucher": "PAY-1"}])
    second, = _run("finance_operations.py", "tick", "--check-now")["work"]
    assert second["receipt"] != first["receipt"]
    after = json.loads((anchor / "tasks.json").read_text())["tasks"]
    assert {item["id"] for item in first_tasks} == {item["id"] for item in after}
    manifest = json.loads((anchor / "evidence-manifest.json").read_text())
    assert len(manifest["evidence"]) == 3
    _run("finance_operations.py", "pause", "--workflow-id", enrolled["workflow_id"])
    assert _run(*advance)["progress"]["work"] == []


def test_schedule_rejects_escaped_sources_and_work_outside_the_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    anchor = _case(tmp_path, "2026-04")
    inbox = tmp_path / "company-inbox"
    inbox.mkdir()
    period = inbox / "2026-04"
    _dashboard(period, "2026-04")
    plan = {"modules": {"dashboard_review": {"inputs": {"reported_metrics": "../../other-company.json",
                                                        "metric_controls": "ledger.json"}}}}
    _write(period / "plan.json", plan)
    _, approval = _approve(anchor, inbox, "--role", "finance-systems")
    _run("finance_operations.py", "enroll", "--case-dir", anchor, "--approval-ref", approval)
    first, = _run("finance_operations.py", "tick")["work"]
    assert first["status"] == "retry_pending"
    assert "relative file path" in first["reason"]
    _write(period / "plan.json", {"modules": {"payroll": {"inputs": {"payroll_register": "ledger.json"}}}})
    second, = _run("finance_operations.py", "tick", "--check-now")["work"]
    assert "Unknown approved inbox workstream" in second["reason"]
    assert not (anchor / "working" / "finance-close").exists()


def test_scheduled_budget_keeps_series_and_prepares_linked_outlook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    period = "2026-04"
    anchor = _case(tmp_path, period)
    inbox = tmp_path / "company-inbox"
    folder = inbox / period
    folder.mkdir(parents=True)
    scope = _scope(period)
    _write(folder / "approved.json", [{**scope, "category": "Freight", "amount": "100000"}])
    _write(folder / "actual.json", [{**scope, "category": "Freight", "amount": "135000"}])
    _write(folder / "pnl.json", [{**scope, "revenue": "500000", "cogs": "100000", "opex": "135000"}])
    _write(folder / "assumptions.json", {"base": {"name": "Planned demand", "revenue_delta_pct": "10"}})
    _write(folder / "plan.json", {"modules": {"budget": {"budget_series": "distribution",
                                                        "inputs": {"budget": "approved.json", "actual": "actual.json"}}},
                                  "brief": {"pnl": "pnl.json"}, "draft_outlook": {"assumptions": "assumptions.json"}})
    _, approval = _approve(anchor, inbox, "--role", "planning")
    enrollment = _run("finance_operations.py", "enroll", "--case-dir", anchor, "--approval-ref", approval)
    result, = _run("finance_operations.py", "tick", "--workflow-id", enrollment["workflow_id"])["work"]
    assert result["report_status"] == "reviewed", result
    assert result["draft_outlook"]["status"] == "draft"
    assert Path(result["draft_outlook"]["markdown"]).is_file()
    receipt = json.loads(Path(result["receipt"]).read_text(encoding="utf-8"))
    assert receipt["draft_outlook"]["budget"]["projected"]["revenue"] == "550000.00"
    decision, = receipt["decision_followthrough"]["items"]
    assert decision["key"] == "budget/distribution/freight"


def test_recurring_intake_preserves_retrievals_and_holds_unapproved_or_partial_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    anchor = _case(tmp_path, "2026-04")
    inbox = tmp_path / "company-inbox"
    inbox.mkdir()
    period = inbox / "2026-04"
    _dashboard(period, "2026-04")
    plan_file = period / "plan.json"
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    plan["modules"]["duplicate_payments"] = {"inputs": {"input": "payments.json"}}
    plan["retrieval_receipts"] = {"ledger.json": "ledger-retrieval.json"}
    _write(plan_file, plan)
    _write(period / "payments.json", [{**_scope("2026-04"), "date": "2026-04-16", "amount": "100.00", "voucher": "PAY-1"}])
    _, local_approval = _approve(anchor, inbox, "--module", "dashboard_review", "--module", "duplicate_payments")
    _run("finance_operations.py", "enroll", "--case-dir", anchor, "--approval-ref", local_approval)
    retrieval_file = period / "ledger-retrieval.json"
    receipt = {"mode": "host_connector", "system": "Test ledger system", "workspace": "Approved company",
               "source_locator": "finance/posted-cash/april", "scope": "IN-MAKER posted receipts for 2026-04",
               "retrieved_at": datetime.now(timezone.utc).isoformat(), "coverage": "complete", "approval_ref": local_approval}
    _write(retrieval_file, receipt)
    rejected, = _run("finance_operations.py", "tick")["work"]
    assert "different operation" in rejected["intake_gaps"][0]["reason"]
    assert rejected["report_status"] == "reviewed"
    assert json.loads(Path(rejected["receipt"]).read_text(encoding="utf-8"))["workstreams"]["dashboard_review"]["status"] == "waiting_for_evidence"

    approval = _run("case_manager.py", "record-input", "--case-dir", anchor, "--kind", "approval", "--source", "user",
                    "--text", "Read the April posted cash export in the company ledger.")
    receipt.update(approval_ref=approval["id"], retrieved_at=approval["timestamp"], coverage="partial",
                   coverage_detail="The final two posting days were not in this export.", source_revision="revision-1")
    _write(retrieval_file, receipt)
    partial, = _run("finance_operations.py", "tick", "--check-now")["work"]
    assert "coverage is partial" in partial["intake_gaps"][0]["reason"]
    assert partial["report_status"] == "reviewed"
    assert json.loads(Path(partial["receipt"]).read_text(encoding="utf-8"))["workstreams"]["dashboard_review"]["status"] == "waiting_for_evidence"
    receipt.update(coverage="complete", source_revision="revision-2")
    receipt.pop("coverage_detail")
    _write(retrieval_file, receipt)
    complete, = _run("finance_operations.py", "tick", "--check-now")["work"]
    assert not complete.get("intake_gaps")
    assert complete["report_status"] == "reviewed"
    assert json.loads(Path(complete["receipt"]).read_text(encoding="utf-8"))["workstreams"]["dashboard_review"]["status"] != "waiting_for_evidence"
    records = json.loads((anchor / "evidence-manifest.json").read_text(encoding="utf-8"))["evidence"]
    retrieved = [row for row in records if row.get("retrieval")]
    assert [row["retrieval"]["source_revision"] for row in retrieved] == ["revision-1", "revision-2"]
    assert retrieved[0]["sha256"] == retrieved[1]["sha256"]
    assert retrieved[0]["resolved_path"] != retrieved[1]["resolved_path"]
    assert "Retrieval coverage partial" in retrieved[0]["coverage_gaps"]
    assert retrieved[1]["source_owner"] == receipt["system"]
    assert _run("finance_operations.py", "tick", "--check-now")["work"] == []


def test_schema_drift_holds_refresh_until_column_mapping_confirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    anchor = _case(tmp_path, "2026-04")
    inbox = tmp_path / "company-inbox"
    inbox.mkdir()
    p1 = inbox / "2026-04"
    _dashboard(p1, "2026-04")
    plan1 = json.loads((p1 / "plan.json").read_text(encoding="utf-8"))
    plan1["modules"]["duplicate_payments"] = {"inputs": {"input": "bank_dup.csv"}}
    _write(p1 / "plan.json", plan1)
    (p1 / "bank_dup.csv").write_text(
        "invoice_id,invoice_no,vendor_id,date,amount,currency\n"
        "INV-1,B-1,V-1,2026-04-02,100.00,INR\n",
        encoding="utf-8",
    )

    _, approval = _approve(anchor, inbox, "--module", "dashboard_review", "--module", "duplicate_payments")
    _run("finance_operations.py", "enroll", "--case-dir", anchor, "--approval-ref", approval)
    m1_work, = _run("finance_operations.py", "tick")["work"]
    assert not m1_work.get("intake_gaps")

    # Month 2 drops renamed headers on bank_dup.csv -> schema drift holds intake & flags SQLite source.
    p2 = inbox / "2026-05"
    _dashboard(p2, "2026-05")
    plan2 = json.loads((p2 / "plan.json").read_text(encoding="utf-8"))
    plan2["modules"]["duplicate_payments"] = {"inputs": {"input": "bank_dup.csv"}}
    _write(p2 / "plan.json", plan2)
    (p2 / "bank_dup.csv").write_text(
        "doc_ref,bill_no,party_code,posted_on,net_inr,currency\n"
        "INV-2,B-2,V-1,2026-05-03,200.00,INR\n",
        encoding="utf-8",
    )
    m2_drift, = _run("finance_operations.py", "tick", "--check-now")["work"]
    assert any("schema changed" in gap["reason"].lower() for gap in m2_drift.get("intake_gaps", []))
    may_case = Path(m2_drift["case_dir"])
    may_manifest = json.loads((may_case / "evidence-manifest.json").read_text(encoding="utf-8"))["evidence"]
    assert not any(ev["filename"] == "bank_dup.csv" for ev in may_manifest)
    sources = _run("state_store.py", "sources", "--store-dir", tmp_path / "state", "--company-id", "IN-MAKER")["sources"]
    assert any(s["freshness_status"] == "mapping_drift" for s in sources)

    # Confirm updated column mapping for the new headers -> next check-now resolves drift cleanly.
    _run(
        "state_store.py", "save-mapping", "--store-dir", tmp_path / "state", "--company-id", "IN-MAKER",
        "--kind", "column_map", "--scope-key", "bank_dup_v2",
        "--mapping-json", json.dumps({
            "invoice_id": "doc_ref", "invoice_no": "bill_no", "vendor_id": "party_code",
            "date": "posted_on", "amount": "net_inr", "currency": "currency",
        }),
    )
    m2_clean, = _run("finance_operations.py", "tick", "--check-now")["work"]
    assert not m2_clean.get("intake_gaps")
    may_manifest_after = json.loads((may_case / "evidence-manifest.json").read_text(encoding="utf-8"))["evidence"]
    assert any(ev["filename"] == "bank_dup.csv" for ev in may_manifest_after)
