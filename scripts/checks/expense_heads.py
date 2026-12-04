"""Inventory expense heads from one declared accounting basis."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from finmath import FinDataError, fmt_report_amount, make_citation

NON_EXPENSE_KINDS = {"internal_transfer", "card_settlement", "petty_cash_funding", "loan_principal", "supplier_payment"}


def expense_entry_kind(row: dict[str, Any]) -> str:
    return str(row.get("entry_kind") or row.get("record_type") or "").strip().casefold()


def _account(row: dict[str, Any]) -> tuple[str, str]:
    code = str(row.get("account_code") or "").strip()
    name = str(row.get("account_head") or row.get("expense_category") or row.get("category") or "").strip()
    return ("code:" + code.casefold(), name or code) if code else (name.casefold(), name)


def summarize_expense_heads(
    entries: list[tuple[dict[str, Any], date, str, Decimal]],
    register: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], dict[str, int], list[dict[str, Any]]]:
    heads: dict[tuple[str, str], dict[str, Any]] = {}
    for row in register or []:
        account, name = _account(row)
        key = (str(row.get("entity_id") or "").strip(), account)
        if not account or key in heads:
            raise FinDataError("The expense-head register requires a unique account per entity.")
        heads[key] = {"name": name, "source": make_citation(row, "expense-head register")}

    groups: dict[tuple[str, str, str], dict[str, Any]] = {}
    observed = set()
    unmapped = 0
    for row, posted, currency, amount in entries:
        entity = str(row.get("entity_id") or "").strip()
        account, name = _account(row)
        head = heads.get((entity, account))
        if account:
            observed.add((entity, account))
        mapped = bool(account) if register is None else head is not None
        if not mapped:
            unmapped += 1
        group = groups.setdefault((entity, account, currency), {
            "entity_id": entity, "account": account.removeprefix("code:"),
            "head": head["name"] if head else name or "Unclassified expense",
            "currency": currency, "state": "activity recorded" if mapped else "mapping needed",
            "charges": Decimal("0"), "credits": Decimal("0"), "rows": 0,
            "monthly_net": defaultdict(Decimal), "payment_modes": set(), "source_rows": [],
        })
        group["charges" if amount >= 0 else "credits"] += abs(amount)
        group["monthly_net"][posted.isoformat()[:7]] += amount
        group["rows"] += 1
        if mode := str(row.get("payment_mode") or "").strip():
            group["payment_modes"].add(mode)
        if len(group["source_rows"]) < 3:
            group["source_rows"].append(make_citation(row, "expense posting"))

    result = []
    for (_, _, currency), group in sorted(groups.items()):
        charges, credits = group["charges"], group["credits"]
        result.append({
            **group, "charges": fmt_report_amount(charges, currency), "credits": fmt_report_amount(credits, currency),
            "net": fmt_report_amount(charges - credits, currency),
            "monthly_net": {month: fmt_report_amount(amount, currency) for month, amount in sorted(group["monthly_net"].items())},
            "payment_modes": sorted(group["payment_modes"]),
        })
    missing_heads = sorted(heads.keys() - observed)
    for entity, account in missing_heads:
        head = heads[(entity, account)]
        result.append({
            "entity_id": entity, "account": account.removeprefix("code:"), "head": head["name"],
            "currency": "", "state": "no rows supplied", "charges": None, "credits": None, "net": None,
            "rows": 0, "monthly_net": {}, "payment_modes": [], "source_rows": [head["source"]],
        })

    coverage: list[dict[str, Any]] = []
    if register is None:
        coverage.append({
            "kind": "expense_head_register_missing",
            "detail": "Observed expense heads are listed. Supply the in-scope expense-account register to show which heads had no supplied rows.",
        })
    if unmapped:
        coverage.append({
            "kind": "expense_head_mapping_missing", "count": unmapped,
            "detail": "Confirm the expense head for each unmapped row against the company's accounts.",
        })
    return result, {
        "expense_heads_with_rows": len(observed), "expense_heads_without_rows": len(missing_heads), "unmapped_expense_rows": unmapped,
    }, coverage


def expense_head_workbook_rows(case_dir: Path, journal: list[dict[str, Any]]) -> list[list[str]]:
    """Read the latest saved head inventory with its original check receipt."""
    for entry in reversed(journal):
        outputs = entry.get("outputs") or {}
        scope = outputs.get("scope_counts") or {}
        if entry.get("action") != "verify_spend-summary" or "expense_heads_with_rows" not in scope:
            continue
        if not outputs.get("out_file") or not outputs.get("out_sha256"):
            return []
        path = Path(outputs["out_file"]).resolve()
        if not path.is_relative_to((case_dir / "working").resolve()):
            return []
        try:
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != outputs["out_sha256"]:
                return []
            inventory = json.loads(raw)["expense_heads"]
        except (OSError, ValueError, TypeError, KeyError):
            return []
        fields = ("entity_id", "account", "head", "currency", "state", "rows", "charges", "credits", "net")
        rows = [["Entity", "Account", "Expense head", "Currency", "Data scope", "Posting rows",
                 "Charges", "Credits", "Net", "Source examples"]]
        for item in inventory:
            values = [str(item[field]) if item[field] is not None else "" for field in fields]
            sources = ", ".join(f"{citation['file']}:{citation['row']}" for citation in item["source_rows"])
            rows.append([*values, sources])
        return rows
    return []
