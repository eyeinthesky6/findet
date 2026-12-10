# SME Fraud Case Library, Control Matrix & OCP 73-Indicator Coverage

Reference guide for Issue #30: links documented SME control failures and Open Contracting Partnership (OCP) procurement red flags to FinDet's deterministic capabilities. Never treat a red flag or statistical anomaly as proof of guilt.

---

## 1. Documented SME Fraud & Control-Failure Case Library

| Case / Source | Jurisdiction & Status | Business Process & Control Failure | FinDet Detection Lens & Checks | Benign Alternatives to Test |
| --- | --- | --- | --- | --- |
| [DOJ SDIN (Jun 2017): Bookkeeper charged in alleged $1.8M small-business embezzlement](https://www.justice.gov/usao-sdin/pr/bookkeeper-charged-stealing-18-million-small-business) | US (criminal charge; allegations, not civil template) | Single bookkeeper held both ledger recording and bank disbursement access; reported books diverged from bank movements | `bank-close` (direct bank-to-cash-book tie-out), `process-gaps` (`process_gap_same_actor_approval_release`), `controller` | Outsourced/founder dual role with independent owner bank-statement sign-off |
| [DOJ CT (Aug 2020): Outside bookkeeper sentenced ($396k+ across small-business clients)](https://www.justice.gov/usao-ct/pr/norwalk-bookkeeper-sentenced-prison-fraud-and-tax-offenses) | US (sentencing release) | Outsourced bookkeeper routed client funds without independent payee/bank verification | `vendors` (`beneficiary_account_mismatch`, `shared_beneficiary_or_tax_id`), `bank-activity`, `process-gaps` | Approved intermediary/factoring payee or parent-company treasury pooling |
| [ACFE Fraud Magazine (Jul/Aug 2013): Family-owned manufacturer investigation ($400k+)](https://cms.acfe.com/fraud-magazine/all-issues/issue/article?s=2013-julyaug-fraud-investigation-into-family-business) | US (practitioner case study) | Unreliable supporting financial records and unverified delegated financial authority | `invoice-forensics` (tampering/metadata), `bank-activity`, `forensics` (`unbalanced_journal_entry`), `operational-review` | Clerical misfiling or delayed month-end accrual reversal |
| **India-First SME Patterns (Synthetic Pilot Library)** | IN (synthetic pilot cases in `eval/generate_synthetic_cases.py`; not real-world prevalence) | Vendor bank change by same maker/approver; split POs below approval limit; GSTR-2B claimed without physical delivery; post-exit salary payouts | `vendors` (`self_approved_bank_change_payout`), `completeness` (`possible_approval_threshold_splitting`), `gst-itc --receipt-evidence`, `payroll` | Emergency split shipment, CFO-approved bank update, delayed F&F/gratuity payout |

---

## 2. OCP 73 Procurement Red Flags — Private-SME Applicability Matrix

Open Contracting Partnership ([2024 Red Flags Guide](https://www.open-contracting.org/resources/red-flags-in-public-procurement-a-guide-to-using-data-to-detect-and-mitigate-risks/)) catalogs 73 public-procurement indicators across planning, tendering, evaluation, award, and contract implementation. FinDet maps them to private SME applicability rather than blindly flagging missing public-tender fields:

| OCP Stage / Group | Indicator Coverage in FinDet | Status & Mapping |
| --- | --- | --- |
| **Planning & Splitting (e.g., split tenders / purchases below threshold)** | `completeness.py` (`possible_approval_threshold_splitting`), `process_gaps.py` (`process_gap_unapproved_disbursement`) | **Implemented** for PO/invoice threshold splitting; public budget-publication indicators (`planning`) marked `not_applicable_to_private_sme`. |
| **Tendering & Bid Collusion (single bid, identical bid prices, sequential/shared contact/bank/IP among bidders, tight bid windows)** | `procurement.py` (`check_procurement_bids`: single-bidder, identical/near-identical bid amounts, shared bidder phone/email/address/bank/tax ID, bidder-employee overlap) | **Implemented / Partial** for private RFQ/bid sheets; public portal notice/publication-period flags require OCDS JSONL (`ocdscardinal` optional adapter). |
| **Supplier / Conflict of Interest (shared identifiers, shell vendors, disqualified/unregistered suppliers, sudden vendor bank changes)** | `vendors.py` (`shared_beneficiary_or_tax_id`, `vendor_employee_*`, `beneficiary_account_mismatch`, `self_approved_bank_change_payout`, `unregistered_or_inactive_vendor_payment`), `forensics.py` (`vendor_impersonation_lookalike`) | **Implemented** across private vendor masters, HR rosters, and payment logs. |
| **Award Concentration & Price/Quantity Overruns (contract amendments, unit-rate escalation, unbacked price changes)** | `discrepancies.py` (`check_amount_qty_rate`), `spend_channels.py` (`counterparty_concentration_risk`, `vendor_spend_spike`), `operational_review.py` (`delay_deduction_recovery`, `repair_rate`) | **Implemented** for PO-to-invoice rate/qty variances and spend concentration; public award-protest/debarment feeds remain `absent_needs_external_feed`. |
| **Contract Implementation & Payment (invoices without GRN/delivery, duplicate payments, round-sum unbacked payouts, post-payment approvals)** | `matching.py`, `duplicates.py`, `process_gaps.py` (`process_gap_missing_independent_receipt`, `process_gap_post_payment_approval`), `forensics.py` (`round_sum_high_value_anomalies`, `pass_through_layering_siphoning`) | **Implemented** from 1-file bank exports upward without requiring a formal OCDS event log. |
