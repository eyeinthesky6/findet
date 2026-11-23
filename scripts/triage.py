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
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from case_manager import CaseError, append_journal_entry, check_safe_private_dir, upsert_finding_record
from finmath import FinDataError, atomic_write_text, normalize_account, normalize_id, normalize_name, parse_decimal, read_text_auto
from profile_manager import load_profile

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
    kind = str(raw.get("kind") or "unknown")
    if kind == "exact_duplicate_invoice_or_payment":
        refs = [x for x in raw.get("invoice_numbers", []) if x] or raw.get("record_ids", [])
        return f"Duplicate payment/invoice on {', '.join(refs)}"
    if kind == "near_duplicate_invoice_variant":
        return f"Near-duplicate invoice variant ({', '.join(raw.get('invoice_numbers', []))})"
    if kind == "cross_vendor_duplicate_invoice":
        return f"Cross-vendor identical invoice reference ({', '.join(raw.get('vendor_ids', []))})"
    if kind == "beneficiary_account_mismatch":
        return f"Unlisted beneficiary account for {raw.get('vendor_name') or raw.get('vendor_id')}"
    if kind == "self_approved_bank_change_payout":
        return f"Bank-change SoD conflict on payout to {raw.get('vendor_name') or raw.get('vendor_id')}"
    if kind == "vendor_gstin_pan_mismatch":
        return f"Vendor GSTIN-PAN mismatch for {raw.get('vendor_name') or raw.get('vendor_id')}"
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
    if kind == "currency_mismatch":
        ref = raw.get("invoice_id") or raw.get("invoice_no") or raw.get("po_id") or raw.get("vendor_name") or fid
        return f"Currency mismatch on {ref}"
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
    if kind == "underclaimed_itc":
        return f"Potential underclaimed ITC on {raw.get('invoice_no')} ({raw.get('vendor_name') or raw.get('gstin')})"
    if kind == "in_books_missing_in_gstr2b":
        return f"ITC in books missing in GSTR-2B on {raw.get('invoice_no')} ({raw.get('vendor_name') or raw.get('gstin')})"
    if kind == "in_gstr2b_missing_in_books":
        return f"Invoice in GSTR-2B missing in books ({raw.get('invoice_no')}, {raw.get('gstin')})"
    if kind == "gstr2b_itc_ineligible":
        return f"GSTR-2B flags ITC ineligible (itcavl=N) on {raw.get('invoice_no')} ({raw.get('vendor_name') or raw.get('gstin')})"
    if kind == "gstr2b_credit_note_missing_in_books":
        return f"GSTR-2B credit note {raw.get('invoice_no')} missing in books ({raw.get('vendor_name') or raw.get('gstin')})"
    if kind == "credit_note_in_books_missing_in_gstr2b":
        return f"Credit note in books missing in GSTR-2B on {raw.get('invoice_no')} ({raw.get('vendor_name') or raw.get('gstin')})"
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
    if kind == "benford_first_two_digits_anomaly":
        return f"Benford first-two-digits deviation (peak gap on '{raw.get('peak_two_digit')}')"
    if kind == "gst_sec17_5_blocked_credit_risk":
        return f"Potential CGST Sec 17(5) blocked credit on {raw.get('invoice_no')} ({raw.get('matched_term')})"
    if kind == "gst_rule37_unpaid_180d_itc_risk":
        return f"CGST Rule 37 >180d unpaid ITC risk on {raw.get('invoice_no')} ({raw.get('days_elapsed')}d)"
    if kind == "projected_cash_crunch":
        return f"13-week projected cash crunch in Week {raw.get('first_negative_week')} (trough {raw.get('currency')} {raw.get('trough_closing_cash')})"
    if kind == "short_cash_runway":
        return f"Short cash runway ({raw.get('runway_weeks')} weeks at current net burn)"
    if kind == "self_approved_transaction_sod":
        return f"Self-approved {raw.get('table')} record {raw.get('record_id')} (maker=checker '{raw.get('actor')}')"
    if kind == "backdated_entry_anomaly":
        return f"Backdated {raw.get('table')} entry {raw.get('record_id')} (posted {raw.get('lag_days')}d after doc date)"
    if kind == "invalid_vendor_ifsc":
        return f"Invalid Indian IFSC '{raw.get('ifsc')}' for vendor {raw.get('vendor_name') or raw.get('vendor_id')}"
    if kind == "unbalanced_journal_entry":
        return f"Unbalanced journal entry {raw.get('journal_id')} (Dr {raw.get('total_debit')} vs Cr {raw.get('total_credit')})"
    if kind == "period_end_journal_spike":
        return f"Period-end manual journal spike in {raw.get('month')} ({raw.get('period_end_share_pct')}% in final 2 days)"
    if kind == "tds_pan_rate_class_mismatch":
        return f"TDS Sec 194C rate mismatch vs PAN entity ({raw.get('pan_entity_type', '?')} taxed at {raw.get('matched_rate')})"
    if kind == "credit_note_exceeds_invoice":
        return f"Credit note {raw.get('credit_note_id')} exceeds invoice {raw.get('invoice_id')} balance"
    if kind == "gst_probable_invoice_typo_match":
        return f"Probable GST invoice typo match ({raw.get('books_invoice_no')} vs {raw.get('gstr2b_invoice_no')})"
    if kind == "gst_sec16_4_time_barred_itc":
        return f"CGST Sec 16(4) Nov-30 time-barred ITC risk on {raw.get('invoice_no')} ({raw.get('financial_year', '?')})"
    if kind == "gst_rule37a_supplier_3b_unfiled_risk":
        return f"CGST Rule 37A unfiled GSTR-3B ITC reversal risk on {raw.get('invoice_no')}"
    if kind == "suspicious_journal_narration":
        return f"Manual journal {raw.get('journal_id')} flagged for narration/keyword ({raw.get('matched_term', '?')})"
    if kind == "period_end_reversing_journal":
        return f"Period-end manual journal {raw.get('journal_id')} reversed by {raw.get('reversing_journal_id')}"
    if kind == "journal_entry_sod_violation":
        return f"Manual journal {raw.get('journal_id')} maker-equals-checker SoD conflict ({raw.get('actor', '?')})"
    if kind == "weekend_manual_journal_entries":
        return f"Weekend manual journal cluster ({raw.get('count', 0)} entries)"
    if kind == "cash_buffer_breach":
        return f"13-week cash trough dips below safety buffer in Week {raw.get('trough_week')}"
    if kind == "cashflow_stress_vulnerability":
        return f"13-week cash stress test turns negative in Week {raw.get('first_negative_week')} under 14d AR delay"
    if kind == "counterparty_concentration_risk":
        return f"{raw.get('ledger_side', 'Counterparty')} concentration risk on {raw.get('counterparty')} ({raw.get('share_pct', '?')}%)"
    return f"{kind} ({raw.get('id', fid)})"


def _to_case_finding(raw: dict[str, Any], rank: int, fid: str, playbook: str) -> dict[str, Any]:
    kind = str(raw.get("kind") or "unknown")
    impact = raw.get("excess_amount")
    cur = raw.get("currency") if impact is not None else None
    summary = raw.get("calculation") or f"Detected {kind}."
    return {
        "id": fid,
        "check_kind": kind,
        "rank": rank,
        "title": _build_title(raw, fid),
        "status": str(raw.get("status") or "unexplained_anomaly"),
        "evidence_confidence": str(raw.get("evidence_confidence") or "low"),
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


_EXCEPTION_SCOPE: dict[str, set[str] | None] = {
    "recurring_vendor": {
        "exact_duplicate_invoice_or_payment",
        "near_duplicate_invoice_variant",
        "vendor_spend_spike",
        "round_sum_high_value_anomalies",
        "rapid_onboarding_or_dormant_spike",
        "possible_approval_threshold_splitting",
        "weekend_disbursement_cluster",
    },
    "approved_shared_bank": {
        "shared_beneficiary_or_tax_id",
        "beneficiary_account_mismatch",
        "vendor_employee_bank_overlap",
        "vendor_impersonation_lookalike",
    },
    "approved_rate": {
        "rate_overbilling",
        "rate_underpricing_vs_price_list",
    },
    "other": None,
}


def _collect_finding_match_tokens(item: dict[str, Any], ex_kind: str) -> tuple[set[str], set[str], set[str]]:
    """Collect normalized name, ID, and bank tokens from a raw check finding for exception matching."""
    name_tokens: set[str] = set()
    id_tokens: set[str] = set()
    bank_tokens: set[str] = set()

    for nk in ("vendor_name", "party", "inflow_party"):
        nm = normalize_name(str(item.get(nk) or ""))
        if nm:
            name_tokens.add(nm)
    for nk in ("vendor_names",):
        for val in item.get(nk) or []:
            nm = normalize_name(str(val or ""))
            if nm:
                name_tokens.add(nm)

    vkey = str(item.get("vendor_key") or "").strip()
    if vkey:
        if vkey.upper().startswith("NAME:"):
            nm = normalize_name(vkey[5:])
            if nm:
                name_tokens.add(nm)
        else:
            id_tokens.add(vkey.upper())
            nid = normalize_id(vkey)
            if nid:
                id_tokens.add(nid)

    vendor_id_fields = ("vendor_id", "gstin")
    doc_id_fields = ("invoice_id", "invoice_no", "po_id", "payment_id", "record_id", "item_code", "journal_id")
    list_id_fields = ("vendor_ids", "invoice_ids", "invoice_numbers", "record_ids")

    fields_to_scan = vendor_id_fields if ex_kind == "recurring_vendor" else (vendor_id_fields + doc_id_fields)
    for fk in fields_to_scan:
        raw_v = str(item.get(fk) or "").strip()
        if raw_v:
            id_tokens.add(raw_v.upper())
            nid = normalize_id(raw_v)
            if nid:
                id_tokens.add(nid)

    list_to_scan = ("vendor_ids",) if ex_kind == "recurring_vendor" else list_id_fields
    for lk in list_to_scan:
        for val in item.get(lk) or []:
            raw_v = str(val or "").strip()
            if raw_v:
                id_tokens.add(raw_v.upper())
                nid = normalize_id(raw_v)
                if nid:
                    id_tokens.add(nid)

    if ex_kind in {"approved_shared_bank", "other"}:
        for bk in ("bank_account", "payment_beneficiary_account", "master_bank_account"):
            bval = normalize_account(item.get(bk) or "")
            if bval:
                bank_tokens.add(bval)

    return name_tokens, id_tokens, bank_tokens


def _match_benign_exception(item: dict[str, Any], exceptions: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not exceptions:
        return None
    fkind = str(item.get("kind") or "")
    for ex in exceptions:
        if not isinstance(ex, dict):
            continue
        subject = str(ex.get("subject") or "").strip()
        if not subject:
            continue
        ex_kind = str(ex.get("kind") or "other").strip()
        allowed_kinds = _EXCEPTION_SCOPE.get(ex_kind, None)
        if allowed_kinds is not None and fkind not in allowed_kinds:
            continue
        name_tokens, id_tokens, bank_tokens = _collect_finding_match_tokens(item, ex_kind)
        sub_norm_name = normalize_name(subject)
        sub_upper = subject.upper()
        sub_norm_id = normalize_id(subject)
        sub_norm_bank = normalize_account(subject)
        if (
            (sub_norm_name and sub_norm_name in name_tokens)
            or (sub_upper in id_tokens)
            or (sub_norm_id and sub_norm_id in id_tokens)
            or (ex_kind in {"approved_shared_bank", "other"} and sub_norm_bank and sub_norm_bank in bank_tokens)
        ):
            return ex
    return None


def consolidate_check_results(
    results: list[dict[str, Any]],
    *,
    playbook: str = "",
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Deduplicate overlapping findings across checks, apply profile exceptions, and rank leads."""
    dup_by_sig: dict[tuple[str, str, str, tuple[str, ...]], dict[str, Any]] = {}
    dup_exact_inv_norms: dict[tuple[str, str, str], dict[str, Any]] = {}
    dup_exact_by_cur_inv: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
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
            kind = str(f.get("kind") or "")
            if check_name == "duplicates":
                vkey = str(f.get("vendor_key") or "").strip().upper()
                cur = str(f.get("currency") or "").strip().upper()
                inv_nums = tuple(sorted(normalize_id(x) for x in f.get("invoice_numbers", []) if x))
                sig_key = (kind, vkey, cur, inv_nums if inv_nums else tuple(sorted(str(x) for x in f.get("record_ids", []))))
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
                            dup_exact_inv_norms[(vkey, cur, inv)] = copy
                            dup_exact_by_cur_inv[(cur, inv)].append(copy)
            elif check_name == "match" and kind == "overpayment":
                deferred_matches.append(f)
            else:
                consolidated_raw.append(f)

    for mf in deferred_matches:
        matched_dup = None
        mf_vkey = str(mf.get("vendor_key") or "").strip().upper()
        mf_cur = str(mf.get("currency") or "").strip().upper()
        for iid in mf.get("invoice_ids", []):
            norm = normalize_id(iid)
            if not norm:
                continue
            if (mf_vkey, mf_cur, norm) in dup_exact_inv_norms:
                matched_dup = dup_exact_inv_norms[(mf_vkey, mf_cur, norm)]
                break
            if not mf_vkey:
                cands = dup_exact_by_cur_inv.get((mf_cur, norm), [])
                if len(cands) == 1:
                    matched_dup = cands[0]
                    break
        if matched_dup is not None:
            matched_dup["citations"] = _merge_citations(
                matched_dup.get("citations", []), mf.get("citations", [])
            )
        else:
            consolidated_raw.append(mf)

    profile_exceptions = list((profile or {}).get("benign_exceptions") or [])
    active_raw: list[dict[str, Any]] = []
    exceptions_applied: list[dict[str, Any]] = []
    for item in consolidated_raw:
        matched_ex = _match_benign_exception(item, profile_exceptions)
        if matched_ex is not None:
            exceptions_applied.append(
                {
                    "exception_id": matched_ex.get("id", ""),
                    "exception_kind": matched_ex.get("kind", "other"),
                    "subject": matched_ex.get("subject", ""),
                    "approved_by": matched_ex.get("approved_by", ""),
                    "reason": matched_ex.get("reason", ""),
                    "suppressed_finding_kind": str(item.get("kind") or "unknown"),
                    "suppressed_finding_id": str(item.get("id") or ""),
                    "citations": list(item.get("citations", [])),
                }
            )
            lookalikes_count += 1
        else:
            active_raw.append(item)

    active_raw.sort(key=_rank_key)

    substantive_findings: list[dict[str, Any]] = []
    seq = 0
    for item in active_raw:
        seq += 1
        substantive_findings.append(_to_case_finding(item, seq, f"F-{seq:03d}", playbook))

    insufficient_findings: list[dict[str, Any]] = []
    for cov in coverage_items:
        seq += 1
        ckind = str(cov.get("kind") or "coverage_gap")
        cdetail = str(cov.get("detail") or f"Coverage limitation recorded ({ckind}).")
        insufficient_findings.append(
            {
                "id": f"F-{seq:03d}",
                "check_kind": ckind,
                "rank": 100 + seq,
                "title": f"Insufficient evidence: {ckind}",
                "status": "insufficient_evidence",
                "evidence_confidence": "low",
                "financial_impact": None,
                "currency": None,
                "summary": cdetail,
                "citations": [],
                "calculations": [],
                "alternative_explanations": [
                    "Records may exist in source ERP or banking systems outside the supplied extract."
                ],
                "missing_evidence": [cdetail],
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
        "profile_exceptions_applied_count": len(exceptions_applied),
        "profile_exceptions_applied": exceptions_applied,
        "untrusted_text_warnings_count": len(prompt_warnings),
        "untrusted_text_warnings": prompt_warnings,
        "findings": all_findings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Consolidate FinDet check JSON outputs into ranked findings.")
    parser.add_argument("--input", action="append", required=True, help="Path to JSON output from verify_checks.py.")
    parser.add_argument("--playbook", default="", help="Playbook name to attach to findings.")
    parser.add_argument("--case-dir", default="", help="Optional case directory to persist findings and log triage.")
    parser.add_argument("--profile-dir", default="", help="Optional company profile directory to apply benign exceptions.")
    parser.add_argument("--out", default="", help="Optional path to write consolidated triage JSON.")
    parser.add_argument(
        "--allow-non-private-dir",
        action="store_true",
        help="Allow --out paths inside git/cloud-synced folders after explicit user acknowledgement.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        profile = load_profile(Path(args.profile_dir)) if args.profile_dir else None
        loaded: list[dict[str, Any]] = []
        for raw_path in args.input:
            p = Path(raw_path).expanduser()
            if not p.exists():
                raise FileNotFoundError(f"Check output file not found: {p}")
            text, _ = read_text_auto(p)
            loaded.append(json.loads(text, parse_float=Decimal))

        triaged = consolidate_check_results(loaded, playbook=args.playbook, profile=profile)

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
                        "profile_exceptions_applied_count": triaged["profile_exceptions_applied_count"],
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
            check_safe_private_dir(out_p.parent, allow_non_private=args.allow_non_private_dir)
            atomic_write_text(out_p, serialized)
    except (FinDataError, CaseError, FileNotFoundError, OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
