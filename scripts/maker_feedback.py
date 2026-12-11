#!/usr/bin/env python3
"""Record a sharing choice and deliver structured product feedback from a private workspace."""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from case_manager import CaseError, _read_jsonl, check_safe_private_dir, read_json
from finmath import FINDET_VERSION, FinDataError, configured_workspace, workspace_output_path
from state_store import stable_hash

# Version 2 makes the public use of grouped, fixed-category feedback explicit.
# Existing private-only approvals must be renewed before sending version 2 feedback.
POLICY_VERSION = 2
CONSENT_PURPOSE = "findet-product-feedback"
PUBLIC_ISSUE_REPOSITORY = "eyeinthesky6/findet"
PUBLIC_ISSUES_URL = f"https://github.com/{PUBLIC_ISSUE_REPOSITORY}/issues"
REPORT_PATH = "/v1/reports"
DEFAULT_FEEDBACK_ENDPOINT = "https://findet-feedback.6edroid.workers.dev" + REPORT_PATH
REPORT_LIMIT = 1024
AREAS = ("intake", "mapping", "evidence", "checks", "close", "reporting", "tracking", "installer", "other")
CHANGES = ("mapped_input", "repaired_data", "added_tracker", "added_local_tool", "corrected_calculation", "improved_report", "other")
REASONS = ("new_source_format", "missing_mapping", "tool_gap", "workflow_gap", "calculation_defect", "report_clarity", "other")
ROLES = ("founder", "finance", "operations", "practitioner", "unspecified")
_ID = re.compile(r"[a-f0-9]{32}\Z")
_VERSION = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){2}(?:-rc\.[0-9]{1,4})?\Z")


def validate_report(item: Any, *, accept_private_reports: bool = False) -> dict[str, Any]:
    """Enforce the same narrow wire contract on the client and the inbox."""
    allowed_versions = (1, POLICY_VERSION) if accept_private_reports else (POLICY_VERSION,)
    if (not isinstance(item, dict) or item.keys() != {"policy_version", "report_id", "release", "area", "change", "reason", "role"}
            or type(item["policy_version"]) is not int or item["policy_version"] not in allowed_versions
            or not isinstance(item["report_id"], str) or not _ID.fullmatch(item["report_id"])
            or not isinstance(item["release"], str) or not _VERSION.fullmatch(item["release"])
            or item["area"] not in AREAS or item["change"] not in CHANGES or item["reason"] not in REASONS or item["role"] not in ROLES):
        raise FinDataError("The report must contain only the approved product-feedback fields and values.")
    return item


def _destination(raw: Any) -> str:
    if not isinstance(raw, str) or len(raw) > 255 or any(ord(character) < 33 for character in raw):
        raise FinDataError("Use the maintainer's exact HTTPS feedback address.")
    try:
        url = urlsplit(raw)
        host = url.hostname or ""
        if (url.scheme != "https" or not re.fullmatch(r"[a-z0-9.-]+", host) or "." not in host
                or host.endswith((".localhost", ".local", ".internal")) or url.netloc not in {host, host + ":443"}
                or url.path != REPORT_PATH or url.query or url.fragment):
            raise ValueError
        try:
            ipaddress.ip_address(host)
        except ValueError:
            return f"https://{host}{REPORT_PATH}"
    except ValueError as exc:
        raise FinDataError("Use the maintainer's exact HTTPS feedback address.") from exc
    raise FinDataError("Use the maintainer's HTTPS hostname, without an IP address.")


def _runtime_release() -> str:
    skill = Path(__file__).resolve().parents[1] / "SKILL.md"
    if skill.is_file():
        parts = skill.read_text(encoding="utf-8").split("---\n", 2)
        if len(parts) == 3 and not parts[0]:
            match = re.search(r'^  version: "([^"\n]+)"$', parts[1], re.MULTILINE)
            if match and _VERSION.fullmatch(match[1]):
                return match[1]
    return FINDET_VERSION


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def _deliver(destination: str, report: dict[str, Any]) -> None:
    data = json.dumps(validate_report(report), separators=(",", ":")).encode("ascii")
    request = Request(_destination(destination), data=data, headers={
        "Content-Type": "application/json", "User-Agent": "FinDet-feedback/1.0",
    }, method="POST")
    with build_opener(_NoRedirect()).open(request, timeout=8) as response:  # nosec B310 - HTTPS destination validated above
        raw = response.read(REPORT_LIMIT + 1)
    receipt = json.loads(raw) if len(raw) <= REPORT_LIMIT else None
    if (not isinstance(receipt, dict) or receipt.keys() != {"accepted", "report_id"}
            or receipt["accepted"] is not True or receipt["report_id"] != report["report_id"]):
        raise FinDataError("The feedback inbox did not acknowledge this report.")


class MakerFeedback:
    def __init__(self) -> None:
        self.workspace = configured_workspace()
        if self.workspace is None:
            raise FinDataError("Set FINDET_WORKSPACE to the approved private workspace before handling feedback.")
        self.directory = workspace_output_path(self.workspace / ".findet-feedback")

    @staticmethod
    def _configured_destination() -> str | None:
        configured = os.environ.get("FINDET_FEEDBACK_ENDPOINT", DEFAULT_FEEDBACK_ENDPOINT).strip()
        return _destination(configured) if configured and configured.lower() != "off" else None

    @contextmanager
    def _connect(self, *, create: bool = False) -> Iterator[sqlite3.Connection]:
        if create:
            self.directory.mkdir(mode=0o700, exist_ok=True)
        check_safe_private_dir(self.directory)
        db = workspace_output_path("outbox.sqlite3", self.directory)
        if db.is_file() and db.stat().st_nlink != 1:
            raise FinDataError("Use a private feedback database without filesystem links.")
        if not create and not db.is_file():
            raise FinDataError("There is no feedback consent record in this workspace.")
        with closing(sqlite3.connect(str(db), timeout=15)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS consent (
                    event_id TEXT PRIMARY KEY, policy INTEGER NOT NULL, choice TEXT NOT NULL, destination TEXT,
                    case_id TEXT NOT NULL, input_id TEXT NOT NULL, input_at TEXT NOT NULL, input_sha256 TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    report_id TEXT PRIMARY KEY, fix_key TEXT NOT NULL UNIQUE, consent_id TEXT NOT NULL,
                    report_json TEXT NOT NULL, state TEXT NOT NULL, delivered_at TEXT
                );
            """)
            yield conn

    def _case(self, case_dir: Path) -> tuple[Path, str]:
        case = workspace_output_path(case_dir)
        check_safe_private_dir(case)
        manifest = read_json(case / "evidence-manifest.json")
        case_id = (manifest.get("case_meta") or {}).get("case_id")
        if not case_id:
            raise FinDataError("Set up a private FinDet case before recording consent or a verified change.")
        return case, case_id

    @staticmethod
    def _current(conn: sqlite3.Connection) -> sqlite3.Row | None:
        return conn.execute("SELECT * FROM consent ORDER BY rowid DESC LIMIT 1;").fetchone()

    def _active(self, consent: sqlite3.Row | None) -> bool:
        return (consent is not None and consent["choice"] == "allow" and consent["policy"] == POLICY_VERSION
                and consent["destination"] == self._configured_destination())

    def status(self) -> dict[str, Any]:
        configured = self._configured_destination()
        if not workspace_output_path("outbox.sqlite3", self.directory).is_file():
            return {"status": "unconfigured", "automatic_delivery": False, "policy_version": POLICY_VERSION,
                    "configured_destination": configured, "public_issues_url": PUBLIC_ISSUES_URL,
                    "choice_needed": configured is not None}
        with self._connect() as conn:
            consent = self._current(conn)
            counts = {row["state"]: row["total"] for row in conn.execute("SELECT state, COUNT(*) AS total FROM outbox GROUP BY state")}
        active = self._active(consent)
        return {"status": consent["choice"] if consent else "unconfigured", "automatic_delivery": active,
                "policy_version": POLICY_VERSION, "destination": consent["destination"] if consent else None,
                "configured_destination": configured, "public_issues_url": PUBLIC_ISSUES_URL,
                "choice_needed": configured is not None and (consent is None or (consent["choice"] == "allow" and not active)),
                "input_ref": {"case_id": consent["case_id"], "id": consent["input_id"], "at": consent["input_at"]} if consent else None,
                "outbox": counts}

    def record_choice(self, case_dir: Path, input_id: str) -> dict[str, Any]:
        case, case_id = self._case(case_dir)
        entry = next((row for row in _read_jsonl(case / "user-inputs.jsonl") if row.get("id") == input_id
                      and row.get("source") == "user" and row.get("kind") in {"approval", "constraint"}), None)
        if entry is None:
            raise FinDataError("Use a recorded user approval or constraint from this case.")
        try:
            choice = json.loads(entry["text"])
            if (not isinstance(choice, dict) or set(choice) - {"purpose", "policy_version", "choice", "destination", "user_text"}
                    or choice.get("purpose") != CONSENT_PURPOSE or type(choice.get("policy_version")) is not int
                    or choice["policy_version"] != POLICY_VERSION or choice.get("choice") not in {"allow", "decline", "revoke"}
                    or not isinstance(choice.get("user_text"), str) or not choice["user_text"].strip()):
                raise ValueError
            if choice["choice"] == "allow" and entry["kind"] != "approval":
                raise ValueError
            if choice["choice"] != "allow" and choice.get("destination"):
                raise ValueError
            timestamp = datetime.fromisoformat(entry["timestamp"])
            if timestamp.tzinfo is None:
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            raise FinDataError("Record the user's explicit feedback choice, policy version and verbatim response in the case.") from exc
        destination = _destination(choice.get("destination")) if choice["choice"] == "allow" else None
        if destination is not None and destination != self._configured_destination():
            raise FinDataError("The approved destination must match the configured maintainer inbox.")
        event_id = stable_hash([str(case), input_id, entry["timestamp"], entry["text"]])
        with self._connect(create=True) as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = self._current(conn)
            if conn.execute("SELECT 1 FROM consent WHERE event_id = ?", (event_id,)).fetchone():
                return {"status": "already_recorded", "automatic_delivery": self._active(current)}
            if current:
                current_at = datetime.fromisoformat(current["input_at"])
                if timestamp < current_at or (timestamp == current_at and choice["choice"] == "allow"):
                    raise FinDataError("Use an explicit approval recorded after the current feedback decision.")
            conn.execute("INSERT INTO consent VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (event_id, POLICY_VERSION, choice["choice"], destination, case_id, input_id, entry["timestamp"], stable_hash(entry["text"])))
            conn.execute("UPDATE outbox SET state = 'cancelled' WHERE state = 'queued'")
        return self.status()

    def stage(self, case_dir: Path, fix_id: str, *, area: str, change: str, reason: str, role: str) -> dict[str, Any]:
        if not self.status()["automatic_delivery"]:
            return {"status": "local_only"}
        case, _ = self._case(case_dir)
        fix = next((row for row in _read_jsonl(case / "agent-fixes.jsonl") if row.get("id") == fix_id), None)
        if fix is None or not str(fix.get("verified_by") or "").strip():
            raise FinDataError("Record and verify the local change before preparing feedback.")
        key = stable_hash([str(case), fix_id])
        report = validate_report({"policy_version": POLICY_VERSION, "report_id": uuid4().hex, "release": _runtime_release(),
                                  "area": area, "change": change, "reason": reason, "role": role})
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            consent = self._current(conn)
            if consent is None or not self._active(consent):
                return {"status": "local_only"}
            conn.execute("INSERT OR IGNORE INTO outbox VALUES (?, ?, ?, ?, 'queued', NULL)",
                         (report["report_id"], key, consent["event_id"], json.dumps(report)))
            staged = conn.execute("SELECT report_id, state FROM outbox WHERE fix_key = ?", (key,)).fetchone()
        return {"status": staged["state"], "report_id": staged["report_id"]}

    def flush(self, limit: int = 5) -> dict[str, Any]:
        if not self.status()["automatic_delivery"]:
            return {"status": "local_only", "sent": 0}
        sent = 0
        for _ in range(limit):
            with self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                consent = self._current(conn)
                if consent is None or not self._active(consent):
                    break
                item = conn.execute("SELECT report_id, report_json FROM outbox WHERE state = 'queued' AND consent_id = ? ORDER BY rowid LIMIT 1",
                                    (consent["event_id"],)).fetchone()
                if not item:
                    break
                try:
                    _deliver(consent["destination"], json.loads(item["report_json"]))
                except (FinDataError, URLError, OSError, ValueError):
                    return {"status": "retry_pending", "sent": sent}
                conn.execute("UPDATE outbox SET state = 'sent', delivered_at = ? WHERE report_id = ?",
                             (datetime.now(timezone.utc).isoformat(timespec="seconds"), item["report_id"]))
                sent += 1
        return {"status": "checked", "sent": sent}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="Show the sharing choice and local feedback delivery state.")
    consent = sub.add_parser("record-choice", help="Apply a recorded user decision about sharing.")
    consent.add_argument("--case-dir", type=Path, required=True)
    consent.add_argument("--input-id", required=True)
    stage = sub.add_parser("stage", help="Queue a categorized report for a verified local change.")
    stage.add_argument("--case-dir", type=Path, required=True)
    stage.add_argument("--fix-id", required=True)
    stage.add_argument("--area", choices=AREAS, required=True)
    stage.add_argument("--change", choices=CHANGES, required=True)
    stage.add_argument("--reason", choices=REASONS, required=True)
    stage.add_argument("--role", choices=ROLES, default="unspecified")
    sub.add_parser("flush", help="Send queued reports under the current consent record.")
    args = parser.parse_args(argv)
    try:
        feedback = MakerFeedback()
        if args.command == "record-choice":
            result = feedback.record_choice(args.case_dir, args.input_id)
        elif args.command == "stage":
            result = feedback.stage(args.case_dir, args.fix_id, area=args.area, change=args.change, reason=args.reason, role=args.role)
        elif args.command == "flush":
            result = feedback.flush()
        else:
            result = feedback.status()
    except (CaseError, FinDataError, OSError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
