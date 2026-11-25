# Monthly founder & small-team finance review

## Trigger
Monthly or quarterly check-in: bank vs. books tie-out (with TDS / payment-gateway deductions), spend spikes, Razorpay/marketplace payouts, AR/AP overdue ageing, cash-limit hygiene, and employee expense policies.

## Chat flow

- **Start from the user's decision and the records available.** Inspect authorized evidence and resume the case when one already exists. An explicit question sets the scope. For a broad review, look for a material decision you can substantiate quickly.
- **Choose the next check by its consequence and what it can resolve.** Consider a documented deadline, the scale and reversibility of the exposure, the reliability of the available records, and whether a small check could change the decision. A receivable may come first if it funds an imminent payment. A same-day payroll exception can take precedence over a later supplier deadline. If no deadline is documented, use the best-supported issue and record the next evidence needed. Treat an inferred dependency as a question until supported.
- **Show a useful checkpoint and continue in scope.** After review, explain the observation, its evidence, and the decision it affects. Recommend the next check and carry it out when authorized. Ask only for information or access that would change the result. Update the next action when new facts arrive. Save blockers and any material prioritization choice in the case. Use one Founder Queue across workflows.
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

Use the same case-scoped task ID from intake through closure. Pass `--case-dir` and `--task-id` to `verify_checks.py` and `triage.py` for work on a ready task. Use `case_manager.py log --task-id T-ID` to record manual checks, access requests or new information, including while the task is waiting. Review the result against the task's objective before closing it.

| State | How to use it |
| --- | --- |
| Pending or in progress | Work the agent can take up now, or a pending task with `--depends-on T-ID` that waits for another task. Add prerequisites before their dependents. |
| Blocked | The next step depends on information, authorization or a decision from outside the taskboard. In `--blocker`, record what is needed, who can supply it if known, and what will let the agent resume. |
| Done | Record what was completed, link the supporting evidence or finding, and use `--outcome` for the result or why the user closed it. |
| Insufficient evidence | Use for a concluded review whose evidence limit has been recorded. If further work is still expected when a specific record arrives, keep the task blocked. |

On a follow-up, resumption, or arrival of authorized evidence in an active session, run `case_manager.py resume --json`. Read its ready tasks and unmet prerequisites. Update the task that received the new information, then continue any newly ready work within scope. A completed prerequisite makes its immediate dependents eligible when their other prerequisites are also complete. Reopening a prerequisite or correcting its completed outcome, evidence links or prerequisite set puts active and completed dependents back in pending and preserves their previous outcomes in the journal. Continue independent work while a source or approval is pending.

When resuming a saved case, give a brief user-facing update after reading the taskboard and before running new checks. Say what is ready, what is still waiting and what would unblock it, and which authorized check comes next. If there is no pending work, say so. The update is informational, so continue within the existing authorization. If the next action requires new access or a user decision, ask for that specific input and continue independent authorized work.

At useful checkpoints, tell the user what closed, what remains open, what would unblock it, and what the agent is doing next. Case work runs in a user-directed session by default. Resume a saved case when the user returns or directs the agent to continue. A future background investigation would require explicit user opt-in. A requested reminder is a separate request to notify, with its own schedule and authorization.

The Markdown report and optional workbook include the same ledger, and report review checks both against the current case. An interim report can pass review with disclosed open work using `review_report.py --allow-open-tasks`. Keep each open task and its blocker visible until the evidence arrives or the review reaches a recorded conclusion.

## Workflow
1. **Reuse company context:** If a profile exists (`"<SKILL_DIR>/scripts/profile_manager.py" show --profile-dir "<dir>" --json`), use its recorded currency, FY start, mapping presets, verified exceptions and approved rules. Select checks based on the case. The command examples below illustrate supported options.
2. **Map messy bank/Tally/PG exports deterministically:** Run `map_table.py inspect` (defaults to `--preview-rows 15` and returns advisory `suggested_skip_rows` to clear 10-line HDFC/ICICI/SBI or Tally preambles; pass `--pdf-password` if an Indian bank PDF fails with `[PASSWORD_PROTECTED_PDF]`) then `map_table.py map` (or saved `--profile-dir` + `--preset`) into `<case-dir>/working/`. Handles `Rs.`/`INR` prefixes, trailing `/-` (`Rs. 1,25,000/-`), `"-"` empty debit/credit tokens, mixed Excel serial + text dates (`01 Apr 2026`, `01/04/24`, `01.04.2026`), `--amount-col` + `--dr-cr-col` (including `Type=DR/CR`), and `--require-cols` / `--drop-row-regex` to drop `Opening Balance`, `Closing Balance`, `Grand Total`, or `****` footer rows cleanly.
3. **Run targeted deterministic checks (`"<SKILL_DIR>/scripts/verify_checks.py"`):**
   - **Net-of-TDS / PG-fee matching (`match`):** Pass `--deduction-rates 0.01,0.02,0.10,0.0236 --deduction-tolerance 1.00` so legitimate TDS-netted service bills (1%, 2%, 10% on `taxable_amount` or gross) and Razorpay payouts (2% MDR + 18% GST = 2.36%) reconcile cleanly without false partial-payment noise, while catching missing payouts or unmatched bank debits.
   - **Duplicate, vendor bank & PAN collusion check (`duplicates`, `vendors`):** Check double payments, card/UPI repeats, unlisted bank accounts, and 10-char PAN (direct or inside 15-char GSTIN) overlaps with employee records (`vendor_employee_pan_overlap`).
   - **Burn, spikes, MSME ageing, concentration & cash limit (`spend-summary`):** Run `--input "<txns.csv>" --open-invoices "<ar_ap.csv>" --cash-daily-limit 10000 --overdue-alert-days 45 --ageing-basis invoice_date [--concentration-alert-pct 40] --default-currency INR` to summarize monthly burn totals, top vendors, >30% spend spikes, counterparty concentration (`counterparty_concentration`), AR/AP ageing (MSME Section 43B(h) 45-day check automatically filtering `medium`/`large`/`trader`/`non_msme` rows into `lookalikes_filtered`), and daily cash disbursements (respecting India Sec 40A(3) ₹35,000 GTA transport exception).
   - **13-week rolling CFO cash flow, buffer & stress test (`cfo-cashflow`, see `cfo-cashflow-runway.md`):** Run `--input "<bank_txns.csv>" --open-invoices "<ar_ap.csv>" --cash-balance <amount> [--min-cash-buffer <amt>]` to detect interim cash troughs (`projected_cash_crunch`), buffer dips (`cash_buffer_breach`), AR delay stress risk (`cashflow_stress_vulnerability`), and burn runway (`short_cash_runway`) while holding overdue AR out of immediate collection assumptions.
   - **Asset use and continuity-critical payments (`asset-continuity`):** Use the [operations playbook](operational-fraud.md#paid-assets-usage-and-business-continuity) to reconcile equipment purchases, the asset register, and usage. Check payables against separately documented operating consequences and settlement cutoffs.
   - **Approved custom policies (`custom-rules`):** Run user-approved company recipes (`recipes/*.json`) via `verify_checks.py custom-rules --input ... --recipe ...`.
4. **Consolidate & verify zero dropped requests:** Run `"<SKILL_DIR>/scripts/triage.py"` and `"<SKILL_DIR>/scripts/case_manager.py" check-gaps --json`.

## Checkpoint
Lead with the decision and cite the evidence. Keep the main view short and adapt it to the user's needs. The Founder Queue defaults to five visible incidents. `case_manager.py report --queue-limit N` adjusts the view. Use `--focus-finding F-NNN` to bring an open incident forward among items with the same deadline or items without a date. The earliest documented dates remain visible in order. These settings affect presentation. Keep the broader evidence and monthly summaries in the same case report.
