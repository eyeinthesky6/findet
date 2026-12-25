"""CARO 2020 & India Statutory Governance: RPT Arm's-Length, Sec 269SS/269T, MSMED Sec 16 Interest & Drawing Power."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from checks.india_tds import load_india_rules, rule_on, section_name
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


@dataclass(frozen=True)
class MsmePaymentLimit:
    """Last day to pay a micro or small supplier. The two dates differ only when the written terms are not known."""

    start: date
    counted_from: str
    earliest: date
    latest: date
    terms: str

    @property
    def known(self) -> bool:
        return self.earliest == self.latest


def msme_payment_limit(row: dict[str, Any], invoice_date: date, rule: dict[str, Any], date_format: str = "%Y-%m-%d") -> MsmePaymentLimit:
    raw = first_supplied(row, "acceptance_date", "date_of_acceptance", "goods_acceptance_date")
    accepted = parse_date(raw, "acceptance_date", fmt=date_format) if raw is not None else None
    start = accepted or invoice_date
    without = int(rule["credit_period_days_without_written_agreement"])
    longest = int(rule["max_credit_period_days_with_written_agreement"])
    agreement = str(first_supplied(row, "written_agreement", "has_written_agreement") or "").strip().lower()
    stated = str(first_supplied(row, "written_terms_days", "agreed_terms_days") or "").strip().lower()
    if agreement in {"no", "n", "false", "0", "none"} or stated in {"no", "none", "no agreement"}:
        first = last = without
        terms = f"no written agreement, so {without} days"
    elif stated and (days := parse_optional_decimal(stated, "written_terms_days")) > 0:
        first = last = min(int(days), longest)
        terms = f"written terms of {int(days)} days" + (f", held to the legal limit of {longest}" if days > longest else "")
    else:
        first, last = without, longest
        terms = "written terms not known"
    return MsmePaymentLimit(start, "acceptance date" if accepted else "invoice date",
                            start + timedelta(days=first), start + timedelta(days=last), terms)


def msme_registered_late(row: dict[str, Any], invoice_date: date, date_format: str = "%Y-%m-%d") -> date | None:
    """The supplier's registration date when it is after the invoice. Such an invoice is outside the late-payment rule."""
    raw = first_supplied(row, "udyam_date", "udyam_registration_date", "msme_registration_date")
    registered = parse_date(raw, "udyam_date", fmt=date_format) if raw is not None else None
    return registered if registered and registered > invoice_date else None


def _bank_rate_days(start: date, days: int, fixed: Decimal | None, rows: Any) -> list[Decimal] | None:
    """The yearly bank rate on each late day, or None when a day is before the first recorded rate."""
    if fixed is not None:
        return [fixed] * days
    found = [rule_on(rows, start + timedelta(days=offset)) for offset in range(1, days + 1)]
    return [Decimal(row["rate_pct"]) for row in found if row] if all(found) else None


def _late_interest(principal: Decimal, daily_rates: list[Decimal], multiple: Decimal) -> Decimal:
    """Compound every 30 late days at the average rate of those days, then add simple interest for the days left."""
    factor = Decimal("1")
    whole = len(daily_rates) // 30 * 30
    for first in range(0, whole, 30):
        average = sum(daily_rates[first:first + 30], Decimal("0")) / 30
        factor *= 1 + average * multiple / 100 / 12
    rest = sum(daily_rates[whole:], Decimal("0"))
    return principal * (factor * (1 + rest * multiple / 100 / 365) - 1)


def _rate_words(start: date, daily_rates: list[Decimal], multiple: Decimal, fixed: bool) -> str:
    parts = []
    for offset, rate in enumerate(daily_rates):
        if not offset or rate != daily_rates[offset - 1]:
            parts.append(f"{rate}%" + ("" if fixed else f" from {(start + timedelta(days=offset + 1)).isoformat()}"))
    return f"{multiple} times the bank rate ({', '.join(parts)})"


def _check_msme_interest(
    payables: list[dict[str, Any]], as_of: date | None, fixed_rate: Decimal | None, tolerance: Decimal, currency: str, date_format: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    skipped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rules = (load_india_rules().get("income_tax_provisions") or {})
    rule, interest_rule = rules.get("sec_43b_h_msme"), rules.get("msmed_interest")
    if as_of is None or not rule or not interest_rule:
        detail = "Supply the date to measure late payment from." if as_of is None else "The late-payment rules could not be read."
        return [], [], [{"kind": "msme_interest_not_checked", "count": len(payables), "detail": f"Interest on late payments to small suppliers was not checked. {detail}"}]
    multiple = Decimal(interest_rule["bank_rate_multiple"])
    for row in payables:
        category = str(row.get("msme_category") or row.get("enterprise_type") or "").strip().lower()
        if category not in rule["applicable_enterprises"]:
            if not category:
                skipped["category"].append(row)
            continue
        raw_date = row.get("invoice_date") or row.get("date")
        if not raw_date:
            skipped["date"].append(row)
            continue
        invoice_date = parse_date(raw_date, fmt=date_format, field_name="invoice_date")
        principal = parse_optional_decimal(first_supplied(row, "outstanding_amount", "amount"), "outstanding_amount")
        if principal <= 0:
            continue
        if rule["udyam_required"] and (registered := msme_registered_late(row, invoice_date, date_format)):
            lookalikes.append({"kind": "msme_registered_after_invoice", "citations": [make_citation(row, f"registered {registered.isoformat()}")],
                               "reason": f"The supplier registered on {registered.isoformat()}, after the invoice of {invoice_date.isoformat()}. The late-payment rule needs registration first."})
            continue
        limit = msme_payment_limit(row, invoice_date, rule, date_format)
        late_days = (as_of - limit.latest).days
        if not limit.known and as_of > limit.earliest:
            skipped["terms"].append(row)
        if late_days <= 0:
            continue
        daily = _bank_rate_days(limit.latest, late_days, fixed_rate, rules.get("rbi_bank_rates"))
        if daily is None:
            skipped["rate"].append(row)
            continue
        provided = parse_optional_decimal(row.get("interest_provided"), "interest_provided", Decimal("0"))
        estimate = _late_interest(principal, daily, multiple)
        if estimate <= provided + tolerance:
            continue
        gap = estimate - provided
        other = ""
        if not limit.known:
            earlier = _bank_rate_days(limit.earliest, (as_of - limit.earliest).days, fixed_rate, rules.get("rbi_bank_rates"))
            more = f", and the estimate becomes {fmt_report_amount(_late_interest(principal, earlier, multiple), currency)}" if earlier else ""
            other = f" With no written agreement the last day was {limit.earliest.isoformat()} instead{more}. Is there a written agreement?"
        findings.append({
            "kind": "msmed_sec16_interest_exposure",
            "status": "unexplained_anomaly",
            "severity": "high",
            "vendor_name": str(row.get("vendor_name") or ""),
            "currency": resolve_currency(row, currency),
            "excess_amount": fmt_report_amount(gap, currency),
            "payment_limit_date": limit.latest.isoformat(),
            "payment_limit_date_without_agreement": None if limit.known else limit.earliest.isoformat(),
            "calculation": (
                f"MSME ({category}) outstanding amount {fmt_report_amount(principal, currency)} is {late_days} days past {limit.latest.isoformat()}, "
                f"the last day to pay ({limit.counted_from} {limit.start.isoformat()}, {limit.terms}). "
                f"The interest estimate at {_rate_words(limit.latest, daily, multiple, fixed_rate is not None)} is {fmt_report_amount(estimate, currency)} using 30-day compounding periods, "
                f"against {fmt_report_amount(provided, currency)} provided. The screening difference is {fmt_report_amount(gap, currency)}.{other}"
            ),
            "innocent_alternatives": ["Written dispute raised before appointed day or credit-note pending."],
            "recommended_corroboration": ["Confirm the acceptance date, the agreed terms and the payment history."],
            "citations": [make_citation(row, f"MSME Sec 16 interest {fmt_report_amount(gap, currency)}")],
        })
    asks = {
        "category": "no size category, so late interest was not checked for them. Say whether each supplier is micro, small or neither.",
        "date": "no invoice date, so late interest was not checked for them. Supply the date.",
        "terms": f"past {rule['credit_period_days_without_written_agreement']} days with no record of written terms. They may already be late. Say whether a written agreement exists and its days.",
        "rate": "late from before the first bank rate in the rules file. Supply the bank rate for that time.",
    }
    for reason, rows in skipped.items():
        coverage.append({"kind": f"msme_{reason}_needed", "count": len(rows), "detail": f"{len(rows)} supplier invoice(s) are {asks[reason]}" if reason in {"terms", "rate"}
                         else f"{len(rows)} supplier invoice(s) have {asks[reason]}", "citations": [make_citation(row) for row in rows[:6]]})
    return findings, lookalikes, coverage


def _margin(row: dict[str, Any], field: str, supplied: Decimal | None, common: Decimal) -> Decimal:
    raw = first_supplied(row, field)
    margin = parse_optional_decimal(raw, field) if raw is not None else common if supplied is None else supplied
    if not 0 <= margin <= 100:
        raise FinDataError(f"{field} must be between 0 and 100. Take it from the bank's sanction letter.")
    return margin


def check_statutory_caro_audit(
    *,
    transactions: list[dict[str, Any]] | None = None,
    relationships: list[dict[str, Any]] | None = None,
    rpt_approvals: list[dict[str, Any]] | None = None,
    msme_payables: list[dict[str, Any]] | None = None,
    dp_inputs: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    rpt_rate_dev_pct: Decimal = Decimal("15"),
    sec_269_limit: Decimal | None = None,
    rbi_bank_rate_pct: Decimal | None = None,
    dp_margin_pct: Decimal = Decimal("25"),
    dp_stock_margin_pct: Decimal | None = None,
    dp_debtor_margin_pct: Decimal | None = None,
    tolerance: Decimal = Decimal("1.00"),
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Run CARO 2020 / Income-tax Sec 269SS-269T / MSMED Sec 16 / Bank Drawing Power checks.

    With no bank rate given, each day uses the dated rate in the India rules file. Stock and debtor margins
    come from the bank's sanction letter: a column in the file first, then the argument, then dp_margin_pct.
    """
    if not any((transactions, msme_payables, dp_inputs)):
        raise FinDataError("Supply at least one input (--transactions, --msme-payables, or --dp-inputs) for statutory-audit.")
    if not 0 <= dp_margin_pct <= 100 or (rbi_bank_rate_pct is not None and rbi_bank_rate_pct < 0):
        raise FinDataError("Drawing-power margin must be between 0 and 100, and the bank rate must be nonnegative.")
    if (relationships is not None and transactions is None) or (rpt_approvals is not None and relationships is None):
        raise FinDataError("Related-party funding review requires transactions and a relationship register.")

    rules = load_india_rules()
    if sec_269_limit is None:
        sec_269_limit = Decimal(rules["income_tax_provisions"]["sec_269ss_269t"]["cash_loan_or_deposit_limit_inr"])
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
                raw_date = first_supplied(row, "date", "transaction_date", "txn_date", "posting_date")
                on_date = parse_optional_date(raw_date, field_name="date", fmt=date_format)
                applied = section_name("269T" if ttype.endswith("repaid") else "269SS", on_date, rules)
                findings.append({
                    "kind": "sec_269ss_269t_cash_loan_violation",
                    "section_on_date": applied,
                    "status": "verified_discrepancy",
                    "severity": "high",
                    "currency": resolve_currency(row, currency),
                    "excess_amount": fmt_report_amount(amt, currency),
                    "calculation": f"Cash {ttype} of {fmt_report_amount(amt, currency)} meets/exceeds Sec 269SS/269T limit {fmt_report_amount(sec_269_limit, currency)}. The rule on that date is {applied}.",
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
    if msme_payables:
        for target, items in zip((findings, lookalikes, coverage), _check_msme_interest(
            msme_payables, as_dt, rbi_bank_rate_pct, tolerance, currency, date_format)):
            target.extend(items)

    # 3. CC / OD Drawing Power (DP) Covenant Check
    for drow in (dp_inputs or []):
        stock = parse_optional_decimal(first_supplied(drow, "stock_value", "inventory"), "stock_value", Decimal("0"))
        elig_ar = parse_optional_decimal(first_supplied(drow, "eligible_ar", "receivables_under_90d"), "eligible_ar", Decimal("0"))
        creditors = parse_optional_decimal(first_supplied(drow, "creditors", "payables"), "creditors", Decimal("0"))
        utilized = parse_optional_decimal(first_supplied(drow, "cc_utilized", "od_utilized", "bank_borrowing"), "cc_utilized", Decimal("0"))
        stock_margin = _margin(drow, "stock_margin_pct", dp_stock_margin_pct, dp_margin_pct)
        debtor_margin = _margin(drow, "debtor_margin_pct", dp_debtor_margin_pct, dp_margin_pct)
        paid_stock = max(Decimal("0"), stock - creditors)
        dp = paid_stock * (1 - stock_margin / 100) + elig_ar * (1 - debtor_margin / 100)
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
                    f"at {f'{stock_margin}% margin' if stock_margin == debtor_margin else f'{stock_margin}% margin on paid stock and {debtor_margin}% on debtors'}); shortfall = {fmt_report_amount(excess_draw, currency)}."
                ),
                "innocent_alternatives": ["Temporary ad-hoc limit or export packing credit sub-limit sanctioned by bank.",
                                          "The sanction letter may set other margins for stock or debtors."],
                "citations": [make_citation(drow, f"DP shortfall {fmt_report_amount(excess_draw, currency)}")],
            })

    return make_check_result(
        check_name="statutory_audit",
        parameters={"rpt_rate_dev_pct": str(rpt_rate_dev_pct), "sec_269_limit": str(sec_269_limit), "dp_margin_pct": str(dp_margin_pct),
                    "rbi_bank_rate_pct": str(rbi_bank_rate_pct) if rbi_bank_rate_pct is not None else "dated rates in the India rules file",
                    "dp_stock_margin_pct": str(dp_stock_margin_pct) if dp_stock_margin_pct is not None else None,
                    "dp_debtor_margin_pct": str(dp_debtor_margin_pct) if dp_debtor_margin_pct is not None else None},
        input_summary={"transactions_rows": len(transactions or []), "transactions_after_as_of": after_cutoff,
                       "msme_payables_rows": len(msme_payables or []), "dp_inputs_rows": len(dp_inputs or []),
                       "relationship_rows": len(relationships) if relationships is not None else None,
                       "rpt_approval_rows": len(rpt_approvals) if rpt_approvals is not None else None},
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
