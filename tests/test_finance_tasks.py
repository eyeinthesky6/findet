"""Exercise the installed interfaces with a local clock and simulated provider receipts."""

from __future__ import annotations
import json
import subprocess
import sys
import venv
from pathlib import Path
from typing import Any

from pytest_support import pytest

from test_finance_close import SCRIPTS, _case, _run, _write


@pytest.fixture
def case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    return _case(tmp_path, "2026-05")


def _tasks(case: Path, command: str, *args: str | Path, expected: int = 0) -> dict[str, Any]:
    return _run("finance_tasks.py", command, "--case-dir", case, *args, expected=expected)


def _task(case: Path, name: str, *flags: str | Path, status: str = "pending", expected: int = 0) -> dict[str, Any]:
    return _run("case_manager.py", "upsert-task", "--case-dir", case, "--id", name, "--title", name,
                "--status", status, *flags, expected=expected)


def _approve(case: Path, proposal: dict[str, Any], source: str = "user") -> str:
    value = _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "approval",
                "--source", source, "--text", json.dumps(proposal))["id"]
    assert isinstance(value, str)
    return value


def _draft(case: Path, task: str = "send") -> dict[str, Any]:
    return _tasks(case, "prepare", "--kind", "email", "--task-id", task, "--payload-file",
                  _write(case / "working" / "email.json", {"account": "finance@example.org", "to": "client@example.org",
                                                           "subject": "Acceptance", "body": "Please confirm receipt."}))


@pytest.mark.parametrize("operation", ["file-return", "amend-return", "submit-tax", "accept-ims"])
def test_owner_approval_cannot_activate_tax_filing(case: Path, operation: str) -> None:
    _task(case, "review")
    ref = _approve(case, {"task_id": "review", "operation": operation})
    assert "Unknown action" in _tasks(case, "claim", "--approval-ref", ref, expected=2)["error"]


def test_wrong_case_board_cannot_accept_new_tasks(case: Path) -> None:
    _task(case, "original")
    board = case / "tasks.json"
    other = json.loads(board.read_text(encoding="utf-8"))
    other["case_id"] = "someone-else"
    board.write_text(json.dumps(other), encoding="utf-8")
    assert "matching task list" in _task(case, "new", expected=2)["error"]
    assert json.loads(board.read_text(encoding="utf-8")) == other


def test_separate_adviser_requests_survive_restart_and_refresh_independently(case: Path) -> None:
    for name, adviser, evidence, request in (
        ("books", "CA", "Credit recorded as borrowing", "Please confirm classification and supporting terms."),
        ("authority", "CS", "Draft resolution only", "Please confirm whether authority exists and share the executed record."),
    ):
        _task(case, name, "--owner", adviser)
        path = case.parent / f"{name}.txt"
        path.write_text(evidence, encoding="utf-8")
        source = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", path, "--period", "2026-05",
                      "--source-owner", "Office", "--independence", "unverified", "--task-id", name)
        payload = {"observation": evidence, "recommendation": "Verify before committing.",
                   "alternative": "Request an extension.", "audience": adviser, "draft": request,
                   "follow_up": "Compare the dated reply with the final record.", "evidence_ids": [source["evidence_id"]]}
        brief = _tasks(case, "brief", "--role", "ca-cs", "--task-id", name, "--payload-file",
                       _write(case / "working" / f"{name}.json", payload))
        content = Path(brief["file"]).read_text(encoding="utf-8")
        assert request in content and "No certification or sign-off" in content
        assert source["evidence_id"] in content
    final = case.parent / "reply.txt"
    final.write_text("Signed record supplied for review", encoding="utf-8")
    _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", final, "--period", "2026-05",
         "--source-owner", "CS", "--independence", "unverified", "--task-id", "authority")
    agenda = _tasks(case, "agenda")
    assert not agenda["handoffs"]
    items = {item["id"]: item["proposal"] for item in agenda["items"]}
    assert items["authority"]["status"] == "refresh_brief"
    assert items["books"]["file"] and items["books"]["role"] == "ca-cs"


def test_private_brief_uses_live_evidence_and_preserves_revisions(case: Path) -> None:
    _task(case, "recover", "--owner", "Payables")
    source = case.parent / "supplier.txt"
    source.write_text("Supplier confirms unapplied credit.", encoding="utf-8")
    _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source, "--period", "2026-05",
         "--source-owner", "Supplier", "--independence", "unverified")
    data: dict[str, Any] = {"observation": "Supplier confirms a credit.", "recommendation": "Request a refund before account closure.",
            "alternative": "Apply credit only if a new order is agreed.", "audience": "Supplier accounts",
            "subject": "Confirm the refund date", "draft": "Please confirm the refund date and reference.", "follow_up": "Match the bank credit to the ledger.",
            "evidence_ids": ["EV-001"]}
    path = case / "working" / "draft.json"
    _write(path, data)
    args = ("brief", "--role", "payables", "--task-id", "recover", "--payload-file", path)
    first = _tasks(case, *args)
    assert first == _tasks(case, *args)
    assert _tasks(case, "agenda")["items"][0]["proposal"]["file"] == first["file"]
    recent = _run("workspace_memory.py", "recent", "--artifact", "receipt")
    assert recent["runs"][0]["action"] == "prepare_brief"
    doc = Path(first["file"]).read_text(encoding="utf-8")
    assert first["file"].endswith(".txt") and "## " not in doc and not doc.startswith("#")
    assert "Subject: Confirm the refund date" in doc
    assert "## Sources" in Path(first["markdown"]).read_text(encoding="utf-8")
    _write(path, {**data, "subject": "Hello\nBcc: another address"})
    assert "single-line" in _tasks(case, *args, expected=2)["error"]
    assert all(value in doc for value in (data["draft"], data["follow_up"], "EV-001", "Payables", "supplier.txt"))
    _write(path, {**data, "draft": "Please send the credit ledger."})
    second = _tasks(case, *args)
    assert second["file"] != first["file"]
    Path(second["file"]).write_text("An unreviewed change", encoding="utf-8")
    assert _tasks(case, "agenda")["items"][0]["proposal"]["status"] == "missing_or_changed"
    assert "changed" in _tasks(case, *args, expected=2)["error"]
    assert Path(first["file"]).read_text(encoding="utf-8") == doc
    assert not _tasks(case, "agenda")["handoffs"]
    _write(path, {**data, "evidence_ids": ["EV-999"]})
    assert "registered" in _tasks(case, *args, expected=2)["error"]
    _write(path, data)
    source.write_text("Changed disposition.", encoding="utf-8")
    assert "changed" in _tasks(case, *args, expected=2)["error"]


def test_isolated_setup_prepares_one_selected_tool_only_after_approval(case: Path) -> None:
    env = case.parent / "clean-python"
    venv.EnvBuilder(with_pip=False).create(env)
    python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    _task(case, "profile")
    draft = case / "working" / "tool.json"

    def run(*args: str | Path, expected: int = 0) -> dict[str, Any]:
        call = subprocess.run([str(python), "-I", "-B", str(SCRIPTS / "finance_tasks.py"), *args,
                               "--case-dir", str(case)], capture_output=True, encoding="utf-8")
        assert call.returncode == expected, call.stderr or call.stdout
        response = json.loads(call.stdout or call.stderr)
        assert isinstance(response, dict)
        return response

    flags = ("prepare", "--task-id", "profile", "--kind", "local-tool", "--payload-file", str(draft))
    _write(draft, {"tool": "unlisted"})
    assert run(*flags, expected=2)["error"]
    _write(draft, {"tool": "duckdb"})
    proposal = run(*flags)
    ref = _approve(case, proposal)
    _write(draft, {"tool": "rapidfuzz"})
    assert "changed" in run("claim", "--approval-ref", ref, expected=2)["error"]
    _write(draft, {"tool": "duckdb"})
    result = run("claim", "--approval-ref", ref)
    assert result["setup"] == proposal["setup"] and result["status"] == "claimed"
    create, install, check = result["setup"]["steps"]
    assert create[3] == "venv" and install[-1].startswith("duckdb>=") and "--only-binary=:all:" in install
    assert check[0] == install[0] and check[-1] == "check"
    assert not Path(result["setup"]["environment"]).exists()
    assert "used" in run("claim", "--approval-ref", ref, expected=2)["error"]


def test_compute_requires_budget_expiry_and_separate_upload_authority(case: Path) -> None:
    _task(case, "analysis")
    path = case / "working" / "machine.json"
    draft = {"account": "demo", "provider": "example", "machine": "small", "region": "test-region", "image": "base",
             "purpose": "Test a synthetic ledger", "currency": "INR", "cost_ceiling": "100.00",
             "stop_at": "2099-12-16T10:00+05:30", "cleanup": "delete_instance_and_temporary_storage",
             "data_scope": "synthetic_only"}
    args = ("prepare", "--kind", "compute", "--task-id", "analysis", "--payload-file", path)
    for key, value in (("cost_ceiling", "NaN"), ("cost_ceiling", "0"), ("stop_at", "2001-01-01T00:00Z"),
                       ("cleanup", "keep forever"), ("data_scope", "all company records"), ("password", "forbidden")):
        _write(path, {**draft, key: value})
        assert _tasks(case, *args, expected=2)["error"]
    _write(path, draft)
    ref = _approve(case, _tasks(case, *args))
    _write(path, {**draft, "region": "other"})
    assert "changed" in _tasks(case, "claim", "--approval-ref", ref, expected=2)["error"]
    _write(path, draft)
    assert _tasks(case, "claim", "--approval-ref", ref)["payload"] == draft
    assert "used" in _tasks(case, "claim", "--approval-ref", ref, expected=2)["error"]


def test_continue_past_waiting_items_and_follow_the_earliest_dependency(case: Path) -> None:
    for i in range(4):
        _task(case, f"blocked-{i}", "--blocker", "Waiting for the original", "--due-at",
              "2026-04-01T09:00Z", status="blocked")
    _task(case, "independent", "--due-at", "2026-05-07T12:00Z")
    _task(case, "verify")
    _task(case, "match", "--depends-on", "verify")
    _task(case, "prepare", "--depends-on", "match", "--due-at", "2026-05-01T09:00+05:30")
    def resume() -> dict[str, Any]:
        response = _run("finance_operations.py", "next")["workspace_memory"]["task_overview"]["continuation"]
        assert isinstance(response, dict)
        return response
    plan = resume()
    assert [r["id"] for r in plan["next"]] == ["verify", "independent"]
    assert plan["next"][0]["needed_by"] == "2026-05-01T09:00:00+05:30"
    assert _tasks(case, "agenda")["continuation"] == plan
    assert _task(case, "verify", status="done")["continuation"]["next"][0]["id"] == "match"
    assert _task(case, "match", status="done")["continuation"]["next"][0]["id"] == "prepare"
    assert _task(case, "prepare", "--blocker", "Missing proof", status="blocked")["continuation"]["next"][0]["id"] == "independent"
    _task(case, "independent", status="done")
    assert resume()["status"] == "waiting"
    proof = case.parent / "proof.txt"
    proof.write_text("Credit applied")
    flags = ("case_manager.py", "add-evidence", "--case-dir", case, "--file", proof, "--task-id", "prepare",
             "--period", "2026-05", "--source-owner", "Accounts", "--independence", "unverified")
    assert _run(*flags)["continuation"]["next"][0]["step"] == "review_new_evidence"
    assert resume()["next"][0]["step"] == "review_new_evidence"
    assert not next(row for row in _tasks(case, "agenda")["items"] if row["id"] == "prepare")["ready"]
    _task(case, "prepare", "--blocker", "Still waiting for a bank credit", status="blocked")
    _run(*flags)
    assert resume()["status"] == "waiting"


def test_reviewed_outcome_records_only_checked_task_evidence(case: Path) -> None:
    _task(case, "match")
    _task(case, "separate")
    _task(case, "note", "--depends-on", "match")
    first, second = case.parent / "advice.txt", case.parent / "register.txt"
    for source in (first, second):
        source.write_text("Paid under reference ABC on 1 May.")
        _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source, "--task-id", "match",
             "--period", "2026-05", "--source-owner", "Accounts", "--independence", "unverified")
    flags: tuple[str, ...] = ("--reviewed-evidence", "EV-001")
    outcome = ("--outcome", "The reference and date agree in the advice and register.")
    assert "outcome" in _task(case, "match", *flags, expected=2)["error"]
    assert "registered" in _task(case, "separate", *flags, *outcome, expected=2)["error"]
    _task(case, "match", "--linked-id", "EV-001", status="in_progress")
    def uninspected() -> set[str]:
        return {g["id"] for g in _run("case_manager.py", "check-gaps", "--case-dir", case, "--json")["gaps"]
                if g["kind"] == "uninspected_evidence"}
    assert uninspected() == {"EV-001", "EV-002"}
    second.write_text("Reversed")
    flags += ("--reviewed-evidence", "EV-002")
    assert "changed" in _task(case, "match", *flags, *outcome, status="done", expected=2)["error"]
    assert uninspected() == {"EV-001", "EV-002"}
    second.write_text("Paid under reference ABC on 1 May.")
    result = _task(case, "match", *flags, *outcome, status="done")
    assert result["newly_ready_task_ids"] == ["note"]
    assert not uninspected()


def test_due_across_restart_dependencies_pause_and_resume(case: Path) -> None:
    assert "offset" in _task(case, "bad", "--due-at", "2026-04-30T12:00", expected=2)["error"]
    _task(case, "verify")
    _task(case, "ask", "--owner", "Collections", "--due-at", "2020-01-01T12:00+05:30", "--depends-on", "verify")
    _task(case, "later", "--due-at", "2099-01-01T12:00-08:00")
    agenda = _tasks(case, "agenda")
    future = next(row for row in agenda["items"] if row["id"] == "later")
    assert not future["ready"] and future["can_prepare"] and future["reminder"] == "not_due"
    assert agenda["notifications"]["status"] == "disabled"
    resume = _run("case_manager.py", "resume", "--case-dir", case, "--json")
    assert [row["id"] for row in resume["upcoming_tasks"]] == ["later"]
    assert all(row["id"] != "later" for row in resume["ready_tasks"])
    assert _tasks(case, "tick") == {"status": "paused", "alerts": []}
    policy = _tasks(case, "prepare", "--kind", "reminders")
    ref = _approve(case, policy)
    schedule = _tasks(case, "claim", "--approval-ref", ref)
    assert schedule["interval_seconds"] == 60 and schedule["argv"][-1] == str(case)
    policy_view = _tasks(case, "agenda")
    assert policy_view["notifications"]["host"] == "unconfirmed"
    assert policy_view["items"][0]["reminder"] == "due_on_next_tick"
    assert _tasks(case, "tick")["alerts"] == ["A due FinDet task is waiting for input."]
    assert not _tasks(case, "tick")["alerts"]
    top = _tasks(case, "agenda")["items"][0]
    assert top["due"] and not top["ready"] and top["waiting_for"] == ["verify"]
    assert top["reminder"] == "local_alert_raised"
    assert "prerequisites" in _tasks(case, "prepare", "--kind", "email", "--task-id", "ask", expected=2)["error"]
    assert "ask" in _task(case, "verify", status="done")["newly_ready_task_ids"]
    assert _tasks(case, "tick")["alerts"] == ["A FinDet task is due."]
    _task(case, "ask", status="in_progress")
    assert not _tasks(case, "tick")["alerts"]
    assert _tasks(case, "agenda")["items"][0]["owner"] == "Collections"
    current = _run("finance_operations.py", "next")["workspace_memory"]["task_overview"]
    assert current["active"][0]["id"] == "ask" and current["active"][0]["due_at"].endswith("+05:30")
    _task(case, "ask", "--clear-due")
    assert not any(row["due"] for row in _tasks(case, "agenda")["items"])
    _task(case, "ask", "--due-at", "2020-02-01T12:00Z")
    _tasks(case, "pause")
    assert _tasks(case, "watch")["status"] == "paused"
    assert _tasks(case, "claim", "--approval-ref", ref, expected=2)["error"]
    _tasks(case, "claim", "--approval-ref", _approve(case, policy))
    assert len(_tasks(case, "tick")["alerts"]) == 1
    _task(case, "ask", status="done")
    assert not _tasks(case, "tick")["alerts"]


def test_email_single_use_survives_unknown_result(case: Path) -> None:
    _task(case, "send")
    proposal = _draft(case)
    ref = _approve(case, proposal)
    assert "client@example.org" not in json.dumps(proposal)
    assert "approval" in _tasks(case, "claim", "--approval-ref", _approve(case, proposal, "document"), expected=2)["error"]
    assert _tasks(case, "claim", "--approval-ref", ref)["payload"]["to"] == "client@example.org"
    assert "used" in _tasks(case, "claim", "--approval-ref", ref, expected=2)["error"]
    assert "already" in _tasks(case, "claim", "--approval-ref", _approve(case, proposal), expected=2)["error"]
    assert _tasks(case, "agenda")["handoffs"][ref]["status"] == "unconfirmed"
    assert not _tasks(case, "agenda")["items"][0]["ready"]
    assert not _run("case_manager.py", "resume", "--case-dir", case, "--json")["ready_tasks"]
    memory = _run("finance_operations.py", "next")["workspace_memory"]
    assert memory["task_overview"]["unconfirmed_handoffs"] == [ref]
    assert memory["task_overview"]["continuation"]["next"][0]["step"] == "check_provider_without_retry"
    assert "client@example.org" not in json.dumps(memory)
    assert "provider" in _task(case, "send", status="done", expected=2)["error"]
    assert _tasks(case, "resolve", "--approval-ref", ref, "--outcome", "confirmed",
                  "--receipt", "simulated-provider-id")["status"] == "confirmed"
    assert _tasks(case, "agenda")["items"][0]["status"] == "pending"
    assert _tasks(case, "agenda")["continuation"]["next"][0]["step"] == "verify_outcome_without_retry"
    _task(case, "send", status="done")
    assert not _tasks(case, "agenda")["items"]
    _task(case, "send")
    assert _tasks(case, "resolve", "--approval-ref", ref, "--outcome", "not_executed",
                  "--receipt", "oops", expected=2)["error"]
    assert "already" in _tasks(case, "claim", "--approval-ref", _approve(case, _draft(case)), expected=2)["error"]


def test_calendar_requires_exact_task_and_date_and_supports_confirmed_failure(case: Path) -> None:
    _task(case, "review")
    body = {"calendar": "private", "account": "owner@example.org", "title": "Review collections",
            "start": "2026-12-16T10:00+05:30", "end": "2026-12-16T03:00Z"}
    path = case / "working" / "event.json"
    args = ("prepare", "--kind", "calendar", "--task-id", "review", "--payload-file", path)
    _write(path, body)
    assert "finish after" in _tasks(case, *args, expected=2)["error"]
    body["end"] = "2026-12-16T10:30+05:30"
    _write(path, body)
    stale = _approve(case, _tasks(case, *args))
    _task(case, "review", "--owner", "Founder")
    assert "changed" in _tasks(case, "claim", "--approval-ref", stale, expected=2)["error"]
    proposal = _tasks(case, *args)
    ref = _approve(case, proposal)
    assert _tasks(case, "claim", "--approval-ref", ref)["payload"] == body
    old = _approve(case, proposal)
    _tasks(case, "resolve", "--approval-ref", ref, "--outcome", "not_executed", "--receipt", "connector rejected request")
    assert "fresh approval" in _tasks(case, "claim", "--approval-ref", old, expected=2)["error"]
    assert _tasks(case, "claim", "--approval-ref", _approve(case, proposal))["status"] == "claimed"


def test_action_rejects_injected_recipients_foreign_scope_and_outside_files(case: Path) -> None:
    _task(case, "send")
    proposal = _draft(case)
    path = case / "working" / "email.json"
    original = json.loads(path.read_text(encoding="utf-8"))
    for field, value in (("subject", "Review\nCc: other@example.org"), ("to", "a@example.org,b@example.org"),
                         ("bcc", "extra@example.org"), ("to", "different@example.org")):
        _write(path, {**original, field: value})
        assert _tasks(case, "claim", "--approval-ref", _approve(case, proposal), expected=2)["error"]
    other = _case(case.parent, "2026-06")
    _task(other, "send")
    assert _tasks(other, "claim", "--approval-ref", _approve(other, proposal), expected=2)["error"]
    assert _tasks(other, "prepare", "--kind", "email", "--task-id", "send", "--payload-file",
                  case / "working" / "email.json", expected=2)["error"]
    assert not _tasks(case, "agenda")["handoffs"]
