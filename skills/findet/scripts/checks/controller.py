"""V1.6-A Financial Controller Pack: Trial Balance, P&L, and Balance Sheet read-only audit."""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal
from fractions import Fraction
from typing import Any

from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_report_amount,
    ledger_scope,
    make_check_result,
    make_citation,
    normalize_name,
    parse_decimal,
    quantize_money,
    require_single_currency,
    resolve_currency,
)

_ASSET_TYPES = frozenset({"asset", "assets", "fixed_asset", "fixed_assets", "current_asset", "current_assets", "cash", "bank", "receivable", "receivables", "inventory", "cwip"})
_LIABILITY_TYPES = frozenset({"liability", "liabilities", "current_liability", "current_liabilities", "non_current_liability", "payable", "payables", "debt", "loan", "loans", "duties_and_taxes"})
_EQUITY_TYPES = frozenset({"equity", "capital", "share_capital", "reserves", "retained_earnings", "reserves_and_surplus", "owner_equity"})
_REVENUE_TYPES = frozenset({"revenue", "income", "sales", "turnover", "other_income", "direct_income", "indirect_income"})
_EXPENSE_TYPES = frozenset({"expense", "expenses", "opex", "cogs", "cost_of_goods_sold", "direct_expense", "indirect_expense", "purchase", "purchases", "depreciation", "finance_cost"})

_SUSPENSE_RE = re.compile(
    r"\b(?:suspense|clearing|round[\s_-]*off|unreconciled|difference\s+in\s+opening|opening\s+balance\s+diff|temp\s+account)\b",
    re.IGNORECASE,
)
_INTERCOMPANY_RE = re.compile(
    r"\b(?:inter[\s_-]*company|due\s+(?:to|from)\s+(?:subsidiary|holding|parent|affiliate|group)|related\s+party\s+clearing)\b",
    re.IGNORECASE,
)
_INVENTORY_RE = re.compile(
    r"\b(?:inventory|stock[\s_-]*in[\s_-]*trade|closing\s+stock|raw\s+material|work[\s_-]*in[\s_-]*progress|finished\s+goods)\b",
    re.IGNORECASE,
)
_COGS_RE = re.compile(r"\b(?:cogs|cost\s+of\s+goods\s+sold|cost\s+of\s+sales|cost\s+of\s+materials)\b", re.IGNORECASE)
_CAPEX_RE = re.compile(
    r"\b(?:fixed\s+asset|property\s+plant|ppe|plant\s+and\s+machinery|machinery|equipment|furniture|computers|software|capital\s+work|cwip|capex|intangible)\b",
    re.IGNORECASE,
)
_CASH_BANK_RE = re.compile(r"\b(?:cash\s+in\s+hand|cash\s+at\s+bank|petty\s+cash|bank\s+balance|hdfc|icici|sbi|axis|kotak|current\s+account|cash\s+and\s+cash\s+equivalents)\b", re.IGNORECASE)
_RETAINED_EARNINGS_RE = re.compile(r"\b(?:retained\s+earnings|reserves\s+and\s+surplus|profit\s+and\s+loss\s+appropriation|surplus)\b", re.IGNORECASE)
_DRAWINGS_DIVIDENDS_RE = re.compile(r"\b(?:drawings?|dividends?|owner'?s?\s+draws?)\b", re.IGNORECASE)

_CONTRA_ASSET_EXCLUSION_RE = re.compile(
    r"\b(?:accumulated\s+dep(?:reciation)?|provision\s+for|allowance\s+for|reserve\s+for\s+(?:doubtful|obsolete|slow[\s-]moving)|overdraft|od\s+account|cash\s+credit|cc\s+account)\b",
    re.IGNORECASE,
)
_CONTRA_LIABILITY_EXCLUSION_RE = re.compile(
    r"\b(?:input\s+(?:gst|cgst|sgst|igst)|itc\s+receivable|advance\s+to\s+supplier|tds\s+receivable|prepaid|advance\s+tax)\b",
    re.IGNORECASE,
)
_CONTRA_REVENUE_EXCLUSION_RE = re.compile(
    r"\b(?:sales\s+return|credit\s+note|discount\s+allowed|rebate\s+allowed)\b",
    re.IGNORECASE,
)
_CONTRA_EXPENSE_EXCLUSION_RE = re.compile(
    r"\b(?:purchase\s+return|discount\s+received|rebate\s+received|expense\s+recovery)\b",
    re.IGNORECASE,
)


def _account_name(row: dict[str, Any]) -> str:
    for key in ("account_name", "account", "ledger_name", "ledger", "particulars", "account_head", "name"):
        val = str(row.get(key) or "").strip()
        if val:
            return val
    return str(row.get("account_code") or row.get("code") or row.get("gl_code") or "UNKNOWN_ACCOUNT").strip()


def _account_key(row: dict[str, Any]) -> tuple[str, str, str]:
    code = str(row.get("account_code") or row.get("code") or row.get("gl_code") or "").strip().upper()
    name = normalize_name(_account_name(row))
    entity, book = ledger_scope(row)
    return (entity, book, f"{code}::{name}" if code else name)


def _normalize_account_type(row: dict[str, Any]) -> str:
    raw = str(
        row.get("account_type")
        or row.get("type")
        or row.get("category")
        or row.get("group")
        or row.get("head")
        or row.get("statement")
        or ""
    ).strip().lower().replace(" ", "_").replace("-", "_")
    if raw in _ASSET_TYPES:
        return "asset"
    if raw in _LIABILITY_TYPES:
        return "liability"
    if raw in _EQUITY_TYPES:
        return "equity"
    if raw in _REVENUE_TYPES:
        return "revenue"
    if raw in _EXPENSE_TYPES:
        return "expense"
    return raw


def _add_account_balance(
    accounts: dict[tuple[str, str, str], dict[str, Any]],
    row: dict[str, Any], account_type: str, net_debit: Decimal,
) -> None:
    key = _account_key(row)
    account: dict[str, Any] | None = accounts.get(key)
    if account is None:
        account = {"rows": [], "name": _account_name(row), "types": set(), "net_dr": Decimal("0")}
        accounts[key] = account
    account["net_dr"] += net_debit
    account["rows"].append(row)
    if account_type:
        account["types"].add(account_type)


def _cost_balances(accounts: Iterable[dict[str, Any]]) -> tuple[Decimal, Decimal, list[dict[str, Any]]]:
    fixed_assets = Decimal("0")
    expenses = Decimal("0")
    evidence = []
    for account in accounts:
        name, types, net_debit = account["name"], account["types"], account["net_dr"]
        if types == {"asset"} and _CAPEX_RE.search(name) and not _CONTRA_ASSET_EXCLUSION_RE.search(name):
            fixed_assets += max(Decimal("0"), net_debit)
        elif types == {"expense"} and not _COGS_RE.search(name):
            expenses += max(Decimal("0"), net_debit)
        else:
            continue
        evidence.extend(account["rows"])
    return fixed_assets, expenses, evidence


def _scope_label(entity: str, book: str) -> str:
    return ", ".join(f"{label} {value}" for label, value in (("entity", entity), ("book", book)) if value)


def _parse_dr_cr_pair(
    row: dict[str, Any],
    *,
    debit_keys: tuple[str, ...],
    credit_keys: tuple[str, ...],
    balance_keys: tuple[str, ...],
    side_keys: tuple[str, ...],
) -> tuple[Decimal, Decimal, Decimal] | None:
    """Return (debit, credit, net_debit_minus_credit) or None if no numeric values exist."""
    dr: Decimal | None = None
    cr: Decimal | None = None
    for k in debit_keys:
        if (raw := first_supplied(row, k)) is not None:
            dr = parse_decimal(raw, k)
            break
    for k in credit_keys:
        if (raw := first_supplied(row, k)) is not None:
            cr = parse_decimal(raw, k)
            break
    if dr is not None or cr is not None:
        dr_val = dr or Decimal("0")
        cr_val = cr or Decimal("0")
        return dr_val, cr_val, dr_val - cr_val

    for k in balance_keys:
        if (raw := first_supplied(row, k)) is not None:
            bal = parse_decimal(raw, k)
            side = ""
            for sk in side_keys:
                raw_s = str(row.get(sk) or "").strip().upper()
                if raw_s:
                    side = raw_s
                    break
            if side in {"CR", "CREDIT", "C"}:
                amt = abs(bal)
                return Decimal("0"), amt, -amt
            if side in {"DR", "DEBIT", "D"}:
                amt = abs(bal)
                return amt, Decimal("0"), amt
            if bal >= Decimal("0"):
                return bal, Decimal("0"), bal
            return Decimal("0"), abs(bal), bal
    return None


def _parse_current_dr_cr(row: dict[str, Any]) -> tuple[Decimal, Decimal, Decimal]:
    parsed = _parse_dr_cr_pair(
        row,
        debit_keys=("debit", "closing_debit", "dr_amount", "dr"),
        credit_keys=("credit", "closing_credit", "cr_amount", "cr"),
        balance_keys=("closing_balance", "balance", "amount", "net_balance"),
        side_keys=("dr_cr", "balance_type", "dc", "side"),
    )
    if parsed is None:
        raise FinDataError(f"Missing debit/credit or balance amount for account '{_account_name(row)}'.")
    return parsed


def _parse_prior_net(row: dict[str, Any]) -> Decimal | None:
    parsed = _parse_dr_cr_pair(
        row,
        debit_keys=("prior_debit", "opening_debit"),
        credit_keys=("prior_credit", "opening_credit"),
        balance_keys=("prior_balance", "prior_amount", "opening_balance"),
        side_keys=("prior_dr_cr", "opening_dr_cr"),
    )
    return parsed[2] if parsed is not None else None


def _check_reported_pnl(
    rows: list[dict[str, Any]], currency: str, tolerance: Decimal, coa_roles: dict[str, str] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        entity, book = ledger_scope(row)
        period = str(first_supplied(row, "period", "reporting_period") or "").strip()
        grouped.setdefault((entity, book, period), []).append(row)
    comparisons: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    for (entity, book, period), scoped in grouped.items():
        totals = []
        detail = []
        unmapped = []
        detail_types: set[str] = set()
        for row in scoped:
            role = _resolve_account_role(row, _account_name(row), coa_roles)
            if role == "reported_net_profit":
                totals.append(row)
            elif role != "subtotal":
                account_type = _normalize_account_type(row)
                if account_type in {"revenue", "expense"}:
                    detail.append(row)
                    detail_types.add(account_type)
                else:
                    unmapped.append(row)
        if not totals:
            continue
        if len(totals) != 1 or detail_types != {"revenue", "expense"} or unmapped:
            coverage.append({
                "kind": "reported_pnl_footing_inputs_incomplete",
                "detail": "Supply one reported net profit total and all mapped income and expense lines for the same entity, book and period. Mark other subtotals separately.",
                "citations": [make_citation(row) for row in (totals + unmapped)[:5]],
            })
            continue
        reported_amount = first_supplied(totals[0], "amount")
        if reported_amount is None:
            coverage.append({"kind": "reported_pnl_amount_missing", "detail": "Map the signed reported net profit in the amount field.",
                             "citations": [make_citation(totals[0])]})
            continue
        reported = parse_decimal(reported_amount, field_name="reported_net_profit.amount")
        recomputed = -sum((_parse_current_dr_cr(row)[2] for row in detail), Decimal("0"))
        difference = abs(recomputed - reported)
        comparison = {
            "entity": entity, "book": book, "period": period, "currency": currency,
            "reported_net_profit": fmt_report_amount(reported, currency),
            "recomputed_net_profit": fmt_report_amount(recomputed, currency),
            "difference": fmt_report_amount(difference, currency),
            "state": "difference" if difference > tolerance else "matched",
            "citations": [make_citation(totals[0], "Reported net profit")]
            + [make_citation(row, "Income or expense line") for row in detail],
        }
        comparisons.append(comparison)
        if difference > tolerance:
            findings.append({
                **comparison, "kind": "reported_pnl_profit_footing_mismatch", "status": "verified_discrepancy",
                "severity": "high", "excess_amount": comparison["difference"],
                "calculation": f"The mapped income and expense lines give {comparison['recomputed_net_profit']}. "
                               f"The printed net profit is {comparison['reported_net_profit']}.",
                "innocent_alternatives": ["An adjustment may be missing from the printed detail or an amount may be presented in different units."],
            })
    return comparisons, findings, coverage


def _resolve_account_role(
    row: dict[str, Any],
    acct_name: str,
    coa_roles: dict[str, str] | None,
) -> str:
    """Resolve explicit agent/profile role first; fall back to regex only when unmapped."""
    for rfld in ("account_role", "role", "ledger_role"):
        val = str(row.get(rfld) or "").strip().lower().replace(" ", "_").replace("-", "_")
        if val:
            return val
    if coa_roles:
        norm = normalize_name(acct_name)
        if norm in coa_roles:
            return str(coa_roles[norm]).strip().lower().replace(" ", "_").replace("-", "_")
    return ""


def _is_inventory(role: str, acct_name: str) -> bool:
    """Stock accounts, but not the allowance or provision held against them."""
    return role == "inventory" or bool(
        role == "" and _INVENTORY_RE.search(acct_name) and not _CONTRA_ASSET_EXCLUSION_RE.search(acct_name))


def _is_drawings(role: str, acct_name: str) -> bool:
    return role == "drawings_dividends" or bool(role == "" and _DRAWINGS_DIVIDENDS_RE.search(acct_name))


def check_controller_audit(
    trial_balance: list[dict[str, Any]],
    *,
    prior_trial_balance: list[dict[str, Any]] | None = None,
    pnl_rows: list[dict[str, Any]] | None = None,
    balance_sheet_rows: list[dict[str, Any]] | None = None,
    coa_roles: dict[str, str] | None = None,
    bank_closing_cash: Decimal | None = None,
    tolerance: Decimal = Decimal("1.00"),
    flux_pct: Decimal = Decimal("25"),
    flux_min_amount: Decimal | None = None,
    flux_min_currency: str | None = None,
    capex_jump_pct: Decimal = Decimal("30"),
    suspense_min_amount: Decimal = Decimal("1.00"),
    default_currency: str | None = None,
) -> dict[str, Any]:
    """Run V1.6-A read-only Financial Controller checks across Trial Balance, P&L, and Balance Sheet."""
    if not trial_balance and not pnl_rows and not balance_sheet_rows:
        raise FinDataError("Supply at least one input (--trial-balance, --pnl, or --balance-sheet) for controller audit.")

    all_rows = trial_balance + (prior_trial_balance or []) + (pnl_rows or []) + (balance_sheet_rows or [])
    warnings = detect_prompt_injection_markers(all_rows)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage_limitations: list[dict[str, Any]] = []

    currency = require_single_currency(all_rows, default_currency)
    if flux_min_currency and flux_min_currency.upper() != currency:
        flux_min_amount = None
    if flux_min_amount is None and currency == "INR":
        flux_min_amount = Decimal("50000")
    trial_by_scope: dict[tuple[str, str], dict[str, Any]] = {}

    assets_total = Decimal("0")
    liabilities_total = Decimal("0")
    equity_total = Decimal("0")
    revenue_total = Decimal("0")
    expense_total = Decimal("0")
    cogs_total = Decimal("0")
    cash_bank_tb_total = Decimal("0")
    cash_bank_rows: list[dict[str, Any]] = []
    unmapped_cash_candidates: list[dict[str, Any]] = []
    has_bs_types = False
    has_pnl_types = False
    pnl_from_tb = False
    current_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    drawings_dividends_total = Decimal("0")
    retained_earnings_current: Decimal | None = None

    for row in trial_balance:
        dr, cr, net_dr = _parse_current_dr_cr(row)
        scope_key = ledger_scope(row)
        subtotal: dict[str, Any] | None = trial_by_scope.get(scope_key)
        if subtotal is None:
            subtotal = {"debit": Decimal("0"), "credit": Decimal("0"), "row": row}
            trial_by_scope[scope_key] = subtotal
        subtotal["debit"] += dr
        subtotal["credit"] += cr
        acct_name = _account_name(row)
        acct_type = _normalize_account_type(row)
        acct_role = _resolve_account_role(row, acct_name, coa_roles)
        cur = resolve_currency(row, currency)
        if cur != currency:
            raise FinDataError(
                f"Mixed currencies in Trial Balance ({currency} and {cur}); separate exports by currency before controller audit."
            )

        _add_account_balance(current_by_key, row, acct_type, net_dr)

        if acct_type == "asset":
            has_bs_types = True
            assets_total += net_dr
            if acct_role == "cash_bank":
                cash_bank_tb_total += net_dr
                cash_bank_rows.append(row)
            elif not acct_role and _CASH_BANK_RE.search(acct_name) and not _CONTRA_ASSET_EXCLUSION_RE.search(acct_name):
                unmapped_cash_candidates.append(row)
        elif acct_type == "liability":
            has_bs_types = True
            liabilities_total += -net_dr
        elif acct_type == "equity":
            has_bs_types = True
            if _is_drawings(acct_role, acct_name):
                drawings_dividends_total += net_dr
            else:
                equity_total += -net_dr
                if acct_role == "retained_earnings" or (acct_role == "" and _RETAINED_EARNINGS_RE.search(acct_name)):
                    retained_earnings_current = (retained_earnings_current or Decimal("0")) + (-net_dr)
        elif acct_type == "revenue":
            has_pnl_types = True
            pnl_from_tb = True
            revenue_total += -net_dr
        elif acct_type == "expense":
            has_pnl_types = True
            pnl_from_tb = True
            expense_total += net_dr
            if acct_role == "cogs" or (acct_role == "" and _COGS_RE.search(acct_name)):
                cogs_total += net_dr

    for (entity, book, _), account in current_by_key.items():
        acct_name, cur, net_dr = account["name"], currency, account["net_dr"]
        acct_role = _resolve_account_role(account["rows"][0], acct_name, coa_roles)
        scope = _scope_label(entity, book)
        account_label = f"'{acct_name}' ({scope})" if scope else f"'{acct_name}'"
        citations = [make_citation(row) for row in account["rows"]]

        # 1. Persistent suspense, clearing & round-off accounts
        if (acct_role == "suspense" or (acct_role == "" and _SUSPENSE_RE.search(acct_name))) and abs(net_dr) >= suspense_min_amount:
            findings.append({
                "kind": "persistent_suspense_or_clearing_balance",
                "status": "corroborated_suspicion",
                "severity": "high" if flux_min_amount is not None and abs(net_dr) >= flux_min_amount else "medium",
                "account_name": acct_name,
                "currency": cur,
                "excess_amount": fmt_report_amount(abs(net_dr), currency),
                "calculation": f"Suspense/clearing account '{acct_name}' carries non-zero balance {fmt_report_amount(abs(net_dr), currency)} ({'Dr' if net_dr >= 0 else 'Cr'}).",
                "innocent_alternatives": [
                    "Month-end bank clearing or payroll accrual awaiting final invoice classification.",
                ],
                "citations": citations,
            })

        # 2. Uncleared intercompany balances
        if (acct_role == "intercompany" or (acct_role == "" and _INTERCOMPANY_RE.search(acct_name))) and abs(net_dr) > tolerance:
            findings.append({
                "kind": "uncleared_intercompany_balance",
                "status": "unexplained_anomaly",
                "severity": "medium",
                "account_name": acct_name,
                "currency": cur,
                "excess_amount": fmt_report_amount(abs(net_dr), currency),
                "calculation": f"Intercompany account '{acct_name}' has uncleared balance {fmt_report_amount(abs(net_dr), currency)} ({'Dr' if net_dr >= 0 else 'Cr'}).",
                "innocent_alternatives": [
                    "In-transit intercompany transfer or cross-charge not yet eliminated in consolidation.",
                ],
                "citations": citations,
            })

        # 3. Negative inventory
        is_inventory = _is_inventory(acct_role, acct_name)
        if is_inventory and net_dr < -tolerance:
            findings.append({
                "kind": "negative_inventory_balance",
                "status": "verified_discrepancy",
                "severity": "high",
                "account_name": acct_name,
                "currency": cur,
                "excess_amount": fmt_report_amount(abs(net_dr), currency),
                "calculation": f"Inventory account '{acct_name}' carries credit (negative) balance {fmt_report_amount(abs(net_dr), currency)}.",
                "innocent_alternatives": [
                    "Goods dispatched/billed before GRN/purchase bill was posted in the ledger.",
                ],
                "citations": citations,
            })

        # 4. Contra-natural balances with explicit contra-account lookalike guards
        if len(account["types"]) > 1:
            coverage_limitations.append({
                "kind": "account_type_conflict",
                "detail": f"Closing balance classification skipped for '{acct_name}'. Its rows have conflicting account types.",
                "citations": citations,
            })
            continue
        acct_type = next(iter(account["types"]), "")
        if acct_type == "asset" and net_dr < -tolerance and not is_inventory:
            if acct_role == "contra_asset" or (acct_role == "" and _CONTRA_ASSET_EXCLUSION_RE.search(acct_name)):
                lookalikes.append({
                    "kind": "contra_natural_account_balance",
                    "account_name": acct_name,
                    "reason": "Legitimate contra-asset or bank overdraft/CC facility.",
                    "citations": citations,
                })
            else:
                findings.append({
                    "kind": "contra_natural_account_balance",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "balance_basis": "trial_balance_closing",
                    "account_name": acct_name,
                    "account_type": acct_type,
                    "currency": cur,
                    "excess_amount": fmt_report_amount(abs(net_dr), currency),
                    "calculation": f"Asset account {account_label} has a closing credit balance of {fmt_report_amount(abs(net_dr), currency)}. Its expected side is debit.",
                    "innocent_alternatives": [
                        "Unreconciled bank overdraft, customer advance posted to AR, or missing asset addition entry.",
                    ],
                    "citations": citations,
                })
        elif acct_type == "liability" and net_dr > tolerance:
            if acct_role == "contra_liability" or (acct_role == "" and _CONTRA_LIABILITY_EXCLUSION_RE.search(acct_name)):
                lookalikes.append({
                    "kind": "contra_natural_account_balance",
                    "account_name": acct_name,
                    "reason": "Input tax credit / supplier advance / prepaid balance in duties or payables.",
                    "citations": citations,
                })
            else:
                findings.append({
                    "kind": "contra_natural_account_balance",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "balance_basis": "trial_balance_closing",
                    "account_name": acct_name,
                    "account_type": acct_type,
                    "currency": cur,
                    "excess_amount": fmt_report_amount(net_dr, currency),
                    "calculation": f"Liability account {account_label} has a closing debit balance of {fmt_report_amount(net_dr, currency)}. Its expected side is credit.",
                    "innocent_alternatives": [
                        "Advance payment to vendor or excess tax deposit awaiting invoice booking.",
                    ],
                    "citations": citations,
                })
        elif acct_type == "revenue" and net_dr > tolerance:
            if acct_role == "contra_revenue" or (acct_role == "" and _CONTRA_REVENUE_EXCLUSION_RE.search(acct_name)):
                lookalikes.append({
                    "kind": "contra_natural_account_balance",
                    "account_name": acct_name,
                    "reason": "Sales return / discount / credit note contra-revenue account.",
                    "citations": citations,
                })
            else:
                findings.append({
                    "kind": "contra_natural_account_balance",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "balance_basis": "trial_balance_closing",
                    "account_name": acct_name,
                    "account_type": acct_type,
                    "currency": cur,
                    "excess_amount": fmt_report_amount(net_dr, currency),
                    "calculation": f"Revenue account {account_label} has a closing debit balance of {fmt_report_amount(net_dr, currency)}. Its expected side is credit.",
                    "innocent_alternatives": [
                        "Prior-period revenue reversal or credit note issued in a period with zero fresh billing.",
                    ],
                    "citations": citations,
                })
        elif acct_type == "expense" and net_dr < -tolerance:
            if acct_role == "contra_expense" or (acct_role == "" and _CONTRA_EXPENSE_EXCLUSION_RE.search(acct_name)):
                lookalikes.append({
                    "kind": "contra_natural_account_balance",
                    "account_name": acct_name,
                    "reason": "Purchase return / discount received / expense recovery account.",
                    "citations": citations,
                })
            else:
                findings.append({
                    "kind": "contra_natural_account_balance",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "balance_basis": "trial_balance_closing",
                    "account_name": acct_name,
                    "account_type": acct_type,
                    "currency": cur,
                    "excess_amount": fmt_report_amount(abs(net_dr), currency),
                    "calculation": f"Expense account {account_label} has a closing credit balance of {fmt_report_amount(abs(net_dr), currency)}. Its expected side is debit.",
                    "innocent_alternatives": [
                        "Reversal of prior-month accrual exceeding current-month expense.",
                    ],
                    "citations": citations,
                })

    # 5. Trial Balance Debits == Credits identity
    scoped_fields = {(bool(entity), bool(book)) for entity, book in trial_by_scope}
    if len(scoped_fields) > 1:
        coverage_limitations.append({
            "kind": "trial_balance_scope_unresolved",
            "detail": "Some trial balance rows are missing an entity or book used elsewhere in the export. Complete those fields before checking debits against credits.",
        })
    else:
        for (entity, book), subtotal in sorted(trial_by_scope.items()):
            debits, credits = subtotal["debit"], subtotal["credit"]
            difference = debits - credits
            if abs(difference) <= tolerance:
                continue
            scope = _scope_label(entity, book)
            title = f"Trial balance for {scope}" if scope else "Trial balance"
            findings.append({
                "kind": "trial_balance_out_of_balance",
                "status": "verified_discrepancy",
                "severity": "high",
                "currency": currency,
                "entity": entity,
                "book": book,
                "total_debit": fmt_report_amount(debits, currency),
                "total_credit": fmt_report_amount(credits, currency),
                "balance_difference": fmt_report_amount(difference, currency),
                "excess_amount": fmt_report_amount(abs(difference), currency),
                "calculation": (
                    f"{title} has debits of {fmt_report_amount(debits, currency)} and credits of {fmt_report_amount(credits, currency)}. "
                    f"The difference is {fmt_report_amount(abs(difference), currency)}."
                ),
                "innocent_alternatives": [
                    "Partial CSV export missing one or more ledger groups, or unposted one-sided opening entry.",
                ],
                "citations": [make_citation(subtotal["row"], f"Trial balance for {scope or 'the supplied export'}")],
            })

    # Optional separate P&L rows if provided
    pnl_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    pnl_footing, pnl_findings, pnl_coverage = _check_reported_pnl(pnl_rows or [], currency, tolerance, coa_roles)
    findings.extend(pnl_findings)
    coverage_limitations.extend(pnl_coverage)
    if pnl_rows and not has_pnl_types:
        for row in pnl_rows:
            if _resolve_account_role(row, _account_name(row), coa_roles) in {"reported_net_profit", "subtotal"}:
                continue
            _, _, net_dr = _parse_current_dr_cr(row)
            atype = _normalize_account_type(row)
            if atype == "revenue":
                has_pnl_types = True
                revenue_total += -net_dr
            elif atype == "expense":
                has_pnl_types = True
                expense_total += net_dr
                if _COGS_RE.search(_account_name(row)):
                    cogs_total += net_dr
                _add_account_balance(pnl_by_key, row, atype, net_dr)

    net_profit = revenue_total - expense_total if has_pnl_types else Decimal("0")

    # 6. Balance Sheet identity: Assets = Liabilities + Equity (+ unclosed Net Profit when P&L is in TB)
    if balance_sheet_rows:
        bs_assets = Decimal("0")
        bs_liab = Decimal("0")
        bs_eq = Decimal("0")
        for row in balance_sheet_rows:
            _, _, net_dr = _parse_current_dr_cr(row)
            atype = _normalize_account_type(row)
            if atype == "asset":
                bs_assets += net_dr
            elif atype == "liability":
                bs_liab += -net_dr
            elif atype == "equity":
                bs_eq += -net_dr
        bs_diff = bs_assets - (bs_liab + bs_eq)
        profit_diff = bs_diff - net_profit
        by_amount = f"Assets are {fmt_report_amount(bs_assets, currency)} and liabilities with equity are {fmt_report_amount(bs_liab + bs_eq, currency)}, a difference of {fmt_report_amount(abs(bs_diff), currency)}."
        if abs(bs_diff) > tolerance and has_pnl_types and abs(profit_diff) <= tolerance:
            lookalikes.append({
                "kind": "current_year_profit_not_closed",
                "reason": f"{by_amount} It equals this year's {'profit' if net_profit > 0 else 'loss'}, which is not yet moved to equity.",
                "citations": [make_citation(balance_sheet_rows[0], "This year's result is not yet in equity")],
            })
        elif abs(bs_diff) > tolerance:
            # The export may or may not hold this year's profit. Report only the part that neither reading explains.
            unexplained = min(abs(bs_diff), abs(profit_diff)) if has_pnl_types else abs(bs_diff)
            if not has_pnl_types:
                check_profit = " No profit and loss was supplied, so this may be this year's profit not yet moved to equity."
            elif unexplained < abs(bs_diff):
                check_profit = f" This year's result of {fmt_report_amount(net_profit, currency)} would explain all but {fmt_report_amount(unexplained, currency)}."
            else:
                check_profit = f" This year's result of {fmt_report_amount(net_profit, currency)} does not explain it."
            findings.append({
                "kind": "balance_sheet_out_of_balance",
                "status": "verified_discrepancy" if has_pnl_types else "unexplained_anomaly",
                "severity": "high" if has_pnl_types else "medium",
                "currency": currency,
                "excess_amount": fmt_report_amount(unexplained, currency),
                "calculation": by_amount + check_profit,
                "innocent_alternatives": [
                    "A ledger group missing from the export, or a balance filed under the wrong account type.",
                ],
                "citations": [make_citation(balance_sheet_rows[0], f"BS imbalance {fmt_report_amount(unexplained, currency)}")],
            })
    elif has_bs_types:
        bs_rhs = liabilities_total + equity_total - drawings_dividends_total + net_profit
        bs_diff = assets_total - bs_rhs
        if abs(bs_diff) > tolerance:
            findings.append({
                "kind": "balance_sheet_out_of_balance",
                "status": "verified_discrepancy",
                "severity": "high",
                "currency": currency,
                "excess_amount": fmt_report_amount(abs(bs_diff), currency),
                "calculation": (
                    f"Assets ({fmt_report_amount(assets_total, currency)}) != Liabilities + Equity + Net Profit "
                    f"({fmt_report_amount(bs_rhs, currency)}); diff = {fmt_report_amount(abs(bs_diff), currency)}."
                ),
                "innocent_alternatives": [
                    "Unclassified account_type rows in Trial Balance export.",
                ],
                "citations": [make_citation(trial_balance[0], f"BS identity diff {fmt_report_amount(abs(bs_diff), currency)}")],
            })

    # 7. COGS margin inversion check
    if has_pnl_types and revenue_total > Decimal("0") and (cogs_total < -tolerance or cogs_total > revenue_total):
        findings.append({
            "kind": "cogs_margin_inversion",
            "status": "unexplained_anomaly",
            "severity": "high",
            "currency": currency,
            "excess_amount": fmt_report_amount(abs(cogs_total) if cogs_total < 0 else (cogs_total - revenue_total), currency),
            "calculation": (
                f"COGS ({fmt_report_amount(cogs_total, currency)}) vs Revenue ({fmt_report_amount(revenue_total, currency)}) "
                f"shows {'negative COGS' if cogs_total < 0 else 'negative gross margin'}."
            ),
            "innocent_alternatives": [
                "Year-end closing stock valuation adjustment or heavy promotional discounting / loss-leader SKU mix.",
            ],
            "citations": [make_citation(trial_balance[0] if trial_balance else (pnl_rows or [])[0], "COGS vs Revenue inversion")],
        })

    # 8. Bank closing cash tie-out
    if bank_closing_cash is not None:
        cash_periods = {str(first_supplied(row, "period", "reporting_period") or "").strip() for row in cash_bank_rows}
        if len(trial_by_scope) > 1 or len(cash_periods) > 1:
            coverage_limitations.append({
                "kind": "cash_bank_scope_ambiguous",
                "detail": "Provide the bank closing balance and trial balance for one entity, book and period at a time.",
                "citations": [make_citation(row, "Confirm the closing balance scope") for row in cash_bank_rows[:5]],
            })
        elif cash_bank_rows and not unmapped_cash_candidates:
            cash_diff = cash_bank_tb_total - bank_closing_cash
            if abs(cash_diff) > tolerance:
                findings.append({
                    "kind": "cash_balance_tieout_mismatch",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "currency": currency,
                    "excess_amount": fmt_report_amount(abs(cash_diff), currency),
                    "calculation": (
                        f"Ledger Cash & Bank ({fmt_report_amount(cash_bank_tb_total, currency)}) != "
                        f"Bank Statement Closing Cash ({fmt_report_amount(bank_closing_cash, currency)}); "
                        f"diff = {fmt_report_amount(abs(cash_diff), currency)}."
                    ),
                    "innocent_alternatives": [
                        "Unpresented cheques issued at month-end or deposits in transit (BRS timing items).",
                    ],
                    "citations": [make_citation(row, "Mapped cash or bank account") for row in cash_bank_rows],
                })
        else:
            coverage_limitations.append({
                "kind": "cash_bank_accounts_not_identified",
                "detail": "Confirm which trial balance accounts belong to the bank comparison. Map cash accounts as cash_bank and map other assets to their actual roles.",
                "citations": [make_citation(row, "Confirm the account role") for row in unmapped_cash_candidates[:5]],
            })

    # 9. Prior-period flux, Retained Earnings roll-forward & CapEx-vs-OpEx ratio jump
    prior_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    prior_equity_total = Decimal("0")  # Excludes drawings and dividends.
    prior_drawings_total = Decimal("0")
    prior_profit = Decimal("0")

    for prow in prior_trial_balance or trial_balance:
        p_net_dr = _parse_current_dr_cr(prow)[2] if prior_trial_balance else _parse_prior_net(prow)
        if p_net_dr is None:
            continue
        ptype = _normalize_account_type(prow)
        _add_account_balance(prior_by_key, prow, ptype, p_net_dr)
        if ptype == "equity" and _is_drawings(_resolve_account_role(prow, _account_name(prow), coa_roles), _account_name(prow)):
            prior_drawings_total += p_net_dr
        elif ptype == "equity":
            prior_equity_total += -p_net_dr
        elif ptype in {"revenue", "expense"}:
            prior_profit += -p_net_dr

    if prior_by_key:
        # Retained Earnings / Equity roll-forward check (when equity & P&L exist)
        if has_bs_types and has_pnl_types and (prior_equity_total or prior_drawings_total):
            # In an unclosed Trial Balance, Retained Earnings has not yet absorbed current Net Profit.
            actual_closing_equity = (
                equity_total - drawings_dividends_total + (net_profit if pnl_from_tb else Decimal("0"))
            )
            # Drawings, income and expenses run up through the year, so within one year the prior amounts
            # are already in the current ones. A new year instead opens with last year's profit moved into
            # equity, with or without its drawings. The books are fine if either reading ties.
            closed_year = prior_equity_total + prior_profit
            opening_equity = min(
                (prior_equity_total, closed_year, closed_year - prior_drawings_total),
                key=lambda opening: abs(actual_closing_equity - (opening + net_profit - drawings_dividends_total)),
            )
            expected_closing_equity = opening_equity + net_profit - drawings_dividends_total
            eq_diff = actual_closing_equity - expected_closing_equity
            if abs(eq_diff) > tolerance:
                findings.append({
                    "kind": "retained_earnings_rollforward_mismatch",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "currency": currency,
                    "excess_amount": fmt_report_amount(abs(eq_diff), currency),
                    "calculation": (
                        f"Closing Equity ({fmt_report_amount(actual_closing_equity, currency)}) != Opening Equity ({fmt_report_amount(opening_equity, currency)}) "
                        f"+ Net Profit ({fmt_report_amount(net_profit, currency)}) - Drawings/Dividends ({fmt_report_amount(drawings_dividends_total, currency)}); "
                        f"unexplained diff = {fmt_report_amount(abs(eq_diff), currency)}. "
                        "Opening equity uses the closest of the same-year and new-year readings of the prior trial balance."
                    ),
                    "innocent_alternatives": [
                        "Fresh share capital infusion, prior-period correction, or direct reserve transfer.",
                    ],
                    "citations": [make_citation(trial_balance[0], f"Equity roll-forward diff {fmt_report_amount(abs(eq_diff), currency)}")],
                })

        # CapEx vs OpEx ratio jump
        capex_current, opex_current, current_cost_rows = _cost_balances(current_by_key.values())
        if pnl_by_key:
            _, opex_current, pnl_cost_rows = _cost_balances(pnl_by_key.values())
            current_cost_rows.extend(pnl_cost_rows)
        prior_capex, prior_opex, prior_cost_rows = _cost_balances(prior_by_key.values())
        cur_cap_op_denom = Fraction(capex_current) + Fraction(opex_current)
        pri_cap_op_denom = Fraction(prior_capex) + Fraction(prior_opex)
        if flux_min_amount is not None and cur_cap_op_denom > 0 and pri_cap_op_denom > 0:
            cur_capex_share = Fraction(capex_current) * 100 / cur_cap_op_denom
            pri_capex_share = Fraction(prior_capex) * 100 / pri_cap_op_denom
            share_jump = cur_capex_share - pri_capex_share
            capex_delta = capex_current - prior_capex
            if share_jump >= Fraction(capex_jump_pct) and capex_delta >= flux_min_amount:
                findings.append({
                    "kind": "capex_opex_ratio_jump",
                    "status": "unexplained_anomaly",
                    "severity": "high",
                    "currency": currency,
                    "excess_amount": fmt_report_amount(capex_delta, currency),
                    "calculation": (
                        f"Fixed-asset share of the screened asset and operating expense balances rose {quantize_money(share_jump)} pp "
                        f"({quantize_money(pri_capex_share)}% -> {quantize_money(cur_capex_share)}%), "
                        f"and the fixed-asset balance increased by {fmt_report_amount(capex_delta, currency)}."
                    ),
                    "innocent_alternatives": [
                        "Planned one-time plant, machinery, or enterprise software purchase.",
                    ],
                    "citations": [make_citation(row) for row in current_cost_rows]
                    + ([make_citation(row) for row in prior_cost_rows] if prior_trial_balance else []),
                })

        # Account flux variance outliers
        if flux_min_amount is None:
            coverage_limitations.append({
                "kind": "controller_flux_threshold_missing",
                "detail": f"Supply an approved account movement amount in {currency} with --flux-min-amount for flux and CapEx variance checks.",
            })
        flux_keys = sorted(current_by_key.keys() | prior_by_key.keys()) if flux_min_amount is not None else []
        for akey in flux_keys:
            current_info = current_by_key.get(akey)
            pri_info = prior_by_key.get(akey)
            cur_val = current_info["net_dr"] if current_info else Decimal("0")
            pri_val = pri_info["net_dr"] if pri_info else Decimal("0")
            delta = cur_val - pri_val
            if flux_min_amount is None or abs(delta) < flux_min_amount:
                continue
            reference_info = current_by_key[akey] if akey in current_by_key else prior_by_key[akey]
            acct_name = reference_info["name"]
            cur_code = currency
            cited_rows = current_info["rows"] if current_info else []
            if pri_info and (prior_trial_balance or not current_info):
                cited_rows = [*cited_rows, *pri_info["rows"]]
            citations = [make_citation(row) for row in cited_rows]
            if pri_val == Decimal("0"):
                findings.append({
                    "kind": "account_flux_variance_outlier",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "account_name": acct_name,
                    "currency": cur_code,
                    "excess_amount": fmt_report_amount(abs(delta), currency),
                    "calculation": f"New/previously zero account '{acct_name}' moved by {fmt_report_amount(abs(delta), currency)} (0 -> {fmt_report_amount(cur_val, currency)} net debit).",
                    "innocent_alternatives": [
                        "Newly opened ledger head for a new product line, vendor, or statutory obligation.",
                    ],
                    "citations": citations,
                })
            else:
                pct = (abs(delta) / abs(pri_val)) * Decimal("100")
                if pct >= flux_pct:
                    findings.append({
                        "kind": "account_flux_variance_outlier",
                        "status": "unexplained_anomaly",
                        "severity": "medium",
                        "account_name": acct_name,
                        "currency": cur_code,
                        "excess_amount": fmt_report_amount(abs(delta), currency),
                        "calculation": (
                            f"Account '{acct_name}' flux {quantize_money(pct)}% "
                            f"(prior net debit {fmt_report_amount(pri_val, currency)} -> current net debit {fmt_report_amount(cur_val, currency)}, "
                            f"delta {fmt_report_amount(abs(delta), currency)})."
                        ),
                        "innocent_alternatives": [
                            "Seasonal business volume shift, annual renewal, or one-off contract milestone.",
                        ],
                        "citations": citations,
                    })
    else:
        coverage_limitations.append({
            "kind": "prior_period_missing_for_flux_and_rollforward",
            "detail": "No --prior-trial-balance or prior_balance/opening_balance columns supplied; MoM/YoY flux, CapEx/OpEx shift, and equity roll-forward skipped.",
        })

    return make_check_result(
        check_name="controller",
        parameters={
            "tolerance": str(tolerance),
            "flux_pct": str(flux_pct),
            "flux_min_amount": str(flux_min_amount) if flux_min_amount is not None else None,
            "capex_jump_pct": str(capex_jump_pct),
            "suspense_min_amount": str(suspense_min_amount),
            "default_currency": currency,
        },
        input_summary={
            "trial_balance_rows": len(trial_balance),
            "prior_trial_balance_rows": len(prior_trial_balance or []),
            "pnl_rows": len(pnl_rows or []),
            "balance_sheet_rows": len(balance_sheet_rows or []),
            "total_debit": fmt_report_amount(sum((scope["debit"] for scope in trial_by_scope.values()), Decimal("0")), currency),
            "total_credit": fmt_report_amount(sum((scope["credit"] for scope in trial_by_scope.values()), Decimal("0")), currency),
            "net_profit": fmt_report_amount(net_profit, currency) if has_pnl_types else None,
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage_limitations,
        untrusted_text_warnings=warnings,
        extra={"pnl_footing": pnl_footing} if pnl_footing else None,
    )
