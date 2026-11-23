#!/usr/bin/env python3
"""Consolidate, deduplicate, rank, and persist FinDet verification check outputs.

Bridges raw JSON outputs from `scripts/verify_checks.py` into validated,
ranked findings owned by `scripts/case_manager.py`.
Uses Python 3.9+ standard library and Decimal arithmetic only.
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import CaseError, append_journal_entry, upsert_finding_record
from finmath import FinDataError, normalize_id, parse_decimal

_STATUS_ORDER = {
    "verified_discrepancy": 0,
    "corroborated_suspicion": 1,
    "unexplained_anomaly": 2,
    "insufficient_evidence": 3,
}


def _rank_key(item: dict[str, Any]) -> tuple[int, Decimal, str]:
    raw_imp = item.get("excess_amount")
    impact = parse_decimal(raw_imp, "excess_amount") if raw_imp not in (None, "") else Decimal("0")
    return (_STATUS_ORDER.get(item.get("status", "unexplained_anomaly"), 9), -impact, item.get("kind", ""))


def _merge_citations(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = {
        (c.get("file"), c.get("row"), str(c.get("record_id") or ""))
        for c in existing
    }
    merged = list(existing)
    for cit in incoming:
        key = (cit.get("file"), cit.get("row"), str(cit.get("record_id") or ""))
        if key not in seen:
            seen.add(key)
            merged.append(cit)
    return merged


def _build_title(raw: dict[str, Any], fid: str) -> str:
    kind = raw["kind"]
    if kind == "exact_duplicate_invoice_or_payment":
        refs = [x for x in raw.get("invoice_numbers", []) if x] or raw.get("record_ids", [])
        return f"Duplicate payment/invoice on {', '.join(refs)}"
    if kind == "near_duplicate_invoice_variant":
        return f"Near-duplicate invoice variant ({', '.join(raw.get('invoice_numbers', []))})"
    if kind == "beneficiary_account_mismatch":
        return f"Unlisted beneficiary account for {raw.get('vendor_name') or raw.get('vendor_id')}"
    if kind == "shared_beneficiary_or_tax_id":
        return f"Shared bank/tax ID across {', '.join(raw.get('vendor_ids', []))}"
    if kind == "vendor_employee_bank_overlap":
        return f"Vendor and employee share bank account ({', '.join(raw.get('vendor_ids', []))})"
    if kind == "unregistered_or_inactive_vendor_payment":
        return f"Payment to unregistered/inactive vendor {raw.get('vendor_id')}"
    if kind == "rate_overbilling":
        return f"Unit rate overbilling on {raw.get('invoice_id')} ({raw.get('item_code')})"
    if kind == "rate_underpricing_vs_price_list":
        return f"Billed rate below price list on {raw.get('invoice_id')}"
    if kind == "quantity_overbilling_vs_delivery":
        return f"Billed quantity exceeds GRN delivery on {raw.get('po_id')}"
    if kind == "quantity_overbilling_vs_po":
        return f"Billed quantity exceeds PO quantity on {raw.get('po_id')}"
    if kind == "unbilled_delivered_quantity":
        return f"Delivered quantity exceeds billed quantity on {raw.get('po_id')}"
    if kind == "line_arithmetic_discrepancy":
        return f"Line arithmetic mismatch on {raw.get('invoice_id')}"
    if kind == "invoice_footing_discrepancy":
        return f"Invoice header footing mismatch on {raw.get('invoice_id')}"
    if kind == "missing_independent_delivery_proof":
        return f"Paid PO invoice {raw.get('invoice_id')} lacks GRN delivery proof"
    if kind == "possible_approval_threshold_splitting":
        return f"Multiple near-threshold invoices for {raw.get('vendor_name')} within window"
    if kind == "unmatched_payment":
        return f"Unmatched payment {raw.get('payment_id')} without invoice"
    if kind == "overpayment":
        return f"Payment exceeds billed amount on {', '.join(raw.get('invoice_ids', []))}"
    if kind == "document_sequence_gap":
        return f"Sequence gap in {raw.get('table')} ({', '.join(raw.get('missing_ids', []))})"
    if kind == "gst_value_or_tax_mismatch":
        return f"GSTR-2B vs books mismatch on {raw.get('invoice_no')} ({raw.get('gstin')})"
    if kind == "in_books_missing_in_gstr2b":
        return f"ITC in books missing in GSTR-2B on {raw.get('invoice_no')} ({raw.get('vendor_name') or raw.get('gstin')})"
    if kind == "in_gstr2b_missing_in_books":
        return f"Invoice in GSTR-2B missing in books ({raw.get('invoice_no')}, {raw.get('gstin')})"
    if kind == "gstr2b_itc_ineligible":
        return f"GSTR-2B flags ITC ineligible (itcavl=N) on {raw.get('invoice_no')} ({raw.get('vendor_name') or raw.get('gstin')})"
    if kind == "gstr2b_credit_note_missing_in_books":
        return f"GSTR-2B credit note {raw.get('invoice_no')} missing in books ({raw.get('vendor_name') or raw.get('gstin')})"
    if kind == "gst_tax_head_mismatch":
        return f"IGST vs CGST/SGST tax-head mismatch on {raw.get('invoice_no')} ({raw.get('vendor_name') or raw.get('gstin')})"
    if kind == "invalid_gstin_format":
        return f"Invalid GSTIN '{raw.get('gstin')}' on {raw.get('invoice_no')}"
    if kind == "vendor_spend_spike":
        return f"Monthly spend spike for {raw.get('vendor_name')} ({raw.get('month')})"
    if kind == "overdue_receivable_or_payable":
        return f"Overdue {raw.get('ledger_side', 'AR')} {raw.get('record_id')} ({raw.get('party')}, {raw.get('days_overdue')}d)"
    if kind == "cash_daily_limit_exceeded":
        return f"Daily cash disbursements to {raw.get('vendor_name')} exceed limit ({raw.get('date')})"
    if kind == "custom_rule_violation":
        return f"Custom policy rule {raw.get('rule_id')} triggered"
    if kind == "vendor_employee_contact_overlap":
        vlabel = ", ".join(raw.get("vendor_names") or []) or (raw.get("vendor_ids") or ["?"])[0]
        return f"Vendor '{vlabel}' shares {', '.join(raw.get('shared_fields', ['contact']))} with employee record(s)"
    if kind == "vendor_employee_pan_overlap":
        vlabel = ", ".join(raw.get("vendor_names") or []) or (raw.get("vendor_ids") or ["?"])[0]
        return f"Vendor '{vlabel}' shares Indian PAN ({raw.get('shared_pan', '?')}) with employee record(s)"
    if kind == "vendor_impersonation_lookalike":
        return f"Lookalike / potential BEC vendor impersonation: {' vs '.join(raw.get('vendor_names', []))}"
    if kind == "ghost_employee_shared_identifier":
        return (
            f"Potential ghost employee: records {', '.join(raw.get('employee_ids', []))} "
            f"share {', '.join(raw.get('shared_fields', []))}"
        )
    if kind == "round_sum_high_value_anomalies":
        return f"Unbacked high-value round-sum payouts to {raw.get('vendor_name') or raw.get('vendor_key')}"
    if kind == "rapid_onboarding_or_dormant_spike":
        return f"Rapid post-onboarding / dormant spike payout to {raw.get('vendor_name') or raw.get('vendor_key')}"
    if kind == "potential_round_trip_flow":
        return f"Potential round-trip circular flow via {raw.get('vendor_name') or 'counterparty'}"
    if kind == "weekend_disbursement_cluster":
        return f"Weekend disbursement cluster ({raw.get('count', 0)} non-automated transfers)"
    if kind == "benford_first_digit_anomaly":
        return f"Benford first-digit deviation (peak gap on digit {raw.get('peak_deviation_digit')})"
    return f"{kind} ({raw.get('id', fid)})"


def _to_case_finding(raw: dict[str, Any], rank: int, fid: str, playbook: str) -> dict[str, Any]:
    impact = raw.get("excess_amount")
    cur = raw.get("currency") if impact is not None else None
    summary = raw.get("calculation") or f"Detected {raw['kind']}."
    return {
        "id": fid,
        "rank": rank,
        "title": _build_title(raw, fid),
        "status": raw["status"],
        "evidence_confidence": raw["evidence_confidence"],
        "financial_impact": str(impact) if impact is not None else None,
        "currency": cur,
        "summary": summary,
        "citations": list(raw.get("citations", [])),
        "calculations": [summary],
        "alternative_explanations": list(raw.get("alternative_explanations") or ["Requires operational verification."]),
        "missing_evidence": list(raw.get("missing_evidence") or []),
        "hypothesis_ids": [],
        "playbook": playbook,
    }


def consolidate_check_results(
    results: list[dict[str, Any]],
    *,
    playbook: str = "",
) -> dict[str, Any]:
    """Deduplicate overlapping findings across checks, rank leads, and surface coverage gaps."""
    dup_by_sig: dict[tuple[str, tuple[str, ...]], dict[str, Any]] = {}
    dup_exact_inv_norms: dict[str, dict[str, Any]] = {}
    consolidated_raw: list[dict[str, Any]] = []
    deferred_matches: list[dict[str, Any]] = []
    coverage_seen: set[tuple[str, str]] = set()
    coverage_items: list[dict[str, Any]] = []
    prompt_warnings: list[dict[str, Any]] = []
    lookalikes_count = 0

    for res in results:
        check_name = res.get("check", "")
        lookalikes_count += len(res.get("lookalikes_filtered", []))
        prompt_warnings.extend(res.get("untrusted_text_warnings", []))
        for cov in res.get("coverage_limitations", []):
            key = (str(cov.get("kind") or ""), str(cov.get("detail") or ""))
            if key not in coverage_seen:
                coverage_seen.add(key)
                coverage_items.append(cov)

        for f in res.get("findings", []):
            kind = f.get("kind", "")
            if check_name == "duplicates":
                inv_nums = tuple(sorted(normalize_id(x) for x in f.get("invoice_numbers", []) if x))
                sig_key = (kind, inv_nums if inv_nums else tuple(sorted(str(x) for x in f.get("record_ids", []))))
                if sig_key in dup_by_sig:
                    dup_by_sig[sig_key]["citations"] = _merge_citations(
                        dup_by_sig[sig_key].get("citations", []), f.get("citations", [])
                    )
                else:
                    copy = dict(f)
                    copy["citations"] = list(f.get("citations", []))
                    dup_by_sig[sig_key] = copy
                    consolidated_raw.append(copy)
                    if kind == "exact_duplicate_invoice_or_payment":
                        for inv in inv_nums:
                            dup_exact_inv_norms[inv] = copy
            elif check_name == "match" and kind == "overpayment":
                deferred_matches.append(f)
            else:
                consolidated_raw.append(f)

    for mf in deferred_matches:
        matched_dup = None
        for iid in mf.get("invoice_ids", []):
            norm = normalize_id(iid)
            if norm in dup_exact_inv_norms:
                matched_dup = dup_exact_inv_norms[norm]
                break
        if matched_dup is not None:
            matched_dup["citations"] = _merge_citations(
                matched_dup.get("citations", []), mf.get("citations", [])
            )
        else:
            consolidated_raw.append(mf)

    consolidated_raw.sort(key=_rank_key)

    substantive_findings: list[dict[str, Any]] = []
    seq = 0
    for item in consolidated_raw:
        seq += 1
        substantive_findings.append(_to_case_finding(item, seq, f"F-{seq:03d}", playbook))

    insufficient_findings: list[dict[str, Any]] = []
    for cov in coverage_items:
        seq += 1
        insufficient_findings.append(
            {
                "id": f"F-{seq:03d}",
                "rank": 100 + seq,
                "title": f"Insufficient evidence: {cov['kind']}",
                "status": "insufficient_evidence",
                "evidence_confidence": "low",
                "financial_impact": None,
                "currency": None,
                "summary": cov["detail"],
                "citations": [],
                "calculations": [],
                "alternative_explanations": [
                    "Records may exist in source ERP or banking systems outside the supplied extract."
                ],
                "missing_evidence": [cov["detail"]],
                "hypothesis_ids": [],
                "playbook": playbook,
            }
        )

    all_findings = substantive_findings + insufficient_findings
    return {
        "playbook": playbook,
        "substantive_count": len(substantive_findings),
        "insufficient_evidence_count": len(insufficient_findings),
        "lookalikes_filtered_count": lookalikes_count,
        "untrusted_text_warnings_count": len(prompt_warnings),
        "untrusted_text_warnings": prompt_warnings,
        "findings": all_findings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Consolidate FinDet check JSON outputs into ranked findings.")
    parser.add_argument("--input", action="append", required=True, help="Path to JSON output from verify_checks.py.")
    parser.add_argument("--playbook", default="", help="Playbook name to attach to findings.")
    parser.add_argument("--case-dir", default="", help="Optional case directory to persist findings and log triage.")
    parser.add_argument("--out", default="", help="Optional path to write consolidated triage JSON.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        loaded: list[dict[str, Any]] = []
        for raw_path in args.input:
            p = Path(raw_path).expanduser()
            if not p.exists():
                raise FileNotFoundError(f"Check output file not found: {p}")
            loaded.append(json.loads(p.read_text(encoding="utf-8"), parse_float=Decimal))

        triaged = consolidate_check_results(loaded, playbook=args.playbook)

        if args.case_dir:
            case_dir = Path(args.case_dir).expanduser()
            for finding in triaged["findings"]:
                upsert_finding_record(case_dir, finding)
            append_journal_entry(
                case_dir,
                {
                    "action": "triage",
                    "tool": "triage.py",
                    "playbook": args.playbook,
                    "inputs": args.input,
                    "outputs": {
                        "substantive_count": triaged["substantive_count"],
                        "insufficient_evidence_count": triaged["insufficient_evidence_count"],
                        "lookalikes_filtered_count": triaged["lookalikes_filtered_count"],
                        "untrusted_text_warnings_count": triaged["untrusted_text_warnings_count"],
                    },
                    "summary": (
                        f"Triaged {len(loaded)} check output(s) into "
                        f"{triaged['substantive_count']} substantive and "
                        f"{triaged['insufficient_evidence_count']} insufficient-evidence finding(s)."
                    ),
                },
            )

        serialized = json.dumps(triaged, indent=2, ensure_ascii=False, default=str) + "\n"
        if args.out:
            out_p = Path(args.out).expanduser()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(serialized, encoding="utf-8", newline="\n")
    except (FinDataError, CaseError, FileNotFoundError, TypeError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
