# GSTR-2B vs. Purchase Register (ITC Reconciliation)

## Trigger
Compare books and GSTR-2B exports to investigate GST input tax credit differences. Use the actual period and version of each record.

## Scope & CA Boundary
FinDet automates deterministic matching, formatting normalization (`INV/001` vs `1`), GSTIN syntax validation, ₹1 rounding tolerance, and supplier follow-up lists. Follow the [investigation boundary](../references/jurisdiction-packs.md#investigation-only). Keep eligibility, reversals and any proposed IMS actions for review by a Chartered Accountant. Leave filing and all portal changes to authorized people outside FinDet.

## Workflow (`"<SKILL_DIR>/scripts/verify_checks.py" gst-itc`)
1. **Inspect inputs:**
   - GSTR-2B can be passed directly to `gst-itc --gstr2b` in **any of three native forms**:
     1. **Native GST Portal `.json`** (`data.docdata.b2b[]`/`b2ba[]` invoices and `cdnr[]`/`cdnra[]` credit/debit notes, including `itcavl="N"` / `rsn` flags),
     2. **Official GST Portal multi-sheet `.xlsx`** (`Read me`, `B2B`, `B2BA`, `CDNR`, `CDNRA`, automatically skipping banner/stacked header rows and `Total` rows), or
     3. **Flat `.xlsx`/`.csv`** mapped via `map_table.py`.
   - Map your Purchase Register (`supplier_gstin`, `vendor_name`, `doc_type`, `invoice_no`, `date`, `taxable_value`, `igst`, `cgst`, `sgst`, `cess`, `currency`) via `"<SKILL_DIR>/scripts/map_table.py"` (or a saved `--preset`) into `<case-dir>/working/`. Use `Credit Note` / negative values for supplier credit notes so they reconcile cleanly against `cdnr[]`.
2. **Run deterministic check:**
   `python "<SKILL_DIR>/scripts/verify_checks.py" gst-itc --books "<working/books.csv>" --gstr2b "<gstr2b.json|xlsx|csv>" --tolerance 1.00 --default-currency INR --case-dir "<case-dir>"`
   When receipt is disputed, add `--receipt-evidence` and include explicit amounts and dates for the ITC actually claimed. Use dated independent receiving evidence as described in [operational-fraud.md](operational-fraud.md).
3. **Review Section 16(2)(aa) / Rule 36(4) buckets & CDNR/eligibility checks:**
   - **Matched (within ₹1 tolerance):** The purchase register and GSTR-2B agree on the mapped amounts. Use receiving records and other eligibility evidence for the CA's review.
   - **`gst_value_or_tax_mismatch`:** Taxable value or IGST/CGST/SGST differs beyond tolerance; flag excess ITC at risk.
   - **`gst_probable_invoice_typo_match`:** Strict 1-to-1 unmatched pair sharing GSTIN, taxable value, and tax within `<= 15` days (`id_similarity >= 0.78`) — surface probable typo instead of false dual missing alerts.
   - **`in_books_missing_in_gstr2b`:** Supplier has not filed or uploaded after cutoff (or QRMP quarterly filer), while excluding book Reverse Charge (`rcm="Y"`) self-invoices (`rcm_self_invoice_excluded_from_2b_match`); surface `vendor_followup_summary` to chase vendors.
   - **`gst_sec16_4_time_barred_itc` & `gst_rule37a_supplier_3b_unfiled_risk`:** When `--as-of-date` exceeds Nov 30 of the following FY, flag stale ITC under CGST Sec 16(4); when GSTR-2B includes supplier GSTR-3B non-filing status, flag Rule 37A Table 4(B)(2) reversal risk.
   - **`in_gstr2b_missing_in_books`:** Unbooked expense or misdirected supplier GSTIN to verify before accepting/rejecting on GST IMS.
   - **`gstr2b_itc_ineligible`:** Invoice appears in GSTR-2B with `itcavl="N"` (e.g., Section 16(4) late filing or POS/17(5) restriction); flag full books tax as ineligible ITC at risk.
   - **`gstr2b_credit_note_missing_in_books`:** Supplier uploaded a credit note in `cdnr[]` that is missing from your purchase register, risking overclaimed ITC if unreversed.
   - **`invalid_gstin_format`:** Malformed 15-char GSTIN needing master-data correction.
4. **Consolidate & check gaps:** Run `"<SKILL_DIR>/scripts/triage.py"` and `"<SKILL_DIR>/scripts/case_manager.py" check-gaps --json`.

## Checkpoint
Present total ITC at risk in INR, ineligible/unbooked-CN reversal risks, supplier follow-up list (`vendor_followup_summary`), value mismatches, and unbooked GSTR-2B credits with exact `file:row` (or `b2b[i].inv[j]` / `cdnr[i].nt[j]`) citations and CA review reminders.
