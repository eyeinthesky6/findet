from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from http import HTTPStatus
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from queue import Queue
from threading import Event, Thread
from typing import Any
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS.parent / "scripts"))

import maker_feedback_inbox
from feedback_transport import PUBLIC_ISSUES_URL
from maker_feedback_github import DeliveryError, GitHubIssues
from maker_feedback_inbox import Inbox
from publish_hosted_feedback import HostedInbox, publish


def _report(report_id: int, **overrides: object) -> bytes:
    return json.dumps({
        "policy_version": 2, "report_id": f"{report_id:032x}", "release": "1.6.3", "area": "mapping",
        "change": "mapped_input", "reason": "new_source_format", "role": "finance", **overrides,
    }).encode()


class FakeGitHub(GitHubIssues):
    def __init__(self) -> None:
        super().__init__("test-credential")
        self.issues: list[dict[str, Any]] = []
        self.posts: list[dict[str, str]] = []
        self.accept_without_receipt = False
        self.reject = False

    def _request(self, query: str = "", payload: dict[str, str] | None = None) -> list[dict[str, Any]] | dict[str, Any]:
        if payload is None:
            assert "state=all" in query
            return list(reversed(self.issues))
        self.posts.append(payload)
        if self.reject:
            raise DeliveryError("GitHub returned HTTP 429.", rejected=True)
        number = len(self.issues) + 1
        issue = {"number": number, "html_url": f"{PUBLIC_ISSUES_URL}/{number}", "body": payload["body"]}
        self.issues.append(issue)
        if self.accept_without_receipt:
            raise DeliveryError("GitHub did not return a confirmation.")
        return issue


class TestMakerFeedbackGitHub(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_public_issue_links_equivalent_reports_and_keeps_legacy_and_roles_private(self) -> None:
        tmp_path = self.tmp_path
        db = tmp_path / "maintainer.sqlite3"
        # Start from an inbox created before public issue delivery was introduced.
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("CREATE TABLE reports (report_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, payload TEXT NOT NULL)")
            legacy = json.loads(_report(99, policy_version=1))
            conn.execute("INSERT INTO reports VALUES (?, ?, ?)", (legacy["report_id"], "2026-01-01T00:00:00Z",
                                                                  json.dumps(legacy, sort_keys=True, separators=(",", ":"))))

        with mock.patch.dict(os.environ):
            os.environ.pop("FINDET_FEEDBACK_GITHUB_TOKEN", None)
            with self.assertRaisesRegex(DeliveryError, "maintainer service"):
                GitHubIssues.configured()
        inbox = Inbox(db)
        github = FakeGitHub()
        for item in (_report(1, role="founder"), _report(2, role="practitioner")):
            assert inbox.receive(item)[0] == HTTPStatus.CREATED
        assert inbox.receive(_report(99, policy_version=1))[0] == HTTPStatus.OK
        # An exact retry for a new report returns the same intake receipt.
        assert inbox.receive(_report(1, role="founder"))[0] == HTTPStatus.OK
        assert inbox.publish(github)["issues_linked"] == [f"{PUBLIC_ISSUES_URL}/1"]
        assert inbox.publish(github)["issues_linked"] == []
        public = json.dumps(github.posts)
        assert len(github.posts) == 1 and "new source format" in public and "1.6.3" in public
        assert all(value not in public for value in ("founder", "practitioner", "report_id", json.loads(_report(1))["report_id"]))
        review = Inbox(db).recent(10)
        assert [row["github"]["status"] for row in review] == ["linked", "linked", "private"]
        assert [row["github"]["reports_in_group"] for row in review] == [2, 2, None]


    def test_a_lost_github_receipt_is_recovered_without_posting_again(self) -> None:
        tmp_path = self.tmp_path
        db = tmp_path / "maintainer.sqlite3"
        inbox = Inbox(db)
        assert inbox.receive(_report(1))[0] == HTTPStatus.CREATED
        github = FakeGitHub()
        github.accept_without_receipt = True
        assert inbox.publish(github)["confirmation_pending"] == 1
        assert inbox.recent(1)[0]["github"]["last_error"]
        assert Inbox(db).publish(github)["issues_linked"] == [f"{PUBLIC_ISSUES_URL}/1"]
        assert len(github.posts) == 1
        assert re.search(r"findet-feedback-delivery:[a-f0-9]{32}", github.issues[0]["body"])


    def test_rejected_request_retries_and_publication_is_bounded_across_restarts(self) -> None:
        tmp_path = self.tmp_path
        db = tmp_path / "maintainer.sqlite3"
        inbox = Inbox(db)
        for index in range(1, 8):
            assert inbox.receive(_report(index, release=f"1.6.{index}"))[0] == HTTPStatus.CREATED
        github = FakeGitHub()
        github.reject = True
        assert inbox.publish(github)["groups"] == {"pending": 6, "retry": 1}
        github.reject = False
        assert len(Inbox(db).publish(github)["issues_linked"]) == 5
        assert Inbox(db).publish(github)["groups"] == {"pending": 2, "linked": 5}
        assert len(github.issues) == 5


    def test_receiver_acks_intake_and_background_worker_links_the_issue(self) -> None:
        tmp_path = self.tmp_path
        inbox = Inbox(tmp_path / "maintainer.sqlite3")
        servers: Queue[ThreadingHTTPServer] = Queue()
        linked = Event()
        release = Event()
        finished = Event()

        class TestServer(ThreadingHTTPServer):
            def serve_forever(self, poll_interval: float = 0.05) -> None:
                servers.put(self)
                return super().serve_forever(poll_interval)

        class SignalledInbox(Inbox):
            def _save_issue(self, group_key: str, url: str) -> None:
                super()._save_issue(group_key, url)
                linked.set()
                release.wait(timeout=5)

            def publish(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
                try:
                    return super().publish(*args, **kwargs)
                finally:
                    if linked.is_set():
                        finished.set()

        self.enterContext(mock.patch.object(maker_feedback_inbox, "ThreadingHTTPServer", TestServer))
        runner = SignalledInbox(inbox.database)
        receiver = Thread(target=maker_feedback_inbox.serve, args=(runner, 0),
                          kwargs={"github": FakeGitHub(), "interval": 0.05}, daemon=True)
        receiver.start()
        server = servers.get(timeout=5)
        try:
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                connection.request("POST", "/v1/reports", _report(1), {"Content-Type": "application/json"})
                response = connection.getresponse()
                assert response.status == HTTPStatus.CREATED
                assert json.loads(response.read()) == {"accepted": True, "report_id": f"{1:032x}"}
            finally:
                connection.close()
            assert linked.wait(5)
            assert inbox.recent(1)[0]["github"]["issue_url"] == f"{PUBLIC_ISSUES_URL}/1"
        finally:
            server.shutdown()
            try:
                if linked.is_set():
                    receiver.join(timeout=0.2)
                    assert receiver.is_alive(), "The server returned while a delivery was still in progress"
            finally:
                release.set()
                receiver.join(timeout=5)
        assert not receiver.is_alive() and finished.is_set()


    def test_hosted_publisher_recovers_a_lost_receipt_on_its_next_wake(self) -> None:
        class CloudInbox(HostedInbox):
            def __init__(self) -> None:
                self.group = {
                    "group_key": "f" * 64, "marker": "a" * 32, "attempted_at": "2026-04-01T10:00:00Z",
                    "fields": {"release": "1.6.3", "area": "mapping", "change": "mapped_input", "reason": "new_source_format"},
                }
                self.state = "pending"
                self.receipt: str | None = None

            def request(self, route: str, payload: dict[str, Any] | None = None, *, intake: bool = False) -> dict[str, Any]:
                if route == "confirming":
                    return {"groups": [self.group] if self.state == "confirming" else []}
                assert route == "claim"
                if self.state == "pending":
                    self.state = "confirming"
                    return {"group": self.group}
                return {"group": None}

            def save(self, group: dict[str, Any], state: str, issue_url: str | None) -> None:
                assert self.state == "confirming" and group["marker"] == self.group["marker"]
                self.state = state
                self.receipt = issue_url

        inbox, github = CloudInbox(), FakeGitHub()
        github.accept_without_receipt = True
        assert publish(inbox, github)["pending_reason"]
        assert inbox.state == "confirming"
        assert publish(inbox, github) == {"issues_linked": [f"{PUBLIC_ISSUES_URL}/1"]}
        assert inbox.receipt == f"{PUBLIC_ISSUES_URL}/1"
        assert len(github.posts) == 1
