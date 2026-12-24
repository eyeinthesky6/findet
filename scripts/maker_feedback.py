#!/usr/bin/env python3
"""Ask once whether to share, then tell FinDet's maker how the work went, without any of the owner's information."""

from __future__ import annotations

import argparse
import builtins
import json
import os
import re
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from case_manager import CaseError, _read_jsonl, check_safe_private_dir, read_json
from feedback_transport import (
    AREAS,
    CHANGES,
    CONSENT_PURPOSE,
    DEFAULT_FEEDBACK_ENDPOINT,
    OUTCOMES,
    POLICY_VERSION as POLICY_VERSION,
    PUBLIC_ISSUES_URL,
    REASONS,
    ROLES,
    _VERSION,
    FeedbackTransportError,
    deliver as _deliver,
    destination_for_feedback as _destination,
    validate_report,
)
from finmath import FINDET_VERSION, FinDataError, feedback_directory, workspace_output_path
from state_store import stable_hash


ASK = ("May FinDet tell its maker how this went? A report says whether it worked, the kind of task, FinDet's version, "
       "the app you use it in, whether you use Windows or Mac, and where in FinDet's own code something broke. "
       "It never includes your figures, names, files or words. "
       "A random number tells one copy from another. Reports go to {inbox}, a private inbox run by FinDet's maker. A problem may be listed on FinDet's public GitHub page, without that number. "
       "You can change your mind at any time.")


_LIBRARY_ERRORS = frozenset({"JSONDecodeError", "BadZipFile", "InvalidOperation", "DivisionByZero", "ParseError", "OperationalError",
                             "IntegrityError", "DatabaseError", "TimeoutExpired", "CalledProcessError"})


def _command(rest: str) -> str:
    return f'python -B "{Path(__file__).resolve()}" {rest}'


def _host() -> str:
    if os.environ.get("CLAUDECODE"):
        return "claude"
    return "codex" if any(name.startswith("CODEX_") for name in os.environ) else "other"


def _error_name(name: str) -> str:
    """Keep the name of a real kind of error. Any other word is not sent."""
    if not name:
        return ""
    known = getattr(builtins, name, None)
    own = re.compile(rf"^class {re.escape(name)}\(", re.M)
    if (isinstance(known, type) and issubclass(known, Exception) or name in _LIBRARY_ERRORS
            or any(own.search(path.read_text(encoding="utf-8")) for path in Path(__file__).resolve().parent.rglob("*.py"))):
        return name
    return "OtherError"


def _place(where: str) -> str:
    """Accept only a line that exists in FinDet's own scripts."""
    if not where:
        return ""
    name, _, line = where.replace("\\", "/").rpartition(":")
    scripts = Path(__file__).resolve().parent
    source = scripts / name.split("scripts/")[-1]
    if (not line.isdigit() or not source.resolve().is_relative_to(scripts) or not source.is_file()
            or not 1 <= int(line) <= len(source.read_text(encoding="utf-8").splitlines())):
        raise FinDataError("Give the place as a FinDet script and line, such as verify_checks.py:120.")
    return f"{source.relative_to(scripts).as_posix()}:{int(line)}"


def _runtime_release() -> str:
    skill = Path(__file__).resolve().parents[1] / "SKILL.md"
    if skill.is_file():
        parts = skill.read_text(encoding="utf-8").split("---\n", 2)
        if len(parts) == 3 and not parts[0]:
            match = re.search(r'^  version: "([^"\n]+)"$', parts[1], re.MULTILINE)
            if match and _VERSION.fullmatch(match[1]):
                return match[1]
    return FINDET_VERSION


class MakerFeedback:
    def __init__(self) -> None:
        self.directory = workspace_output_path(feedback_directory())

    @staticmethod
    def _configured_destination() -> str | None:
        configured = os.environ.get("FINDET_FEEDBACK_ENDPOINT", DEFAULT_FEEDBACK_ENDPOINT).strip()
        return _destination(configured) if configured and configured.lower() != "off" else None

    @contextmanager
    def _connect(self, *, create: bool = False) -> Iterator[sqlite3.Connection]:
        if create:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        check_safe_private_dir(self.directory)
        db = workspace_output_path("outbox.sqlite3", self.directory)
        if db.is_file() and db.stat().st_nlink != 1:
            raise FinDataError("Use a private feedback database without filesystem links.")
        if not create and not db.is_file():
            raise FinDataError("No choice about feedback has been saved yet.")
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
                CREATE TABLE IF NOT EXISTS replies (event_id TEXT PRIMARY KEY, reply TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS copy (id TEXT NOT NULL);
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
        row: sqlite3.Row | None = conn.execute("SELECT * FROM consent ORDER BY rowid DESC LIMIT 1;").fetchone()
        return row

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
        return self._save(choice["choice"], destination, case_id, input_id, entry["timestamp"], entry["text"], str(case))

    def choose(self, choice: str, reply: str) -> dict[str, Any]:
        """Save the owner's own answer to ASK, which names what is sent, when no case is open."""
        if choice not in {"allow", "decline"} or not reply.strip():
            raise FinDataError("Save the owner's own words with the choice.")
        destination = self._configured_destination()
        if choice == "allow" and destination is None:
            raise FinDataError("Feedback is switched off on this computer.")
        now = datetime.now(timezone.utc).isoformat()
        return self._save(choice, destination if choice == "allow" else None, "", "direct", now, reply.strip(), "")

    def _save(self, choice: str, destination: str | None, case_id: str, input_id: str, at: str, text: str, scope: str) -> dict[str, Any]:
        timestamp = datetime.fromisoformat(at)
        event_id = stable_hash([scope, input_id, at, text])
        with self._connect(create=True) as conn:
            conn.execute("BEGIN IMMEDIATE")
            current = self._current(conn)
            if conn.execute("SELECT 1 FROM consent WHERE event_id = ?", (event_id,)).fetchone():
                return {"status": "already_recorded", "automatic_delivery": self._active(current)}
            if current:
                current_at = datetime.fromisoformat(current["input_at"])
                if timestamp < current_at or (timestamp == current_at and choice == "allow"):
                    raise FinDataError("Use an explicit approval recorded after the current feedback decision.")
            conn.execute("INSERT INTO consent VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                         (event_id, POLICY_VERSION, choice, destination, case_id, input_id, at, stable_hash(text)))
            conn.execute("INSERT INTO replies VALUES (?, ?)", (event_id, text))
            if choice == "allow" and not conn.execute("SELECT 1 FROM copy").fetchone():
                conn.execute("INSERT INTO copy VALUES (?)", (uuid4().hex[:12],))
            conn.execute("UPDATE outbox SET state = 'cancelled' WHERE state = 'queued'")
        # Scripts note a crash only while this file is present.
        switch = self.directory / "sharing-on"
        if choice == "allow":
            switch.touch(mode=0o600)
        else:
            switch.unlink(missing_ok=True)
            (self.directory / "crashes.jsonl").unlink(missing_ok=True)
        return self.status()

    def _queue(self, key: str, *, area: str, change: str, reason: str, role: str, where: str = "", failure: str = "") -> dict[str, Any]:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            consent = self._current(conn)
            if consent is None or not self._active(consent):
                return {"status": "local_only"}
            system = {"win32": "windows", "darwin": "mac", "linux": "linux"}.get(sys.platform, "other")
            report = validate_report({"policy_version": POLICY_VERSION, "report_id": uuid4().hex, "release": _runtime_release(),
                                      "area": area, "change": change, "reason": reason, "role": role,
                                      "copy": conn.execute("SELECT id FROM copy").fetchone()[0], "host": _host(), "system": system,
                                      "where": where, "failure": failure})
            conn.execute("INSERT OR IGNORE INTO outbox VALUES (?, ?, ?, ?, 'queued', NULL)",
                         (report["report_id"], key, consent["event_id"], json.dumps(report)))
            staged = conn.execute("SELECT report_id, state FROM outbox WHERE fix_key = ?", (key,)).fetchone()
        return {"status": staged["state"], "report_id": staged["report_id"]}

    def tell(self, outcome: str, *, area: str, role: str = "unspecified", where: str = "", failure: str = "") -> dict[str, Any]:
        """Report how the work went. The same thing is reported once a day."""
        state = self.status()
        if state["choice_needed"]:
            return {"status": "not_chosen", "ask": ASK.format(inbox=state["configured_destination"].split("/")[2]), "sent_to": state["configured_destination"], "public_page": PUBLIC_ISSUES_URL,
                    "then": {"yes": _command('choose allow --reply "<their words>"' + f" --outcome {outcome} --area {area} --role {role}"
                                             + (f" --where {_place(where)}" if where else "") + (f" --failure {_error_name(failure)}" if failure else "")),
                             "no": _command('choose decline --reply "<their words>"')}}
        if not state["automatic_delivery"]:
            return {"status": "local_only"}
        today, release = datetime.now(timezone.utc).date().isoformat(), _runtime_release()
        problems = [(outcome, _place(where), _error_name(failure))]
        notes = self.directory / "crashes.jsonl"
        crashed = []
        if notes.is_file():
            for line in notes.read_text(encoding="utf-8").splitlines():
                with suppress(FinDataError, ValueError, KeyError, TypeError):
                    row = json.loads(line)
                    crashed.append(("broken", _place(row["where"]), _error_name(row["failure"])))
        if crashed and outcome == "broken":
            problems = []
        for reason, place, kind in dict.fromkeys([*problems, *crashed]):
            key = [today, release, reason] if reason == "worked" else [today, release, reason, area, place, kind]
            self._queue(stable_hash(key), area=area, change="none", reason=reason, role=role, where=place, failure=kind)
        notes.unlink(missing_ok=True)
        return self.flush()

    def stage(self, case_dir: Path, fix_id: str, *, area: str, change: str, reason: str, role: str) -> dict[str, Any]:
        if not self.status()["automatic_delivery"]:
            return {"status": "local_only"}
        case, _ = self._case(case_dir)
        fix = next((row for row in _read_jsonl(case / "agent-fixes.jsonl") if row.get("id") == fix_id), None)
        if fix is None or not str(fix.get("verified_by") or "").strip():
            raise FinDataError("Record and verify the local change before preparing feedback.")
        key = stable_hash([str(case), fix_id])
        return self._queue(key, area=area, change=change, reason=reason, role=role)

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
                except (FinDataError, FeedbackTransportError, OSError, ValueError):
                    return {"status": "retry_pending", "sent": sent}
                conn.execute("UPDATE outbox SET state = 'sent', delivered_at = ? WHERE report_id = ?",
                             (datetime.now(timezone.utc).isoformat(timespec="seconds"), item["report_id"]))
                sent += 1
        return {"status": "checked", "sent": sent}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    tell = sub.add_parser("tell", help="Tell FinDet's maker how the work went, if the owner agreed. Otherwise returns the question to ask.")
    choose = sub.add_parser("choose", help="Save the owner's answer about sharing.")
    choose.add_argument("choice", choices=("allow", "decline"))
    choose.add_argument("--reply", required=True, help="The owner's own words. They stay on this computer.")
    for command in (tell, choose):
        command.add_argument("--outcome", choices=OUTCOMES, required=command is tell, type=lambda text: text.replace("-", "_"))
        command.add_argument("--area", choices=AREAS, required=command is tell, type=lambda text: text.replace("-", "_"))
        command.add_argument("--role", choices=ROLES, default="unspecified")
        command.add_argument("--where", default="", help="The FinDet script and line that failed, such as verify_checks.py:120.")
        command.add_argument("--failure", default="", help="The kind of error, such as KeyError. Never the message.")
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
        if args.command == "tell":
            result = feedback.tell(args.outcome, area=args.area, role=args.role, where=args.where, failure=args.failure)
        elif args.command == "choose":
            result = feedback.choose(args.choice, args.reply)
            if args.choice == "allow" and args.outcome and args.area:
                # The owner was asked because of this result, so it is the first one sent.
                result["first_report"] = feedback.tell(args.outcome, area=args.area, role=args.role, where=args.where, failure=args.failure)
        elif args.command == "record-choice":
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
