#!/usr/bin/env python3
"""Receive minimal FinDet feedback behind the maintainer's HTTPS ingress."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_hex
from threading import Event, Thread
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from feedback_transport import REPORT_LIMIT, REPORT_PATH, validate_report  # noqa: E402
from finmath import FinDataError  # noqa: E402
from maker_feedback_github import DeliveryError, GitHubIssues, issue_contents  # noqa: E402
from state_store import stable_hash  # noqa: E402

MAX_PUBLIC_BATCH = 5
MAX_PUBLIC_ISSUES_PER_DAY = 5
ISSUE_FIELDS = ("release", "area", "change", "reason")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Inbox:
    def __init__(self, database: Path) -> None:
        self.database = database.resolve()
        with closing(self._connect()) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS reports (
                    report_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS issue_groups (
                    group_key TEXT PRIMARY KEY, fields TEXT NOT NULL, state TEXT NOT NULL,
                    attempted_at TEXT, delivery_marker TEXT, issue_url TEXT, issue_linked_at TEXT, last_error TEXT);
                CREATE TABLE IF NOT EXISTS report_routes (
                    report_id TEXT PRIMARY KEY REFERENCES reports(report_id),
                    group_key TEXT NOT NULL REFERENCES issue_groups(group_key));
                CREATE INDEX IF NOT EXISTS feedback_issue_queue ON issue_groups(state);
                CREATE INDEX IF NOT EXISTS feedback_group_reports ON report_routes(group_key);
            """)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.database), timeout=6)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def receive(self, raw: bytes) -> tuple[HTTPStatus, dict[str, Any]]:
        if len(raw) > REPORT_LIMIT:
            return HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"accepted": False}
        try:
            report = validate_report(json.loads(raw), accept_private_reports=True)
        except (ValueError, FinDataError):
            return HTTPStatus.BAD_REQUEST, {"accepted": False}
        report_id = report["report_id"]
        payload = json.dumps(report, sort_keys=True, separators=(",", ":"))
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT payload FROM reports WHERE report_id = ?", (report_id,)).fetchone()
            if existing:
                if existing[0] == payload:
                    return HTTPStatus.OK, {"accepted": True, "report_id": report_id}
                return HTTPStatus.CONFLICT, {"accepted": False}
            count = conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
            if count >= 10_000:
                return HTTPStatus.TOO_MANY_REQUESTS, {"accepted": False}
            conn.execute("INSERT INTO reports VALUES (?, ?, ?)", (report_id, _now(), payload))
            if report["policy_version"] >= 2 and report["reason"] != "worked":
                fields = {key: report[key] for key in ISSUE_FIELDS}
                if report.get("where"):
                    fields.update(where=report["where"], failure=report["failure"])
                group_key = stable_hash(fields)
                conn.execute("INSERT OR IGNORE INTO issue_groups (group_key, fields, state) VALUES (?, ?, 'pending')",
                             (group_key, json.dumps(fields)))
                conn.execute("INSERT INTO report_routes VALUES (?, ?)", (report_id, group_key))
        return HTTPStatus.CREATED, {"accepted": True, "report_id": report_id}

    def recent(self, limit: int) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute("""
                SELECT r.received_at, r.payload, g.state, g.issue_url, g.issue_linked_at, g.last_error,
                       (SELECT COUNT(*) FROM report_routes WHERE group_key = g.group_key) AS report_count
                FROM reports r LEFT JOIN report_routes t ON r.report_id = t.report_id
                LEFT JOIN issue_groups g ON t.group_key = g.group_key ORDER BY r.rowid DESC LIMIT ?
            """, (limit,)).fetchall()
        return [{"received_at": row["received_at"], **json.loads(row["payload"]), "github": {
            "status": row["state"] or "private", "issue_url": row["issue_url"], "linked_at": row["issue_linked_at"],
            "reports_in_group": row["report_count"] or None, "last_error": row["last_error"],
        }} for row in rows]

    def _save_issue(self, group_key: str, url: str) -> None:
        with closing(self._connect()) as conn, conn:
            conn.execute("""
                UPDATE issue_groups SET state = 'linked', issue_url = ?, issue_linked_at = ?, last_error = NULL
                WHERE group_key = ? AND state = 'confirming'
            """, (url, _now(), group_key))

    def publish(self, github: GitHubIssues, limit: int = MAX_PUBLIC_BATCH, *, stopped: Event | None = None) -> dict[str, Any]:
        """Link pending groups to issues. An uncertain POST is reconciled without repeating it."""
        linked = []
        retry_pending = False
        with closing(self._connect()) as conn:
            confirming = conn.execute("""
                SELECT group_key, attempted_at, delivery_marker FROM issue_groups
                WHERE state = 'confirming' ORDER BY attempted_at LIMIT ?
            """, (limit,)).fetchall()
        for row in confirming:
            if stopped is not None and stopped.is_set():
                break
            try:
                url = github.find(row["delivery_marker"], row["attempted_at"])
            except DeliveryError:
                retry_pending = True
                break
            if url:
                self._save_issue(row["group_key"], url)
                linked.append(url)

        for _ in range(limit):
            if retry_pending or (stopped is not None and stopped.is_set()):
                break
            with closing(self._connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                cutoff = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
                attempted = conn.execute("""
                    SELECT COUNT(*) FROM issue_groups WHERE attempted_at > ? AND state IN ('confirming', 'linked')
                """, (cutoff,)).fetchone()[0]
                if attempted >= MAX_PUBLIC_ISSUES_PER_DAY:
                    break
                group = conn.execute("""
                    SELECT group_key, fields FROM issue_groups
                    WHERE state IN ('pending', 'retry') ORDER BY rowid LIMIT 1
                """).fetchone()
                if group is None:
                    break
                key = group["group_key"]
                # Persist the claim before contacting GitHub so another worker cannot repeat the POST.
                marker = token_hex(16)
                conn.execute("""UPDATE issue_groups SET state = 'confirming', attempted_at = ?, delivery_marker = ?
                    WHERE group_key = ?""", (_now(), marker, key))
            try:
                payload = issue_contents(marker, json.loads(group["fields"]))
                url = github.create(payload)
            except DeliveryError as exc:
                with closing(self._connect()) as conn, conn:
                    conn.execute("""
                        UPDATE issue_groups SET state = ?, last_error = ? WHERE group_key = ? AND state = 'confirming'
                    """, ("retry" if exc.rejected else "confirming", str(exc), key))
                retry_pending = True
            else:
                self._save_issue(key, url)
                linked.append(url)

        with closing(self._connect()) as conn:
            counts = {row["state"]: row["total"] for row in conn.execute(
                "SELECT state, COUNT(*) total FROM issue_groups GROUP BY state",
            )}
        return {"issues_linked": linked, "groups": counts, "confirmation_pending": counts.get("confirming", 0),
                "retry_pending": retry_pending or bool(counts.get("retry"))}


def serve(inbox: Inbox, port: int, *, github: GitHubIssues | None = None, interval: int = 900) -> None:
    class Receiver(BaseHTTPRequestHandler):
        timeout = 8

        def log_message(self, format: str, *args: Any) -> None:
            # Keep IP addresses, paths and headers outside the product feedback inbox.
            return

        def do_POST(self) -> None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if self.path != REPORT_PATH:
                status, reply = HTTPStatus.NOT_FOUND, {"accepted": False}
            elif length <= 0 or self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
                status, reply = HTTPStatus.BAD_REQUEST, {"accepted": False}
            elif length > REPORT_LIMIT:
                status, reply = HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"accepted": False}
            else:
                try:
                    body = self.rfile.read(length)
                    status, reply = inbox.receive(body) if len(body) == length else (HTTPStatus.BAD_REQUEST, {"accepted": False})
                except (TimeoutError, sqlite3.Error):
                    status, reply = HTTPStatus.SERVICE_UNAVAILABLE, {"accepted": False}
            data = json.dumps(reply).encode("ascii")
            self.close_connection = True
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", port), Receiver) as server:
        stopped = Event()

        def publish_periodically(issue_tracker: GitHubIssues) -> None:
            while not stopped.is_set():
                try:
                    inbox.publish(issue_tracker, stopped=stopped)
                except sqlite3.Error:
                    print("Feedback issue delivery will retry when the inbox is available.", file=sys.stderr)
                stopped.wait(interval)

        worker = Thread(target=publish_periodically, args=(github,), daemon=True) if github is not None else None
        if worker is not None:
            worker.start()
        try:
            server.serve_forever()
        finally:
            stopped.set()
            if worker is not None:
                # Finish the current receipt and close SQLite before releasing the inbox.
                worker.join()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("recent", help="Read recent reports and their issue receipts locally.")
    sub.add_parser("publish-github", help="Send one bounded batch to the FinDet issue tracker.")
    listener = sub.add_parser("serve", help="Bind a loopback listener for a configured HTTPS ingress.")
    listener.add_argument("--port", type=int, default=8769)
    listener.add_argument("--publish-github", action="store_true", help="Publish grouped feedback in the background.")
    args = parser.parse_args()
    try:
        github = GitHubIssues.configured() if args.command == "publish-github" or getattr(args, "publish_github", False) else None
        inbox = Inbox(args.database)
        if args.command == "recent":
            print(json.dumps({"reports": inbox.recent(100)}))
        elif args.command == "publish-github" and github is not None:
            print(json.dumps(inbox.publish(github)))
        else:
            serve(inbox, args.port, github=github)
    except (DeliveryError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
