"""Vendor master, beneficiary mismatch, and shared bank/tax ID checks."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from finmath import (
    detect_prompt_injection_markers,
    fmt_money,
    is_petty_cash,
    make_check_result,
    make_citation,
    normalize_account,
    normalize_name,
    parse_date,
    parse_decimal,
    record_id_of,
    resolve_currency,
)


def _vendor_lookup_maps(vendors: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_id: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    for row in vendors:
        vid = str(row.get("vendor_id") or "").strip().upper()
        vname = str(row.get("vendor_name") or "").strip()
        nname = normalize_name(vname)
        entry = {
            "row": row,
            "vendor_id": vid,
            "vendor_name": vname,
            "norm_name": nname,
            "bank_account": normalize_account(row.get("bank_account") or ""),
            "raw_bank_account": str(row.get("bank_account") or "").strip(),
            "tax_id": normalize_account(row.get("tax_id") or ""),
            "raw_tax_id": str(row.get("tax_id") or "").strip(),
            "status": str(row.get("status") or "active").strip().lower(),
        }
        if vid:
            by_id[vid] = entry
        if nname and nname not in by_name:
            by_name[nname] = entry
    return by_id, by_name


def check_vendor_beneficiaries(
    vendors: list[dict[str, Any]],
    payments: list[dict[str, Any]],
    *,
    vendor_changes: list[dict[str, Any]] | None = None,
    employees: list[dict[str, Any]] | None = None,
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    """Check payment beneficiaries against vendor master, change log, and shared identifiers."""
    warnings = (
        detect_prompt_injection_markers(vendors)
        + detect_prompt_injection_markers(payments)
        + detect_prompt_injection_markers(vendor_changes or [])
    )
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    by_id, by_name = _vendor_lookup_maps(vendors)

    # Approved bank account change history per vendor_id
    approved_changes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if vendor_changes is not None:
        for row in vendor_changes:
            field = str(row.get("field") or "").strip().lower()
            approved_by = str(row.get("approved_by") or "").strip()
            vid = str(row.get("vendor_id") or "").strip().upper()
            if not vid or not approved_by:
                continue
            if field not in {"bank_account", "beneficiary_account", "iban", "account"}:
                continue
            cdate = parse_date(row.get("change_date"), field_name="vendor_changes.change_date", fmt=date_format)
            approved_changes[vid].append(
                {
                    "row": row,
                    "change_date": cdate,
                    "old_val": normalize_account(row.get("old_value") or ""),
                    "new_val": normalize_account(row.get("new_value") or ""),
                    "approved_by": approved_by,
                }
            )
        for vid in approved_changes:
            approved_changes[vid].sort(key=lambda c: c["change_date"])

    # Spend & payment aggregation
    vendor_spend: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
    mismatch_groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    unregistered_groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    paid_vendors_missing_bank: set[str] = set()
    active_paid_vendors: set[str] = set()

    for row in payments:
        amt = parse_decimal(row.get("amount"), field_name="payment.amount")
        pdate = parse_date(row.get("date"), field_name="payment.date", fmt=date_format)
        cur = resolve_currency(row, default_currency)
        vid = str(row.get("vendor_id") or "").strip().upper()
        vname = str(row.get("vendor_name") or "").strip()
        ben = normalize_account(row.get("beneficiary_account") or "")
        raw_ben = str(row.get("beneficiary_account") or "").strip()

        if is_petty_cash(vname, row.get("memo")):
            lookalikes.append(
                {
                    "kind": "petty_cash_excluded",
                    "payment_id": record_id_of(row),
                    "vendor_name": vname,
                    "amount": fmt_money(amt),
                    "currency": cur,
                    "reason": "Petty cash disbursement excluded from bank-account beneficiary validation.",
                    "citations": [make_citation(row)],
                }
            )
            continue

        v_entry = by_id.get(vid) if vid else by_name.get(normalize_name(vname))
        effective_vid = v_entry["vendor_id"] if v_entry else (vid or normalize_name(vname))
        vendor_spend[(effective_vid, cur)] += amt
        active_paid_vendors.add(effective_vid)

        if v_entry is None or v_entry["status"] in {"inactive", "blocked", "suspended", "closed"}:
            unregistered_groups[(effective_vid, cur)].append(
                {"row": row, "amount": amt, "date": pdate, "reason": "unregistered" if v_entry is None else f"status={v_entry['status']}"}
            )
            continue

        master_bank = v_entry["bank_account"]
        if not master_bank:
            paid_vendors_missing_bank.add(effective_vid)
            continue
        if not ben:
            continue

        if ben == master_bank:
            continue

        # Check approved change log on or before payment date
        changes = approved_changes.get(v_entry["vendor_id"], [])
        approved_match = None
        for ch in changes:
            if ch["change_date"] <= pdate and ben == ch["new_val"]:
                approved_match = ch
            elif pdate < ch["change_date"] and ben == ch["old_val"]:
                approved_match = ch
        if approved_match is not None:
            lookalikes.append(
                {
                    "kind": "approved_bank_change",
                    "vendor_id": v_entry["vendor_id"],
                    "vendor_name": v_entry["vendor_name"],
                    "payment_id": record_id_of(row),
                    "beneficiary_account": raw_ben,
                    "approved_by": approved_match["approved_by"],
                    "change_date": approved_match["change_date"].isoformat(),
                    "reason": "Beneficiary account matches an authorized change log entry.",
                    "citations": [make_citation(row), make_citation(approved_match["row"])],
                }
            )
            continue

        mismatch_groups[(v_entry["vendor_id"], cur, ben)].append(
            {
                "row": row,
                "amount": amt,
                "date": pdate,
                "raw_ben": raw_ben,
                "vendor_entry": v_entry,
            }
        )

    finding_seq = 0
    for (vid, cur, ben), items in sorted(mismatch_groups.items()):
        v_entry = items[0]["vendor_entry"]
        total_amt = sum((i["amount"] for i in items), Decimal("0"))
        finding_seq += 1
        findings.append(
            {
                "id": f"VND-{finding_seq:03d}",
                "kind": "beneficiary_account_mismatch",
                "status": "verified_discrepancy" if vendor_changes is not None else "corroborated_suspicion",
                "evidence_confidence": "high" if vendor_changes is not None else "medium",
                "vendor_id": vid,
                "vendor_name": v_entry["vendor_name"],
                "currency": cur,
                "master_bank_account": v_entry["raw_bank_account"],
                "payment_beneficiary_account": items[0]["raw_ben"],
                "excess_amount": fmt_money(total_amt),
                "calculation": (
                    f"{len(items)} payment(s) totaling {cur} {fmt_money(total_amt)} sent to {items[0]['raw_ben']} "
                    f"instead of vendor master {v_entry['raw_bank_account']} with no approved change record."
                ),
                "citations": [make_citation(v_entry["row"], "vendor master bank")]
                + [make_citation(i["row"], f"paid to {i['raw_ben']}") for i in items],
                "alternative_explanations": [
                    "Authorized bank update or factoring/intermediary assignment missing from the exported change log.",
                    "Stale vendor master record that was updated in banking portal before ERP sync.",
                ],
            }
        )

    for (vid, cur), items in sorted(unregistered_groups.items()):
        total_amt = sum((i["amount"] for i in items), Decimal("0"))
        finding_seq += 1
        findings.append(
            {
                "id": f"VND-{finding_seq:03d}",
                "kind": "unregistered_or_inactive_vendor_payment",
                "status": "corroborated_suspicion",
                "evidence_confidence": "medium",
                "vendor_id": vid,
                "currency": cur,
                "excess_amount": fmt_money(total_amt),
                "reason": items[0]["reason"],
                "calculation": f"{len(items)} payment(s) totaling {cur} {fmt_money(total_amt)} to vendor {vid} ({items[0]['reason']}).",
                "citations": [make_citation(i["row"]) for i in items],
                "alternative_explanations": [
                    "One-time vendor or recently deactivated supplier receiving settlement for a valid prior obligation.",
                    "Vendor ID mapping mismatch between payment export and ERP vendor master.",
                ],
            }
        )

    # Shared bank account / tax ID across distinct vendor names
    bank_to_vendors: dict[str, list[dict[str, Any]]] = defaultdict(list)
    tax_to_vendors: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in by_id.values():
        if v["bank_account"]:
            bank_to_vendors[v["bank_account"]].append(v)
        if v["tax_id"]:
            tax_to_vendors[v["tax_id"]].append(v)

    emp_banks: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for erow in employees or []:
        ebank = normalize_account(erow.get("bank_account") or "")
        if ebank:
            emp_banks[ebank].append(erow)

    seen_vendor_sets: set[tuple[str, ...]] = set()
    for kind_label, mapping in (("bank_account", bank_to_vendors), ("tax_id", tax_to_vendors)):
        for ident, v_list in sorted(mapping.items()):
            distinct_names = {v["norm_name"] for v in v_list if v["norm_name"]}
            if len(v_list) < 2 or len(distinct_names) < 2:
                continue
            vids_tuple = tuple(sorted(v["vendor_id"] for v in v_list))
            if vids_tuple in seen_vendor_sets:
                continue
            seen_vendor_sets.add(vids_tuple)

            # Collect all currencies spent across linked vendors
            spend_by_cur: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
            for vid in vids_tuple:
                for (svid, cur), amt in vendor_spend.items():
                    if svid == vid:
                        spend_by_cur[cur] += amt
            fallback_cur = default_currency.strip().upper() if (default_currency and default_currency.strip()) else "UNSPECIFIED"
            primary_cur = next(iter(sorted(spend_by_cur.keys())), fallback_cur)
            total_spend = spend_by_cur.get(primary_cur, Decimal("0"))

            shared_fields = [kind_label]
            other_tax = {v["tax_id"] for v in v_list if v["tax_id"]}
            other_bank = {v["bank_account"] for v in v_list if v["bank_account"]}
            if kind_label == "bank_account" and len(other_tax) == 1 and next(iter(other_tax)):
                shared_fields.append("tax_id")
            elif kind_label == "tax_id" and len(other_bank) == 1 and next(iter(other_bank)):
                shared_fields.append("bank_account")

            finding_seq += 1
            findings.append(
                {
                    "id": f"VND-{finding_seq:03d}",
                    "kind": "shared_beneficiary_or_tax_id",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "high",
                    "vendor_ids": list(vids_tuple),
                    "vendor_names": [v["vendor_name"] for v in v_list],
                    "shared_fields": shared_fields,
                    "currency": primary_cur,
                    "excess_amount": fmt_money(total_spend),
                    "calculation": (
                        f"Distinct vendor entities {', '.join(vids_tuple)} share {', '.join(shared_fields)}; "
                        f"combined observed payments = {primary_cur} {fmt_money(total_spend)}."
                    ),
                    "citations": [make_citation(v["row"], f"shared {kind_label}={ident}") for v in v_list],
                    "alternative_explanations": [
                        "Subsidiary, branch, or DBA rebranding under the same legal corporate parent or shared treasury account.",
                        "Factoring firm or payment processor account shared legitimately by unrelated suppliers.",
                    ],
                }
            )

    for b_acct, v_list in sorted(bank_to_vendors.items()):
        if b_acct in emp_banks:
            finding_seq += 1
            emp_rows = emp_banks[b_acct]
            findings.append(
                {
                    "id": f"VND-{finding_seq:03d}",
                    "kind": "vendor_employee_bank_overlap",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "high",
                    "vendor_ids": [v["vendor_id"] for v in v_list],
                    "bank_account": v_list[0]["raw_bank_account"],
                    "citations": [make_citation(v["row"], "vendor bank") for v in v_list]
                    + [make_citation(er, "employee payroll bank") for er in emp_rows],
                    "alternative_explanations": [
                        "Authorized employee expense reimbursement vendor record or approved sole-proprietor contractor.",
                    ],
                }
            )

    if vendor_changes is None:
        coverage.append(
            {
                "kind": "vendor_change_log_missing",
                "detail": "No vendor bank-change log provided; beneficiary mismatches could reflect unlogged approved updates.",
            }
        )
    if active_paid_vendors and paid_vendors_missing_bank:
        coverage.append(
            {
                "kind": "missing_vendor_bank_details",
                "count": len(paid_vendors_missing_bank),
                "total_active_paid_vendors": len(active_paid_vendors),
                "detail": f"{len(paid_vendors_missing_bank)} of {len(active_paid_vendors)} paid vendors lack master bank_account.",
            }
        )

    return make_check_result(
        check_name="vendors",
        parameters={
            "has_change_log": vendor_changes is not None,
            "has_employees": employees is not None,
            "default_currency": default_currency,
            "date_format": date_format,
        },
        input_summary={
            "vendors_total": len(vendors),
            "payments_total": len(payments),
            "active_paid_vendors": len(active_paid_vendors),
            "paid_vendors_missing_bank": len(paid_vendors_missing_bank),
            "approved_changes_matched": sum(1 for l in lookalikes if l["kind"] == "approved_bank_change"),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
