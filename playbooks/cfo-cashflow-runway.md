# Virtual CFO 13-Week Cash Flow & Runway Playbook

When preparing a CFO brief, pass the JSON saved by the cash forecast with `--cashflow-json`. FinDet uses the forecast for the brief's entity, currency and reporting period. Supply the opening balance for that date. Provide receivables and payables independently. An absent side stays unknown, and an explicitly supplied zero remains a valid balance. Scenario balances also stay unknown when opening cash or a required cost assumption is missing. A scenario can show a calculated change when that change is supported by the supplied assumptions.

## Trigger
Use when a founder, controller, or Virtual CFO asks for:
- Cash runway in weeks based on historical bank burn
- A 13-week rolling working-capital cash forecast (opening cash + scheduled AR inflows - scheduled AP outflows)
- Detection of an interim liquidity trough (`projected_cash_crunch`) even when net quarter-end cash looks positive

## Required & Optional Inputs
- **Historical cash / bank transactions (`--input`):** CSV/XLSX/JSON mapped to `date`, `amount` (signed, `credit_amount`/`debit_amount`, or paired with `direction`/`txn_type`/`dr_cr` = `inflow`/`outflow`). If only positive unsigned amounts with no direction column are supplied, FinDet assumes outflows for conservative burn estimation and discloses `unsigned_transactions_assumed_outflows`.
- **Open AR/AP schedule (`--open-invoices`, optional):** Receivables (`ledger_side="AR"`) and payables (`ledger_side="AP"`) with `date`, `due_date`, and `amount`.
- **Opening cash & anchor date (`--cash-balance`, `--cash-balance-date` / `--as-of-date`, optional):** Starting cash/bank balance; falls back to `--profile-dir` `cash_balance` if saved or `0` with a coverage disclosure (`opening_cash_balance_missing`).

## Workflow
1. **Map inputs cleanly:** Run `map_table.py inspect` -> `map_table.py map` for bank CSVs and AR/AP ageing sheets. Never guess ambiguous `DD/MM` vs `MM/DD` dates; report any `conversion_notice`.
2. **Run deterministic 13-week cash forecast:**
   ```powershell
   python "<SKILL_DIR>/scripts/verify_checks.py" cfo-cashflow `
     --input "<working/bank_txns.csv>" `
     --open-invoices "<working/open_ar_ap.csv>" `
     --cash-balance "1250000" `
     --min-cash-buffer "250000" `
     --as-of-date "2026-06-01" `
     --horizon-weeks 13 `
     --min-runway-weeks 12 `
     --default-currency INR `
     --out "<working/cfo_cashflow.json>" `
     --case-dir "<case-dir>"
   ```
3. **Challenge conservative assumptions & stress sensitivity before reporting:**
   - **Past-due AP vs. past-due AR:** Past-due AP payables (`due_date < as_of_date`) are placed in **Week 1** as immediate obligations, while past-due AR (`due_date < as_of_date`) is held **out** of assumed Week 1–13 receipts (`overdue_ar_excluded_from_assumed_collections`) so slow collections never hide an upcoming cash crunch.
   - **Safety buffer & AR slippage stress tests:** Pass `--min-cash-buffer` (or inherit from `--profile-dir`) to flag `cash_buffer_breach` even before cash hits zero. Always inspect deterministic `stress_scenarios` (`ar_delayed_2_weeks` and `ar_haircut_20pct`); `cashflow_stress_vulnerability` warns when a 14-day AR slip pushes a fragile positive schedule below zero.
   - **Check innocent working-capital buffers:** An interim `projected_cash_crunch`, `cash_buffer_breach`, or `short_cash_runway` alert may be covered by an undrawn overdraft/CC facility, committed investor tranche, or negotiable vendor terms. Also check `spend-summary --concentration-alert-pct 40` (`counterparty_concentration_risk`) when a single buyer/supplier drives working-capital fragility.
4. **Consolidate via `triage.py`:** Include `--input "<working/cfo_cashflow.json>"` alongside `spend-summary` and `gst-itc` outputs when preparing the monthly founder checkpoint.

5. **Compare forecast with checked cash.** Generate the forecast from a case's saved `bank-register` result. In `cfo_brief.py`, pass `--case-dir` and the saved `--cashflow-json` to retain the forecast and its evidence receipt in the company store. On the next close, pass the new case's saved `--bank-register` result. The brief compares the exact forecast week-end date with actual cash when the saved forecast predates that date and both calculations cover the same entity, currency and bank accounts. A manually supplied balance stays an assumption.

## Prepare next month's first budget

After saving a monthly CFO snapshot, use `finance_plan.py --case-dir <next-month-case>` to draft a carry-forward budget. Use `--assumptions <plan.json>` to change the base or compare alternatives. The assumptions file has `base` and `alternatives`. Each named scenario can change revenue, operating costs, hiring, collections, payment timing or capital cash outlay. The JSON fields are `revenue_delta_pct`, `cut_opex_pct`, `new_hire_monthly_cost`, `collect_ar_amount`, `defer_ap_amount` and `capital_cash_outlay`.

Open `plan.md` to compare the drafts. `plan.json` gives the exact prior snapshot and assumptions. The tool requires the expected prior month and leaves cash unknown when the prior close lacks a checked balance. Save a finance-owner-approved budget through the normal budget workflow when one is agreed.

## Checkpoint Deliverable
Present:
- Opening cash, historical monthly inflows/outflows/net burn, and runway weeks (`runway_weeks`)
- Week-by-week peak trough (`first_negative_week`, `trough_week`, `trough_closing_cash`, funding gap)
- Overdue AR excluded from immediate cash assumptions (followup priority list)
- Exact `file:row` citations for the largest Week 1–13 AP drivers and coverage limitations
