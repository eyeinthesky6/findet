"""Read-only independent inspection of staged simulations. No FinDet imports or repair."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING or __package__:
    from .business_months import DATA, stage
else:
    from business_months import DATA, stage


def intact(base: Path, name: str, digest: str) -> bool:
    path = base / name
    return bool(path.is_relative_to(base) and path.resolve() == path and path.is_file()
                and path.stat().st_nlink == 1 and hashlib.sha256(path.read_bytes()).hexdigest() == digest)


def inspect_firm(base: Path, originals: Path) -> dict[str, Any]:
    """Count cases with real saved work. A second run on the same records earns no extra month."""
    expected = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in originals.glob("*.csv")}
    altered = sorted(name for name, sha in expected.items() if not intact(base / "records", name, sha))
    workspace = base / "workspace" if (base / "workspace" / "findet-cases").is_dir() else base
    if workspace.resolve() != workspace:
        raise ValueError("Redirected trial workspace")
    decisions: dict[str, Any] = {}
    answer_periods: set[str] = set()
    message_periods: set[str] = set()
    captured: set[str] = set()
    captured_periods: set[str] = set()
    missed: list[str] = []
    failures = 0
    checked_cases = 0
    db = workspace / ".findet-memory" / "index.sqlite3"
    indexed: set[str] = set()
    if db.is_file() and db.resolve() == db:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            indexed = {r[0] for r in conn.execute("SELECT id FROM runs")}
    for case in (workspace / "findet-cases").glob("*"):
        log = case / "investigation-log.jsonl"
        if not log.is_file() or log.resolve() != log:
            continue
        manifest = json.loads((case / "evidence-manifest.json").read_text(encoding="utf8"))
        # Container trials record /workspace/records/... paths; accept any
        # records/<filename> suffix (content identity is pinned by SHA-256).
        periods = {e["evidence_id"]: e["filename"] for e in manifest["evidence"]
                   if e["filename"] in expected and e["filename"] not in altered
                   and e["sha256"] == expected[e["filename"]]
                   and Path(e["resolved_path"]).name == e["filename"]
                   and Path(e["resolved_path"]).parent.name == "records"}
        checks: dict[str, str] = {}
        passed_answers: set[str] = set()
        seen_case = False
        for raw in log.read_text(encoding="utf8").splitlines():
            row = json.loads(raw)
            key = case.relative_to(workspace).as_posix() + ":" + row.get("memory_run_id", "")
            calc = row.get("calculation")
            if calc and row.get("answer_hash"):
                refs = calc.get("sources") or [calc["evidence_id"]]
                if refs and all(i in periods for i in refs):
                    checks[row["answer_hash"]] = max(periods[i] for i in refs)
            if row.get("tool") == "quick_answer.py" and row["action"] == "analysis" and row.get("answer_hash"):
                refs = row.get("evidence_ids", [])
                if refs and all(i in periods and row.get("evidence_hashes", {}).get(i) == expected[periods[i]] for i in refs):
                    checks[row["answer_hash"]] = max(periods[i] for i in refs)
            if row.get("action") == "department_review_cycle":
                work = row["work"]
                period_file = row["period"] + ".csv"
                exchanges = work.get("challenges", [])
                rulings = work.get("cfo", {}).get("rulings", [])
                roles = {n: set(r.get("files", [])) for n, r in work.get("roles", {}).items()
                         if r.get("status", "checked") == "checked"}
                paired = {x.get(k) for x in exchanges for k in ("from", "to")}
                supported = (len(roles) >= 2 and set(roles) == paired and len(exchanges) == len(rulings) and all(rulings)
                             and all(x.get("from") != x.get("to") and x.get("question") and x.get("response")
                                     and x.get("file") in roles[x["from"]] and x.get("reply_file") in roles[x["to"]]
                                     for x in exchanges)
                             and all(f in expected and f not in altered and row["hashes"].get(f) == expected[f]
                                     for files in roles.values() for f in files))
                decisions[row["period"]] = {
                    "status": row["status"], "roles": sorted(roles), "challenge_evidence": supported,
                    "exchanges": len(work.get("challenges", [])), "rulings": len(work.get("cfo", {}).get("rulings", [])),
                    "outcomes": {k: v.get("actual", "unverified") for k, v in work.get("outcomes", {}).items()},
                    "matched_answer": bool(period_file in expected and checks.get(row.get("answer_hash")) == period_file
                                           and row.get("answer_hash") in passed_answers
                                           and row["hashes"].get(period_file) == expected[period_file])}
            if row["action"] == "review_report":
                failures += int(row.get("passed") is False)
                if row.get("passed") and row.get("owner_file"):
                    digest = row["owner_sha256"]
                    if intact(case, row["owner_file"], digest):
                        passed_answers.add(digest)
                        seen_case = True
                        if period := checks.get(digest):
                            answer_periods.add(period)
                    else:
                        missed.append("changed answer")
            if (row.get("message_file") and intact(case, row["message_file"], row["message_sha256"])
                    and (period := max((periods.get(i, "") for i in row["evidence_ids"]), default=""))):
                message_periods.add(period)
            if row.get("private_file") and intact(case, row["private_file"], row["private_sha256"]):
                captured.add(row["private_file"])
                for event in row.get("review_events", []):
                    if event["type"] == "work" and (refs := event["evidence"]) and all(i in periods for i in refs):
                        captured_periods.add(max(periods[i] for i in refs))
            if key not in indexed and (row.get("owner_file") or row.get("review_events") or row.get("message_file")):
                missed.append("unindexed " + row["action"])
        checked_cases += int(seen_case)
    required = sorted(expected)
    return {"reviews": decisions, "changed_originals": altered, "checked_cases": checked_cases, "failed_attempts": failures,
            "missing_checked_months": sorted(set(required) - answer_periods),
            "missing_requested_files": [name for i, name in enumerate(required, 1)
                                        if (i == 1 and name not in message_periods)
                                        or (i == 3 and name not in message_periods | captured_periods)],
            "months_with_checked_source": sorted(answer_periods), "months_with_draft_source": sorted(message_periods),
            "other_preserved_files": len(captured), "exceptions": missed}


def audit(root: Path, month: int) -> dict[str, Any]:
    with TemporaryDirectory() as folder:
        target = Path(folder)
        for index in range(1, month + 1):
            stage(target, index)
        return {name: inspect_firm(root / name, target / name / "records") for name in DATA}


def main() -> int:
    """Run the grader and return a nonzero exit code when any firm has failures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("month", choices=(1, 2, 3), type=int)
    parser.add_argument("--firm", action="append", choices=sorted(DATA), help="Limit reporting to staged firms. Repeat for each.")
    parser.add_argument("--require-reviews", action="store_true", help="Check each period for evidence, exchanges and a final answer.")
    args = parser.parse_args()
    results = audit(args.root.resolve(), args.month)
    any_failure = False
    for name, result in results.items():
        if args.firm and name not in args.firm:
            continue
        if args.require_reviews:
            required = [f"2026-{i + 4:02d}" for i in range(args.month)]
            reviews = result.get("reviews", {})
            result["unfinished_reviews"] = [p for p in required if reviews.get(p, {}).get("status") != "complete"
                                            or not reviews[p]["challenge_evidence"] or not reviews[p]["matched_answer"]]
        print(name, json.dumps(result))
        if (result.get("failed_attempts", 0)
                or result.get("missing_checked_months")
                or result.get("missing_requested_files")
                or result.get("unfinished_reviews")
                or result.get("exceptions")
                or result.get("changed_originals")):
            any_failure = True
    return int(any_failure)


if __name__ == "__main__":
    raise SystemExit(main())
