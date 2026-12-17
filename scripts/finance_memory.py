"""Recall finance decisions across monthly cases without relying on a chat history."""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path
from typing import Any

from case_manager import CaseError, _check_non_accusatory, _read_jsonl, dir_lock
from finance_decisions import FinanceDecisions, evidence_status
from finance_department import ROLES
from finmath import FinDataError, atomic_write_text, configured_workspace, sha256_file, workspace_write_path
from jurisdictions import normalize_review_scope
from state_store import stable_hash

NOTES = ("observation", "proposal", "lesson", "outcome")
CHOICES = ("accepted", "declined", "deferred", "withdrawn", "preference")


def _topic(value: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9./_-]{0,119}", value):
        raise FinDataError("Use a stable lowercase topic, for example suppliers/trip-acceptance.")
    return value


def _freshness(event: dict[str, Any]) -> str:
    """Apply the same evidence checks to recalled history and pending decisions."""
    return evidence_status(event)


def _process_steps(args: argparse.Namespace, event: dict[str, Any]) -> None:
    if not getattr(args, "step", None):
        return
    if args.kind != "proposal" or not event["owner"] or not event["next_check"]:
        raise FinDataError("For process steps use a proposal with an owner and a way to check the outcome.")
    records = {source["evidence_id"] for source in event["evidence"]}
    steps = []
    for basis, text in args.step:
        if basis not in records and basis not in {"reported", "inferred", "control", "exception"}:
            raise FinDataError("Identify a linked evidence ID, reported step, inference, control or exception.")
        if not text.strip() or len(text) > 600 or not text.isprintable():
            raise FinDataError("Give each step a short single-line description.")
        _check_non_accusatory(text, "process step")
        steps.append({"basis": basis, "text": text.strip()})
    event["steps"] = steps


def _process_document(case: FinanceDecisions, topic: str, event: dict[str, Any]) -> Path:
    """Render from the same immutable proposal saved in company history."""
    labels = {"reported": "Reported", "inferred": "To verify", "control": "Proposed check",
              "exception": "If the check fails"}
    lines = ["Proposed process change · for review only", topic, case.case_id, "",
             event["text"], "", "Basis · " + event["basis"].replace("_", " "), "Owner · " + event["owner"], ""]
    for step in event["steps"]:
        key = step["basis"]
        lines.append(f"{labels.get(key, key)} · {step['text']}")
    for role, view in event.get("perspectives", {}).items():
        lines.append(f"\n{ROLES[role].title} · {view}")
    lines.extend(["", "How to tell if it worked", event["next_check"]])
    for record in event["evidence"]:
        lines.append(f"\n{record['evidence_id']} · {Path(record['source_file']).name} · SHA256 {record['sha256']}")
    content = "\n".join(lines) + "\n"
    path = workspace_write_path(case.case / "working" / f"process-{stable_hash(content)[:24]}.txt", within=case.case)
    if path.exists():
        if not path.is_file() or path.stat().st_nlink != 1 or path.read_text(encoding="utf-8") != content:
            raise FinDataError("The proposal file changed. Preserve that edit before preparing another copy.")
    else:
        atomic_write_text(path, content)
    return path


def _note(case: FinanceDecisions, args: argparse.Namespace) -> dict[str, Any]:
    if not args.text.strip() or len(args.text) > 3000:
        raise FinDataError("Supply a short description of the financial consequence or decision.")
    _check_non_accusatory(args.text, "finance note")
    event = {"kind": args.kind, "text": args.text.strip(), "owner": args.owner.strip(),
             "next_check": args.next_check.strip(), "evidence": case.evidence(args.evidence_id)}
    if args.kind in ("observation", "outcome") and not event["evidence"]:
        raise FinDataError("Link at least one registered source to an observation or outcome.")
    if args.kind == "proposal":
        if args.basis == "case_evidence" and not event["evidence"]:
            raise FinDataError("Link a registered source for a case-based proposal.")
        event["basis"] = args.basis or ("case_evidence" if event["evidence"] else "hypothesis")
        if args.perspective:
            views = {}
            for role, view in args.perspective:
                if role not in ROLES or role in views or not view.strip() or len(view) > 600:
                    raise FinDataError("Give one short view per distinct role in the finance catalog.")
                _check_non_accusatory(view, "department view")
                views[role] = view.strip()
            event["perspectives"] = views
    elif getattr(args, "basis", None) or getattr(args, "perspective", None):
        raise FinDataError("Record practice guidance and role perspectives as a proposal.")
    if args.kind == "accepted" and (not event["owner"] or not args.effective):
        raise FinDataError("Confirm who owns the change and when it takes effect.")
    if args.kind == "withdrawn" and not args.effective:
        raise FinDataError("Confirm when the withdrawal takes effect.")
    for key in ("effective", "expires", "review_on"):
        value = getattr(args, key)
        if value:
            event[key] = date.fromisoformat(value).isoformat()
    if args.expires and (not args.effective or event["expires"] < event["effective"]):
        raise FinDataError("Choose an expiry on or after the effective date.")
    _process_steps(args, event)
    return event


def _preview(row: dict[str, Any]) -> dict[str, Any]:
    """Provide a locator and status without exposing full notes, paths or approval contents."""
    if "event" not in row:
        return {**{k: row[k] for k in ("case_id", "gap_id", "period", "remediation_status")},
                "process_name": row["process_name"][:100], "has_sop_notes": bool(row["sop_notes"])}
    event = row["event"]
    return {**{k: v for k, v in row.items() if k != "event"},
            "kind": event["kind"], "summary": event["text"][:180],
            "basis": event.get("basis"), "roles": list(event.get("perspectives", {})),
            **({"process_steps": len(event["steps"])} if event.get("steps") else {}),
            "source_count": len(event.get("evidence", []))}


def _locate_proposal(row: dict[str, Any], brief: bool) -> None:
    origin = row.pop("document_case", None)
    event = row["event"]
    if not event.get("document"):
        return
    row["document_status"] = "review_required"
    if not origin or not configured_workspace():
        return
    try:
        case = workspace_write_path(origin)
        path = workspace_write_path(case / event["document"], within=case / "working")
        if (path.is_file() and path.stat().st_nlink == 1 and path.stat().st_size <= 1024 * 1024
                and sha256_file(path) == event.get("document_sha256")):
            row["document_status"] = "unchanged"
            if not brief:
                row["document_file"] = str(path)
    except (OSError, FinDataError):
        return


def _review(case: FinanceDecisions, scope: dict[str, str], args: argparse.Namespace) -> dict[str, Any]:
    topic = _topic(args.topic) if args.topic else ""
    if args.controls and (topic or args.related or args.as_of):
        raise FinDataError("Browse controls by case period and optional search, separately from a topic or as-of decision.")
    if not 1 <= args.limit <= 100 or args.offset < 0:
        raise FinDataError("Choose 1–100 records and a nonnegative offset.")
    rows = [] if args.controls else case.store.recall(
        case.company, scope, topic=topic, search=args.search, limit=args.limit, offset=args.offset)
    as_of = date.fromisoformat(args.as_of) if args.as_of else case.month_end
    if as_of.strftime("%Y-%m") != scope["period"]:
        raise FinDataError("Use a date inside this case period.")
    for row in rows:
        event = row["event"]
        _locate_proposal(row, args.brief)
        row["source_status"] = _freshness(event)
        row["review_due"] = bool(event.get("review_on") and event["review_on"] <= as_of.isoformat())
        row["revalidate"] = (row["review_due"] or row["source_status"] in {"stale", "recheck_access"}
                             or row.get("document_status") == "review_required")
    result: dict[str, Any] = {"scope": scope, "as_of": as_of.isoformat(), "history": rows,
                              "execution_authorized": False}
    if args.related:
        if not topic or args.search or args.offset:
            raise FinDataError("Look up related evidence using an exact topic without search or offset.")
        links = []
        for row in case.store.related_history(case.company, scope, topic, args.limit):
            before, after = row["from_evidence"], row["evidence"]
            links.append({
                "topic": row["topic"], "period": row["period"], "basis": "same_recorded_file_hash",
                "sha256": before["sha256"],
                "from": {"case_id": row["from_case"], "revision": row["from_revision"], "evidence_id": before["evidence_id"]},
                "to": {"case_id": row["case_id"], "revision": row["revision"], "evidence_id": after["evidence_id"]},
                "source_status": _freshness({"evidence": [before, after]}),
            })
        result["related_topics"] = links
        result["link_limit"] = "Shared file content only. Check the rows, dates and terms before linking transactions."
    if args.controls or (args.search and not topic):
        controls = case.store.historical_controls(case.company, scope, args.search, args.limit + 1, args.offset)
        result["matching_controls"] = controls[:args.limit]
        if len(controls) > args.limit:
            result["next_control_offset"] = args.offset + args.limit
    if topic:
        # A later proposal, rejection or lesson cannot silently change an adopted rule.
        decisions = case.store.applicable_history(case.company, scope, topic, as_of.isoformat())
        if decisions:
            event = decisions["event"]
            source = _freshness(event)
            expired = bool(event.get("expires") and event["expires"] < as_of.isoformat())
            due = bool(event.get("review_on") and event["review_on"] <= as_of.isoformat())
            status = ("withdrawn" if event["kind"] == "withdrawn" else "expired" if expired else
                      "revalidate" if due or source in {"stale", "recheck_access"} else "accepted")
            result["owner_baseline"] = {**decisions, "status": status, "source_status": source}
    if args.brief:
        result["preview_only"] = True
        for field in ("history", "matching_controls"):
            if field in result:
                result[field] = [_preview(row) for row in result[field]]
        if "owner_baseline" in result:
            result["owner_baseline"] = _preview(result["owner_baseline"])
    return result


def run(args: argparse.Namespace) -> dict[str, Any]:
    case = FinanceDecisions(args.case_dir, read_only=args.command in {"recall", "versions"})
    scope = normalize_review_scope(case.manifest["case_meta"]["review_scope"])
    if args.command == "versions":
        if case.store.schema_version() < (8 if args.company_settings else 11):
            raise FinDataError("Back up the company store and resume the case with write access to enable version history.")
        if args.unscoped:
            if args.company_settings or scope.get("registration_id"):
                raise FinDataError("Inspect older unscoped figures from a company case without a filing registration.")
            scope = {**scope, "jurisdiction": ""}
        return {"scope": {"company_id": case.company} if args.company_settings else scope,
                **({"limitation": "Jurisdiction and registration were not recorded. Rebuild the scoped brief before use."}
                   if args.unscoped else {}),
                "items": case.store.versions(case.company, scope, args.metric, args.limit, args.offset),
                "execution_authorized": False}
    if args.command == "recall":
        if case.store.schema_version() < 7:
            raise FinDataError("This company store predates revision history. Back up and resume it with write access first.")
        return _review(case, scope, args)
    with dir_lock(case.case):
        if args.command == "confirm":
            source = next((e for e in _read_jsonl(case.case / "user-inputs.jsonl")
                           if e.get("id") == args.approval_ref and e.get("kind") == "approval"
                           and e.get("source") == "user"), None)
            if not source:
                raise FinDataError("Use the owner's recorded response in this case.")
            proposal = json.loads(source["text"])
            if not isinstance(proposal, dict) or not isinstance(proposal.get("event"), dict):
                raise FinDataError("Use the exact prepared decision.")
            raw = proposal["event"]
            topic = _topic(proposal["topic"])
            if raw.get("kind") not in CHOICES or topic.startswith("gap/"):
                raise FinDataError("Choose an owner decision.")
            fields = argparse.Namespace(**{k: raw.get(k, "") for k in
                                        ("kind", "text", "owner", "next_check", "effective", "expires", "review_on")})
            fields.evidence_id = [row["evidence_id"] for row in raw["evidence"]]
            event = _note(case, fields)
            expected = proposal["previous_revision"]
            if type(expected) is not int or proposal != _payload(case, scope, topic, event, expected):
                raise FinDataError("The case, evidence or decision changed. Prepare it again.")
            event["approval_ref"] = args.approval_ref
            event["confirmed_at"] = source["timestamp"]
        else:
            topic = _topic(args.topic)
            if topic.startswith("gap/"):
                raise FinDataError("Use a separate topic for your decision. Gap history is maintained by case sync.")
            event = _note(case, args)
            prior = case.store.recall(case.company, scope, topic=topic, limit=1)
            expected = prior[0]["revision"] if prior else 0
            if args.command == "prepare":
                return _payload(case, scope, topic, event, expected)
        if event.get("steps"):
            document = _process_document(case, topic, event)
            event["document"] = document.relative_to(case.case).as_posix()
            event["document_sha256"] = sha256_file(document)
        version = case.store.remember(case.company, case.case_id, scope, topic, event, expected=expected)
        return {"topic": topic, "revision": version, "kind": event["kind"], "execution_authorized": False,
                **({"document": str(case.case / event["document"])} if "document" in event else {})}


def _payload(case: FinanceDecisions, scope: dict[str, str], topic: str, event: dict[str, Any],
             previous: int) -> dict[str, Any]:
    return {"operation": "record_finance_decision", "company": case.company, "case": case.case_id,
            "scope": scope, "topic": topic, "event": event, "previous_revision": previous}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("recall", "versions", "note", "prepare", "confirm"):
        p = sub.add_parser(command)
        p.add_argument("--case-dir", type=Path, required=True)
        if command == "versions":
            select = p.add_mutually_exclusive_group(required=True)
            select.add_argument("--company-settings", action="store_true")
            select.add_argument("--metric")
            p.add_argument("--unscoped", action="store_true", help="Inspect older metric history without jurisdiction evidence.")
            p.add_argument("--limit", type=int, default=10)
            p.add_argument("--offset", type=int, default=0)
            continue
        if command == "confirm":
            p.add_argument("--approval-ref", required=True)
            continue
        p.add_argument("--topic", required=command != "recall", default="")
        if command == "recall":
            p.add_argument("--search", default="")
            p.add_argument("--controls", action="store_true", help="Page through scoped controls including closed items and SOP notes.")
            p.add_argument("--brief", action="store_true", help="Return short locators. Read the full record before relying on it.")
            p.add_argument("--related", action="store_true", help="Find other topics citing the same evidence file.")
            p.add_argument("--limit", type=int, default=10)
            p.add_argument("--offset", type=int, default=0)
            p.add_argument("--as-of", default="")
            continue
        p.add_argument("--kind", choices=NOTES if command == "note" else CHOICES, required=True)
        if command == "note":
            p.add_argument("--basis", choices=("practice", "hypothesis", "case_evidence"))
            p.add_argument("--perspective", nargs=2, action="append", metavar=("ROLE", "VIEW"))
            p.add_argument("--step", nargs=2, action="append", metavar=("BASIS", "TEXT"),
                           help="Build a private process proposal in order. Use a linked evidence ID, reported, inferred, control or exception.")
        p.add_argument("--text", required=True)
        for field in ("owner", "next-check", "effective", "expires", "review-on"):
            p.add_argument("--" + field, default="")
        p.add_argument("--evidence-id", action="append", default=[])
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False))
    except (CaseError, FinDataError, ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
