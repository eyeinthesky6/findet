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

from case_manager import (CaseError, _check_non_accusatory, _read_jsonl, company_id_for, dir_lock, read_json, record_user_input,
                          resolve_case_store_settings, same_company)
from finance_decisions import FinanceDecisions, evidence_status
from finance_department import ROLES
from finmath import FinDataError, atomic_write_text, configured_workspace, sha256_file, workspace_write_path
from jurisdictions import normalize_review_scope
from state_store import FinDetStateStore, resolve_state_db_path, stable_hash
from workspace_memory import case_directory

NOTES = ("observation", "proposal", "lesson", "outcome")
OWNER_RULES = "owner-rules/"
CHOICES = ("accepted", "declined", "deferred", "withdrawn", "preference")


def _topic(value: str) -> str:
    if not re.fullmatch(r"[a-z0-9][a-z0-9./_-]{0,119}", value):
        raise FinDataError("Use a stable lowercase topic, for example suppliers/trip-acceptance.")
    return value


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
    trial = {field: getattr(args, field, "").strip() for field in ("baseline", "metric", "stop_if")}
    if any(trial.values()) or (args.kind == "proposal" and args.topic in {"improvement/" + role for role in ROLES}):
        if args.kind != "proposal" or not all(trial.values()) or not (
                event["owner"] and event["next_check"] and args.review_on):
            raise FinDataError("Give a trial proposal a baseline, metric, stop condition, owner, next check and review date.")
        if args.topic.startswith("improvement/") and args.topic.split("/", 1)[1] not in ROLES:
            raise FinDataError("Use improvement/<role> with a role from the department catalog.")
        for field, value in trial.items():
            if len(value) > 600 or len(value.splitlines()) != 1:
                raise FinDataError("Keep each trial field to one short line.")
            _check_non_accusatory(value, field)
        event["trial"] = trial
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
        row["source_status"] = evidence_status(event)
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
                "source_status": evidence_status({"evidence": [before, after]}),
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
            source = evidence_status(event)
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
    if args.command == "rules":
        root = configured_workspace()
        if not root:
            raise FinDataError("Set FINDET_WORKSPACE to the private workspace first.")
        return {"business": args.business, "rules": owner_rules(root, args.business, name=args.name), "execution_authorized": False}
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


def _plain_words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold().replace("\u2019", "'").replace("'", "")))


def owner_rules(root: Path, business: str, *, name: str = "") -> list[dict[str, Any]]:
    """The owner's saved rules for one company, or every version of one rule. Reading never creates a store."""
    own = company_id_for(business, root)
    homes = {(str(root), own): [{"entity_id": own}]}
    for row in case_directory(root):
        if same_company(str(row["business"] or ""), business) and row["company_id"] and row["store"] is not None:
            homes.setdefault((str(root / row["store"]), row["company_id"]), []).append({k: v for k, v in row["scope"].items() if k != "period"})
    found: dict[str, dict[str, Any]] = {}
    for (folder, company), scopes in homes.items():
        if not resolve_state_db_path(folder, create_dir=False).is_file():
            continue
        store = FinDetStateStore(folder, read_only=True)
        if store.schema_version() < 7:
            continue
        for scope in {stable_hash(s): s for s in scopes if s}.values():
            topic = OWNER_RULES + name if name else ""
            # A rule given while an earlier month was reviewed still holds, so every period is read.
            for row in store.recall(company, {**scope, "period": "9999-12"}, topic=topic, search="" if topic else OWNER_RULES, limit=100):
                if row["topic"].startswith(OWNER_RULES) and row["event"].get("said_on"):
                    key = f"{row['topic']} {row['revision']} {folder} {stable_hash(scope)}"
                    found[key] = {"name": row["topic"][len(OWNER_RULES):], "rule": row["event"]["text"], "said_on": row["event"]["said_on"],
                                  "case": row["case_id"], "revision": row["revision"], "recorded_at": row["recorded_at"]}
    ordered = sorted(found.values(), key=lambda r: (r["recorded_at"], r["revision"]), reverse=True)
    if name:
        return ordered
    latest: dict[str, dict[str, Any]] = {}
    for row in ordered:
        latest.setdefault(row["name"], row)
    return sorted(latest.values(), key=lambda r: r["name"])


# Chinese, Japanese, Thai, Lao, Burmese and Khmer are written without spaces between words.
_NO_SPACES = re.compile(r"[\u0e00-\u0eff\u1000-\u109f\u1780-\u17ff\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")


def rule_problems(rules: Any, said: str) -> list[str]:
    """A rule is saved only in words that the owner used. A suggestion from the agent is not a rule."""
    if not isinstance(rules, dict) or not rules:
        return ["Write \"remember\" as {\"short name\": \"the owner's own words\"}."]
    problems = []
    for name, words in rules.items():
        if not re.fullmatch(r"[a-z0-9][a-z0-9 _-]{0,39}", str(name).strip().casefold()):
            problems.append(f"Give the rule '{name}' a short name in letters, such as \"cash\".")
        plain, spoken = _plain_words(str(words)), _plain_words(said)
        unspaced = bool(_NO_SPACES.search(plain))
        if (len("".join(plain.split())) < 4 if unspaced else len(plain.split()) < 3) or len(str(words)) > 600:
            problems.append(f"Rule '{name}': copy the owner's sentence, up to 600 characters.")
        elif "".join(plain.split()) not in "".join(spoken.split()) if unspaced else f" {plain} " not in f" {spoken} ":
            problems.append(f"Rule '{name}': these are not the owner's words. Copy them exactly from \"question\". Your own suggestion cannot be saved as a rule.")
    return problems


def remember_rules(case: Path, root: Path, rules: dict[str, str], currency: str) -> list[dict[str, Any]]:
    """Save the owner's rules in the company history. A rule with the same name replaces the earlier one, which stays on record."""
    manifest = read_json(case / "evidence-manifest.json")
    meta = manifest["case_meta"]
    folder, company = resolve_case_store_settings(manifest)
    business = str(meta["business"])
    scope = meta.get("review_scope") or {"entity_id": company, "period": str(meta["period"])[:7]}
    store = FinDetStateStore(folder or root)
    if not store.company_defaults(company):
        store.upsert_company(company_id=company, name=business, default_currency=currency)
    store.register_case(company_id=company, case_id=manifest["case_id"], case_dir=case, period=str(meta["period"]),
                        objective=str(meta.get("objective") or ""), review_scope=scope)
    saved = []
    for name, words in rules.items():
        key, text = re.sub(r"[ _]+", "-", name.strip().casefold()), str(words).strip()
        history = owner_rules(root, business, name=key)
        if history and history[0]["rule"] == text:
            saved.append({**history[0], "status": "already saved"})
            continue
        entry = record_user_input(case, kind="constraint", text=text, request_key=f"rule-{key}-{len(history) + 1}-{stable_hash(text)[:12]}")
        store.remember(company, manifest["case_id"], scope, OWNER_RULES + key, {
            "kind": "preference", "text": text, "owner": "owner", "next_check": "", "evidence": [],
            "approval_ref": entry["id"], "said_on": str(entry["timestamp"])[:10]})
        saved.append({**owner_rules(root, business, name=key)[0], "status": "saved", **({"replaces": history[0]["rule"]} if history else {})})
    return saved


def _payload(case: FinanceDecisions, scope: dict[str, str], topic: str, event: dict[str, Any],
             previous: int) -> dict[str, Any]:
    return {"operation": "record_finance_decision", "company": case.company, "case": case.case_id,
            "scope": scope, "topic": topic, "event": event, "previous_revision": previous}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    owner = sub.add_parser("rules", help="Show the owner's saved rules for a company.")
    owner.add_argument("--business", required=True)
    owner.add_argument("--name", default="", help="Show every version of one rule.")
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
            for field in ("baseline", "metric", "stop-if"):
                p.add_argument("--" + field, default="")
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
