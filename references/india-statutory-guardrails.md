# India-First Statutory Guardrails & False-Positive Rules

FinDet implements deterministic screening helpers and check logic tailored for Indian SMBs, startups, and Chartered Accountants (`findet-v1.5.0`). **Every check is an investigative screen—never automatic tax or legal advice.** Confirm final ITC reversals, cash disallowances, and MSME interest provisions with your CA or tax counsel.

---

## 1. Deterministic Indian Identifier & Statutory Checks

| Domain / Provision | FinDet Implementation | Exact Logic / Threshold | Built-In False-Positive Safeguards |
| --- | --- | --- | --- |
| **GSTIN Validation (Mod-36)** | `finmath.is_valid_indian_gstin` (`verify_checksum=True`) & `verify_checks.py gst-itc` (`invalid_gstin_format`) | 15-char regex `^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$` **plus** official GSTN Mod-36 weighted base-36 checksum on char 15. | Pass `--skip-gstin-checksum` when intentionally evaluating redacted/placeholder GSTINs; clearly differentiates checksum failures from syntax errors. |
| **PAN & Entity Classification** | `finmath.extract_indian_pan`, `finmath.indian_pan_entity_type`, `vendors`: `vendor_employee_pan_overlap` | Regex `[A-Z]{3}[ABCFGHLJPT][A-Z][0-9]{4}[A-Z]` extracted standalone or from chars 3..12 of a 15-char GSTIN; decodes char 4 (`P` Individual, `C` Company, `F` Firm, `H` HUF, `T` Trust, etc.). | Excludes petty cash (`is_petty_cash`); `forensics` vendor-impersonation lookalike detector suppresses interstate branch pairs sharing the same 10-char PAN across different state codes (`27...` vs `29...`). |
| **RBI IFSC Validation** | `finmath.is_valid_indian_ifsc` & `vendors`: `invalid_vendor_ifsc` | 11-char RBI regex `^[A-Z]{4}0[A-Z0-9]{6}$` (4-letter bank prefix + literal digit `'0'` + 6 alphanumeric branch chars). | Triggered only when `ifsc`/`ifsc_code` is populated on the vendor record (no penalty when blank or non-Indian SWIFT is omitted). |
| **CGST Sec 17(5) Blocked Credits** | `gst-itc`: `gst_sec17_5_blocked_credit_risk` | Screens purchase-register descriptions/categories/ledgers claiming ITC (`itcavl != N`, tax `> 0`) for blocked keywords (`motor vehicle`, `car repair/lease`, `outdoor catering`, `restaurant`, `food & beverage`, `club/gym membership`, `beauty treatment`, `free sample`, `personal gift/travel`). | Skips credit notes, zero-tax exempt rows, and `itcavl="N"` rows; cites Sec 17(5) provisos (onward taxable supply, statutory employee obligation, plant & machinery) and can be disabled with `--no-blocked-credit-screen`. |
| **CGST Rule 37 (180-Day Unpaid ITC)** | `gst-itc --payments <file> [--as-of-date YYYY-MM-DD]`: `gst_rule37_unpaid_180d_itc_risk` | Flags purchase-register invoices with ITC `> 0` unpaid (or short-paid `< 88%` of gross) `> 180` days after invoice date (`--as-of-date` or dataset max date). | **CGST Rule 37(1) First Proviso:** Reverse Charge (`rcm="Y"`) supplies are automatically filtered into `lookalikes_filtered` (`rule37_rcm_exempt`). 88% gross floor accommodates TDS deductions (`1%–10%`) u/s 194C/194J, and unlinked on-account supplier payments within 180d are filtered as `rule37_on_account_payment_offset`. |
| **Income Tax Sec 40A(3) / 40A(3A) Cash Limit** | `spend-summary --cash-daily-limit 10000`: `cash_daily_limit_exceeded` | Aggregates cash payments (`payment_mode` or `is_petty_cash` fallback) per `(vendor, date, currency)` and alerts above `--cash-daily-limit`. | **Sec 40A(3A) / 2nd Proviso GTA Exception:** INR cash payouts to explicit GTA / goods-carriage / lorry / trucking / transporter vendors (not generic `freight`/`logistics` or couriers) between `₹10,000.01` and `₹35,000.00/day` are filtered into `lookalikes_filtered` (`sec_40a3_gta_35k_exception`); payouts `> ₹35,000` cite the ₹35,000 GTA cap. Still confirm Rule 6DD applicability with CA. |
| **MSME / Income Tax Sec 43B(h) Ageing** | `spend-summary --open-invoices <ap.csv> --overdue-alert-days 45 --ageing-basis invoice_date`: `overdue_receivable_or_payable` | Measures days elapsed from `invoice_date` (matching Sec 43B(h) accrual/written-agreement caps of 15/45 days) rather than contractual `due_date`. | **Micro & Small Enterprise Scope Guard:** When `msme_category` / `supplier_type` explicitly labels `medium`, `large`, `trader`, `wholesale`, `retail`, or `non_msme`, AP rows are filtered into `lookalikes_filtered` (`msme_43bh_non_applicable_excluded`) because Sec 43B(h) covers registered Micro and Small enterprises only. |
| **TDS & Payment Gateway Netted Payouts** | `match --deduction-rates 0.01,0.02,0.10,0.0236` | Exact Decimal matching of gross bills against bank payouts net of 194C (`1%`/`2%`), 194J/194I (`10%`), or Razorpay/Stripe MDR+GST (`2.36%`), plus subset-sum batch settlements. | Strictly excludes credit/reversal rows from offsetting vendor spends in fee/TDS matches unless polarity aligns cleanly. |

---

## 2. Quick Statutory CLI Examples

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
