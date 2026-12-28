#!/usr/bin/env python3
"""Calculate, check and save an ordinary owner answer in one command.

The request file names each figure and where it comes from. Without "answer" the command only shows the figures.
With "answer" it saves the sources and working, runs the normal review and returns the owner's text or every problem.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from decimal import DecimalException
from pathlib import Path
from typing import Any

import answer_figures as figures
import case_manager as cases
import department_report
import department_reviews
import review_cycle
import tax_position as tax
import workspace_memory
from checks.statutory_common import TAX_REVIEW_NOTE, tax_review_scope
from answer_wording import asks_overall, standing_words
from finance_memory import owner_rules, remember_rules, rule_problems
from finmath import FinDataError, atomic_write_bytes, configured_workspace, sha256_file, workspace_write_path
from jurisdictions import normalize_jurisdiction
from review_report import review_case_deliverables
from security_guard import validate_safe_input_file
from state_store import stable_hash

Row = dict[str, Any]
_KEYS = {"question", "business", "period", "currency", "records", "figures", "answer", "case_dir", "date_order", "currency_from", "remember", "country", "differences", "departments", "review"}
EXAMPLE: Row = {
    "question": "What did July's payroll cost us, and what is still to pay?",
    "business": "Example Traders", "period": "2026-07", "currency": "INR",
    "records": "/workspace/records/2026-07",
    "figures": [
        {"label": "Gross pay", "from": "payroll_register.csv", "sum": "Gross_Pay"},
        {"label": "Employer fund", "from": "payroll_register.csv", "sum": "Employer_Fund"},
        {"label": "Payroll cost", "calc": "{Gross pay} + {Employer fund}"},
        {"label": "Staff paid", "from": "payroll_register.csv", "count": "rows", "where": {"Net_Pay": ">0"}},
        {"label": "Asha net pay", "from": "payroll_register.csv", "where": {"Emp_Code": "E07"}, "column": "Net_Pay"},
        {"label": "Fund due date", "from": "compliance_calendar.csv", "where": {"Key": "payroll"}, "column": "Due_Date"},
        {"label": "Owed", "from": "customer_open_items.csv", "sum": "Outstanding", "by": "Customer"},
    ],
    "answer": "July payroll cost {Payroll cost} for {Staff paid} staff. The employer fund of {Employer fund} is due on {Fund due date}. "
              "I have not seen proof that it was paid.",
}
_QUESTIONS = Path(__file__).resolve().parents[1] / "references" / "owner-questions.md"
_PLACEHOLDER = re.compile(r"\bplaceholder\b|\blorem\s+ipsum\b", re.I)
_FILLER = re.compile(r"\b(?:todo|tbd|tbc|draft|test|dummy|answer(?:\s+(?:here|goes))?|text|x{2,})\b|\.{3}", re.I)
# Words that describe FinDet's own checks. An owner has no use for them.
_INTERNAL = re.compile(
    r"\bEV-\d+\b|\b\d+\s+(?:errors?|warnings?)\b|\b(?:amounts?|figures?)\s+checked\b|\breview gate\b|\bworking json\b"
    r"|\breview (?:passed|failed)\b|\bfindet-cases\b|\bcase folder\b|\bevidence[- ]manifest\b", re.I)
_FIXES = {
    "ungrounded_summary_amount": "Every amount in the answer needs a figure. Add one with its file and rows, use an existing {name}, or remove the amount.",
    "unsupported_quantity": "Each number needs a count or percent figure whose label shares a word with the sentence, or must be removed. "
                            "Dates, document numbers found in the records and list numbers are already accepted.",
    "ambiguous_owner_number": "Write the currency before the amount, or set \"currency\" to \"not stated\" if the records do not state one.",
    "false_clearance_with_gaps": "Say what was checked and what was not, instead of giving an overall all-clear.",
    "owner_text_format": "Use plain sentences without tables, quotes, code blocks or links.",
    "evidence_integrity": "A record behind this answer changed after it was registered. Check which version is right. Then use the corrected file under a new name, "
                          "or register it with case_manager.py add-evidence --corrected-version.",
    "unsupported_status": "Only say paid, settled, filed or submitted beside a figure from the bank, payment or filing record that shows it.",
    "accusatory_language": "State the observation, such as a missing record or an unusual payment, and the check to make.",
    "unbound_decision": "Write it as your suggestion, not as something the owner decided.",
}


def _read(path: Path) -> Row:
    if str(path) == "-":
        raw = sys.stdin.buffer.read(262145)
        if len(raw) > 262144:
            raise FinDataError("The request is too large.")
    else:
        validate_safe_input_file(path, max_bytes=262144, error_cls=FinDataError)
        raw = path.read_bytes()
    try:
        # Numbers stay as written, never as binary fractions.
        request = json.loads(raw.decode("utf-8-sig"), parse_float=str)
    except json.JSONDecodeError as exc:
        raise FinDataError(f"The request file is not valid JSON at line {exc.lineno}: {exc.msg}.") from exc
    if not isinstance(request, dict):
        raise FinDataError("The request file must hold one JSON object. See --template.")
    return request


def _country(given: str) -> str:
    """The two-letter code of a country given by its code or by a name that FinDet knows."""
    if len(given) == 2:
        return given.upper()
    try:
        return normalize_jurisdiction(given).replace("UK", "GB")
    except ValueError:
        return ""


def _setup_problems(request: Row) -> list[str]:
    found = [f"Add \"{key}\"." for key in ("question", "business", "period", "records") if not str(request.get(key) or "").strip()]
    if unknown := sorted(set(request) - _KEYS):
        found.append(f"Unknown field {', '.join(unknown)}. Use: {', '.join(sorted(_KEYS))}.")
    if request.get("period") and not figures.months_in(str(request["period"])):
        found.append("Write \"period\" as YYYY-MM, or \"YYYY-MM to YYYY-MM\".")
    # For a sales tax question the figures can come from the records alone.
    if not isinstance(request.get("figures"), list) or not request["figures"] and not tax.asks_tax(str(request.get("question") or "")):
        found.append("Add \"figures\": a list with at least one figure. See --template.")
    if str(request.get("currency") or "").strip().casefold() not in {"not stated", "unknown"} and not re.fullmatch(
            r"[A-Za-z]{3}", str(request.get("currency") or "").strip()):
        found.append("Set \"currency\" to its three-letter code, or \"not stated\" when the records do not show one.")
    if request.get("records") and not Path(str(request["records"])).expanduser().is_dir():
        found.append(f"The records folder {request['records']} does not exist.")
    if (country := str(request.get("country") or "").strip()) and not re.fullmatch(r"[A-Za-z]{2}", country) and not _country(country):
        found.append("Write \"country\" as its two-letter code, such as IN, AE, GB or US.")
    if request.get("departments") is not None:
        try:
            department_reviews.check_names(request["departments"])
        except FinDataError as exc:
            found.append(str(exc))
    return found


def _is_placeholder(answer: str) -> bool:
    """A stand-in such as 'placeholder {Sales}' asks for a preview. It is not an answer to save."""
    words = re.findall(r"[^\W\d_]{2,}", re.sub(r"\{[^{}]*\}", " ", answer))
    return bool(_PLACEHOLDER.search(answer)) or not words or len(words) <= 6 and bool(_FILLER.search(answer))


def _questions() -> list[str]:
    """The finance questions that code cannot settle. The agent picks the ones that matter for this owner."""
    return [line for line in _QUESTIONS.read_text(encoding="utf-8").splitlines() if re.match(r"\d+\. |- ", line)]


def _internal_wording(text: str) -> list[str]:
    return [f"'{m[0]}' describes the checking, not the business. Leave it out."
                for m in {m[0].casefold(): m for m in _INTERNAL.finditer(text)}.values()]


def _case(request: Row, root: Path, records: Path) -> Path:
    months = figures.months_in(str(request["period"]))
    period = months[0] if len(months) == 1 else f"{months[0]} to {months[-1]}"
    case = cases.company_case(root, str(request["business"]), period, question=str(request["question"]), records=records,
                              case_dir=request.get("case_dir") or "")
    meta = cases.read_json(case / "evidence-manifest.json")["case_meta"]
    if months[0] not in figures.months_in(str(meta.get("period") or "")):
        raise FinDataError(f"The case {case.name} covers {meta.get('period')}. Leave out \"case_dir\" to use the case for {period}.")
    return case


def _register(case: Path, used: list[Path]) -> list[Row]:
    parser, saved = cases.build_parser(), []
    for path in used:
        args = parser.parse_args([
            "add-evidence", "--case-dir", str(case), "--file", str(path), "--authorize-file",
            "--period", figures.evidence_period(path), "--source-owner", "Unconfirmed", "--independence", "unverified",
            "--description", "Original record used for an owner answer"])
        saved.append(cases.cmd_add_evidence(args, preserve_existing=True))
    return saved


_NO_CURRENCY = re.compile(r"(?P<file>.+?) shows no currency\. (?P<currency>\w{3}) is taken from (?P<source>.+) in the same (?:folder|records)\.")


def _grouped_notes(found: list[Row]) -> list[str]:
    """Each note once, with the figures it holds for. Files without a currency share one note."""
    about: dict[str, list[str]] = {}
    unmarked: dict[str, tuple[list[str], list[str]]] = {}
    for f in found:
        for note in f["notes"]:
            if m := _NO_CURRENCY.fullmatch(note):
                files, sources = unmarked.setdefault(m["currency"], ([], []))
                files.append(m["file"])
                sources.append(m["source"])
            about.setdefault(note, []).append(str(f.get("split") or f["label"]))

    def few(names: list[str], most: int = 3) -> str:
        names = list(dict.fromkeys(names))
        return ", ".join(names[:most]) + (f" and {len(names) - most} more" if len(names) > most else "")

    notes = []
    for currency, (files, sources) in unmarked.items():
        if len(set(files)) > 1:
            notes.append(f"{few(files)} show no currency. {currency} is taken from {few(sources)} in the same records.")
    several = {note for note in about if (m := _NO_CURRENCY.fullmatch(note)) and len(set(unmarked[m["currency"]][0])) > 1}
    return [*notes, *(f"{few(labels)}: {note}" for note, labels in about.items() if note not in several)]


def _fix_list(errors: list[Row]) -> list[Row]:
    result: dict[str, Row] = {}
    for error in errors:
        entry = {"problem": error["detail"]}
        if fix := _FIXES.get(error["kind"]):
            entry["fix"] = fix
        result.setdefault(error["detail"], entry)
    return list(result.values())


def run(request: Row, *, brief: bool = False) -> Row:
    if setup := _setup_problems(request):
        return {"passed": False, "fix_all_of_these": [{"problem": p} for p in setup], "example": "quick_answer.py --template"}
    records = Path(str(request["records"])).expanduser().resolve()
    stated = str(request["currency"]).strip()
    currency = stated.upper() if len(stated) == 3 else figures.UNSTATED
    question = str(request["question"])
    root = configured_workspace()
    rules = owner_rules(root, str(request["business"])) if root else []
    remember = request.get("remember")
    rule_faults = rule_problems(remember, question) if remember is not None else []
    # Numbers in the owner's rules may be used in the arithmetic, whether saved earlier or now.
    spoken = list(dict.fromkeys(r["rule"] for r in rules))
    asked = {"question": question, "rules": spoken, "records": str(records), "figures": request["figures"],
             "date_order": str(request.get("date_order") or ""), "currency_from": str(request.get("currency_from") or ""),
             "country": _country(str(request.get("country") or "").strip()), "differences": request.get("differences") or {}}
    position = tax.position(records, str(request["period"]), currency=currency, country=asked["country"], order=asked["date_order"]) if tax.asks_tax(question) else None
    if position:
        # The tax figures are ready to use by name. A name the request already uses keeps its own meaning.
        taken = {str(i.get("label") or "").strip().casefold() for i in asked["figures"] if isinstance(i, dict)}
        added = [f for f in position.figures if f["label"].casefold() not in taken]
    else:
        added = []

    def calculated() -> tuple[list[Row], list[Row]]:
        return figures.calculate([*request["figures"], *added], records, currency=currency, period=str(request["period"]),
                                 question=asked["question"], order=asked["date_order"], currency_from=asked["currency_from"], rules="\n".join(spoken),
                                 country=asked["country"])

    found, problems = calculated()
    # The agent did not ask for the added figures, so one that cannot be calculated is a note and does not hold up the answer.
    failed: dict[str, str] = {}
    while broken := {f["label"]: p["detail"] for f in added for p in problems if p["detail"].startswith(f"Figure '{f['label']}':")}:
        failed |= broken
        added = [f for f in added if f["label"] not in broken]
        found, problems = calculated()
    asked["figures"] = [*request["figures"], *added]
    problems += [{"kind": "not_the_owners_words", "detail": p} for p in rule_faults]
    known = {f["label"]: f for f in found}
    shown = {label: figures.shown(f, currency) for label, f in known.items()}
    notes = _grouped_notes(found)
    notes += [f"{f['label']}: rows are dated {f['row_months'][0]} to {f['row_months'][-1]}." for f in found
              if len(f.get("row_months") or []) > 1 and not f["open_list"]]
    about_rules: Row = {"owner_rules": [{k: r[k] for k in ("name", "rule", "said_on", "case")} for r in rules]} if rules else {}
    if remember is None and (words := standing_words(question)):
        about_rules["rule_not_saved"] = (
            f"The owner said '{words}', which sounds like a standing rule, and nothing was saved. Add \"remember\": {{\"short name\": \"the owner's exact words\"}}"
            + (". Use the name of a saved rule to replace it." if rules else "."))
    if tax.asks_tax(question):
        about_rules["tax_review"] = tax_review_scope()
    if position:
        about_rules["tax_check"] = [*position.facts, *(f"{detail} This ready figure is left out." for detail in failed.values())]
    elif tax.asks_tax(question):
        about_rules["tax_check"] = ["No register, sales list, purchase list or day book in this folder shows tax for this period, so the tax was not worked out. Say what is missing."]
    needs = [*(figures.overall_needs(records) if asks_overall(question) else []), *(position.needs if position else [])]
    answer = str(request.get("answer") or "")
    mode = review_cycle.scope(request)
    if not answer.strip() or _is_placeholder(answer):
        if mode:
            preview_case = _case(request, root, records) if root and request.get("review") else None
            cycle = review_cycle.prepare(request, root, records, known, preview_case)
            if preview_case and not answer.strip() and (cycle["reopened"] or set(request["review"]) - {"scope"} or not cycle["work"]["roles"]):
                cases.append_journal_entry(preview_case, cycle)
                about_rules["progress_saved"] = True
                about_rules["team"] = department_report.publish(preview_case)
            if preview_case:
                about_rules["case_dir"] = str(preview_case)
            about_rules["review"] = review_cycle.describe(cycle, brief=brief and bool(about_rules.get("team")))
        return {**about_rules, "saved": False, **({"note": "The answer looks like a placeholder, so nothing was saved."} if answer.strip() else {}),
                "before_you_answer": _questions(), **({"answer_must": needs} if needs else {}), "figures": shown, "working": {k: figures.working(f, known, currency) for k, f in known.items()}, **({"check": notes} if notes else {}),
                **({"fix_all_of_these": _fix_list(problems)} if problems else {}),
                "next": "Add \"answer\" with these names in braces, such as {" + (next(iter(shown), "Name")) + "}, and run this again."}
    if not root:
        raise FinDataError("Say where private work may be saved: add --workspace with its full path. For a first review add --no-save, which runs every check and keeps nothing.")
    if position and TAX_REVIEW_NOTE not in answer:
        answer = answer.rstrip() + "\n\n" + TAX_REVIEW_NOTE
    text, unknown, placed = figures.render(answer, known, currency)
    notes += figures.naming_notes(found, text, placed)
    split = {f["split"]: [x["label"] for x in found if x.get("split") == f["split"] and x["result"] not in ("0", "0.00")] for f in found if f.get("split")}
    if re.search(r"\beach\b|\bwhich\b|\bwho\s+owes?\b|\blist\b|\bevery\b", question, re.I):
        for name, rows in split.items():
            if absent := set(rows) - {label for _, _, label in placed}:
                notes.append(f"The owner asked about each one. {len(absent)} of {len(rows)} in '{name}' are not in the answer. Write {{{name}}} to list them all.")
    if position:
        problems += tax.answer_problems(position, question, text, str(request["period"]), asked["differences"])
    used = dict.fromkeys(label for _, _, label in placed)
    working_shown = {label: figures.working(known[label], known, currency) for label in used}
    asked_for = {str(i.get("label") or "").strip().casefold() for i in asked["figures"] if isinstance(i, dict)}
    # A name that failed above already has its own message.
    if unknown := [name for name in unknown if name.strip().casefold() not in asked_for]:
        problems.append({"kind": "unknown_name", "detail": f"No checked figure is called {', '.join(dict.fromkeys(unknown))}. "
                         f"Names available: {', '.join(shown) or 'none'}."})
    notes += _internal_wording(text)
    case = _case(request, root, records)
    cycle = review_cycle.prepare(request, root, records, known, case) if mode else {}
    if remember and not rule_faults:
        saved_rules = remember_rules(case, root, remember, "" if currency == figures.UNSTATED else currency)
        about_rules["remembered"] = [{k: r[k] for k in ("name", "rule", "said_on", "case", "status", "replaces") if k in r} for r in saved_rules]
        about_rules.pop("owner_rules", None)
        if kept := [r for r in rules if r["name"] not in {s["name"] for s in saved_rules}]:
            about_rules["owner_rules"] = [{k: r[k] for k in ("name", "rule", "said_on", "case")} for r in kept]
    used_paths = {figures.real_file(Path(p)) for f in found for p in (f.get("path"), f.get("currency_path"), f.get("document")) if p}
    if cycle and (cycle["status"] == "ready" or cycle["work"]["deliverables"]):
        used_paths.update(records / name for row in cycle["work"]["roles"].values()
                          if row.get("status", "checked") == "checked" and isinstance(row.get("files"), list)
                          for name in row["files"] if isinstance(name, str) and name in cycle["hashes"])
    sources = _register(case, sorted({*used_paths, *figures.quoted_sources(text, records, {str(p) for p in used_paths})}))
    if cycle and (cycle["status"] == "ready" or cycle["work"]["deliverables"]) and any(
            sha256_file(records / name) != digest for name, digest in cycle["hashes"].items()):
        cycle["status"] = "in_progress"
        cycle["remaining"].append("The evidence changed during the review. Reopen it before signing off.")
    elif cycle and (sources or cycle["status"] == "ready"):
        review_cycle.preserve(cycle, case, sources)
    raw = text.encode()
    key = stable_hash([asked["question"], str(request["period"])])[:16]
    working = workspace_write_path(case / "working" / f"answer-{key}.json", within=case)
    doc = {"check": figures.CHECK, "currency": currency, "period": str(request["period"]), "request": asked,
           "answer": answer, "answer_sha256": hashlib.sha256(raw).hexdigest(), "figures": found,
           "figures_by_kind": {"currency": currency, **{
               f"{kind}s": [{kind: f["result"], "label": f["label"]} for f in found if f["kind"] == kind] for kind in ("amount", "percent")}}}
    draft = workspace_write_path(case / "working" / f"answer-{key}.txt", within=case)
    with cases.dir_lock(case):
        atomic_write_bytes(working, json.dumps(doc, ensure_ascii=False, indent=1).encode())
        atomic_write_bytes(draft, raw)
        cases.append_journal_entry(case, {
            "action": "analysis", "tool": "quick_answer.py", "summary": f"Calculated {len(found)} figures for an owner answer.",
            "evidence_ids": [s["evidence_id"] for s in sources], "evidence_hashes": {s["evidence_id"]: s["sha256"] for s in sources},
            **({"review_key": cycle["key"], "review_ready": cycle["status"] == "ready"} if cycle else {}),
            "owner_question": {"question": asked["question"]}, "answer_hash": doc["answer_sha256"],
            "outputs": {"out_file": str(working), "out_sha256": sha256_file(working)}})
    checked = review_case_deliverables(case_dir=case, summary_file=str(draft), finish=True, allow_open_tasks=True,
                                       earlier_problems=problems)
    notes += [w["detail"] for w in checked.get("warnings", []) if w.get("advice")]
    if cycle:
        cycle["answer_hash"] = doc["answer_sha256"]
        if checked["passed"]:
            cycle["status"] = "complete"
            cycle["display_figures"] = {label.casefold(): value for label, value in shown.items()}
            cycle["work"]["cfo"]["owner_recommendation"] = figures.render(
                cycle["work"]["cfo"]["recommendation"], known, currency)[0]
        elif cycle["status"] == "ready":
            cycle["status"] = "in_progress"
            cycle["remaining"].append("Correct the checked answer before CFO sign-off")
        with cases.dir_lock(case):
            cases.append_journal_entry(case, cycle)
        about_rules["team"] = department_report.publish(case)
        about_rules["review"] = review_cycle.describe(cycle, brief=brief and bool(about_rules.get("team")))
    if not checked["passed"]:
        # With no usable figure there is no source to register either. The figure's own message says what to do.
        faults = [e for e in checked["errors"] if e["kind"] != "empty_owner_evidence"] or checked["errors"]
        if cycle:
            about_rules["figures_passed"] = all(e["kind"] == "review_incomplete" for e in checked["errors"])
        if cycle and cycle["blocked"] and not cycle["remaining"]:
            return {**about_rules, "passed": False, "fix_all_of_these": _fix_list(faults), "working": working_shown,
                    "next": "Report the specific blockers, responsible people and dates. Resume when the evidence changes."}
        return {**about_rules, "passed": False, "fix_all_of_these": _fix_list(faults), "figures": shown, "working": working_shown,
                **({"check": notes} if notes else {}), "next": "Change the request file for every point above, then run the same command once more."}
    with cases.dir_lock(case):
        asked_before = cases.record_user_input(case, kind="request", text=asked["question"], request_key="answer-" + key)
        cases.upsert_task_record(case, task_id="answer-" + key, title=asked["question"][:180], status="done",
                                 request_ref=asked_before["id"], handling="agent", outcome=text[:1000])
    if cycle:
        reviewed = [n for n, row in cycle["work"]["roles"].items() if row.get("status", "checked") == "checked"]
        about_rules["departments"] = {"reviewed": [*reviewed, "cfo"]}
    elif request.get("departments"):
        primary = {records / name for label in used for leaf in figures._leaves(known[label], known)
                   for name in review_cycle.figure_sources(leaf, records)}
        about_rules["departments"] = department_reviews.save(case, department_reviews.check_names(request["departments"]), records, primary)
        if about_rules["departments"].get("not_saved"):
            notes.append("See departments.not_saved. Use the finding and files format in references/answer-request.md before claiming coverage.")
    return {**about_rules, "passed": True, "owner_text": text, "saved_file": checked["owner_file"], "working": working_shown, **({"check": notes} if notes else {}),
            "next": "Compare each sentence with \"working\". It shows the file, rows and name behind each figure. If they match, send owner_text as it is. The question is saved for the next session."}


@contextmanager
def _scratch_workspace() -> Iterator[Path]:
    """Keep a Windows host's existing private directory access on disposable work."""
    private = configured_workspace() if sys.platform == "win32" else None
    if private is None or not private.is_dir():
        with tempfile.TemporaryDirectory(prefix="findet-") as folder:
            yield Path(folder).resolve()
        return

    # A restricted Windows token can create mkdtemp's owner-only folder yet be
    # unable to enter it. Inherit the approved workspace ACL as saved cases do.
    folder_path = private / (".findet-review-" + secrets.token_hex(16))
    workspace_write_path(folder_path, within=private)
    folder_path.mkdir()
    identity = folder_path.stat()
    try:
        (folder_path / workspace_memory.INDEX).parent.mkdir()
        yield folder_path
    finally:
        if folder_path.resolve() != folder_path or not os.path.samestat(identity, folder_path.stat()):
            raise FinDataError("Disposable review directory changed. Check the private workspace.")
        shutil.rmtree(folder_path)


def run_unsaved(request: Row) -> Row:
    """Calculate and check the whole answer, then keep nothing. For a first review before the owner has chosen where to save."""
    if request.get("remember"):
        raise FinDataError("A standing rule has to be saved. Leave out \"remember\", or set a private workspace.")
    request = {k: v for k, v in request.items() if k != "case_dir"}
    earlier = os.environ.get("FINDET_WORKSPACE")
    with _scratch_workspace() as folder:
        os.environ["FINDET_WORKSPACE"] = str(folder)
        try:
            result = run(request)
        finally:
            if earlier is None:
                os.environ.pop("FINDET_WORKSPACE", None)
            else:
                os.environ["FINDET_WORKSPACE"] = earlier
    result.pop("saved_file", None)
    result.pop("progress_saved", None)
    result.pop("case_dir", None)
    result.pop("team", None)
    if result.get("passed"):
        result |= {"saved": False, "next": "Compare each sentence with \"working\". It shows the file, rows and name behind each figure. If they match, send owner_text as it is, "
                   "and add that nothing was saved."}
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calculate, check and save an owner answer in one command.")
    parser.add_argument("--file", type=Path, help="JSON request file, or - to read the request from standard input. Leave out \"answer\" to see the figures first.")
    parser.add_argument("--no-save", action="store_true", help="Run every check and keep nothing. For a first review when no private workspace is set.")
    parser.add_argument("--workspace", type=Path, help="Private folder for saved work. Defaults to FINDET_WORKSPACE.")
    parser.add_argument("--brief", action="store_true", help="Omit repeated examples and work already in the saved review.")
    parser.add_argument("--template", action="store_true", help="Print a worked example of the request file.")
    args = parser.parse_args(argv)
    if args.template or not args.file:
        print(json.dumps(EXAMPLE, ensure_ascii=False, indent=1))
        return 0
    if args.workspace and not os.environ.get("FINDET_WORKSPACE"):
        os.environ["FINDET_WORKSPACE"] = str(args.workspace.expanduser().resolve())
    try:
        request = _read(args.file)
        result = run_unsaved(request) if args.no_save else run(request, brief=args.brief)
    except (OSError, ValueError, TypeError, KeyError, DecimalException, sqlite3.Error, cases.CaseError, FinDataError) as exc:
        result = {"passed": False, "fix_all_of_these": [{"problem": str(exc)}]}
    if args.brief and result.get("team", {}).get("report"):
        result["detail"] = "Read the saved team report and references/team-review.md. Omit --brief for full role guidance."
    print(json.dumps(result, ensure_ascii=False, indent=None if args.brief else 1))
    return 0 if result.get("passed", "fix_all_of_these" not in result) else 1


if __name__ == "__main__":
    raise SystemExit(main())
