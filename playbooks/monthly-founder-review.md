# Monthly founder & small-team finance review

## Trigger
Monthly or quarterly check-in: bank vs. books tie-out (with TDS / payment-gateway deductions), spend spikes, Razorpay/marketplace payouts, AR/AP overdue ageing, cash-limit hygiene, and employee expense policies.

## Workflow
1. **Load company memory first:** If a profile exists (`"<SKILL_DIR>/scripts/profile_manager.py" show --profile-dir "<dir>" --json`), reuse currency (`INR`), FY start, saved mapping `--preset`s, verified exceptions, and approved custom rule recipes.
2. **Map messy bank/Tally/PG exports deterministically:** Use `map_table.py inspect` + `map_table.py map` (with `--preset` if saved, or `--skip-rows` / `--date-format "%d/%m/%Y"` / `--debit-col` / `--credit-col`) into `<case-dir>/working/`.
3. **Run targeted deterministic checks (`"<SKILL_DIR>/scripts/verify_checks.py"`):**
   - **Net-of-TDS / PG-fee matching (`match`):** Pass `--deduction-rates 0.01,0.02,0.10,0.0236 --deduction-tolerance 1.00` so legitimate TDS-netted service bills (1%, 2%, 10% on `taxable_amount` or gross) and Razorpay payouts (2% MDR + 18% GST = 2.36%) reconcile cleanly without false partial-payment noise, while catching missing payouts or unmatched bank debits.
   - **Duplicate & vendor bank check (`duplicates`, `vendors`):** Check double payments, card/UPI repeats, and unlisted bank accounts.
   - **Burn, spikes, ageing & cash limit (`spend-summary`):** Run `--input "<txns.csv>" --open-invoices "<ar_ap.csv>" --cash-daily-limit 10000 --overdue-alert-days 60 --default-currency INR` to summarize monthly burn totals, top vendors, >30% spend spikes, AR/AP ageing (`current`, `1_30`, `31_60`, `61_90`, `90+`), and same-day cash disbursements over ₹10,000 (Section 40A(3) review flag for your CA).
   - **Approved custom policies (`custom-rules`):** Run user-approved company recipes (`recipes/*.json`) via `verify_checks.py custom-rules --input ... --recipe ...`.
4. **Consolidate & verify zero dropped requests:** Run `"<SKILL_DIR>/scripts/triage.py"` and `"<SKILL_DIR>/scripts/case_manager.py" check-gaps --json`.

## Checkpoint
Present monthly spend totals, top 5 anomalies or overdue items with `file:row` citations, verified benign explanations (TDS, PG fees, recurring SaaS/leases), and clear next actions. Never issue statutory tax/audit sign-offs; highlight tax items for CA confirmation.
