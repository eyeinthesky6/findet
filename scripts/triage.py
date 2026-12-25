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

from case_manager import CaseError, append_journal_entry, check_safe_private_dir, dir_lock, largest_active_impact_by_currency, read_case_correlations, require_case_task, save_triage_findings, sync_case_to_state_store
from checks.asset_continuity import ACTIONS as ASSET_ACTIONS
from checks.expense_claims import EXPENSE_TITLES
from checks.operational_review import RULES as OPERATIONAL_REVIEW_RULES
from checks.spend_channels import CHANNEL_TITLES
from finmath import FinDataError, atomic_write_text, fmt_report_amount, load_records, normalize_account, normalize_id, normalize_name, parse_decimal, protect_inputs, read_text_auto, workspace_output_path
from founder_report import recorded_connections
from incidents import bind_incident_links, decision_reference, incident_reference, operational_review_key
from jurisdictions import normalize_review_scope
from profile_manager import load_profile

_STATUS_ORDER = {
    "verified_discrepancy": 0,
    "corroborated_suspicion": 1,
    "unexplained_anomaly": 2,
    "insufficient_evidence": 3,
}
_DECISION_CHECKS = {"operational-review", "asset-continuity"}

PATTERN_TIER_CONCEALMENT = "active_concealment_or_siphoning_indicator"
PATTERN_TIER_NEGLIGENCE = "systemic_control_negligence_indicator"
PATTERN_TIER_CLERICAL = "isolated_clerical_or_reconciliation_indicator"

_CONCEALMENT_OR_SIPHONING_KINDS = {
    "vendor_bank_account_ping_pong",
    "structured_cash_splitting_smurfing",
    "pass_through_layering_siphoning",
    "circular_fund_flow_ring",
    "potential_round_trip_flow",
    "period_end_credit_note_washing",
    "vendor_category_scope_drift",
    "vendor_impersonation_lookalike",
    "vendor_employee_bank_overlap",
    "vendor_employee_contact_overlap",
    "vendor_employee_pan_overlap",
    "ghost_employee_shared_identifier",
    "possible_approval_threshold_splitting",
    "suspicious_journal_narration",
    "period_end_reversing_journal",
    "backdated_entry_anomaly",
    "multi_signal_entity_convergence",
}

_SYSTEMIC_NEGLIGENCE_KINDS = {
    "self_approved_transaction_sod",
    "journal_entry_sod_violation",
    "self_approved_bank_change_payout",
    "repeat_actor_control_bypass",
    "stale_unadjusted_vendor_advance",
    "missing_independent_delivery_proof",
    "beneficiary_account_mismatch",
    "unregistered_or_inactive_vendor_payment",
    "shared_beneficiary_or_tax_id",
    "cash_daily_limit_exceeded",
    "vendor_gstin_pan_mismatch",
    "gst_sec17_5_blocked_credit_risk",
    "gst_rule37_unpaid_180d_itc_risk",
    "gst_rule37a_supplier_3b_unfiled_risk",
    "in_books_missing_in_gstr2b",
    "weekend_manual_journal_entries",
    "weekend_disbursement_cluster",
    "rapid_onboarding_or_dormant_spike",
    "round_sum_high_value_anomalies",
    "unbalanced_journal_entry",
    "uk_vat_return_mismatch",
    "uk_paye_rti_mismatch",
    "uk_dormant_account_activity",
    "uk_vat_registration_required",
    "uae_vat_return_mismatch",
    "uae_wps_salary_mismatch",
    "uae_wps_employee_mismatch",
    "uae_vat_registration_required",
    "uae_small_business_relief_ineligible",
    "us_sales_tax_mismatch",
    "us_payroll_941_mismatch",
    "process_gap_same_actor_approval_release",
    "process_gap_unapproved_disbursement",
    "process_gap_post_payment_approval",
}

_CONTROL_BYPASS_KINDS = {
    "self_approved_transaction_sod",
    "journal_entry_sod_violation",
    "self_approved_bank_change_payout",
    "backdated_entry_anomaly",
    "weekend_manual_journal_entries",
    "period_end_reversing_journal",
    "ar_credit_memo_sod_or_threshold",
    "process_gap_same_actor_approval_release",
    "process_gap_unapproved_disbursement",
    "process_gap_post_payment_approval",
}

_GENERIC_ENTITY_NAMES = {
    "",
    "petty cash",
    "cash",
    "misc",
    "miscellaneous",
    "unknown",
    "self",
    "none",
    "na",
    "n a",
    "unspecified",
}

_GENERIC_ACTOR_NAMES = {
    "",
    "system",
    "auto",
    "automated",
    "batch",
    "erp_auto",
    "n/a",
    "na",
    "none",
    "-",
}


def classify_pattern_tier(kind: str) -> str:
    """Classify an objective FinDet check kind by structural deception/control tier (FAIS 510 safe)."""
    k = str(kind or "").strip()
    if k in _CONCEALMENT_OR_SIPHONING_KINDS:
        return PATTERN_TIER_CONCEALMENT
    if k in _SYSTEMIC_NEGLIGENCE_KINDS:
        return PATTERN_TIER_NEGLIGENCE
    return PATTERN_TIER_CLERICAL


def _infer_check_family(check_name: str, kind: str) -> str:
    cname = str(check_name or "").strip().lower()
    if cname:
        return cname
    k = str(kind or "").strip().lower()
    if k.startswith("uk_"):
        return "uk_audit"
    if k.startswith("uae_"):
        return "uae_audit"
    if k.startswith("us_"):
        return "us_audit"
    if k.startswith("process_gap_"):
        return "process_gaps"
    if k.startswith("procurement_"):
        return "procurement"
    if k.startswith("register_"):
        return "register"
    if k.startswith("gst") or "gstr2b" in k or "itc" in k:
        return "gst_itc"
    if "journal" in k or "benford" in k or k in {
        "vendor_impersonation_lookalike",
        "ghost_employee_shared_identifier",
        "round_sum_high_value_anomalies",
        "rapid_onboarding_or_dormant_spike",
        "potential_round_trip_flow",
        "pass_through_layering_siphoning",
        "circular_fund_flow_ring",
        "vendor_category_scope_drift",
        "weekend_disbursement_cluster",
    }:
        return "forensics"
    if "overbilling" in k or "underpricing" in k or "underbilled" in k or "discrepancy" in k or "rate_" in k or "footing" in k:
        return "discrepancies"
    if "vendor" in k or "beneficiary" in k or "ifsc" in k or "shared_" in k:
        return "vendors"
    if "duplicate" in k:
        return "duplicates"
    if "cash" in k or "msme" in k or "spike" in k or "concentration" in k or "overdue" in k:
        return "spend_summary"
    if "credit_note" in k or "unmatched_payment" in k or "overpayment" in k or "advance" in k or "tds_" in k:
        return "match"
    if "sod" in k or "backdated" in k or "delivery_proof" in k or "splitting" in k or "sequence" in k:
        return "completeness"
    if (
        "trial_balance" in k
        or "balance_sheet" in k
        or "retained_earnings" in k
        or "suspense" in k
        or "intercompany" in k
        or "contra_natural" in k
        or "negative_inventory" in k
        or "cogs_margin" in k
        or "capex_opex" in k
        or "flux_variance" in k
        or "cash_balance_tieout" in k
    ):
        return "controller"
    if (
        "invoice_document_" in k
        or "invoice_flattened_" in k
        or "invoice_tax_slab" in k
        or "invoice_number_date_inversion" in k
        or "cross_vendor_identical_invoice_template" in k
    ):
        return "invoice_forensics"
    if "payroll_" in k or "fnf_recovery" in k:
        return "payroll"
    if "gst_outward" in k or "einvoice_irn" in k or "gst_rcm_3b" in k or "tds_short" in k or "tds_late" in k or "tds_26as" in k:
        return "tax_crossfile"
    if k == "ar_credit_note_without_approver" or "customer_receipt_lapping" in k or "ar_credit_memo" in k or "missing_depreciation" in k or "unreversed_prior_month_accrual" in k:
        return "ar_close"
    if "bva_" in k or "deferred_revenue" in k or "marketplace_settlement" in k:
        return "fpa_audit"
    if "rpt_" in k or "269ss" in k or "msmed_sec16" in k or "drawing_power" in k:
        return "statutory_audit"
    if "brs_" in k or "fx_revaluation" in k or "slow_moving" in k or "duplicate_card_and_cash" in k:
        return "treasury_audit"
    if "delta_" in k:
        return "check_delta"
    return "other"


def _rank_key(item: dict[str, Any]) -> tuple[int, str, Decimal, str, str, str, str, str]:
    raw_imp = item.get("excess_amount")
    impact = parse_decimal(raw_imp, "excess_amount") if raw_imp not in (None, "") else Decimal("0")
    return (
        _STATUS_ORDER.get(item.get("status", "unexplained_anomaly"), 9),
        str(item.get("currency") or "") if item.get("review_scope") else "",
        -impact,
        str(item.get("kind") or ""),
        str(item.get("currency") or ""),
        str(item.get("vendor_name") or item.get("vendor_key") or ""),
        str(item.get("id") or ""),
        str(item.get("calculation") or ""),
    )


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


_SourceClaim = tuple[str, str, str, str, Decimal, tuple[tuple[str, int, str], ...], tuple[tuple[str, str], ...]]


def _source_claim(
    result: dict[str, Any], finding: dict[str, Any], *, payments_only: bool = False,
) -> _SourceClaim | None:
    """Identify a monetary claim by the input snapshot and every affected source row."""
    source = result.get("comparison_source")
    if not isinstance(source, dict):
        return None
    path, digest = source.get("path"), source.get("text_sha256")
    vendor = str(finding.get("vendor_key") or "").strip().upper()
    currency = str(finding.get("currency") or "").strip().upper()
    amount = finding.get("excess_amount")
    if not isinstance(path, str) or not path or not isinstance(digest, str) or len(digest) != 64:
        return None
    if vendor in {"", "UNKNOWN"} or not currency or amount in (None, ""):
        return None
    ids = finding.get("payment_ids" if payments_only else "record_ids")
    if not isinstance(ids, list):
        return None
    rows = set()
    for citation in finding.get("citations", []):
        if payments_only and citation.get("note") != "paid":
            continue
        file, row, record = citation.get("file"), citation.get("row"), str(citation.get("record_id") or "")
        if not isinstance(file, str) or file in {"", "unknown"} or type(row) is not int or row < 1 or not record:
            return None
        rows.add((file, row, record))
    if len(rows) < 2 or len(rows) != len(ids) or sorted(row[2] for row in rows) != sorted(map(str, ids)):
        return None
    scope = normalize_review_scope(finding["review_scope"]) if "review_scope" in finding else {}
    return (path, digest, vendor, currency, parse_decimal(amount, "excess_amount"), tuple(sorted(rows)), tuple(sorted(scope.items())))


def _build_title(raw: dict[str, Any], fid: str) -> str:
    kind = str(raw.get("kind") or "unknown")
    if kind == "contra_natural_account_balance":
        if raw.get("balance_basis") == "journal_movement":
            return f"Journal movement warrants review for '{raw.get('account', '')}'"
        if raw.get("balance_basis") == "trial_balance_closing":
            return f"Unexpected closing balance for '{raw.get('account_name', '')}'"
    if kind in OPERATIONAL_REVIEW_RULES:
        return OPERATIONAL_REVIEW_RULES[kind].title
    if raw.get("decision") and raw.get("title"):
        return str(raw["title"])
    if title := CHANNEL_TITLES.get(kind) or EXPENSE_TITLES.get(kind):
        return title
    if kind in ASSET_ACTIONS:
        return ASSET_ACTIONS[kind][0]
    if kind == "customer_receipt_lapping":
        return "Receipt applied to a different customer's invoice"
    if kind == "exact_duplicate_invoice_or_payment":
        refs = [x for x in raw.get("invoice_numbers", []) if x] or raw.get("record_ids", [])
        return f"Duplicate payment/invoice on {', '.join(refs)}"
    if kind == "near_duplicate_invoice_variant":
        return f"Near-duplicate invoice variant ({', '.join(raw.get('invoice_numbers', []))})"
    if kind == "cross_vendor_duplicate_invoice":
        return f"Cross-vendor identical invoice reference ({', '.join(raw.get('vendor_ids', []))})"
    if kind == "beneficiary_account_mismatch":
        return f"Payment to an account that was not approved for {raw.get('vendor_name') or raw.get('vendor_id')}"
    if kind == "self_approved_bank_change_payout":
        return f"Bank-change SoD conflict on payout to {raw.get('vendor_name') or raw.get('vendor_id')}"
    if kind == "payment_before_agreed_due_date":
        return "Payment made before the agreed due date"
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
        return f"Verify goods receipt for invoice {raw.get('invoice_id')}"
    if kind == "possible_approval_threshold_splitting":
        return f"Multiple near-threshold invoices for {raw.get('vendor_name')} within window"
    if kind == "unmatched_payment":
        return f"Verify the invoice link for payment {raw.get('payment_id')}"
    if kind == "overpayment":
        return f"Payment exceeds billed amount on {', '.join(raw.get('invoice_ids', []))}"
    if kind == "document_sequence_gap":
        return f"Sequence gap in {raw.get('table')} ({', '.join(raw.get('missing_ids', []))})"
    if kind == "gst_supplier_registration_difference":
        return f"Check the supplier GSTIN on invoice {raw.get('invoice_no') or fid} against GSTR-2B"
    if kind == "payroll_gross_to_net_difference":
        return "Check net salary against gross earnings less deductions"
    if kind == "gst_value_or_tax_mismatch":
        return f"GSTR-2B vs books mismatch on {raw.get('invoice_no')} ({raw.get('gstin')})"
    if kind == "gst_itc_claim_receipt_exception":
        return f"ITC claim and receipt evidence disagree on {raw.get('invoice_no') or fid}"
    if kind == "rpt_funding_governance_exception":
        return f"Related-party funding approval or classification exception on {raw.get('transaction_id') or fid}"
    if kind == "procurement_repeated_award_rotation":
        return f"Repeated award rotation in {raw.get('category_id') or fid}"
    if kind == "procurement_shared_submission_account":
        return f"Bidders share a submission account on tender {raw.get('tender_id') or fid}"
    if kind == "procurement_shared_submission_ip":
        return f"Bidders share a submission IP on tender {raw.get('tender_id') or fid}"
    if kind.startswith("register_"):
        names = {
            "register_sale_missing_from_books": "Register sale missing from books",
            "register_settled_sale_missing_from_register": "Settled sale missing from register",
            "register_void_with_financial_movement": "Void with a linked financial movement",
            "register_settled_refund_support_gap": "Settled refund with missing support",
            "register_cumulative_refund_exceeds_sale": "Cumulative refunds exceed the original sale",
            "register_movement_missing_from_books": "Register movement missing from books",
            "register_movement_missing_from_settlements": "Register movement missing from settlements",
            "register_movement_link_conflict": "Register event conflicts with linked movement",
            "register_gross_amount_mismatch": "Register gross amount differs from linked movement",
        }
        if title := names.get(kind):
            return f"{title} ({raw.get('event_id') or fid})"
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
        return f"Two supplier names that look almost the same: {' vs '.join(raw.get('vendor_names', []))}"
    if kind == "ghost_employee_shared_identifier":
        return (
            f"Employee records share an identifier: {', '.join(raw.get('employee_ids', []))} "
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
        return f"{raw.get('horizon_weeks', 13)}-week projected cash crunch in Week {raw.get('first_negative_week')} (trough {raw.get('currency')} {raw.get('trough_closing_cash')})"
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
        return f"{raw.get('horizon_weeks', 13)}-week forecast falls below the cash minimum in Week {raw.get('first_below_week') or raw.get('trough_week')}"
    if kind == "cashflow_stress_vulnerability":
        return f"{raw.get('horizon_weeks', 13)}-week cash stress test turns negative in Week {raw.get('first_negative_week')} under 14d AR delay"
    if kind == "counterparty_concentration_risk":
        return f"{raw.get('ledger_side', 'Counterparty')} concentration risk on {raw.get('counterparty')} ({raw.get('share_pct', '?')}%)"
    if kind == "vendor_bank_account_ping_pong":
        return f"Temporary bank account ping-pong cycle for {raw.get('vendor_name') or raw.get('vendor_id')}"
    if kind == "structured_cash_splitting_smurfing":
        return f"Several cash payments just under the Sec 40A(3) daily limit for {raw.get('vendor_name') or raw.get('vendor_key')}"
    if kind == "sec_269st_cash_receipt_limit_exceeded":
        return f"Cash receipt exceeding Sec 269ST limit (Rs 2 Lakhs) from {raw.get('customer_name') or raw.get('payer_name') or raw.get('vendor_name') or 'customer'}"
    if kind == "pass_through_layering_siphoning":
        return f"Money received and paid on within days to {raw.get('outflow_vendor_name') or raw.get('vendor_name') or 'counterparty'}"
    if kind == "circular_fund_flow_ring":
        parties = raw.get("ring_parties") or []
        ring_label = " -> ".join(str(p) for p in parties[:3]) if parties else (raw.get("vendor_name") or raw.get("id", fid))
        return f"Multi-hop circular fund-flow ring ({ring_label})"
    if kind == "vendor_category_scope_drift":
        return f"Sudden service-category drift for routine supplier {raw.get('vendor_name') or raw.get('vendor_key')}"
    if kind == "stale_unadjusted_vendor_advance":
        return f"Stale unadjusted vendor advance {raw.get('payment_id') or raw.get('id')} ({raw.get('age_days', '?')}d)"
    if kind == "period_end_credit_note_washing":
        return f"Period-end invoice {raw.get('invoice_id')} reversed early next quarter"
    if kind == "multi_signal_entity_convergence":
        kinds_cnt = len(raw.get("distinct_check_kinds") or [])
        return f"Multi-signal convergence ({kinds_cnt} checks) on {raw.get('vendor_name') or raw.get('display_name') or raw.get('entity_key')}"
    if kind == "repeat_actor_control_bypass":
        return f"Controls not followed on several records by '{raw.get('actor')}' ({raw.get('bypass_event_count', 0)} events)"
    if raw.get("repeated_file"):
        rows = f"{raw.get('repeated_rows')} repeated rows"
        if changed := raw.get("rows_that_differ"):
            return f"Was {raw['repeated_file']} loaded twice, with changes? ({rows}, {len(changed)} that changed)"
        if payees := raw.get("possibly_paid_twice_to"):
            others = f" and {len(payees) - 3} more" if len(payees) > 3 else ""
            return f"Was {raw['repeated_file']} loaded twice, or paid twice to {', '.join(payees[:3])}{others}? ({rows}, possible {raw.get('currency')} {raw.get('possible_overpayment')})"
        return f"Was {raw['repeated_file']} loaded twice? ({rows})"
    if raw.get("repeated_lines_in"):
        return f"Are the repeated rows in {raw['repeated_lines_in']} real? ({raw.get('repeated_rows')} repeated rows)"
    if payees := raw.get("paid_twice_to"):
        others = f" and {len(payees) - 1} more" if len(payees) > 1 else ""
        return f"Was {payees[0]}{others} paid twice? (possible {raw.get('currency')} {raw.get('excess_amount')})"
    if kind == "uk_invalid_vat_number":
        return f"UK VAT number '{raw.get('vat_number')}' did not pass the format screen on {raw.get('invoice_id', fid)}"
    if kind == "uk_vat_rate_anomaly":
        return f"UK VAT rate anomaly ({raw.get('rate_pct')}%) on {raw.get('invoice_id', fid)}"
    if kind == "uk_vat_return_mismatch":
        return f"UK VAT return mismatch ({raw.get('period')} {raw.get('box')})"
    if kind == "uk_paye_rti_mismatch":
        return f"UK PAYE/NIC RTI remittance mismatch ({raw.get('period')})"
    if kind == "uk_dormant_account_activity":
        return f"Non-exempt activity on dormant UK entity '{raw.get('entity')}'"
    if kind == "uk_blocked_input_vat":
        return f"UK input VAT that may be blocked on {raw.get('invoice_id', fid)}"
    if kind == "uk_vat_return_filed_late":
        return f"UK VAT return filed late ({raw.get('period')})"
    if kind == "uk_vat_payment_late":
        return f"UK VAT paid late ({raw.get('period')})"
    if kind == "uk_vat_registration_required":
        return f"UK VAT registration limit passed by '{raw.get('entity')}'"
    if kind == "uk_vat_registration_unclear":
        return f"UK VAT registration may be needed for '{raw.get('entity')}'"
    if kind == "uk_vat_registration_possibly_late":
        return f"UK VAT registration may have been late for '{raw.get('entity')}'"
    if kind == "uk_corporation_tax_provision_gap":
        return f"UK Corporation Tax provision differs from the estimate for '{raw.get('entity')}'"
    if kind == "uk_corporation_tax_filed_late":
        return f"UK Company Tax Return filed late for '{raw.get('entity')}'"
    if kind == "uk_corporation_tax_paid_late":
        return f"UK Corporation Tax paid late for '{raw.get('entity')}'"
    if kind == "uk_employment_allowance_over_limit":
        return f"UK Employment Allowance above the yearly limit ({raw.get('period')})"
    if kind == "uk_employer_ni_mismatch":
        return f"UK employer National Insurance difference for employee '{raw.get('employee_id')}' ({raw.get('period')})"
    if kind == "uk_minimum_wage_shortfall":
        return f"UK pay below the minimum wage for employee '{raw.get('employee_id')}' ({raw.get('period')})"
    if kind == "uk_pension_contribution_low":
        return f"UK pension contributions below the minimum for employee '{raw.get('employee_id')}' ({raw.get('period')})"
    if kind == "uae_invalid_trn":
        return f"Invalid UAE TRN '{raw.get('trn')}' on {raw.get('invoice_id', fid)}"
    if kind == "uae_vat_rate_anomaly":
        return f"UAE VAT rate anomaly ({raw.get('rate_pct')}%) on {raw.get('invoice_id', fid)}"
    if kind == "uae_vat_return_mismatch":
        return f"UAE VAT 201 return mismatch ({raw.get('period')})"
    if kind == "uae_corporate_tax_scope_unknown":
        return f"UAE Corporate Tax regime missing for '{raw.get('entity')}'"
    if kind == "uae_corporate_tax_provision_gap":
        return f"UAE Corporate Tax provision gap for '{raw.get('entity')}'"
    if kind == "uae_wps_salary_mismatch":
        return f"UAE WPS payroll transfer mismatch ({raw.get('period')})"
    if kind == "uae_wps_employee_mismatch" and not raw.get("employee_id"):
        return f"UAE payroll and transfer IDs to match up ({raw.get('period')})"
    if kind == "uae_wps_employee_mismatch":
        return f"UAE WPS pay difference for employee '{raw.get('employee_id')}' ({raw.get('period')})"
    if kind == "uae_wps_late_transfer":
        return f"UAE wages transferred late ({raw.get('period')})"
    if kind == "uae_vat_registration_required":
        return f"UAE VAT registration limit crossed by '{raw.get('entity')}'"
    if kind == "uae_vat_registration_unclear":
        return f"UAE VAT registration may be needed for '{raw.get('entity')}'"
    if kind == "uae_vat_voluntary_registration_available":
        return f"UAE voluntary VAT registration is open to '{raw.get('entity')}'"
    if kind == "uae_input_vat_without_supplier_trn":
        return f"UAE input VAT claimed without a supplier TRN on {raw.get('invoice_id', fid)}"
    if kind == "uae_blocked_input_vat":
        return f"UAE input VAT that may be blocked on {raw.get('invoice_id', fid)}"
    if kind == "uae_tax_invoice_issued_late":
        return f"UAE tax invoice issued late: {raw.get('invoice_id', fid)}"
    if kind == "uae_credit_note_issued_late":
        return f"UAE credit note issued late: {raw.get('invoice_id', fid)}"
    if kind == "uae_vat_registration_possibly_late":
        return f"UAE VAT registration may have been late for '{raw.get('entity')}'"
    if kind == "uae_small_business_relief_provision_conflict":
        return f"UAE tax provision recorded despite Small Business Relief for '{raw.get('entity')}'"
    if kind == "uae_vat_return_filed_late":
        return f"UAE VAT return filed late ({raw.get('period')})"
    if kind == "uae_small_business_relief_ineligible":
        return f"UAE Small Business Relief conditions not met by '{raw.get('entity')}'"
    if kind == "us_invalid_ein":
        return f"US taxpayer number did not pass the format check for {raw.get('vendor_name', fid)}"
    if kind == "us_1099_threshold_exception":
        return f"US 1099-NEC or 1099-MISC records incomplete for {raw.get('vendor_name', fid)} ({raw.get('tax_year', 'year unknown')})"
    if kind == "us_sales_tax_mismatch":
        return f"US state sales tax mismatch ({raw.get('state')})"
    if kind == "us_payroll_941_mismatch":
        return f"US Form 941 payroll deposit mismatch ({raw.get('period')})"
    if kind == "us_form_941_filed_late":
        return f"US Form 941 filed late ({raw.get('period')})"
    if kind == "us_fica_mismatch":
        return f"US payroll tax difference for employee '{raw.get('employee_id')}' ({raw.get('tax_year')})"
    if kind == "us_futa_mismatch":
        return f"US federal unemployment tax difference ({raw.get('tax_year')})"
    if kind == "us_corporate_tax_provision_gap":
        return f"US federal income tax provision gap for '{raw.get('entity')}'"
    if kind == "us_federal_minimum_wage_shortfall":
        return f"US pay below the federal minimum wage for employee '{raw.get('employee_id')}'"
    if kind == "us_mileage_rate_difference":
        return f"US mileage claims differ from the federal rate ({raw.get('period')})"
    if kind == "process_gap_missing_independent_receipt":
        return f"Missing independent receipt/acceptance in process chain ({raw.get('id', fid)})"
    if kind == "process_gap_unapproved_disbursement":
        return f"Disbursement without recorded approval ({raw.get('id', fid)})"
    if kind == "process_gap_same_actor_approval_release":
        return f"Same actor approved and released payment ({raw.get('id', fid)})"
    if kind == "process_gap_post_payment_approval":
        return f"Approval recorded after payment date ({raw.get('id', fid)})"
    if kind == "ar_credit_note_without_approver":
        return "Credit note with no approver on record"
    if kind.startswith(("payroll_pf_", "payroll_esi_")):
        return f"{'Provident fund' if kind.startswith('payroll_pf_') else 'ESI'} difference on the payroll register ({raw.get('id', fid)})"
    if kind == "collections_invoice_overallocated":
        return "Receipt allocations exceed the available invoice balance"
    if kind == "collections_receipt_overallocated":
        return "Invoice allocations exceed the recorded customer receipt"
    if kind == "collections_bank_credit_difference":
        return "Posted bank credit differs from the customer settlement"
    return f"{kind} ({raw.get('id', fid)})"


def _to_case_finding(raw: dict[str, Any], rank: int, fid: str, playbook: str) -> dict[str, Any]:
    kind = str(raw.get("kind") or "unknown")
    impact = raw.get("excess_amount")
    cur = raw.get("currency") if impact is not None else None
    summary = raw.get("calculation") or f"Detected {kind}."
    process_gap = bool(kind.startswith("process_gap_") and raw.get("gap_type"))
    return {
        "id": fid,
        "check_kind": kind,
        "rank": rank,
        "title": _build_title(raw, fid),
        "status": str(raw.get("status") or "unexplained_anomaly"),
        "evidence_confidence": str(raw.get("evidence_confidence") or "low"),
        "financial_impact": str(impact) if impact is not None and not process_gap else None,
        "currency": None if process_gap else cur,
        "summary": summary,
        "citations": list(raw.get("citations", [])),
        "calculations": [summary],
        "alternative_explanations": list(raw.get("alternative_explanations") or ["Requires operational verification."]),
        "missing_evidence": list(raw.get("missing_evidence") or raw.get("recommended_corroboration") or []),
        "hypothesis_ids": [],
        "playbook": playbook,
        **({
            "gap_type": raw["gap_type"],
            **({"payment_key": raw["payment_key"]} if raw.get("payment_key") else {}),
            "process_name": raw["process_name"],
            "recommended_control": raw["recommended_control"],
            **({"process_exposure": {"amount": str(impact), "currency": cur}} if impact is not None else {}),
        } if process_gap else {}),
        **({"review_scope": normalize_review_scope(raw["review_scope"])} if "review_scope" in raw else {}),
        **({"review_status": raw["review_status"]} if raw.get("review_status") == "unvalidated_pending_practitioner_review" else {}),
        **({"incident": incident_reference(raw["incident"])} if raw.get("incident") else {}),
        **({"decision": decision_reference(raw["decision"])} if raw.get("decision") else {}),
    }


_EXCEPTION_SCOPE: dict[str, set[str] | None] = {
    "recurring_vendor": {
        "exact_duplicate_invoice_or_payment",
        "possible_duplicate_without_invoice_reference",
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
        vk_up = vkey.upper()
        if vk_up.startswith("NAME:"):
            nm = normalize_name(vkey[5:])
            if nm:
                name_tokens.add(nm)
        else:
            raw_vk = (
                vkey[3:].strip()
                if vk_up.startswith("ID:")
                else (vkey[6:].strip() if vk_up.startswith("GSTIN:") else vkey)
            )
            if raw_vk:
                id_tokens.add(raw_vk.upper())
                nid = normalize_id(raw_vk)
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
        allowed_kinds = _EXCEPTION_SCOPE.get(ex_kind)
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


def _extract_tax_tokens(raw: dict[str, Any]) -> list[tuple[str, str]]:
    """Extract normalized jurisdiction tax identifiers (GSTIN, UK VAT, UAE TRN, US EIN)."""
    tokens: list[tuple[str, str]] = []
    for prefix, fields in (
        ("GSTIN", ("gstin",)),
        ("VAT", ("vat_number", "uk_vat_number")),
        ("TRN", ("trn", "uae_trn", "tax_registration_number")),
        ("EIN", ("ein", "us_ein")),
    ):
        for fld in fields:
            val = str(raw.get(fld) or "").strip().upper()
            if val:
                tokens.append((prefix, val))
                break
    return tokens


def _extract_entity_candidates(
    raw: dict[str, Any],
    name_to_id: dict[str, str],
    tax_id_to_id: dict[tuple[str, str], str] | None = None,
) -> list[tuple[str, str]]:
    """Extract canonicalized entity (key, display_name) pairs from a check finding."""
    results: list[tuple[str, str]] = []
    seen_keys: set[str] = set()

    disp_fallback = str(
        raw.get("outflow_vendor_name")
        or raw.get("vendor_name")
        or raw.get("employee_name")
        or raw.get("customer_name")
        or raw.get("entity")
        or raw.get("company_name")
        or raw.get("party")
        or raw.get("counterparty")
        or ""
    ).strip()

    for id_fld in ("vendor_id", "outflow_vendor_id", "employee_id", "customer_id", "deductor_tan"):
        val = str(raw.get(id_fld) or "").strip()
        if val and val.lower() not in _GENERIC_ENTITY_NAMES:
            key = f"ID:{val.upper()}"
            if key not in seen_keys:
                seen_keys.add(key)
                results.append((key, disp_fallback or val))

    for key_fld in ("vendor_key", "employee_key"):
        vkey = str(raw.get(key_fld) or "").strip()
        if vkey.upper().startswith("ID:"):
            raw_id = vkey[3:].strip()
            if raw_id and raw_id.lower() not in _GENERIC_ENTITY_NAMES:
                key = f"ID:{raw_id.upper()}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    results.append((key, disp_fallback or raw_id))

    v_ids = [str(x or "").strip() for x in (raw.get("vendor_ids") or [])]
    v_names = [str(x or "").strip() for x in (raw.get("vendor_names") or [])]
    for idx, vid in enumerate(v_ids):
        if vid and vid.lower() not in _GENERIC_ENTITY_NAMES:
            key = f"ID:{vid.upper()}"
            if key not in seen_keys:
                seen_keys.add(key)
                disp = v_names[idx] if idx < len(v_names) and v_names[idx] else (disp_fallback or vid)
                results.append((key, disp))

    if not results:
        tax_tokens = _extract_tax_tokens(raw)
        cand_names: list[str] = []
        if vkey.upper().startswith("NAME:"):
            cand_names.append(vkey[5:].strip())
        ekey_raw = str(raw.get("employee_key") or "").strip()
        if ekey_raw.upper().startswith("NAME:"):
            cand_names.append(ekey_raw[5:].strip())
        for n_fld in ("outflow_vendor_name", "vendor_name", "employee_name", "employee", "customer_name", "entity", "company_name", "party", "counterparty"):
            nv = str(raw.get(n_fld) or "").strip()
            if nv:
                cand_names.append(nv)
        cand_names.extend(v_names)

        resolved_from_tax = next(
            (tax_id_to_id[tok] for tok in tax_tokens if tax_id_to_id and tok in tax_id_to_id),
            None,
        )
        primary_tax_key = f"{tax_tokens[0][0]}:{tax_tokens[0][1]}" if tax_tokens else ""
        for nm in cand_names:
            norm = normalize_name(nm)
            if not norm or norm.lower() in _GENERIC_ENTITY_NAMES:
                continue
            key = name_to_id.get(norm) or resolved_from_tax or (primary_tax_key or f"NAME:{norm}")
            if key not in seen_keys:
                seen_keys.add(key)
                results.append((key, nm))

        if not results and tax_tokens:
            key = resolved_from_tax or primary_tax_key
            seen_keys.add(key)
            results.append((key, disp_fallback or tax_tokens[0][1]))

    return results


def _compute_detective_correlations(
    raw_items: list[dict[str, Any]],
    case_findings: list[dict[str, Any]],
    family_by_obj: dict[int, str],
) -> dict[str, Any]:
    """Correlate findings across independent checks by entity and actor, and classify pattern tiers."""
    name_to_id: dict[str, str] = {}
    tax_id_to_id: dict[tuple[str, str], str] = {}
    for raw in raw_items:
        vid_key = ""
        for id_fld in ("vendor_id", "outflow_vendor_id"):
            val = str(raw.get(id_fld) or "").strip()
            if val and val.lower() not in _GENERIC_ENTITY_NAMES:
                vid_key = f"ID:{val.upper()}"
                break
        if not vid_key:
            vk = str(raw.get("vendor_key") or "").strip()
            if vk.upper().startswith("ID:"):
                raw_vk = vk[3:].strip()
                if raw_vk and raw_vk.lower() not in _GENERIC_ENTITY_NAMES:
                    vid_key = f"ID:{raw_vk.upper()}"
        if vid_key:
            for n_fld in ("vendor_name", "outflow_vendor_name", "entity", "company_name"):
                nm = normalize_name(str(raw.get(n_fld) or ""))
                if nm and nm.lower() not in _GENERIC_ENTITY_NAMES and nm not in name_to_id:
                    name_to_id[nm] = vid_key
            for tok in _extract_tax_tokens(raw):
                if tok not in tax_id_to_id:
                    tax_id_to_id[tok] = vid_key

    entity_buckets: dict[str, list[tuple[dict[str, Any], dict[str, Any], str, str]]] = defaultdict(list)
    actor_buckets: dict[str, list[tuple[dict[str, Any], dict[str, Any], str]]] = defaultdict(list)
    finding_profiles: dict[str, dict[str, Any]] = {}
    tier_counts = {
        PATTERN_TIER_CONCEALMENT: 0,
        PATTERN_TIER_NEGLIGENCE: 0,
        PATTERN_TIER_CLERICAL: 0,
    }

    for raw, cf in zip(raw_items, case_findings):
        kind = str(raw.get("kind") or cf.get("check_kind") or "")
        fam = family_by_obj.get(id(raw)) or _infer_check_family("", kind)
        tier = classify_pattern_tier(kind)
        tier_counts[tier] += 1
        finding_profiles[cf["id"]] = {
            "check_kind": kind,
            "check_family": fam,
            "pattern_tier": tier,
        }

        for ekey, edisp in _extract_entity_candidates(raw, name_to_id, tax_id_to_id):
            entity_buckets[ekey].append((raw, cf, fam, edisp))

        if kind in _CONTROL_BYPASS_KINDS:
            raw_actors: list[str] = []
            for afld in ("actor", "created_by", "approved_by", "approved_by_change", "approved_by_revert", "posted_by"):
                aval = str(raw.get(afld) or "").strip()
                if aval:
                    raw_actors.append(aval)
            for aval in raw.get("actors") or []:
                sval = str(aval or "").strip()
                if sval:
                    raw_actors.append(sval)
            seen_actors_on_item: set[str] = set()
            for aval in raw_actors:
                norm_a = " ".join(aval.strip().lower().split())
                if norm_a in _GENERIC_ACTOR_NAMES or norm_a in seen_actors_on_item:
                    continue
                seen_actors_on_item.add(norm_a)
                actor_buckets[norm_a].append((raw, cf, aval.strip()))

    entity_convergence: list[dict[str, Any]] = []
    for ekey, entries in sorted(entity_buckets.items()):
        distinct_kinds = sorted({str(cf.get("check_kind") or "") for _, cf, _, _ in entries if cf.get("check_kind")})
        distinct_fams = sorted({fam for _, _, fam, _ in entries if fam})
        if len(distinct_kinds) < 3 or len(distinct_fams) < 2:
            continue
        disp = next((edisp for _, _, _, edisp in entries if edisp and edisp != ekey), ekey)
        fids: list[str] = []
        seen_fids: set[str] = set()
        merged_cits: list[dict[str, Any]] = []
        linked_findings: list[dict[str, Any]] = []
        for _, cf, _, _ in entries:
            fid = cf["id"]
            if fid in seen_fids:
                continue
            seen_fids.add(fid)
            fids.append(fid)
            merged_cits = _merge_citations(merged_cits, cf.get("citations", []))
            linked_findings.append(cf)

        exp_by_cur = largest_active_impact_by_currency(linked_findings)
        exp_formatted = {c: fmt_report_amount(a, c) for c, a in sorted(exp_by_cur.items())}
        exp_prose = ", ".join(f"{c} {v}" for c, v in exp_formatted.items()) or "unquantified"
        entity_convergence.append(
            {
                "entity_key": ekey,
                "display_name": disp,
                "distinct_check_kinds": distinct_kinds,
                "distinct_check_families": distinct_fams,
                "finding_ids": fids,
                "finding_count": len(fids),
                "largest_flagged_amount_by_currency": exp_formatted,
                "pattern_tier": PATTERN_TIER_NEGLIGENCE,
                "citations": merged_cits,
                "summary": (
                    f"Entity '{disp}' triggered {len(distinct_kinds)} distinct verification checks "
                    f"({', '.join(distinct_kinds)}) across {len(distinct_fams)} check families "
                    f"({', '.join(distinct_fams)}). Largest individual flagged amount per currency: {exp_prose}."
                ),
                "alternative_explanations": [
                    "Systemic master-data migration defect or onboarding backlog affecting multiple checks for one active supplier.",
                    "Legitimate urgent vendor engagement processed outside standard ERP workflow pending retroactive cleanup.",
                ],
                "recommended_corroboration": [
                    "Conduct holistic vendor-file review: MCA DIN/director ownership links, physical premise/GST verification, and bank UTR beneficiary trace.",
                    "Trace end-to-end transaction trail from requisition through GRN/service receipt before further disbursements.",
                ],
            }
        )
    entity_convergence.sort(key=lambda e: (-len(e["distinct_check_kinds"]), -e["finding_count"], e["entity_key"]))

    actor_patterns: list[dict[str, Any]] = []
    for norm_a, actor_entries in sorted(actor_buckets.items()):
        disp_actor = actor_entries[0][2]
        events: set[tuple[str, str]] = set()
        distinct_recs: set[str] = set()
        actor_kinds: set[str] = set()
        actor_fids: list[str] = []
        actor_seen_fids: set[str] = set()
        actor_cits: list[dict[str, Any]] = []
        for raw, cf, _ in actor_entries:
            kind = str(cf.get("check_kind") or "")
            actor_kinds.add(kind)
            fid = cf["id"]
            if fid not in actor_seen_fids:
                actor_seen_fids.add(fid)
                actor_fids.append(fid)
            actor_cits = _merge_citations(actor_cits, cf.get("citations", []))
            rids: list[str] = []
            for lf in ("record_ids", "journal_ids"):
                for v in raw.get(lf) or []:
                    sv = str(v or "").strip()
                    if sv:
                        rids.append(sv)
            for sf in ("record_id", "journal_id", "payment_id", "invoice_id"):
                sv = str(raw.get(sf) or "").strip()
                if sv:
                    rids.append(sv)
            if not rids:
                rids = [fid]
            for rid in rids:
                events.add((kind, rid))
                distinct_recs.add(rid)
        if len(events) < 3 or len(distinct_recs) < 2:
            continue
        sorted_kinds = sorted(actor_kinds)
        sorted_recs = sorted(distinct_recs)
        actor_patterns.append(
            {
                "actor": disp_actor,
                "actor_key": norm_a,
                "bypass_event_count": len(events),
                "distinct_check_kinds": sorted_kinds,
                "finding_ids": actor_fids,
                "record_ids": sorted_recs,
                "pattern_tier": PATTERN_TIER_NEGLIGENCE,
                "citations": actor_cits,
                "summary": (
                    f"Actor '{disp_actor}' appears on {len(events)} records where a control was not followed, on {len(sorted_recs)} "
                    f"distinct record(s) ({', '.join(sorted_kinds)}), so the same control may need attention."
                ),
                "alternative_explanations": [
                    "Understaffed finance team or temporary leave cover where one supervisor held combined maker/checker rights.",
                    "Unconfigured ERP segregation-of-duties roles during transition or bulk period-close adjustments.",
                ],
                "recommended_corroboration": [
                    "Inspect ERP user-role privilege assignments, approval-matrix configuration, and offline sign-off emails for each cited record.",
                    "Re-perform sample substantive verification over unrelated transactions approved by the same user ID.",
                ],
            }
        )
    actor_patterns.sort(key=lambda a: (-a["bypass_event_count"], a["actor_key"]))

    return {
        "entity_convergence": entity_convergence,
        "actor_control_bypass_patterns": actor_patterns,
        "tier_counts": tier_counts,
        "finding_pattern_profiles": finding_profiles,
    }


def consolidate_check_results(
    results: list[dict[str, Any]],
    *,
    playbook: str = "",
    profile: dict[str, Any] | None = None,
    emit_correlation_findings: bool = False,
    incident_links: list[dict[str, Any]] | None = None,
    incident_link_error: str = "",
) -> dict[str, Any]:
    """Deduplicate overlapping findings across checks, apply profile exceptions, and rank leads."""
    dup_by_sig: dict[tuple[str, _SourceClaim], dict[str, Any]] = {}
    exact_duplicate_claims: dict[int, _SourceClaim] = {}
    consolidated_raw: list[dict[str, Any]] = []
    deferred_matches: list[tuple[dict[str, Any], _SourceClaim | None]] = []
    coverage_seen: set[tuple[str, str, str, str]] = set()
    coverage_items: list[dict[str, Any]] = []
    prompt_warnings: list[dict[str, Any]] = []
    family_by_obj: dict[int, str] = {}
    lookalikes_count = 0
    review_results: dict[tuple[str, str, str, str], tuple[dict[str, Any], bool]] = {}

    for res in results:
        check_name = res.get("check", "")
        # The current bank review receipt owns these outcomes in the case report.
        if check_name == "bank_patterns":
            continue
        lookalikes_count += len(res.get("lookalikes_filtered", []))
        prompt_warnings.extend(res.get("untrusted_text_warnings", []))
        for cov in res.get("coverage_limitations", []):
            if (check_name == "cfo_cashflow" and cov.get("kind") == "opening_cash_balance_missing"
                    and res.get("review_scope") and res["review_scope"].get("currency") == cov.get("currency")):
                cov = {**cov, "review_scope": res["review_scope"], "balance_date": res["parameters"]["as_of_date"]}
            if check_name == "profitability" and cov.get("allocation_basis") and res.get("review_scope"):
                cov = {**cov, "review_scope": res["review_scope"]}
            if (check_name == "payroll" and cov.get("kind") == "bank_payments_missing" and res.get("review_scope")
                    and (digest := res.get("parameters", {}).get("register_sha256"))):
                cov = {**cov, "review_scope": res["review_scope"], "register_sha256": digest}
            key = (str(cov.get("kind") or ""), str(cov.get("detail") or ""), str(cov.get("allocation_basis") or cov.get("register_sha256") or ""),
                   json.dumps(cov.get("review_scope") or {}, sort_keys=True))
            if key not in coverage_seen:
                coverage_seen.add(key)
                coverage_items.append(cov)

        for f in res.get("findings", []):
            kind = str(f.get("kind") or "")
            fam = _infer_check_family(check_name, kind)
            if check_name in _DECISION_CHECKS:
                _select_review_result(review_results, {**f, "check_kind": kind}, cleared=False)
            elif check_name == "duplicates":
                claim = _source_claim(res, f)
                sig_key = (kind, claim) if claim is not None else None
                if sig_key is not None and sig_key in dup_by_sig:
                    dup_by_sig[sig_key]["citations"] = _merge_citations(
                        dup_by_sig[sig_key].get("citations", []), f.get("citations", [])
                    )
                else:
                    copy = dict(f)
                    copy["citations"] = list(f.get("citations", []))
                    if sig_key is not None:
                        dup_by_sig[sig_key] = copy
                    if claim is not None and kind == "exact_duplicate_invoice_or_payment":
                        exact_duplicate_claims[id(copy)] = claim
                    family_by_obj[id(copy)] = fam
                    consolidated_raw.append(copy)
            elif check_name == "match" and kind == "overpayment":
                family_by_obj[id(f)] = fam
                deferred_matches.append((f, _source_claim(res, f, payments_only=True)))
            else:
                family_by_obj[id(f)] = fam
                consolidated_raw.append(f)
        if check_name in _DECISION_CHECKS:
            for cleared in res.get("cleared_reviews", []):
                _select_review_result(review_results, cleared, cleared=True)

    cleared_reviews = []
    for record, cleared_flag in review_results.values():
        if cleared_flag:
            cleared_reviews.append(record)
        else:
            family_by_obj[id(record)] = "operational-review"
            consolidated_raw.append(record)

    profile_exceptions = list((profile or {}).get("benign_exceptions") or [])
    active_raw: list[dict[str, Any]] = []
    exceptions_applied: list[dict[str, Any]] = []
    active_duplicates: dict[_SourceClaim, dict[str, Any]] = {}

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
            if (claim := exact_duplicate_claims.get(id(item))) is not None:
                active_duplicates[claim] = item

    for mf, claim in deferred_matches:
        matched_dup = active_duplicates.get(claim) if claim is not None else None
        if matched_dup is not None:
            matched_dup["citations"] = _merge_citations(
                matched_dup.get("citations", []), mf.get("citations", [])
            )
            reconciliation = str(mf.get("calculation") or "")
            duplicate_calculation = str(matched_dup.get("calculation") or "")
            if reconciliation and reconciliation not in duplicate_calculation:
                matched_dup["calculation"] = f"{duplicate_calculation.rstrip('.')}. {reconciliation}"
            matched_dup["alternative_explanations"] = list(dict.fromkeys([
                *matched_dup.get("alternative_explanations", []), *mf.get("alternative_explanations", []),
            ]))
            continue
        matched_ex = _match_benign_exception(mf, profile_exceptions)
        if matched_ex is not None:
            exceptions_applied.append(
                {
                    "exception_id": matched_ex.get("id", ""),
                    "exception_kind": matched_ex.get("kind", "other"),
                    "subject": matched_ex.get("subject", ""),
                    "approved_by": matched_ex.get("approved_by", ""),
                    "reason": matched_ex.get("reason", ""),
                    "suppressed_finding_kind": str(mf.get("kind") or "unknown"),
                    "suppressed_finding_id": str(mf.get("id") or ""),
                    "citations": list(mf.get("citations", [])),
                }
            )
            lookalikes_count += 1
        else:
            active_raw.append(mf)

    active_raw.sort(key=_rank_key)

    substantive_findings: list[dict[str, Any]] = []
    obj_id_by_tmp_fid: dict[str, int] = {}
    seq = 0
    for seq, item in enumerate(active_raw, start=1):
        tmp_fid = f"F-{seq:03d}"
        obj_id_by_tmp_fid[tmp_fid] = id(item)
        finding = _to_case_finding(item, seq, tmp_fid, playbook)
        finding["check_family"] = family_by_obj[id(item)]
        substantive_findings.append(finding)

    detective_correlations = _compute_detective_correlations(active_raw, substantive_findings, family_by_obj)

    if emit_correlation_findings and (
        detective_correlations["entity_convergence"] or detective_correlations["actor_control_bypass_patterns"]
    ):
        promoted_raw: list[dict[str, Any]] = []
        for ec in detective_correlations["entity_convergence"]:
            p_raw = {
                "kind": "multi_signal_entity_convergence",
                "status": "unexplained_anomaly",
                "evidence_confidence": "medium",
                "entity_key": ec["entity_key"],
                "display_name": ec["display_name"],
                "vendor_name": ec["display_name"],
                "distinct_check_kinds": ec["distinct_check_kinds"],
                "distinct_check_families": ec["distinct_check_families"],
                "largest_flagged_amount_by_currency": ec["largest_flagged_amount_by_currency"],
                "currency": None,
                "excess_amount": None,
                "calculation": ec["summary"],
                "citations": ec["citations"],
                "alternative_explanations": ec["alternative_explanations"],
                "recommended_corroboration": ec["recommended_corroboration"],
            }
            family_by_obj[id(p_raw)] = "triage_correlation"
            promoted_raw.append(p_raw)
        for ac in detective_correlations["actor_control_bypass_patterns"]:
            a_raw = {
                "kind": "repeat_actor_control_bypass",
                "status": "unexplained_anomaly",
                "evidence_confidence": "medium",
                "actor": ac["actor"],
                "bypass_event_count": ac["bypass_event_count"],
                "distinct_check_kinds": ac["distinct_check_kinds"],
                "record_ids": ac["record_ids"],
                "currency": None,
                "excess_amount": None,
                "calculation": ac["summary"],
                "citations": ac["citations"],
                "alternative_explanations": ac["alternative_explanations"],
                "recommended_corroboration": ac["recommended_corroboration"],
            }
            family_by_obj[id(a_raw)] = "triage_correlation"
            promoted_raw.append(a_raw)

        combined_raw = list(active_raw) + promoted_raw
        combined_raw.sort(key=_rank_key)
        substantive_findings = []
        seq = 0
        new_fid_by_obj_id: dict[int, str] = {}
        new_profiles: dict[str, dict[str, Any]] = {}
        for item in combined_raw:
            seq += 1
            new_fid = f"F-{seq:03d}"
            new_fid_by_obj_id[id(item)] = new_fid
            cf = _to_case_finding(item, seq, new_fid, playbook)
            substantive_findings.append(cf)
            fam_val = family_by_obj.get(id(item)) or _infer_check_family("", cf["check_kind"])
            new_profiles[new_fid] = {
                "check_kind": cf["check_kind"],
                "check_family": fam_val,
                "pattern_tier": classify_pattern_tier(cf["check_kind"]),
            }

        for grp_key in ("entity_convergence", "actor_control_bypass_patterns"):
            for entry in detective_correlations[grp_key]:
                entry["finding_ids"] = [
                    new_fid_by_obj_id.get(obj_id_by_tmp_fid.get(old_fid, -1), old_fid)
                    for old_fid in entry.get("finding_ids", [])
                ]
        detective_correlations["finding_pattern_profiles"] = new_profiles
        for p_item in promoted_raw:
            detective_correlations["tier_counts"][classify_pattern_tier(p_item["kind"])] += 1

    if incident_links:
        # Publish the optional grouping only if the full index can be applied.
        linked = [dict(finding) for finding in substantive_findings]
        try:
            bind_incident_links(linked, incident_links)
        except FinDataError as exc:
            incident_link_error = str(exc)
        else:
            substantive_findings = linked
    if incident_link_error:
        coverage_items.append({
            "kind": "incident_links_unavailable",
            "detail": (
                f"Optional source-row links were skipped. {incident_link_error} "
                "The individual findings are available. Check the source-row index before using it to group them."
            ),
        })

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
                "coverage_gap": True,
                **({"review_scope": cov["review_scope"], "balance_date": cov["balance_date"]}
                   if ckind == "opening_cash_balance_missing" and cov.get("review_scope") and cov.get("balance_date") else {}),
                **({"review_scope": cov["review_scope"], "allocation_basis": cov["allocation_basis"]}
                   if cov.get("allocation_basis") and cov.get("review_scope") else {}),
                **({"review_scope": cov["review_scope"], "register_sha256": cov["register_sha256"]}
                   if ckind == "bank_payments_missing" and cov.get("register_sha256") and cov.get("review_scope") else {}),
            }
        )

    all_findings = substantive_findings + insufficient_findings
    return {
        "playbook": playbook,
        "substantive_count": sum(f["status"] != "insufficient_evidence" for f in all_findings),
        "insufficient_evidence_count": sum(f["status"] == "insufficient_evidence" for f in all_findings),
        "lookalikes_filtered_count": lookalikes_count,
        "profile_exceptions_applied_count": len(exceptions_applied),
        "profile_exceptions_applied": exceptions_applied,
        "untrusted_text_warnings_count": len(prompt_warnings),
        "untrusted_text_warnings": prompt_warnings,
        "detective_correlations": detective_correlations,
        "cleared_reviews": cleared_reviews,
        "findings": all_findings,
    }


def _select_review_result(
    results: dict[tuple[str, str, str, str], tuple[dict[str, Any], bool]],
    raw: dict[str, Any], *, cleared: bool,
) -> None:
    record = {**raw, "incident": incident_reference(raw["incident"]), "decision": decision_reference(raw["decision"])}
    key = operational_review_key(record)
    previous = results.get(key)
    as_of = record["decision"]["as_of"]
    if previous is None or as_of > previous[0]["decision"]["as_of"]:
        results[key] = (record, cleared)
    elif as_of == previous[0]["decision"]["as_of"] and (record, cleared) != previous:
        raise FinDataError("Conflicting operational review results on the same date. Use the verified snapshot.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Consolidate FinDet check JSON outputs into ranked findings.")
    parser.add_argument("--input", action="append", required=True, help="Path to JSON output from verify_checks.py.")
    parser.add_argument("--incident-links", default="", help="Optional source-row index mapping detector findings to scoped incidents.")
    parser.add_argument("--playbook", default="", help="Playbook name to attach to findings.")
    parser.add_argument("--case-dir", default="", help="Optional case directory to persist findings and log triage.")
    parser.add_argument("--task-id", default="", help="Associate triage with an existing task in --case-dir.")
    parser.add_argument("--profile-dir", default="", help="Optional company profile directory to apply benign exceptions.")
    parser.add_argument("--out", default="", help="Optional path to write consolidated triage JSON.")
    parser.add_argument(
        "--emit-correlation-findings",
        action="store_true",
        help="Also promote cross-signal entity convergence and repeat-actor bypass clusters into ranked findings.",
    )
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
        task_id = require_case_task(args.case_dir, args.task_id)
        profile = load_profile(Path(args.profile_dir)) if args.profile_dir else None
        inputs = [*args.input, *([args.incident_links] if args.incident_links else [])]
        out_p = workspace_output_path(args.out, args.case_dir) if args.out else None
        if out_p is not None:
            protect_inputs(out_p, inputs)
            check_safe_private_dir(out_p.parent, allow_non_private=args.allow_non_private_dir)
        loaded: list[dict[str, Any]] = []
        for raw_path in args.input:
            p = Path(raw_path).expanduser()
            if not p.exists():
                raise FileNotFoundError(f"Check output file not found: {p}")
            text, _ = read_text_auto(p)
            loaded.append(json.loads(text, parse_float=Decimal))

        incident_links = None
        incident_link_error = ""
        if args.incident_links:
            try:
                incident_links = load_records(args.incident_links)
            except (OSError, FinDataError, UnicodeError, json.JSONDecodeError):
                incident_link_error = "The supplied incident index could not be read."
            else:
                if not incident_links:
                    incident_link_error = "The supplied incident index contains no rows."
        triaged = consolidate_check_results(
            loaded,
            playbook=args.playbook,
            profile=profile,
            emit_correlation_findings=args.emit_correlation_findings,
            incident_links=incident_links,
            incident_link_error=incident_link_error,
        )

        if args.case_dir:
            case_dir = Path(args.case_dir).expanduser()
            working_dir = workspace_output_path("working", case_dir)
            workspace_output_path("working/correlations.json", case_dir)
            protect_inputs(working_dir / "correlations.json", inputs)
            correlations = triaged["detective_correlations"]
            with dir_lock(case_dir):
                forecasts = [path for path, check in zip(args.input, loaded) if check.get("check") == "cfo_cashflow"]
                profits = [path for path, check in zip(args.input, loaded) if check.get("check") == "profitability"]
                payrolls = [path for path, check in zip(args.input, loaded) if check.get("check") == "payroll"]
                processes = [path for path, check in zip(args.input, loaded) if check.get("check") == "process_gaps"]
                remapped = save_triage_findings(case_dir, triaged["findings"], cleared_reviews=triaged["cleared_reviews"], check_files=args.input,
                                                process_path=processes[0] if len(processes) == 1 and any(
                                                    check.get("approval_corrections") for check in loaded) else None,
                                                payroll_path=payrolls[0] if len(payrolls) == 1 else None,
                                                forecast_path=forecasts[0] if len(forecasts) == 1 else None,
                                                profitability_path=profits[0] if len(profits) == 1 else None)
                for group in ("entity_convergence", "actor_control_bypass_patterns"):
                    for cluster in correlations[group]:
                        cluster["finding_ids"] = list(dict.fromkeys(remapped[fid] for fid in cluster["finding_ids"] if fid in remapped))
                correlations["finding_pattern_profiles"] = {
                    remapped[fid]: item for fid, item in correlations["finding_pattern_profiles"].items() if fid in remapped
                }
                previous = recorded_connections(read_case_correlations(case_dir)) - recorded_connections(correlations)
                if previous:
                    correlations["previous_connections"] = [
                        {"kind": kind, "finding_ids": list(ids)} for kind, ids in sorted(previous)
                    ]
                working_dir.mkdir(parents=True, exist_ok=True)
                corr_serialized = json.dumps(correlations, indent=2, ensure_ascii=False, default=str) + "\n"
                atomic_write_text(working_dir / "correlations.json", corr_serialized)
            append_journal_entry(
                case_dir,
                {
                    "action": "triage",
                    **({"task_id": task_id} if task_id else {}),
                    "tool": "triage.py",
                    "playbook": args.playbook,
                    "inputs": inputs,
                    "outputs": {
                        "substantive_count": triaged["substantive_count"],
                        "insufficient_evidence_count": triaged["insufficient_evidence_count"],
                        "lookalikes_filtered_count": triaged["lookalikes_filtered_count"],
                        "profile_exceptions_applied_count": triaged["profile_exceptions_applied_count"],
                        "untrusted_text_warnings_count": triaged["untrusted_text_warnings_count"],
                        "entity_convergence_count": len(triaged["detective_correlations"]["entity_convergence"]),
                        "actor_bypass_pattern_count": len(
                            triaged["detective_correlations"]["actor_control_bypass_patterns"]
                        ),
                        "out_file": str(working_dir / "correlations.json"),
                    },
                    "summary": (
                        f"Triaged {len(loaded)} check output(s) into "
                        f"{triaged['substantive_count']} substantive and "
                        f"{triaged['insufficient_evidence_count']} insufficient-evidence finding(s); "
                        f"correlations: {len(triaged['detective_correlations']['entity_convergence'])} entity, "
                        f"{len(triaged['detective_correlations']['actor_control_bypass_patterns'])} actor pattern(s)."
                    ),
                },
            )
            if processes or any(finding.get("gap_type") for finding in triaged["findings"]):
                sync_case_to_state_store(case_dir, preserve_existing_company=True)

        serialized = json.dumps(triaged, indent=2, ensure_ascii=False, default=str) + "\n"
        if out_p is not None:
            atomic_write_text(out_p, serialized)
    except (FinDataError, CaseError, FileNotFoundError, OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    print(serialized, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
