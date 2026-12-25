"""Vendor master, beneficiary mismatch, and shared bank/tax ID checks."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from checks.spend_channels import is_petty_cash_row
from finmath import (
    detect_prompt_injection_markers,
    extract_indian_pan,
    fmt_report_amount,
    indian_pan_entity_type,
    is_credit_or_reversal,
    is_valid_indian_gstin,
    is_valid_indian_ifsc,
    make_check_result,
    make_citation,
    normalize_account,
    normalize_actor,
    normalize_address,
    normalize_email,
    normalize_name,
    normalize_phone,
    parse_date,
    parse_decimal,
    parse_optional_date,
    record_id_of,
    resolve_currency,
)

from jurisdictions import review_jurisdiction_match

_norm_phone = normalize_phone
_norm_email = normalize_email
_norm_address = normalize_address


def bank_change_approval_date(
    row: dict[str, Any], change_date: date, date_format: str, *, require_explicit: bool = False,
) -> date | None:
    status = str(row.get("approval_status") or "").strip().casefold()
    if not str(row.get("approved_by") or "").strip() or (status and status != "approved"):
        return None
    approved = parse_optional_date(row.get("approval_date"), field_name="bank_change.approval_date", fmt=date_format)
    if require_explicit and (not status or approved is None):
        return None
    return max(change_date, approved) if approved is not None else change_date


def _build_vendor_directory(
    vendors: list[dict[str, Any]],
    jurisdiction: str = "",
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    by_id: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    all_vendors: list[dict[str, Any]] = []
    for row in vendors:
        vid = str(row.get("vendor_id") or "").strip().upper()
        vname = str(row.get("vendor_name") or "").strip()
        nname = normalize_name(vname)
        effective_vid = vid or (f"NAME:{nname}" if nname else f"ROW:{row.get('_source_row', len(all_vendors) + 1)}")
        bank_acct = normalize_account(row.get("bank_account") or "")
        india = review_jurisdiction_match(row, "IN", declared=jurisdiction) == "included"
        explicit_gstin = ""
        for gk in ("gstin", "supplier_gstin", "tax_id") if india else ():
            gcand = str(row.get(gk) or "").strip().upper()
            if gcand and is_valid_indian_gstin(gcand, verify_checksum=False):
                explicit_gstin = gcand
                break
        explicit_pan = ""
        for pk in ("pan", "pan_no", "vendor_pan", "tax_id") if india else ():
            pcand = str(row.get(pk) or "").strip().upper()
            if len(pcand) == 10 and extract_indian_pan(pcand) == pcand:
                explicit_pan = pcand
                break
        entry = {
            "row": row,
            "vendor_id": vid,
            "effective_vendor_id": effective_vid,
            "vendor_name": vname,
            "norm_name": nname,
            "bank_account": bank_acct,
            "bank_accounts": {bank_acct} if bank_acct else set(),
            "raw_bank_account": str(row.get("bank_account") or "").strip(),
            "ifsc": str(row.get("ifsc") or row.get("ifsc_code") or "").strip().upper() if india else "",
            "gstin": explicit_gstin,
            "explicit_pan": explicit_pan,
            "tax_id": normalize_account(row.get("tax_id") or ""),
            "raw_tax_id": str(row.get("tax_id") or "").strip(),
            "pan": (
                extract_indian_pan(row.get("pan"))
                or extract_indian_pan(row.get("tax_id"))
                or extract_indian_pan(row.get("gstin"))
                or extract_indian_pan(row.get("supplier_gstin"))
            ) if india else "",
            "phone": _norm_phone(row.get("phone") or row.get("mobile") or row.get("contact_phone") or ""),
            "email": _norm_email(row.get("email") or row.get("contact_email") or ""),
            "address": _norm_address(row.get("address") or row.get("street_address") or ""),
            "status": str(row.get("status") or "active").strip().lower(),
        }
        all_vendors.append(entry)
        if vid:
            if vid in by_id:
                existing = by_id[vid]
                if bank_acct:
                    existing["bank_accounts"].add(bank_acct)
                    if not existing["bank_account"]:
                        existing["bank_account"] = bank_acct
                        existing["raw_bank_account"] = entry["raw_bank_account"]
                if entry["status"] == "active" and existing["status"] != "active":
                    existing["status"] = "active"
            else:
                by_id[vid] = entry
        if nname and nname not in by_name:
            by_name[nname] = entry
    return by_id, by_name, all_vendors


def _vendor_lookup_maps(vendors: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    by_id, by_name, _ = _build_vendor_directory(vendors)
    return by_id, by_name


def _vendor_spend_summary(currency: str, amount: Decimal | None) -> str:
    if amount is None:
        return "Payment exposure is unknown."
    return f"Observed payments total {currency} {fmt_report_amount(amount, currency)}."


def check_vendor_beneficiaries(
    vendors: list[dict[str, Any]],
    payments: list[dict[str, Any]],
    *,
    vendor_changes: list[dict[str, Any]] | None = None,
    employees: list[dict[str, Any]] | None = None,
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
    jurisdiction: str = "",
) -> dict[str, Any]:
    """Check payment beneficiaries against vendor master, change log, and shared identifiers."""
    warnings = (
        detect_prompt_injection_markers(vendors)
        + detect_prompt_injection_markers(payments)
        + detect_prompt_injection_markers(vendor_changes or [])
        + detect_prompt_injection_markers(employees or [])
    )
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []

    by_id, by_name, all_vendors = _build_vendor_directory(vendors, jurisdiction)
    unscoped_india_fields = [
        row for row in vendors
        if review_jurisdiction_match(row, "IN", declared=jurisdiction) == "scope_unverified"
        and any(row.get(key) for key in ("pan", "gstin", "supplier_gstin", "ifsc", "ifsc_code"))
    ]
    if unscoped_india_fields:
        coverage.append({
            "kind": "vendor_indian_identifier_scope_unverified",
            "detail": "Confirm Indian scope before checking PAN, GSTIN or IFSC on these vendor records.",
            "citations": [make_citation(row) for row in unscoped_india_fields[:5]],
        })

    # Approved bank account change history per vendor_id, plus full chronological bank-change log for ping-pong detection
    approved_changes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_bank_changes: dict[str, list[dict[str, Any]]] = defaultdict(list)
    all_bank_changes_judged = True
    if vendor_changes is not None:
        for ch_idx, row in enumerate(vendor_changes):
            field = str(row.get("field") or "").strip().lower()
            approved_by = str(row.get("approved_by") or "").strip()
            vid = str(row.get("vendor_id") or "").strip().upper()
            if not vid:
                continue
            if field not in {"bank_account", "beneficiary_account", "iban", "account"}:
                continue
            cdate = parse_date(row.get("change_date"), field_name="vendor_changes.change_date", fmt=date_format)
            approval_date = bank_change_approval_date(row, cdate, date_format)
            raw_old = str(row.get("old_value") or "").strip()
            raw_new = str(row.get("new_value") or "").strip()
            changed_by = str(
                row.get("changed_by")
                or row.get("created_by")
                or row.get("requested_by")
                or row.get("modified_by")
                or ""
            ).strip()
            v_lookup = by_id.get(vid)
            eff_ch_vid = v_lookup["effective_vendor_id"] if v_lookup else vid
            ch_item = {
                "idx": ch_idx,
                "row": row,
                "vendor_id": vid,
                "effective_vendor_id": eff_ch_vid,
                "vendor_name": v_lookup["vendor_name"] if v_lookup else str(row.get("vendor_name") or "").strip(),
                "change_date": cdate,
                "effective_date": approval_date,
                "old_val": normalize_account(raw_old),
                "new_val": normalize_account(raw_new),
                "raw_old": raw_old,
                "raw_new": raw_new,
                "changed_by": changed_by,
                "approved_by": approved_by,
            }
            all_bank_changes[eff_ch_vid].append(ch_item)
            if approval_date is not None:
                approved_changes[vid].append(ch_item)
        logged = [item["row"] for items in all_bank_changes.values() for item in items]
        if logged and not any("approved_by" in row for row in logged):
            all_bank_changes_judged = False
            coverage.append({
                "kind": "bank_change_approver_column_missing", "count": len(logged),
                "detail": "The bank change list has no approver column, so it does not show which changes were approved. Payments were compared with the supplier list only.",
                "citations": [make_citation(row) for row in logged[:5]],
            })
        for vid in approved_changes:
            approved_changes[vid].sort(key=lambda c: (c["effective_date"], c["idx"]))
        for eff_ch_vid in all_bank_changes:
            all_bank_changes[eff_ch_vid].sort(key=lambda c: (c["change_date"], c["idx"]))

    # Spend & payment aggregation
    vendor_spend: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
    spend_by_vendor: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0")))
    valid_payments_by_vid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    mismatch_groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    sod_change_groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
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

        if is_petty_cash_row(row):
            lookalikes.append(
                {
                    "kind": "petty_cash_excluded",
                    "payment_id": record_id_of(row),
                    "vendor_name": vname,
                    "amount": fmt_report_amount(amt, cur),
                    "currency": cur,
                    "reason": "Petty cash disbursement excluded from bank-account beneficiary validation.",
                    "citations": [make_citation(row)],
                }
            )
            continue

        if amt <= Decimal("0") or is_credit_or_reversal(row, amt):
            lookalikes.append(
                {
                    "kind": "credit_or_reversal_payment_excluded",
                    "payment_id": record_id_of(row),
                    "vendor_name": vname,
                    "amount": fmt_report_amount(amt, cur),
                    "currency": cur,
                    "reason": "Credit note, refund, or bank reversal payment excluded from outflow beneficiary totals.",
                    "citations": [make_citation(row)],
                }
            )
            continue

        v_entry = by_id.get(vid)
        if v_entry is None:
            name_match = by_name.get(normalize_name(vname))
            if name_match and (not vid or not name_match["vendor_id"]):
                v_entry = name_match
        effective_vid = v_entry["effective_vendor_id"] if v_entry else (vid or normalize_name(vname))
        vendor_spend[(effective_vid, cur)] += amt
        spend_by_vendor[effective_vid][cur] += amt
        active_paid_vendors.add(effective_vid)
        valid_payments_by_vid[effective_vid].append(
            {
                "row": row,
                "id": record_id_of(row),
                "date": pdate,
                "amount": amt,
                "currency": cur,
                "ben": ben,
                "raw_ben": raw_ben,
                "vendor_name": vname,
            }
        )

        if v_entry is None or v_entry["status"] in {"inactive", "blocked", "suspended", "closed"}:
            unregistered_groups[(effective_vid, cur)].append(
                {"row": row, "amount": amt, "date": pdate, "reason": "unregistered" if v_entry is None else f"status={v_entry['status']}"}
            )
            continue

        master_banks: set[str] = v_entry.get("bank_accounts") or (
            {v_entry["bank_account"]} if v_entry.get("bank_account") else set()
        )
        if not master_banks:
            paid_vendors_missing_bank.add(effective_vid)
        if not ben:
            continue

        # Check effective approved bank account on payment date (chronologically superseded changes do not remain valid).
        changes = approved_changes.get(v_entry["vendor_id"]) or approved_changes.get(vid) or approved_changes.get(effective_vid) or []
        approved_match = None
        if changes:
            prior_changes = [ch for ch in changes if ch["effective_date"] <= pdate]
            if prior_changes:
                latest_ch = prior_changes[-1]
                if latest_ch["new_val"] and ben == latest_ch["new_val"]:
                    approved_match = latest_ch
            else:
                earliest_ch = changes[0]
                if earliest_ch["old_val"] and ben == earliest_ch["old_val"]:
                    approved_match = earliest_ch
        if approved_match is not None:
            is_after_change = pdate >= approved_match["change_date"] and approved_match["new_val"] and ben == approved_match["new_val"]
            mc = normalize_actor(approved_match.get("changed_by"))
            ma = normalize_actor(approved_match.get("approved_by"))
            p_maker = normalize_actor(row.get("created_by") or row.get("entered_by") or row.get("requested_by") or row.get("prepared_by"))
            p_checker = normalize_actor(row.get("approved_by") or row.get("authorized_by"))
            within_30d = 0 <= (pdate - approved_match["change_date"]).days <= 30
            self_approved_change = bool(mc and ma and mc == ma)
            pay_actor_conflict = within_30d and any(
                pa and pc and pa == pc
                for pa in (p_maker, p_checker)
                for pc in (mc, ma)
                if pa
            )
            if is_after_change and (self_approved_change or pay_actor_conflict):
                sod_change_groups[(effective_vid, cur, ben)].append(
                    {
                        "row": row,
                        "amount": amt,
                        "date": pdate,
                        "raw_ben": raw_ben,
                        "vendor_entry": v_entry,
                        "change": approved_match,
                        "reason": (
                            f"change maker=approver '{approved_match['approved_by']}'"
                            if self_approved_change
                            else f"payment actor overlaps change log actor ({approved_match.get('changed_by') or approved_match['approved_by']}) within 30d"
                        ),
                    }
                )
                continue
            if ben in master_banks:
                continue
            lookalikes.append(
                {
                    "kind": "approved_bank_change",
                    "vendor_id": v_entry["vendor_id"] or effective_vid,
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

        # The supplier list may already hold the new account, so an unapproved change is judged on the log and not on that list.
        logged_changes = all_bank_changes.get(effective_vid, []) if all_bank_changes_judged else []
        agreed = [ch for ch in changes if ch["effective_date"] <= pdate]
        agreed_account = agreed[-1]["new_val"] if agreed else logged_changes[0]["old_val"] if logged_changes else ""
        unapproved = next((ch for ch in reversed(logged_changes) if ch["new_val"] == ben
                           and (ch["effective_date"] is None or ch["change_date"] <= pdate < ch["effective_date"])), None)
        if ben == agreed_account and (not master_banks or master_banks & {ch["new_val"] for ch in logged_changes}):
            if master_banks and ben not in master_banks:
                lookalikes.append({
                    "kind": "account_before_unapproved_change", "vendor_id": v_entry["vendor_id"] or effective_vid,
                    "vendor_name": v_entry["vendor_name"], "payment_id": record_id_of(row), "beneficiary_account": raw_ben,
                    "reason": "Paid to the account in use before a change that has no approval on record.",
                    "citations": [make_citation(row), make_citation(logged_changes[0]["row"])],
                })
            continue
        if unapproved is None and (not master_banks or ben in master_banks):
            continue

        mismatch_groups[(effective_vid, cur, ben)].append(
            {
                "row": row,
                "amount": amt,
                "date": pdate,
                "raw_ben": raw_ben,
                "vendor_entry": v_entry,
                "change": unapproved,
            }
        )

    finding_seq = 0
    for (vid, cur, _ben), items in sorted(mismatch_groups.items()):
        v_entry = items[0]["vendor_entry"]
        total_amt = sum((i["amount"] for i in items), Decimal("0"))
        change = next((i["change"] for i in items if i["change"]), None)
        sent = f"{len(items)} payment(s) totaling {cur} {fmt_report_amount(total_amt, cur)} sent to {items[0]['raw_ben']} "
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
                "excess_amount": fmt_report_amount(total_amt, cur),
                "calculation": sent + (
                    f"after a bank change logged on {change['change_date'].isoformat()} from {change['raw_old'] or 'an account not shown'}, "
                    "with no approval on record at the time of payment. Call the supplier on a known number to confirm the account."
                    if change else f"instead of vendor master {v_entry['raw_bank_account']} with no approved change record."
                ),
                "citations": [make_citation(v_entry["row"], "vendor master bank")]
                + ([make_citation(change["row"], "bank change with no approval at the time of payment")] if change else [])
                + [make_citation(i["row"], f"paid to {i['raw_ben']}") for i in items],
                "alternative_explanations": [
                    "Authorized bank update or factoring/trade-receivables/intermediary assignment missing from the exported change log.",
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
                "excess_amount": fmt_report_amount(total_amt, cur),
                "reason": items[0]["reason"],
                "calculation": f"{len(items)} payment(s) totaling {cur} {fmt_report_amount(total_amt, cur)} to vendor {vid} ({items[0]['reason']}).",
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
    for v in all_vendors:
        if v["bank_account"]:
            bank_to_vendors[v["bank_account"]].append(v)
        if v["tax_id"]:
            tax_to_vendors[v["tax_id"]].append(v)

    emp_banks: dict[str, list[dict[str, Any]]] = defaultdict(list)
    emp_pans: dict[str, list[dict[str, Any]]] = defaultdict(list)
    emp_contacts: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for erow in employees or []:
        ebank = normalize_account(erow.get("bank_account") or "")
        if ebank:
            emp_banks[ebank].append(erow)
        if review_jurisdiction_match(erow, "IN", declared=jurisdiction) == "included":
            epan = extract_indian_pan(erow.get("pan")) or extract_indian_pan(erow.get("tax_id"))
            if epan:
                emp_pans[epan].append(erow)
        ephone = _norm_phone(erow.get("phone") or erow.get("mobile") or erow.get("contact_phone") or "")
        if ephone:
            emp_contacts[("phone", ephone)].append(erow)
        eemail = _norm_email(erow.get("email") or erow.get("contact_email") or "")
        if eemail:
            emp_contacts[("email", eemail)].append(erow)
        eaddr = _norm_address(erow.get("address") or erow.get("street_address") or "")
        if eaddr:
            emp_contacts[("address", eaddr)].append(erow)

    seen_vendor_sets: set[tuple[str, ...]] = set()
    fallback_cur = default_currency.strip().upper() if (default_currency and default_currency.strip()) else "UNSPECIFIED"
    for kind_label, mapping in (("bank_account", bank_to_vendors), ("tax_id", tax_to_vendors)):
        for ident, v_list in sorted(mapping.items()):
            distinct_names = {v["norm_name"] for v in v_list if v["norm_name"]}
            if len(v_list) < 2 or len(distinct_names) < 2:
                continue
            vids_tuple = tuple(sorted(v["effective_vendor_id"] for v in v_list))
            if vids_tuple in seen_vendor_sets:
                continue
            seen_vendor_sets.add(vids_tuple)

            # Collect all currencies spent across linked vendors via O(1) per-vendor lookup
            spend_by_cur: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
            for vid in dict.fromkeys(vids_tuple):
                for cur, amt in spend_by_vendor.get(vid, {}).items():
                    spend_by_cur[cur] += amt
            primary_cur = next(iter(sorted(spend_by_cur.keys())), fallback_cur)
            total_spend = spend_by_cur.get(primary_cur)

            shared_fields = [kind_label]
            other_tax = {v["tax_id"] for v in v_list if v["tax_id"]}
            other_bank = {v["bank_account"] for v in v_list if v["bank_account"]}
            if kind_label == "bank_account" and len(other_tax) == 1 and next(iter(other_tax)):
                shared_fields.append("tax_id")
            elif kind_label == "tax_id" and len(other_bank) == 1 and next(iter(other_bank)):
                shared_fields.append("bank_account")

            finding_seq += 1
            shared_finding: dict[str, Any] = {
                "id": f"VND-{finding_seq:03d}",
                "kind": "shared_beneficiary_or_tax_id",
                "status": "corroborated_suspicion" if payments else "unexplained_anomaly",
                "evidence_confidence": "high",
                "vendor_ids": list(vids_tuple),
                "vendor_names": [v["vendor_name"] for v in v_list],
                "shared_fields": shared_fields,
                "currency": primary_cur if total_spend is not None else None,
                "excess_amount": fmt_report_amount(total_spend, primary_cur) if total_spend is not None else None,
                "calculation": (
                    f"Distinct vendor entities {', '.join(vids_tuple)} share {', '.join(shared_fields)}. "
                    + _vendor_spend_summary(primary_cur, total_spend)
                ),
                "citations": [make_citation(v["row"], f"shared {kind_label}={ident}") for v in v_list],
                "alternative_explanations": [
                    "Subsidiary, branch, or DBA/trade-name rebranding under the same legal corporate parent or shared treasury account.",
                    "Factoring firm, payment aggregator, or treasury nodal account shared legitimately by unrelated suppliers.",
                ],
            }
            if len(spend_by_cur) > 1:
                shared_finding["spend_by_currency"] = {c: fmt_report_amount(a, c) for c, a in sorted(spend_by_cur.items())}
            findings.append(shared_finding)

    for b_acct, v_list in sorted(bank_to_vendors.items()):
        if b_acct in emp_banks:
            finding_seq += 1
            emp_rows = emp_banks[b_acct]
            emp_spend_by_cur: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
            for vid in dict.fromkeys(v["effective_vendor_id"] for v in v_list):
                for cur, amt in spend_by_vendor.get(vid, {}).items():
                    emp_spend_by_cur[cur] += amt
            primary_cur = next(iter(sorted(emp_spend_by_cur.keys())), fallback_cur)
            total_spend = emp_spend_by_cur.get(primary_cur)
            emp_bank_finding: dict[str, Any] = {
                "id": f"VND-{finding_seq:03d}",
                "kind": "vendor_employee_bank_overlap",
                "status": "corroborated_suspicion",
                "evidence_confidence": "high",
                "vendor_ids": [v["effective_vendor_id"] for v in v_list],
                "vendor_names": [v["vendor_name"] for v in v_list],
                "bank_account": v_list[0]["raw_bank_account"],
                "currency": primary_cur if total_spend is not None else None,
                "excess_amount": fmt_report_amount(total_spend, primary_cur) if total_spend is not None else None,
                "calculation": (
                    f"Vendor(s) {', '.join(v['effective_vendor_id'] for v in v_list)} share bank account "
                    f"with {len(emp_rows)} employee record(s). " + _vendor_spend_summary(primary_cur, total_spend)
                ),
                "citations": [make_citation(v["row"], "vendor bank") for v in v_list]
                + [make_citation(er, "employee payroll bank") for er in emp_rows],
                "alternative_explanations": [
                    "Authorized employee expense reimbursement vendor record or approved sole-proprietor contractor.",
                ],
            }
            if len(emp_spend_by_cur) > 1:
                emp_bank_finding["spend_by_currency"] = {c: fmt_report_amount(a, c) for c, a in sorted(emp_spend_by_cur.items())}
            findings.append(emp_bank_finding)

    for v in all_vendors:
        matched_fields: list[str] = []
        matched_emp_rows: dict[tuple[Any, Any, str], dict[str, Any]] = {}
        for field_key in ("phone", "email", "address"):
            val = v.get(field_key) or ""
            if val and (field_key, val) in emp_contacts:
                matched_fields.append(field_key)
                for er in emp_contacts[(field_key, val)]:
                    emp_key = (er.get("_source_file"), er.get("_source_row"), record_id_of(er))
                    matched_emp_rows[emp_key] = er
        if not matched_fields:
            continue
        spend_by_cur = dict(spend_by_vendor.get(v["effective_vendor_id"], {}))
        primary_cur = next(iter(sorted(spend_by_cur.keys())), fallback_cur)
        total_spend = spend_by_cur.get(primary_cur)
        emp_list = list(matched_emp_rows.values())
        finding_seq += 1
        emp_contact_finding: dict[str, Any] = {
            "id": f"VND-{finding_seq:03d}",
            "kind": "vendor_employee_contact_overlap",
            "status": "corroborated_suspicion",
            "evidence_confidence": "high" if len(matched_fields) >= 2 else "medium",
            "vendor_ids": [v["effective_vendor_id"]],
            "vendor_names": [v["vendor_name"]],
            "shared_fields": matched_fields,
            "currency": primary_cur if total_spend is not None else None,
            "excess_amount": fmt_report_amount(total_spend, primary_cur) if total_spend is not None else None,
            "calculation": (
                f"Vendor {v['effective_vendor_id']} ({v['vendor_name']}) shares {', '.join(matched_fields)} "
                f"with {len(emp_list)} employee record(s). " + _vendor_spend_summary(primary_cur, total_spend)
            ),
            "citations": [make_citation(v["row"], f"shared {', '.join(matched_fields)}")]
            + [make_citation(er, "employee contact/address") for er in emp_list],
            "alternative_explanations": [
                "Authorized employee expense reimbursement vendor or shared corporate mailroom/registered-office address.",
                "Related-party supplier disclosed in board/audit register.",
            ],
        }
        if len(spend_by_cur) > 1:
            emp_contact_finding["spend_by_currency"] = {c: fmt_report_amount(a, c) for c, a in sorted(spend_by_cur.items())}
        findings.append(emp_contact_finding)

    for v in all_vendors:
        v_pan = v.get("pan") or ""
        if v_pan and v_pan in emp_pans:
            pan_emps = emp_pans[v_pan]
            spend_by_cur = dict(spend_by_vendor.get(v["effective_vendor_id"], {}))
            primary_cur = next(iter(sorted(spend_by_cur.keys())), fallback_cur)
            total_spend = spend_by_cur.get(primary_cur)
            finding_seq += 1
            entity_type = indian_pan_entity_type(v_pan) or "Unknown"
            emp_pan_finding: dict[str, Any] = {
                "id": f"VND-{finding_seq:03d}",
                "kind": "vendor_employee_pan_overlap",
                "status": "corroborated_suspicion",
                "evidence_confidence": "high",
                "vendor_ids": [v["effective_vendor_id"]],
                "vendor_names": [v["vendor_name"]],
                "shared_pan": v_pan,
                "pan_entity_type": entity_type,
                "currency": primary_cur if total_spend is not None else None,
                "excess_amount": fmt_report_amount(total_spend, primary_cur) if total_spend is not None else None,
                "calculation": (
                    f"Vendor {v['effective_vendor_id']} ({v['vendor_name']}) shares 10-char PAN {v_pan} "
                    f"(PAN entity: {entity_type}; direct or embedded in GSTIN) with {len(pan_emps)} employee record(s). "
                    + _vendor_spend_summary(primary_cur, total_spend)
                ),
                "citations": [make_citation(v["row"], f"vendor PAN={v_pan}")]
                + [make_citation(er, f"employee PAN={v_pan}") for er in pan_emps],
                "alternative_explanations": [
                    "Approved sole-proprietor contractor who also appears in HR/payroll master or employee reimbursement vendor list.",
                    "Proprietorship vendor belonging to an employee relative omitted from related-party disclosures.",
                ],
            }
            if len(spend_by_cur) > 1:
                emp_pan_finding["spend_by_currency"] = {c: fmt_report_amount(a, c) for c, a in sorted(spend_by_cur.items())}
            findings.append(emp_pan_finding)

    # Check Indian IFSC syntax when populated in vendor master (RBI 11-char format: AAAA0XXXXXX)
    seen_bad_ifsc: set[tuple[str, str]] = set()
    for v_entry in all_vendors:
        raw_ifsc = v_entry.get("ifsc") or ""
        if raw_ifsc and not is_valid_indian_ifsc(raw_ifsc):
            ikey = (v_entry["effective_vendor_id"], raw_ifsc)
            if ikey in seen_bad_ifsc:
                continue
            seen_bad_ifsc.add(ikey)
            spend_by_cur = dict(spend_by_vendor.get(v_entry["effective_vendor_id"], {}))
            primary_cur = min(spend_by_cur, default="")
            finding_seq += 1
            findings.append(
                {
                    "id": f"VND-{finding_seq:03d}",
                    "kind": "invalid_vendor_ifsc",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "vendor_id": v_entry["vendor_id"] or v_entry["effective_vendor_id"],
                    "vendor_name": v_entry["vendor_name"],
                    "ifsc": raw_ifsc,
                    "currency": primary_cur or None,
                    "excess_amount": fmt_report_amount(spend_by_cur[primary_cur], primary_cur) if primary_cur in spend_by_cur else None,
                    "calculation": (
                        f"Vendor '{v_entry['vendor_name'] or v_entry['effective_vendor_id']}' lists IFSC '{raw_ifsc}' "
                        "which violates the 11-character RBI Indian IFSC format (4 letters + '0' + 6 alphanumeric chars)."
                    ),
                    "citations": [make_citation(v_entry["row"], f"ifsc={raw_ifsc}")],
                    "alternative_explanations": [
                        "Typo swapping digit '0' and letter 'O' in master onboarding form, or overseas SWIFT/BIC entered into IFSC field for an international vendor.",
                    ],
                }
            )

    # Flag payouts routed to changed bank accounts with SoD / maker=checker actor overlap
    for (vid, cur, _ben), items in sorted(sod_change_groups.items()):
        v_entry = items[0]["vendor_entry"]
        ch = items[0]["change"]
        total_amt = sum((i["amount"] for i in items), Decimal("0"))
        finding_seq += 1
        findings.append(
            {
                "id": f"VND-{finding_seq:03d}",
                "kind": "self_approved_bank_change_payout",
                "status": "corroborated_suspicion",
                "evidence_confidence": "high",
                "vendor_id": vid,
                "vendor_name": v_entry["vendor_name"],
                "payment_beneficiary_account": items[0]["raw_ben"],
                "currency": cur,
                "excess_amount": fmt_report_amount(total_amt, cur),
                "calculation": (
                    f"{len(items)} payment(s) totaling {cur} {fmt_report_amount(total_amt, cur)} routed to changed beneficiary account "
                    f"{items[0]['raw_ben']} after bank-change entry with SoD actor conflict ({items[0]['reason']})."
                ),
                "citations": [make_citation(ch["row"], f"change date={ch['change_date'].isoformat()}")]
                + [make_citation(i["row"], f"paid to {i['raw_ben']}") for i in items],
                "alternative_explanations": [
                    "Small finance team where CFO/controller both initiates master-data updates and approves treasury payouts under single login.",
                    "Dual authorization documented in signed email/ticket outside ERP audit columns.",
                ],
            }
        )

    # Check GSTIN[2:12] vs explicit vendor PAN consistency
    seen_gstin_pan: set[tuple[str, str, str]] = set()
    for v_entry in all_vendors:
        g = v_entry.get("gstin") or ""
        p = v_entry.get("explicit_pan") or ""
        if g and p and g[2:12] != p:
            gp_key = (v_entry["effective_vendor_id"], g, p)
            if gp_key in seen_gstin_pan:
                continue
            seen_gstin_pan.add(gp_key)
            spend_by_cur = dict(spend_by_vendor.get(v_entry["effective_vendor_id"], {}))
            primary_cur = min(spend_by_cur, default="")
            finding_seq += 1
            findings.append(
                {
                    "id": f"VND-{finding_seq:03d}",
                    "kind": "vendor_gstin_pan_mismatch",
                    "status": "verified_discrepancy",
                    "evidence_confidence": "high",
                    "vendor_id": v_entry["vendor_id"] or v_entry["effective_vendor_id"],
                    "vendor_name": v_entry["vendor_name"],
                    "gstin": g,
                    "pan": p,
                    "gstin_embedded_pan": g[2:12],
                    "currency": primary_cur or None,
                    "excess_amount": fmt_report_amount(spend_by_cur[primary_cur], primary_cur) if primary_cur in spend_by_cur else None,
                    "calculation": (
                        f"Vendor '{v_entry['vendor_name'] or v_entry['effective_vendor_id']}' lists GSTIN '{g}' (embedded PAN '{g[2:12]}') "
                        f"which conflicts with vendor PAN '{p}'."
                    ),
                    "citations": [make_citation(v_entry["row"], f"gstin={g}, pan={p}")],
                    "alternative_explanations": [
                        "Data-entry mismatch during vendor onboarding or proprietor billing under personal PAN vs entity GSTIN.",
                    ],
                }
            )

    # Check bank-account ping-pong cycles (A -> B -> A within <= 30 days)
    seen_ping_pong: set[tuple[str, str, str, date, date]] = set()
    for eff_vid, ch_list in sorted(all_bank_changes.items()):
        for idx in range(len(ch_list) - 1):
            ch1 = ch_list[idx]
            ch2 = ch_list[idx + 1]
            acc_a = ch1["old_val"]
            acc_b = ch1["new_val"]
            if not acc_a or not acc_b or acc_a == acc_b:
                continue
            if ch2["old_val"] != acc_b or ch2["new_val"] != acc_a:
                continue
            span_days = (ch2["change_date"] - ch1["change_date"]).days
            if not (0 <= span_days <= 30):
                continue
            sig = (eff_vid, acc_a, acc_b, ch1["change_date"], ch2["change_date"])
            if sig in seen_ping_pong:
                continue
            seen_ping_pong.add(sig)

            temp_pays = [
                p
                for p in valid_payments_by_vid.get(eff_vid, [])
                if ch1["change_date"] <= p["date"] <= ch2["change_date"] and p["ben"] == acc_b
            ]
            ping_spend_by_cur: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
            for p in temp_pays:
                ping_spend_by_cur[p["currency"]] += p["amount"]
            ping_cur = next(iter(sorted(ping_spend_by_cur.keys())), None) if len(ping_spend_by_cur) == 1 else None
            diverted_amt = ping_spend_by_cur[ping_cur] if ping_cur else None
            v_master = by_id.get(ch1["vendor_id"])
            disp_vname = (
                (v_master["vendor_name"] if v_master else "")
                or ch1["vendor_name"]
                or (temp_pays[0]["vendor_name"] if temp_pays else "")
            )
            cits = [
                make_citation(ch1["row"], f"change {ch1['raw_old']}->{ch1['raw_new']} on {ch1['change_date'].isoformat()}"),
                make_citation(ch2["row"], f"revert {ch2['raw_old']}->{ch2['raw_new']} on {ch2['change_date'].isoformat()}"),
            ] + [make_citation(p["row"], f"paid {p['currency']} {fmt_report_amount(p['amount'], p['currency'])} to temp {p['raw_ben']}") for p in temp_pays]

            payout_summary = (
                f" with {len(temp_pays)} payout(s) totaling {ping_cur} {fmt_report_amount(diverted_amt, ping_cur or '')} routed to temporary account '{ch1['raw_new']}'"
                if diverted_amt is not None
                else (
                    f" with {len(temp_pays)} payout(s) routed to temporary account '{ch1['raw_new']}'"
                    if temp_pays
                    else " with no observed disbursements during the reversal window"
                )
            )
            finding_seq += 1
            pp_finding: dict[str, Any] = {
                "id": f"VND-{finding_seq:03d}",
                "kind": "vendor_bank_account_ping_pong",
                "status": "corroborated_suspicion",
                "evidence_confidence": "high" if temp_pays else "medium",
                "vendor_id": (v_master["vendor_id"] if v_master else "") or ch1["vendor_id"] or eff_vid,
                "vendor_name": disp_vname,
                "original_account": ch1["raw_old"] or acc_a,
                "temporary_account": ch1["raw_new"] or acc_b,
                "change_date": ch1["change_date"].isoformat(),
                "revert_date": ch2["change_date"].isoformat(),
                "window_days": span_days,
                "payout_ids_to_temp_account": [p["id"] for p in temp_pays],
                "approved_by_change": ch1["approved_by"],
                "approved_by_revert": ch2["approved_by"],
                "currency": ping_cur,
                "excess_amount": fmt_report_amount(diverted_amt, ping_cur or "") if diverted_amt is not None else None,
                "calculation": (
                    f"Vendor '{disp_vname or eff_vid}' bank account switched '{ch1['raw_old']}' -> '{ch1['raw_new']}' "
                    f"on {ch1['change_date'].isoformat()} and reverted back to '{ch2['raw_new']}' {span_days}d later "
                    f"on {ch2['change_date'].isoformat()}{payout_summary}."
                ),
                "citations": cits,
                "alternative_explanations": [
                    "Temporary escrow or alternate bank mandate used during a short vendor bank freeze, reverted once primary account resumed.",
                    "Mistaken master-data update caught and rolled back after confirmation (verify whether payouts hit the intended supplier).",
                ],
                "recommended_corroboration": [
                    "Verify the beneficiary and bank references for payouts during the temporary change window.",
                    "Perform out-of-band callback verification using pre-change registered supplier telephone numbers and inspect ERP user/IP audit trail.",
                ],
            }
            if len(ping_spend_by_cur) > 1:
                pp_finding["spend_by_currency"] = {c: fmt_report_amount(a, c) for c, a in sorted(ping_spend_by_cur.items())}
            findings.append(pp_finding)

    if not payments:
        coverage.append({
            "kind": "vendor_payments_missing",
            "detail": "No payment rows supplied. Vendor records can be screened. Checking who was paid requires bank or payout records.",
        })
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
            "approved_changes_matched": sum(1 for item in lookalikes if item["kind"] == "approved_bank_change"),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
