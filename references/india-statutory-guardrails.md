# India-First Statutory Guardrails & False-Positive Rules

FinDet implements deterministic screening helpers and check logic tailored for Indian SMBs, startups, and Chartered Accountants (`findet-v1.5.0`). **Every check is an investigative screen—never automatic tax or legal advice.** Confirm final ITC reversals, cash disallowances, and MSME interest provisions with your CA or tax counsel.

---

## 1. Deterministic Indian Identifier & Statutory Checks

| Domain / Provision | FinDet Implementation | Exact Logic / Threshold | Built-In False-Positive Safeguards |
| --- | --- | --- | --- |
| **GSTIN Validation (Mod-36) & GSTIN↔PAN** | `finmath.is_valid_indian_gstin` (`verify_checksum=True`), `gst-itc` (`invalid_gstin_format`), & `vendors` (`vendor_gstin_pan_mismatch`) | 15-char regex `^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$` **plus** official GSTN Mod-36 checksum on char 15 and embedded PAN (`chars[2:12]`) equality against explicit vendor PAN. | Pass `--skip-gstin-checksum` when intentionally evaluating redacted/placeholder GSTINs; only flags PAN mismatch when both explicit valid GSTIN and explicit PAN exist. |
| **CGST Sec 16(4), Rule 37A, RCM & Typo Match** | `gst-itc` (`gst_sec16_4_time_barred_itc`, `gst_rule37a_supplier_3b_unfiled_risk`, `gst_probable_invoice_typo_match`) | With `--as-of-date`, flags FY invoices past Nov 30 of next FY; flags GSTR-2B rows with unfiled supplier GSTR-3B (`rule_37a`); resolves 1-to-1 invoice typos (`similarity >= 0.78`, `<= 15d`, exact tax/taxable). | Excludes book RCM self-invoices (`rcm="Y"`) from `in_books_missing_in_gstr2b` (`rcm_self_invoice_excluded_from_2b_match`); cites re-availment & IMS repair options. |
| **PAN & Entity Classification** | `finmath.extract_indian_pan`, `finmath.indian_pan_entity_type`, `vendors`: `vendor_employee_pan_overlap` | Regex `[A-Z]{3}[ABCFGHLJPT][A-Z][0-9]{4}[A-Z]` extracted standalone or from chars 3..12 of a 15-char GSTIN; decodes char 4 (`P` Individual, `C` Company, `F` Firm, `H` HUF, `T` Trust, etc.) and surfaces `pan_entity_type` on overlaps. | Excludes petty cash (`is_petty_cash`); `forensics` vendor-impersonation lookalike detector suppresses interstate branch pairs sharing the same 10-char PAN across different state codes (`27...` vs `29...`). |
| **RBI IFSC Validation** | `finmath.is_valid_indian_ifsc` & `vendors`: `invalid_vendor_ifsc` | 11-char RBI regex `^[A-Z]{4}0[A-Z0-9]{6}$` (4-letter bank prefix + literal digit `'0'` + 6 alphanumeric branch chars). | Triggered only when `ifsc`/`ifsc_code` is populated on the vendor record (no penalty when blank or an overseas vendor's SWIFT is omitted). |
| **CGST Sec 17(5) Blocked Credits** | `gst-itc`: `gst_sec17_5_blocked_credit_risk` | Screens purchase-register descriptions/categories/ledgers AND numeric HSN/SAC codes (`8703` passenger vehicles, `99633x` F&B/catering, `99965x` clubs/fitness, `99972x` beauty/wellness, `997132`/`997133` health/life insurance) when `itcavl != N` and tax `> 0`. | Skips credit notes, zero-tax exempt rows, and `itcavl="N"` rows; combines keyword + HSN/SAC matches into one finding; cites Sec 17(5) provisos and can be disabled with `--no-blocked-credit-screen`. |
| **CGST Rule 37 (180-Day Unpaid ITC)** | `gst-itc --payments <file> [--as-of-date YYYY-MM-DD]`: `gst_rule37_unpaid_180d_itc_risk` | Screens unpaid and partly paid invoices after day 180. Estimated exposure is invoice tax multiplied by the unpaid share. | The calculation includes explicit `tds_amount` on date- and invoice-linked payment rows. Reverse-charge supplies are excluded. The tool allocates unlinked on-account payments by supplier and date. Confirm those allocations and actual ITC availed against the source records. |
| **Income Tax Sec 40A(3) / 40A(3A) Cash Limit** | `spend-summary --cash-daily-limit 10000`: `cash_daily_limit_exceeded` | Aggregates cash payments (`payment_mode` or `is_petty_cash` fallback) per `(vendor, date, currency)` and alerts above `--cash-daily-limit`. | **Sec 40A(3A) / 2nd Proviso GTA Exception:** INR cash payouts to explicit GTA / goods-carriage / lorry / trucking / transporter vendors (not generic `freight`/`logistics` or couriers) between `₹10,000.01` and `₹35,000.00/day` are filtered into `lookalikes_filtered` (`sec_40a3_gta_35k_exception`); generic `freight`/`logistics` alerts `<= ₹35,000` carry a Sec 40A(3A) verification note in `alternative_explanations`, and payouts `> ₹35,000` cite the ₹35,000 GTA cap. |
| **MSME / Income Tax Sec 43B(h) Ageing** | `finmath.is_valid_indian_udyam` + `spend-summary --open-invoices <ap.csv> --overdue-alert-days 45 --ageing-basis invoice_date`: `overdue_receivable_or_payable` | Works out the last day to pay when the file gives acceptance date or terms (see [Small suppliers](#small-suppliers)). Otherwise measures days from `invoice_date` and validates `UDYAM-XX-00-0000000` numbers (`udyam_valid`). | **Micro & Small Enterprise Scope Guard:** Filters explicit `medium`/`large`/`trader`/`wholesale`/`retail`/`non_msme` rows (`msme_43bh_non_applicable_excluded`), AND when an `udyam_no` column is present in open AP, filters suppliers lacking both `udyam_no` and a `micro`/`small` tag (`msme_43bh_missing_udyam_excluded`). |
| **TDS Sec 194C PAN Rate-Class & PG Fees** | `match --deduction-rates 0.01,0.02,0.10,0.0236` (`tds_pan_rate_class_mismatch`) | Exact Decimal matching of gross bills net of 194C (`1%`/`2%`), 194J/194I (`10%`), or Razorpay/Cashfree/PayU MDR+GST (`2.36%`) (or international PG fees like Stripe), plus Sec 194C check flagging `INR` bills where `1%` was deducted on non-Individual/HUF PANs (`C`/`F`/`T`/etc.) or explicit `194C` `2%` deducted on Individual/HUF (`P`/`H`). | Strictly scoped to `INR` for Sec 194C PAN checks; suppresses alerts when `tds_section` indicates `194O`, `194-IA`, `194Q`, or Sec 197 LDC, notes Sec 197 / alternate sections in `alternative_explanations`, and excludes credit/reversal rows cleanly. |

Both `tax-crossfile` and the contractor screen in `match` read the rates in [the India guardrails table](india-statutory-guardrails.json). For books TDS, supply `credit_date` and `payment_date` where available so the rate follows the earlier event. The check uses the reported deduction date or transaction date when those event fields are absent. Commission screening requires a usable date and applies 5% before October 1, 2024, within the supported period, and 2% from that date. Missing, invalid, or overlapping rules are reported as coverage gaps. [Income Tax Department, section 194H](https://www.incometaxindia.gov.in/documents/20117/42998/Section-194H_2026-05-05_12-03-52_4d42fe_en.pdf/727d309f-e83b-36ca-514a-784f96e606ee?version=2.0)

The dated screens start in April 2021, with the goods screen starting July 1, 2021. Several rate screens can still use an undated books row as a lead. Confirm the actual credit or payment date, threshold, taxable base, and any lower deduction certificate before deciding the tax treatment. The table uses legacy labels from exports and the 2026 Act uses its own table items for filing. [CBDT circular on section 194Q](https://www.incometaxindia.gov.in/documents/d/guest/circular_13_2021-pdf) · [Income Tax Department transition guidance](https://www.incometax.gov.in/iec/foportal/help/all-topics/e-filing-services/tds-compliance)

---

## 2. Dated rules

[The rules file](india-statutory-guardrails.json) holds every rate, limit and due date with its source, start date and last-checked date. The checks read it, so update the file when a rule changes.

### Tax deducted at source

- **Section names.** From 1 April 2026 the Income-tax Act 2025 uses section 393(1) with a table item. 194C is item 6(i) and 194J is item 6(iii). The check accepts old and new names. Findings name the section that applied on the date. When a row says only 393(1), say what the payment was for.
- **Professional or technical fees.** Technical fees use 2% and professional fees use 10%. When tax was deducted at 2% and the row does not say technical, the check asks which one it was. It asks the same for rent of a building and rent of machinery.
- **No PAN.** When the PAN is blank and tax was deducted below 20% (5% for section 194Q), the check raises a lead. It says so when the file has no PAN column.

### E-invoices

The rule applies when yearly turnover has been above ₹5 crore in any year since 2017-18. When nobody has confirmed that, the check asks one question for the whole file.

The government has announced that e-invoicing extends from 1 January 2027 to reverse-charge purchases from unregistered suppliers and to imported services. FinDet does not check this yet. [GST portal](https://www.gst.gov.in/newsandupdates/read/688)

### Small suppliers

A micro or small supplier must be paid within the agreed written terms, up to 45 days, or within 15 days when there is no written agreement. Days count from the day the goods or services were accepted.

| Column | Use |
| --- | --- |
| `acceptance_date` | Start of the count. The invoice date is used when it is blank. |
| `written_terms_days` or `written_agreement` (`yes` or `no`) | Chooses the agreed days or 15 days. When both are blank, the check shows both dates and asks. |
| `udyam_date` | Leaves out an invoice dated before the supplier registered. |

Late interest is three times the RBI bank rate, compounded monthly. The check uses the bank rate of each late day.

### Due dates

`due_dates.py --month YYYY-MM --country IN` lists tax-deposit, PF, ESI and advance-tax dates. Add `--filing-frequency monthly` or `quarterly` for GST returns. A quarterly filer also needs `--state`, because the last date differs by state. Professional tax differs by state and is not recorded. Check the official portal for extensions.

### Payroll

`checks/india_payroll.py` asks about PF or ESI that is missing or differs from the dated rules. The PF pay limit rose from ₹15,000 to ₹25,000 on 17 September 2026. The check asks payroll how it split that month. For ESI, supply the recorded `esi_average_daily_wage` for the wage period when available. The screen checks the [daily exemption](https://esic.gov.in/attachments/publicationfile/6f673bcd3d6110170f790d2909767b4f.pdf#page=8) and [employee contribution rounding](https://www.labour.gov.in/static/uploads/2026/05/49aa9b62c2125499c37399b90e969d67.pdf#page=160). Confirm membership and coverage with payroll before acting. From 21 November 2025 it also asks about basic pay below half of total pay.

### Export money

Money for exports made from 1 October 2026 must arrive within nine months, or twelve months when billed or paid in rupees. The collections check raises a lead from 60 days before the date. Goods count from the shipment date and services from the invoice date. Ask the bank which limit applies to older exports.

### Drawing power

Take the stock margin and the debtor margin from the bank's sanction letter. Put them in `stock_margin_pct` and `debtor_margin_pct`. Without them the check uses 25% for both.

---

## 3. Quick Statutory CLI Examples

```powershell
# Full GST ITC reconciliation including Sec 17(5) blocked credits + Rule 37 180-day payment check
python "<SKILL_DIR>/scripts/verify_checks.py" gst-itc `
  --books working\purchase_register.csv `
  --gstr2b evidence\gstr2b.json `
  --payments working\bank_payments.csv `
  --as-of-date 2026-08-15 `
  --default-currency INR --case-dir "<case-dir>"

# Vendor master + IFSC + PAN + employee bank/PAN overlap check
python "<SKILL_DIR>/scripts/verify_checks.py" vendors `
  --vendors working\vendors.csv --payments working\bank.csv --employees working\employees.csv `
  --default-currency INR --case-dir "<case-dir>"

# Monthly spend summary + Sec 40A(3) cash screen (35k GTA-aware) + MSME Sec 43B(h) 45-day check
python "<SKILL_DIR>/scripts/verify_checks.py" spend-summary `
  --input working\bank.csv --open-invoices working\ap_msme.csv `
  --cash-daily-limit 10000 --overdue-alert-days 45 --ageing-basis invoice_date `
  --default-currency INR --case-dir "<case-dir>"
```

## Report cyber fraud

If money may just have gone to a fraudster, call the national helpline **1930** or file at [cybercrime.gov.in](https://cybercrime.gov.in) at once, as well as calling the bank. Speed matters, because the money is usually moved on quickly. Keep the acknowledgement number and give it to the bank. Check the number on the official site first if you can.
