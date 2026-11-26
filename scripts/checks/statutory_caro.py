"""CARO 2020 & India Statutory Governance: RPT Arm's-Length, Sec 269SS/269T, MSMED Sec 16 Interest & Drawing Power."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    first_supplied,
    fmt_report_amount,
    make_check_result,
    make_citation,
    normalize_name,
    parse_date,
    parse_optional_date,
    parse_optional_decimal,
    quantize_money,
    require_single_currency,
    resolve_currency,
)

_CASH_MODES = frozenset({"cash", "petty_cash", "hard_cash"})
_LOAN_DEPOSIT_TYPES = frozenset({"loan_taken", "loan_repaid", "deposit_accepted", "deposit_repaid", "unsecured_loan", "intercorporate_deposit"})
_OUTBOUND_FUNDING_TYPES = {"loan_advanced", "intercorporate_advance", "intercorporate_deposit_placed", "related_party_transfer"}
_YES = {"true", "1", "yes", "y"}


def _check_related_party_funding(
    transactions: list[dict[str, Any]], relationships: list[dict[str, Any]],
    approvals: list[dict[str, Any]] | None, as_of_date: str | None, date_format: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    relationship_index: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    approval_index: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    coverage: list[dict[str, Any]] = []
    if not relationships:
        coverage.append({"kind": "rpt_relationship_register_empty", "detail": "Supply an independent relationship register with its covered entities and effective dates."})
    if approvals is None:
        coverage.append({"kind": "rpt_funding_approval_register_missing", "detail": "Provide the independent approval register to test funding approval."})
    for row in relationships:
        relationship_index[_funding_parties(row)].append(row)
    for row in approvals or []:
        approval_index[(*_funding_parties(row), str(row.get("transaction_id") or "").strip())].append(row)
    as_of = parse_optional_date(as_of_date, field_name="rpt.as_of_date", fmt=date_format)
    findings: list[dict[str, Any]] = []
    unresolved = 0
    funding: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in transactions:
        kind = str(row.get("txn_type") or "").strip().lower()
        if kind in _OUTBOUND_FUNDING_TYPES and parse_optional_decimal(row.get("amount"), "rpt.amount") > 0:
            funding[(*_funding_parties(row), str(row.get("transaction_id") or "").strip())].append(row)
    for key, rows in sorted(funding.items()):
        if not all(key) or len(rows) != 1:
            unresolved += len(rows)
            continue
        row = rows[0]
        posted = parse_optional_date(row.get("date"), field_name="rpt.date", fmt=date_format)
        if posted is None:
            unresolved += 1
            continue
        if as_of is not None and posted > as_of:
            continue
        candidates = relationship_index[(key[0], key[1])]
        effective_relationships = []
        for relation in candidates:
            effective = parse_optional_date(relation.get("effective_from"), field_name="rpt.effective_from", fmt=date_format)
            end = parse_optional_date(relation.get("effective_to"), field_name="rpt.effective_to", fmt=date_format)
            if effective is not None and effective <= posted and (end is None or posted <= end):
                effective_relationships.append(relation)
        claimed_related = str(row.get("is_related_party") or row.get("related_party") or "").strip().lower() in _YES
        if not effective_relationships:
            if claimed_related or candidates or str(row.get("txn_type") or "").strip().lower() == "related_party_transfer":
                unresolved += 1
            continue
        if len(effective_relationships) != 1 or not str(effective_relationships[0].get("relationship_ref") or "").strip():
            unresolved += 1
            continue
        relation = effective_relationships[0]
        if row.get("_source_file") and row.get("_source_file") == relation.get("_source_file"):
            unresolved += 1
            continue
        requires_approval = str(relation.get("approval_required") or "").strip().lower() in _YES
        amount = parse_optional_decimal(row.get("amount"), "rpt.amount")
        approvals_for_transfer = approval_index[key]
        dated_approvals = []
        for approval in approvals_for_transfer:
            approved_date = parse_optional_date(approval.get("approval_date"), field_name="rpt.approval_date", fmt=date_format)
            if approved_date is not None and approved_date <= posted:
                dated_approvals.append((approved_date, approval))
        latest = max((approval_date for approval_date, _ in dated_approvals), default=None)
        current_approvals = [approval for approval_date, approval in dated_approvals if approval_date == latest]
        valid_approval = bool(current_approvals) and all(
            str(approval.get("status") or "").strip().lower() == "approved"
            and str(approval.get("approval_ref") or "").strip()
            and parse_optional_decimal(approval.get("approved_amount"), "rpt.approved_amount") >= amount
            and (not row.get("_source_file") or row.get("_source_file") != approval.get("_source_file"))
            for approval in current_approvals
        )
        issues = []
        if not claimed_related:
            issues.append("the books do not mark the counterparty as related")
        if requires_approval and approvals is not None and not valid_approval:
            issues.append("the supplied register has no matching effective approval for the transfer amount")
        if issues:
            findings.append({
                "kind": "rpt_funding_governance_exception", "status": "unexplained_anomaly", "evidence_confidence": "medium",
                "entity_id": key[0], "counterparty_id": key[1], "transaction_id": key[2],
                "currency": "INR", "excess_amount": fmt_report_amount(amount, 'INR'),
                "calculation": f"Funding transfer {key[2]} of INR {fmt_report_amount(amount, 'INR')} matches an active relationship. " + ". ".join(issue.capitalize() for issue in issues) + ". The amount is the transfer under review.",
                "citations": [make_citation(row, "Funding transfer"), make_citation(relation, "Independent relationship register")]
                + [make_citation(approval, "Provided approval record") for approval in approvals_for_transfer],
                "alternative_explanations": ["An authorized approval or correct related-party classification may be recorded in a separate group register."],
            })
    if unresolved:
        coverage.append({"kind": "rpt_funding_scope_unresolved", "count": unresolved, "detail": "Supply unique transfer identifiers, transaction dates, and unambiguous dated relationship records."})
    return findings, coverage


def _funding_parties(row: dict[str, Any]) -> tuple[str, str]:
    return str(row.get("entity_id") or "").strip(), str(row.get("counterparty_id") or "").strip()


def check_statutory_caro_audit(
    *,
    transactions: list[dict[str, Any]] | None = None,
    relationships: list[dict[str, Any]] | None = None,
    rpt_approvals: list[dict[str, Any]] | None = None,
    msme_payables: list[dict[str, Any]] | None = None,
    dp_inputs: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    rpt_rate_dev_pct: Decimal = Decimal("15"),
    sec_269_limit: Decimal = Decimal("20000"),
    rbi_bank_rate_pct: Decimal = Decimal("6.5"),
    dp_margin_pct: Decimal = Decimal("25"),
    tolerance: Decimal = Decimal("1.00"),
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Run CARO 2020 / Income-tax Sec 269SS-269T / MSMED Sec 16 / Bank Drawing Power checks."""
    if not any((transactions, msme_payables, dp_inputs)):
        raise FinDataError("Supply at least one input (--transactions, --msme-payables, or --dp-inputs) for statutory-audit.")
    if not 0 <= dp_margin_pct <= 100 or rbi_bank_rate_pct < 0:
        raise FinDataError("Drawing-power margin must be between 0 and 100, and the bank rate must be nonnegative.")
    if (relationships is not None and transactions is None) or (rpt_approvals is not None and relationships is None):
        raise FinDataError("Related-party funding review requires transactions and a relationship register.")

    transaction_rows = transactions or []
    other_rows = (msme_payables or []) + (dp_inputs or [])
    warnings = detect_prompt_injection_markers(transaction_rows + other_rows + (relationships or []) + (rpt_approvals or []))
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    as_dt = parse_date(as_of_date, fmt=date_format, field_name="as_of_date") if as_of_date else None
    after_cutoff = 0
    if as_dt and transaction_rows:
        dated_rows = [(row, first_supplied(row, "date", "transaction_date", "txn_date", "posting_date")) for row in transaction_rows]
        if not any(raw_date is not None for _, raw_date in dated_rows):
            coverage.append({"kind": "statutory_transaction_dates_missing", "count": len(transaction_rows),
                             "detail": "The transaction screens used the supplied undated snapshot. Supply transaction dates to verify its cutoff."})
        else:
            transaction_rows = []
            invalid_date = 0
            for row, raw_date in dated_rows:
                try:
                    posted = parse_date(raw_date, field_name="transaction_date", fmt=date_format)
                except FinDataError:
                    invalid_date += 1
                    continue
                if posted <= as_dt:
                    transaction_rows.append(row)
                else:
                    after_cutoff += 1
            if invalid_date:
                coverage.append({"kind": "statutory_transaction_dates_invalid", "count": invalid_date,
                                 "detail": "Excluded rows with missing or invalid transaction dates from the dated screens."})

    currency = require_single_currency(transaction_rows + other_rows, default_currency or "INR")
    if currency != "INR":
        raise FinDataError("Indian statutory amounts must use INR reporting currency.")
    if any(resolve_currency(row, currency) != currency for row in rpt_approvals or []):
        raise FinDataError("Related-party approvals must use INR reporting currency.")
    if relationships is not None:
        funding_findings, funding_coverage = _check_related_party_funding(transactions or [], relationships, rpt_approvals, as_of_date, date_format)
        findings.extend(funding_findings)
        coverage.extend(funding_coverage)

    # 1. Related-Party (RPT) Arm's-Length Rate Check & Sec 269SS/269T Cash Loan Limits
    if transaction_rows:
        third_party_rates: dict[str, list[tuple[dict[str, Any], Decimal]]] = defaultdict(list)
        rpt_rows: list[dict[str, Any]] = []
        for row in transaction_rows:
            is_rpt = str(row.get("is_related_party") or row.get("related_party") or "").strip().lower() in {"true", "1", "yes", "y"}
            item = normalize_name(str(row.get("item_code") or row.get("description") or row.get("service") or ""))
            rate = parse_optional_decimal(first_supplied(row, "unit_price", "rate"), "unit_price", Decimal("0"))
            if item and rate > Decimal("0"):
                if is_rpt:
                    rpt_rows.append(row)
                else:
                    third_party_rates[item].append((row, rate))

            # Sec 269SS / 269T cash loan/deposit >= 20,000
            mode = str(row.get("payment_mode") or row.get("mode") or "").strip().lower().replace(" ", "_")
            ttype = str(row.get("txn_type") or row.get("record_type") or "").strip().lower().replace(" ", "_")
            amt = parse_optional_decimal(row.get("amount"), "amount", Decimal("0"))
            if mode in _CASH_MODES and ttype in _LOAN_DEPOSIT_TYPES and amt >= sec_269_limit:
                findings.append({
                    "kind": "sec_269ss_269t_cash_loan_violation",
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "currency": resolve_currency(row, currency),
                    "excess_amount": fmt_report_amount(amt, currency),
                    "calculation": f"Cash {ttype} of {fmt_report_amount(amt, currency)} meets/exceeds Sec 269SS/269T limit {fmt_report_amount(sec_269_limit, currency)}.",
                    "innocent_alternatives": ["Journal adjustment mislabeled as 'cash' in export."],
                    "citations": [make_citation(row, f"Sec 269SS/269T cash {ttype}")],
                })

        for rrow in rpt_rows:
            item = normalize_name(str(rrow.get("item_code") or rrow.get("description") or rrow.get("service") or ""))
            rate = parse_optional_decimal(first_supplied(rrow, "unit_price", "rate"), "unit_price", Decimal("0"))
            bench_list = third_party_rates.get(item)
            if not bench_list:
                continue
            avg_bench = sum((benchmark_rate for _, benchmark_rate in bench_list), Decimal(0)) / Decimal(len(bench_list))
            dev_pct = (abs(rate - avg_bench) / avg_bench) * Decimal("100")
            if dev_pct >= rpt_rate_dev_pct:
                qty = parse_optional_decimal(first_supplied(rrow, "qty", "quantity"), "qty")
                impact = abs(rate - avg_bench) * qty if qty > 0 else None
                findings.append({
                    "kind": "rpt_arms_length_rate_deviation",
                    "status": "unexplained_anomaly",
                    "severity": "high",
                    "item": item,
                    "currency": resolve_currency(rrow, currency),
                    "excess_amount": fmt_report_amount(impact, currency) if impact is not None else None,
                    "calculation": (
                        f"Related-party rate {fmt_report_amount(rate, currency)} for '{item}' deviates {quantize_money(dev_pct)}% "
                        f"from third-party average {fmt_report_amount(avg_bench, currency)}."
                        + (f" Rate difference on the recorded quantity is {fmt_report_amount(impact, currency)}." if impact is not None
                           else " Supply a positive quantity to value the rate difference.")
                    ),
                    "innocent_alternatives": ["Volume commitment, custom SLA, or priority delivery terms in RPT agreement."],
                    "citations": [make_citation(rrow, f"RPT rate deviation {quantize_money(dev_pct)}%")]
                    + [make_citation(row, f"third-party rate {fmt_report_amount(benchmark_rate, currency)}") for row, benchmark_rate in bench_list],
                })

    # 2. MSMED Sec 16 Compound Interest Provisioning (3x RBI Bank Rate)
    if msme_payables and as_dt:
        annual_rate = (rbi_bank_rate_pct * Decimal("3")) / Decimal("100")
        for mrow in msme_payables:
            cat = str(mrow.get("msme_category") or mrow.get("enterprise_type") or "").strip().lower()
            if cat not in {"micro", "small"}:
                continue
            inv_raw = mrow.get("invoice_date") or mrow.get("date")
            if not inv_raw:
                continue
            inv_dt = parse_date(inv_raw, fmt=date_format, field_name="invoice_date")
            overdue_days = (as_dt - inv_dt).days - 45
            if overdue_days <= 0:
                continue
            principal = parse_optional_decimal(first_supplied(mrow, "outstanding_amount", "amount"), "outstanding_amount")
            if principal <= 0:
                continue
            provided = parse_optional_decimal(mrow.get("interest_provided"), "interest_provided", Decimal("0"))
            full_months = overdue_days // 30
            rem_days = overdue_days % 30
            monthly_r = annual_rate / Decimal("12")
            compound_factor = (Decimal("1") + monthly_r) ** full_months
            rem_factor = Decimal("1") + (annual_rate * Decimal(rem_days) / Decimal("365"))
            est_interest = principal * ((compound_factor * rem_factor) - Decimal("1"))
            if est_interest > provided + tolerance:
                unprov = est_interest - provided
                findings.append({
                    "kind": "msmed_sec16_interest_exposure",
                    "status": "unexplained_anomaly",
                    "severity": "high",
                    "vendor_name": str(mrow.get("vendor_name") or ""),
                    "currency": resolve_currency(mrow, currency),
                    "excess_amount": fmt_report_amount(unprov, currency),
                    "calculation": (
                        f"MSME ({cat}) outstanding amount {fmt_report_amount(principal, currency)} is {overdue_days} days past the invoice-date-plus-45-days screening date. "
                        f"The interest estimate at {quantize_money(annual_rate * Decimal('100'))}% per year is {fmt_report_amount(est_interest, currency)} using 30-day compounding periods, "
                        f"against {fmt_report_amount(provided, currency)} provided. The screening difference is {fmt_report_amount(unprov, currency)}. Confirm acceptance, agreed terms, rates and payment history."
                    ),
                    "innocent_alternatives": ["Written dispute raised before appointed day or credit-note pending."],
                    "citations": [make_citation(mrow, f"MSME Sec 16 interest {fmt_report_amount(unprov, currency)}")],
                })

    # 3. CC / OD Drawing Power (DP) Covenant Check
    for drow in (dp_inputs or []):
        stock = parse_optional_decimal(first_supplied(drow, "stock_value", "inventory"), "stock_value", Decimal("0"))
        elig_ar = parse_optional_decimal(first_supplied(drow, "eligible_ar", "receivables_under_90d"), "eligible_ar", Decimal("0"))
        creditors = parse_optional_decimal(first_supplied(drow, "creditors", "payables"), "creditors", Decimal("0"))
        utilized = parse_optional_decimal(first_supplied(drow, "cc_utilized", "od_utilized", "bank_borrowing"), "cc_utilized", Decimal("0"))
        keep_ratio = Decimal("1") - (dp_margin_pct / Decimal("100"))
        paid_stock = max(Decimal("0"), stock - creditors)
        dp = (paid_stock * keep_ratio) + (elig_ar * keep_ratio)
        if utilized > dp + tolerance:
            excess_draw = utilized - dp
            findings.append({
                "kind": "drawing_power_shortfall",
                "status": "verified_discrepancy",
                "severity": "high",
                "currency": resolve_currency(drow, currency),
                "excess_amount": fmt_report_amount(excess_draw, currency),
                "calculation": (
                    f"CC/OD utilized ({fmt_report_amount(utilized, currency)}) exceeds computed Drawing Power ({fmt_report_amount(dp, currency)} "
                    f"at {dp_margin_pct}% margin); shortfall = {fmt_report_amount(excess_draw, currency)}."
                ),
                "innocent_alternatives": ["Temporary ad-hoc limit or export packing credit sub-limit sanctioned by bank."],
                "citations": [make_citation(drow, f"DP shortfall {fmt_report_amount(excess_draw, currency)}")],
            })

    return make_check_result(
        check_name="statutory_audit",
        parameters={"rpt_rate_dev_pct": str(rpt_rate_dev_pct), "sec_269_limit": str(sec_269_limit), "rbi_bank_rate_pct": str(rbi_bank_rate_pct), "dp_margin_pct": str(dp_margin_pct)},
        input_summary={"transactions_rows": len(transactions or []), "transactions_after_as_of": after_cutoff,
                       "msme_payables_rows": len(msme_payables or []), "dp_inputs_rows": len(dp_inputs or []),
                       "relationship_rows": len(relationships) if relationships is not None else None,
                       "rpt_approval_rows": len(rpt_approvals) if rpt_approvals is not None else None},
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
