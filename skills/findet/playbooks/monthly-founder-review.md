# Monthly finance review

**Contents:** [Trigger](#trigger) · [Chat flow](#chat-flow) · [Keep the case taskboard current](#keep-the-case-taskboard-current) · [Workflow](#workflow) · [Checkpoint](#checkpoint)

## Trigger
Monthly or quarterly check-in: bank vs. books tie-out (with TDS / payment-gateway deductions), spend spikes, Razorpay/marketplace payouts, AR/AP overdue ageing, cash-limit hygiene, and employee expense policies.

## Chat flow

- **Start from the user's decision and the records available.** Inspect authorized evidence and resume the case when one already exists. An explicit question sets the scope. For a broad review, look for a material decision you can substantiate quickly.
- **Choose the next check by its consequence and what it can resolve.** Check the last safe decision date, the scale and reversibility of the exposure and what the records support. A receivable can fund an imminent payment only if acceptance, the customer's payment run and settlement can all happen in time. When any of these comes too late, first protect the earlier commitment with funds available in time or escalate the uncovered choice to the owner. Pursue the collection in parallel. If no deadline is documented, use the best-supported issue and record the next evidence needed. Treat an inferred dependency as a question until supported.
- **Show a useful checkpoint and continue in scope.** After review, explain the observation, its evidence, and the decision it affects. Recommend the next check and carry it out when authorized. Ask only for information or access that would change the result. Update the next action when new facts arrive. Save blockers and any material prioritization choice in the case. Use one review queue across workflows.
- **Look for the next source when more evidence could change the decision.** After the first pass, on a request to deepen, or at a material blocker, use the [tool discovery workflow](connected-evidence-and-public-research.md#find-the-next-source). If a source and permission are already available, continue directly. If you need help, ask about the specific record or system that could close the gap.

| When you see | Agent suggestion and neutral question |
| --- | --- |
| Upcoming payment with documented operational consequences | “I’d confirm whether service is protected before looking at the rest of ageing. Is settlement scheduled, or has the supplier given written grace?” |
| Settled equipment spend with an unclear asset link | “I’d match this purchase to the asset and receiving record. What tag or serial was assigned when it arrived?” |
| A complete record of zero asset activity | “I’d check whether the capacity is deliberate before the renewal. Is this a spare, seasonal asset or under maintenance? Which record confirms it?” |
| A cash forecast that depends on one collection | “I’d check that collection next. What payment date has the customer confirmed, and which record supports it?” |

Use questions to uncover operational facts and legitimate alternatives. Avoid assuming fraud, neglect, or an expensive mistake in the wording.

## Keep the case taskboard current

Use the case task ledger as the taskboard. Record the initial actionable request with `record-input --kind request` and later requests with `--kind follow_up`. When the host provides a stable reference for the request, pass it with `--request-key` and reuse the same key on retry. Link each request to its input ID with `upsert-task --request-ref` and create tasks for checkable work or decisions. Record every material agent action in the investigation journal, including exact inputs, the method and outcome, and the associated task when useful. Keep routine reads within the journal entry for the work they support.

Use the same case-scoped task ID from intake through closure. Pass `--case-dir` and `--task-id` to `verify_checks.py` and `triage.py` even when the task is waiting for related evidence or a join. Run every authorized check the current records support and keep the remaining conclusion open. Use `case_manager.py log --task-id T-ID` to record manual checks, access requests or new information. Review the result against the task's objective before closing it.

| State | How to use it |
| --- | --- |
| Pending or in progress | Run the available checks. Use `--depends-on T-ID` only when another task is required to finish the conclusion. Record optional corroboration as follow-up evidence. |
| Blocked | A specific conclusion or step needs outside evidence, authorization or a decision. Record what is missing in `--blocker` and continue any authorized checks the current records support. |
| Done | Record what was completed, link the supporting evidence or finding, and use `--outcome` for the result or why the user closed it. |
| Insufficient evidence | Use for a concluded review whose evidence limit has been recorded. If further work is still expected when a specific record arrives, keep the task blocked. |

On a follow-up, resumption, or arrival of authorized evidence in an active session, run `case_manager.py resume --json`. Read pending work and unmet prerequisites together. The `ready_tasks` list identifies pending or in-progress tasks with satisfied prerequisites. The agent may also run available checks for waiting tasks. A completed prerequisite can enable dependent conclusions. Reopening or correcting a completed prerequisite can put affected dependents back in pending for review. Their prior journal entries and check results remain available.

When resuming a saved case, give a brief user-facing update after reading the taskboard and before running new checks. Say what is ready, what is still waiting and what would unblock it, and which authorized check comes next. If there is no pending work, say so. The update is informational, so continue within the existing authorization. If the next action requires new access or a user decision, ask for that specific input and continue independent authorized work.

At useful checkpoints, tell the user what closed, what remains open, what would unblock it, and what the agent is doing next. Case work runs in a user-directed session by default. Resume a saved case when the user returns or directs the agent to continue. A future background investigation would require explicit user opt-in. A requested reminder is a separate request to notify, with its own schedule and authorization.

The Markdown report and optional workbook include the same ledger, and report review checks both against the current case. An interim report can pass review with disclosed open work using `review_report.py --allow-open-tasks`. Keep each open task and its blocker visible until the evidence arrives or the review reaches a recorded conclusion.

## Workflow

### Run the monthly close

Use `finance_close.py --case-dir <case> --plan <plan.json>` for a calendar-month close with a confirmed review scope and the company's shared local store. Prepare the plan after inspecting and mapping authorized evidence. The founder can ask for a month-end review in ordinary language. Use `--module` for a specific workstream. Keep each scope separate. In `modules` use `purchase_gst`, `sales_gst` and `tds` only in India. For UK, UAE or US records map the corresponding `uk_statutory`, `uae_statutory` or `us_statutory` module with a confirmed registration. Read `finance_department.py catalog --role tax` for inputs. Use the country tools separately for longer periods or unregistered entities. Verify applicability, completeness and dates before giving advice. A run saves the management pack, check receipts, report review, CFO brief and next evidence requests in the case.

### Business-line profit and decisions

Map the business lines with the finance owner. In `modules.profitability.inputs`, provide `profitability_entries` with unique `entry_id`, confirmed `account_role` (`revenue`, `cogs` or `opex`), and signed `amount`. Use positive amounts for ordinary revenue and expenses, and opposing signs for reversals. Assign every row a `business_line` or an operating expense `pool_id`. Supply `profitability_controls` from an independent company P&L with exactly one `account_role` and `amount` per role, including explicit zero totals. All rows carry the confirmed entity, month, currency and jurisdiction.

If the ledger and company totals agree, show gross profit and direct contribution for each line. Direct contribution is revenue less goods costs and direct operating expenses. Company operating profit also includes shared expenses. If the split is pending, name the pool and amount. Keep line operating profit, margins and loss recommendations pending. When the ledger, totals or scope are uncertain, show the missing evidence first and withhold those calculated results.

To finish the split, supply the `shared_allocations` workpaper with `pool_id`, `business_line`, `share_bps`, `approval_status` of `approved`, and a traceable `approval_ref`. Use shares that sum to 10,000 per pool. Rerun the close. A reconciled receipt answers the earlier allocation request only when the scope, entries, assignments and company totals match.

The pack proposes a review for each reconciled loss-making line and shows earlier open decisions, due dates and this month's outcomes. Use `finance_decisions.py propose` with registered evidence to add a recommendation from another workstream. Record the user's decision with `case_manager.py record-input` as kind `approval`, including JSON fields `decision_id`, `status` and `note`. For `completed`, include `evidence_ids` for the observed outcome. Apply the response with `finance_decisions.py record --case-dir <case> --approval-ref <input-id>`. Acceptance keeps the item open until the outcome is recorded. The recommendation by itself grants no authority to change a company system.

### When a decision has a measurable outcome

First reconcile the event to the original obligation and independent evidence. A promise, a credit note awaiting application or an outstanding claim cannot establish realized value. A prevented payment needs evidence that it would have occurred and was stopped. Keep estimates separate. Use a stable event reference across roles and periods, including the counterparty, document and line or settlement identifier. Verify that an earlier reference or a legacy ledger entry has not already captured this event.

With explicit owner confirmation, the `completed` decision payload above can include a `benefit` object. Example for an actual offset on a later supplier statement

```json
{
  "decision_id": "FUP-example",
  "status": "completed",
  "note": "Supplier applied the agreed credit to the next invoice.",
  "evidence_ids": ["EV-003"],
  "benefit": {"category": "actual_realized", "amount": "90.50", "currency": "INR", "event_ref": "V1/CN42", "evidence_id": "EV-003"}
}
```

Use the actual case IDs. Choose `actual_realized` or `verified_prevented`. Record exact decimal text in the case currency. The proof must be a registered independent financial or operating record for the review period with no declared coverage gap. The agent checks meaning, amount, attribution and timing with the owner. The software checks the record, scope, event reference and approval. The reviewed monthly pack shows supported benefits separately from prevented exposure. A reduced bill does not imply cash received.

If the entire benefit is reversed, use a new owner-approved update with the original decision ID, `status` of `reversed`, a note and new `evidence_ids`. Omit `benefit`. Preserve the original record. For a partial reversal, separately reconcile the remaining balance and keep the disputed value out of advice until resolved. Automatic partial restatement is unavailable. Company totals are available via `state_store.py value-summary`. Check excluded items, changed sources and subsequent reversals before reporting impact. Legacy entries require checking their evidence locators separately.

### Working capital and collections follow-up

Use `modules.working_capital.inputs.working_capital` for the current month. Supply `prior_working_capital` and `prior_period` for a scoped comparison, and `ar_ageing` when available. Map one row per metric with the review scope, `basis`, month-end `as_of`, `metric` and `amount` in major currency units. Include original source locators. For rounded disclosures, specify `display_quantum` after scaling. For example, a disclosure rounded to ₹0.01 lakh has a quantum of ₹1,000. When working from historical public records, record the source's `available_on` date so the local decision deadline cannot precede the evidence.

- Use `trade_receivables`, `inventory` and `trade_payables` for the close balances. An explicit zero can stand for a confirmed zero. Leave missing values out.
- For days metrics map `credit_sales`, `credit_purchases` and `cost_of_sales` with a confirmed `from_date`. Specify `sales_proxy` or `purchase_cost_proxy` only when the user or source confirms what that amount represents. FinDet labels proxy-based days as estimates. The opening balance must immediately precede the turnover window. A half-year flow can end in a monthly case. The calculation uses the actual covered days. [Working capital formulas](https://www.accaglobal.com/gb/en/student/exam-support-resources/fundamentals-exams-study-resources/f9/technical-articles/wcm.htmlHow.html)
- Give the published indirect cash-flow adjustments as signed `cashflow_ar_movement`, `cashflow_inventory_movement` and `cashflow_ap_movement` rows with the same date contract. FinDet ties them to the movement in corresponding balances. Positive figures represent a reported source of cash for that line. An indirect cash-flow adjustment cannot settle an invoice.
- For ageing, use non-overlapping consecutive `min_age_months` and `max_age_months` bands starting at zero with a boundary at twelve months. Include confirmed zero buckets and leave the last upper limit empty. Use the same accounting basis and date as receivables. FinDet ties the bands to the control total before reporting the older balance.

A rising balance or tied older receivables opens a proposed collections review. Later filings get a fresh receipt under the same scoped decision. To prove collection, trace the original invoices through credits or allocations and posted bank credits with `collections-close`. A human-reviewed outcome remains a separate decision event. Use the next evidence request to follow up on the most material open question.

Group sources by workstream in `modules`. The `inputs` keys use the check's evidence names with underscores. A plan can start with the records available today.

```json
{
  "modules": {
    "collections": {
      "inputs": {
        "ar_invoices": "working/invoices.csv",
        "ar_receipts": "working/receipts.csv",
        "receipt_allocations": "working/allocations.csv",
        "bank_credits": "working/posted-credits.csv"
      }
    },
    "payroll": {"not_applicable": "The business had no employees in this month."}
  },
  "brief": {"pnl": "working/pnl.csv", "ar_ap": "working/open-items.csv"}
}
```

The runner covers bank-to-books, bank cash, supplier payments and controls, collections and customer controls, payroll, inventory, Controller, purchase GST, sales GST, TDS, budget, and forecasts. Supply `bank_to_books` as a list for multiple accounts. Use `cash.options.positive_means` to confirm the bank sign convention. For GST and TDS use the confirmed filing registration in the mapped exports. Supply separate `registration_id` values for registrations that differ from the case scope. Use `prior_period` with each previous-period Controller or payroll input. Unknown evidence stays visible as open work. An explicit inapplicability reason is required for an optional module with no applicable activity.

For a question about spending or performance versus plan, find the approved budget version and the actual accounting export. Confirm that their periods, sign conventions and category definitions match. Register the originals and map each to `category` and `amount` inside the case. Use `modules.budget.inputs.budget` and `modules.budget.inputs.actual`. A missing amount or unmatched category opens an evidence request. An explicit zero from the source supports an amount comparison. Use `budget_series` to keep separate comparisons apart, such as a cumulative project allocation and the monthly operating budget. Reuse the same series and category names when revisiting a decision.

The management pack shows the largest supported differences. Each opens a decision for the planning owner. Trace it to the applicable budget revision, transactions or commitments, then record the owner's accepted action or evidence-backed result in the same decision. A later return to budget leaves the earlier explanation open for review.

When a budget line changes, keep the signed amount separate from the explanation. For a product comparison keep the same `sku` or `product_id`, positive quantities, amounts and a common `uom` or `unit` across both periods. Inspect `drivers` in the variance finding. Volume holds budget mix and prices fixed. Mix reprices actual quantities at budget rates. Price is the remaining change in realized unit amounts. Check returns, discounts and terms before attributing it to a pricing decision. Without product detail, an average unit change can include mix. With mismatched units or missing products, resolve the coverage gap before giving a cause. A variance alone does not establish recoverable savings.

Add `"draft_outlook": {}` to the close plan to prepare next month's outlook from this close's saved financial snapshot. Supply confirmed monthly P&L under `brief.pnl` and, when available, an authorized assumptions file as `draft_outlook.assumptions`. The versioned draft and its assumptions sit beside the close. The approved budget is the comparison baseline. With no approved budget yet, use the draft for the owner to review and keep the budget comparison open.

Open `management-pack.md` first. The linked case report carries reviewed findings and tasks. The JSON pack retains each run's module receipts, outcome, limitations and CFO snapshot. Rerun after receiving evidence in the same case and open a new scoped case with the same company store for the next month. In each `bank_to_books` entry, supply `previous_case_dir` and the earlier account receipt as `inputs.previous_close` to verify carry-forward across cases.
1. **Reuse company context:** If a profile exists (`"<SKILL_DIR>/scripts/profile_manager.py" show --profile-dir "<dir>" --json`), use its recorded currency, FY start, mapping presets, verified exceptions and approved rules. Select checks based on the case. The command examples below illustrate supported options.
2. **Map messy bank/Tally/PG exports deterministically.** Run `map_table.py inspect` (defaults to `--preview-rows 15` and returns advisory `suggested_skip_rows` to clear 10-line HDFC/ICICI/SBI or Tally preambles) then `map_table.py map` (or saved `--profile-dir` + `--preset`) into `<case-dir>/working/`. Handles `Rs.`/`INR` prefixes, trailing `/-` (`Rs. 1,25,000/-`), `"-"` empty debit/credit tokens, mixed Excel serial + text dates (`01 Apr 2026`, `01/04/24`, `01.04.2026`), `--amount-col` + `--dr-cr-col` (including `Type=DR/CR`), and `--require-cols` / `--drop-row-regex` to drop `Opening Balance`, `Closing Balance`, `Grand Total`, or `****` footer rows. For `[PASSWORD_PROTECTED_PDF]`, use [the hidden-entry workflow](general-leakage-triage.md#open-password-protected-statements).
3. **Run targeted deterministic checks (`"<SKILL_DIR>/scripts/verify_checks.py"`):**
   - **Net-of-TDS / PG-fee matching (`match`):** Pass `--deduction-rates 0.01,0.02,0.10,0.0236 --deduction-tolerance 1.00` so legitimate TDS-netted service bills (1%, 2%, 10% on `taxable_amount` or gross) and Razorpay payouts (2% MDR + 18% GST = 2.36%) reconcile cleanly without false partial-payment noise, while catching missing payouts or unmatched bank debits.
   - **Duplicate, vendor bank & PAN collusion check (`duplicates`, `vendors`):** Check double payments, card/UPI repeats, unlisted bank accounts, and 10-char PAN (direct or inside 15-char GSTIN) overlaps with employee records (`vendor_employee_pan_overlap`).
   - **Burn, spikes, MSME ageing, concentration & cash limit (`spend-summary`):** Run `--input "<txns.csv>" --open-invoices "<ar_ap.csv>" --cash-daily-limit 10000 --overdue-alert-days 45 --ageing-basis invoice_date [--concentration-alert-pct 40] --default-currency INR` to summarize monthly burn totals, top vendors, >30% spend spikes, counterparty concentration (`counterparty_concentration`), AR/AP ageing (MSME Section 43B(h) 45-day check automatically filtering `medium`/`large`/`trader`/`non_msme` rows into `lookalikes_filtered`), and daily cash disbursements (respecting India Sec 40A(3) ₹35,000 GTA transport exception).
   - **13-week rolling CFO cash flow, buffer & stress test (`cfo-cashflow`, see `cfo-cashflow-runway.md`):** Run `--input "<bank_txns.csv>" --open-invoices "<ar_ap.csv>" --cash-balance <amount> [--min-cash-buffer <amt>]` to detect interim cash troughs (`projected_cash_crunch`), buffer dips (`cash_buffer_breach`), AR delay stress risk (`cashflow_stress_vulnerability`), and burn runway (`short_cash_runway`) while holding overdue AR out of immediate collection assumptions.
   - **Asset use and continuity-critical payments (`asset-continuity`):** Use the [operations playbook](operational-fraud.md#paid-assets-usage-and-business-continuity) to reconcile equipment purchases, the asset register, and usage. Check payables against separately documented operating consequences and settlement cutoffs.
   - **Approved custom policies (`custom-rules`):** Run user-approved company recipes (`recipes/*.json`) via `verify_checks.py custom-rules --input ... --recipe ...`.
4. **Consolidate & verify zero dropped requests:** Run `"<SKILL_DIR>/scripts/triage.py"` and `"<SKILL_DIR>/scripts/case_manager.py" check-gaps --json`.

## Checkpoint
Lead with the decision and cite the evidence. Keep the main view short and adapt it to the user's needs. The review queue defaults to five visible incidents. `case_manager.py report --queue-limit N` adjusts the view. Use `--focus-finding F-NNN` to bring an open incident forward among items with the same deadline or items without a date. The earliest documented dates remain visible in order. These settings affect presentation. Keep the broader evidence and monthly summaries in one FinDet report.

### Turn checks into a FinDet report

Follow the [owner delivery gate](../SKILL.md#check-the-answer-before-delivery) for the actual response. Before any exception count or conclusion, check the supporting original records and the case findings. An empty evidence inventory, excluded commitment or failed check cannot support an amount. A draft prepared for discussion is not a verified result.

Refresh stale work with `case_manager.py report --case-dir "<case>"`. Add `--xlsx` to create or refresh the companion workbook. Disclose a partial or interrupted export. Retry the pair before claiming workbook parity. Only for a deliberately Markdown-only deliverable use `review_report.py --case-dir "<case>" --markdown-only --summary-file "<actual-draft>"`. Keep that limitation visible. For a revised owner response use `--finish` with the default workpaper and current workbook. Do not combine it with `--markdown-only`. Never change the wording or introduce a new amount after review.

For a full audit, cover the [core questions](#core-audit-questions) and use `--strict-evidence` even at an interim checkpoint. Link findings to hypotheses, test ordinary explanations and independently reproduce joins and calculations. Save checks with `--case-dir` and `--out "working/<check>.json"`. For material amounts, rates or variances record `period`, `source`, `units`, `accounting` and `formula` under `evidence_verification.checks`. Give each check one of `pass`, `fail`, `unknown` or `not_applicable`. Use `verified`, `contradicted` or `insufficient_evidence` only for the overall `evidence_verification.verdict`. Keep findings in the supported categories `verified_discrepancy`, `corroborated_suspicion`, `unexplained_anomaly` or `insufficient_evidence`. Require different owners and independent financial or operating evidence for corroboration. Check source rows, Decimal calculations, coverage and pending actions before delivery.

1. **Confirm what checked out.** Give the scoped result and its practical meaning in the first lines. State exactly what the sources establish. For example, an order export can agree with platform payment records while settlement still needs bank evidence.
2. **Investigate material exceptions in the current run.** Where the records allow it, split by direction, size and likely explanation. Use a comparable denominator before calling a pattern common. Test ordinary explanations with the available fields and identify any that still need verification. Compare and join findings by verified transaction, order, asset or other exact scoped keys. Confirm what a key identifies before mapping it. A voucher reference alone gives no invoice or bank clearing reference. Explain which findings overlap, what the join showed and whether it changes the priority. If a join is unavailable, state which key or source would enable it.
3. **Give a verdict and an action.** Distinguish the observed fact from its business consequence. A verified timing mismatch can require an urgent control review while cash loss or improper approval remains unverified. Use the company's materiality and deadlines when known. Put one action per incident in the review queue, with the relevant workflow, business impact, deadline when documented, and evidence references.
4. **Make the evidence request in chat.** First look for the exact record through available authorized tools. If it is still missing, name the source, record, affected IDs or date range, and who can supply it if known. Tell the user what you need from them and what it will settle. Record the same blocker on the case task. Report an outstanding request when the user can help and state the coverage limit when the dataset owner alone has the record.
5. **Deliver one FinDet report.** Start with a short plain-language summary. For each material check the request covers, state the result, exceptions or limits, and required evidence. Use a compact table when several checks ran. For each reported number, cite the source file and tab, page, section, row or record IDs that substantiate it. Link any case output that reproduces an aggregate. Distinguish checks that passed, gaps found in the records, and tests blocked by missing evidence.
6. **Make manual verification easy.** When someone can unblock a material decision, include a [copy-ready request](tasks-and-workflows.md#start-with-the-request) for review. Keep sensitive analysis private. Approval to prepare does not authorize delivery.

### Core audit questions

Use these questions for a broad audit and add checks for the way this company operates. Put the largest decisions first. For each applicable question give a plain result, the impact or failed step, what was verified, and any remaining gap. An area without enough evidence stays open. Report what checked out for the period and population that you actually tested.

| Question | Evidence and tests |
| --- | --- |
| Are we leaking money or missing collections? | Trace money from invoices or orders to bank debits or credits. Check overbilling, missing settlement, unmatched debits, refunds, credits and repeat exceptions. Separate recovered or recoverable amounts, open balances, cash timing and amounts awaiting reconciliation. |
| Did we pay the wrong person, pay twice or pay without support? | Compare the actual beneficiary with the version of the vendor master approved at payment time. Check remittance and change approval independently. Eliminate export repeats, split payments, reversals and documented credits before counting duplicate payouts. |
| Did we pay sooner than we needed to? | Compare bank payment dates to due dates from signed terms and approved amendments. Check discounts actually earned, authorized advances, milestones, and supply or service deadlines before calling the payment avoidable. State how much cash left early and for how long. Quantify financing cost only with documented rate and balance assumptions. |
| Did the purchase, delivery or work follow the agreed process? | Compare what the SOP, contract and approval limits require with the purchase, independent receipt and actual use. Inspect exceptions, policy versions and prior audit fixes to see whether the same step failed again. |
| Did people and partners earn the payout? | Check payroll, contractor time, sales commissions and marketing claims against independent work, delivery, eligibility and agreed rates. Include applicable tax, cash continuity and asset checks when those affect this business. |

### Prove the result and finish the work

1. **Verify the source and its meaning.** Open the original cell, record, attachment or event. Confirm company, period, key, units and whether the record is an entry, approval, receipt or bank settlement. Capture exact source locators. A join on two similar fields is a lead until the underlying IDs and cardinality agree.
2. **Reproduce and challenge the finding.** Recompute material amounts and denominators independently. Test credits, timing, approvals and other relevant alternatives using control cases from the same process. Record what changed your conclusion and what is still unknown in the linked hypothesis notes. Retain the check receipt and exact evidence; a case hypothesis by itself proves nothing.
3. **Fix what the case can fix.** If a source field is wrong, state the file or report, tab or field, affected IDs and the rule it violates. Find other records from the same export path, period or field transformation and measure the spread. Correct a mapping or safely exclude known-bad rows in a labelled working copy when justified. Preserve the original, log excluded rows, and rerun the affected calculation. When the source system needs correction, identify the owner and exact rebuild or export and the test that should pass afterward.
4. **Do the follow-up before handing it off.** Retrieve authorized records, join and test them during the same run. For anything still open, give the person or role, exact step and source locator, decision deadline if known, and the result that closes the finding. Where a batch or process pattern drives the issue, give the affected sample and one valid comparison sample. Keep each action with its incident and existing case task.

### Find the pattern before assigning the follow-up

- Start with the amount or control that would change the user's decision. Group the supporting rows by the process that could explain them, such as payment method and batch date, approval path, supplier, asset or branch. Compare each useful group with the corresponding normal population. Keep the few groups that explain the money or the control failure and record how much remains outside them.
- Try to disprove the explanation before presenting it. Check which of collection, rounding, refunds, freight, a legitimate split, posting date or export corruption the actual fields support. If a batch explanation fits, ask for the batch and a matched control sample instead of asking the user to review every row. Treat a verified bad field or process step as a concrete correction with an owner, file or screen and a test to rerun.
- State the strongest conclusion the sources support. Identify and quantify a verified loss, a recorded amount still to reconcile, or a control step that demonstrably failed. If intent is still unknown, explain which audit record would distinguish a mistake from an override. A data-quality error that invalidates a KPI calls for an immediate scope correction and a rerun on corrected evidence.

### Decide which links to automate

- Run known joins during the current review when documented keys, business scope and units agree. Count duplicates and unmatched rows on both sides. Before adding amounts, check whether each key should appear once or multiple times. For valid splits or batches, reconcile the detail to the correct subtotal and check that the join reuses no transaction amount. Retain the source rows behind both sides of the join.
- Read the join diagnostics and coverage before relying on a result. Test a suspected mapping error on source rows, fix the mapping or use an authorized crosswalk, and rerun the affected check. An unreadable or conflicting optional incident index is recorded as a coverage gap and triage keeps the individual findings. When a key or independent source remains unavailable, state which decision is open and continue with the checks that have enough evidence. Keep unresolved payment amounts out of verified loss totals.
- Have the agent decide whether another source, join or ordinary explanation could change the recommendation. The agent can check timing, deductions or missing records with authorized tools and should continue when it can make progress. A shared name or amount can suggest where to look. It does not establish which invoices or payments belong together.
- Before delivery, independently recompute the amounts and counts behind the recommended action from the cited rows or a separate calculation. For saved cases, review the actual draft chat summary with `review_report.py --summary-file`. Reconcile any disagreement or explain the limitation. Put detailed calculations in the report. In chat, say what to do first, what checked out, and exactly what is needed to finish. Use plain terms such as "payment row missing" or "the two records disagree".
