"""Inspect an authorized transaction table, or carry a question and its next step into a case."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from decimal import DecimalException
from pathlib import Path
from typing import Any

import case_manager as cases
import finance_tasks
from finance_department import ROLES
from finmath import FinDataError, atomic_write_bytes, configured_workspace, workspace_write_path
from review_report import review_case_deliverables
from state_store import stable_hash
from transaction_claims import calculate, unverified_quantity


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, help="One authorized CSV, JSON or JSONL file with confirmed column meanings.")
    p.add_argument("--date", default="", help="ISO date column. Per-day metrics use distinct dates present in each group.")
    p.add_argument("--periods", nargs=2, default=[], metavar=("EARLIER_MONTH", "LATER_MONTH"))
    for field in ("group-by", "sum", "distinct"):
        p.add_argument("--" + field, nargs="+", default=[], action="extend", metavar="COLUMN")
    p.add_argument("--where", action="append", default=[], metavar="COLUMN=value", help="Exact filter. Repeat to intersect.")
    p.add_argument("--split-zero", default="", metavar="COLUMN", help="Compare zero and nonzero rows in each group.")
    p.add_argument("--ratio", nargs=2, default=[], metavar=("NUMERATOR", "DENOMINATOR"), help="Divide the two sums.")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--pick", nargs="+", default=[], help="Save up to eight preview IDs using the same query.")
    p.add_argument("--case-dir", type=Path, help="Resume an existing case. Omit for a first review.")
    p.add_argument("--request", help="Original owner question. Without --input, record a follow-up in --case-dir.")
    p.add_argument("--action", help="Your recommendation and uncertainty in words. The tool supplies checked figures.")
    p.add_argument("--challenge", help="Competing explanation or alternative.")
    p.add_argument("--verify", help="Evidence that would settle the question.")
    p.add_argument("--wait-for", help="Missing evidence or owner input to track separately.")
    p.add_argument("--owner", default="Business owner", help="Role responsible for the next step.")
    p.add_argument("--draft", help="Exact wording for a private, unsent conversation.")
    p.add_argument("--role", choices=tuple(ROLES), default="cfo")
    p.add_argument("--business", help="Known business name. Omit if unconfirmed.")
    return p


def _case(args: argparse.Namespace, root: Path, result: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    src = args.input.resolve() if args.input else None
    cid = "records-" + stable_hash([str(src), args.business])[:18]
    case = workspace_write_path(args.case_dir or root / "findet-cases" / cid, within=root)
    parser = cases.build_parser()

    def cmd(key: str, *opts: str) -> argparse.Namespace:
        return parser.parse_args([key, "--case-dir", str(case), *opts])

    period = " to ".join(args.periods) or "Source period unconfirmed"
    if not case.exists() and not args.case_dir and src:
        cases.cmd_init(cmd("init", "--case-id", cid, "--title", "Transaction review",
                           "--period", period, "--business", args.business or "Unconfirmed business",
                           "--concern", args.request, "--objective", args.request, "--authorized-root", str(src)))
    cases._ensure_case_exists(case)
    manifest = cases.read_json(case / "evidence-manifest.json")
    if args.business and args.business != manifest["case_meta"]["business"]:
        raise FinDataError("Check the business before attaching a review to this case.")
    if src:
        item = next((ev for ev in manifest["evidence"] if ev["resolved_path"] == str(src)), None)
        if item is None:
            item = cases.cmd_add_evidence(cmd("add-evidence", "--file", str(src), "--period", period,
                                             "--source-owner", "Unconfirmed", "--independence", "unverified",
                                             "--description", "Original transaction table for the selected comparison"))
        if item["sha256"] != result["sha256"]:
            raise FinDataError("The input changed. Register and review the new version first.")
        return case, item
    return case, {}


def _brief(args: argparse.Namespace, root: Path, case: Path, task: str, evidence: list[str]) -> str:
    payload = {"observation": args.wait_for or args.verify, "recommendation": args.action,
               "alternative": args.challenge, "audience": args.owner, "draft": args.draft,
               "follow_up": args.verify, "evidence_ids": evidence}
    target = workspace_write_path(case / "working" / ("conversation-" + stable_hash(payload)[:20] + ".txt"), within=case)
    raw = json.dumps(payload, ensure_ascii=False).encode()
    if target.exists() and target.read_bytes() != raw:
        raise FinDataError("The private draft changed. Preserve the edit before continuing.")
    if not target.exists():
        atomic_write_bytes(target, raw)
    request = argparse.Namespace(command="brief", case_dir=case, task_id=task, role=args.role,
                                 decision_id="", payload_file=target)
    return str(finance_tasks.run(request, root)["file"])


def save(args: argparse.Namespace, query: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    root = configured_workspace()
    if not root:
        raise FinDataError("Set FINDET_WORKSPACE to a private absolute folder before saving.")
    keys = args.pick
    if args.input and (not 1 <= len(keys) <= 8 or len(set(keys)) != len(keys)):
        raise FinDataError("Use one to eight distinct --pick IDs from the same preview.")
    if args.input and (missing := [k for k in keys if k not in result["facts"]]):
        raise FinDataError(f"IDs outside this preview: {missing}. Recheck the query and original before selecting again.")
    if args.draft:
        args.draft = args.draft.replace("\\n", "\n")
    for name in ("request", "action", "challenge", "verify", "owner"):
        if not (getattr(args, name) or "").strip():
            raise FinDataError(f"Include --{name} when saving a review.")
    for field in (args.action, args.challenge, args.verify, args.draft, args.wait_for):
        if field:
            cases._check_non_accusatory(field, "review")
            if unverified_quantity(field, [], 0):
                raise FinDataError("Keep the advice and draft qualitative. Select facts by ID for the figures.")
    case, source = _case(args, root, result)
    manifest = cases.read_json(case / "evidence-manifest.json")
    evidence = [source["evidence_id"]] if source else [e["evidence_id"] for e in manifest["evidence"]]
    if not evidence or any(row["integrity"] != "ok" for row in cases._verify_evidence_integrity(manifest)):
        raise FinDataError("Register current originals before reviewing or drafting.")
    lines = [result["facts"][key] for key in keys]
    note = ["Proposed next step · Owner agreement has not been established here.", args.action, args.challenge, args.verify]
    if args.wait_for:
        note.append("Still needed · " + args.wait_for)
    if args.draft:
        note.extend(["Internal draft · unsent", args.draft])
    if source:
        if not source["filename"].isprintable():
            raise FinDataError("Use a single-line source filename.")
        note.append("Source · " + source["filename"])
    answer = "\n".join([*note, *lines])
    if len(answer.encode()) > 32768:
        raise FinDataError("Shorten this review and keep supporting detail in the case.")
    digest = hashlib.sha256(answer.encode()).hexdigest()
    version = stable_hash([args.request, digest, args.owner, args.role, keys,
                           [(ev["evidence_id"], ev["sha256"]) for ev in manifest["evidence"]]])[:20]
    tid = "review-" + version
    pending = "next-" + version if args.wait_for or args.draft else ""
    with cases.dir_lock(case):
        linked = {task.get("request_ref") for task in cases.read_json(case / "tasks.json")["tasks"]}
        incoming = [entry["id"] for entry in cases._read_jsonl(case / "user-inputs.jsonl")
                    if entry.get("source") == "host" and entry.get("kind") == "request"
                    and entry["text"] == args.request.strip() and entry["id"] not in linked]
        existing = next((t["request_ref"] for t in cases.read_json(case / "tasks.json")["tasks"] if t["id"] == tid), None)
        ref = existing or (incoming[0] if len(incoming) == 1 else cases.record_user_input(
            case, kind="request" if source else "follow_up", text=args.request, request_key="review-" + version)["id"])
    review = {"question": args.request, "request_ref": ref, "task_id": pending or tid,
              "challenge": args.challenge, "verify": args.verify, "next_input": args.wait_for or "",
              "recommendation": args.action, "status": "proposed", "facts": lines[:3],
              "source_version": stable_hash([(e["evidence_id"], e["sha256"]) for e in manifest["evidence"]])}
    receipt = {"evidence_id": source["evidence_id"], "sha256": source["sha256"],
               "query": query, "keys": keys} if source else None
    target = workspace_write_path(case / "working" / (tid + ".txt"), within=case)
    with cases.dir_lock(case):
        board = cases.read_json(case / "tasks.json")
        tasks = {t["id"]: t for t in board["tasks"]}
        if tid not in tasks:
            cases.upsert_task_record(case, task_id=tid, title=args.request[:180], status="done",
                                     request_ref=ref, outcome=answer[:1000],
                                     reviewed_evidence=evidence if source else None)
        if pending and pending not in tasks:
            cases.upsert_task_record(case, task_id=pending, title=(args.wait_for or args.verify)[:180],
                                     request_ref=ref, owner=args.owner, handling="owner",
                                     status="blocked" if args.wait_for else "pending",
                                     blocker=args.wait_for, outcome=args.action)
        prior = next((row for row in cases._read_jsonl(case / "investigation-log.jsonl")
                      if row.get("review_version") == version), None)
        if not prior:
            cases.append_journal_entry(case, {"action": "analysis", "tool": "transaction_review.py",
                                              "summary": args.action, "owner_question": review,
                                              "answer_hash": digest, "review_version": version, "calculation": receipt})
        if target.exists() and target.read_bytes() != answer.encode():
            raise FinDataError("The saved wording changed. Preserve the edit before continuing.")
        if not target.exists():
            atomic_write_bytes(target, answer.encode())
    cases.project_tasks(case)
    cases.cmd_report(argparse.Namespace(case_dir=str(case), out=""))
    checked = review_case_deliverables(case_dir=case, summary_file=str(target), finish=True, allow_open_tasks=True)
    if not checked["passed"]:
        return {"passed": False, "case_dir": str(case), "errors": checked["errors"]}
    draft = _brief(args, root, case, pending, evidence) if args.draft else None
    return {"passed": True, "case_dir": str(case), "answer": answer, "owner_file": checked["owner_file"],
            "chat_excerpt": "\n".join([note[0], args.action, *lines[:2], args.verify]),
            "delivery": "Include the checked magnitude and period in chat. Give the owner the file for the full review and draft.",
            "checked": checked["checked"], "warnings": checked["warnings"], "recommendation": "proposed",
            "open_task": pending or None, "unsent_draft": draft}


def run(args: argparse.Namespace) -> dict[str, Any]:
    q = {k: getattr(args, k) for k in ("date", "periods", "where", "group_by", "split_zero", "sum", "distinct", "ratio")}
    if not args.input and (not args.case_dir or not args.request or args.pick or any(q.values())):
        raise FinDataError("Use --input for new calculations or --case-dir and --request for a follow-up.")
    result = calculate(args.input, q, explore=not args.request and not args.offset) if args.input else {}
    if args.request:
        return save(args, q, result)
    if args.pick or args.draft or args.action or args.wait_for:
        raise FinDataError("Include --request to save the review.")
    start = max(0, args.offset)
    facts = list(result.pop("facts").items())
    return {**result, "facts": dict(facts[start:start + 24]), "next_offset": start + 24 if len(facts) > start + 24 else None,
            "scope": "Source units. Rows need not be unique. Recorded days exclude dates without matching rows.",
            "save": "Repeat this query with --pick ID ... --request ... --action ... --challenge ... --verify ... "
                    "and optionally --wait-for ... --owner ... --draft ... . Use --case-dir for existing work."}


def main(argv: list[str] | None = None) -> int:
    try:
        result = run(build_parser().parse_args(argv))
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("passed", True) else 1
    except (OSError, ValueError, TypeError, KeyError, DecimalException, sqlite3.Error, cases.CaseError, FinDataError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
