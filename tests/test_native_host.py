"""One local host, separate approved timers, input changes and provider actions."""
from __future__ import annotations

from pathlib import Path

import json
import os
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timezone
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import _case, _run, _write
from test_finance_operations import _approve, _dashboard
from test_finance_tasks import _approve as _approve_task
from test_finance_tasks import _draft, _task, _tasks


def _fire(argv: list[str], success: bool = True) -> str:
    proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8",
                          env={k: v for k, v in os.environ.items() if k != "FINDET_WORKSPACE"})
    assert (proc.returncode == 0) == success, proc.stderr or proc.stdout
    return (proc.stdout if success else proc.stderr).strip()


def _prepare(root: Path, case: Path, *flags: str) -> dict[str, Any]:
    inbox = root / "inbox"
    inbox.mkdir(exist_ok=True)
    _, ref = _approve(case, inbox, "--role", "finance-systems", *flags)
    workflow = _run("finance_operations.py", "enroll", "--case-dir", case, "--approval-ref", ref)["workflow_id"]
    return _run("finance_operations.py", "schedule-spec", "--workflow-id", workflow)


def _health(workflow: str) -> dict[str, Any]:
    current, = _run("finance_operations.py", "next", "--workflow-id", workflow)["workflows"]
    response = current["host"]
    assert isinstance(response, dict)
    return response


def test_new_export_then_scheduled_wake_and_pause(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    spec = _prepare(tmp_path, case, "--on-change")
    workflow = spec["workflow_id"]
    assert _health(workflow)["state"] == "awaiting_first_check"
    assert _fire(spec["signal_argv"]) == ""
    first = _health(workflow)
    assert first["state"] == "timer_seen" and first["last_timer_unix"]
    _dashboard(tmp_path / "inbox" / "2026-04", "2026-04")
    notice = _fire(spec["change_argv"])
    assert "FinDet" in notice and "IN-MAKER" not in notice and str(tmp_path) not in notice
    assert _fire(spec["change_argv"]) == ""
    after = _health(workflow)
    assert after["last_change_unix"] and after["last_timer_unix"] == first["last_timer_unix"]
    assert len(list((case / "working/finance-close").glob("*/department.json"))) == 1
    db = tmp_path / ".findet-operations/operations.sqlite3"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE host_checks SET last_timer=1")
    assert _health(workflow)["state"] == "timer_overdue"
    _run("finance_operations.py", "pause", "--workflow-id", workflow)
    assert _health(workflow)["state"] == "paused"
    assert _fire(spec["change_argv"]) == ""
    assert _fire(spec["signal_argv"]) == ""


def test_old_trigger_and_unapproved_event_cannot_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    first = _prepare(tmp_path, case)
    assert "change_argv" not in first
    _dashboard(tmp_path / "inbox" / "2026-04", "2026-04")
    assert _fire([*first["signal_argv"], "--on-change"], success=False)
    second = _prepare(tmp_path, case, "--on-change")
    assert first["workflow_id"] == second["workflow_id"]
    assert _fire(first["signal_argv"], success=False)
    assert not (case / "working/finance-close").exists()
    assert _fire(second["change_argv"])
    assert _health(second["workflow_id"])["state"] == "awaiting_first_check"


def test_approval_order_uses_the_case_journal_within_one_second(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    _, first = _approve(case, inbox, "--role", "finance-systems")
    _, second = _approve(case, inbox, "--role", "finance-systems", "--on-change")
    path = case / "user-inputs.jsonl"
    entries = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    for entry in entries:
        if entry["id"] in {first, second}:
            entry["timestamp"] = "2026-04-01T00:00:00Z"
    path.write_text("".join(json.dumps(row) + "\n" for row in entries), encoding="utf8")
    enroll = ("finance_operations.py", "enroll", "--case-dir", case, "--approval-ref")
    workflow = _run(*enroll, first)["workflow_id"]
    assert _run(*enroll, second)["workflow_id"] == workflow
    assert _run(*enroll, second)["status"] == "enabled"
    assert _run(*enroll, first, expected=2)["error"]
    _run("finance_operations.py", "pause", "--workflow-id", workflow)
    assert _run(*enroll, second, expected=2)["error"]


def test_provider_reference_cannot_settle_another_action(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    _task(case, "send")
    proposal = _draft(case)
    ref = _approve_task(case, proposal)
    claim = _tasks(case, "claim", "--approval-ref", ref)
    record = {"operation": "email", "provider_id": "msg-103", "account": "finance@example.org",
              "destination": "unknown@example.org", "payload_sha256": proposal["payload_sha256"]}
    def resolve(expected: int) -> dict[str, Any]:
        path = _write(case / "working" / "receipt.json", record)
        return _tasks(case, "resolve", "--approval-ref", ref, "--outcome", "confirmed",
                      "--receipt-file", path, expected=expected)
    assert "error" in resolve(2)
    record["destination"] = claim["payload"]["to"]
    record["payload_sha256"] = "wrong"
    assert "error" in resolve(2)
    assert _tasks(case, "agenda")["handoffs"][ref]["status"] == "unconfirmed"
    record["payload_sha256"] = claim["payload_sha256"]
    assert resolve(0)["receipt_basis"] == "matched_host_record"
    assert _tasks(case, "agenda")["items"][0]["status"] == "pending"
    _task(case, "second")
    ref = _approve_task(case, _draft(case, "second"))
    _tasks(case, "claim", "--approval-ref", ref)
    assert "error" in resolve(2)
    assert "client@example.org" not in json.dumps(_tasks(case, "agenda"))


def test_reminder_host_silence_and_reapproval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    _task(case, "private-salary", "--due-at", "2020-01-01T10:00+05:30")
    policy = _tasks(case, "prepare", "--kind", "reminders")
    first = _tasks(case, "claim", "--approval-ref", _approve_task(case, policy))
    assert _tasks(case, "schedule-spec") == first
    assert _fire(first["signal_argv"]) == "A FinDet task is due."
    assert _fire(first["signal_argv"]) == ""
    assert _tasks(case, "agenda")["last_timer"]
    _tasks(case, "pause")
    assert _fire(first["signal_argv"]) == ""
    second = _tasks(case, "claim", "--approval-ref", _approve_task(case, policy))
    _task(case, "private-salary", "--due-at", "2020-01-02T10:00+05:30")
    assert "private-salary" not in _fire(first["signal_argv"], success=False)
    assert _fire(second["signal_argv"]) == "A FinDet task is due."


def test_upgraded_schedule_rejects_pre_pause_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    spec = _prepare(tmp_path, case)
    db = tmp_path / ".findet-operations/operations.sqlite3"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("DROP TABLE host_checks")
        conn.execute("PRAGMA user_version = 1")
    assert _health(spec["workflow_id"])["state"] == "awaiting_first_check"
    snapshot = db.read_bytes()
    _run("finance_operations.py", "pause", "--workflow-id", spec["workflow_id"])
    db.write_bytes(snapshot)
    _dashboard(tmp_path / "inbox" / "2026-04", "2026-04")
    message = _fire(spec["signal_argv"], success=False)
    assert "FinDet" in message and str(tmp_path) not in message
    assert not (case / "working/finance-close").exists()


def test_calendar_requires_matched_destination_and_account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    _task(case, "meet")
    body = {"calendar": "private", "account": "owner@example.org", "title": "Review collections",
            "start": "2026-12-16T10:00+05:30", "end": "2026-12-16T11:00+05:30"}
    proposal = _tasks(case, "prepare", "--kind", "calendar", "--task-id", "meet",
                      "--payload-file", _write(case / "working/event.json", body))
    ref = _approve_task(case, proposal)
    claim = _tasks(case, "claim", "--approval-ref", ref)
    receipt = {"operation": "calendar", "provider_id": "event-12", "account": "different@example.org",
               "destination": "private", "payload_sha256": claim["payload_sha256"]}
    flags = ("resolve", "--approval-ref", ref, "--outcome", "confirmed", "--receipt-file")
    path = case / "working/receipt.json"
    assert "error" in _tasks(case, *flags, _write(path, receipt), expected=2)
    receipt["account"] = body["account"]
    assert _tasks(case, *flags, _write(path, receipt))["receipt_basis"] == "matched_host_record"


def test_connected_source_change_preserves_snapshot_and_revocation_stops_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    period = inbox / "2026-04"
    _dashboard(period, "2026-04")
    plan = json.loads((period / "plan.json").read_text(encoding="utf-8"))
    plan["retrieval_receipts"] = {"ledger.json": "ledger-retrieval.json"}
    _write(period / "plan.json", plan)

    _, ops_ref = _approve(case, inbox, "--role", "finance-systems", "--on-change")
    enrolled = _run("finance_operations.py", "enroll", "--case-dir", case, "--approval-ref", ops_ref)
    workflow = enrolled["workflow_id"]
    spec = _run("finance_operations.py", "schedule-spec", "--workflow-id", workflow)
    access_approval = _run(
        "case_manager.py", "record-input", "--case-dir", case, "--kind", "approval", "--source", "user",
        "--text", "Read the April posted cash export from Drive.",
    )
    locator = {"mode": "host_connector", "system": "Google Drive", "workspace": "Finance Shared Drive",
               "source_locator": "finance/posted-cash/april", "scope": "IN-MAKER April 2026 posted cash",
               "approval_ref": access_approval["id"], "coverage": "complete"}
    _write(period / "ledger-retrieval.json", {
        **locator, "retrieved_at": datetime.now(timezone.utc).isoformat(), "source_revision": "rev-1",
    })
    first_notice = _fire(spec["change_argv"])
    assert "FinDet" in first_notice

    sources = _run("state_store.py", "sources", "--store-dir", tmp_path / "state", "--company-id", "IN-MAKER")["sources"]
    connected = [s for s in sources if s["retrieval"].get("source_locator") == "finance/posted-cash/april"]
    assert len(connected) == 1
    assert connected[0]["access_state"] == "authorized"
    assert connected[0]["schema_fingerprint"]
    snap_v1 = Path(connected[0]["file_path"])
    assert snap_v1.is_file()
    v1_bytes = snap_v1.read_bytes()

    # Change connected source between reviews: old snapshot survives cleanly alongside new revision.
    _write(period / "ledger.json", [{
        "entity_id": "IN-MAKER", "currency": "INR", "jurisdiction": "IN", "period": "2026-04",
        "basis": "Posted receipts", "unit": "INR", "metric_key": "cash_collected",
        "data_through": "2026-04-28", "required_through": "2026-04-28", "value": "105",
    }])
    _write(period / "ledger-retrieval.json", {
        **locator, "retrieved_at": datetime.now(timezone.utc).isoformat(), "source_revision": "rev-2",
    })
    assert _fire(spec["change_argv"])
    manifest_after_v2 = json.loads((case / "evidence-manifest.json").read_text(encoding="utf-8"))["evidence"]
    revs_v2 = [ev["retrieval"]["source_revision"] for ev in manifest_after_v2 if ev.get("retrieval")]
    assert revs_v2 == ["rev-1", "rev-2"]
    assert snap_v1.read_bytes() == v1_bytes

    # Revoke access and trigger another upstream change: refresh stops and preserves snapshots.
    revoked = _run(
        "state_store.py", "source-access", "--store-dir", tmp_path / "state", "--company-id", "IN-MAKER",
        "--access-state", "revoked", "--system", "Google Drive", "--workspace", "Finance Shared Drive",
        "--source-locator", "finance/posted-cash/april", "--reason", "User revoked Drive folder access.",
    )
    assert revoked["access_state"] == "revoked"
    _write(period / "ledger.json", [{
        "entity_id": "IN-MAKER", "currency": "INR", "jurisdiction": "IN", "period": "2026-04",
        "basis": "Posted receipts", "unit": "INR", "metric_key": "cash_collected",
        "data_through": "2026-04-28", "required_through": "2026-04-28", "value": "999",
    }])
    _write(period / "ledger-retrieval.json", {
        **locator, "retrieved_at": datetime.now(timezone.utc).isoformat(), "source_revision": "rev-3",
    })
    assert _fire(spec["change_argv"])
    manifest_after_revoke = json.loads((case / "evidence-manifest.json").read_text(encoding="utf-8"))["evidence"]
    assert [ev["retrieval"]["source_revision"] for ev in manifest_after_revoke if ev.get("retrieval")] == ["rev-1", "rev-2"]
    assert snap_v1.read_bytes() == v1_bytes
    latest_ops = _run("finance_operations.py", "next", "--workflow-id", workflow)["workflows"][0]["last_work"]
    assert any("revoked" in gap["reason"].lower() for gap in latest_ops.get("intake_gaps", []))
    inbox_items = _run("state_store.py", "inbox", "--store-dir", tmp_path / "state", "--company-id", "IN-MAKER")["items"]
    assert any("revoked" in item["why_it_matters"].lower() for item in inbox_items)

    # Re-authorize access: pending refresh resumes cleanly.
    _run(
        "state_store.py", "source-access", "--store-dir", tmp_path / "state", "--company-id", "IN-MAKER",
        "--access-state", "authorized", "--system", "Google Drive", "--workspace", "Finance Shared Drive",
        "--source-locator", "finance/posted-cash/april",
    )
    resumed = _run("finance_operations.py", "tick", "--check-now")["work"][0]
    assert not resumed.get("intake_gaps")
    manifest_after_reauth = json.loads((case / "evidence-manifest.json").read_text(encoding="utf-8"))["evidence"]
    assert [ev["retrieval"]["source_revision"] for ev in manifest_after_reauth if ev.get("retrieval")] == [
        "rev-1", "rev-2", "rev-3",
    ]
