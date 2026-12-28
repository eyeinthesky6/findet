"""Reconcile equipment purchases, asset usage and operating payment deadlines."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from typing import Any

from finmath import FinDataError, detect_prompt_injection_markers, fmt_report_amount, make_check_result, make_citation, parse_date, parse_decimal
from incidents import CONTINUITY_IMPACTS

REGISTER_LINK = "paid_asset_register_link"
IDLE_ASSET = "idle_operating_asset"
CRITICAL_PAYABLE = "critical_payable_clearance"
CONTINUITY_WINDOWS = {
    "asset_idle_days": (90, 1, 3650),
    "critical_payable_horizon_days": (14, 0, 365),
}

# Trusted wording for short reports. The source snapshots carry the transaction-specific facts.
ACTIONS = {
    REGISTER_LINK: (
        "Locate the paid asset", "Independent asset custodian",
        "Verify the asset tag, receiving record and register entry.",
        "A capital advance, pooled asset record or posting delay may explain the gap.",
    ),
    IDLE_ASSET: (
        "Review an idle operating asset", "Independent operations reviewer",
        "Confirm spare, seasonal or maintenance needs, then assess redeployment or the next renewal.",
        "Standby or seasonal capacity can be intentional.",
    ),
    CRITICAL_PAYABLE: (
        "Confirm settlement for a critical payable", "Accounts payable and the operating owner",
        "Confirm the approved payment or other arrangement will preserve access or service by the deadline.",
        "The counterparty may have extended the deadline or settlement may already be in transit.",
    ),
}


def parse_continuity_window(value: Any, name: str) -> int:
    _, lower, upper = CONTINUITY_WINDOWS[name]
    days = parse_decimal(value, name)
    if days != days.to_integral_value() or not lower <= days <= upper:
        raise FinDataError(f"{name} must be a whole number from {lower} to {upper}.")
    return int(days)


def _key(row: dict[str, Any], field: str) -> tuple[str, str]:
    return str(row.get("entity_id") or "").strip(), str(row.get(field) or "").strip()


def _index(rows: list[dict[str, Any]], key_field: str, coverage: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    keys = [_key(row, key_field) for row in rows]
    counts = Counter(keys)
    if any(not all(key) or count != 1 for key, count in counts.items()):
        coverage.append({
            "kind": f"asset_continuity_ambiguous_{key_field}",
            "detail": f"Some rows have missing or repeated scoped {key_field} values. Reconcile the source to one row per key.",
        })
    return {key: row for key, row in zip(keys, rows) if all(key) and counts[key] == 1}


def _days(row: dict[str, Any], field: str) -> int:
    raw = str(row.get(field) if row.get(field) is not None else "").strip()
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 6:
        raise FinDataError(f"{field} must be a non-negative whole number.")
    return int(raw)


def _new_record(
    kind: str, key: tuple[str, str], namespace: str, as_of: date,
    source: dict[str, Any], proof: dict[str, Any] | None = None,
) -> dict[str, Any]:
    _, owner, _, _ = ACTIONS[kind]
    citations = [make_citation(source)]
    if proof:
        citations.append(make_citation(proof))
    return {
        "check_kind": kind,
        "incident": {
            "entity_id": key[0], "incident_type": namespace, "incident_id": key[1], "function": "Operations",
            "flow": "Controls" if kind == IDLE_ASSET else "Payables",
        },
        "decision": {"as_of": as_of.isoformat(), "owner_role": owner},
        "citations": citations,
    }


def _finding(record: dict[str, Any], summary: str, *, idle: bool = False) -> dict[str, Any]:
    kind = record["check_kind"]
    title, _, evidence, alternative = ACTIONS[kind]
    return {
        **record, "kind": kind, "title": title, "calculation": summary,
        "status": "unexplained_anomaly" if idle else "insufficient_evidence",
        "evidence_confidence": "medium" if idle else "low",
        "alternative_explanations": [alternative], "missing_evidence": [evidence],
    }


def check_asset_continuity(
    *, purchases: list[dict[str, Any]], assets: list[dict[str, Any]], usage: list[dict[str, Any]],
    payables: list[dict[str, Any]], dependencies: list[dict[str, Any]], as_of: date,
    idle_days: int, horizon_days: int, date_format: str,
) -> dict[str, Any]:
    if not any((purchases, assets, usage, payables, dependencies)):
        raise FinDataError("Supply asset purchases, a register, usage evidence or payable/dependency records.")
    idle_days = parse_continuity_window(idle_days, "asset_idle_days")
    horizon_days = parse_continuity_window(horizon_days, "critical_payable_horizon_days")
    findings = []
    cleared = []
    coverage: list[dict[str, Any]] = []
    inventory = []
    register = _index([
        row for row in assets if parse_date(row.get("snapshot_date"), fmt=date_format) == as_of
    ], "asset_id", coverage)
    if (purchases or assets or usage) and not register:
        coverage.append({"kind": "asset_register_missing", "detail": "Obtain the asset register for the review date and scope."})
    usage_by_asset = _index([
        row for row in usage if parse_date(row.get("window_end"), fmt=date_format) == as_of
    ], "asset_id", coverage)
    linked_purchases: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for key, purchase in _index(purchases, "acquisition_id", coverage).items():
        if parse_date(purchase.get("settled_date"), fmt=date_format) > as_of:
            continue
        asset_key = _key(purchase, "asset_id")
        asset = register.get(asset_key)
        # A later tag assignment must update the same acquisition review.
        record = _new_record(REGISTER_LINK, key, "asset_acquisition", as_of, purchase, asset)
        if asset and asset.get("_source_file") != purchase.get("_source_file"):
            linked_purchases[asset_key].append({"acquisition_id": key[1], "citation": make_citation(purchase)})
            cleared.append(record)
        else:
            findings.append(_finding(record, "A settled equipment acquisition has no verified link to an asset in the supplied register."))

    for key, asset in register.items():
        observed = usage_by_asset.get(key)
        state = str(asset.get("asset_state") or "").strip()
        assessment = "usage_unverified"
        if state in {"standby", "maintenance", "seasonal", "disposed", "in_storage"}:
            assessment = "declared_exception"
        if (
            observed and asset.get("_source_file") != observed.get("_source_file")
            and str(observed.get("coverage_complete") or "").strip().lower() == "true"
        ):
            start = parse_date(observed.get("window_start"), fmt=date_format)
            if start <= as_of:
                count = _days(observed, "activity_count")
                record = _new_record(IDLE_ASSET, key, "asset", as_of, asset, observed)
                if count > 0 or assessment == "declared_exception":
                    assessment = "usage_observed" if count > 0 else assessment
                    cleared.append(record)
                elif state == "in_service" and asset.get("in_service_since"):
                    commissioned = parse_date(asset["in_service_since"], fmt=date_format)
                    if (as_of - max(start, commissioned)).days + 1 >= idle_days:
                        assessment = "idle_candidate"
                        findings.append(_finding(record, "The asset is recorded as in service and has no recorded activity across the complete usage window.", idle=True))
                    elif 0 <= (as_of - commissioned).days < idle_days:
                        assessment = "recently_in_service"
        inventory.append({
            "entity_id": key[0], "asset_id": key[1], "asset_state": state,
            "linked_settled_acquisitions": len(linked_purchases.get(key, [])),
            "acquisitions": linked_purchases.get(key, []), "usage_assessment": assessment,
            "citation": make_citation(asset),
        })
    if any(item["usage_assessment"] == "usage_unverified" for item in inventory):
        coverage.append({"kind": "asset_usage_coverage_missing", "detail": "Some recorded assets lack a complete independent usage window or confirmed operating state."})

    balances = _index([
        row for row in payables if parse_date(row.get("snapshot_date"), fmt=date_format) == as_of
    ], "payable_id", coverage)
    if payables and not balances:
        coverage.append({"kind": "payables_snapshot_missing", "detail": "Obtain the accounts payable snapshot for the review date and scope."})
    obligations = _index(dependencies, "payable_id", coverage)
    if balances and not obligations:
        coverage.append({"kind": "operating_dependencies_missing", "detail": "Ask the operating owner which open obligations have a documented consequence and cutoff."})
    for key, terms in obligations.items():
        payable = balances.get(key)
        impact = str(terms.get("continuity_impact") or "").strip()
        if not payable or not impact or payable.get("_source_file") == terms.get("_source_file"):
            coverage.append({"kind": "operating_payable_scope_gap", "detail": "Match operating dependencies to the dated AP snapshot and independent terms."})
            continue
        if impact not in CONTINUITY_IMPACTS:
            raise FinDataError("Invalid continuity_impact in the operating dependencies.")
        if parse_date(terms.get("confirmed_date"), fmt=date_format) > as_of:
            coverage.append({"kind": "operating_terms_after_review", "detail": "Obtain terms confirmed on or before the review date."})
            continue
        record = _new_record(CRITICAL_PAYABLE, key, "payable", as_of, payable, terms)
        amount = parse_decimal(payable.get("open_balance"), "open_balance")
        if amount < 0:
            raise FinDataError("Open payable balances must be positive or zero.")
        if amount == 0:
            if (str(terms.get("settlement_ref") or "").strip() and terms.get("settled_date")
                    and parse_date(terms["settled_date"], fmt=date_format) <= as_of):
                cleared.append(record)
            continue
        currency = str(payable.get("currency") or "").strip().upper()
        if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
            raise FinDataError("Open payables need an explicit three-letter currency.")
        amount_text = fmt_report_amount(amount, currency)
        cutoff = parse_date(terms.get("settle_by"), fmt=date_format)
        due = parse_date(payable.get("due_date"), fmt=date_format) if payable.get("due_date") else cutoff
        lead_days = _days(terms, "payment_lead_days") if terms.get("payment_lead_days") else 0
        if lead_days > 365:
            raise FinDataError("payment_lead_days must be at most 365.")
        action = date.fromordinal(max(date.min.toordinal(), min(due, cutoff).toordinal() - lead_days))
        record["decision"].update(
            due_date=action.isoformat(), continuity_impact=impact, open_balance=amount_text, currency=currency,
        )
        if (action - as_of).days > horizon_days:
            record["resolution_reason"] = "outside_lookahead"
            cleared.append(record)
            continue
        findings.append(_finding(record, f"AP records show {currency} {amount_text} open as of {as_of.isoformat()}. "
                                         f"The operating terms specify settlement by {cutoff.isoformat()}."
                                         " Confirm approvals, beneficiary and any disputes before release."))

    return make_check_result(
        check_name="asset-continuity", parameters={"as_of": as_of.isoformat(), "idle_days": idle_days, "horizon_days": horizon_days},
        input_summary={"registered_assets": len(register), "in_scope_payables": len(balances)},
        findings=findings, lookalikes_filtered=[], coverage_limitations=coverage,
        untrusted_text_warnings=detect_prompt_injection_markers([*purchases, *assets, *usage, *payables, *dependencies]),
        extra={"asset_inventory": inventory, "cleared_reviews": cleared},
    )
