# Real-World Indian Pilot Results & Cross-Project Engineering Lessons

**Date:** 2026-11-23  
**Purpose:** Record external open Indian financial exports, GST files, bank statements, Tally workbooks, and invoices run end-to-end through a standalone installed FinDet skill, every real-world defect caught and fixed during pilot runs, and architectural lessons adopted from Indian OSS accounting/reconciliation projects.

---

## 1. End-to-End Open Indian Datasets Validated Outside Repo

All pilots ran **completely outside the Git repository** against a freshly copied skill directory installed via `scripts/install_skill.py --target codex --copy --with-doc-libs` (and earlier V1.2 `--copy`):

1. **Pilot A — Indian Bank Statements across CSV, HTML `.xls`, `DR/CR` `.csv`, `.xlsx`, Digital & Encrypted/Scanned `.pdf`:**
   - **HDFC CSV (`emilgeo/india2actual/fixtures/hdfc-sample.csv`, MIT):** 4-line statement banner, `01/04/24` 2-digit dates, Indian lakh comma formatting (`"1,23,456.78"`), and `*** End of statement ***` footer. Auto-detected `ambiguous_dmy_or_mdy_2digit`, `INR` currency hint, mapped 6 clean transactions, and dropped the footer row cleanly.
   - **UPI / NEFT / CPIN Bank Exports (`RudraMaharao/Kiwi-Litchi/samples/`):**
     - `html_disguised_as.xls` (HTML table `.xls`): auto-detected `xls_html`, `%d %b %Y` (`01 Apr 2026`), `Ref No./Cheque No.`, `Debit`/`Credit`, `INR` hint, and `conversion_notice` -> `47` clean rows.
     - `csv_amount_type.csv`: auto-detected `Type` (`CR`/`DR`) as `dr_cr_col` paired with `Amount`, `Description` -> `vendor_name`, `%d-%m-%Y`, and `INR` -> `47` clean rows.
     - `excel_layout_a.xlsx`: detected `excel_serial` dates and `INR` -> `47` clean rows (skipping trailing row 55 `Opening Balance` / `Closing Balance`).
     - `layout_a.pdf` (`127` lines) & `layout_b_locked.pdf`: failed fast with `[PASSWORD_PROTECTED_PDF]` without password, unlocked cleanly via `--pdf-password` (`93` lines), and rejected `layout_a_scanned.pdf` cleanly via `[SCANNED_PDF_UNSUPPORTED]`.
2. **Pilot B — TallyPrime Legacy Binary `.xls`, GST Tax Invoice PDFs & Indian `.ods`/XML `.xls`:**
   - **Tally BIFF `.xls` (`ShwetaSoftwares/excel-to-tally-templates`):** Converted `Vouchers-V11-Bank-statement-Single-Column-Dr-Cr.xls` (`DR / CR` single-column bank template, `18` rows) and `Vouchers-V12-Horizontal-Purchase-Without-Stockitems.xls` read-only via `xlrd` with explicit `conversion_notice`.
   - **Indian Tax Invoices & Day Book `.pdf` (`invoice-x/invoice2data` `FlipkartInvoice.pdf` [MIT], `yash9657/tally-updated` Interstate IGST, Intrastate CGST/SGST & DayBook landscape PDFs):** Extracted selectable text lines (`30`, `24`, `43`, `11` rows) with explicit `conversion_notice` and auto-detected `INR` currency hints from GSTIN/CGST/SGST/IGST/HSN signals.
   - **Indian LibreOffice `.ods` & Excel 2003 XML `.xls` Purchase/Payment Registers:** Parsed `₹45,000/-` and `Rs. 45,000.00`, skipped trailing footer rows, and detected `vendor_impersonation_lookalike` (`Narmada Logistics Pvt Ltd` vs `Narmada Logistcs Pvt Ltd`).
3. **Pilot C — GSTN Official Multi-Tab `.xlsx` GSTR-2B + Rekvia MIT GST + ReconX Razorpay + SAP INR P2P:**
   - **Official Multi-Tab GSTR-2B `.xlsx` vs XML `.xls` Purchase Register:** Loaded `B2B` and `CDNR` sheets directly from a multi-tab portal workbook (skipping `Read me`, 6 banner/stacked `(₹)` header rows, and `Total` row) into `verify_checks.py gst-itc`—matched `INV/26/001`, flagged `BILL-102` (`gstr2b_itc_ineligible`) and unbooked credit note `CN-204` (`gstr2b_credit_note_missing_in_books`, citing `GSTR2B_Portal_Official_Sample.xlsx#CDNR`).
   - **Rekvia MIT Indian GST (`Sample_GSTR2B.xlsx` & `Sample_Purchase_Book.xlsx`):** Aggregated multi-rate `INV-101` (`50,000 + 30,000 = 80,000`) with zero false positives, matched `AB/2024/056` vs `AB-2024-056`, surfaced `INV-DEL-88`, `INV-HSN-55`, `INV-777`, malformed GSTIN `09RCM1234X1Z8`, RCM totals, and generated a 5-sheet Excel 2007+ compatible `.xlsx` (`Summary`, `Findings`, `Coverage_Gaps`, `Task_Ledger`, `Vendor_Followup`) loading cleanly in `openpyxl`.
   - **Indian PAN-inside-GSTIN Forensics, ReconX Razorpay (MIT) & SAP INR 3-Way P2P CSVs:** Caught employee PAN embedded inside vendor 15-char GSTIN (`vendor_employee_pan_overlap`), suppressed false BEC alerts for interstate branches sharing the same 10-char PAN (`same_pan_interstate_branch_vendor`), checked Razorpay evidence CSVs, derived missing `unit_price` on SAP INR `invoice_receipts.csv` (`unit_price_derived_from_line_total`), verified `check-gaps` = `0`, and verified explicit `locations` reporting.

---

## 2. Real-World Defects Caught & Fixed Across Pilots

| Defect Observed in Indian Pilot | Root Cause | Fix Implemented |
| --- | --- | --- |
| **Crash on Windows-1252 CSVs (`0x96`, `\xa0`, `₹`/smart quotes)** | Hardcoded `encoding="utf-8-sig"` in `finmath.py` & `map_table.py`. | Added `read_text_auto()` (`utf-8-sig` -> `cp1252` -> `latin-1`) and `clean_text_cell()`. |
| **Monthly bank CSVs needed manual pre-concatenation** | `map_table.py map --input` accepted only one file path. | Changed `--input` to `action="append"` preserving per-row `source_file`/`source_row` for `check-gaps`. |
| **Trailing unmapped footer notes & `Opening Balance` rows crashed checks** | Unmapped columns kept footer rows alive with empty `amount`; `excel_layout_a.xlsx` put `Opening Balance` in `Date`. | `map_table.py cmd_map` drops rows where all mapped and amount columns are empty; `_suggest_date_format` ignores footer/balance labels. |
| **HDFC `01/04/24`, `01 Apr 2026`, `Rs. 1,25,000/-`, and `Type=DR/CR` missed** | Missing 2-digit/%d %b %Y date parsers, trailing `/-` stripping, `Description` fallback, and `Type=DR/CR` detection. | Added Indian date/currency/PAN helpers in `finmath.py` and smart column/polarity/currency inference in `map_table.py`. |
| **Locked Indian bank PDFs raised raw `pdfminer`/`pdfplumber` errors** | No `--pdf-password` flag or user-facing encrypted-PDF error code. | Added `--pdf-password` on `inspect`/`map` and explicit `[PASSWORD_PROTECTED_PDF]` prompt-for-password error. |
| **Multi-sheet official GSTR-2B `.xlsx` & stacked headers required manual flattening** | `load_gstr2b_records()` only read `.json` and flat CSV/JSON tables. | Added `_load_gstr2b_xlsx()` parsing `B2B`/`B2BA`/`CDNR`/`CDNRA` sheets, skipping `Read me`/stacked headers/`Total` rows. |
| **Multi-rate GST rows & `"Yes"`/`"No"` / item `txval` bugs** | 1-to-1 greedy matching split multi-slab invoices; only `"N"` checked. | Added `_aggregate_multiline_rows()`, `Yes/No/1/0/Ineligible` normalization, `b2ba`/`cdnra`, tax-head swap detection, and RCM totals. |
| **Threshold-filtered (`> ₹25,000`) spend triggered Benford false positives; `0.00` lines triggered duplicate alerts** | Line splits lowered `min` below threshold cutoff even when `p15 >= 10,000`; `0.00` lines treated as duplicate charges. | Added `p15 >= 10000` floor-truncation check in `forensics.py` and `zero_amount_entry_excluded` filter in `duplicates.py`. |
| **SAP `invoice_receipts.csv` failed `discrepancies` (`missing unit_price`); `employees`/`inflows` cited `row-N`** | SAP lines give `invoiced_quantity` + `invoice_value`; `record_id_of` skipped `employee_id`/`inflow_id`. | Derived `(line_total - tax) / qty` in `discrepancies.py` (`unit_price_derived_from_line_total`) and extended `record_id_of` in `finmath.py`. |
| **`openpyxl` / older Excel rejected exported `.xlsx`** | Missing root `_rels/.rels`, `xl/styles.xml`, and `[Content_Types].xml` overrides. | Added minimal OOXML parts + formula-injection neutralization (`' ` prefix) in `export_excel.py`. |

---

## 3. Lessons Adopted from Indian Accounting & Agent Projects

Reviewing production plain-text accounting pipelines (`Beancount` / `hledger`), Indian bank statement parsers (`india2actual`, `Kiwi-Litchi`, `Bank-Statement-Utility`), GST/Razorpay reconcilers (`Rekvia`, `gstr-json-2-excel`, `ReconX`), Tally utilities (`excel-to-tally-templates`, `tally-updated`), and Anthropic's modular finance skill patterns shaped five core upgrades without heavy dependencies:

1. **Decouple AI routing from deterministic arithmetic completely:** Keep agents read-only on originals and route calculations to stdlib `Decimal` scripts via concise lookup tables ([cli-routing.md](../references/cli-routing.md)).
2. **Prevent silent state/file omissions ("quiet failures"):** Pair verbatim `user-inputs.jsonl` + `tasks.json` + exact path-boundary `check-gaps` verification ([case_manager.py](../scripts/case_manager.py)), and always echo save `locations` and `conversion_notice`.
3. **Never let large findings blow up chat context:** Support `--out` full JSON artifacts paired with `--max-stdout-findings` bounded summaries ([verify_checks.py](../scripts/verify_checks.py)).
4. **Neutralize untrusted spreadsheet formula injection & output Excel 2007+ workbooks:** Prefix `'` on text cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` and include `xl/styles.xml` ([export_excel.py](../scripts/export_excel.py)).
5. **Zero mandatory external packages; optional user-approved adapters only:** Keep CSV, TSV, JSON, JSONL, `.xlsx`/`.xlsm`, `.ods`, HTML `.xls`, and XML 2003 `.xls` 100% Python stdlib, and ask user approval before `install_skill.py --with-doc-libs` (`xlrd`, `pdfplumber`).
