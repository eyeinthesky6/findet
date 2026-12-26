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
from finance_department import ROLES, SPECIALIST_FIELDS, catalog
from finmath import FinDataError, sha256_file
from state_store import stable_hash

Row = dict[str, Any]
ACTION = "department_review_cycle"
FULL = re.compile(r"\b(?:(?:all|every|each|whole|entire)\s+(?:finance\s+)?departments?|"
                  r"(?:full|complete|comprehensive|company.wide|end.to.end)\s+(?:(?:business|financial|finance|department)\s+)?review"
                  r"|review (?:the )?(?:whole|entire) (?:business|company)|(?:month.end|monthly|quarterly|annual) "
                  r"(?:(?:business|financial|finance) )?(?:review|close))\b", re.I)
OUTPUT = re.compile(r"\b(?:save|prepare|write|create|leave|draft|produce)\s+(?:me\s+)?(?:a |an |the )?"
                    r"(?:(?:separate |standalone |private |draft )+(?:[\w-]+ ){0,3}(?:note|memo|report|sop|procedure|model|forecast|workbook)"
                    r"|(?:short |brief |reusable )?(?:(?:manager|team) )?(?:note|memo|sop|procedure|checklist|worksheet)"
                    r"|something (?:my |the |our )?(?:team|manager|staff) can (?:keep |re)?use)\b", re.I)
PLACEHOLDER = re.compile(r"(?:still investigating|to decide|not (?:yet )?reviewed|under review|to be (?:decided|confirmed|determined)|"
                         r"pending review|no response|will check|todo|tbd|n/?a)[.! ]*", re.I)
DECISION = re.compile(r"\b(?:should (?:we|i)|can (?:we|i)(?: afford to)?|do we|is it safe to)\s+(?:expand|borrow|acquire|invest|hire|make payroll|pay (?:the )?new (?:bank|account|beneficiary)|"
                      r"close the (?:month|books)|release (?:the )?(?:payments?|payroll)|buy the business)\b", re.I)


def scope(request: Row) -> str:
    question = request["question"]
    if "review" in request and not isinstance(request["review"], dict):
        raise FinDataError("Write review as an object. See references/full-review.md.")
    if re.search(r"\breview\b.{0,60}\b(?:finances|company|business)\b.{0,45}\b(?:end.to.end|in full)\b", question, re.I):
        return "full"
    if FULL.search(question) or asks_overall(question) or re.search(
            r"\b(?:where do we stand(?! (?:on|with|regarding))|(?:new|latest) records\b.*\b(?:changed|doing))\b",
            question, re.I):
        return "full"
    if (DECISION.search(question) or OUTPUT.search(question)) and "review" not in request:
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
    locations = {}
    for case, entry in departments._entries(root, business):
        if entry.get("action") == ACTION and entry.get("key"):
            key = entry["key"]
            if entry["timestamp"] >= latest.get(key, {}).get("timestamp", ""):
                latest[key] = entry
                locations[key] = case
    for key, entry in latest.items():
        if entry["status"] == "complete" and entry.get("preserved"):
            case = locations[key]
            manifest = cases.read_json(case / "evidence-manifest.json")
            if any(finance_review.locate(case, item, manifest)["status"] != "private_unchecked"
                   for item in entry["preserved"].values()):
                entry.update(status="recheck_sources", remaining=["Recheck the preserved deliverable and supporting sources."])
    return latest


def pending(latest: dict[str, Row]) -> dict[str, Row]:
    measured = {key for row in latest.values() if row["status"] == "complete"
                for key, item in row["work"].get("outcomes", {}).items() if item.get("figure") and item.get("definition")
                and item["definition"] == latest.get(key, {}).get("work", {}).get("strategy", {}).get("definition")}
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
                         "scope": item["scope"], "roles": [k for k, r in item["work"]["roles"].items()
                                                          if r.get("status", "checked") == "checked"],
                         "not_assessed": _gaps(item["work"]["roles"]),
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
    return all(isinstance(item.get(k), str) and len(item[k].strip().split()) >= 2
               and not PLACEHOLDER.fullmatch(" ".join(item[k].split())) for k in keys)


def definition(item: Row, known: dict[str, Row], request: Row) -> str:
    """Compare measurement recipes across periods, allowing a simple display alias."""
    uses = item.get("uses", [])
    if len(uses) == 1 and item.get("calc") == uses[0]:
        return definition(known[uses[0]], known, request)
    spec = next((f for f in request.get("figures", []) if isinstance(f, dict) and f.get("label") == item["label"]), {})
    recipe = {k: v for k, v in spec.items() if k not in {"from", "label", "why", "date_column"}}
    return stable_hash([item["label"].strip().casefold(), item["kind"], item.get("measure"), item.get("taken"),
                        item.get("calc"), recipe, [definition(known[name], known, request) for name in uses]])


def preserve(cycle: Row, case: Path, sources: list[Row]) -> None:
    """Bind private outputs to this review and its evidence before allowing sign-off."""
    files = cycle["work"]["deliverables"]
    if not files:
        return
    with cases.dir_lock(case):
        manifest = cases.read_json(case / "evidence-manifest.json")
        for purpose, name in files.items():
            path = finance_review._local(case, case / "working" / "deliverables" / name)
            if not path.is_file() or not path.stat().st_size or (path.suffix.lower() in {".txt", ".md"} and not path.read_bytes().strip()):
                cycle["remaining"].append(f"Save {purpose} in working/deliverables/{name}")
                cycle["status"] = "in_progress"
                continue
            receipt = finance_review.keep(case, manifest, path, purpose, [s["evidence_id"] for s in sources])
            if receipt["status"] != "private_unchecked":
                raise FinDataError("Recheck the preserved file and sources before completing the review.")
            cycle.setdefault("preserved", {})[purpose] = receipt


def dated(item: Row, period: str) -> bool:
    try:
        return date.fromisoformat(item["due"]).isoformat()[:7] >= period[-7:]
    except (KeyError, ValueError, TypeError):
        return False


def prepare(request: Row, root: Path | None, records: Path, known: dict[str, Row], case: Path | None) -> Row:
    """Validate the cumulative work. Recommendations are always supplied afresh."""
    mode = scope(request)
    update = request.get("review", {})
    if not isinstance(update, dict) or set(update) - {"scope", "roles", "leads", "challenges", "strategy", "cfo", "outcomes", "deliverables", "assurance"}:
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
    files_requested = update.get("deliverables", prior.get("deliverables", {}))
    if (not isinstance(files_requested, dict) or any(
            not purpose.strip() or not isinstance(name, str) or not name.strip() or name.startswith((".", "~"))
            or any(c in name for c in "/\\:") or Path(name).name != name for purpose, name in files_requested.items())
            or len({n.casefold() for n in files_requested.values()}) != len(files_requested)):
        raise FinDataError("Map each review.deliverables purpose to a distinct plain filename inside working/deliverables.")
    work["deliverables"] = files_requested
    if (OUTPUT.search(request["question"]) and not files_requested) or prior.get("deliverables", {}).keys() - files_requested.keys():
        remaining.append("List the separate output in review.deliverables and save it in the case under working/deliverables")
    roles = work["roles"]
    if set(roles) - (set(ROLES) - {"cfo"}):
        raise FinDataError("Use department names from the catalog. Put CFO judgment in review.cfo.")
    required = set(roles)
    if mode == "full":
        required.update(mapped)
        required.update(item["for"] for item in leads.values())
        if missing_roles := set(ROLES) - required - {"cfo"}:
            remaining.append("Review or explain why these roles do not apply in review.roles: " + ", ".join(sorted(missing_roles)))
    else:
        leads = {k: v for k, v in leads.items() if v["for"] in roles}
    checked: dict[str, set[str]] = {}
    accounted: set[str] = set()
    for name in sorted(required):
        row = roles.get(name, {})
        status = row.get("status", "checked")
        files = row.get("files", [])
        issues = row.get("issues", [])
        if not isinstance(issues, list) or any(
                not isinstance(item, dict) or not words(item, "finding", "next")
                or not isinstance(item.get("locator"), str) or not item["locator"].strip()
                or not isinstance(files, list) or item.get("file") not in files for item in issues):
            remaining.append(f"{name}: link each issue to an examined file, locator, finding and next step")
        if not isinstance(files, list) or any(not isinstance(f, str) or f not in hashes for f in files):
            remaining.append(f"{name}: name only files in the records folder")
            continue
        if status in ("blocked", "deferred") and words(row, "reason") and row.get("owner") and dated(row, period):
            blocked[name] = row["reason"]
        elif status == "excluded" and words(row, "reason") and (files or not mapped.get(name)):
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
                or (x["file"] == x["reply_file"] == request.get("currency_from") and len(hashes) > 1)
                or (mapped.get(a) and x["file"] not in mapped[a] and mapped.get(b) and x["reply_file"] not in mapped[b])
                or x["question"].strip() == x["response"].strip() or x.get("result") not in ("upheld", "revised", "disputed")):
            remaining.append(f"Repair challenge {i + 1} with two checked roles, their evidence, question, response and result")
        else:
            challenged.update((a, b))
    assurance = update.get("assurance", None if changed or exchanges != prior.get("challenges") else prior.get("assurance"))
    if assurance is not None:
        if (not isinstance(assurance, dict) or assurance.get("mode") not in ("host_peer", "self")
                or not words(assurance, "coverage", "dissent", "resolution")
                or not isinstance(assurance.get("open"), list)
                or any(not isinstance(item, str) or not item.strip() for item in assurance["open"])):
            raise FinDataError("Provide assurance mode, coverage, dissent, resolution and an open list.")
        work["assurance"] = assurance
        remaining.extend("Resolve the reviewer's objection: " + item for item in assurance["open"])
    elif prior.get("assurance"):
        remaining.append("Repeat the coverage review after changing findings or exchanges")
        work["assurance"] = {**prior["assurance"], "open": ["Repeat coverage on the changed work"]}
    unchallenged = checked.keys() - challenged
    if not challenged or unchallenged:
        remaining.append("Challenge the findings of " + (", ".join(sorted(unchallenged)) if challenged else "at least two different departments"))
    strategy = update.get("strategy", {} if changed else prior.get("strategy", {}))
    if not isinstance(strategy, dict):
        raise FinDataError("Write review.strategy as an object.")
    strategy = dict(strategy)
    work["strategy"] = strategy
    baseline = known.get(str(strategy.get("baseline", "")))
    if (not words(strategy, "gap", "do_nothing", "trial", "downside") or not isinstance(strategy.get("metric"), str)
            or strategy["metric"].strip().casefold() != str(strategy.get("baseline")).strip().casefold()
            or not strategy.get("owner") or not dated(strategy, period) or not baseline
            or strategy["do_nothing"] == strategy["trial"]):
        remaining.append("Compare doing nothing with a reversible trial, using a checked baseline, owner, same metric label and due date")
    elif baseline:
        strategy.update(value=baseline["result"], kind=baseline["kind"], definition=definition(baseline, known, request))
    # An earlier draft of this same answer cannot discharge its own follow-up on retry.
    others = {k: row for k, row in latest.items() if k != key and row["period"][-7:] <= period[-7:]}
    due = {k: v for k, v in pending(others).items() if v["period"][-7:] < period[-7:] and v["due"][:7] <= period[-7:]}
    for ref, earlier in due.items():
        outcome = dict(work["outcomes"].get(ref, {}))
        actual = known.get(str(outcome.get("figure", "")))
        if (actual and currency == earlier["currency"] and currency not in ("NOT STATED", "UNKNOWN") and words(outcome, "assessment")
                and definition(actual, known, request) == earlier.get("definition")
                and _remeasured(actual, known, records, hashes, latest[ref], earlier, period)):
            work["outcomes"][ref] = outcome
            outcome.update(definition=earlier["definition"], actual=actual["result"], baseline=earlier["value"], metric=earlier["metric"])
        elif words(outcome, "missing"):
            work["outcomes"][ref] = {"missing": outcome["missing"]}
        else:
            remaining.append(f"Check the outcome of {ref} using the same measure and filters in later evidence or state what is still missing")
    work["outcomes"] = {k: v for k, v in work["outcomes"].items() if k in due}
    cfo = update.get("cfo", {})
    if conflicts and (not isinstance(cfo, dict) or not isinstance(cfo.get("options"), dict)
                      or any(not words(cfo["options"], ref) for ref in conflicts)):
        remaining.append("Compare each disputed option with finance_decisions.py compare and rule on each ID in cfo.options")
    if (not isinstance(cfo, dict) or not words(cfo, "recommendation", "why", "assumption", "reverse_if")
            or len({cfo[k].strip().casefold() for k in ("why", "assumption", "reverse_if")}) != 3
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


def _remeasured(actual: Row, known: dict[str, Row], records: Path, hashes: dict[str, str],
                original: Row, earlier: Row, period: str) -> bool:
    """An overlapping review still owes a follow-up. Never substitute old rows for later evidence."""
    months: set[str] = set()
    for leaf in figures._leaves(actual, known):
        covered = figures._own_months(leaf)
        if not covered or not any(f in hashes and original["hashes"].get(f) != hashes[f] for f in _sources(leaf, records)):
            return False
        months.update(covered)
    return bool(months and min(months) > earlier["period"][-7:]
                and min(months) >= max(period[:7], earlier["due"][:7]) and max(months) <= period[-7:])


def _sources(item: Row, records: Path) -> list[str]:
    return [p.relative_to(records).as_posix() for key in ("path", "document")
            if item.get(key) and (p := figures.real_file(Path(item[key]))).is_relative_to(records)]


def _gaps(roles: Row) -> list[str]:
    return [k for k in ROLES if k != "cfo" and (k not in roles or roles[k].get("status", "checked") != "checked")]


def describe(entry: Row) -> Row:
    result = {k: entry[k] for k in ("key", "scope", "status", "remaining", "blocked", "reopened", "conflicts")}
    result["not_assessed"] = _gaps(entry["work"]["roles"])
    result["excluded"] = {k: r.get("reason") for k, r in entry["work"]["roles"].items() if r.get("status") == "excluded"}
    result["complete"] = entry["status"] == "complete"
    if entry.get("preserved") and not result["complete"]:
        result["drafts"] = entry["preserved"]
    if result["complete"]:
        result.update(preserved=entry.get("preserved", {}), recommendation=entry["work"]["cfo"]["recommendation"], follow_up=entry["work"]["strategy"],
                      outcomes=entry["work"]["outcomes"], execution_authorized=False)
    else:
        roles = catalog([])["roles"]
        active = set(entry["work"]["roles"]) | {"cfo"}
        if entry["scope"] == "full":
            active.update(set(ROLES) - set(entry["work"]["roles"]))
            active.update(entry["mapped"])
        result["role_checks"] = {k: {f: role["review_guidance"][f] for f in SPECIALIST_FIELDS}
                                 for k, role in catalog(sorted(active))["roles"].items()}
        result.update(files=entry["mapped"], unmapped=entry["unmapped"], leads=entry["leads"], outcomes_due=entry["due"],
                      questions={k: v["owner_question"] for k, v in roles.items() if k != "cfo"},
                      progress=entry["work"], guide="references/full-review.md")
    return result
