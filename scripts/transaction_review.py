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
import finance_review
import finance_tasks
from finance_department import ROLES
from finmath import FinDataError, atomic_write_bytes, configured_workspace, workspace_write_path
from review_report import review_case_deliverables
from state_store import stable_hash
from transaction_claims import calculate, fact_scope, reusable_facts, tie_cells, unverified_quantity
from workspace_memory import case_directory, default_cases


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, help="One authorized CSV, JSON or JSONL file with confirmed column meanings.")
    p.add_argument("--tie", action="append", help="Compare signed CSV cells, e.g. C9=C2+C3-C4. No literal numbers or repeated cells within one equation. Repeat for other checks.")
    p.add_argument("--roll-forward", nargs="+", metavar="COLUMN", help="Check cumulative amounts. Use column letters for activity, cumulative and key(s), e.g. C D A B. Oldest file first.")
    p.add_argument("--also", action="append", type=Path, default=[], help="Next CSV for --tie or --roll-forward. A.C2 is the first file, B.C2 the next.")
    p.add_argument("--authorize-files", action="store_true", help="Register these exact new originals only when authorized for this case.")
    p.add_argument("--date", default="", help="ISO date column. Per-day metrics use distinct dates present in each group.")
    p.add_argument("--periods", nargs=2, default=[], metavar=("EARLIER_MONTH", "LATER_MONTH"))
    p.add_argument("--source-period", action="append", default=[],
                   help="Confirmed period per file in input order. Labels only. Use --periods for row filtering.")
    for field in ("group-by", "sum", "distinct"):
        p.add_argument("--" + field, nargs="+", default=[], action="extend", metavar="COLUMN")
    p.add_argument("--where", action="append", default=[], metavar="COLUMN=value", help="Exact filter. Repeat to intersect.")
    p.add_argument("--split-zero", default="", metavar="COLUMN", help="Compare zero and nonzero rows in each group.")
    p.add_argument("--ratio", nargs=2, default=[], metavar=("NUMERATOR", "DENOMINATOR"), help="Divide the two sums.")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--pick", nargs="+", default=[], help="Save up to eight preview IDs using the same query.")
    p.add_argument("--facts", action="store_true", help="List reusable checked facts in --case-dir. Page with --offset.")
    p.add_argument("--reuse", nargs="+", help="Select checked fact IDs in --case-dir for new wording or --draft-facts.")
    p.add_argument("--case-dir", type=Path, help="Resume an existing case. Omit for a first review.")
    p.add_argument("--new-case", metavar="ID", help="Explicitly separate a new business or review in a used workspace.")
    p.add_argument("--request", help="Original owner question. Without --input, record a follow-up in --case-dir.")
    p.add_argument("--request-ref", help="Answer a saved question by its exact INP reference in --case-dir.")
    p.add_argument("--action", help="Your recommendation and uncertainty in words. The tool supplies checked figures.")
    p.add_argument("--challenge", help="Competing explanation or alternative.")
    p.add_argument("--verify", help="Evidence that would settle the question.")
    p.add_argument("--impact", help="Why the first selected fact matters for this decision. Figures come from --pick.")
    p.add_argument("--review-at", help="Agreed local check deadline with UTC offset. Does not schedule delivery.")
    p.add_argument("--wait-for", help="Missing evidence or owner input to track separately.")
    p.add_argument("--owner", default="Business owner", help="Role responsible for the next step.")
    p.add_argument("--draft", help="Private unsent wording in words. Use --draft-facts to append selected figures.")
    p.add_argument("--draft-facts", action="store_true", help="Include the exact checked lines in the unsent message.")
    p.add_argument("--role", choices=tuple(ROLES), default="cfo")
    p.add_argument("--business", help="Known business name. Omit if unconfirmed.")
    return p


def _case(args: argparse.Namespace, root: Path, result: dict[str, Any]) -> tuple[Path, list[dict[str, Any]]]:
    src = args.input.resolve() if args.input else None
    if args.new_case and (args.case_dir or not src):
        raise FinDataError("Choose an existing case or a separate new case with an input.")
    cid = cases._validate_case_id(args.new_case) if args.new_case else "records-" + stable_hash([str(src), args.business])[:18]
    case = workspace_write_path(args.case_dir or root / "findet-cases" / cid, within=root)
    if args.new_case and case.exists():
        raise FinDataError("Case ID already in use. Resume the case or choose a distinct ID.")
    if not args.case_dir and not case.exists() and not args.new_case:
        existing = case_directory(root)
        known = {root / entry["path"] for entry in existing} | set(default_cases(root))
        if known:
            choice = str(next(iter(known))) if len(known) == 1 else "the matching case"
            raise FinDataError(f"Workspace already has saved work. After checking scope, use --case-dir {choice} "
                               "and --authorize-files for new authorized records, or --new-case ID for a separate review.")
    parser = cases.build_parser()

    def cmd(key: str, *opts: str) -> argparse.Namespace:
        return parser.parse_args([key, "--case-dir", str(case), *opts])

    period = " to ".join(args.periods) or ", ".join(dict.fromkeys(args.source_period)) or "Source period unconfirmed"
    if args.case_dir and src and not (case / "evidence-manifest.json").exists():
        if (case.parent != root / "findet-cases" or (case.exists() and (not case.is_dir() or any(case.iterdir())))
                or case_directory(root) or default_cases(root)):
            raise FinDataError("This folder has no case manifest. Recover existing work or use --new-case ID for a separate review.")
        cid = cases._validate_case_id(case.name)
    if src and not (case / "evidence-manifest.json").exists() and (args.case_dir or not case.exists()):
        cases.cmd_init(cmd("init", "--case-id", cid, "--title", "Transaction review",
                           "--period", period, "--business", args.business or "Unconfirmed business",
                           "--concern", args.request, "--objective", args.request,
                           *(part for file in (src, *args.also) for part in ("--authorized-root", str(file.resolve())))))
    cases._ensure_case_exists(case)
    manifest = cases.read_json(case / "evidence-manifest.json")
    if args.business and args.business != manifest["case_meta"]["business"]:
        raise FinDataError("Check the business before attaching a review to this case.")
    source_records: list[dict[str, Any]] = []
    for index, path in enumerate([src, *args.also] if src else []):
        original = str(path.resolve())
        item = next((ev for ev in manifest["evidence"] if ev["resolved_path"] == original and not ev.get("superseded_by")), None)
        source_period = args.source_period[index] if args.source_period else period
        if item and args.source_period and item["period"] != source_period:
            raise FinDataError("The confirmed period differs from the registered source. Check the case and period.")
        if item is None:
            item = cases.cmd_add_evidence(cmd("add-evidence", "--file", original, "--period", source_period,
                                             *(["--authorize-file"] if args.authorize_files else []),
                                             "--source-owner", "Unconfirmed", "--independence", "unverified",
                                             "--description", "Original transaction table for the selected comparison"))
        if item["sha256"] != result.get("hashes", [result["sha256"]])[index]:
            raise FinDataError("The input changed. Register and review the new version first.")
        source_records.append(item)
    return case, source_records


def _brief(args: argparse.Namespace, root: Path, case: Path, task: str, evidence: list[str], message: str) -> str:
    payload = {"observation": args.wait_for or args.verify, "recommendation": args.action,
               "alternative": args.challenge, "audience": args.owner, "draft": message,
               "follow_up": args.verify, "evidence_ids": evidence}
    target = workspace_write_path(case / "working" / ("conversation-" + stable_hash(payload)[:20] + ".txt"), within=case)
    raw = json.dumps(payload, ensure_ascii=False).encode()
    if target.exists() and target.read_bytes() != raw:
        raise FinDataError("The private draft changed. Preserve the edit before continuing.")
    if not target.exists():
        atomic_write_bytes(target, raw)
    request = argparse.Namespace(command="brief", case_dir=case, task_id=task, role=args.role,
                                 decision_id="", payload_file=target)
    return str(finance_tasks.run(request, root)["message_file"])


def save(args: argparse.Namespace, query: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    root = configured_workspace()
    if not root:
        raise FinDataError("Set FINDET_WORKSPACE to a private absolute folder before saving.")
    keys = args.pick
    if args.input and (not 1 <= len(keys) <= 8 or len(set(keys)) != len(keys)):
        raise FinDataError("Use one to eight distinct --pick IDs from the same preview.")
    if args.input and (missing := [k for k in keys if k not in result["facts"]]):
        return {**_preview(args, query, result), "passed": False,
                "error": f"IDs outside this preview: {missing}. Recheck the source, scope and calculations. "
                         "Select current IDs only after verifying the intended comparison."}
    if args.draft:
        # Single-quoted shell arguments may preserve escaped line breaks literally.
        for marker in ("\\r\\n", "\\n", "`r`n", "`n"):
            args.draft = args.draft.replace(marker, "\n")
    for name in ("request", "action", "challenge", "verify", "owner"):
        if not (getattr(args, name) or "").strip():
            raise FinDataError(f"Include --{name} when saving a review.")
    business = args.business or ""
    if args.case_dir:
        case_path = workspace_write_path(args.case_dir, within=root)
        existing_manifest = workspace_write_path(case_path / "evidence-manifest.json", within=case_path)
        if existing_manifest.exists() or not args.input:
            business = cases.read_json(existing_manifest)["case_meta"]["business"]
    unbound = []
    for name in ("action", "impact", "challenge", "verify", "draft", "wait_for"):
        field = getattr(args, name)
        if field:
            cases._check_non_accusatory(field, "review")
            if "{{fact:" in field:
                raise FinDataError("Use --reuse for checked figures here. Fact placeholders belong in a summary file.")
            if unverified_quantity(field, [], 0, business=business):
                unbound.append("--" + name.replace("_", "-"))
    if unbound:
        raise FinDataError(f"Keep {', '.join(unbound)} qualitative. Use --pick for figures, --draft-facts to include "
                           "them in the message and --review-at for the deadline. Remove typed amounts and times.")
    lines = [result["facts"][key] for key in (args.reuse or keys)]
    message = args.draft
    if args.draft_facts:
        if not message or not lines:
            raise FinDataError("Use --draft-facts with --draft and selected --pick IDs.")
        message += "\n\nFigures to check\n" + "\n".join(lines)
    if message and len(message) > 6000:
        raise FinDataError("Shorten the message or select fewer facts before saving.")
    case, sources = _case(args, root, result)
    source = sources[0] if sources else None
    manifest = cases.read_json(case / "evidence-manifest.json")
    evidence = [e["evidence_id"] for e in (sources or manifest["evidence"])]
    settled = cases.settled_versions(manifest, cases._read_jsonl(case / "investigation-log.jsonl")) - set(evidence) if sources else set()
    if not evidence or any(row["integrity"] != "ok" and row["evidence_id"] not in settled for row in cases._verify_evidence_integrity(manifest)):
        raise FinDataError("Register current originals before reviewing or drafting.")
    lead = ["Proposed next step · Owner agreement has not been established here.", args.action]
    if args.impact:
        lead.append("Why this matters · " + args.impact)
    note = [*lead, args.challenge, args.verify]
    caveats = [result["coverage_note"]] if result.get("coverage_note") else []
    investigation = {}
    if result.get("unverified_patterns"):
        caveats.append("A calculation that balances in later reports does not balance at the start. "
                       "Confirm the underlying rows and signs before relying on the trend.")
        investigation = {"unverified_patterns": result["unverified_patterns"][:3], "verify_pattern": result["verify_pattern"]}
    note.extend(caveats)
    if args.wait_for:
        note.append("Still needed · " + args.wait_for)
    if args.draft:
        note.extend(["Internal draft · unsent", args.draft])
        if args.draft_facts:
            note.append("The message includes the checked figures below.")
    if source:
        if not source["filename"].isprintable():
            raise FinDataError("Use a single-line source filename.")
        label = ", ".join(f"{k} = {v}" for k, v in result.get("tables", {}).items())
        note.append("Source · " + (label or source["filename"]))
    answer = "\n".join([*note, *lines])
    if len(answer.encode()) > 32768:
        raise FinDataError("Shorten this review and keep supporting detail in the case.")
    digest = hashlib.sha256(answer.encode()).hexdigest()
    identity = [args.request, digest, args.owner, args.role, keys,
                [(ev["evidence_id"], ev["sha256"]) for ev in manifest["evidence"]]]
    if args.request_ref:
        identity.append(args.request_ref)
    if args.review_at:
        identity.append(args.review_at)
    if args.reuse:
        identity.append(args.reuse)
    version = stable_hash(identity)[:20]
    tid = "review-" + version
    pending = "next-" + version if args.wait_for or args.draft or args.review_at else ""
    with cases.dir_lock(case):
        board_tasks = cases.read_json(case / "tasks.json")["tasks"]
        history = cases._read_jsonl(case / "investigation-log.jsonl")
        prior = next((row for row in history if row.get("review_version") == version), None)
        if prior and prior.get("review_task"):
            tid = prior["review_task"]
        if args.request_ref and not prior:
            unfinished = {t["id"] for t in board_tasks if t.get("request_ref") == args.request_ref
                          and t["status"] == "in_progress" and t.get("handling") == "agent"}
            retries = {r["review_task"] for r in history if r.get("tool") == "transaction_review.py"
                       and r.get("review_task") in unfinished
                       and r.get("owner_question", {}).get("request_ref") == args.request_ref}
            if len(retries) == 1 and not any(
                    r.get("passed") and (r.get("objectives") or {}).get("custom", {}).get("request_ref") == args.request_ref
                    for r in history):
                tid = next(iter(retries))
        linked = {task.get("request_ref") for task in board_tasks}
        incoming = [entry["id"] for entry in cases._read_jsonl(case / "user-inputs.jsonl")
                    if entry.get("source") in {"host", "user"} and entry.get("kind") in {"request", "follow_up"}
                    and entry["text"] == args.request.strip() and entry["id"] not in linked]
        existing = next((t["request_ref"] for t in board_tasks if t["id"] == tid), None)
        supplement = False
        if args.request_ref and args.request_ref not in incoming and existing != args.request_ref:
            # More calculations can support a checked answer without creating another owner request or task.
            supplement = bool((source or args.reuse) and not pending and any(
                row.get("action") == "review_report" and row.get("passed") is True
                and (row.get("objectives") or {}).get("custom", {}).get("request_ref") == args.request_ref
                for row in history))
            if not supplement:
                raise FinDataError("That request is already linked or changed. Check the handoff before continuing.")
        if not existing and not args.request_ref and len(incoming) > 1:
            raise FinDataError("Several open requests match. Use --request-ref from the selected case handoff.")
        ref = existing or args.request_ref or (incoming[0] if len(incoming) == 1 else cases.record_user_input(
            case, kind="request" if source else "follow_up", text=args.request, request_key="review-" + version)["id"])
    review = {"question": args.request, "request_ref": ref, "task_id": pending or tid,
              "fact_ids": args.reuse or [stable_hash([fact_scope(manifest, evidence), key])[:16] for key in keys],
              **({"supporting_check": True} if supplement else {}),
              **investigation,
              "challenge": args.challenge, "verify": args.verify, "next_input": args.wait_for or "",
              "recommendation": args.action, "status": "proposed", "facts": lines,
              **({"impact": args.impact} if args.impact else {}),
              "source_version": stable_hash([(e["evidence_id"], e["sha256"]) for e in manifest["evidence"]])}
    receipt = {"evidence_id": source["evidence_id"], "sha256": source["sha256"],
               "query": query, "keys": keys, "scope": fact_scope(manifest, evidence)} if source else None
    if receipt and "ties" in query:
        receipt.update(sources=evidence, hashes=result["hashes"], tables=result["tables"])
    leads = finance_review.investigation(result, manifest, evidence, keys, query)
    target = workspace_write_path(case / "working" / ("review-" + version + ".txt"), within=case)
    with cases.dir_lock(case):
        board = cases.read_json(case / "tasks.json")
        tasks = {t["id"]: t for t in board["tasks"]}
        if tid not in tasks:
            cases.upsert_task_record(case, task_id=tid, title=args.request[:180], status="in_progress",
                                     request_ref=ref, handling="agent")
        if any(s.get("task_ids") for s in sources):
            cases.link_review_sources(case, tid, ref, sources)
        history = cases._read_jsonl(case / "investigation-log.jsonl")
        prior = next((row for row in history
                      if row.get("review_version") == version), None)
        if not prior:
            cases.append_journal_entry(case, {"action": "analysis", "tool": "transaction_review.py",
                                              "summary": args.action, "owner_question": review,
                                              "review_events": leads, "review_task": tid,
                                              "answer_hash": digest, "review_version": version, "calculation": receipt,
                                              **({"reused_fact_ids": args.reuse} if args.reuse else {})})
        elif leads:
            # A wider investigation can leave the chosen answer exactly as it was.
            known = {item["id"] for row in history for item in row.get("review_events", [])
                     if item["type"] == "lead"}
            added = [item for item in leads if item["id"] not in known]
            if added:
                cases.append_journal_entry(case, {"action": "analysis", "tool": "transaction_review.py",
                                                  "summary": "Additional checks for the same answer.",
                                                  "review_task": tid, "review_events": added,
                                                  "calculation": receipt})
        if target.exists() and target.read_bytes() != answer.encode():
            raise FinDataError("The saved wording changed. Preserve the edit before continuing.")
        if not target.exists():
            atomic_write_bytes(target, answer.encode())
    cases.project_tasks(case)
    def refresh_report() -> None:
        report = cases.report_output_path(case, f"reports/{manifest['case_id']}-report.md", manifest)
        paired = report.with_suffix(".xlsx").exists()
        for old in (report, report.with_suffix(".xlsx")):
            if old.exists():
                if old.resolve() != old or not old.is_file() or old.stat().st_nlink != 1:
                    raise FinDataError("Inspect the redirected report before refreshing it.")
                raw = old.read_bytes()
                name = hashlib.sha256(raw).hexdigest() + old.suffix
                saved = workspace_write_path(case / "reports" / "history" / name, within=case / "reports")
                if not saved.exists():
                    atomic_write_bytes(saved, raw)
                elif saved.read_bytes() != raw:
                    raise FinDataError("The previous report copy changed. Preserve it before continuing.")
        cases.cmd_report(argparse.Namespace(case_dir=str(case), out="", xlsx=paired))
    with cases.dir_lock(case):
        refresh_report()
    checked = review_case_deliverables(case_dir=case, summary_file=str(target), finish=True, allow_open_tasks=True)
    if not checked["passed"]:
        return {"passed": False, "case_dir": str(case), "request_ref": ref, "errors": checked["errors"],
                "retry": "Correct the issue and reuse this --case-dir and --request-ref for the unfinished review."}
    with cases.dir_lock(case):
        tasks = {t["id"]: t for t in cases.read_json(case / "tasks.json")["tasks"]}
        if pending and pending not in tasks:
            cases.upsert_task_record(case, task_id=pending, title=(args.wait_for or args.verify)[:180],
                                     request_ref=ref, owner=args.owner, handling="owner",
                                     status="blocked" if args.wait_for else "pending",
                                     blocker=args.wait_for, outcome=args.action, due_at=args.review_at)
    draft = _brief(args, root, case, pending, evidence, message) if message else None
    if tasks[tid]["status"] != "done":
        with cases.dir_lock(case):
            cases.upsert_task_record(case, task_id=tid, title=args.request[:180], status="done",
                                     request_ref=ref, outcome=answer[:1000],
                                     reviewed_evidence=evidence if source else None)
            refresh_report()
    cases.project_tasks(case)
    return {"passed": True, **investigation, "case_dir": str(case), "answer": answer, "owner_file": checked["owner_file"],
            **{k: checked[k] for k in ("review", "cfo_review", "private_work") if k in checked},
            "chat_excerpt": "\n".join([*lead, *lines, args.verify, *caveats]),
            **({"plain_figures": [result["_plain"][key] for key in keys]} if result.get("_plain") else {}),
            "delivery": "Only the selected figures were checked. In owner replies use plain_figures where available. "
                        "Name the amounts in the same order, with source and period. Keep cell equations in the detailed file. "
                        "Use fact_ids with --reuse in this case for different wording. "
                        "Save additional comparisons before adding claims. An arithmetic difference needs an explanation "
                        "before calling it an error or an overstatement. Share owner_file as the private review. "
                        "Link unsent_draft separately for the requested message. A local task does not schedule a notification.",
            "checked": checked["checked"], "warnings": checked["warnings"], "recommendation": "proposed",
            "open_task": pending or None, "unsent_draft": draft, "fact_ids": review["fact_ids"]}


def _repeat_args(args: argparse.Namespace, query: dict[str, Any]) -> list[str]:
    """Return the calculation as data, never a shell command or permission grant."""
    argv = ["--input", str(args.input)]
    for file in args.also:
        argv.extend(["--also", str(file)])
    for period in args.source_period:
        argv.extend(["--source-period", period])
    for key, value in query.items():
        if not value:
            continue
        if key in {"where", "ties"}:
            for item in value:
                argv.extend(["--where" if key == "where" else "--tie", item])
        else:
            flag = "--roll-forward" if key == "carry" else "--" + key.replace("_", "-")
            argv.extend([flag, *(value if isinstance(value, list) else [value])])
    return argv


def run(args: argparse.Namespace) -> dict[str, Any]:
    if args.source_period and (not args.input or len(args.source_period) != 1 + len(args.also)
                               or any(not p.strip() or not p.isprintable() or len(p) > 80 for p in args.source_period)):
        raise FinDataError("Provide one short --source-period label for each file, in order.")
    if args.review_at is not None:
        args.review_at = cases.task_time(args.review_at).isoformat()
    if args.request_ref is not None:
        root = configured_workspace()
        if not root or not args.case_dir or not args.request_ref or args.new_case:
            raise FinDataError("Select the original --case-dir in FINDET_WORKSPACE with --request-ref.")
        case = workspace_write_path(args.case_dir, within=root)
        cases._ensure_case_exists(case)
        records = workspace_write_path(case / "user-inputs.jsonl", within=case)
        matches = [r for r in cases._read_jsonl(records) if r["id"] == args.request_ref
                   and r.get("source") in {"host", "user"} and r.get("kind") in {"request", "follow_up"}]
        if len(matches) != 1 or (args.request is not None and args.request.strip() != matches[0]["text"]):
            raise FinDataError("Check the exact request and reference in this case.")
        args.request = matches[0]["text"]
    q = {k: getattr(args, k) for k in ("date", "periods", "where", "group_by", "split_zero", "sum", "distinct", "ratio")}
    if args.facts or args.reuse:
        root = configured_workspace()
        if (not root or not args.case_dir or args.input or args.also or args.pick or args.tie or args.roll_forward
                or args.new_case or any(q.values()) or args.offset < 0 or (args.facts and (args.request or args.reuse))
                or (args.reuse and not args.request)):
            raise FinDataError("Choose --case-dir with --facts, or --reuse IDs and --request without new inputs.")
        case = workspace_write_path(args.case_dir, within=root)
        cases._ensure_case_exists(case)
        manifest = cases.read_json(workspace_write_path(case / "evidence-manifest.json", within=case))
        if any(row["integrity"] != "ok" for row in cases._verify_evidence_integrity(manifest)):
            raise FinDataError("Check changed originals before reusing figures.")
        journal = cases._read_jsonl(workspace_write_path(case / "investigation-log.jsonl", within=case))
        facts = reusable_facts(case, manifest, journal, args.reuse, offset=args.offset)
        if args.facts:
            return {"facts": dict(list(facts.items())[:8]), "next_offset": args.offset + 8 if len(facts) > 8 else None,
                    "usage": "Use --reuse IDs with new advice or place {{fact:ID}} on its own line in a review_report.py --finish draft."}
        return save(args, {}, {"facts": facts})
    if not args.input and (not args.case_dir or not args.request or args.pick or any(q.values())):
        raise FinDataError("Use --input for new calculations or --case-dir and --request for a follow-up.")
    if args.tie or args.roll_forward:
        if not args.input or any(q.values()):
            raise FinDataError("Use --tie or --roll-forward with original CSV files, separately from filters and grouping.")
        q = {"ties": args.tie or []}
        if args.roll_forward:
            q["carry"] = args.roll_forward
        plain: dict[str, str] = {}
        result = tie_cells([p.resolve() for p in (args.input, *args.also)], args.tie or [],
                           carry=args.roll_forward, selected=args.pick, plain=plain)
        if args.request:
            result["_plain"] = plain
    else:
        if args.also:
            raise FinDataError("Use --also only with --tie or --roll-forward.")
        result = calculate(args.input, q, explore=bool(args.request) or not args.offset) if args.input else {}
    if args.request:
        return save(args, q, result)
    if args.pick or args.draft or args.draft_facts or args.action or args.wait_for or args.impact or args.review_at:
        raise FinDataError("Include --request to save the review.")
    return _preview(args, q, result)


def _preview(args: argparse.Namespace, q: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    start = max(0, args.offset)
    facts = list(result["facts"].items())
    result.pop("_exceptions", None)
    result.pop("_unpaired", None)
    result.pop("_plain", None)
    for name, limit in (("unverified_patterns", 3), ("leads", 3), ("largest_gap_ids_by_scope", 8)):
        if len(result.get(name, [])) > limit:
            result[name + "_count"] = len(result[name])
            result[name] = result[name][:limit]
    return {"saved": False, "status": "preview", "repeat_args": _repeat_args(args, q),
            **({"cross_check": "For related reports compare signed cells across tables, or use --roll-forward "
                               "on ordered additive columns with matching keys. A within-file total cannot clear a prior gap."}
               if result.get("coverage_note") else {}),
            **result, "facts": dict(facts[start:start + 24]),
            "next_offset": start + 24 if len(facts) > start + 24 else None,
            "scope": ("First cumulative plus later activity. Verify consecutive periods, no resets, comparable scope and adjustments." if args.roll_forward else
                      "Arithmetic only. Confirm the periods and business meaning of each selected cell." if args.tie else
                      "Source units. Rows need not be unique. Recorded days exclude dates without matching rows."),
            "save": "Reuse repeat_args with --pick ID ... --request ... (or --request-ref for a queued question) --action ... --challenge ... --verify ... "
                    "Lead with the fact that changes the decision and explain --impact in words. "
                    "Keep prose qualitative. Optional --wait-for ... --owner ... --draft ... --draft-facts --review-at ... . "
                    "Use --case-dir for existing work. "
                    "Use --authorize-files only for new originals the owner made available to this case."}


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
