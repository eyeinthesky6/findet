# Specialist procedures

Use the relevant section only, alongside the [role tests](team-review.md). These are edited MIT source selections. The permissions and evidence rules of FinDet apply throughout. Follow the actual contract, accounting basis, approved limits, calendar and currency. Never assume a regulator, filing date, tax rate or amount. Treat suggested entries as private proposals. No posting, payment, approval or submission. No paid flag proves settlement. Resolve identity and independently match the bank before concluding that money moved.

Open Financial Technologies supplied the first ten procedures. Finic supplied the last three. [Source versions and permissions](third-party-finance.md).

## 13-week-cash-forecast

Keep promises and overdue invoices outside available cash. Show expected collections separately. Stress the largest customer arriving late and a delayed supplier concession. Check daily minima around payroll.

1. Lay out 13 weekly columns. Put each known receipt and payment in the week of its **expected cash date** (the due date moved by the collection or payment pattern). State the rule used for each class.
2. **Recurring flows** are counted by how many times they occur inside the 13 weeks. A flow that falls just before the start date is not counted. A flow whose amount you did not give (for example advance tax) is **Open** and named in the verdict as understating the shortfall.
3. Compute weekly opening cash, receipts and payments by type, net flow and closing cash, in total and (if mapped) per account.
4. Mark the weeks where closing cash is below the minimum. **Low point** = the lowest weekly closing balance. **Shortfall** = the minimum minus the low point (shown only if the low point is below the minimum; also show the gap below zero if the balance goes negative). Also report the **first week below the minimum**.
5. Show what drives the low point and what moving it would do, as questions (for example "can this vendor wait a week?").
Each week's closing cash equals opening plus receipts minus payments; receipts in the table plus **Unscheduled** equal the AR input total, and payments in the table plus Unscheduled equal the AP input total; recurring flows equal amount times the number of occurrences in the window.

## approval-routing

1. For each payment find the matrix rows that apply. If **one** row applies, use it. If **more than one** applies and they **agree** on who approves, use it. If they **disagree** on approvers, the payment goes to **Needs a decision** with both rows quoted; it is not guessed.
2. Propose the **required approvers** by role and name where the matrix gives names, applying delegations valid on the as-of date.
3. Check **segregation of duties**: the initiator is not an approver. If the initiator is the **only** matrix approver, flag it and ask who should approve instead; if the matrix has a next level, name it as a question.
4. Flag: **No matching rule** (including a payment type the matrix does not cover), **Over the highest limit** (name the escalation path if given, otherwise ask), **Initiator is approver**, **One approver where two are required**, **Delegation expired or approver on leave** (only with dates), **Split risk** (only with vendor data).
5. Group clean payments by approver. Payments needing two named approvers are listed as a **joint line** so they are not double counted.
Every payment appears in exactly one of the routed list or the needs-a-decision list; each exception quotes the matrix row it was tested against, or "none, no rule".

## cutoff-check

1. **Sales invoiced early:** invoice posted in the period, delivery or service after the period end.
2. **Sales delivered but not invoiced:** delivery on or before the period end, invoice posted after (unbilled revenue to accrue, a question).
3. **Purchases booked early:** bill posted in the period for goods or services received after the period end.
4. **Purchases missing:** goods or services received on or before the period end with the bill posted after, **or no bill at all** (label the no-bill case **Hypothesis** and refer to `accruals-prepaids`).
5. **Credit notes and returns** posted in a different period from the sale they reverse.
6. **Posting date vs document date** in a different period, with no reason (an observation, not the main test unless no other applies).
7. **Services over the period end:** a bill covering days on both sides: the split is a **Hypothesis** and a question.
Every entry names the dates it was judged on; the counts, gross values and profit effects each reconcile to the summary; the Supported and Hypothesis effects are totalled separately.

## accruals-prepaids

1. Build the **accrual table**: item, vendor, basis (receipt or time), arithmetic, amount, debit (expense) and credit (accrued liability), reversal date, Label (**Supported** if the receipt or contract is in your data, **Hypothesis** if an estimate).
2. Check **prepaids**: amortisation posted equals the schedule for the period, balances that did not amortise, fully amortised items still on the schedule, and the **schedule balance against the ledger balance** (difference shown).
3. Show the **effect on expenses**: gross accruals added, accruals reversing from last period, and the net. State whether the prepaid catch-up is included.
Every accrual shows its arithmetic and a label; the table total equals the sum of its rows; no item is both accrued and invoiced in the period; the prepaid schedule balance reconciles to the ledger or the difference is shown.

## close-readiness-scorecard

1. **Reconciliations:** bank and sub-ledger (AR, AP) balances that agree to the trial balance; unreconciled differences above materiality.
2. **Accruals and prepaids:** recurring accruals present this month; accruals that look missing compared with last month; prepaid balances that did not amortise.
3. **Balance sheet hygiene:** unusual balances (negative payables or receivables, suspense or clearing accounts not zero, old items), and accounts that were active last month but are empty now.
4. **Documentation:** journals without narration, support or an approver; checklist items not signed off.
A dimension with no input is rated **Open**, never Ready; the verdict follows the rules in the approved plan; a **Not ready** rating rests on **Supported** evidence (a Hypothesis alone can set at most Watch); every blocker names the account or item and the amount. Blockers are ordered by the absolute movement or balance in the reporting currency.

## duplicate-invoice-detector

Keep raw identifiers. Confirm each normalization rule, time window and approval threshold. Interpret “paid twice” as a lead requiring two distinct settlement traces.

| Test | What it finds | Output group |
|---|---|---|
| 1. Exact duplicate | Same vendor, same normalised invoice number, same amount | **Likely duplicate**, or **Two paid flags** if both rows are paid |
| 2. Near duplicate | Same vendor and amount within the short window, or numbers equal after normalising | **Likely duplicate**, or **Two paid flags** if both rows are paid |
| 3. Same invoice, amount changed | Same vendor and normalised number, different amount | **Likely duplicate** (label the amount difference) |
| 4. Possible split | Several invoices from one vendor inside the window, each just below a limit, together above it | **Possible split** |
| 5. Unusual | Round-amount clusters, amounts far from the vendor's usual range (needs vendor history; otherwise **Open**) | **Unusual** |
| 6. Two paid flags | Any duplicate group where two or more rows are marked paid | Always shown first |
Every flagged group lists the exact rows it came from; nothing is flagged on a single weak signal without saying so.

## flux-analysis-explainer

For a zero or negative comparison base, show amounts and explain why the percentage is unsuitable.

1. Compute change and change % for every account and for the total lines.
2. Select the movements by documented materiality. Add one **roll-up row** for all unselected lines so the table reconciles to the change in the total.
3. For each selected movement write the explanation as **Supported**, **Hypothesis** (a plausible cause from the pattern, to be checked) or **Open**. Never present a Hypothesis as fact.
Selected movements plus the roll-up row equal the change in the total line at the reporting precision; every explanation carries a label; a row with a partial note is split.

## intercompany-reconciliation

Match both ledgers by counterparty, document, currency and settlement. Align opposite signs and avoid netting away missing reciprocal entries.

1. Normalise and match.
2. Build the **bridge** from A's balance to B's. Include **zero-effect items** (Timing, Disputed) as rows with amount 0 so every unmatched item appears; show the **unexplained remainder**.
3. For each difference give a likely cause as a **Hypothesis** and the question to ask.
4. List what must be settled **before consolidation**: items to book, items to eliminate, items to leave visible.
The bridge ends at B's balance plus the stated remainder; every line of both files is counted once; the number of unmatched items in the bridge equals the number across the item tables.

## audit-trail-pack

1. Match each request to the documents that could satisfy it, by description, name and date; list all matched documents (separated by semicolons) and why.
2. Give each request one status: **Available**, **Partial**, **Missing**, **Not applicable** or **Open**.
3. For Partial and Missing requests say **what is needed**, who might hold it and the **due date**.
4. Check evidence quality from the index: date rule, approval or signature noted, draft marker in the name.
5. Group the requests by owner and by due date.
Every request has exactly one status; every Available row names a document; every Partial and Missing row has a "what is needed" and a due date; the counts in the verdict equal the checklist.

## journal-entry-review

1. Period-end clustering. 2. Round amounts. 3. Weekend, holiday and out-of-hours posting. 4. Self-approval (the same user posted and approved) and user concentration, reported on separate rows. 5. Missing or weak narration (blank, one character, or generic such as "adj" or "correction"). 6. Unusual account pairs. 7. Back-dated entries.
The review list is the **union** of flagged entries, so test counts overlap and are not expected to add up to it; every entry on the list names the tests it tripped. Nothing is flagged on Benford alone without saying so. A test with mixed evidence (for example self-approval Supported, concentration Hypothesis) is split into two rows so each row has one label.

## linkage-attributes

**Never expand a cluster on a weak signal alone, and never on a single
moderate signal alone either.** Linkage on weak or single-moderate
signals is the #1 way fraud investigations produce false coordination
narratives — finding a "ring" that's actually just shared infrastructure
used by unrelated actors.

## triage

- **Surface boundaries early**, before computing exposure on all
  candidates.
- **Don't force a cluster.** If users don't share strong attributes
  and don't co-occur on moderates, "uncorrelated one-offs" is the
  right answer.

## investigation

- **Hypotheses before queries.** Every evidence query should be tied
  to a specific hypothesis it's testing. Running queries without a
  hypothesis is fishing, and it produces evidence that doesn't help
  the reader of the final writeup.
- **Negative results are evidence.** A query that returns "the
  hypothesis isn't supported" is just as valuable as one that
  confirms it. Record both with equal seriousness.
