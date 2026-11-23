# Monthly founder & small-team finance review

## Trigger
Monthly or quarterly check-in: bank vs. books tie-out (with TDS / payment-gateway deductions), spend spikes, Razorpay/marketplace payouts, AR/AP overdue ageing, cash-limit hygiene, and employee expense policies.

## Workflow
1. **Load company memory first:** If a profile exists (`"<SKILL_DIR>/scripts/profile_manager.py" show --profile-dir "<dir>" --json`), reuse currency (`INR`), FY start, saved mapping `--preset`s, verified exceptions, and approved custom rule recipes.
2. **Map messy bank/Tally/PG exports deterministically:** Run `map_table.py inspect` (defaults to `--preview-rows 15` and returns advisory `suggested_skip_rows` to clear 10-line HDFC/ICICI/SBI or Tally preambles; pass `--pdf-password` if an Indian bank PDF fails with `[PASSWORD_PROTECTED_PDF]`) then `map_table.py map` (or saved `--profile-dir` + `--preset`) into `<case-dir>/working/`. Handles `Rs.`/`INR` prefixes, trailing `/-` (`Rs. 1,25,000/-`), `"-"` empty debit/credit tokens, mixed Excel serial + text dates (`01 Apr 2026`, `01/04/24`, `01.04.2026`), `--amount-col` + `--dr-cr-col` (including `Type=DR/CR`), and `--require-cols` / `--drop-row-regex` to drop `Opening Balance`, `Closing Balance`, `Grand Total`, or `****` footer rows cleanly.
3. **Run targeted deterministic checks (`"<SKILL_DIR>/scripts/verify_checks.py"`):**
   - **Net-of-TDS / PG-fee matching (`match`):** Pass `--deduction-rates 0.01,0.02,0.10,0.0236 --deduction-tolerance 1.00` so legitimate TDS-netted service bills (1%, 2%, 10% on `taxable_amount` or gross) and Razorpay payouts (2% MDR + 18% GST = 2.36%) reconcile cleanly without false partial-payment noise, while catching missing payouts or unmatched bank debits.
   - **Duplicate, vendor bank & PAN collusion check (`duplicates`, `vendors`):** Check double payments, card/UPI repeats, unlisted bank accounts, and 10-char PAN (direct or inside 15-char GSTIN) overlaps with employee records (`vendor_employee_pan_overlap`).
   - **Burn, spikes, MSME ageing & cash limit (`spend-summary`):** Run `--input "<txns.csv>" --open-invoices "<ar_ap.csv>" --cash-daily-limit 10000 --overdue-alert-days 45 --ageing-basis invoice_date --default-currency INR` to summarize monthly burn totals, top vendors, >30% spend spikes, AR/AP ageing (MSME Section 43B(h) 45-day check automatically filtering `medium`/`large`/`trader`/`non_msme` rows into `lookalikes_filtered`), and daily cash disbursements (respecting India Sec 40A(3) ₹35,000 GTA transport exception).
   - **13-week rolling CFO cash flow & runway (`cfo-cashflow`, see `cfo-cashflow-runway.md`):** Run `--input "<bank_txns.csv>" --open-invoices "<ar_ap.csv>" --cash-balance <amount>` to detect interim cash troughs (`projected_cash_crunch`) and burn runway (`short_cash_runway`) while holding overdue AR out of immediate collection assumptions.
   - **Approved custom policies (`custom-rules`):** Run user-approved company recipes (`recipes/*.json`) via `verify_checks.py custom-rules --input ... --recipe ...`.
4. **Consolidate & verify zero dropped requests:** Run `"<SKILL_DIR>/scripts/triage.py"` and `"<SKILL_DIR>/scripts/case_manager.py" check-gaps --json`.

## Checkpoint
Present monthly spend totals, top 5 anomalies or overdue items with `file:row` citations, verified benign explanations (TDS, PG fees, recurring SaaS/leases), and clear next actions. Never issue statutory tax/audit sign-offs; highlight tax items for CA confirmation.
