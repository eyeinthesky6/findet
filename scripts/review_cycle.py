"""One agent's department work, challenge and decision, scoped to a checked owner answer."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

import answer_figures as figures
import case_manager as cases
import department_reviews as departments
import finance_review
import suspicious_leads
from answer_wording import asks_overall
from finance_close import open_repairs
from finance_decisions import FinanceDecisions
from finance_department import ROLES, catalog
from finmath import FinDataError, sha256_file
from state_store import stable_hash

Row = dict[str, Any]
ACTION = "department_review_cycle"
FULL = re.compile(r"\b(?:(?:all|every|each|whole|entire)\s+(?:finance\s+)?departments?|"
                  r"(?:full|complete|comprehensive|company.wide|end.to.end)\s+(?:(?:business|financial|finance|department)\s+)?review"
                  r"|review (?:the )?(?:whole|entire) (?:business|company)|(?:month.end|monthly|quarterly|annual) "
                  r"(?:(?:business|financial|finance) )?(?:review|close))\b", re.I)
DECISION = re.compile(r"\b(?:should (?:we|i)|can (?:we|i) afford to|do we)\s+(?:expand|borrow|acquire|invest|"
                      r"close the (?:month|books)|release (?:the )?(?:payments?|payroll)|buy the business)\b", re.I)


def scope(request: Row) -> str:
    question = request["question"]
    if "review" in request and not isinstance(request["review"], dict):
        raise FinDataError("Write review as an object. See references/full-review.md.")
    if FULL.search(question) or asks_overall(question) or re.search(
            r"\b(?:where do we stand(?! (?:on|with|regarding))|(?:new|latest) records\b.*\b(?:changed|doing))\b",
            question, re.I):
        return "full"
    if DECISION.search(question) and "review" not in request:
        return "decision"
    if "review" not in request:
        return ""
    value = request["review"]
    if not isinstance(value, dict) or value.get("scope", "full") not in ("full", "decision"):
        raise FinDataError('Use "review": {"scope":"full"} or "decision".')
    return str(value.get("scope", "full"))


def history(root: Path, business: str) -> dict[str, Row]:
    """Latest snapshot per question. A different period cannot inherit a sign-off."""
    latest: dict[str, Row] = {}
    if not business.strip():
        return latest
    for _, entry in departments._entries(root, business):
        if entry.get("action") == ACTION and entry.get("key"):
            key = entry["key"]
            if entry["timestamp"] >= latest.get(key, {}).get("timestamp", ""):
                latest[key] = entry
    return latest


def pending(latest: dict[str, Row]) -> dict[str, Row]:
    measured = {key for row in latest.values() if row["status"] == "complete"
                for key, item in row["work"].get("outcomes", {}).items() if item.get("figure")}
    return {k: {"period": e["period"], "currency": e["currency"], **e["work"]["strategy"]}
            for k, e in latest.items() if e["status"] == "complete" and k not in measured}


def handoff(root: Path, business: str, *, stale_period: str = "") -> Row:
    latest = history(root, business)
    if not latest:
        return {}
    for item in latest.values():
        if stale_period == item["period"] and item["status"] == "complete":
            item.update(status="recheck_sources", remaining=["Check the changed source before relying on this decision."])
    return {"reviews": [{**{k: item[k] for k in ("key", "period", "question", "status", "remaining", "blocked")},
                         "scope": item["scope"], "roles": list(item["work"]["roles"]),
                         "checked_answer": item.get("answer_hash") if item["status"] == "complete" else None,
                         "follow_up": {name: row for field in ("roles", "leads") for name, row in item["work"][field].items()
                                       if name in item["blocked"]}}
                        for item in latest.values()], "verify_outcomes": pending(latest),
            "next": "Resume the same question and records with quick_answer.py. Recheck inputs before relying on earlier results."}


def inventory(records: Path) -> tuple[dict[str, str], dict[str, list[str]], dict[str, Row]]:
    tables, others = departments._folder(records)
    names = {n.split("#")[0] for n, _ in tables} | set(others)
    hashes = {}
    for name in sorted(names):
        path = records / name
        if path.resolve() != path or not path.is_relative_to(records) or not path.is_file():
            raise FinDataError(f"Check the source path for {name}.")
        hashes[name] = sha256_file(path)
    found = suspicious_leads.review(suspicious_leads.tables_in(records, figures.all_tables(records)), each=None)
    return hashes, departments.records_by_department(tables, others), {
        stable_hash(item)[:12]: item for item in found["found"]}


def words(item: Row, *keys: str) -> bool:
    return all(isinstance(item.get(k), str) and len(item[k].strip().split()) >= 2 for k in keys)


def dated(item: Row, period: str) -> bool:
    try:
        return date.fromisoformat(item["due"]).isoformat()[:7] >= period[-7:]
    except (KeyError, ValueError, TypeError):
        return False


def prepare(request: Row, root: Path | None, records: Path, known: dict[str, Row], case: Path | None) -> Row:
    """Validate the cumulative work. Recommendations are always supplied afresh."""
    mode = scope(request)
    update = request.get("review", {})
    if not isinstance(update, dict) or set(update) - {"scope", "roles", "leads", "challenges", "strategy", "cfo", "outcomes"}:
        raise FinDataError("See references/full-review.md for the review fields.")
    period = str(request["period"])
    currency = str(request["currency"]).upper()
    hashes, mapped, leads = inventory(records)
    mapped.pop("cfo", None)
    latest = history(root, request["business"]) if root else {}
    key = stable_hash([str(case), request["question"], period, currency, str(records), mode])[:16]
    previous = latest.get(key, {})
    unchanged = previous.get("hashes") == hashes
    prior = previous.get("work", {}) if unchanged else {}
    work: Row = {}
    remaining: list[str] = []
    blocked: dict[str, str] = {}
    for field in ("roles", "leads", "outcomes"):
        data = update.get(field, {})
        if not isinstance(data, dict) or any(not isinstance(item, dict) for item in data.values()):
            raise FinDataError(f"Write review.{field} as an object of named entries.")
        work[field] = {**prior.get(field, {}), **data}
    roles = work["roles"]
    if set(roles) - (set(ROLES) - {"cfo"}):
        raise FinDataError("Use department names from the catalog. Put CFO judgment in review.cfo.")
    required = set(roles)
    if mode == "full":
        required.update(mapped)
        required.update(item["for"] for item in leads.values())
    else:
        leads = {k: v for k, v in leads.items() if v["for"] in roles}
    checked: dict[str, set[str]] = {}
    accounted: set[str] = set()
    for name in sorted(required):
        row = roles.get(name, {})
        status = row.get("status", "checked")
        files = row.get("files", [])
        if not isinstance(files, list) or any(not isinstance(f, str) or f not in hashes for f in files):
            remaining.append(f"{name}: name only files in the records folder")
            continue
        if status in ("blocked", "deferred") and words(row, "reason") and row.get("owner") and dated(row, period):
            blocked[name] = row["reason"]
        elif status == "excluded" and words(row, "reason") and files:
            accounted.update(files)
        elif status == "checked" and files and words(row, "finding"):
            checked[name] = set(files)
            accounted.update(files)
        else:
            remaining.append(f"{name}: record finding and files or explain the gap")
        if mode == "full" and (missing := set(mapped.get(name, [])) - set(files)):
            remaining.append(f"{name}: account for {', '.join(sorted(missing))}")
    if mode == "full" and (unassigned := hashes.keys() - accounted - {f for name in blocked for f in roles[name].get("files", [])}):
        remaining.append("Assign unexamined files: " + ", ".join(sorted(unassigned)))
    for ref, lead in leads.items():
        row = work["leads"].get(ref, {})
        if row.get("status") in ("blocked", "deferred") and words(row, "reason") and row.get("owner") and dated(row, period):
            blocked[ref] = row["reason"]
        elif (row.get("status") not in ("explained", "confirmed") or not words(row, "finding")
              or row.get("file") not in checked.get(lead["for"], set())):
            remaining.append(f"Resolve {ref} against {lead['for']} evidence")
    if set(work["leads"]) - leads.keys():
        remaining.append("Remove unknown lead IDs and check the current evidence")
        work["leads"] = {k: v for k, v in work["leads"].items() if k in leads}
    conflicts: list[str] = []
    if case:
        manifest = cases.read_json(case / "evidence-manifest.json")
        view = finance_review.overview(case, manifest, finance_review.events(case))
        if holds := open_repairs(case):
            remaining.append("Verify repairs for " + ", ".join(sorted(holds)))
        if manifest["case_meta"].get("review_scope") and cases.resolve_case_store_settings(manifest)[0]:
            conflicts = sorted({r["decision_id"] for r in FinanceDecisions(case, read_only=True).snapshot(live=True)
                                if r.get("compare_with")})
        if view.get("open"):
            remaining.append(f"Assess {view['open']} open case leads with finance_review.py show and assess")
    # Changing either side invalidates a previously accepted exchange.
    changed = any(prior.get(k) != work[k] for k in ("roles", "leads"))
    exchanges = update.get("challenges", [] if changed else prior.get("challenges", []))
    if not isinstance(exchanges, list) or any(not isinstance(x, dict) for x in exchanges):
        raise FinDataError("Write review.challenges as a list of exchanges.")
    work["challenges"] = exchanges
    challenged: set[str] = set()
    for i, x in enumerate(exchanges):
        a, b = x.get("from"), x.get("to")
        if (not isinstance(a, str) or not isinstance(b, str) or a == b or a not in checked or b not in checked or x.get("file") not in checked[a]
                or x.get("reply_file") not in checked[b] or not words(x, "question", "response")
                or x["question"].strip() == x["response"].strip() or x.get("result") not in ("upheld", "revised", "disputed")):
            remaining.append(f"Repair challenge {i + 1} with two checked roles, their evidence, question, response and result")
        else:
            challenged.update((a, b))
    unchallenged = checked.keys() - challenged
    if not challenged or unchallenged:
        remaining.append("Challenge the findings of " + (", ".join(sorted(unchallenged)) if challenged else "at least two different departments"))
    strategy = update.get("strategy", {} if changed else prior.get("strategy", {}))
    if not isinstance(strategy, dict):
        raise FinDataError("Write review.strategy as an object.")
    work["strategy"] = strategy
    baseline = known.get(str(strategy.get("baseline", "")))
    if (not words(strategy, "gap", "do_nothing", "trial", "downside") or not strategy.get("metric")
            or not strategy.get("owner") or not dated(strategy, period) or not baseline
            or strategy["do_nothing"] == strategy["trial"]):
        remaining.append("Compare doing nothing with a reversible trial, using a checked baseline, owner, metric and due date")
    elif baseline:
        strategy.update(value=baseline["result"], kind=baseline["kind"])
    # An earlier draft of this same answer cannot discharge its own follow-up on retry.
    others = {k: row for k, row in latest.items() if k != key and row["period"][-7:] <= period[-7:]}
    due = {k: v for k, v in pending(others).items() if v["period"][-7:] < period[:7] and v["due"][:7] <= period[-7:]}
    for ref, earlier in due.items():
        outcome = work["outcomes"].get(ref, {})
        actual = known.get(str(outcome.get("figure", "")))
        if (actual and currency == earlier["currency"] and currency not in ("NOT STATED", "UNKNOWN") and words(outcome, "assessment")
                and actual["kind"] == earlier.get("kind", actual["kind"])
                and any(f in hashes and latest[ref]["hashes"].get(f) != hashes[f]
                        for leaf in figures._leaves(actual, known)
                        if any(period[:7] <= m <= period[-7:] for m in figures._own_months(leaf))
                        for f in _sources(leaf, records))):
            outcome.update(actual=actual["result"], baseline=earlier["value"], metric=earlier["metric"])
        elif words(outcome, "missing"):
            work["outcomes"][ref] = {"missing": outcome["missing"]}
        else:
            remaining.append(f"Check the outcome of {ref} against later evidence or state what is still missing")
    work["outcomes"] = {k: v for k, v in work["outcomes"].items() if k in due}
    cfo = update.get("cfo", {})
    if conflicts and (not isinstance(cfo, dict) or not isinstance(cfo.get("options"), dict)
                      or any(not words(cfo["options"], ref) for ref in conflicts)):
        remaining.append("Compare each disputed option with finance_decisions.py compare and rule on each ID in cfo.options")
    if (not isinstance(cfo, dict) or not words(cfo, "recommendation", "why", "assumption", "reverse_if")
            or cfo["recommendation"] not in str(request.get("answer", ""))
            or not isinstance(cfo.get("rulings"), list) or len(cfo["rulings"]) != len(exchanges)
            or not all(words({"r": r}, "r") for r in cfo["rulings"])):
        remaining.append("CFO must weigh each challenge, give reasons, assumptions and reversal test, and include the recommendation in the answer")
    else:
        work["cfo"] = cfo
    return {"action": ACTION, "tool": "quick_answer.py", "key": key, "period": period, "currency": currency,
            "question": request["question"], "folder": str(records), "hashes": hashes, "scope": mode,
            "work": work, "conflicts": conflicts, "remaining": remaining, "blocked": blocked, "leads": leads, "mapped": mapped, "due": due,
            "unmapped": sorted(hashes.keys() - {f for files in mapped.values() for f in files}),
            "reopened": bool(previous and not unchanged), "status": "in_progress" if remaining else "blocked" if blocked else "ready"}


def _sources(item: Row, records: Path) -> list[str]:
    return [p.relative_to(records).as_posix() for key in ("path", "document")
            if item.get(key) and (p := figures.real_file(Path(item[key]))).is_relative_to(records)]


def describe(entry: Row) -> Row:
    result = {k: entry[k] for k in ("key", "scope", "status", "remaining", "blocked", "reopened", "conflicts")}
    result["not_assessed"] = [n for n in ROLES if n != "cfo" and n not in entry["work"]["roles"]]
    result["complete"] = entry["status"] == "complete"
    if result["complete"]:
        result.update(recommendation=entry["work"]["cfo"]["recommendation"], follow_up=entry["work"]["strategy"],
                      outcomes=entry["work"]["outcomes"], execution_authorized=False)
    else:
        roles = catalog([])["roles"]
        result.update(files=entry["mapped"], unmapped=entry["unmapped"], leads=entry["leads"], outcomes_due=entry["due"],
                      questions={k: v["owner_question"] for k, v in roles.items() if k != "cfo"},
                      progress=entry["work"], guide="references/full-review.md")
    return result
