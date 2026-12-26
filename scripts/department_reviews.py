"""Which finance departments have been reviewed for a company, when, and which should be reviewed now.

`due` reads the records and the company's saved work. It names the departments that were never reviewed, were last reviewed
more than a month ago, or have new records since. `record` saves what one review found. quick_answer.py saves the same
entry when a request names "departments", and a finance_department.py run counts for the roles whose checks it completed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from finance_department import ROLES as ROLES
from finmath import FinDataError, configured_workspace, sha256_file

ACTION = "department_review"
OVERDUE_DAYS = 31
GUIDE = "references/department-reviews.md"

# The words in a file name, its sheet and its headings that show whose record it is.
_RECORDS: dict[str, tuple[str, str]] = {
    "controller": (r"trial balance|day ?book|ledger|journal|balance sheet|profit (?:and|&) loss|\bp ?& ?l\b|chart of accounts|stock|inventory|fixed asset|asset register|depreciation", "a trial balance, day book or ledger"),
    "treasury": (r"\bbank|cash ?book|statement of account|\bloan|overdraft|credit card|petty cash|cash count|term deposit", "bank statements"),
    "payables": (r"purchase|supplier|vendor|creditor|payable|goods receipt|\bgrn\b|expense claim|reimburse|\bbills?\b", "a purchase register, supplier list or payment list"),
    "receivables": (r"\bsales|customer|debtor|receivable|credit note|receipts? register|collection|settlement|invoice register|subscription", "sales, customer receipts or an open customer list"),
    "payroll": (r"payroll|salar|wages|attendance|employee|timesheet|staff|leave register", "a pay register and attendance"),
    "tax": (r"\bgst|\bvat\b|\btds\b|\btax|gstr|withholding|filing|challan", "tax returns, registers or payment receipts"),
    "ca-cs": (r"board|minutes|compliance|statutory|\bnotice|\broc\b|share ?holder|director|audit|certificate|licen[cs]e|resolution", "board minutes, licences, notices or a filing calendar"),
    "commercial": (r"price|contract|agreement|rate ?card|quotation|\bquote|purchase order|sales order|costing|recipe|discount|scheme|lease", "contracts, price lists or orders"),
    "analytics": (r"dashboard|\bmis\b|\bkpi|day summary|orders|production|sales register|units|usage|metrics", "sales by product or day, or an operating report"),
    "planning": (r"budget|forecast|\bplan\b|target|projection", "a budget or forecast"),
    "controls": (r"change log|approv|authori[sz]|released by|entered by|physical|\bcount\b|access|user list", "records that show who approved, released or counted"),
    "finance-systems": (r"dashboard|\bmis\b|report|export|summary", "a report or dashboard and the records behind it"),
    "strategy": (r"budget|board|minutes|plan|expansion|proposal|investment|valuation|cap table", "the owner's goals, a plan or board papers"),
}


def _names(name: str, headings: Iterable[str] = ()) -> str:
    return re.sub(r"[_\-/#.]+", " ", f"{name} {' '.join(headings)}")


def _belongs(role: str, text: str) -> bool:
    pattern = _RECORDS[role][0]
    return bool(re.search(rf"(?<![A-Za-z])(?:{pattern})", text, re.I))


def records_by_department(tables: Iterable[tuple[str, Sequence[str]]], others: Iterable[str] = ()) -> dict[str, list[str]]:
    """The records that each department can start from. The CFO view needs books or a bank record and rests on the others."""
    known = [(name.split("#")[0], name, _names("", headings)) for name, headings in tables] + [(name, name, "") for name in others]
    found: dict[str, list[str]] = {}
    for role in _RECORDS:
        # The file's own name says most, then its folder. Headings decide only when neither does,
        # because nearly every table has a column with a supplier or a tax in it.
        own = ([file for file, name, _ in known if _belongs(role, _names(name.rpartition("/")[2]))]
               + [file for file, name, _ in known if _belongs(role, _names(name.rpartition("/")[0]))]
               or [file for file, _, headings in known if _belongs(role, headings)])
        if own:
            found[role] = list(dict.fromkeys(own))
    if base := [*found.get("controller", []), *found.get("treasury", []), *found.get("receivables", [])]:
        found["cfo"] = list(dict.fromkeys(base))
    return {role: found[role] for role in ROLES if role in found}


def check_names(departments: Any) -> dict[str, str]:
    """The departments of a request and what each review found, or an error that lists the names."""
    if not isinstance(departments, dict) or not departments:
        raise FinDataError('Write "departments" as {"payroll": "what stood out, or what was checked and agreed"}.')
    unknown = [str(name) for name in departments if name not in ROLES]
    if unknown:
        raise FinDataError(f"{', '.join(unknown)} is not a department. Use {', '.join(ROLES)}.")
    if empty := [name for name, found in departments.items() if len(str(found or "").split()) < 3]:
        raise FinDataError(f"Say what the review of {', '.join(empty)} found, or what was compared and agreed.")
    return {name: " ".join(str(found).split())[:600] for name, found in departments.items()}


def save(case: Path, departments: dict[str, str], records: Path, used: Iterable[Path] | None = None) -> dict[str, Any]:
    """Record one review for each department. A department whose records were not opened is refused, not saved."""
    import case_manager

    tables, others = _folder(records)
    own = records_by_department(tables, others)
    opened = None if used is None else {p.resolve() for p in used}
    done, refused = [], []
    for role, found in departments.items():
        files = {(records / name).resolve() for name in own.get(role, [])}
        covered = files if opened is None else files & opened
        if not covered:
            refused.append(f"{role} is not saved as reviewed: " + ("this folder holds no record for it." if not files else "no figure in this answer comes from its records."))
            continue
        case_manager.append_journal_entry(case, {
            "action": ACTION, "tool": "department_reviews.py", "department": role, "found": found, "records_folder": str(records.resolve()),
            "summary": f"Reviewed {ROLES[role].title}.", "records": {str(p.relative_to(records.resolve())): sha256_file(p) for p in sorted(covered)}})
        done.append(role)
    if done:
        from department_report import publish
        publish(case)
    return {"reviewed": done, **({"not_saved": refused} if refused else {})}


def _folder(root: Path) -> tuple[list[tuple[str, Sequence[str]]], list[str]]:
    import answer_figures as figures

    tables: list[tuple[str, Sequence[str]]] = []
    for path in figures.all_tables(root):
        try:
            tables.append((path.relative_to(root).as_posix(), figures.table(path)[0]))
        except (OSError, ValueError, KeyError):
            tables.append((path.relative_to(root).as_posix(), ()))
    covered = {(root / name.split("#")[0]).resolve() for name, _ in tables}
    others = [p.relative_to(root).as_posix() for folder in figures.folders_in(root) for p in figures.listing(folder)
              if p.is_file() and not p.is_symlink() and not p.name.startswith((".", "~$")) and p.resolve() not in covered]
    return tables, others


def _entries(root: Path, business: str) -> list[tuple[Path, dict[str, Any]]]:
    from case_manager import same_company
    from workspace_memory import review_directory

    found = []
    for row in review_directory(root, business):
        if not business.strip() or not same_company(str(row["business"] or ""), business):
            continue
        log = root / row["path"] / "investigation-log.jsonl"
        if not log.is_file():
            continue
        for line in log.read_text(encoding="utf-8").splitlines():
            if ACTION in line or "finance_department.py" in line:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(entry, dict):
                    found.append((log.parent, entry))
    return found


def last_reviews(root: Path | None, business: str = "", *, today: date | None = None, folder: Path | None = None) -> dict[str, dict[str, Any]]:
    """The latest review of each department, from every saved case of the business."""
    latest: dict[str, dict[str, Any]] = {}
    for _, entry in _entries(root, business) if root else []:
        when = str(entry.get("timestamp") or "")
        try:
            reviewed_on = date.fromisoformat(when[:10])
        except ValueError:
            continue
        if reviewed_on > (today or date.today()):
            continue
        if entry.get("action") == "department_review_cycle" and entry.get("status") == "complete":
            if folder is not None and Path(entry["folder"]) != folder:
                continue
            work = entry["work"]
            for name, row in {**work["roles"], "cfo": {"finding": work["cfo"].get("owner_recommendation", work["cfo"]["recommendation"]), "files": list(entry["hashes"])}}.items():
                if row.get("status", "checked") == "checked" and when >= latest.get(name, {}).get("when", ""):
                    latest[name] = {"when": when, "found": row["finding"], "folder": entry["folder"],
                                    "records": {file: entry["hashes"][file] for file in row["files"]}}
            continue
        if entry.get("action") == ACTION and entry.get("found") and isinstance(entry.get("records"), dict):
            if folder is not None and Path(entry.get("records_folder") or "") != folder:
                continue
            reviewed = {str(entry.get("department")): str(entry["found"])}
        elif folder is None and entry.get("tool") == "finance_department.py" and entry.get("action") == "analysis":
            # A completed check is useful activity. It cannot vouch for every file in a folder.
            names = entry.get("roles_run")
            if not isinstance(names, list):
                continue
            # A shared workstream does not establish which department answered its questions.
            selected = entry.get("roles_requested") or (names if len(names) == 1 else [])
            reviewed = dict.fromkeys((n for n in names if isinstance(n, str) and n in selected and n != "cfo"),
                                     str(entry.get("summary") or ""))
        else:
            continue
        for name, found in reviewed.items():
            if name in ROLES and when >= str(latest.get(name, {}).get("when", "")):
                latest[name] = {"when": when, "found": found, "records": entry.get("records") or {}, "folder": entry.get("records_folder") or ""}
    return latest


def state(root: Path | None, business: str = "", *, today: date | None = None) -> dict[str, Any]:
    """Which departments were never reviewed or are overdue, from saved work alone. It opens no records."""
    today, latest = today or date.today(), last_reviews(root, business, today=today)
    old = {name: review["when"][:10] for name, review in latest.items() if review["when"][:10] and (today - date.fromisoformat(review["when"][:10])).days > OVERDUE_DAYS}
    return {"never_reviewed": [name for name in ROLES if name not in latest], "overdue": old,
            "reviewed": {name: review["when"][:10] for name, review in latest.items() if name not in old},
            "next": "For an in-scope review, check for changed records with department_reviews.py due --business \"<company>\" --input \"<records folder>\" and review what it lists."}


def due(records: Path, root: Path | None, business: str = "", *, today: date | None = None) -> dict[str, Any]:
    """The departments to review now, with their records, the leads from the suspicious-payment pass and the last result."""
    import suspicious_leads

    records = records.expanduser().resolve()
    if not records.is_dir():
        raise FinDataError(f"Folder not found: {records}.")
    today = today or date.today()
    import answer_figures as figures

    tables, others = _folder(records)
    own = records_by_department(tables, others)
    inventory = {n.split("#")[0] for n, _ in tables} | set(others)
    pass_result = suspicious_leads.review(suspicious_leads.tables_in(records, figures.all_tables(records)))
    latest = last_reviews(root, business, today=today, folder=records)
    waiting, recent = [], []
    for name, role in ROLES.items():
        review = latest.get(name)
        if name not in own and not review:
            continue
        files = set(own.get(name, []))
        changed: list[str] = []
        if review:
            before = {k.replace("\\", "/"): v for k, v in review["records"].items()}
            # Content can identify a role even if a generic export name cannot.
            files.update(k for k in before if k in inventory)
            changed = sorted((set(before) - files) | {n for n in files if before.get(n) != sha256_file(records / n)})
        when = review["when"][:10] if review else ""
        days = (today - date.fromisoformat(when)).days if when else None
        why = "never reviewed" if review is None else f"new, changed, missing or unchecked records: {', '.join(changed[:4])}" if changed else f"last reviewed {days} days ago" if days is None or days > OVERDUE_DAYS else ""
        if not why:
            recent.append(f"{name}: {when}")
            continue
        leads = [lead["check"] for lead in pass_result["found"] if lead["for"] == name]
        waiting.append({"department": name, "title": role.title, "why": why, "records": sorted(files)[:8],
                        **({"records_left_out": len(files) - 8} if len(files) > 8 else {}),
                        **({"leads": leads} if leads else {}), **({"last_time": {"on": when, "found": review["found"]}} if review else {}),
                        "guide": f"{GUIDE}#{name}"})
    missing = {name: _RECORDS[name][1] for name in ROLES if name not in own and name in _RECORDS
               and not inventory.intersection(latest.get(name, {}).get("records", {}))}
    return {"due": waiting, **({"recently_reviewed": recent} if recent else {}), **({"no_records_for": missing} if missing else {}),
            "tested_for_suspicious_payments": pass_result["tested"], "not_tested_needs": pass_result["not_tested_needs"],
            "next": f"Within the scope the owner authorized, review each department under \"due\" now, without asking which one. Read its part of {GUIDE}, settle its leads against the rows, and answer its questions from the records. "
                    "Then look up what else is worth testing, as that guide says. Send the result through quick_answer.py with \"departments\": {\"<name>\": \"<what was found>\"}, which saves the date."}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else "")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("due", help="Departments to review now.")
    listing.add_argument("--input", type=Path, required=True, help="The folder with the company's records.")
    listing.add_argument("--business", default="", help="Company name for review history. Omit to check only the supplied records.")
    listing.add_argument("--workspace", type=Path, help="Private folder with saved work. Defaults to FINDET_WORKSPACE.")
    saving = commands.add_parser("record", help="Save what the review of one department found.")
    saving.add_argument("--case-dir", type=Path, required=True)
    saving.add_argument("--input", type=Path, required=True)
    saving.add_argument("--department", choices=list(ROLES), required=True)
    saving.add_argument("--found", required=True, help="What stood out, or what was compared and agreed.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "due":
            root = args.workspace.expanduser().resolve() if args.workspace else configured_workspace()
            result = due(args.input, root, args.business)
        else:
            result = save(args.case_dir, check_names({args.department: args.found}), args.input.expanduser().resolve())
    except (FinDataError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 1 if result.get("not_saved") else 0


if __name__ == "__main__":
    sys.exit(main())
