"""V1.6-A Financial Controller Pack: Trial Balance, P&L, and Balance Sheet read-only audit."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    fmt_money,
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
_DRAWINGS_DIVIDENDS_RE = re.compile(r"\b(?:drawings|dividend|dividends\s+paid|interim\s+dividend)\b", re.IGNORECASE)

_CONTRA_ASSET_EXCLUSION_RE = re.compile(
    r"\b(?:accumulated\s+dep(?:reciation)?|provision\s+for|allowance\s+for|reserve\s+for\s+doubtful|overdraft|od\s+account|cash\s+credit|cc\s+account)\b",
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


def _account_key(row: dict[str, Any]) -> str:
    code = str(row.get("account_code") or row.get("code") or row.get("gl_code") or "").strip().upper()
    name = normalize_name(_account_name(row))
    return f"{code}::{name}" if code else name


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
        if k in row and str(row.get(k) or "").strip() != "":
            dr = parse_decimal(row.get(k), k)
            break
    for k in credit_keys:
        if k in row and str(row.get(k) or "").strip() != "":
            cr = parse_decimal(row.get(k), k)
            break
    if dr is not None or cr is not None:
        dr_val = dr or Decimal("0")
        cr_val = cr or Decimal("0")
        return dr_val, cr_val, dr_val - cr_val

    for k in balance_keys:
        if k in row and str(row.get(k) or "").strip() != "":
            bal = parse_decimal(row.get(k), k)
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


def check_controller_audit(
    trial_balance: list[dict[str, Any]],
    *,
    prior_trial_balance: list[dict[str, Any]] | None = None,
    pnl_rows: list[dict[str, Any]] | None = None,
    balance_sheet_rows: list[dict[str, Any]] | None = None,
    bank_closing_cash: Decimal | None = None,
    tolerance: Decimal = Decimal("1.00"),
    flux_pct: Decimal = Decimal("25"),
    flux_min_amount: Decimal = Decimal("50000"),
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
    total_dr = Decimal("0")
    total_cr = Decimal("0")

    assets_total = Decimal("0")
    liabilities_total = Decimal("0")
    equity_total = Decimal("0")
    revenue_total = Decimal("0")
    expense_total = Decimal("0")
    cogs_total = Decimal("0")
    capex_current = Decimal("0")
    opex_current = Decimal("0")
    cash_bank_tb_total = Decimal("0")
    has_cash_bank_account = False
    has_bs_types = False
    has_pnl_types = False
    pnl_from_tb = False
    current_by_key: dict[str, dict[str, Any]] = {}
    drawings_dividends_total = Decimal("0")
    retained_earnings_current: Decimal | None = None

    for row in trial_balance:
        dr, cr, net_dr = _parse_current_dr_cr(row)
        total_dr += dr
        total_cr += cr
        acct_name = _account_name(row)
        acct_type = _normalize_account_type(row)
        akey = _account_key(row)
        cur = resolve_currency(row, currency)
        if cur != currency:
            raise FinDataError(
                f"Mixed currencies in Trial Balance ({currency} and {cur}); separate exports by currency before controller audit."
            )

        if akey in current_by_key:
            current_by_key[akey]["dr"] += dr
            current_by_key[akey]["cr"] += cr
            current_by_key[akey]["net_dr"] += net_dr
        else:
            current_by_key[akey] = {
                "row": row,
                "name": acct_name,
                "type": acct_type,
                "dr": dr,
                "cr": cr,
                "net_dr": net_dr,
                "currency": cur,
            }

        if acct_type == "asset":
            has_bs_types = True
            assets_total += net_dr
            if _CAPEX_RE.search(acct_name) and not _CONTRA_ASSET_EXCLUSION_RE.search(acct_name):
                capex_current += max(Decimal("0"), net_dr)
            if _CASH_BANK_RE.search(acct_name) and not _CONTRA_ASSET_EXCLUSION_RE.search(acct_name):
                cash_bank_tb_total += net_dr
                has_cash_bank_account = True
        elif acct_type == "liability":
            has_bs_types = True
            liabilities_total += -net_dr
        elif acct_type == "equity":
            has_bs_types = True
            if _DRAWINGS_DIVIDENDS_RE.search(acct_name):
                drawings_dividends_total += net_dr
            else:
                equity_total += -net_dr
                if _RETAINED_EARNINGS_RE.search(acct_name):
                    retained_earnings_current = (retained_earnings_current or Decimal("0")) + (-net_dr)
        elif acct_type == "revenue":
            has_pnl_types = True
            pnl_from_tb = True
            revenue_total += -net_dr
        elif acct_type == "expense":
            has_pnl_types = True
            pnl_from_tb = True
            expense_total += net_dr
            if _COGS_RE.search(acct_name):
                cogs_total += net_dr
            else:
                opex_current += max(Decimal("0"), net_dr)

        # 1. Persistent suspense, clearing & round-off accounts
        if _SUSPENSE_RE.search(acct_name) and abs(net_dr) >= suspense_min_amount:
            findings.append({
                "kind": "persistent_suspense_or_clearing_balance",
                "status": "corroborated_suspicion",
                "severity": "high" if abs(net_dr) >= flux_min_amount else "medium",
                "account_name": acct_name,
                "currency": cur,
                "excess_amount": str(quantize_money(abs(net_dr))),
                "calculation": f"Suspense/clearing account '{acct_name}' carries non-zero balance {fmt_money(abs(net_dr))} ({'Dr' if net_dr >= 0 else 'Cr'}).",
                "innocent_alternatives": [
                    "Month-end bank clearing or payroll accrual awaiting final invoice classification.",
                ],
                "citations": [make_citation(row, f"suspense/clearing balance {fmt_money(abs(net_dr))}")],
            })

        # 2. Uncleared intercompany balances
        if _INTERCOMPANY_RE.search(acct_name) and abs(net_dr) > tolerance:
            findings.append({
                "kind": "uncleared_intercompany_balance",
                "status": "unexplained_anomaly",
                "severity": "medium",
                "account_name": acct_name,
                "currency": cur,
                "excess_amount": str(quantize_money(abs(net_dr))),
                "calculation": f"Intercompany account '{acct_name}' has uncleared balance {fmt_money(abs(net_dr))} ({'Dr' if net_dr >= 0 else 'Cr'}).",
                "innocent_alternatives": [
                    "In-transit intercompany transfer or cross-charge not yet eliminated in consolidation.",
                ],
                "citations": [make_citation(row, f"intercompany balance {fmt_money(abs(net_dr))}")],
            })

        # 3. Negative inventory
        if _INVENTORY_RE.search(acct_name) and net_dr < -tolerance:
            findings.append({
                "kind": "negative_inventory_balance",
                "status": "verified_discrepancy",
                "severity": "high",
                "account_name": acct_name,
                "currency": cur,
                "excess_amount": str(quantize_money(abs(net_dr))),
                "calculation": f"Inventory account '{acct_name}' carries credit (negative) balance {fmt_money(abs(net_dr))}.",
                "innocent_alternatives": [
                    "Goods dispatched/billed before GRN/purchase bill was posted in the ledger.",
                ],
                "citations": [make_citation(row, f"negative inventory {fmt_money(abs(net_dr))}")],
            })

        # 4. Contra-natural balances with explicit contra-account lookalike guards
        if acct_type == "asset" and net_dr < -tolerance and not _INVENTORY_RE.search(acct_name):
            if _CONTRA_ASSET_EXCLUSION_RE.search(acct_name):
                lookalikes.append({
                    "kind": "contra_natural_account_balance",
                    "account_name": acct_name,
                    "reason": "Legitimate contra-asset or bank overdraft/CC facility.",
                    "citations": [make_citation(row, "contra-asset excluded")],
                })
            else:
                findings.append({
                    "kind": "contra_natural_account_balance",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "account_name": acct_name,
                    "account_type": acct_type,
                    "currency": cur,
                    "excess_amount": str(quantize_money(abs(net_dr))),
                    "calculation": f"Asset account '{acct_name}' has abnormal credit balance {fmt_money(abs(net_dr))} (natural balance is Debit).",
                    "innocent_alternatives": [
                        "Unreconciled bank overdraft, customer advance posted to AR, or missing asset addition entry.",
                    ],
                    "citations": [make_citation(row, f"abnormal credit balance {fmt_money(abs(net_dr))}")],
                })
        elif acct_type == "liability" and net_dr > tolerance:
            if _CONTRA_LIABILITY_EXCLUSION_RE.search(acct_name):
                lookalikes.append({
                    "kind": "contra_natural_account_balance",
                    "account_name": acct_name,
                    "reason": "Input tax credit / supplier advance / prepaid balance in duties or payables.",
                    "citations": [make_citation(row, "contra-liability excluded")],
                })
            else:
                findings.append({
                    "kind": "contra_natural_account_balance",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "account_name": acct_name,
                    "account_type": acct_type,
                    "currency": cur,
                    "excess_amount": str(quantize_money(net_dr)),
                    "calculation": f"Liability account '{acct_name}' has abnormal debit balance {fmt_money(net_dr)} (natural balance is Credit).",
                    "innocent_alternatives": [
                        "Advance payment to vendor or excess tax deposit awaiting invoice booking.",
                    ],
                    "citations": [make_citation(row, f"abnormal debit balance {fmt_money(net_dr)}")],
                })
        elif acct_type == "revenue" and net_dr > tolerance:
            if _CONTRA_REVENUE_EXCLUSION_RE.search(acct_name):
                lookalikes.append({
                    "kind": "contra_natural_account_balance",
                    "account_name": acct_name,
                    "reason": "Sales return / discount / credit note contra-revenue account.",
                    "citations": [make_citation(row, "contra-revenue excluded")],
                })
            else:
                findings.append({
                    "kind": "contra_natural_account_balance",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "account_name": acct_name,
                    "account_type": acct_type,
                    "currency": cur,
                    "excess_amount": str(quantize_money(net_dr)),
                    "calculation": f"Revenue account '{acct_name}' has abnormal net debit balance {fmt_money(net_dr)} (natural balance is Credit).",
                    "innocent_alternatives": [
                        "Prior-period revenue reversal or credit note issued in a period with zero fresh billing.",
                    ],
                    "citations": [make_citation(row, f"abnormal debit revenue {fmt_money(net_dr)}")],
                })
        elif acct_type == "expense" and net_dr < -tolerance:
            if _CONTRA_EXPENSE_EXCLUSION_RE.search(acct_name):
                lookalikes.append({
                    "kind": "contra_natural_account_balance",
                    "account_name": acct_name,
                    "reason": "Purchase return / discount received / expense recovery account.",
                    "citations": [make_citation(row, "contra-expense excluded")],
                })
            else:
                findings.append({
                    "kind": "contra_natural_account_balance",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "account_name": acct_name,
                    "account_type": acct_type,
                    "currency": cur,
                    "excess_amount": str(quantize_money(abs(net_dr))),
                    "calculation": f"Expense account '{acct_name}' has abnormal net credit balance {fmt_money(abs(net_dr))} (natural balance is Debit).",
                    "innocent_alternatives": [
                        "Reversal of prior-month accrual exceeding current-month expense.",
                    ],
                    "citations": [make_citation(row, f"abnormal credit expense {fmt_money(abs(net_dr))}")],
                })

    # 5. Trial Balance Debits == Credits identity
    tb_diff = total_dr - total_cr
    if trial_balance and abs(tb_diff) > tolerance:
        findings.append({
            "kind": "trial_balance_out_of_balance",
            "status": "verified_discrepancy",
            "severity": "high",
            "currency": currency,
            "excess_amount": str(quantize_money(abs(tb_diff))),
            "calculation": (
                f"Trial Balance Debits ({fmt_money(total_dr)}) != Credits ({fmt_money(total_cr)}); "
                f"imbalance = {fmt_money(abs(tb_diff))}."
            ),
            "innocent_alternatives": [
                "Partial CSV export missing one or more ledger groups, or unposted one-sided opening entry.",
            ],
            "citations": [make_citation(trial_balance[0], f"TB imbalance {fmt_money(abs(tb_diff))}")],
        })

    # Optional separate P&L rows if provided
    if pnl_rows and not has_pnl_types:
        for row in pnl_rows:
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
                else:
                    opex_current += max(Decimal("0"), net_dr)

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
        if abs(bs_diff) > tolerance:
            findings.append({
                "kind": "balance_sheet_out_of_balance",
                "status": "verified_discrepancy",
                "severity": "high",
                "currency": currency,
                "excess_amount": str(quantize_money(abs(bs_diff))),
                "calculation": (
                    f"Balance Sheet Assets ({fmt_money(bs_assets)}) != "
                    f"Liabilities + Equity ({fmt_money(bs_liab + bs_eq)}); diff = {fmt_money(abs(bs_diff))}."
                ),
                "innocent_alternatives": [
                    "Current-year profit/loss not yet transferred to Reserves & Surplus in the export.",
                ],
                "citations": [make_citation(balance_sheet_rows[0], f"BS imbalance {fmt_money(abs(bs_diff))}")],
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
                "excess_amount": str(quantize_money(abs(bs_diff))),
                "calculation": (
                    f"Assets ({fmt_money(assets_total)}) != Liabilities + Equity + Net Profit "
                    f"({fmt_money(bs_rhs)}); diff = {fmt_money(abs(bs_diff))}."
                ),
                "innocent_alternatives": [
                    "Unclassified account_type rows in Trial Balance export.",
                ],
                "citations": [make_citation(trial_balance[0], f"BS identity diff {fmt_money(abs(bs_diff))}")],
            })

    # 7. COGS margin inversion check
    if has_pnl_types and revenue_total > Decimal("0") and (cogs_total < -tolerance or cogs_total > revenue_total):
        findings.append({
            "kind": "cogs_margin_inversion",
            "status": "unexplained_anomaly",
            "severity": "high",
            "currency": currency,
            "excess_amount": str(quantize_money(abs(cogs_total) if cogs_total < 0 else (cogs_total - revenue_total))),
            "calculation": (
                f"COGS ({fmt_money(cogs_total)}) vs Revenue ({fmt_money(revenue_total)}) "
                f"shows {'negative COGS' if cogs_total < 0 else 'negative gross margin'}."
            ),
            "innocent_alternatives": [
                "Year-end closing stock valuation adjustment or heavy promotional discounting / loss-leader SKU mix.",
            ],
            "citations": [make_citation(trial_balance[0] if trial_balance else (pnl_rows or [])[0], "COGS vs Revenue inversion")],
        })

    # 8. Bank closing cash tie-out
    if bank_closing_cash is not None:
        if has_cash_bank_account:
            cash_diff = cash_bank_tb_total - bank_closing_cash
            if abs(cash_diff) > tolerance:
                findings.append({
                    "kind": "cash_balance_tieout_mismatch",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "currency": currency,
                    "excess_amount": str(quantize_money(abs(cash_diff))),
                    "calculation": (
                        f"Ledger Cash & Bank ({fmt_money(cash_bank_tb_total)}) != "
                        f"Bank Statement Closing Cash ({fmt_money(bank_closing_cash)}); "
                        f"diff = {fmt_money(abs(cash_diff))}."
                    ),
                    "innocent_alternatives": [
                        "Unpresented cheques issued at month-end or deposits in transit (BRS timing items).",
                    ],
                    "citations": [make_citation(trial_balance[0], f"Cash tie-out diff {fmt_money(abs(cash_diff))}")],
                })
        else:
            coverage_limitations.append({
                "kind": "cash_bank_accounts_not_identified",
                "detail": "bank_closing_cash was supplied but no Cash/Bank Asset accounts were matched in the Trial Balance.",
            })

    # 9. Prior-period flux, Retained Earnings roll-forward & CapEx-vs-OpEx ratio jump
    prior_by_key: dict[str, dict[str, Any]] = {}
    prior_equity_total = Decimal("0")
    prior_capex = Decimal("0")
    prior_opex = Decimal("0")

    if prior_trial_balance:
        for prow in prior_trial_balance:
            _, _, p_net_dr = _parse_current_dr_cr(prow)
            ptype = _normalize_account_type(prow)
            pname = _account_name(prow)
            pkey = _account_key(prow)
            prior_by_key[pkey] = {"row": prow, "name": pname, "type": ptype, "net_dr": p_net_dr}
            if ptype == "equity":
                prior_equity_total += -p_net_dr
            elif ptype == "asset" and _CAPEX_RE.search(pname) and not _CONTRA_ASSET_EXCLUSION_RE.search(pname):
                prior_capex += max(Decimal("0"), p_net_dr)
            elif ptype == "expense" and not _COGS_RE.search(pname):
                prior_opex += max(Decimal("0"), p_net_dr)
    else:
        for akey, cur_info in current_by_key.items():
            embedded_prior_net = _parse_prior_net(cur_info["row"])
            if embedded_prior_net is not None:
                prior_by_key[akey] = {
                    "row": cur_info["row"],
                    "name": cur_info["name"],
                    "type": cur_info["type"],
                    "net_dr": embedded_prior_net,
                }
                if cur_info["type"] == "equity":
                    prior_equity_total += -embedded_prior_net
                elif cur_info["type"] == "asset" and _CAPEX_RE.search(cur_info["name"]) and not _CONTRA_ASSET_EXCLUSION_RE.search(cur_info["name"]):
                    prior_capex += max(Decimal("0"), embedded_prior_net)
                elif cur_info["type"] == "expense" and not _COGS_RE.search(cur_info["name"]):
                    prior_opex += max(Decimal("0"), embedded_prior_net)

    if prior_by_key:
        # Retained Earnings / Equity roll-forward check (when equity & P&L exist)
        if has_bs_types and has_pnl_types and prior_equity_total != Decimal("0"):
            expected_closing_equity = prior_equity_total + net_profit - drawings_dividends_total
            # In an unclosed Trial Balance, Retained Earnings has not yet absorbed current Net Profit.
            actual_closing_equity = (
                equity_total - drawings_dividends_total + (net_profit if pnl_from_tb else Decimal("0"))
            )
            eq_diff = actual_closing_equity - expected_closing_equity
            if abs(eq_diff) > tolerance:
                findings.append({
                    "kind": "retained_earnings_rollforward_mismatch",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "currency": currency,
                    "excess_amount": str(quantize_money(abs(eq_diff))),
                    "calculation": (
                        f"Closing Equity ({fmt_money(actual_closing_equity)}) != Prior Equity ({fmt_money(prior_equity_total)}) "
                        f"+ Net Profit ({fmt_money(net_profit)}) - Drawings/Dividends ({fmt_money(drawings_dividends_total)}); "
                        f"unexplained diff = {fmt_money(abs(eq_diff))}."
                    ),
                    "innocent_alternatives": [
                        "Fresh share capital infusion, prior-period adjustment (Ind AS 8 / AS 5), or direct reserve transfer.",
                    ],
                    "citations": [make_citation(trial_balance[0], f"Equity roll-forward diff {fmt_money(abs(eq_diff))}")],
                })

        # CapEx vs OpEx ratio jump
        cur_cap_op_denom = capex_current + opex_current
        pri_cap_op_denom = prior_capex + prior_opex
        if cur_cap_op_denom > Decimal("0") and pri_cap_op_denom > Decimal("0"):
            cur_capex_share = (capex_current / cur_cap_op_denom) * Decimal("100")
            pri_capex_share = (prior_capex / pri_cap_op_denom) * Decimal("100")
            share_jump = cur_capex_share - pri_capex_share
            capex_delta = capex_current - prior_capex
            if share_jump >= capex_jump_pct and capex_delta >= flux_min_amount:
                findings.append({
                    "kind": "capex_opex_ratio_jump",
                    "status": "unexplained_anomaly",
                    "severity": "high",
                    "currency": currency,
                    "excess_amount": str(quantize_money(capex_delta)),
                    "calculation": (
                        f"CapEx share of (CapEx+OpEx) jumped +{quantize_money(share_jump)} pp "
                        f"({quantize_money(pri_capex_share)}% -> {quantize_money(cur_capex_share)}%), "
                        f"CapEx delta = {fmt_money(capex_delta)}."
                    ),
                    "innocent_alternatives": [
                        "Planned one-time plant, machinery, or enterprise software purchase.",
                    ],
                    "citations": [make_citation(trial_balance[0], f"CapEx share jump +{quantize_money(share_jump)} pp")],
                })

        # Account flux variance outliers
        for akey in sorted(set(current_by_key.keys()) | set(prior_by_key.keys())):
            current_info = current_by_key.get(akey)
            pri_info = prior_by_key.get(akey)
            cur_val = current_info["net_dr"] if current_info else Decimal("0")
            pri_val = pri_info["net_dr"] if pri_info else Decimal("0")
            delta = cur_val - pri_val
            if abs(delta) < flux_min_amount:
                continue
            reference_info = current_by_key[akey] if akey in current_by_key else prior_by_key[akey]
            acct_name = reference_info["name"]
            cur_code = reference_info.get("currency", currency)
            row_ref = reference_info["row"]
            if pri_val == Decimal("0"):
                findings.append({
                    "kind": "account_flux_variance_outlier",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "account_name": acct_name,
                    "currency": cur_code,
                    "excess_amount": str(quantize_money(abs(delta))),
                    "calculation": f"New/previously zero account '{acct_name}' moved by {fmt_money(abs(delta))} (0 -> {fmt_money(abs(cur_val))}).",
                    "innocent_alternatives": [
                        "Newly opened ledger head for a new product line, vendor, or statutory obligation.",
                    ],
                    "citations": [make_citation(row_ref, f"new/flux {fmt_money(abs(delta))}")],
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
                        "excess_amount": str(quantize_money(abs(delta))),
                        "calculation": (
                            f"Account '{acct_name}' flux {quantize_money(pct)}% "
                            f"(prior {fmt_money(abs(pri_val))} -> current {fmt_money(abs(cur_val))}, "
                            f"delta {fmt_money(abs(delta))})."
                        ),
                        "innocent_alternatives": [
                            "Seasonal business volume shift, annual renewal, or one-off contract milestone.",
                        ],
                        "citations": [make_citation(row_ref, f"flux {quantize_money(pct)}% ({fmt_money(abs(delta))})")],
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
            "flux_min_amount": str(flux_min_amount),
            "capex_jump_pct": str(capex_jump_pct),
            "suspense_min_amount": str(suspense_min_amount),
            "default_currency": currency,
        },
        input_summary={
            "trial_balance_rows": len(trial_balance),
            "prior_trial_balance_rows": len(prior_trial_balance or []),
            "pnl_rows": len(pnl_rows or []),
            "balance_sheet_rows": len(balance_sheet_rows or []),
            "total_debit": str(quantize_money(total_dr)),
            "total_credit": str(quantize_money(total_cr)),
            "net_profit": str(quantize_money(net_profit)) if has_pnl_types else None,
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage_limitations,
        untrusted_text_warnings=warnings,
    )
