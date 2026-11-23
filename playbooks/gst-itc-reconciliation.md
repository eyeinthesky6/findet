# GSTR-2B vs. Purchase Register (ITC Reconciliation)

## Trigger
Monthly GST Input Tax Credit (ITC) screening (typically 11th–14th of each month) to compare books (Tally, Zoho Books, Excel purchase register) against GST Portal GSTR-2B before filing GSTR-3B.

## Scope & CA Boundary
FinDet automates deterministic matching, formatting normalization (`INV/001` vs `1`), GSTIN syntax validation, ₹1 rounding tolerance, and supplier follow-up lists. **Your Chartered Accountant or tax team still reviews eligibility (Section 17(5) blocked credits, RCM, IMS actions) and files GSTR-3B.**

## Workflow (`"<SKILL_DIR>/scripts/verify_checks.py" gst-itc`)
1. **Inspect inputs:**
   - GSTR-2B can be passed directly to `gst-itc --gstr2b` in **any of three native forms**:
     1. **Native GST Portal `.json`** (`data.docdata.b2b[]`/`b2ba[]` invoices and `cdnr[]`/`cdnra[]` credit/debit notes, including `itcavl="N"` / `rsn` flags),
     2. **Official GST Portal multi-sheet `.xlsx`** (`Read me`, `B2B`, `B2BA`, `CDNR`, `CDNRA`, automatically skipping banner/stacked header rows and `Total` rows), or
     3. **Flat `.xlsx`/`.csv`** mapped via `map_table.py`.
   - Map your Purchase Register (`supplier_gstin`, `vendor_name`, `doc_type`, `invoice_no`, `date`, `taxable_value`, `igst`, `cgst`, `sgst`, `cess`, `currency`) via `"<SKILL_DIR>/scripts/map_table.py"` (or a saved `--preset`) into `<case-dir>/working/`. Use `Credit Note` / negative values for supplier credit notes so they reconcile cleanly against `cdnr[]`.
2. **Run deterministic check:**
   `python "<SKILL_DIR>/scripts/verify_checks.py" gst-itc --books "<working/books.csv>" --gstr2b "<gstr2b.json|xlsx|csv>" --tolerance 1.00 --default-currency INR --case-dir "<case-dir>"`
3. **Review Section 16(2)(aa) / Rule 36(4) buckets & CDNR/eligibility checks:**
   - **Matched (within ₹1 tolerance):** Safe ITC basis (invoices and booked credit notes) to confirm with CA.
   - **`gst_value_or_tax_mismatch`:** Taxable value or IGST/CGST/SGST differs beyond tolerance; flag excess ITC at risk.
   - **`in_books_missing_in_gstr2b`:** Supplier has not filed or uploaded after cutoff (or QRMP quarterly filer); surface the grouped `vendor_followup_summary` (`issue_count`, `issue_types`, `issue_docs`) to chase vendors.
   - **`in_gstr2b_missing_in_books`:** Unbooked expense or misdirected supplier GSTIN to verify before accepting/rejecting on GST IMS.
   - **`gstr2b_itc_ineligible`:** Invoice appears in GSTR-2B with `itcavl="N"` (e.g., Section 16(4) late filing or POS/17(5) restriction); flag full books tax as ineligible ITC at risk.
   - **`gstr2b_credit_note_missing_in_books`:** Supplier uploaded a credit note in `cdnr[]` that is missing from your purchase register, risking overclaimed ITC if unreversed.
   - **`invalid_gstin_format`:** Malformed 15-char GSTIN needing master-data correction.
4. **Consolidate & check gaps:** Run `"<SKILL_DIR>/scripts/triage.py"` and `"<SKILL_DIR>/scripts/case_manager.py" check-gaps --json`.

## Checkpoint
Present total ITC at risk in INR, ineligible/unbooked-CN reversal risks, supplier follow-up list (`vendor_followup_summary`), value mismatches, and unbooked GSTR-2B credits with exact `file:row` (or `b2b[i].inv[j]` / `cdnr[i].nt[j]`) citations and CA review reminders.
