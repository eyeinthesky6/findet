"""Create owner-confirmed starter books or recheck the editable journal locally."""
from __future__ import annotations

import argparse
import io
import json
import re
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from department_analysis import exact_keys, require
from finmath import (CURRENCY_CODE_PATTERN, FinDataError, configured_workspace, currency_minor_unit,
                     sha256_file, workspace_output_path)
from security_guard import scan_zip_archive_safety, validate_safe_input_file

Row = dict[str, Any]
FIELDS = ("date", "ref", "account", "debit", "credit", "file", "locator", "memo")
TYPES = ("Cash", "Asset", "Liability", "Equity", "Income", "Expense")
HEAD = ("Date (ISO)", "Entry ID", "Account", "Debit", "Credit", "Original file", "Page or row", "Memo")


def literal(value: Any) -> str:
    require(isinstance(value, str) and value.strip() == value and 0 < len(value) <= 500
            and not any(ord(c) < 32 for c in value), "Use a nonempty, single-line label or evidence reference.")
    return str(value)


def key(value: Any) -> str:
    require(len(literal(value)) <= 120 and not re.search(r"[?*~<>=]", value)
            and not value.startswith(("+", "-", "@")) and not value.isnumeric(),
            "Use text account names and prefixed IDs such as TX-7 without Excel criteria characters.")
    return str(value)


def amount(value: Any, unit: Decimal) -> Decimal:
    text = str(value)
    require(re.fullmatch(r"[0-9]{1,14}(?:[.][0-9]{1,4})?", text), "Use nonnegative plain amounts, including explicit zeros.")
    n = Decimal(text)
    require(n == n.quantize(unit, rounding=ROUND_HALF_UP) and n / unit < 10**15, "Check currency precision and Excel's 15-digit limit.")
    return n


def reconcile(data: Row, records: Path) -> Row:
    exact_keys(data, "company currency accounts journal sources")
    literal(data["company"])
    currency = literal(data["currency"])
    require(currency == currency.upper() and re.fullmatch(CURRENCY_CODE_PATTERN, currency), "Supply the confirmed currency.")
    unit = currency_minor_unit(currency)
    accounts, sources = data["accounts"], data["sources"]
    require(isinstance(accounts, dict) and 1 <= len(accounts) <= 500
            and all(key(k) and v in TYPES for k, v in accounts.items())
            and len({k.casefold() for k in accounts}) == len(accounts), "Use distinct accounts and approved account types.")
    require(isinstance(sources, dict) and sources, "Supply source names and original SHA-256 values.")
    root = records.resolve()
    for name, digest in sources.items():
        path = root / literal(name)
        require(Path(name).name == name and ":" not in name and path.resolve() == path and path.parent == root
                and path.is_file() and path.stat().st_nlink == 1 and sha256_file(path) == digest,
                f"Missing, unsafe or changed original: {name}")
    rows = data["journal"]
    require(isinstance(rows, list) and 2 <= len(rows) <= 20000, "Use 2 to 20,000 confirmed posting lines.")
    totals: dict[str, Decimal] = defaultdict(Decimal)
    balances: dict[str, Decimal] = defaultdict(Decimal)
    seen: set[tuple[Any, ...]] = set()
    dates: dict[str, str] = {}
    names: dict[str, str] = {}
    debit_total = Decimal(0)
    for i, row in enumerate(rows, 1):
        exact_keys(row, " ".join(FIELDS))
        ref, day = key(row["ref"]), literal(row["date"])
        account = literal(row["account"])
        require(date.fromisoformat(day).isoformat() == day and dates.setdefault(ref, day) == day
                and names.setdefault(ref.casefold(), ref) == ref, f"Inconsistent date or ID at line {i}.")
        require(account in accounts and literal(row["file"]) in sources and literal(row["locator"]) and literal(row["memo"]),
                f"Missing account, original or basis at line {i}.")
        debit, credit = (amount(row[k], unit) for k in ("debit", "credit"))
        require(bool(debit) != bool(credit), f"Use exactly one nonzero side at line {i}.")
        fingerprint = (day, account, debit, credit, row["file"], row["locator"])
        require(fingerprint not in seen, f"Duplicate source allocation at line {i}. Distinguish the actual source lines.")
        seen.add(fingerprint)
        debit_total += debit
        balances[ref] += debit - credit
        totals[accounts[account]] += debit - credit
    require(debit_total / unit < 10**15, "Split the book before it exceeds spreadsheet precision.")
    bad = [ref for ref, diff in balances.items() if diff]
    require(not bad, "Unbalanced entries: " + ", ".join(bad[:10]))
    return {"entries": len(dates), "lines": len(rows), "debits": debit_total,
            "journal_cash": totals["Cash"] if "Cash" in accounts.values() else None,
            "journal_result": -totals["Income"] - totals["Expense"],
            "limit": "Arithmetic on the supplied journal only. Verify opening balances, classifications, completeness and settlement.",
            "execution_authorized": False}


def make_book(data: Row, confirmation: str) -> Any:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook()
    start = book.active
    start.title = "Review"
    journal = book.create_sheet("Journal")
    trial = book.create_sheet("Balances")
    plan = book.create_sheet("Cash plan")
    strategy = book.create_sheet("Actions")
    evidence = book.create_sheet("Evidence")
    start.append(["Company", data["company"]])
    start.append(["Currency", data["currency"]])
    start.append(["Creation authority", confirmation])
    start.append(["Scope", "Cumulative management journal. Verify opening balances and reconcile to statements."])
    start.append(["Editing", "Blue fields are inputs. Keep original files and check the journal after every change."])
    journal.append([*HEAD, "Entry difference"])
    end = len(data["journal"]) + 1
    digits = -currency_minor_unit(data["currency"]).adjusted()
    fmt = "#,##0" + ("." + "0" * digits if digits else "")
    for i, row in enumerate(data["journal"], 2):
        journal.append([*(Decimal(str(row[k])) if k in ("debit", "credit") else row[k] for k in FIELDS),
                        f"=ROUND(SUMIF(B:B,B{i},D:D)-SUMIF(B:B,B{i},E:E),{digits})"])
    trial.append(["Account", "Type", "Debits", "Credits", "Debit less credit"])
    for i, (name, kind) in enumerate(data["accounts"].items(), 2):
        trial.append([name, kind, f"=SUMIF(Journal!C:C,A{i},Journal!D:D)", f"=SUMIF(Journal!C:C,A{i},Journal!E:E)",
                      f"=ROUND(C{i}-D{i},{digits})"])
    start.append(["Journal difference", f"=ROUND(SUM(Journal!D:D)-SUM(Journal!E:E),{digits})"])
    start.append(["Unmapped debits", f"=ROUND(SUM(Journal!D:D)-SUM(Balances!C:C),{digits})"])
    start.append(["Unmapped credits", f"=ROUND(SUM(Journal!E:E)-SUM(Balances!D:D),{digits})"])
    start.append(["Journal result", '=-SUMIF(Balances!B:B,"Income",Balances!E:E)-SUMIF(Balances!B:B,"Expense",Balances!E:E)'])
    start.append(["Journal cash", '=IF(COUNTIF(Balances!B:B,"Cash")=0,"Unknown",SUMIF(Balances!B:B,"Cash",Balances!E:E))'])
    start.append(["Lines at creation", end - 1])
    start.append(["Scope warning", "Cash can be restricted. Enter confirmed unrestricted opening cash separately in Cash plan."])
    plan.append(["Date", "Basis", "Available opening", "Expected receipts", "Obligations", "Projected close", "Minimum", "Funding gap"])
    for i in range(2, 15):
        plan.append([None, None, None if i == 2 else f'=IF(ISNUMBER(F{i-1}),F{i-1},"")', None, None,
                     f'=IF(AND(A{i}<>"",B{i}<>"",COUNT(C{i}:E{i})=3),C{i}+D{i}-E{i},"")', None,
                     f'=IF(COUNT(F{i}:G{i})=2,MAX(0,G{i}-F{i}),"")'])
    strategy.append(["Decision", "Alternative", "Owner", "Due", "Measure", "Baseline", "Target", "Actual", "Evidence", "Next check"])
    evidence.append(["Original file", "SHA-256"])
    for name, digest in data["sources"].items():
        evidence.append([name, digest])
    for sheet in book.worksheets:
        sheet.freeze_panes = "B2"
        sheet.sheet_view.showGridLines = False
        if sheet != start:
            sheet.auto_filter.ref = sheet.dimensions
        for col in range(1, sheet.max_column + 1):
            sheet.column_dimensions[get_column_letter(col)].width = 85 if sheet in (start, evidence) and col == 2 else 27
        for line in sheet:
            for cell in line:
                title = cell.row == 1 or (sheet == start and cell.column == 1)
                formula = ((sheet == start and cell.column == 2 and 6 <= cell.row <= 10)
                           or (sheet == trial and cell.column >= 3 and cell.row > 1)
                           or (sheet == journal and cell.column == 9 and cell.row > 1)
                           or (sheet == plan and cell.row > 1 and (cell.column in (6, 8) or cell.column == 3 and cell.row > 2)))
                if isinstance(cell.value, str) and not formula:
                    cell.data_type = "s"
                if formula or (cell.row > 1 and (sheet == journal and cell.column in (4, 5) or sheet == plan and cell.column >= 3)):
                    cell.number_format = fmt
                cell.font = Font(name="Calibri", size=11, bold=title, color="FFFFFF" if title else "16372D" if formula else "1559A0")
                cell.fill = PatternFill("solid", fgColor="15564E" if title else "EBF4F1" if formula else "F5F8FC")
    return book


def check(path: Path, records: Path) -> Row:
    from openpyxl import load_workbook

    require(path.suffix.lower() == ".xlsx", "Use a FinDet starter XLSX copy.")
    scan_zip_archive_safety(path, allow_macros_readonly=False, error_cls=FinDataError)
    digest = sha256_file(path)
    book = load_workbook(path, read_only=True, keep_links=False, data_only=False)
    try:
        def rows(name: str, width: int) -> list[list[Any]]:
            sheet = book[name]
            require((sheet.max_row or 0) <= 20001 and (sheet.max_column or 0) <= 24, "Sheet exceeds the starter book limits.")
            values = []
            for i, line in enumerate(sheet.iter_rows(max_col=width, max_row=2 if name == "Review" else None), 1):
                require(i <= 20001 and all(cell.data_type not in ("f", "e") for cell in line),
                        "Use literal journal and evidence inputs. Resolve formula or error cells first.")
                values.append([c.value for c in line])
            return values

        header = rows("Review", 2)[:2]
        journal = rows("Journal", 8)
        chart = rows("Balances", 2)
        evidence = rows("Evidence", 2)
        require(tuple(journal[0]) == HEAD and chart[0] == ["Account", "Type"] and evidence[0] == ["Original file", "SHA-256"]
                and [x[0] for x in header[:2]] == ["Company", "Currency"], "Check the original column order.")
        require(len(dict(chart[1:])) == len(chart) - 1 and len(dict(evidence[1:])) == len(evidence) - 1,
                "Duplicate account or evidence identifier.")
        entries = [dict(zip(FIELDS, line, strict=True)) for line in journal[1:]]
        for row in entries:
            require(all(type(row[field]) in (int, float) for field in ("debit", "credit")),
                    "Use numeric debit and credit cells. Spreadsheet sums can ignore text amounts.")
            if isinstance(row["date"], date):
                row["date"] = row["date"].strftime("%Y-%m-%d")
        result = reconcile({"company": header[0][1], "currency": header[1][1], "journal": entries,
                            "accounts": dict(chart[1:]), "sources": dict(evidence[1:])}, records)
        require(digest == sha256_file(path), "The workbook changed. Recheck a stable copy.")
        return {**result, "sha256": digest, "scope": "Recomputed from journal inputs. Formulas, plans and action claims are outside this check."}
    finally:
        book.close()


def stage_documents(plan: Row, records: Path) -> tuple[Any, Row]:
    """Preserve selected source text for human or agent review. Never infer journal entries."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    from finmath import read_text_auto
    from pdf_access import extract_digital_pdf_content
    from word_documents import read_word_blocks

    exact_keys(plan, "owner company files")
    names = plan["files"]
    require(isinstance(names, list) and 1 <= len(names) <= 100 and len({literal(n).casefold() for n in names}) == len(names),
            "Select between one and 100 distinct original document names.")
    book = Workbook()
    summary = book.active
    summary.title = "Coverage"
    summary.append(["Original", "SHA-256", "Lines", "Review required", "Company", "Owner confirmation"])
    evidence = book.create_sheet("Source lines")
    evidence.append(["Original", "Location", "Extracted text", "Proposed field", "Proposed value", "Exception", "Reviewed by"])
    root = records.resolve()
    gaps: dict[str, list[str]] = {}
    for name in names:
        path = root / name
        require(Path(name).name == name and ":" not in name and path.parent == root and path.resolve() == path
                and path.is_file() and path.stat().st_nlink == 1, "Select regular files directly under the authorized records folder.")
        validate_safe_input_file(path, error_cls=FinDataError)
        digest = sha256_file(path)
        kind = path.suffix.lower()
        warnings: list[str] = []
        lines: list[tuple[str, str]] = []
        if kind == ".pdf":
            result = extract_digital_pdf_content(path, include_tables=False, include_lines=True)
            warnings.extend(result["security_warnings"])
            pages = {p for p, _, value in result["line_rows"] if value.strip()}
            missing = sorted(set(range(1, result["page_count"] + 1)) - pages)
            if missing:
                warnings.append(f"Inspect pages without text: {missing}")
            lines = [(f"Page {p}, line {n}", value) for p, n, value in result["line_rows"]]
        elif kind in {".docx", ".doc"}:
            blocks, alerts = read_word_blocks(path)
            warnings.extend(alerts)
            lines = [(f"Block {n}", line if isinstance(line, str) else json.dumps(line, ensure_ascii=False))
                     for n, line in enumerate(blocks, 1)]
            warnings.append("Main body only. Check images, headers and footnotes.")
        elif kind in {".txt", ".csv", ".tsv"}:
            content, encoding = read_text_auto(path)
            lines = [(f"Line {n}", line) for n, line in enumerate(content.splitlines(), 1)]
            warnings.append(f"Physical text lines ({encoding}). Check delimiter, quoting and multiline records.")
        else:
            warnings.append("Use a separate approved reader or visual review.")
        require(sha256_file(path) == digest, f"Changed while reading {name}.")
        if not lines:
            warnings.append("No extracted lines. Inspect original.")
        if warnings:
            gaps[name] = warnings
        require(evidence.max_row + len(lines) <= 20001, "Split the review into fewer documents. No workbook was saved.")
        for locator, text in lines:
            require(len(text.encode("utf-16-le")) <= 65534, f"Line too long for Excel in {name}, {locator}. Use the source.")
            evidence.append([name, locator, text])
        summary.append([name, digest, len(lines), " ".join(warnings) or "Compare to original including images.",
                        literal(plan["company"]), plan["owner"]["confirmation_ref"]])
    for sheet in (summary, evidence):
        sheet.freeze_panes = "B2"
        sheet.auto_filter.ref = sheet.dimensions
        for col in "ABCDEFG":
            sheet.column_dimensions[col].width = 72 if col in ("BD" if sheet == summary else "C") else 26
        for line in sheet:
            for cell in line:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
                if cell.row == 1:
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = PatternFill("solid", fgColor="15564E")
    return book, {"files": len(names), "lines": evidence.max_row - 1, "attention": gaps,
                  "status": "unverified_extraction", "execution_authorized": False}


def create(plan: Row, records: Path, output: Path, *, stage: bool = False) -> Row:
    root = configured_workspace()
    if root is None:
        raise FinDataError("Choose a lasting private company workspace first.")
    exact_keys(plan, "owner company files" if stage else "owner book")
    owner = plan["owner"]
    exact_keys(owner, "confirmed_missing approved_creation confirmation_ref")
    require(owner["confirmed_missing"] is True and owner["approved_creation"] is True,
            "Ask where the owner keeps this register. Obtain explicit confirmation of absence and creation authority.")
    confirmation = literal(owner["confirmation_ref"])
    target = workspace_output_path(output, root)
    require(target.suffix.lower() == ".xlsx" and not target.exists() and not target.is_relative_to(records.resolve()),
            "Choose a new XLSX file in the private company workspace outside the originals.")
    if stage:
        book, result = stage_documents(plan, records)
    else:
        result = reconcile(plan["book"], records)
        book = make_book(plan["book"], confirmation)
    buf = io.BytesIO()
    book.save(buf)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        out.write(buf.getbuffer())
    return {**result, "out": str(target), "sha256": sha256_file(target)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("stage", "create", "check"))
    parser.add_argument("--file", type=Path, required=True)
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        if args.operation == "check":
            require(not args.out, "Checking is read only.")
            result = check(args.file, args.records)
        else:
            require(args.out, "Supply a new private XLSX file name.")
            path = validate_safe_input_file(args.file, allow_nul=False, error_cls=FinDataError)
            result = create(json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal), args.records, args.out, stage=args.operation == "stage")
        print(json.dumps(result, default=str))
        return 0
    except ImportError:
        print(json.dumps({"error": "The optional workbook library openpyxl is unavailable. Use existing books or request setup."}))
    except (OSError, ValueError, ArithmeticError, TypeError, IndexError, KeyError) as exc:
        print(json.dumps({"error": str(exc)}))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
