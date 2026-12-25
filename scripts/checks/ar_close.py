"""V1.6-D AR & Close Controls: receipt lapping, credit-memo/write-off SoD, depreciation & accrual cutoffs."""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal
from typing import Any

from finmath import (
    first_supplied,
    FinDataError,
    detect_prompt_injection_markers,
    fmt_report_amount,
    make_check_result,
    make_citation,
    normalize_actor,
    normalize_name,
    parse_date,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
    resolve_currency,
)

_DEPRECIATION_RE = re.compile(r"\b(?:depreciation|amortization|amortisation|dep\s+charge)\b", re.IGNORECASE)
_ACCRUAL_RE = re.compile(r"\b(?:accrual|accrued|provision\s+for\s+expense|unbilled\s+expense)\b", re.IGNORECASE)
_REVERSAL_RE = re.compile(r"(?<!\bnot )\b(?:revers(?:al|als|e|ed|es|ing)?|rev\s+accrual)\b", re.IGNORECASE)
# "To be reversed", "not yet reversed" and "auto-reversing" describe an accrual that still needs its reversal.
_REVERSAL_PLANNED_RE = re.compile(r"\b(?:to\s+be|not\s+yet(?:\s+been)?|not\s+been|will(?:\s+be)?|will\s+auto|auto(?:matically)?|self)[\s-]*(?:auto[\s-]*)?revers", re.IGNORECASE)


def _cust_key(row: dict[str, Any]) -> str:
    cid = str(row.get("customer_id") or row.get("party_id") or "").strip().upper()
    cname = normalize_name(str(row.get("customer_name") or row.get("party_name") or row.get("payer_name") or ""))
    return cid or cname


def _actor_of(row: dict[str, Any]) -> str:
    return normalize_actor(
        row.get("posted_by") or row.get("created_by") or row.get("maker") or row.get("entered_by") or row.get("user") or ""
    )


def _journal_account(row: dict[str, Any]) -> str:
    return str(row.get("account_code") or "").strip().upper() or normalize_name(str(row.get("account_name") or row.get("account") or ""))


def _resolve_journal_role(row: dict[str, Any], coa_roles: dict[str, str] | None) -> str:
    for rfld in ("journal_role", "account_role", "role"):
        val = str(row.get(rfld) or "").strip().lower().replace(" ", "_").replace("-", "_")
        if val:
            return val
    if coa_roles:
        acct = normalize_name(str(row.get("account_name") or row.get("narration") or row.get("description") or ""))
        if acct in coa_roles:
            return str(coa_roles[acct]).strip().lower().replace(" ", "_").replace("-", "_")
    return ""


def check_ar_close_controls(
    *,
    ar_receipts: list[dict[str, Any]] | None = None,
    ar_credit_notes: list[dict[str, Any]] | None = None,
    ar_invoices: list[dict[str, Any]] | None = None,
    journals: list[dict[str, Any]] | None = None,
    fixed_assets: list[dict[str, Any]] | None = None,
    coa_roles: dict[str, str] | None = None,
    approval_threshold: Decimal | None = None,
    tolerance: Decimal = Decimal("1.00"),
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Run V1.6-D AR lapping, credit-memo/write-off SoD, and month-end depreciation/accrual cutoff checks."""
    if not any((ar_receipts, ar_credit_notes, ar_invoices, journals, fixed_assets)):
        raise FinDataError("Supply at least one input for ar-close check.")

    all_rows = (ar_receipts or []) + (ar_credit_notes or []) + (ar_invoices or []) + (journals or []) + (fixed_assets or [])
    warnings = detect_prompt_injection_markers(all_rows)
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    currency = require_single_currency(all_rows, default_currency)

    invoices_by_reference: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for inv in (ar_invoices or []):
        iid = str(inv.get("invoice_id") or inv.get("invoice_no") or "").strip().upper()
        if iid:
            invoices_by_reference[iid].setdefault(_cust_key(inv), inv)

    # 1. AR Customer Receipt Lapping
    receipt_actors: dict[str, list[dict[str, Any]]] = defaultdict(list)
    unresolved_allocations = 0
    for rrow in (ar_receipts or []):
        actor = _actor_of(rrow)
        if actor:
            receipt_actors[actor].append(rrow)
        r_cust = _cust_key(rrow)
        applied_inv = str(rrow.get("invoice_id") or rrow.get("applied_invoice_id") or "").strip().upper()
        amt = parse_optional_decimal(first_supplied(rrow, "amount", "receipt_amount"), "receipt_amount", Decimal("0"))
        candidates = invoices_by_reference.get(applied_inv, {})
        if not r_cust or len(candidates) != 1 or "" in candidates:
            unresolved_allocations += 1
            continue
        invoice_customer, invoice = next(iter(candidates.items()))
        if invoice_customer != r_cust:
            findings.append({
                "kind": "customer_receipt_lapping",
                "status": "corroborated_suspicion",
                "severity": "high",
                "invoice_id": applied_inv,
                "payer_key": r_cust,
                "invoice_customer_key": invoice_customer,
                "recorded_actor": actor or None,
                "currency": resolve_currency(rrow, currency),
                "excess_amount": fmt_report_amount(amt, currency),
                "calculation": (
                    f"Receipt of {fmt_report_amount(amt, currency)} from '{r_cust}' was applied to invoice '{applied_inv}' "
                    f"belonging to different customer '{invoice_customer}'."
                ),
                "innocent_alternatives": ["Parent/sister-concern consolidated payment on behalf of group entity."],
                "citations": [
                    make_citation(rrow, f"receipt from {r_cust} applied to {applied_inv}"),
                    make_citation(invoice, f"invoice {applied_inv} belongs to {invoice_customer}"),
                ],
            })
    if unresolved_allocations:
        coverage.append({
            "kind": "unresolved_ar_receipt_allocation",
            "count": unresolved_allocations,
            "detail": (
                "Some receipts lack a payer or an invoice reference that uniquely identifies a customer. "
                "Provide receipt allocations and customer-scoped invoice identifiers to verify these receipts."
            ),
        })

    # 2. Credit-Memo / Bad-Debt Write-Off SoD & Threshold / Weekend Controls
    for crow in (ar_credit_notes or []):
        actor = _actor_of(crow)
        amt = parse_optional_decimal(first_supplied(crow, "amount", "credit_amount"), "credit_amount", Decimal("0"))
        cur = resolve_currency(crow, currency)
        if actor and actor in receipt_actors:
            findings.append({
                "kind": "ar_credit_memo_sod_or_threshold",
                "status": "corroborated_suspicion",
                "severity": "high",
                "actor": actor,
                "currency": cur,
                "excess_amount": fmt_report_amount(amt, currency),
                "calculation": f"Actor '{actor}' posted both AR cash receipts and AR credit-note/write-off ({fmt_report_amount(amt, currency)}) — SoD conflict.",
                "innocent_alternatives": ["Small finance team with single AR accountant handling both receipts and approved credit notes."],
                "citations": [make_citation(crow, "credit-note/write-off by receipt poster"), make_citation(receipt_actors[actor][0], "receipt posted by same actor")],
            })
        if approval_threshold and approval_threshold > Decimal("0"):
            ratio = amt / approval_threshold
            if Decimal("0.80") <= ratio < Decimal("1.00"):
                findings.append({
                    "kind": "ar_credit_memo_sod_or_threshold",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "currency": cur,
                    "excess_amount": fmt_report_amount(amt, currency),
                    "calculation": f"AR credit note / write-off {fmt_report_amount(amt, currency)} sits at {quantize_money(ratio * Decimal('100'))}% of approval threshold {fmt_report_amount(approval_threshold, currency)}.",
                    "innocent_alternatives": ["Exact commercial dispute settlement coincidentally near approval limit."],
                    "citations": [make_citation(crow, "near-threshold AR write-off")],
                })

    # 3. Fixed Asset / Prepaid Depreciation & Amortization Run Check
    if fixed_assets:
        active_nbv = sum((
            parse_optional_decimal(first_supplied(a, "net_block", "nbv", "amount", "cost"), "net_block", Decimal("0"))
            for a in fixed_assets
        ), Decimal("0"))
        if active_nbv > tolerance and journals is not None:
            has_dep = any(
                _resolve_journal_role(j, coa_roles) == "depreciation"
                or (_resolve_journal_role(j, coa_roles) == "" and _DEPRECIATION_RE.search(str(j.get("narration") or j.get("description") or j.get("account_name") or "")))
                for j in journals
            )
            if not has_dep:
                findings.append({
                    "kind": "missing_depreciation_or_amortization_run",
                    "status": "unexplained_anomaly",
                    "severity": "medium",
                    "currency": currency,
                    "excess_amount": fmt_report_amount(active_nbv, currency),
                    "calculation": f"Active Fixed Assets / Prepaids total {fmt_report_amount(active_nbv, currency)}, but zero depreciation/amortization JEs were posted in journals.",
                    "innocent_alternatives": ["Depreciation posted annually at year-end rather than monthly."],
                    "citations": [make_citation(fixed_assets[0], "active asset block without depreciation JE")],
                })

    # 4. Unreversed Prior-Month Accruals
    if journals:
        accruals: list[tuple[Any, str, Decimal, dict[str, Any], str, int]] = []
        # Entries without reversal wording carry their account and side, and must be equal and opposite there.
        reversals: list[tuple[Any, Decimal, str, int]] = []
        for j in journals:
            raw_dt = j.get("date") or j.get("posting_date")
            if not raw_dt:
                continue
            jdt = parse_date(raw_dt, fmt=date_format, field_name="journal_date")
            txt = str(j.get("narration") or j.get("description") or j.get("account_name") or "")
            dr_v = abs(parse_optional_decimal(j.get("debit"), "debit", Decimal("0")))
            cr_v = abs(parse_optional_decimal(j.get("credit"), "credit", Decimal("0")))
            am_v = abs(parse_optional_decimal(j.get("amount"), "amount", Decimal("0")))
            amt = max(dr_v, cr_v, am_v)
            if amt <= Decimal("0"):
                continue
            jrole = _resolve_journal_role(j, coa_roles)
            account = _journal_account(j)
            side = (dr_v > cr_v) - (cr_v > dr_v)
            month_end_accrual = (jrole == "accrual" or (jrole == "" and _ACCRUAL_RE.search(txt))) and jdt.day >= 25
            planned = bool(_REVERSAL_PLANNED_RE.search(txt)) or (month_end_accrual and re.search(r"\breversing\b", txt, re.IGNORECASE))
            if jrole == "reversal" or (jrole == "" and not planned and _REVERSAL_RE.search(txt)):
                reversals.append((jdt, amt, "", 0))
            elif month_end_accrual:
                accruals.append((jdt, txt, amt, j, account, side))
            elif account and side:
                reversals.append((jdt, amt, account, side))

        if accruals:
            reversals.sort(key=lambda x: (bool(x[2]), x[0], x[1]))  # Entries that say they are reversals come first.
            used_rev: set[int] = set()
            for adt, txt, aamt, arow, account, side in sorted(accruals, key=lambda x: (x[0], x[2], x[1])):
                matched = False
                for r_idx, (rdt, ramt, r_account, r_side) in enumerate(reversals):
                    if r_account and (r_account != account or r_side != -side or rdt.month == adt.month):
                        continue
                    if r_idx not in used_rev and 0 < (rdt - adt).days <= 15 and abs(ramt - aamt) <= tolerance:
                        used_rev.add(r_idx)
                        matched = True
                        break
                has_next_month = any(
                    (lambda jd: jd > adt and (jd.year, jd.month) != (adt.year, adt.month))(
                        parse_date(j.get("date") or j.get("posting_date"), fmt=date_format, field_name="journal_date")
                    )
                    for j in journals
                    if (j.get("date") or j.get("posting_date"))
                )
                if has_next_month and not matched:
                    findings.append({
                        "kind": "unreversed_prior_month_accrual",
                        "status": "unexplained_anomaly",
                        "severity": "medium",
                        "currency": resolve_currency(arow, currency),
                        "excess_amount": fmt_report_amount(aamt, currency),
                        "calculation": f"Month-end accrual '{txt[:60]}' ({fmt_report_amount(aamt, currency)} on {adt.isoformat()}) has no matching reversal in the opening 15 days of the next month.",
                        "innocent_alternatives": ["Vendor invoice not yet received so accrual was intentionally carried forward."],
                        "citations": [make_citation(arow, f"unreversed accrual {fmt_report_amount(aamt, currency)}")],
                    })

    return make_check_result(
        check_name="ar_close",
        parameters={"approval_threshold": str(approval_threshold) if approval_threshold else None, "tolerance": str(tolerance), "default_currency": currency},
        input_summary={
            "ar_receipts_rows": len(ar_receipts or []),
            "ar_credit_notes_rows": len(ar_credit_notes or []),
            "ar_invoices_rows": len(ar_invoices or []),
            "journals_rows": len(journals or []),
            "fixed_assets_rows": len(fixed_assets or []),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
