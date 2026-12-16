"""Completeness, sequence gap, missing operational proof, and threshold-splitting checks."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from finmath import (
    detect_prompt_injection_markers,
    fmt_report_amount,
    is_credit_or_reversal,
    is_valid_indian_gstin,
    make_check_result,
    make_citation,
    normalize_actor,
    normalize_id,
    normalize_name,
    parse_date,
    parse_decimal,
    parse_optional_date,
    record_id_of,
    resolve_currency,
    vendor_key,
)
from jurisdictions import review_jurisdiction_match

def _norm_actor(raw: Any) -> str:
    return normalize_actor(raw)


def _same_actor(maker: Any, checker: Any) -> bool:
    m = _norm_actor(maker)
    c = _norm_actor(checker)
    if not m or not c:
        return False
    if m == c:
        return True
    m_local = m.split("@", 1)[0]
    c_local = c.split("@", 1)[0]
    # Only equate email local-part vs display name when multi-token (e.g. "rajesh.sharma@..." vs "Rajesh Sharma")
    return (" " in m_local) and m_local == c_local


def _splitting_entity_key(row: dict[str, Any], jurisdiction: str) -> tuple[str, str]:
    """Returns (entity_key, display_label). Uses 10-character PAN if present, else vendor_key."""
    if review_jurisdiction_match(row, "IN", declared=jurisdiction) != "included":
        return vendor_key(row), ""
    raw_pan = str(
        row.get("pan")
        or row.get("supplier_pan")
        or row.get("vendor_pan")
        or row.get("tax_id")
        or ""
    ).strip().upper()
    if (
        len(raw_pan) == 10
        and raw_pan[:5].isalpha()
        and raw_pan[5:9].isdigit()
        and raw_pan[9].isalpha()
    ):
        return f"PAN:{raw_pan}", f"PAN {raw_pan}"
    raw_gstin = str(
        row.get("gstin")
        or row.get("supplier_gstin")
        or row.get("ctin")
        or ""
    ).strip().upper()
    if len(raw_gstin) == 15 and is_valid_indian_gstin(raw_gstin, verify_checksum=False):
        pan_sub = raw_gstin[2:12]
        return f"PAN:{pan_sub}", f"PAN {pan_sub}"
    return vendor_key(row), ""


def _try_parse_opt_date(raw: Any, fmt: str) -> date | None:
    return parse_optional_date(raw, field_name="entry_date", fmt=fmt)

_SEQ_RE = re.compile(r"^(.*?)(\d+)$")
_NON_GOODS_GRN_CATEGORIES = {
    "lease",
    "rent",
    "utility",
    "utilities",
    "petty_cash",
    "credit_note",
    "tax",
    "subscription",
    "service",
    "services",
    "consulting",
    "software",
    "saas",
    "freight",
    "maintenance",
    "professional_fees",
}
_NON_AP_SPLIT_CATEGORIES = {"lease", "rent", "utility", "utilities", "petty_cash", "credit_note", "tax", "subscription"}


def _month_range(start: date, end: date) -> list[str]:
    months: list[str] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


def _sequence_gaps(
    rows: list[dict[str, Any]],
    table_name: str,
    id_fields: tuple[str, ...],
    coverage_out: list[dict[str, Any]],
    missing_months: list[str],
    date_format: str,
) -> list[dict[str, Any]]:
    by_prefix: dict[str, list[tuple[int, str, dict[str, Any]]]] = defaultdict(list)
    for row in rows:
        doc_id = ""
        for f in id_fields:
            val = str(row.get(f) or "").strip()
            if val:
                doc_id = val
                break
        if not doc_id:
            continue
        m = _SEQ_RE.match(doc_id)
        if not m:
            continue
        prefix, num_str = m.groups()
        by_prefix[prefix].append((int(num_str), doc_id, row))

    gaps: list[dict[str, Any]] = []
    for prefix, entries in sorted(by_prefix.items()):
        unique_nums = sorted({e[0] for e in entries})
        if len(unique_nums) < 5:
            continue
        span = unique_nums[-1] - unique_nums[0] + 1
        if span > len(unique_nums) * 3:
            coverage_out.append(
                    {
                        "kind": "sequence_gap_span_too_sparse",
                        "table": table_name,
                        "prefix": prefix,
                        "unique_ids": len(unique_nums),
                        "span": span,
                        "detail": (
                            f"ID sequence for `{table_name}` prefix {prefix or '(numeric)'!r} has span={span} "
                            f"for only {len(unique_nums)} unique ID(s) (>3x ratio); sequence-gap check skipped as sparse/non-contiguous."
                        ),
                    }
            )
            continue
        by_num = {num: (doc_id, row) for num, doc_id, row in entries}
        dates_by_num: dict[int, date] = {}
        if missing_months and len(entries) == len(unique_nums):
            for num in unique_nums:
                observed = _try_parse_opt_date(by_num[num][1].get("date"), date_format)
                if observed is not None:
                    dates_by_num[num] = observed
        monotone = len(dates_by_num) == len(unique_nums) and list(dates_by_num.values()) == sorted(dates_by_num.values())
        for idx, next_n in enumerate(unique_nums[1:]):
            prev_n = unique_nums[idx]
            if next_n - prev_n == 1:
                continue
            prev_id, prev_row = by_num[prev_n]
            next_id, next_row = by_num[next_n]
            width = len(prev_id) - len(prefix)
            gap = {
                "table": table_name,
                "prefix": prefix,
                "missing_ids": [f"{prefix}{n:0{width}d}" for n in range(prev_n + 1, min(next_n, prev_n + 21))],
                "missing_count": next_n - prev_n - 1,
                "citations": [
                    make_citation(prev_row, f"preceding {prev_id}"),
                    make_citation(next_row, f"following {next_id}"),
                ],
            }
            if missing_months:
                if monotone:
                    start_month = dates_by_num[prev_n].strftime("%Y-%m")
                    end_month = dates_by_num[next_n].strftime("%Y-%m")
                    unobserved = [month for month in missing_months if start_month <= month <= end_month]
                else:
                    unobserved = missing_months
                if unobserved:
                    reason = (
                        "The numbering gap crosses an unobserved month."
                        if monotone else "Document dates do not establish the order of this sequence in the partial export."
                    )
                    coverage_out.append({
                        **gap, "kind": "sequence_gap_incomplete_period", "missing_months": unobserved,
                        "detail": f"{table_name}: {reason} Obtain the complete period before assessing the numbering gap.",
                    })
                    continue
            gaps.append(gap)
    return gaps


def _resolve_category_role(
    row: dict[str, Any],
    cat: str,
    rtype: str,
    coa_roles: dict[str, str] | None,
) -> str:
    for rfld in ("category_role", "account_role", "role"):
        val = str(row.get(rfld) or "").strip().lower().replace(" ", "_").replace("-", "_")
        if val:
            return val
    if coa_roles:
        for raw_label in (cat, rtype):
            norm = normalize_name(raw_label)
            if norm and norm in coa_roles:
                return str(coa_roles[norm]).strip().lower().replace(" ", "_").replace("-", "_")
    return ""


def check_completeness_and_controls(
    *,
    invoices: list[dict[str, Any]] | None = None,
    payments: list[dict[str, Any]] | None = None,
    purchase_orders: list[dict[str, Any]] | None = None,
    goods_receipts: list[dict[str, Any]] | None = None,
    coa_roles: dict[str, str] | None = None,
    approval_threshold: Decimal | None = None,
    split_window_days: int = 7,
    split_lower_ratio: Decimal = Decimal("0.45"),
    expected_start: str | None = None,
    expected_end: str | None = None,
    default_currency: str | None = None,
    date_format: str = "%Y-%m-%d",
    jurisdiction: str = "",
) -> dict[str, Any]:
    """Check sequence gaps, missing calendar periods, missing GRN delivery proof, and split approvals."""
    norm_coa_roles = (
        {normalize_name(k): str(v).strip().lower().replace(" ", "_").replace("-", "_") for k, v in coa_roles.items()}
        if coa_roles
        else None
    )
    all_tables = [t for t in (invoices, payments, purchase_orders, goods_receipts) if t]
    warnings = [w for tbl in all_tables for w in detect_prompt_injection_markers(tbl)]
    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    finding_seq = 0

    # 1. Establish calendar coverage before interpreting document numbering.
    seq_checks = (
        ("invoices", invoices, ("invoice_no", "invoice_id")),
        ("payments", payments, ("payment_id",)),
        ("purchase_orders", purchase_orders, ("po_id",)),
        ("goods_receipts", goods_receipts, ("grn_id",)),
    )
    missing_by_table: dict[str, list[str]] = {}
    if expected_start and expected_end:
        start_d = parse_date(expected_start, field_name="expected_start", fmt=date_format)
        end_d = parse_date(expected_end, field_name="expected_end", fmt=date_format)
        expected_months = _month_range(start_d, end_d)
        for tname, rows, _ in seq_checks:
            if rows is None:
                continue
            seen_months = {
                parse_date(r.get("date"), field_name=f"{tname}.date", fmt=date_format).strftime("%Y-%m")
                for r in rows
                if str(r.get("date") or "").strip()
            }
            missing_months = [month for month in expected_months if month not in seen_months]
            if missing_months:
                missing_by_table[tname] = missing_months
                coverage.append({
                    "kind": "missing_period_records",
                    "table": tname,
                    "missing_months": missing_months,
                    "detail": f"Table `{tname}` has zero records in expected month(s): {', '.join(missing_months)}.",
                })

    # 2. Sequence gaps across supplied document tables
    for tname, rows, id_fields in seq_checks:
        if not rows:
            continue
        for gap in _sequence_gaps(rows, tname, id_fields, coverage, missing_by_table.get(tname, []), date_format):
            finding_seq += 1
            findings.append(
                {
                    "id": f"CMP-{finding_seq:03d}",
                    "kind": "document_sequence_gap",
                    "status": "unexplained_anomaly",
                    "evidence_confidence": "medium",
                    "table": gap["table"],
                    "missing_ids": gap["missing_ids"],
                    "missing_count": gap["missing_count"],
                    "calculation": (
                        f"{gap['missing_count']} missing ID(s) in `{gap['table']}` sequence "
                        f"({', '.join(gap['missing_ids'][:5])})."
                    ),
                    "citations": gap["citations"],
                    "alternative_explanations": [
                        "Voided, cancelled, or draft documents excluded from the standard export.",
                        "Transactions dated outside the exported period window.",
                    ],
                }
            )

    # 3. Independent delivery proof check (invoices vs goods_receipts)
    if goods_receipts is None:
        coverage.append(
            {
                "kind": "no_independent_operational_records",
                "detail": "No goods_receipts / delivery logs supplied; physical receipt cannot be independently verified.",
            }
        )
    elif invoices is not None:
        unclear_delivery = []
        grn_po_ids: dict[str, set[str]] = defaultdict(set)
        grn_inv_ids: dict[str, set[str]] = defaultdict(set)
        for r in goods_receipts:
            qty_raw = r.get("received_qty") if r.get("received_qty") not in (None, "") else r.get("qty")
            if (
                qty_raw is not None
                and str(qty_raw).strip() != ""
                and parse_decimal(qty_raw, field_name="grn.received_qty") <= Decimal("0")
            ):
                continue
            p_id = normalize_id(r.get("po_id") or "")
            i_id = normalize_id(r.get("invoice_id") or "")
            if p_id and not i_id:
                grn_po_ids[p_id].add(vendor_key(r))
            if i_id:
                grn_inv_ids[i_id].add(vendor_key(r))
        invoice_po_vendors: dict[str, set[str]] = defaultdict(set)
        invoice_ref_vendors: dict[str, set[str]] = defaultdict(set)
        for invoice in invoices:
            vkey = vendor_key(invoice)
            if vkey != "UNKNOWN":
                invoice_po_vendors[normalize_id(invoice.get("po_id") or "")].add(vkey)
                invoice_ref_vendors[normalize_id(invoice.get("invoice_id") or invoice.get("invoice_no") or "")].add(vkey)

        def matches_delivery(ref: str, vkey: str, receipts: dict[str, set[str]], invoice_vendors: dict[str, set[str]]) -> bool:
            owners = receipts.get(ref, set())
            if vkey != "UNKNOWN" and vkey in owners:
                return True
            known = (owners - {"UNKNOWN"}) | invoice_vendors.get(ref, set())
            return bool(owners) and len(known) <= 1 and (
                vkey == "UNKNOWN" or ("UNKNOWN" in owners and known <= {vkey})
            )
        for row in invoices:
            amt = parse_decimal(row.get("amount"), field_name="invoice.amount")
            rtype = str(row.get("record_type") or "").strip().lower()
            cat = str(row.get("category") or "").strip().lower()
            if amt <= Decimal("0") or is_credit_or_reversal(row, amt):
                continue
            crole = _resolve_category_role(row, cat, rtype, norm_coa_roles)
            if crole in {"non_goods", "service", "intangible", "lease", "rent", "utility", "subscription"}:
                continue
            if crole != "goods" and (rtype in _NON_GOODS_GRN_CATEGORIES or cat in _NON_GOODS_GRN_CATEGORIES):
                unclear_delivery.append(row)
                continue
            po_norm = normalize_id(row.get("po_id") or "")
            inv_norm = normalize_id(row.get("invoice_id") or row.get("invoice_no") or "")
            requires_delivery = bool(po_norm) or cat == "goods" or crole == "goods"
            if not requires_delivery:
                continue
            vkey = vendor_key(row)
            if matches_delivery(po_norm, vkey, grn_po_ids, invoice_po_vendors) or matches_delivery(inv_norm, vkey, grn_inv_ids, invoice_ref_vendors):
                continue
            finding_seq += 1
            cur = resolve_currency(row, default_currency)
            findings.append(
                {
                    "id": f"CMP-{finding_seq:03d}",
                    "kind": "missing_independent_delivery_proof",
                    "status": "insufficient_evidence",
                    "evidence_confidence": "low",
                    "invoice_id": record_id_of(row),
                    "po_id": str(row.get("po_id") or ""),
                    "vendor_key": vendor_key(row),
                    "vendor_name": str(row.get("vendor_name") or "").strip(),
                    "currency": cur,
                    "invoice_amount": fmt_report_amount(amt, cur),
                    "calculation": (
                        f"PO-backed invoice {record_id_of(row)} ({cur} {fmt_report_amount(amt, cur)}, PO {row.get('po_id')}) "
                        "has no matching goods receipt in the supplied records."
                    ),
                    "citations": [make_citation(row, f"no GRN for PO {row.get('po_id')}")],
                    "alternative_explanations": [
                        "Service/intangible milestone or direct drop-shipment bypassed warehouse GRN entry.",
                        "Receiving log was entered in a separate system or delayed past period cutoff.",
                    ],
                    "missing_evidence": ["Ask Receiving or the service owner for the receipt or acceptance linked to this invoice."],
                }
            )

        if unclear_delivery:
            coverage.append({
                "kind": "delivery_basis_unconfirmed", "count": len(unclear_delivery),
                "detail": "Confirm whether these purchases require a goods receipt or service acceptance. "
                          "A category label alone cannot settle the delivery check.",
                "citations": [make_citation(row, "Confirm delivery basis") for row in unclear_delivery[:5]],
            })

    # 4. Approval threshold splitting
    if approval_threshold is not None:
        thresh = parse_decimal(approval_threshold, field_name="approval_threshold")
        lower_bound = thresh * split_lower_ratio
        source_rows = invoices if invoices is not None else (purchase_orders or [])
        by_vc: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        unclear_approval = []

        for row in source_rows:
            amt = parse_decimal(row.get("amount"), field_name="amount")
            cat = str(row.get("category") or "").strip().lower()
            if amt <= Decimal("0") or is_credit_or_reversal(row, amt):
                continue
            crole = _resolve_category_role(row, cat, str(row.get("record_type") or "").strip().lower(), norm_coa_roles)
            if crole in {"non_ap_split", "lease", "rent", "utility", "subscription", "tax"}:
                continue
            if crole != "ap_split" and cat in _NON_AP_SPLIT_CATEGORIES:
                if lower_bound <= amt < thresh:
                    unclear_approval.append(row)
                continue
            if lower_bound <= amt < thresh:
                dt = parse_date(row.get("date"), field_name="date", fmt=date_format)
                cur = resolve_currency(row, default_currency)
                doc_id = normalize_id(
                    row.get("invoice_no") or row.get("invoice_id") or row.get("po_id") or row.get("record_id") or ""
                )
                ekey, elabel = _splitting_entity_key(row, jurisdiction)
                by_vc[(ekey, cur)].append(
                    {
                        "row": row,
                        "id": record_id_of(row),
                        "doc_id": doc_id,
                        "date": dt,
                        "amount": amt,
                        "currency": cur,
                        "vendor_name": str(row.get("vendor_name") or "").strip(),
                        "entity_label": elabel,
                    }
                )

        if unclear_approval:
            coverage.append({
                "kind": "approval_basis_unconfirmed", "count": len(unclear_approval),
                "detail": "Confirm whether the approval limit covers these categories before ruling out a split.",
                "citations": [make_citation(row, "Confirm approval basis") for row in unclear_approval[:5]],
            })
        for (vkey, cur), items in sorted(by_vc.items()):
            items.sort(key=lambda x: (x["date"], x["id"]))
            i = 0
            while i < len(items):
                window = [items[i]]
                j = i + 1
                while j < len(items) and (items[j]["date"] - items[i]["date"]).days <= split_window_days:
                    window.append(items[j])
                    j += 1
                if len(window) >= 2:
                    distinct_doc_ids = {w["doc_id"] for w in window if w["doc_id"]}
                    if all(w["doc_id"] for w in window) and len(distinct_doc_ids) == 1:
                        i += 1
                        continue
                    # Do not misclassify an identical-amount alpha-suffix duplicate (e.g. INV-8820 / INV-8820A) as split approvals,
                    # without suppressing numeric extensions like INV-1 / INV-10.
                    distinct_amounts = {w["amount"] for w in window}
                    if len(window) == 2 and len(distinct_amounts) == 1:
                        id_a = normalize_id(window[0]["id"])
                        id_b = normalize_id(window[1]["id"])
                        is_alpha_variant = False
                        if id_a and id_b:
                            shorter, longer = (id_a, id_b) if len(id_a) <= len(id_b) else (id_b, id_a)
                            if longer.startswith(shorter) and len(longer) > len(shorter):
                                tail = longer[len(shorter):]
                                is_alpha_variant = not tail.isdigit()
                        if is_alpha_variant:
                            i += 1
                            continue
                    total_amt = sum((w["amount"] for w in window), Decimal("0"))
                    if total_amt >= thresh:
                        finding_seq += 1
                        diff_over = total_amt - thresh
                        thresh_clause = (
                            f"exceeding threshold by {fmt_report_amount(diff_over, cur)}"
                            if diff_over > Decimal("0")
                            else f"reaching approval threshold of {fmt_report_amount(thresh, cur)}"
                        )
                        vnames = sorted({w["vendor_name"] for w in window if w["vendor_name"]})
                        vname_disp = " / ".join(vnames) if vnames else window[0]["vendor_name"]
                        pan_note = (
                            f" (linked across sister concerns via {window[0]['entity_label']})"
                            if window[0].get("entity_label") and len(vnames) > 1
                            else ""
                        )
                        findings.append(
                            {
                                "id": f"CMP-{finding_seq:03d}",
                                "kind": "possible_approval_threshold_splitting",
                                "status": "corroborated_suspicion",
                                "evidence_confidence": "medium",
                                "vendor_key": vkey,
                                "vendor_name": vname_disp,
                                "currency": cur,
                                "record_ids": [w["id"] for w in window],
                                "threshold": fmt_report_amount(thresh, cur),
                                "combined_amount": fmt_report_amount(total_amt, cur),
                                "excess_amount": fmt_report_amount(total_amt, cur),
                                "calculation": (
                                    f"{len(window)} documents in {split_window_days} days each under {cur} {fmt_report_amount(thresh, cur)} "
                                    f"sum to {cur} {fmt_report_amount(total_amt, cur)} ({thresh_clause}){pan_note}."
                                ),
                                "citations": [
                                    make_citation(w["row"], f"{cur} {fmt_report_amount(w['amount'], cur)} on {w['date'].isoformat()}")
                                    for w in window
                                ],
                                "alternative_explanations": [
                                    "Genuine separate urgent operational requests arriving within the same week.",
                                    "Phased project work naturally billed below threshold per milestone.",
                                ],
                            }
                        )
                        i = j
                        continue
                i += 1

    # 5. Segregation of Duties (SoD): creator/requester == approver on operational records
    sod_seen: set[tuple[str, str, str, str]] = set()
    for tbl_name, tbl in (("invoices", invoices), ("payments", payments), ("purchase_orders", purchase_orders)):
        if not tbl:
            continue
        for row_idx, row in enumerate(tbl, start=1):
            maker = (
                row.get("created_by")
                or row.get("entered_by")
                or row.get("maker")
                or row.get("requested_by")
                or row.get("prepared_by")
            )
            checker = (
                row.get("approved_by")
                or row.get("checker")
                or row.get("authorized_by")
                or row.get("authorizer")
            )
            if not _same_actor(maker, checker):
                continue
            rid = record_id_of(row)
            explicit_doc_id = normalize_id(
                row.get("record_id")
                or row.get("invoice_id")
                or row.get("payment_id")
                or row.get("po_id")
                or row.get("invoice_no")
                or ""
            )
            dedup_key = explicit_doc_id if explicit_doc_id else f"__ROW_{row_idx}"
            skey = (tbl_name, dedup_key, _norm_actor(maker), _norm_actor(checker))
            if skey in sod_seen:
                continue
            sod_seen.add(skey)
            amt = parse_decimal(row.get("amount"), field_name=f"{tbl_name}.amount") if row.get("amount") not in (None, "") else Decimal("0")
            cur = resolve_currency(row, default_currency)
            finding_seq += 1
            findings.append(
                {
                    "id": f"CMP-{finding_seq:03d}",
                    "kind": "self_approved_transaction_sod",
                    "status": "corroborated_suspicion",
                    "evidence_confidence": "high",
                    "table": tbl_name,
                    "record_id": rid,
                    "actor": str(maker).strip(),
                    "approver": str(checker).strip(),
                    "currency": cur,
                    "excess_amount": fmt_report_amount(abs(amt), cur) if amt != Decimal("0") else None,
                    "calculation": (
                        f"Segregation of Duties violation in {tbl_name} record {rid}: "
                        f"maker '{str(maker).strip()}' matches approver '{str(checker).strip()}'"
                        + (f" ({cur} {fmt_report_amount(abs(amt), cur)})." if amt != Decimal("0") else ".")
                    ),
                    "citations": [make_citation(row, f"maker={maker}, approver={checker}")],
                    "alternative_explanations": [
                        "Pre-approved low-value auto-approval policy or small founder-led team operating without dual control.",
                    ],
                }
            )

    # 6. Backdated entry anomaly (posting/entry date > 30 days after document date)
    for tbl_name, tbl in (("invoices", invoices), ("payments", payments), ("purchase_orders", purchase_orders)):
        if not tbl:
            continue
        for row in tbl:
            doc_dt = _try_parse_opt_date(row.get("date"), date_format)
            post_raw = (
                row.get("entry_date")
                or row.get("posted_date")
                or row.get("posting_date")
                or row.get("created_date")
                or row.get("created_at")
            )
            post_dt = _try_parse_opt_date(post_raw, date_format)
            if doc_dt is None or post_dt is None:
                continue
            lag_days = (post_dt - doc_dt).days
            if lag_days <= 30:
                continue
            rid = record_id_of(row)
            amt = parse_decimal(row.get("amount"), field_name=f"{tbl_name}.amount") if row.get("amount") not in (None, "") else Decimal("0")
            cur = resolve_currency(row, default_currency)
            cross_month = (post_dt.year, post_dt.month) != (doc_dt.year, doc_dt.month)
            finding_seq += 1
            findings.append(
                {
                    "id": f"CMP-{finding_seq:03d}",
                    "kind": "backdated_entry_anomaly",
                    "status": "corroborated_suspicion" if (lag_days > 45 or cross_month) else "unexplained_anomaly",
                    "evidence_confidence": "high" if lag_days > 45 else "medium",
                    "table": tbl_name,
                    "record_id": rid,
                    "document_date": doc_dt.isoformat(),
                    "entry_date": post_dt.isoformat(),
                    "lag_days": lag_days,
                    "currency": cur,
                    "excess_amount": fmt_report_amount(abs(amt), cur) if amt != Decimal("0") else None,
                    "calculation": (
                        f"Document {rid} in {tbl_name} dated {doc_dt.isoformat()} was posted {lag_days} days later "
                        f"on {post_dt.isoformat()} (>30-day backdating threshold)."
                    ),
                    "citations": [make_citation(row, f"doc={doc_dt.isoformat()}, posted={post_dt.isoformat()}, lag={lag_days}d")],
                    "alternative_explanations": [
                        "Delayed vendor invoice receipt posted after period review or approved catch-up accrual adjustment.",
                    ],
                }
            )

    return make_check_result(
        check_name="completeness",
        parameters={
            "approval_threshold": fmt_report_amount(approval_threshold, default_currency or "") if approval_threshold is not None else None,
            "split_window_days": split_window_days,
            "split_lower_ratio": str(split_lower_ratio),
            "expected_start": expected_start,
            "expected_end": expected_end,
            "default_currency": default_currency,
            "date_format": date_format,
        },
        input_summary={
            "invoices": len(invoices) if invoices is not None else None,
            "payments": len(payments) if payments is not None else None,
            "purchase_orders": len(purchase_orders) if purchase_orders is not None else None,
            "goods_receipts": len(goods_receipts) if goods_receipts is not None else None,
            "coverage_limitations_count": len(coverage),
        },
        findings=findings,
        lookalikes_filtered=lookalikes,
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
