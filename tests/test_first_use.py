from __future__ import annotations

import csv
import json
import sqlite3
import sys
import unittest
from http import HTTPStatus
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import maker_feedback  # noqa: E402
from feedback_transport import REPORT_LIMIT, destination_for_feedback  # noqa: E402
from finmath import FinDataError  # noqa: E402
from maker_feedback_inbox import Inbox  # noqa: E402
from test_finance_close import _case, _run, _write  # noqa: E402


def _choice(case: Path, decision: str) -> str:
    choice = {"purpose": "findet-product-feedback", "policy_version": maker_feedback.POLICY_VERSION,
              "choice": decision, "user_text": f"My choice is {decision}."}
    if decision == "allow":
        choice["destination"] = "https://feedback.example.org/v1/reports"
    value = _run("case_manager.py", "record-input", "--case-dir", case, "--kind", "approval" if decision == "allow" else "constraint",
                "--text", json.dumps(choice))["id"]
    assert isinstance(value, str)
    return value


def test_consent_and_delivery_are_private_idempotent_and_revocable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    destination = "https://feedback.example.org/v1/reports"
    monkeypatch.setenv("FINDET_FEEDBACK_ENDPOINT", destination)
    case = _case(tmp_path, "2026-04")
    feedback = maker_feedback.MakerFeedback()
    inbox = Inbox(tmp_path / "maintainer.sqlite3")
    attempts = []

    def deliver(destination: str, report: dict[str, Any]) -> None:
        attempts.append((destination, report))
        status, receipt = inbox.receive(json.dumps(report).encode())
        assert status in (HTTPStatus.CREATED, HTTPStatus.OK)
        assert receipt == {"accepted": True, "report_id": report["report_id"]}
        if len(attempts) == 1:
            raise URLError("simulated lost acknowledgement")

    monkeypatch.setattr(maker_feedback, "_deliver", deliver)
    assert feedback.status()["automatic_delivery"] is False and feedback.status()["choice_needed"] is True
    assert feedback.flush() == {"status": "local_only", "sent": 0}
    approved = _choice(case, "allow")
    state = feedback.record_choice(case, approved)
    assert state["automatic_delivery"] and state["input_ref"]["id"] == approved and state["input_ref"]["at"]
    fix = _run("case_manager.py", "record-fix", "--case-dir", case, "--component", "private-path", "--issue", "secret company name",
               "--fix", "sensitive internal dollar amounts", "--verified-by", "local test")
    staged = feedback.stage(case, fix["id"], area="mapping", change="mapped_input", reason="new_source_format", role="finance")
    assert feedback.stage(case, fix["id"], area="mapping", change="mapped_input", reason="new_source_format", role="finance") == staged
    assert feedback.flush() == {"status": "retry_pending", "sent": 0}
    assert feedback.flush() == {"status": "checked", "sent": 1}
    assert attempts[0] == attempts[1]
    stored, = inbox.recent(10)
    assert stored["report_id"] == staged["report_id"] and stored["role"] == "finance" and stored["change"] == "mapped_input"
    assert "secret" not in json.dumps(attempts) and "private-path" not in json.dumps(attempts)

    fix = _run("case_manager.py", "record-fix", "--case-dir", case, "--component", "tracker", "--issue", "gap",
               "--fix", "local change", "--verified-by", "checked")
    assert feedback.stage(case, fix["id"], area="tracking", change="added_tracker", reason="workflow_gap", role="founder")["status"] == "queued"
    monkeypatch.setenv("FINDET_FEEDBACK_ENDPOINT", "https://other.example.org/v1/reports")
    assert feedback.status()["choice_needed"] is True
    assert feedback.flush() == {"status": "local_only", "sent": 0}
    monkeypatch.setenv("FINDET_FEEDBACK_ENDPOINT", destination)
    revoked = _choice(case, "revoke")
    assert feedback.record_choice(case, revoked)["automatic_delivery"] is False
    assert feedback.record_choice(case, approved)["automatic_delivery"] is False
    assert feedback.status()["choice_needed"] is False
    assert feedback.flush() == {"status": "local_only", "sent": 0}
    assert feedback.status()["outbox"] == {"cancelled": 1, "sent": 1}
    with sqlite3.connect(tmp_path / ".findet-feedback" / "outbox.sqlite3") as db:
        assert db.execute("SELECT length(input_sha256) FROM consent").fetchall() == [(64,), (64,)]


class TestFeedbackIntake(unittest.TestCase):
    def test_inbox_and_consent_reject_unapproved_destinations_and_free_text(self) -> None:
        for host in ("http://feedback.example.org/v1/reports", "https://127.0.0.1/v1/reports", "https://feedback.example.org/v1/reports?secret=x"):
            with self.assertRaises(FinDataError):
                destination_for_feedback(host)
        with TemporaryDirectory() as directory:
            inbox = Inbox(Path(directory) / "maintainer.sqlite3")
            self.assertEqual(inbox.receive(b'{"message":"a private bank statement"}')[0], HTTPStatus.BAD_REQUEST)
            self.assertEqual(inbox.receive(b"x" * (REPORT_LIMIT + 1))[0], HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            self.assertEqual(inbox.recent(10), [])


def test_private_only_consent_requires_a_new_choice_before_public_routing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    destination = "https://feedback.example.org/v1/reports"
    monkeypatch.setenv("FINDET_FEEDBACK_ENDPOINT", destination)
    feedback = maker_feedback.MakerFeedback()
    with feedback._connect(create=True) as db:
        db.execute("INSERT INTO consent VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   ("legacy", 1, "allow", destination, "earlier-case", "INP-001", "2026-01-01T00:00:00Z", "hash"))
    status = feedback.status()
    assert status["choice_needed"] and status["automatic_delivery"] is False
    assert status["public_issues_url"] == "https://github.com/eyeinthesky6/findet/issues"
    assert feedback.flush() == {"status": "local_only", "sent": 0}


def test_starter_tracker_keeps_demo_separate_and_grows_only_with_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FINDET_WORKSPACE", str(tmp_path))
    case = _case(tmp_path, "2026-04")
    definition = _write(case / "working" / "definition.json", {"title": "Track overdue bills", "purpose": "Decide which bill needs a call.",
                        "columns": {"reference": "Invoice reference", "balance": "Balance"},
                        "example": [{"reference": "Example invoice", "balance": "100"}]})
    result = _run("finance_tracker.py", "prepare", "--case-dir", case, "--key", "collections", "--definition", definition)
    assert result["entries"] == 0

    def rows(path: str) -> list[list[str]]:
        with Path(path).open(encoding="utf-8", newline="") as handle:
            return list(csv.reader(handle))

    assert rows(result["tracker"]) == [["Invoice reference", "Balance", "Evidence ID", "Source location"]]
    assert rows(result["example"])[1] == ["Illustrative", "Example invoice", "100"]
    source = _write(tmp_path / "register.json", [{"reference": "=2+2", "balance": "-20"}])
    evidence = _run("case_manager.py", "add-evidence", "--case-dir", case, "--file", source, "--source-owner", "Finance",
                    "--period", "2026-04", "--independence", "internal_accounting")["evidence_id"]
    pending = _write(case / "working" / "update.json", [{"entry_id": "INV-01", "evidence_id": evidence, "locator": "row 1",
                                                          "values": {"reference": "=2+2", "balance": "-20"}}])
    appended = _run("finance_tracker.py", "append", "--case-dir", case, "--key", "collections", "--entries", pending)
    assert appended["entries_added"] == 1
    assert rows(appended["tracker"])[1] == ["'=2+2", "-20", evidence, "row 1"]
    assert _run("finance_tracker.py", "append", "--case-dir", case, "--key", "collections", "--entries", pending)["entries_added"] == 0
    _write(Path(source), [{"reference": "INV-02", "balance": "50"}])
    stale = _write(case / "working" / "stale.json", [{"entry_id": "INV-02", "evidence_id": evidence,
                                                         "locator": "row 1", "values": {"balance": "50"}}])
    denied = _run("finance_tracker.py", "append", "--case-dir", case, "--key", "collections", "--entries", stale, expected=2)
    assert "Refresh" in denied["error"] and len(rows(appended["tracker"])) == 2
