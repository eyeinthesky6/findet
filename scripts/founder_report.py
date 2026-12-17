"""Render the case's incident overview and an anonymized map of related issues."""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal
from html import escape
from pathlib import PurePath
from typing import Any

from checks.asset_continuity import ACTIONS, CRITICAL_PAYABLE
from checks.expense_claims import EXPENSE_TITLES
from checks.operational_review import RULES
from checks.spend_channels import CHANNEL_TITLES
from finmath import fmt_report_amount, parse_decimal
from incidents import CONTINUITY_IMPACTS, LINK_LABELS, PROMOTED_KINDS, active_finding, incident_key

OVERVIEW_START = "<!-- findet:founder-overview -->"
OVERVIEW_END = "<!-- findet:end-founder-overview -->"
AUDIT_COVERAGE_START = "<!-- findet:audit-coverage -->"
AUDIT_COVERAGE_END = "<!-- findet:end-audit-coverage -->"
AUDIT_COVERAGE_HEADER = ["Audit area", "Latest recorded results", "Evidence to check"]
COMMON_CAUSE_HEADER = ["Hypothesis", "Possible explanation", "Scope tested", "Result", "What supports it or what to check", "Source rows"]
COMMON_CAUSE_OUTCOMES = {
    "explains": "Explains the difference",
    "ruled_out": "Ruled out in this scope",
    "needs_evidence": "Needs evidence",
}
DEFAULT_QUEUE_LIMIT = 5
AUDIT_AREAS = (
    ("Money out and duplicate payments", ("match", "duplicates", "discrepancies", "invoice-forensics"),
     "Bank debits, payables, invoices, credits and refunds."),
    ("Payee and bank-account changes", ("vendors", "payout_reassessment", "check-delta"),
     "Bank beneficiary, vendor master history and independent approval."),
    ("Payments made early", ("contract-payment-timing",),
     "Agreed due dates, bank debits, and any discounts or advance-payment approvals."),
    ("Purchasing, delivery and operating controls", ("completeness", "procurement", "operational-review", "asset-continuity"),
     "Purchase terms, approvals, delivery or usage evidence and operating procedures."),
    ("Sales, collections and refunds", ("register", "ar-close"),
     "Orders, returns, settlement detail and bank credits."),
    ("Bank statement activity", ("bank-activity",), "Posted bank movements for the supplied account and dates."),
    ("Consolidated cash and spending", ("bank-register",), "Posted statements, same-owner account details and balance boundaries."),
    ("Bills, bank charges and renewals", ("bank-review",), "Paid statements, itemized bills, effective rates, usage and follow-up evidence."),
    ("Bank-to-cash-book close", ("bank-close",), "The statement, cash book, published balances and supported timing items."),
    ("Bank returns, recurring debits and internal transfers", ("bank-patterns",),
     "Posted statement rows, bank or supplier notices, statement coverage and confirmed account ownership."),
    ("Payroll and contract labour", ("payroll",),
     "Eligible staff, work or attendance, approved earnings and bank payouts."),
    ("Tax and statutory controls", ("gst-itc", "tax-crossfile", "statutory-audit"),
     "Books, filings, applicable rules and the underlying transaction evidence."),
    ("Cash, treasury and expense claims", ("spend-summary", "cfo-cashflow", "treasury-audit", "fpa-audit"),
     "Bank balances, open items, budgets, expense approvals and original support."),
)
AUDIT_SCOPE_COUNTS = {
    "money-map": (("flows_mapped", "money flows mapped"), ("links_reviewed", "relationships checked")),
    "bank-activity": (("rows_counted", "rows counted"), ("rows_excluded", "rows excluded"),
                      ("repeated_copies", "repeated copies removed")),
    "cross-border-transfers": (("posted_rows", "posted movements"), ("settlement_records", "transfer records reviewed"),
                               ("confirmed_pairs", "confirmed pairs")),
    "bank-patterns": (("return_cases_reviewed", "expected returns reviewed"), ("overdue_returns", "overdue returns"),
                      ("returned_cases", "confirmed returned"), ("recurring_comparisons", "monthly charge comparisons"),
                      ("recurring_increases", "charge increases"), ("transfer_refs_checked", "transfer references reviewed"),
                      ("own_transfers_confirmed", "confirmed own-account transfers")),
    "treasury-audit": (("unique_claims_screened", "unique claims screened"),
                       ("original_receipts_reviewed", "receipts reviewed"), ("card_rows", "card rows"),
                       ("petty_cash_rows", "cash float snapshots"), ("bank_fee_rows", "bank fee rows")),
    "spend-summary": (("expense_heads_with_rows", "expense heads with rows"),
                      ("expense_heads_without_rows", "heads with no supplied rows"),
                      ("unmapped_expense_rows", "rows needing an expense-head mapping")),
    "match": (("invoices_total", "invoice rows"), ("payments_total", "payment rows"),
              ("matched_exact", "invoice amounts matched")),
    "duplicates": (("total_records", "records screened"),),
    "vendors": (("vendors_total", "vendor rows"), ("payments_total", "payment rows")),
    "operational-review": (("reviews", "items reviewed"), ("proof_rows", "supporting rows")),
    "asset-continuity": (("registered_assets", "registered assets"), ("in_scope_payables", "payables in scope")),
}
CASH_PROJECTIONS = {"cash_buffer_breach", "projected_cash_crunch", "cashflow_stress_vulnerability", "short_cash_runway"}
STATUS_LABELS = {
    "verified_discrepancy": "Verified discrepancy",
    "corroborated_suspicion": "Corroborated concern",
    "unexplained_anomaly": "Unexplained anomaly",
    "insufficient_evidence": "Needs evidence",
}
INFERRED_LABELS = {
    "entity_convergence": "Possible shared counterparty",
    "actor_control_bypass_patterns": "Possible recurring approval or control role",
}


def _workflow(finding: dict[str, Any]) -> tuple[str, str]:
    if finding.get("incident"):
        return finding["incident"]["function"], finding["incident"]["flow"]
    kind = str(finding.get("check_kind") or "")
    family = str(finding.get("check_family") or "")
    if kind in CASH_PROJECTIONS:
        return "Treasury", "Liquidity"
    if kind in EXPENSE_TITLES:
        return "Employee expenses", "Payables"
    if kind in CHANNEL_TITLES:
        return "Treasury", "Payables"
    if family == "payroll" or any(word in kind for word in ("payroll", "employee", "fnf")):
        return "Payroll", "Payroll payouts"
    if family in {"register", "ar-close"} or kind.startswith(("register_", "customer_receipt_", "ar_")):
        return "Sales", "Receivables"
    if family == "procurement" or kind.startswith("procurement_"):
        return "Procurement", "Controls"
    if "inventory" in kind or "delivery_proof" in kind:
        return "Operations", "Controls"
    if family in {"vendors", "duplicates", "match", "invoice-forensics", "discrepancies"} or any(
        word in kind for word in ("vendor", "beneficiary", "overbilling", "overpayment", "payment_before_agreed")
    ):
        return "Procurement", "Payables"
    if family in {"controller", "gst-itc", "tax-crossfile", "statutory-audit", "treasury-audit", "cfo-cashflow"}:
        return "Finance", "Controls"
    if finding.get("playbook") == "revenue-receivables":
        return "Sales", "Receivables"
    if finding.get("playbook") == "vendor-payments":
        return "Procurement", "Payables"
    return "Unassigned", "Controls"


def _priority(finding: dict[str, Any], focus_finding: str) -> tuple[str, bool, bool, int, str]:
    decision = finding.get("decision", {})
    return (
        decision.get("due_date") or "9999-12-31", finding["id"] != focus_finding,
        not bool(decision.get("continuity_impact")), finding.get("rank", 999), finding["id"],
    )


def _inline_text(value: str) -> str:
    return re.sub(r"([\\`*_\[\]~|])", r"\\\1", escape(" ".join(value.split()), quote=False))


def latest_bank_close_runs(journal: list[dict[str, Any]]) -> list[dict[str, Any]]:
    current: dict[tuple[str, ...], dict[str, Any]] = {}
    for entry in journal:
        if entry.get("action") != "verify_bank-close":
            continue
        outputs = entry.get("outputs") or {}
        close = outputs.get("bank_close_review")
        if isinstance(close, dict):
            scope = tuple(close[field] for field in ("entity_id", "bank_account_id", "currency", "period_from", "period_through"))
            current[scope] = outputs
    return [current[scope] for scope in sorted(current)]


def _bank_close_result(run: dict[str, Any]) -> str:
    close = run["bank_close_review"]
    currency = close["currency"]
    status = {
        "reconciled": "The bank and cash book reconcile.",
        "reconciled_with_timing": "The difference is explained by documented timing items.",
        "open": "Resolve the outstanding checks before closing this period.",
    }[close["state"]]
    action = close["next_action"]
    result = f"{close['entity_id']} / {close['bank_account_id']}. {close['period_from']} to {close['period_through']}. {status} "
    if close.get("previous_close_verified"):
        count = close["cleared_brought_forward"]
        noun = "item" if count == 1 else "items"
        result += f"Opening balances agree with the prior close. {count} carried {noun} cleared. "
    for label, field in (("Bank closing", "bank_closing_amount"), ("Cash-book closing", "book_closing_amount"),
                         ("Documented timing adjustment", "supported_timing_amount"),
                         ("Remaining difference", "closing_unexplained_amount")):
        if close[field] is not None:
            result += f"{label} {currency} {close[field]}. "
    if gap := close.get("closing_unexplained_amount"):
        if gap.startswith("-"):
            result += f"After documented timing adjustments, the bank shows {currency} {gap[1:]} more than the cash book. "
        elif parse_decimal(gap, "bank close gap") > 0:
            result += f"After documented timing adjustments, the cash book shows {currency} {gap} more than the bank. "
    voucher = close.get("voucher_review", {})
    if voucher.get("state", "not_supplied") == "not_supplied":
        result += "Voucher support was outside the scope of this check. "
    else:
        result += f"Vouchers matched {voucher['supported_postings']} of {voucher['cash_book_postings']} cash-book postings. "
        if voucher["state"] == "open":
            result += "Voucher checks are still open. "
    result += (
        f"{close['matched_postings']} matched postings, {close['outstanding_timing_items']} timing items, "
        f"{close['unresolved_checks']} unresolved checks. {action['owner']} should act next. {action['detail']}"
    )
    if source := next(iter(action["citations"]), None):
        result += f" Source {source['file']}:{source['row']}."
    if sources := close["balance_sources"]:
        result += " Balance sources " + ", ".join(f"{source['file']}:{source['row']}" for source in sources) + "."
    return result + f" ({PurePath(run['out_file']).name})"


def audit_coverage_rows(journal: list[dict[str, Any]]) -> list[list[str]]:
    """Show what the case actually ran alongside unresolved core questions."""
    runs: dict[str, dict[str, Any]] = {}
    scoped: dict[str, dict[tuple[str, ...], dict[str, Any]]] = {}
    for entry in journal:
        action = str(entry.get("action", ""))
        outputs = entry.get("outputs")
        if not action.startswith("verify_") or not isinstance(outputs, dict):
            continue
        check = action.removeprefix("verify_")
        parameters = entry.get("parameters") or {}
        scope = parameters.get("review_scope")
        if isinstance(scope, dict) and outputs.get("scope_state") in {"checked", "blocked"}:
            key = tuple(str(scope.get(field) or "") for field in ("entity_id", "jurisdiction", "currency", "period", "registration_id"))
            scoped.setdefault(check, {})[key] = outputs
            continue
        if check == "payout_reassessment" or all(
            type(outputs.get(field)) is int and outputs[field] >= 0
            for field in ("findings_count", "coverage_limitations_count")
        ):
            runs[check] = outputs
        if check == "match":
            timing = outputs.get("contract_payment_timing")
            if isinstance(timing, dict) and all(
                type(timing.get(field)) is int and timing[field] >= 0
                for field in ("exact_pairs_checked", "early_payments", "invoice_rows_unchecked")
            ):
                runs["contract-payment-timing"] = {**timing, "out_file": outputs.get("out_file")}
            else:
                runs.pop("contract-payment-timing", None)

    rows = [AUDIT_COVERAGE_HEADER]
    extra = sorted((runs.keys() | scoped.keys()) - {check for _, checks, _ in AUDIT_AREAS for check in checks})
    audit_areas = (*AUDIT_AREAS, ("Other checks run", tuple(extra), "See the saved check results.")) if extra else AUDIT_AREAS
    for area, checks, evidence in audit_areas:
        results: list[str] = []
        for check in checks:
            for key, scoped_run in sorted(scoped.get(check, {}).items()):
                label = " / ".join(filter(None, key))
                included = sum(record["included"] for record in scoped_run.get("scope_inputs", []))
                unresolved = sum(record["scope_unverified"] for record in scoped_run.get("scope_inputs", []))
                results.append(
                    f"{check.replace('-', ' ').capitalize()} · {label} · {scoped_run['scope_state']}. "
                    f"{included} rows selected, {unresolved} rows need scope confirmation, "
                    f"{scoped_run['findings_count']} flags and {scoped_run['coverage_limitations_count']} coverage limits."
                )
            if check == "bank-close":
                results.extend(_bank_close_result(run) for run in latest_bank_close_runs(journal))
                continue
            if check not in runs:
                continue
            run = runs[check]
            if check == "payout_reassessment":
                result = "Specific payout reviewed. See its reassessment below."
            elif check == "contract-payment-timing":
                result = (
                    f"{run['exact_pairs_checked']} exact invoice and payment pairs compared with agreed due dates. "
                    f"{run['early_payments']} paid early. {run['invoice_rows_unchecked']} invoice rows had no timing result."
                )
            else:
                count_text = f"{run['findings_count']} flags, " if check not in {"bank-activity", "bank-close"} else ""
                result = f"{check.replace('-', ' ').capitalize()} · {count_text}{run['coverage_limitations_count']} coverage limits"
                scope = run.get("scope_counts")
                if isinstance(scope, dict):
                    counts = [
                        f"{scope[field]:,} {label}" for field, label in AUDIT_SCOPE_COUNTS.get(check, ())
                        if type(scope.get(field)) is int and scope[field] >= 0
                    ]
                    if counts:
                        result += ". " + ", ".join(counts) + "."
                if check == "cross-border-transfers":
                    for pair in run.get("cross_border_pairs", []):
                        result += (
                            f" {pair['transfer_ref']} tied {pair['from_entity_id']} {pair['from_currency']} "
                            f"{pair['from_principal']} to {pair['to_entity_id']} {pair['to_currency']} {pair['to_principal']}. "
                            f"Settled {pair['settlement_date']}. Fees {pair['from_currency']} {pair['from_fee']} and "
                            f"{pair['to_currency']} {pair['to_fee']}."
                        )
                        if pair["from_currency"] != pair["to_currency"]:
                            result += f" FX {pair['fx_rate']} {pair['to_currency']} per {pair['from_currency']}."
                        if sources := pair["citations"][:3]:
                            result += " Settlement and posted sources " + ", ".join(f"{source['file']}:{source['row']}" for source in sources) + "."
                    for gap in run.get("cross_border_limit_examples", []):
                        result += f" {gap['detail']}"
                        if source := next(iter(gap["citations"]), None):
                            result += f" Source {source['file']}:{source['row']}."
                if check == "bank-activity" and "statement_activity" in run:
                    for item in run["statement_activity"]:
                        currency = item["currency"]
                        result += (
                            f" {item['first_posting']} to {item['last_posting']}. "
                            f"Money in {currency} {item['inflow']}, money out {currency} {item['outflow']}. "
                            f"Net movement {currency} {item['net_cash_movement']}. "
                            f"Source rows {item['first_source']['file']}:{item['first_source']['row']} to "
                            f"{item['last_source']['file']}:{item['last_source']['row']}."
                        )
                    for balance in run.get("statement_balances", []):
                        currency = balance["currency"]
                        if balance["period_status"] == "matched":
                            result += f" The supplied closing balance ties at {currency} {balance['closing_amount']}."
                        elif balance["period_status"] == "difference":
                            result += (
                                f" Expected closing balance {currency} {balance['expected_closing_amount']}. "
                                f" Supplied closing balance {currency} {balance['closing_amount']}."
                            )
                        if references := balance.get("boundary_sources"):
                            result += " Balance sources " + ", ".join(f"{ref['file']}:{ref['row']}" for ref in references) + "."
                        for total in balance.get("printed_total_comparisons", []):
                            if total["status"] == "matched":
                                result += f" Printed {total['side']} agree at {currency} {total['printed_amount']}."
                            else:
                                result += (
                                    f" Rows give {currency} {total['calculated_amount']} in {total['side']}. "
                                    f"The printed total is {currency} {total['printed_amount']}."
                                )
                        if total_source := balance.get("printed_totals_source"):
                            result += f" Printed totals source {total_source['file']}:{total_source['row']}."
                        if first := balance.get("first_difference"):
                            source = first["source"]
                            result += (
                                f" First running balance difference at {source['file']}:{source['row']}. "
                                f"Expected {currency} {first['expected_amount']}, printed {currency} {first['printed_amount']}."
                            )
                        elif balance.get("running_rows_checked"):
                            result += f" {balance['running_rows_checked']} posted balance comparisons agree."
                            if balance["running_status"] == "partial":
                                result += " The running balance sequence was partially checked."
                        if low := balance.get("lowest_balance_source"):
                            result += (
                                f" Lowest printed running balance {currency} {balance['lowest_printed_balance']}"
                                f" on {balance['lowest_balance_posting']} at {low['file']}:{low['row']}."
                            )
                    result += f" Next evidence. {run['next_evidence']}"
                if check == "bank-patterns" and "bank_pattern_review" in run:
                    bank = run["bank_pattern_review"]
                    result += f" As of {bank['as_of']}."
                    for currency, amount in bank["internal_transfer_amount_by_currency"].items():
                        result += f" Confirmed own-account transfers {currency} {amount}, counted once."
                    if bank["priority"]:
                        result += " " + " ".join(bank["priority"])
                if check == "bank-register" and "cash_register_review" in run:
                    register = run["cash_register_review"]
                    result += (f". {register['posted_movements']} unique posted movements. "
                               f"{register['paired_transfers']} own-account transfers and {register['paired_card_payments']} card payments linked. "
                               f"{register['unresolved_movements']} movements still need classification.")
                    for currency, amounts in register["by_currency"].items():
                        result += (f" Observed external inflows {currency} {amounts['observed_inflows']}, "
                                   f"outflows {currency} {amounts['observed_outflows']}.")
                if check == "bank-review" and "bank_review_summary" in run:
                    review = run["bank_review_summary"]
                    result += (f". {review['bills_compared']} paid bills compared, {review['monthly_charges']} recurring charges inventoried, "
                               f"{review['actionable_items']} actions.")
                    if review.get("invoice_summaries_checked"):
                        result += f" {review['invoice_summaries_checked']} invoice summaries checked, {review['invoice_differences']} needing explanation."
                    gaps = review["register_coverage_checks"]
                    if gaps is None:
                        result += " Statement settlement still needs a matching bank or card posting."
                    else:
                        result += f" {gaps} cash-register coverage gaps."
                    for item in review["priority"]:
                        result += " " + item["detail"]
                        if source := next(iter(item["citations"]), None):
                            result += f" Source {source['file']}:{source['row']}."
            output = run.get("out_file")
            if isinstance(output, str) and output:
                result += f" ({PurePath(output).name})"
            results.append(result)
        rows.append([area, "\n".join(results) or "No built-in check recorded for this area.", evidence])
    return rows


def render_audit_coverage(journal: list[dict[str, Any]]) -> str:
    lines = [
        AUDIT_COVERAGE_START, "## Audit coverage", "",
        "The latest recorded run of each built-in check is shown here. Counts refer to individual runs and can overlap. "
        "The review queue groups related findings. A run with no flags only describes the records and tests it covered. "
        "Follow-up tests are recorded in the hypothesis register.",
        "",
        "| " + " | ".join(AUDIT_COVERAGE_HEADER) + " |",
        "| --- | --- | --- |",
    ]
    for area, result, evidence in audit_coverage_rows(journal)[1:]:
        display = "<br>".join(_inline_text(item) for item in result.splitlines())
        lines.append(f"| {area} | {display} | {evidence} |")
    lines.extend(["", AUDIT_COVERAGE_END])
    return "\n".join(lines)


def common_cause_rows(hypotheses: list[dict[str, Any]]) -> list[list[str]]:
    rows = [COMMON_CAUSE_HEADER]
    for hypothesis in hypotheses:
        for test in hypothesis.get("common_cause_tests", []):
            sources = ", ".join(f"{citation['file']}:{citation['row']}" for citation in test["citations"])
            rows.append([
                hypothesis["id"], test["cause"], test["scope"], COMMON_CAUSE_OUTCOMES[test["outcome"]],
                test["basis"], sources or "Evidence pending",
            ])
    return rows


def render_common_causes(rows: list[list[str]]) -> str:
    table = ["| " + " | ".join(_inline_text(cell) for cell in row) + " |" for row in rows]
    table.insert(1, "| " + " | ".join("---" for _ in rows[0]) + " |")
    return "\n".join(["## Common explanations tested", "", *table])


def _first_source(finding: dict[str, Any]) -> str:
    for citation in finding.get("citations", []):
        file, row = citation.get("file"), citation.get("row")
        if isinstance(file, str) and file not in {"", "unknown"} and type(row) is int and row > 0:
            return _inline_text(f"{file}:{row}")
    return ""


def _next_evidence(finding: dict[str, Any]) -> str:
    kind = finding.get("check_kind", "")
    if not finding.get("decision") and not finding.get("missing_evidence"):
        return ""
    if kind in RULES:
        return RULES[kind].evidence
    if kind in ACTIONS:
        return ACTIONS[kind][2]
    missing = finding.get("missing_evidence") or []
    return _inline_text(missing[0]) if missing else ""


def _incident_groups(findings: list[dict[str, Any]], focus_finding: str = "") -> list[list[dict[str, Any]]]:
    buckets = defaultdict(list)
    for finding in sorted(findings, key=lambda item: _priority(item, focus_finding)):
        if not active_finding(finding) or finding.get("coverage_gap") or finding.get("check_kind") in PROMOTED_KINDS:
            continue
        incident = finding.get("incident")
        key = incident_key(incident) if incident else ("", "", finding["id"])
        buckets[key].append(finding)
    return list(buckets.values())


def _connection_lines(groups: list[list[dict[str, Any]]], correlations: dict[str, Any]) -> list[str]:
    issue_by_finding = {f["id"]: number for number, group in enumerate(groups, 1) for f in group}
    buckets: dict[tuple[str, str, str], set[int]] = defaultdict(set)
    for number, group in enumerate(groups, 1):
        for finding in group:
            for connection in finding.get("connections", []):
                scope = finding["incident"]["entity_id"]
                buckets[scope, connection["link_basis"], connection["link_ref"]].add(number)

    patterns: set[tuple[str, tuple[int, ...]]] = {
        (LINK_LABELS[basis], tuple(sorted(numbers)))
        for (_, basis, _), numbers in buckets.items() if len(numbers) > 1
    }
    for kind, signal_ids in recorded_connections(correlations):
        linked_by_scope: dict[str, set[int]] = defaultdict(set)
        for fid in signal_ids:
            issue_number = issue_by_finding.get(fid)
            if issue_number is not None:
                scope = groups[issue_number - 1][0].get("incident", {}).get("entity_id", "")
                linked_by_scope[scope].add(issue_number)
        if len(set(linked_by_scope) - {""}) <= 1:
            linked = set().union(*linked_by_scope.values())
            if len(linked) > 1:
                patterns.add((INFERRED_LABELS[kind], tuple(sorted(linked))))
        else:
            for scope, linked in linked_by_scope.items():
                if scope and len(linked) > 1:
                    patterns.add((INFERRED_LABELS[kind], tuple(sorted(linked))))
    if not patterns:
        return []

    def priority(pattern: tuple[str, tuple[int, ...]]) -> tuple[bool, int, tuple[int, ...], str]:
        label, numbers = pattern
        functions = {_workflow(groups[number - 1][0])[0] for number in numbers}
        return (len(functions) < 2, numbers[0], numbers, label)

    lines = [
        "### Connected issues",
        "",
        "Check who could approve each step, whether duties were shared or covered by policy, and whether independent records support coordinated action. Intent remains undetermined.",
        "",
        "```mermaid",
        "flowchart LR",
    ]
    nodes = []
    descriptions = []
    for pattern_id, (label, numbers) in enumerate(sorted(patterns, key=priority)[:4], 1):
        lines.append(f'    P{pattern_id}["{label}"]')
        for number in numbers[:5]:
            if number not in nodes:
                nodes.append(number)
                function, flow = _workflow(groups[number - 1][0])
                lines.append(f'    I{number}["Issue {number} · {function} · {flow}"]')
            lines.append(f"    P{pattern_id} --- I{number}")
        shown = ", ".join(str(number) for number in numbers[:5])
        descriptions.append(f"- {label} · Issues {shown}" + (f" and {len(numbers) - 5} more." if len(numbers) > 5 else "."))
    lines.extend(["```", "", *descriptions])
    if len(patterns) > 4:
        lines.append(f"- {len(patterns) - 4} more connection patterns are recorded in the case.")
    return lines


def recorded_connections(correlations: dict[str, Any]) -> set[tuple[str, tuple[str, ...]]]:
    connections = set()
    for kind in INFERRED_LABELS:
        groups = correlations.get(kind, [])
        groups = [*groups, *(group for group in correlations.get("previous_connections", []) if group.get("kind") == kind)]
        for group in groups:
            signal_ids = tuple(sorted(set(group.get("finding_ids", []))))
            if len(signal_ids) > 1:
                connections.add((kind, signal_ids))
    return connections


def render_founder_overview(
    findings: list[dict[str, Any]], correlations: dict[str, Any], *,
    limit: int = DEFAULT_QUEUE_LIMIT, focus_finding: str = "",
) -> str:
    groups = _incident_groups(findings, focus_finding)
    lines = [OVERVIEW_START, "## Review queue", ""]
    shown_evidence = set()
    if not groups:
        lines.append("There are no open incidents in the reviewed records. Coverage and source integrity are recorded below.")
    else:
        signals = sum(map(len, groups))
        noun = "incident" if len(groups) == 1 else "incidents"
        signal_noun = "finding" if signals == 1 else "findings"
        counts = f"**{len(groups)} open {noun} from {signals} {signal_noun}.**"
        if len(groups) > limit:
            visible_noun = "incident" if limit == 1 else "incidents"
            counts += f" Showing {limit} {visible_noun} here. Full evidence follows below."
        lines.extend([counts, ""])
        if len(groups) > limit:
            counts_by_workflow: dict[tuple[str, str], int] = defaultdict(int)
            for group in groups:
                counts_by_workflow[_workflow(group[0])] += 1
            lines.append("Open by workflow · " + " · ".join(
                f"{function} / {flow} ({count})" for (function, flow), count in sorted(counts_by_workflow.items())
            ))
            lines.append("")
        workflows: dict[tuple[str, str], list[tuple[int, list[dict[str, Any]]]]] = defaultdict(list)
        for number, group in enumerate(groups[:limit], 1):
            workflows[_workflow(group[0])].append((number, group))
        for (function, flow), items in workflows.items():
            lines.extend([f"### {function} · {flow}", ""])
            for number, group in items:
                lead = group[0]
                rule = RULES.get(lead.get("check_kind", ""))
                kind = str(lead.get("check_kind") or "")
                action = ACTIONS.get(kind)
                title = rule.title if rule else action[0] if action else (
                    EXPENSE_TITLES.get(kind, CHANNEL_TITLES.get(kind, kind.replace("_", " ").capitalize()))
                    if re.fullmatch(r"[a-z][a-z0-9_]*", kind)
                    else _inline_text(str(lead.get("title") or "Review issue")).rstrip(".")
                )
                status = next(
                    label for key, label in STATUS_LABELS.items() if any(f["status"] == key for f in group)
                )
                also = sorted({_workflow(f)[0] for f in group} - {function})
                decision = lead.get("decision", {})
                remaining = list(dict.fromkeys(evidence for f in group if (evidence := _next_evidence(f))))
                lead_status = STATUS_LABELS[lead["status"]]
                if kind in CASH_PROJECTIONS:
                    lead_status = "Cash forecast"
                elif lead.get("basis") == "forecast":
                    lead_status = "Forecast"
                elif kind == CRITICAL_PAYABLE and decision.get("continuity_impact"):
                    lead_status = "Settlement to confirm"
                elif kind == "payment_before_agreed_due_date":
                    lead_status = "Date difference verified"
                text = f"- **Issue {number} · {title}.** {lead_status}."
                if lead.get("basis") == "forecast" or kind in CASH_PROJECTIONS or kind in EXPENSE_TITLES or kind in CHANNEL_TITLES or kind == "payment_before_agreed_due_date" or (
                    rule and (lead["status"] != "insufficient_evidence" or any(c.get("excerpt") for c in lead.get("citations", [])))
                ):
                    text += f" {_inline_text(lead['summary'])}"
                if STATUS_LABELS[lead["status"]] != status:
                    text += f" Related finding · {status.lower()}."
                if decision.get("due_date") and (rule or action):
                    text += f" Act by {decision['due_date']}. {rule.owner_role if rule else action[1] if action else ''}."
                if decision.get("continuity_impact") in CONTINUITY_IMPACTS:
                    text += f" {CONTINUITY_IMPACTS[decision['continuity_impact']]}."
                    if decision.get("open_balance"):
                        currency = decision["currency"]
                        balance = fmt_report_amount(Decimal(decision["open_balance"]), currency, grouped=True)
                        text += f" Open balance {currency} {balance} as of {decision['as_of']}."
                if also:
                    text += f" Also involves {', '.join(also)}."
                amounts: dict[str, Decimal] = {}
                for signal in group:
                    if signal.get("financial_impact") is not None and signal.get("currency"):
                        amount = Decimal(str(signal["financial_impact"]))
                        currency = signal["currency"]
                        amounts[currency] = max(amount, amounts.get(currency, amount), key=lambda n: (abs(n), n))
                if amounts:
                    text += " Largest flagged amount · " + ", ".join(
                        f"{currency} {fmt_report_amount(amount, currency, grouped=True)}"
                        for currency, amount in sorted(amounts.items())
                    ) + "."
                if remaining:
                    text += f" {remaining[0]}"
                    shown_evidence.add(remaining[0])
                    if len(remaining) > 1:
                        text += f" See the evidence record for {len(remaining) - 1} more follow-ups."
                elif any(f.get("missing_evidence") for f in group):
                    text += " See the evidence record for the next check."
                refs = ", ".join(finding["id"] for finding in group if re.fullmatch(r"F-\d+", finding["id"]))
                if refs:
                    text += f" ({refs})"
                source = next((location for finding in group if (location := _first_source(finding))), "")
                if source:
                    text += f" Evidence · {source}."
                lines.append(text)
            lines.append("")
    coverage_requests = dict.fromkeys(
        _inline_text(request)
        for finding in findings
        if finding.get("coverage_gap") and active_finding(finding)
        for request in finding.get("missing_evidence", [])
    )
    requests = [request for request in coverage_requests if request and request not in shown_evidence]
    if requests:
        lines.extend(["### Evidence needed to finish", "", *(f"- {request}" for request in requests[:limit]), ""])
        if len(requests) > limit:
            lines.extend([f"See the coverage record for {len(requests) - limit} more requests.", ""])
    lines.extend(_connection_lines(groups, correlations))
    lines.extend(["", OVERVIEW_END])
    return "\n".join(lines)


def incident_numbers(findings: list[dict[str, Any]], *, focus_finding: str = "") -> dict[str, int]:
    return {f["id"]: number for number, group in enumerate(_incident_groups(findings, focus_finding), 1) for f in group}
