"""Development-only receipt audit for staged department trials. Judge business quality separately."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING or __package__:
    from .department_months import stage
    from .grade_business_months import intact
else:
    from department_months import stage
    from grade_business_months import intact


def audit(workspace: Path, records: Path, company: str, step: int, response: str) -> dict[str, Any]:
    period = f"2026-{(10 if company == 'Luz' else 7) + step:02d}"
    if not 0 <= step < 3:
        raise ValueError("Expected a trial step from 0 to 2")
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        for n in range(step + 1):
            stage(folder, company, n)
        originals = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in folder.iterdir()}
    changed = [name for name, sha in originals.items() if not intact(records, name, sha)]
    result: dict[str, Any] = {"period": period, "changed": changed, "passed": False, "declined_drafts": 0,
                              "roles": [], "exchanges": 0, "deliverables": [], "outcomes": {}, "checked_text_in_reply": False}
    for case in (workspace / "findet-cases").glob("*"):
        if not case.name.endswith(period):
            continue
        log = case / "investigation-log.jsonl"
        if not log.is_file() or log.resolve() != log or not log.is_relative_to(workspace):
            continue
        rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        result["declined_drafts"] += sum(row.get("action") == "review_report" and row.get("passed") is False for row in rows)
        reviews = [r for r in rows if r.get("action") == "department_review_cycle" and r["period"][-7:] == period]
        if not reviews:
            continue
        last = reviews[-1]
        work = last["work"]
        roles = {k: set(v["files"]) for k, v in work.get("roles", {}).items() if v.get("status", "checked") == "checked"}
        exchanges = work.get("challenges", [])
        challenged = {x.get(k) for x in exchanges for k in ("from", "to")}
        cfo = work.get("cfo", {})
        verified = (len(exchanges) > 0 and len(exchanges) == len(cfo.get("rulings", []))
                    and set(roles) == challenged and all(x["from"] != x["to"] and x.get("response") and x.get("question")
                                                        and x["file"] in roles[x["from"]] and x["reply_file"] in roles[x["to"]]
                                                        for x in exchanges))
        manifest = json.loads((case / "evidence-manifest.json").read_text(encoding="utf-8"))
        valid = {e["evidence_id"]: e["filename"] for e in manifest["evidence"]
                 if originals.get(e["filename"]) == e["sha256"] and e["filename"] not in changed}
        digest = last.get("answer_hash")
        match = next((r for r in reversed(rows) if digest and r.get("passed") and r.get("owner_sha256") == digest
                      and r.get("owner_file") and intact(case, r["owner_file"], digest)), None)
        registered = {valid[k] for r in rows if r.get("action") == "analysis" and r.get("answer_hash") == digest
                      for k in r.get("evidence_ids", []) if k in valid and r.get("evidence_hashes", {}).get(k) == originals[valid[k]]}
        source_match = all(f in registered and last["hashes"].get(f) == originals[f] for files in roles.values() for f in files)
        kept = [k for k, item in last.get("preserved", {}).items() if item.get("evidence")
                and set(item["evidence"]) <= valid.keys() and intact(case, item["file"], item["sha256"])]
        full = next((r for r in reversed(reviews) if r["scope"] == "full"), None)
        result.update(review_period=last["period"], scope=last["scope"], full_status=full["status"] if full else "absent",
                      roles=sorted(roles), challenges_verified=verified, exchanges=len(exchanges),
                      checked_text_in_reply=bool(match and " ".join((case / match["owner_file"]).read_text(encoding="utf-8").split()) in " ".join(response.split())),
                      outcomes={k: v.get("actual", "unverified") for k, v in work.get("outcomes", {}).items()},
                      deliverables=kept, status=last["status"], source_match=source_match, saved_answer=bool(match),
                      passed=bool(not changed and last["status"] == "complete" and match and verified and source_match
                                  and cfo.get("recommendation") and (step == 1 or kept)))
    result["checked_full_reply"] = bool(result["passed"] and result["checked_text_in_reply"] and result.get("scope") == "full")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("company", choices=("River", "Orchid", "Luz"))
    parser.add_argument("step", type=int)
    parser.add_argument("records", type=Path)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("response", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.snapshot.resolve(), args.records.resolve(), args.company, args.step,
                           args.response.read_text(encoding="utf-8")), indent=2))
