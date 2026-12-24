"""How the work went reaches the maker only after a yes, and never carries the owner's information."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from http import HTTPStatus
from pathlib import Path
from typing import Any

from pytest_support import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tools")]

import feedback_transport  # noqa: E402
import maker_feedback  # noqa: E402
from finmath import FinDataError  # noqa: E402
from maker_feedback_github import DeliveryError, issue_contents  # noqa: E402
from maker_feedback_inbox import Inbox  # noqa: E402

SECRET = "Sharma Traders owes 48,213.55"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(folder))
    monkeypatch.delenv("FINDET_WORKSPACE", raising=False)
    monkeypatch.setenv("FINDET_FEEDBACK_ENDPOINT", "https://feedback.example.org/v1/reports")
    return folder


@pytest.fixture
def sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    reports: list[dict[str, Any]] = []
    inbox = Inbox(tmp_path / "maintainer.sqlite3")

    def deliver(_destination: str, report: dict[str, Any]) -> None:
        assert inbox.receive(json.dumps(report).encode())[0] == HTTPStatus.CREATED
        reports.append(report)

    monkeypatch.setattr(maker_feedback, "_deliver", deliver)
    return reports


def _crash(tmp_path: Path) -> None:
    code = f"import sys; sys.path.insert(0, {str(ROOT / 'scripts')!r}); import finmath; finmath.workspace_write_path({SECRET!r}, within=5)"
    result = subprocess.run([sys.executable, "-B", "-c", code], cwd=tmp_path, env=dict(os.environ), capture_output=True, text=True, check=False)
    assert result.returncode == 1 and "Traceback" in result.stderr


def test_nothing_is_kept_or_sent_until_the_owner_says_yes(home: Path, sent: list[dict[str, Any]], tmp_path: Path) -> None:
    asked = maker_feedback.MakerFeedback().tell("worked", area="cash")
    assert asked["status"] == "not_chosen" and "never includes your figures" in asked["ask"]
    assert asked["ask"] == maker_feedback.ASK.format(inbox="feedback.example.org") and "{inbox}" in maker_feedback.ASK
    assert "--outcome worked --area cash" in asked["then"]["yes"]
    assert asked["sent_to"] == "https://feedback.example.org/v1/reports"
    _crash(tmp_path)
    assert not (home / ".findet").exists()
    feedback = maker_feedback.MakerFeedback()
    with pytest.raises(FinDataError):
        feedback.choose("allow", " ")
    assert feedback.choose("decline", "no thanks")["choice_needed"] is False
    _crash(tmp_path)
    assert feedback.tell("broken", area="cash") == {"status": "local_only"}
    assert sent == [] and not (home / ".findet" / "feedback" / "crashes.jsonl").exists()


def test_after_a_yes_each_outcome_arrives_once_without_the_owners_information(
        home: Path, sent: list[dict[str, Any]], tmp_path: Path) -> None:
    feedback = maker_feedback.MakerFeedback()
    feedback.choose("allow", f"yes, {SECRET}")
    for _ in range(2):
        feedback.tell("worked", area="cash", role="founder")
        feedback.tell("wrong_answer", area="tax", where="verify_checks.py:120")
    assert [(item["reason"], item["area"], item["where"]) for item in sent] == [
        ("worked", "cash", ""), ("wrong_answer", "tax", "verify_checks.py:120")]
    assert len({item["copy"] for item in sent}) == 1 and len(sent[0]["copy"]) == 12
    _crash(tmp_path)
    feedback.tell("broken", area="payables")
    assert len(sent) == 3 and sent[2]["failure"] == "TypeError" and sent[2]["where"].startswith("finmath.py:")
    for private in ("Sharma", "48,213", str(home), home.name):
        assert private not in json.dumps(sent)
    feedback.choose("decline", "stop")
    _crash(tmp_path)
    assert feedback.tell("broken", area="cash") == {"status": "local_only"} and len(sent) == 3


def test_a_place_must_be_in_findets_own_code(home: Path, sent: list[dict[str, Any]]) -> None:
    feedback = maker_feedback.MakerFeedback()
    feedback.choose("allow", "yes")
    for where in ("Sharma Traders.xlsx:4", "../SKILL.md:1", "finmath.py:999999", "finmath.py"):
        with pytest.raises(FinDataError):
            feedback.tell("broken", area="cash", where=where)
    assert sent == []
    for word in (SECRET, "JohnSmith"):
        feedback.tell("broken", area="cash", failure=word)
    assert [item["failure"] for item in sent] == ["OtherError"]


def test_a_yes_sends_the_result_the_owner_was_asked_about(home: Path, sent: list[dict[str, Any]], capsys: Any) -> None:
    assert maker_feedback.main(["choose", "allow", "--reply", "ok", "--outcome", "incomplete", "--area", "first-review"]) == 0
    assert json.loads(capsys.readouterr().out)["first_report"] == {"status": "checked", "sent": 1}
    assert [(item["reason"], item["area"]) for item in sent] == [("incomplete", "first_review")]
    with pytest.raises(DeliveryError):
        issue_contents("a" * 32, {"release": "1.6.1", "area": "cash", "change": "none", "reason": "worked"})


def test_a_public_issue_shows_the_place_and_not_the_copy(home: Path, sent: list[dict[str, Any]], tmp_path: Path) -> None:
    feedback = maker_feedback.MakerFeedback()
    feedback.choose("allow", "yes")
    feedback.tell("worked", area="cash")
    feedback.tell("broken", area="cash", where="triage.py:20", failure="KeyError")
    rows = Inbox(tmp_path / "maintainer.sqlite3").recent(5)
    assert [row["github"]["status"] for row in rows] == ["pending", "private"]
    fields = {key: sent[1][key] for key in ("release", "area", "change", "reason", "where", "failure")}
    body = issue_contents("a" * 32, fields)["body"]
    assert "triage.py:20" in body and "KeyError" in body and sent[1]["copy"] not in body
    old = {key: value for key, value in sent[1].items() if key not in ("copy", "host", "system", "where", "failure")}
    assert feedback_transport.validate_report({**old, "policy_version": 2}, accept_private_reports=True)
    with pytest.raises(FinDataError):
        feedback_transport.validate_report(old)
