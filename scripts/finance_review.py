"""Keep investigative work, human judgments and private outputs in the existing case stream."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import case_manager as cases
from finmath import FinDataError, atomic_write_bytes, configured_workspace, sha256_file, workspace_write_path
from state_store import stable_hash
from transaction_claims import fact_scope

Row = dict[str, Any]
CLOSED = {"explained", "immaterial", "resolved"}
STATES = sorted(CLOSED | {"material", "unresolved", "needs_evidence"})


def scope(manifest: Row) -> str:
    return fact_scope(manifest, [e["evidence_id"] for e in manifest["evidence"]])


def lead(kind: str, detail: Any, manifest: Row, ids: list[str], **fields: Any) -> Row:
    version = fact_scope(manifest, ids)
    return {"type": "lead", "kind": kind, "id": stable_hash([kind, version, detail])[:16],
            "detail": detail, "evidence": ids, "scope": version, **fields}


def investigation(result: Row, manifest: Row, ids: list[str], selected: list[str], query: Row) -> list[Row]:
    largest = set(result.get("largest_gap_ids_by_scope", []))
    rows = [lead("difference", result["facts"][key], manifest, ids, check=key,
                 selected=key in selected, largest=key in largest,
                 tables=result.get("tables", {})) for key in result.get("_exceptions", [])]
    for item in result.get("unverified_patterns", []):
        rows.append(lead("hypothesis", item, manifest, ids))
    for item in result.get("leads", []):
        rows.append(lead("pattern", {"signal": item, "query": query}, manifest, ids))
    for label in result.get("_unpaired", []):
        rows.append(lead("unpaired", {"group": label, "query": query}, manifest, ids))
    return rows


_STATUS_WORDS = {"waiting_for_evidence": "is waiting for records", "needs_review": "needs a review", "error": "could not run",
                 "checked": "was checked"}


def _words(name: Any) -> str:
    return str(name).replace("_", " ")


def _check_in_words(detail: Row) -> str:
    """One check of a department run: its name, its state and what to do next."""
    name = {"cfo_brief": "The owner's brief"}.get(detail["workstream"], _words(detail["workstream"]).capitalize())
    actions, coverage = detail.get("actions") or [], detail.get("coverage") or []
    wanted = detail.get("missing") or detail.get("any_of")
    if actions:
        step = str(actions[0].get("title") or "")
    elif wanted:
        joined = ", " if detail.get("missing") else " or "
        step = f"Get {joined.join(_words(field) for field in wanted)}"
    else:
        step = str(detail.get("next_check") or detail.get("reason") or detail.get("next_input")
                   or (coverage[0].get("detail") if coverage else "") or "")
    found = f", {detail['findings']} flagged" if detail.get("findings") else ""
    return f"{name} {_STATUS_WORDS.get(detail.get('status', ''), 'needs a review')}{found}. {step}".strip()


def in_words(detail: Any) -> str:
    """Say a saved lead the way a person would, with its amounts kept."""
    if isinstance(detail, dict):
        if detail.get("workstream"):
            return _check_in_words(detail)
        if "signal" in detail:
            return in_words(detail["signal"])
        if "group" in detail:
            return f"{detail['group']} has records in only one of the periods compared"
        return ". ".join(f"{_words(key).capitalize()}: {in_words(value)}" for key, value in detail.items()
                         if value not in (None, "", [], {}))
    if isinstance(detail, (list, tuple)):
        return ", ".join(in_words(item) for item in detail)
    return "yes" if detail is True else "no" if detail is False else str(detail)


def _shorten(text: str, limit: int = 165) -> str:
    return text if len(text) <= limit else text[:limit - 3].rsplit(" ", 1)[0] + "..."


def events(case: Path) -> list[Row]:
    return [e for row in cases._read_jsonl(_local(case, case / "investigation-log.jsonl"))
            for e in row.get("review_events", [])]


def changed(manifest: Row) -> bool:
    for e in manifest["evidence"]:
        path = Path(e["resolved_path"])
        if (not cases._is_within_roots(path, manifest.get("authorized_roots", []))
                or path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1
                or sha256_file(path) != e["sha256"]):
            return True
    return False


def _local(case: Path, path: Path) -> Path:
    if (path != workspace_write_path(path, within=case) or path.is_symlink()
            or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1))):
        raise FinDataError("Use a regular, unlinked file inside the selected case.")
    return path


def _valid(item: Row, manifest: Row) -> bool:
    try:
        return bool(item["scope"] == fact_scope(manifest, item["evidence"]))
    except KeyError:
        return False


def project(stream: list[Row], manifest: Row) -> tuple[dict[str, Row], dict[str, Row], Row]:
    leads: dict[str, Row] = {}
    work: dict[str, Row] = {}
    opinion: Row = {}
    for item in stream:
        key = item["id"]
        if item["type"] == "lead":
            if key not in leads:
                leads[key] = {**item, "status": "unresolved"}
                opinion = {}
            elif item.get("selected"):
                leads[key]["selected"] = True
        elif item["type"] == "assessment" and key in leads:
            leads[key].update(status=item["status"], reason=item["reason"], assessment=item)
            opinion = {}
        elif item["type"] == "work":
            work[key] = item
            opinion = {}
        elif item["type"] == "judgment":
            opinion = item
    for row in leads.values():
        if not _valid(row, manifest) or not _valid(row.get("assessment", row), manifest):
            row["status"] = "recheck"
    return leads, work, opinion if opinion and opinion["scope"] == scope(manifest) else {}


def locate(case: Path, item: Row, manifest: Row) -> Row:
    try:
        path = _local(case, case / item["file"])
        if sha256_file(path) == item["sha256"]:
            return {**item, "status": "private_unchecked" if _valid(item, manifest) else "recheck_sources"}
    except (OSError, FinDataError):
        return {**item, "status": "missing_or_changed"}
    return {**item, "status": "missing_or_changed"}


def overview(case: Path, manifest: Row, stream: list[Row], *, stale: bool = False) -> Row:
    if not stream:
        return {}
    leads, work, opinion = project(stream, manifest)
    pending = [r for r in leads.values() if r["status"] not in CLOSED or stale]
    pending.sort(key=lambda r: (r["status"] != "material", r["status"] == "needs_evidence",
                                bool(r.get("selected")), not r.get("largest")))
    result: Row = {"open": len(pending), "total": len(leads), "private_files": len(work),
                   "more": "finance_review.py show --case-dir . (from this case)"}
    if pending:
        result["unselected_differences"] = sum(r["kind"] == "difference" and not r.get("selected") for r in pending)
        result["attention"] = [{**{k: r[k] for k in ("id", "kind", "status", "selected") if k in r},
                                **({} if stale or r["status"] == "recheck" else {"lead": _shorten(in_words(r["detail"]))})}
                               for r in pending[:2]]
    if stale:
        result["recheck_sources"] = True
    elif opinion:
        result["judgment"] = {k: opinion[k][:160] for k in ("reason", "verify")}
    if work:
        latest = locate(case, work[next(reversed(work))], manifest)
        result["latest_work"] = {k: latest[k][:180] for k in ("purpose", "file", "status")}
    return result


def advice(view: Row, topic: Row | None = None, *, conflicts: int = 0) -> Row:
    """Prompt judgment only where there is exposure. This never approves or certifies a conclusion."""
    topic = topic or {}
    if not (view.get("open") or conflicts or topic.get("impact") or topic.get("next_input") or view.get("judgment")):
        return {}
    todo = []
    if view.get("open"):
        todo.append("Rank open leads against the owner's goal. Check omissions, overlap and counterevidence before relying on them.")
    if view.get("unselected_differences"):
        todo.append("Compare excluded differences with the selected figures in the same units. Explain any material omission.")
    if conflicts:
        todo.append("Compare competing proposals and show the owner's trade-off before action.")
    if not topic.get("impact"):
        todo.append("Explain the consequence of waiting and support its scale, or say what is missing.")
    if not topic.get("verify"):
        todo.append("Identify what would change the recommendation.")
    if topic.get("next_input"):
        todo.append("Separate the safe action now from what must wait for the missing record.")
    todo.append("Check requested outputs, who acts next, authority and when to check the outcome.")
    return {"advisory": todo, "open": view.get("open", 0), "conflicts": conflicts,
            "decision": {k: topic[k][:180] for k in ("question", "impact", "challenge", "verify", "next_input") if topic.get(k)},
            "record": "finance_review.py assess or conclude. Arithmetic alone does not settle a lead."}


def _save(case: Path, entry: Row, **fields: Any) -> None:
    cases.append_journal_entry(case, {"action": "analysis", "tool": "finance_review.py",
                                      "review_events": [entry], "summary": entry.get("purpose") or entry.get("reason")
                                      or "Saved a lead for review.", **fields})


def keep(case: Path, manifest: Row, path: Path, purpose: str, ids: list[str], task: str = "") -> Row:
    path = _local(case, path if path.is_absolute() else case / path)
    relative = path.relative_to(case)
    if (len(relative.parts) < 2 or relative.parts[0] != "working" or relative.parts[1].casefold() == "preserved"
            or not path.is_file() or not purpose.strip() or ":" in path.name):
        raise FinDataError("Give a purpose and an existing private file under this case's working folder.")
    digest = sha256_file(path)
    entry: Row = {"type": "work", "purpose": purpose, "origin": relative.as_posix(), "sha256": digest,
                  "evidence": ids, "scope": fact_scope(manifest, ids), "task": task}
    entry["id"] = stable_hash(entry)[:16]
    target = _local(case, case / "working" / "preserved" / (digest + path.suffix))
    entry["file"] = target.relative_to(case).as_posix()
    if not target.exists():
        atomic_write_bytes(target, path.read_bytes())
    if sha256_file(target) != digest:
        raise FinDataError("The private file or its saved version changed while being preserved.")
    if not any(e == entry for e in events(case)):
        _save(case, entry, private_file=entry["file"], private_sha256=digest, task_id=task or None)
    return locate(case, entry, manifest)


def draft_sop(case: Path, manifest: Row, source: Path, ids: list[str]) -> Row:
    """Turn an agent's observed process and proposed control into a private, versioned draft."""
    if not ids or changed(manifest):
        raise FinDataError("Use registered evidence IDs and recheck changed sources before drafting a procedure.")
    path = _local(case, source if source.is_absolute() else case / source)
    if path.parent != case / "working" or path.suffix.lower() != ".json":
        raise FinDataError("Read the procedure input from a JSON file directly under case/working.")
    spec = cases.read_json(path)
    fields = {"process": "Process", "version": "Draft version", "owner": "Accountable role",
              "observed": "Observed practice and source locations", "gap": "Risk and alternative explanation",
              "trigger": "When to start", "exception": "Stop and escalate", "approval": "Approval needed",
              "normal_test": "Normal path test", "exception_test": "Exception path test",
              "measure": "Follow-up measure and baseline", "review": "Who will check and when"}
    steps = spec.get("steps") if isinstance(spec, dict) else None
    if not isinstance(steps, list) or not steps or set(spec) != {*fields, "steps"}:
        raise FinDataError("Supply the procedure fields and steps in playbooks/process-discovery.md.")
    def line(value: Any) -> str:
        if not isinstance(value, str) or not value.strip() or not value.strip().isprintable():
            raise FinDataError("Use one nonempty line per procedure field. Mark unknowns explicitly.")
        return value.strip()

    lines = ["DRAFT FOR REVIEW ONLY", "No approval or change has been made.", "", "Evidence IDs", ", ".join(ids)]
    for key, label in fields.items():
        lines.extend(["", label, line(spec[key])])
        if key == "trigger":
            lines.extend(["", "Proposed procedure"])
            for index, step in enumerate(steps, 1):
                if not isinstance(step, dict) or set(step) != {"role", "action", "proof"}:
                    raise FinDataError("Each step needs a role, action and proof to retain.")
                lines.extend([f"{index}. {line(step['role'])} — {line(step['action'])}", f"   Keep {line(step['proof'])}"])
    if line(spec["normal_test"]).casefold() == line(spec["exception_test"]).casefold():
        raise FinDataError("Exercise a normal and a distinct exception path.")
    content = ("\n".join(lines) + "\n").encode()
    target = _local(case, case / "working" / "deliverables" / f"procedure-{stable_hash(lines)[:16]}.txt")
    if target.exists():
        if target.read_bytes() != content:
            raise FinDataError("The earlier draft was edited. Preserve it and give this draft a new version.")
    else:
        target.parent.mkdir(exist_ok=True)
        atomic_write_bytes(target, content)
    return keep(case, manifest, target, "Draft procedure for " + line(spec["process"]), ids)


def capture(case: Path, manifest: Row) -> list[Row]:
    """The designated case output folder is the only automatic host intake."""
    folder = case / "working" / "deliverables"
    if not folder.exists():
        return []
    if folder.resolve() != folder or not folder.is_dir():
        raise FinDataError("Restore the case deliverables directory before capturing private work.")
    with cases.dir_lock(case):
        previous = {e["origin"]: e for e in events(case) if e["type"] == "work"}
        saved = []
        for p in sorted(folder.iterdir()):
            if not p.is_file() or p.name.startswith((".", "~")):
                continue
            origin = p.relative_to(case).as_posix()
            earlier = previous.get(origin)
            if earlier and earlier["sha256"] == sha256_file(_local(case, p)):
                if locate(case, earlier, manifest)["status"] == "missing_or_changed":
                    raise FinDataError("Check the previously preserved copy before finishing.")
                continue
            saved.append(keep(case, manifest, p, p.stem, [e["evidence_id"] for e in manifest["evidence"]]))
        return saved


def run(args: argparse.Namespace) -> Row:
    root = configured_workspace()
    if not root:
        raise FinDataError("Set FINDET_WORKSPACE to the approved private workspace.")
    case = workspace_write_path(args.case_dir, within=root)
    cases._ensure_case_exists(case)
    manifest = cases.read_json(_local(case, case / "evidence-manifest.json"))
    stream = events(case)
    leads, work, opinion = project(stream, manifest)
    available = [e["evidence_id"] for e in manifest["evidence"]]
    ids = getattr(args, "evidence", None) or []
    if set(ids) - set(available):
        raise FinDataError("Use evidence IDs from this case.")
    if args.command == "show":
        if args.offset < 0:
            raise FinDataError("Use a nonnegative offset.")
        stale = changed(manifest)
        rows = stream[::-1] if args.history else list(leads.values()) + list(reversed(work.values()))
        rows = [r for r in rows if (not args.id or r["id"] == args.id)
                and (not args.kind or r["type"] == args.kind)]
        end = args.offset + 8
        return {"summary": overview(case, manifest, stream, stale=stale), "historical_only": stale,
                "judgment": opinion if not stale else {}, "next_offset": end if len(rows) > end else None,
                "items": [locate(case, r, manifest) if r["type"] == "work"
                          else {**r, "in_words": in_words(r["detail"])} if isinstance(r.get("detail"), dict) else r for r in rows[args.offset:end]]}
    if args.command == "draft-sop":
        return draft_sop(case, manifest, args.file, ids)
    if args.command == "keep":
        if args.task and not any(t["id"] == args.task for t in cases.read_json(_local(case, case / "tasks.json"))["tasks"]):
            raise FinDataError("Choose a task from this case.")
        return keep(case, manifest, args.file, args.purpose, ids or available, args.task)
    if any(isinstance(v, str) and not v.strip() for k, v in vars(args).items() if k != "task"):
        raise FinDataError("Supply a reasoned, nonempty review.")
    entry: Row
    if args.command == "observe":
        entry = lead("observation" if ids else "hypothesis", args.detail, manifest, ids)
    elif args.command == "assess":
        if args.id not in leads:
            raise FinDataError("Choose an existing lead ID from this case.")
        if args.status in {"resolved", "explained"} and not ids:
            raise FinDataError("Link the evidence explaining or resolving this lead.")
        entry = {"type": "assessment", "id": args.id, "status": args.status, "reason": args.reason,
                 "evidence": ids, "scope": fact_scope(manifest, ids)}
    else:
        entry = {"type": "judgment", "scope": scope(manifest), "goal": args.goal, "reason": args.reason,
                 "waiting": args.waiting, "alternative": args.alternative, "verify": args.verify,
                 "owner": args.owner, "evidence": ids or available, "status": "proposed"}
        entry["id"] = stable_hash(entry)[:16]
    if (entry.get("status") in CLOSED or args.command == "conclude") and changed(manifest):
        raise FinDataError("Refresh the evidence before relying on this conclusion.")
    if entry not in stream or (args.command == "assess" and leads[args.id].get("assessment") != entry) or (
            args.command == "conclude" and opinion != entry):
        _save(case, entry)
    return {"record": entry, "review": overview(case, manifest, events(case))}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for verb in ("show", "observe", "assess", "keep", "draft-sop", "conclude"):
        p = sub.add_parser(verb)
        p.add_argument("--case-dir", type=Path, required=True)
        if verb == "show":
            p.add_argument("--history", action="store_true")
            p.add_argument("--id")
            p.add_argument("--kind", choices=("lead", "work", "assessment", "judgment"))
            p.add_argument("--offset", type=int, default=0)
        else:
            p.add_argument("--evidence", nargs="+", help="Registered evidence IDs for this work.")
        if verb == "observe":
            p.add_argument("--detail", required=True)
        if verb == "assess":
            p.add_argument("--id", required=True)
            p.add_argument("--status", choices=STATES, required=True)
        if verb in ("assess", "conclude"):
            p.add_argument("--reason", required=True)
        if verb in ("keep", "draft-sop"):
            p.add_argument("--file", required=True, type=Path)
        if verb == "keep":
            p.add_argument("--purpose", required=True)
            p.add_argument("--task", default="")
        if verb == "conclude":
            for key in ("goal", "waiting", "alternative", "verify", "owner"):
                p.add_argument("--" + key, required=True)
    args = parser.parse_args()
    try:
        if args.command == "show":
            result = run(args)
        else:
            if not configured_workspace():
                raise FinDataError("Set FINDET_WORKSPACE before saving.")
            case = workspace_write_path(args.case_dir)
            cases._ensure_case_exists(case)
            with cases.dir_lock(case):
                result = run(args)
        print(json.dumps(result, ensure_ascii=True))
        return 0
    except (FinDataError, cases.CaseError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
