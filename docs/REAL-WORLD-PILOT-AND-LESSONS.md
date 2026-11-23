# Real-World Pilot Results & Cross-Project Engineering Lessons

**Date:** 2026-11-23  
**Purpose:** Record external public datasets run end-to-end through a standalone installed FinDet skill, every real-world defect caught and fixed during pilot runs, and architectural lessons adopted from similar finance/agent projects.

---

## 1. End-to-End Public Datasets Validated Outside Repo

Both pilots ran **completely outside the Git repository** against a freshly copied skill directory installed via `scripts/install_skill.py --target codex --copy`:

1. **Pilot A — UK HM Treasury Q1 2026 Spend Over £25,000 (Public Sector Vendor Spend, OGL v3.0):**
   - **Files:** `HMT_Jan_2026.csv` (`60` rows), `HMT_Feb_2026.csv` (`70` rows), `HMT_Mar_2026.csv` (`136` rows) — **266 real CSV rows** in Windows-1252 (`cp1252`) with `0x96` en-dashes, `0xa3` (`£`), non-breaking spaces (`\xa0`), `%d-%b-%y` dates (`19-Jan-26`), and thousands commas.
   - **End-to-end execution:** `map_table.py inspect` automatically identified `cp1252`, `%d-%b-%y`, `GBP`, and all 5 canonical column mappings (`Voucher Number`, `Payment Date`, `Supplier`, `Account Code Description`, `Amount`). `map_table.py map` merged all 3 files with exact per-file provenance, `duplicates` & `spend-summary` ran cleanly with `--max-stdout-findings 5` while saving full JSONs, `triage.py` consolidated `17` findings (identifying exact triplicate voucher `360871` for Swift SCRL and recurring identical-amount voucher series), `check-gaps` verified `0` open gaps / `0` uninspected files, and `case_manager.py report --xlsx` produced Markdown + 4-sheet OOXML `.xlsx`.
2. **Pilot B — Rekvia MIT Indian GST GSTR-2B vs. Purchase Book (`Sample_GSTR2B.xlsx` & `Sample_Purchase_Book.xlsx`):**
   - **End-to-end execution:** `map_table.py inspect` auto-suggested all 11 GSTR-2B columns and all 8 Purchase Book columns (`%d-%m-%Y`, `INR`). `verify_checks.py gst-itc` aggregated multi-line invoice `INV-101` (`50,000 + 30,000 = 80,000`) with zero false positives, matched `AB/2024/056` vs. `AB-2024-056`, flagged `INV-DEL-88` (missing in 2B, `₹12,600`), `INV-HSN-55` (`itcavl="No"` ineligible `₹9,000` + IGST vs. CGST/SGST tax-head mismatch note), `INV-777` (`itcavl="No"` `₹2,502`), deduplicated malformed GSTIN `09RCM1234X1Z8` across books & 2B into 1 finding, surfaced RCM tax `₹5,400`, cleared `check-gaps`, and generated Markdown + 5-sheet `.xlsx` (including `Vendor_Followup` + `RCM Review` rows readable in `openpyxl`).

---

## 2. V1.2 Real-World Defects Caught & Fixed

| Defect Observed in Pilot | Root Cause | Fix Implemented |
| --- | --- | --- |
| **Crash on HM Treasury CSVs (`0x96`, `0xa3`)** | Hardcoded `encoding="utf-8-sig"` in `finmath.py` & `map_table.py`. | Added `read_text_auto()` trying `utf-8-sig` -> `cp1252` -> `latin-1`, plus `clean_text_cell()` stripping `\xa0`. |
| **3 monthly CSVs needed manual pre-concatenation** | `map_table.py map --input` accepted only one file path. | Changed `--input` to `action="append"` preserving per-row original `source_file`/`source_row` and logging all `input_files` for `check-gaps`. |
| **Multi-rate invoice split flagged false mismatch + missing row** | Each GST-rate row (`50k` + `30k`) matched greedily 1-to-1 against `80k` in GSTR-2B. | Added `_aggregate_multiline_rows()` grouping `(gstin, norm_inv, doc_type)` cleanly with full row citations. |
| **GSTR-2B `"No"`/`"Yes"` strings & item `txval` bugs** | Checked only `== "N"`; item `txval` skipped if top-level tax > 0. | Normalized `Yes/No/1/0/Ineligible`; filled missing `txval` and tax heads independently; added `b2ba`/`cdnra`, `gst_tax_head_mismatch`, deduplicated invalid GSTINs, and `rcm` tracking. |
| **`openpyxl` rejected exported `.xlsx` (`no valid workbook part`)** | Missing root OOXML `_rels/.rels` and `[Content_Types].xml` overrides in `export_excel.py`. | Added root `_rels/.rels` + workbook/worksheet overrides and verified output directly with `openpyxl` & `_read_xlsx_rows`. |

---

## 3. V1.3 Multi-Format & Forensic Public Pilots Outside Repo

Using `install_skill.py --target codex --copy --with-doc-libs`, we validated the standalone skill end-to-end across **12 public/legacy files** covering every supported container format (`.ods`, legacy binary `.xls` via `xlrd`, digital table & text `.pdf` via `pdfplumber`, HTML-`.xls`, Excel 2003 XML `.xls`, older `.xlsx`, CP1252 `.csv`) and all **9 `verify_checks.py` subcommands**:

- **UK AGO / GLD / HMCPSI Supplier Transactions > £25k (`AGO_Sep2024_25k.ods`):** Auto-detected `ods`, preserved unambiguous ISO dates via `office:date-value`, emitted `conversion_notice`, dropped trailing row 51 footer note (`"Nil return for HM Crown Prosecution Service Inspectorate"`), detected 1 verified `£24,000` duplicate entry pair (`1108515`/`1108580`), and skipped Benford check cleanly (`benford_insufficient_sample`, `N=47`).
- **UK HMRC Spending > £25k (`HMRC_July_2018_25k.csv`, 399 rows, `cp1252`):** `verify_checks.py forensics` surfaced 3 unbacked round-sum payouts (`>= £50k`: `CALL CREDIT` £2.4M, `ERNST & YOUNG LLP` £116k, `KANTAR UK LTD` £124k), `custom-rules` flagged 3 transfers exceeding £5M GBP, and Benford analysis suppressed threshold-truncation false positives (`benford_floor_truncated_dataset`, 15th percentile `p15=23098.96`, leading digit `2`, digit-1 share `25.4%`).
- **UK BIS/UKSA Older Invoices (`Invoices_May_2015.xlsx`, 334 rows):** Converted Excel serial dates (`42130` -> `2015-05-06`) automatically and excluded 3 zero-value lines (`zero_amount_entry_excluded`) from `duplicates`.
- **Digital PDFs (`EMFF_Panel_Decisions.pdf`, `FlipkartInvoice.pdf`, `AmazonWebServices.pdf`) & Legacy `.xls` (`profiles.xls` BIFF + HTML/XML `.xls`):** Extracted 17 bordered PDF table rows across 2 pages (`pdf_tables`), 30 & 50 line records (`pdf_lines`), 14 binary `.xls` rows (`xls_binary`), surfaced `conversion_notice` / `conversion_notices`, detected lookalike impersonation (`Narmada Logistics Pvt Ltd` vs `Narmada Logistic Pvt Ltd`), and verified 5-step P2P/GST-ITC workflows on SAP 3-way P2P CSVs (`purchase_orders.csv`, `goods_receipts.csv`, `invoice_receipts.csv`).
- **Older-Office Excel Compatibility & Save Locations:** Generated `.xlsx` reports now embed minimal `xl/styles.xml` and `xl/_rels/workbook.xml.rels` (verified loading cleanly in `openpyxl`), and both `case_manager.py` (`locations`) and `install_skill.py` (`default_save_locations`) explicitly report where files are saved.

| V1.3 Defect Observed in Pilot | Root Cause | Fix Implemented |
| --- | --- | --- |
| **`AGO_Sep2024_25k.ods` row 51 footer crashed `verify_checks.py forensics`** | Footer text in unmapped column `Department family` kept row alive in `cmd_map` with empty `amount`. | `map_table.py cmd_map` now drops rows where all mapped and amount columns are empty, plus ISO date extraction from `office:date-value`. |
| **`HMRC_July_2018_25k.csv` triggered false-positive Benford alert (`chi2=23.66`)** | Line splits dipped min to `£29.90` even though `p15=£23,098.96` (`85%+` above floor). | Added `p15 >= 10000` (leading digit >= `2`, digit-1 share `< 27%`) floor-truncation detector in `checks/forensics.py`. |
| **`Invoices_May_2015.xlsx` emitted GBP `0.00` duplicate noise** | `duplicates.py` included `0.00` accounting lines. | Filtered `amt == 0` into `lookalikes_filtered` (`zero_amount_entry_excluded`). |
| **Raw SAP `invoice_receipts.csv` failed `discrepancies` (`missing unit_price`)** | SAP export carries `invoiced_quantity` + `invoice_value` without explicit `unit_price`. | Derived `(line_total - tax) / qty` when `qty != 0`, skipping algebraic line-math check while still running PO rate & GRN qty checks (`unit_price_derived_from_line_total`). |
| **`employees` & `inflows` citations fell back to `row-N` in `record_id_of`** | `finmath.record_id_of` omitted `employee_id`, `emp_id`, `inflow_id`, `vendor_name`, `party_name`. | Added those keys to `record_id_of`, restoring `100%` CSV citation verification. |

---

## 4. Lessons Adopted from Similar Production Finance & Agent Projects

Cross-checking production plain-text accounting agents (`Beancount` / `hledger` AI pipelines), GST reconcilers (`Rekvia`, `gstr-json-2-excel`, `frappe_reconciler`), GOV.UK spend pipelines (`uk-gov-spend-data-quality`), and Anthropic's modular finance skill patterns shaped five core upgrades without adding heavyweight dependencies:

1. **Decouple AI routing from deterministic arithmetic completely:** Keep agents read-only on sources and route calculations to stdlib `Decimal` scripts via concise lookup tables (`references/cli-routing.md`).
2. **Prevent silent state/file omissions ("quiet failures"):** Combine verbatim `user-inputs.jsonl` + `tasks.json` + exact path-boundary `check-gaps` verification (`case_manager.py`).
3. **Never let large findings blow up chat context:** Support `--out` full JSON artifacts paired with `--max-stdout-findings` bounded summaries (`verify_checks.py`).
4. **Neutralize untrusted spreadsheet formula injection & output audit workbooks:** Prefix `' ` on text cells starting with `=`, `+`, `-`, `@`, `\t`, or `\r` in `export_excel.py` (following Anthropic/security best practices for external financial exports).
5. **Zero mandatory external packages; optional user-approved adapters only:** Keep core CSV/TSV/JSON/JSONL/XLSX 100% Python stdlib, while shipping `requirements-optional.txt` + `extract_optional.py` ONLY when legacy `.xls` or digital `.pdf` files appear and the user approves installation.
