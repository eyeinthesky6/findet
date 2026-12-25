# Virtual CFO 13-Week Cash Flow & Runway Playbook

Start with the next binding payment. For each material receipt check delivery, acceptance, the next eligible payment run and bank availability. Keep the contractual `due_date` intact. When a sourced condition delays a receivable, map the later date to `earliest_receipt_date` and retain its locator. The forecast uses the later of the two dates and still excludes overdue receivables from assumed collections. With no reliable release date, compare a scenario excluding that receipt. Never count an approval as cleared cash.

Use the dated closes for commitments between week ends. Same-day postings are netted, so confirm intraday order and bank cutoffs before saying the funds will be available. Start with the decision that protects the earlier obligation. Explain the operational cost of delaying another payment. Arrange collection paperwork in parallel.

For a planner of commitments already known on the review date, map the documented evidence date to `known_on`, the payment deadline to `due_date`, and the signed-off payment to a positive `amount` with `ledger_side=AP` and `currency`. Use `date` for an invoice's issue date. A future due date in the issue field would exclude the payment. Keep the original rows and the date source. Include each obligation once. For a current decision use `verify_checks.py cfo-cashflow --as-of-date <review-day> --open-invoices <schedule> --cash-balance <supported-opening> --cash-balance-date <review-day> --default-currency <currency> --case-dir <case> --out working/timing.json`. A checked cash register can supply the opening instead. Respect the actual cutoff even mid-month.

Compare `open_invoices_total`, `forecast_basis`, projected outflows and coverage limitations with the input schedule. Resolve exclusions using the source dates before relying on the forecast. If the schedule is unavailable, a historical average cannot establish cover for a named bill. Save any material conditional shortfall with its assumptions, original citations and `--basis forecast`. Review the exact draft answer before quoting figures.

When preparing a CFO brief, pass the JSON saved by the cash forecast with `--cashflow-json`. FinDet uses the forecast for the brief's entity, currency and reporting period. Supply the opening balance for that date. Provide receivables and payables independently. An absent side stays unknown, and an explicitly supplied zero remains a valid balance. Scenario balances also stay unknown when opening cash or a required cost assumption is missing. A scenario can show a calculated change when that change is supported by the supplied assumptions.

**Contents:** [Trigger](#trigger) · [Required & Optional Inputs](#required--optional-inputs) · [Workflow](#workflow) · [Check what the loan promises](#check-what-the-loan-promises) · [Prepare next month's first budget](#prepare-next-months-first-budget) · [Checkpoint Deliverable](#checkpoint-deliverable)

## Trigger

For a standalone CFO brief, use `cfo_brief.py --out <absolute-path-to-brief.md>` for the human-readable version. Use a JSON filename for the structured result. Standard output always includes the full JSON. Keep the period of a prior month's performance separate from today's bank position.

Use when a founder, controller, or Virtual CFO asks for:
- Cash runway in weeks based on historical bank burn
- A 13-week rolling working-capital cash forecast (opening cash + scheduled AR inflows - scheduled AP outflows)
- Detection of an interim liquidity trough (`projected_cash_crunch`) even when net quarter-end cash looks positive

## Required & Optional Inputs
- **Historical cash / bank transactions (`--input`):** CSV/XLSX/JSON mapped to `date`, `amount` (signed, `credit_amount`/`debit_amount`, or paired with `direction`/`txn_type`/`dr_cr` = `inflow`/`outflow`). If only positive unsigned amounts with no direction column are supplied, FinDet assumes outflows for conservative burn estimation and discloses `unsigned_transactions_assumed_outflows`. Common bank labels such as `Money in`, `Paid out`, `C`/`D` and `Card payment` are read as written. When another label leaves an unsigned amount unclear, FinDet asks which way it moves.
- **Open AR/AP schedule (`--open-invoices`, optional):** Receivables (`ledger_side="AR"`) and payables (`ledger_side="AP"`) with `date`, `due_date`, and `amount`. Open credit notes are taken off the same party's items and disclosed in `open_credits_netted`. Any part that cannot be matched stays out of the forecast and appears in `open_credits_left_out`.
- **How runway is measured.** The history covers the days between the first and last payment plus one usual gap between payments, so three monthly payments count as three months. `observed_days` shows the days used. With payments on one date only, runway stays unknown (`cash_history_too_short`, or `runway_unknown_reason` when dated open items carry the forecast). Ask for at least two months.
- **Opening cash and date** (`--cash-balance`, `--cash-balance-date`, `--as-of-date`). Prefer the checked bank register for that date. Confirm the date of any balance saved in the profile. Without a balance for the currency, report scheduled receipts, payments and cumulative net movement. The cash balance, stress shortfall and runway stay unknown. Enter zero only for a known zero balance.
- **Which way does the money move?** Give the payable or receivable label for each open item. When FinDet infers a direction from a supplier or customer field, confirm it before relying on the estimate. Items with conflicting labels or no usable direction remain in a separate ageing bucket. Confirm their direction to include them in the schedule.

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
4. **Explain when to act.** Use the first week below the operating minimum to check payment timing. Size the total projected gap at the lowest weekly close. If cash is already below the minimum, show the current gap separately. Never add the two gaps. Weekly closing balances can miss a shortfall within a week, so check actual payment and receipt dates before committing funds.

   Include `--input "<working/cfo_cashflow.json>"` alongside `spend-summary` and `gst-itc` outputs in `triage.py`. A forecast is an estimate. A projected shortfall cannot establish a loss or an accounting discrepancy.

5. **Compare forecast with checked cash.** Generate the forecast from a case's saved `bank-register` result. In `cfo_brief.py`, pass `--case-dir` and the saved `--cashflow-json` to retain the forecast and its evidence receipt in the company store. On the next close, pass the new case's saved `--bank-register` result. The brief compares the exact forecast week-end date with actual cash when the saved forecast predates that date and both calculations cover the same entity, currency and bank accounts. A manually supplied balance stays an assumption.

6. **Follow up across closes.** Run the monthly `cash` and `forecast` checks together. A checked bank balance below the operating minimum prompts a Treasury review at month end. A projection with complete checks can also prompt a review by the start of the first affected week. The proposal records the bank and forecast receipts. It authorizes no payment. An improved balance updates the answer. Close the decision only after recording acceptance, supporting evidence and the outcome.

## Check what the loan promises

Read the signed loan paper, not a summary. Make one row for each promise and refresh it before any new borrowing, dividend or large purchase.

| Promise | Limit in the paper | Today | Room left | Next test date | Source |
| --- | --- | --- | --- | --- | --- |
| Example: minimum cash | 500,000 | 620,000 | 120,000 | month end | clause 7.2, bank statement |

Look for a minimum cash balance, debt or cover ratios, limits tied to stock and customer balances, reports due to the lender, and consent needed before new loans, asset sales or a change of owners. Use the paper's own definition of each figure. If a promise will be missed, tell the owner before the test date, because lenders are usually easier to deal with before than after. Send the wording to a lawyer when the result depends on it.

## Prepare next month's first budget

After saving a monthly CFO snapshot, use `finance_plan.py --case-dir <next-month-case>` to draft a carry-forward budget. Use `--assumptions <plan.json>` to change the base or compare alternatives. The assumptions file has `base` and `alternatives`. Each named scenario can change revenue, operating costs, hiring, collections, payment timing or capital cash outlay. The JSON fields are `revenue_delta_pct`, `cut_opex_pct`, `new_hire_monthly_cost`, `collect_ar_amount`, `defer_ap_amount`, `capital_cash_outlay` and `one_off_cost` (applied in month 1 only).

**Budget file convention:** A `budgets.csv` amount is the approved budget for a line item — not the remaining available balance. Remaining = budget − actuals − commitments. Compute the remaining from the journal or the budget-vs-actual report; never approve spending against the raw budget figure.

## Model the business before projecting revenue

Map who pays, the service or unit delivered, price after discounts, repeat demand, churn, capacity, cost per unit, fixed commitments and time to cash. Identify the scarce resource. Compare continuing, a limited pilot and scaling. Check break-even units against realistic capacity and name a stop condition. Record what could disprove the plan. Split streams with different terms. Never infer that a booked order has already earned revenue.

Use `scenario_plan.py` for a simplified operating and cash projection over 1 to 36 months. Give one delivered quantity per forecast month. Derive units from orders, conversion, retention and capacity where supported. Keep assumptions visible. Supply earlier receivable collections separately, with explicit zeros only when justified. Here is an illustrative three-month baseline.

```json
{"currency":"INR","start_month":"2026-12","opening_cash":"100","monthly_operating_expenses":"20",
 "prior_receipts":[0,0,0],
 "sales_plan":[{"name":"Jobs","units":[2,3,4],"price":"100","unit_cost":"40","lag_months":1,
                "basis":"Illustration only. Assume jobs are delivered on schedule and customers pay a month later."}]}
```

Use a separate list of scenarios, such as `[{"name":"Late","extra_collection_months":1},{"name":"Discount","price_delta_pct":"-10"},{"name":"Slow demand","volume_delta_pct":"-20"}]`. Apply these changes across all new sales streams. Price changes leave unit costs alone. Volume changes scale both units and direct costs, including fractional expected volumes. Existing cost, hiring, capex and payable deferral drivers remain available. Do not mix scheduled sales with flat revenue or direct costs, `revenue_delta_pct` or `collect_ar_amount`.

Run `scenario_plan.py --baseline <plan.json> --scenarios <changes.json> --months 3 --case-dir <case> --out <case>/working/deliverables/forecast.json`. In this example operating profit totals INR 480. Ending cash is INR 180 with INR 400 still uncollected. One extra month to collect takes ending cash to negative INR 120 with INR 700 uncollected and no change to profit. Check opening cash plus collections less cash costs and investments, and reconcile the unpaid tail. Include commitments outside the projection separately.

This assumes full collection after a whole-month delay, payment of direct costs at delivery and monthly operating costs. It excludes financing, taxes, depreciation and inventory timing. For a simplified linked forecast supply an optional `statements` object on the sales plan. Give opening `receivables`, `payables`, `fixed_assets`, `debt`, `equity` and a `basis`. Include monthly lists `pay_down_ap`, `principal`, `interest`, `depreciation` and `draws` (loan proceeds). Use actual loan terms and opening balances. Never plug a balancing figure. Scheduled operating costs exclude these flows. The tool checks the opening and every projected balance sheet, and rolls pre-tax earnings, cash flows and balances. It assumes no inventory, new equity, distributions or tax. Interest is paid as incurred. Model only businesses for which those limits are appropriate. Reconcile later deliveries, actual prices, costs and settlements against the saved assumptions before recommending expansion.

For multi-month what-if scenarios from an explicit baseline (revenue growth, cost cuts, capex, AP deferral, AR collection timing), use `scenario_plan.py --baseline <baseline.json> --scenarios <scenarios.json> [--months N]`. This tool differs from `finance_plan.py`, which drafts a single next month from a saved CFO snapshot. See [cli-routing](../references/cli-routing.md) for the full flag reference.

Open `plan.md` to compare the drafts. `plan.json` gives the exact prior snapshot and assumptions. The tool requires the expected prior month and leaves cash unknown when the prior close lacks a checked balance. Save a finance-owner-approved budget through the normal budget workflow when one is agreed.

## Checkpoint Deliverable
Present:
- Opening cash, historical monthly inflows/outflows/net burn, and runway weeks (`runway_weeks`)
- Week-by-week peak trough (`first_negative_week`, `trough_week`, `trough_closing_cash`, funding gap)
- Overdue AR excluded from immediate cash assumptions (followup priority list)
- Exact `file:row` citations for the largest Week 1–13 AP drivers and coverage limitations
