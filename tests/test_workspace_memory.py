from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

from test_finance_close import SCRIPTS, _case, _run, _scope, _write

sys.path.insert(0, str(SCRIPTS))

from case_manager import append_journal_entry
from state_store import FinDetStateStore


def test_locked_private_index_is_replayed_from_one_journal_without_touching_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import finance_operations
    import workspace_memory
    from test_transaction_review import _data, _review

    path = _data(tmp_path, monkeypatch)
    case = Path(_run(*_review(path))["case_dir"])
    index = tmp_path / workspace_memory.INDEX
    before = hashlib.sha256(index.read_bytes()).hexdigest()
    monkeypatch.setattr(finance_operations, "index_directory_readable", lambda root: False)
    assert finance_operations.main(["next", "--brief"]) == 0
    response = json.loads(capsys.readouterr().out)
    assert response["index_status"] == "temporary_from_journal"
    view = response["handoff"]
    assert view["questions"][0]["question"] == "How are deliveries?"
    assert view["last_decision_outcome"] is None
    assert view["items"][0]["draft"]["status"] == "unsent"
    assert workspace_memory._temporary_db(tmp_path) is None
    assert hashlib.sha256(index.read_bytes()).hexdigest() == before
    path.write_text(path.read_text().replace("45,4", "40,4"))
    assert finance_operations.main(["next", "--brief"]) == 0
    stale = json.loads(capsys.readouterr().out)["handoff"]
    assert stale["evidence_alerts"] and all("facts" not in t for t in stale["questions"])
    other = tmp_path / "other"
    other.mkdir()
    meta = json.loads((case / "evidence-manifest.json").read_text(encoding="utf-8"))
    (other / "evidence-manifest.json").write_text(json.dumps({"case_id": "other"}))
    monkeypatch.setattr(finance_operations, "default_cases", lambda root: [case, other])
    exact = ["next", "--brief", "--case-id", meta["case_id"]]
    assert finance_operations.main(exact) == 0
    selected = json.loads(capsys.readouterr().out)
    assert selected["index_status"] == "temporary_from_journal"
    assert selected["handoff"]["evidence_alerts"]
    assert finance_operations.main(exact + ["--company-id", "wrong"]) != 0
    capsys.readouterr()
    (other / "evidence-manifest.json").write_text(json.dumps(meta))
    assert finance_operations.main(exact) != 0
    capsys.readouterr()
    assert finance_operations.main(["next", "--brief"]) != 0
    assert "How are deliveries?" not in capsys.readouterr().out
    assert hashlib.sha256(index.read_bytes()).hexdigest() == before


def test_new_host_finds_the_department_pack_and_company_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "company-files"
    workspace.mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(workspace))
    case = _case(workspace, "2026-04")
    common = {**_scope("2026-04"), "basis": "Posted receipts", "unit": "INR", "metric_key": "cash_collected"}
    shown = _write(workspace / "dashboard.json", [{**common, "data_through": "2026-04-20", "value": "90"}])
    controls = _write(workspace / "ledger.json", [
        {**common, "data_through": "2026-04-30", "required_through": "2026-04-30", "value": "100"},
    ])
    plan = _write(workspace / "approved-plan.json", {"modules": {"dashboard_review": {
        "inputs": {"reported_metrics": shown, "metric_controls": controls},
    }}})
    department = _run("finance_department.py", "run", "--case-dir", case, "--plan", plan, "--role", "finance-systems")
    store = FinDetStateStore(workspace / "state")
    for period, amount in (("2026-04", "50.00"), ("2026-03", "11.00")):
        store.record_financial_fact(company_id="IN-MAKER", fact_id=period, entity="IN-MAKER", period=period,
                                    metric_key="receivables", value_decimal=amount, unit_currency="INR",
                                    definition="Verified case total", trust_status="verified", source_locator="E-1", jurisdiction="IN")
    _run("case_manager.py", "upsert-task", "--case-dir", case, "--id", "T-REQUEST", "--title", "Confirm the invoice balance",
         "--status", "blocked", "--blocker", "Waiting for the April subledger")

    other_host = tmp_path / "new-agent-cwd"
    other_host.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith(("CODEX_", "CLAUDE_"))}
    result = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / "workspace_memory.py"), "recent", "--limit", "10"],
        cwd=other_host, env=env, check=True, capture_output=True, encoding="utf-8",
    )
    snapshot = json.loads(result.stdout)
    assert snapshot["cases"][0]["company_id"] == "IN-MAKER"
    assert snapshot["cases"][0]["taskboard"] == str(case / "tasks.json")
    assert snapshot["runs"][0]["tool"] == "finance_department.py"
    assert "need attention" in snapshot["runs"][0]["summary"]
    assert {"kind": "management_pack", "path": department["management_pack"], "status": "located"} in snapshot["runs"][0]["artifacts"]
    assert any(row["action"] == "review_report" and row["status"] == "passed" for row in snapshot["runs"]), snapshot["runs"]
    assert any(row["action"] == "verify_dashboard-review" for row in snapshot["runs"])
    memory = _run("workspace_memory.py", "recent", "--company-id", "IN-MAKER", "--case-id", "close-2026-04")
    assert memory["company_context"]["company"]["name"] == "Test maker"
    assert [(f["value_decimal"], f["trust_status"]) for f in memory["saved_facts"]] == [("50.00", "verified")]
    assert any(task["id"] == "T-REQUEST" and task["blocker"] == "Waiting for the April subledger"
               for task in memory["task_overview"]["active"])
    reports = _run("workspace_memory.py", "recent", "--artifact", "report")
    assert len(reports["runs"]) == 2
    assert _run("workspace_memory.py", "recent", "--company-id", "another-business")["runs"] == []
    assert plan not in json.dumps(snapshot)


def test_restores_legacy_runs_and_marks_changed_and_missing_artifacts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FINDET_WORKSPACE", raising=False)
    case = _case(tmp_path, "2026-04")
    report = _run("case_manager.py", "report", "--case-dir", case)
    journal = case / "investigation-log.jsonl"
    entries = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
    for entry in entries:
        entry.pop("memory_run_id", None)
    journal.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    assert _run("workspace_memory.py", "recent")["status"] == "empty"
    assert _run("case_manager.py", "resume", "--case-dir", case, "--json")["workspace_memory"] == "indexed"
    assert _run("workspace_memory.py", "reindex", "--case-dir", case)["status"] == "indexed"
    run, = _run("workspace_memory.py", "recent")["runs"]
    assert run["artifacts"] == [{"kind": "report", "path": report["report_path"], "status": "located"}]
    path = Path(report["report_path"])
    path.write_text("manually updated report", encoding="utf-8")
    assert _run("workspace_memory.py", "recent")["runs"][0]["artifacts"][0]["status"] == "changed"
    path.unlink()
    assert _run("workspace_memory.py", "recent")["runs"][0]["artifacts"][0]["status"] == "missing"


def test_journal_survives_an_unavailable_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    obstruction = tmp_path / ".findet-memory"
    obstruction.write_text("index directory unavailable", encoding="utf-8")
    case = _case(tmp_path, "2026-04")
    outside_case = _write(tmp_path / "user-input.json", {"input": "keep in original location"})
    append_journal_entry(case, {"action": "analysis", "tool": "notes", "summary": "Review customer concentration.",
                                "outputs": {"out_file": outside_case}})
    assert "Review customer concentration." in (case / "investigation-log.jsonl").read_text(encoding="utf-8")
    obstruction.unlink()
    _run("workspace_memory.py", "reindex", "--case-dir", case)
    run, = _run("workspace_memory.py", "recent")["runs"]
    assert run["summary"] == "Review customer concentration."
    assert run["artifacts"] == []


def test_recover_hidden_case_directory_on_a_second_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = tmp_path / ".findet-cases" / "owner"
    (tmp_path / ".findet-memory").write_text("index unavailable", encoding="utf-8")
    _run("case_manager.py", "init", "--case-dir", case, "--case-id", "owner", "--title", "Supplier credit",
         "--concern", "Check allocation", "--period", "2026-05", "--business", "Maker",
         "--objective", "Review credit", "--authorized-root", tmp_path)
    (tmp_path / ".findet-memory").unlink()
    assert _run("finance_operations.py", "next")["status"] == "pending_reindex"
    assert _run("workspace_memory.py", "reindex")["status"] == "indexed"
    assert _run("finance_operations.py", "next")["workspace_memory"]["active_case"]["case_id"] == "owner"


def test_default_reindex_and_relative_links_after_a_workspace_move(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "before"
    workspace.mkdir()
    monkeypatch.setenv("FINDET_WORKSPACE", str(workspace))
    assert _run("finance_operations.py", "next")["status"] == "waiting_for_first_source"
    (workspace / ".findet-memory").write_text("index unavailable during initial run", encoding="utf-8")
    init = _run("case_manager.py", "init", "--case-id", "example-company", "--title", "Evidence review",
                "--concern", "Review monthly records", "--period", "2026-04", "--business", "Example company",
                "--objective", "Find the next needed statement", "--authorized-root", workspace)
    case = Path(init["case_dir"])
    assert init["workspace_memory"] == "pending_reindex"
    _run("case_manager.py", "report", "--case-dir", case)
    (workspace / ".findet-memory").unlink()
    pending = _run("finance_operations.py", "next")
    assert pending["status"] == "pending_reindex"
    assert "workspace_memory.py reindex" in pending["next_step"]
    assert not (workspace / ".findet-memory").exists()
    assert _run("finance_operations.py", "next", "--company-id", "OTHER")["status"] == "waiting_for_first_source"
    assert _run("workspace_memory.py", "reindex")["status"] == "indexed"
    assert _run("finance_operations.py", "next")["status"] == "ready"
    moved = tmp_path / "after"
    workspace.rename(moved)
    monkeypatch.setenv("FINDET_WORKSPACE", str(moved))
    link = _run("workspace_memory.py", "recent", "--artifact", "report")["runs"][0]["artifacts"][0]
    assert Path(link["path"]).is_relative_to(moved)
    assert link["status"] == "located"


def test_shared_company_handoff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))

    lookup = ("finance_operations.py", "next", "--brief", "--company-id", "ravi", "--with-notes")
    before = set(tmp_path.iterdir())
    assert _run(*lookup)["status"] == "waiting_for_first_source"
    assert set(tmp_path.iterdir()) == before
    def note(company: str, body: str, *, work: bool = False) -> Path:
        folder = tmp_path / "Finance history" / company
        if work:
            folder /= "work"
        folder.mkdir(parents=True)
        prefix, review = ("work / ", "Review: close\n") if work else ("", "")
        content = (f"# {company} / {prefix}1\n\nPrevious: none\n{review}Period: 2026-03\n"
                   f"Saved UTC: 2026-04-01T00:00:00+00:00\n\n{body}\n").encode()
        path = folder / "00000001.md"
        path.write_bytes(content + f"\n<!-- sha256 {hashlib.sha256(content).hexdigest()} -->\n".encode())
        return path

    note("ravi", "March decision. Check disputed F17.")
    note("ravi-east", "Different company")
    task = note("ravi", "done | Collections | F17 in March ledger\nblocked | Treasury | Bank statement missing", work=True)
    assert _run(*lookup[:-2], "../ravi", "--with-notes", expected=2)["error"]
    task.rename(task.with_name("00000002.md"))
    assert "missing revision" in _run(*lookup, expected=2)["error"]
    task.with_name("00000002.md").rename(task)
    old = _run(*lookup)
    assert old["status"] == "notes_only"
    assert "Different company" not in json.dumps(old)
    assert "earlier_notes" not in _run("finance_operations.py", "next", "--brief")["workspace_memory"]
    assert _run(*lookup, "--recover", expected=2)["error"]
    assert _run(*lookup, "--case-id", "other", expected=2)["error"]

    case = tmp_path / "findet-cases" / "ravi-april"
    _run("case_manager.py", "init", "--case-dir", case, "--case-id", "ravi-april", "--title", "April review",
         "--concern", "Review the month", "--period", "2026-04", "--business", "Ravi", "--objective", "Reconcile F17",
         "--authorized-root", tmp_path, "--scope-json", json.dumps({**_scope("2026-04"), "entity_id": "ravi"}),
         "--company-id", "ravi", "--store-dir", tmp_path / "state")
    output = case / "working" / "f17.txt"
    output.write_text("No independent settlement yet.", encoding="utf-8")
    _run("case_manager.py", "log", "--case-dir", case, "--action", "analysis", "--tool", "collections",
         "--summary", "Check replacement", "--outputs-json", json.dumps({"out_file": str(output)}))

    def files() -> dict[Path, str]:
        return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*") if p.is_file()}

    saved = files()
    combined = _run(*lookup)
    assert combined["status"] == "ready"
    memory = combined["workspace_memory"]
    assert memory["active_case"]["case_id"] == "ravi-april"
    assert memory["last_run"] == "analysis"
    latest = memory["last_attempt"]
    assert latest["at"] and latest["tool"] == "collections" and latest["artifacts"][0]["status"] == "located"
    notes = memory["earlier_notes"]
    assert "F17" in notes["preview"] and notes["verified_case_evidence"] is False
    assert notes["tasks"][0]["state"] == "blocked" and notes["task_count"] == 2
    assert notes == old["workspace_memory"]["earlier_notes"]
    # A read-only connection can create SQLite coordination files in WAL mode.
    after = files()
    assert {p: after[p] for p in saved} == saved
    wal = tmp_path / "state" / "findet_state.sqlite3-wal"
    assert after.keys() - saved.keys() <= {wal, wal.with_name("findet_state.sqlite3-shm")}
    if wal in after and wal not in saved:
        assert wal.stat().st_size == 0
    output.write_text("Different length.", encoding="utf-8")
    assert _run(*lookup)["workspace_memory"]["last_attempt"]["artifacts"][0]["status"] == "changed"
    append_journal_entry(case, {"action": "department_review_cycle", "status": "blocked",
                                "summary": "Missing bank evidence.", "tool": "quick_answer.py"})
    current = _run(*lookup)["workspace_memory"]["last_attempt"]
    assert current["summary"] == "Missing bank evidence."
    assert current["action"] == "department_review_cycle" and current["status"] == "blocked"
    assert _run("workspace_memory.py", "recent", "--company-id", "ravi")["runs"][0]["summary"] == "Missing bank evidence."
    Path(notes["summary_file"]).write_text("Damaged", encoding="utf8")
    assert "Damaged" in _run(*lookup, expected=2)["error"]
    assert _run(*lookup[:-1])["workspace_memory"]["active_case"]["case_id"] == "ravi-april"


def test_handoff_surfaces_unfinished_work_before_recent_completions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    folder = tmp_path / "Finance history" / "ravi" / "work"
    folder.mkdir(parents=True)

    def append(n: int, previous: str, rows: list[str]) -> str:
        body = "\n".join(rows)
        content = (f"# ravi / work / {n}\n\nPrevious: {previous}\nReview: close\nPeriod: 2026-03\n"
                   f"Saved UTC: 2026-04-0{n}T00:00:00+00:00\n\n{body}\n").encode()
        digest = hashlib.sha256(content).hexdigest()
        (folder / f"{n:08d}.md").write_bytes(content + f"\n<!-- sha256 {digest} -->\n".encode())
        return digest

    first = append(1, "none", ["blocked | F17 | Missing bank evidence",
                              *(f"done | Work {i} | Verified" for i in range(6))])
    cmd = ("workspace_memory.py", "note", "--company-id", "ravi")
    notes = _run(*cmd)
    assert notes["tasks"][0]["task"] == "F17"
    assert len(notes["tasks"]) == 5 and notes["task_count"] == 7
    assert notes["unfinished_count"] == 1 and notes["unfinished_omitted"] == 0
    second = append(2, first, ["done | f17 | Bank credit received", "failed | Export | Retry",
                               "started | Sales | Check", "deferred | Quote | Ask owner",
                               *(f"blocked | B{i} | Awaiting evidence" for i in range(3))])
    notes = _run("finance_operations.py", "next", "--brief", "--company-id", "ravi",
                 "--with-notes")["workspace_memory"]["earlier_notes"]
    assert notes["unfinished_count"] == 6 and notes["unfinished_omitted"] == 1
    assert len(notes["tasks"]) == 5 and all(task["state"] != "done" for task in notes["tasks"])
    append(3, second, ["done | B2 | Cleared"])
    notes = _run(*cmd)
    assert notes["unfinished_omitted"] == 0
    assert notes["tasks"][-1]["task"] == "Export" and notes["tasks"][-1]["revision"] == 2


def test_interrupted_note_save_keeps_last_revision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    import pytest
    import workspace_memory

    def interrupt(_fd: int) -> None:
        raise OSError("interrupted write")

    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"Invoice A1 open.")))
    workspace_memory._save_note(tmp_path, "works", "April", 0)
    original = workspace_memory.earlier_notes(tmp_path, "works")
    with monkeypatch.context() as fault:
        fault.setattr(os, "fsync", interrupt)
        fault.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"Partial receipt.")))
        with pytest.raises(OSError, match="interrupted write"):
            workspace_memory._save_note(tmp_path, "works", "May", 1)
    assert workspace_memory.earlier_notes(tmp_path, "works") == original
    folder = tmp_path / "Finance history" / "works"
    assert list(folder.iterdir()) == [folder / "00000001.md"]


def test_note_published_before_lost_confirmation_survives_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io

    import pytest
    import workspace_memory

    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    body = "P29 | Bank row 16 | EUR 890 outstanding | confirm settlement"
    cmd = ("workspace_memory.py", "note", "--company-id", "works")
    save = (*cmd, "--period", "2026-08", "--after", "0")

    def lost_receipt(*_args: object) -> None:
        raise OSError("lost readback")

    # Fail after publication, before the caller has any confirmation of success.
    with monkeypatch.context() as fault:
        fault.setattr(workspace_memory, "_read_note", lost_receipt)
        fault.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(body.encode())))
        with pytest.raises(OSError, match="lost readback"):
            workspace_memory._save_note(tmp_path, "works", "2026-08", 0)

    recovered = _run(*cmd)
    assert recovered["revision"] == 1 and recovered["preview"].strip() == body
    first = Path(recovered["summary_file"])
    original = first.read_bytes()
    retry = subprocess.run([sys.executable, "-B", str(SCRIPTS / save[0]), *save[1:]],
                           input=body.encode(), capture_output=True)
    assert retry.returncode == 2 and "History changed" in json.loads(retry.stderr)["error"]
    assert _run(*cmd) == recovered and first.read_bytes() == original
    assert not (first.parent / "00000002.md").exists()


def test_routine_note_round_trip_and_stale_writer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))

    def note(*args: str, body: str = "", ok: bool = True) -> dict[str, object]:
        result = subprocess.run([sys.executable, "-B", str(SCRIPTS / "workspace_memory.py"), "note",
                                 "--company-id", "works", *args], input=body.encode(), capture_output=True)
        assert result.returncode == (0 if ok else 2), result.stderr
        return dict(json.loads(result.stdout if ok else result.stderr))

    assert note()["revision"] == 0
    assert not list(tmp_path.iterdir())
    first = ["--after", "0", "--period", "2026-04"]
    text = "Open A1 · 230 EUR. Bank April row 5. Verify May transfer."
    saved = note(*first, body=text)
    assert saved["revision"] == 1 and saved["verified_case_evidence"] is False
    assert note()["preview"] == text + "\n"
    note(*first, body="stale", ok=False)
    note("--after", "1", "--period", "2026-05", body="", ok=False)
    assert note()["revision"] == 1
    next_args = ["--after", "1", "--period", "2026-05"]
    assert note(*next_args, body="A1 partly cleared, 30 open.")["revision"] == 2
    ready = _run("finance_operations.py", "next", "--brief", "--company-id", "works", "--with-notes")
    assert ready["workspace_memory"]["earlier_notes"]["revision"] == 2
    old = Path(str(saved["summary_file"]))
    old.write_text("changed", encoding="utf-8")
    note(ok=False)
    note("--after", "2", "--period", "2026-06", body="invalid", ok=False)
    assert not (old.parent / "00000003.md").exists()


def test_follow_up_survives_an_unrelated_month_and_wrong_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))

    def publish(company: str, revision: int, body: str, *extra: str, fails: bool = False) -> dict[str, object]:
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "workspace_memory.py"), "note", "--company-id", company,
             "--after", str(revision), "--period", f"2026-0{revision + 1}", *extra],
            input=body.encode(), capture_output=True,
        )
        assert result.returncode == (2 if fails else 0), result.stderr
        return dict(json.loads(result.stderr if fails else result.stdout))

    cmd = ("workspace_memory.py", "note", "--company-id", "north")
    decision = "Hold T3 until EUR 9200 clears, buyer identified and terms signed by Friday. Minimum 7000."
    items = "".join(f"- [ ] R{i} | Verify invoice {i}\n" for i in range(6))
    first = publish("north", 0, f"## Follow-up\n- [ ] T3 | {decision}\n{items}")
    assert first["unfinished_count"] == 7 and first["unfinished_omitted"] == 2
    publish("north", 1, "## Follow-up\n- [x] R0 | Receipt 78\n- [ ] R1 | " + "a" * 300)
    publish("north", 2, "Other work.\n- [x] T3 | Not an explicit follow-up section.")
    pending = _run(*cmd, "--open")
    assert pending["unfinished_count"] == 6 and not pending["unfinished_omitted"]
    tasks = {t["task"]: t for t in pending["tasks"]}
    assert "R0" not in tasks and len(tasks["R1"]["result"]) == 300
    assert tasks["T3"]["result"] == decision and tasks["T3"]["revision"] == 1
    assert decision in Path(tasks["T3"]["file"]).read_text(encoding="utf8")
    assert _run(*cmd)["tasks"][0]["truncated"]
    assert _run("finance_operations.py", "next", "--brief", "--company-id", "north",
                "--with-notes")["workspace_memory"]["earlier_notes"]["unfinished_count"] == 6
    other = _run(*cmd[:-1], "north-ltd")
    assert other["identity_check"] and not other["tasks"] and "summary_file" not in other
    assert "existing company ID" in str(publish("north-ltd", 0, "new", fails=True)["error"])
    assert not (tmp_path / "Finance history" / "north-ltd").exists()
    assert publish("north-ltd", 0, "Independent firm", "--new-company")["check_summary"]
    for invalid in ["- [ ] T3", "- [ ] T3 | open\n- [x] t3 | paid"]:
        publish("north", 3, "## Follow-up\n" + invalid, fails=True)
    assert _run(*cmd, "--open") == pending
