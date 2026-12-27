# Can I trust these accounts?

For a specific test, see [Close and cash](tests-cash.md) or [Revenue and customer money](tests-revenue.md).

Adapted and rewritten for FinDet from Anthropic Finance, Anthropic Financial Services and Open Money. [Sources and changes](third-party-finance.md#procedure-sources). Use the part that can change the decision. Leave the originals intact.

## Take over existing books

Find the latest accepted close and the working copy people actually maintain. Check legal entity, reporting basis, locations, currency, cutoff, account mapping, bank accounts and who owns corrections. Recover these from existing records before interviewing anyone. Ask only for the missing fact that matters. If the owner has no books and wants them built, use [the workbook procedure](fieldwork.md#missing-accounts).

For each control account, take the last accepted closing balance as the expected opening. Compare with the current opening **before** reconciling the month. Trace any difference to a restatement, migration, reclassification, currency change or unexplained break. Keep both versions.

Trace a transaction forward from its source into the register, ledger and statements. Trace a reported balance back to individual entries. These directions test different risks. A perfectly balanced ledger can omit an entire day's sales.

## Reconcile without hiding old errors

For related entities, [reconcile reciprocal balances and subsequent reversals](tests-cash.md#reconcile-two-companies-before-combining-them) before eliminating anything.

1. Compare records for the same account, dates, currencies and sign convention. Identify backdated postings, settlement dates, reversals, bank-only fees and unposted receipts. Include both unmatched sides.
2. For bank reconciliations, start with statement cash, add verified deposits in transit and subtract outstanding payments. Correct supported bank errors separately. On the book side identify unrecorded bank credits, charges, returns and book errors. Compare the two adjusted balances. Do not post adjustments.
3. For receivables and payables tie the detailed open items to the ledger control. Reconstruct the opening, invoices, credits, allocations, write-offs, exchange effects and closing. Keep unapplied cash visible. Obtain both sides before proposing an intercompany elimination.
4. Preserve each exception's original amount, first date, evidence, expected clearing event and person responsible. Separate valid timing differences from errors and unsupported amounts. Look for subsequent clearance using the original payment or document reference. Reverse the conclusion if a credit later bounces.
5. Report the unexplained balance **and** the gross unresolved debits and credits. Two unrelated errors can net to zero.
6. Age each unresolved item from the original event. Bridge the opening exceptions to the closing list with additions, supported clearances and documented corrections. Show counts and gross values by category. Flag a growing group, a missed clearing date or a recurring manual fix against the actual close policy. Carry its original age across reports. Assign follow-up to someone able to obtain independent evidence.

**Example.** A statement shows 84,000 and books show 90,000. A deposit in transit of 9,000 and an unpresented cheque of 3,000 explain the difference numerically. Check both on the next statement. If only the deposit cleared, the cheque remains open even if the next month balances. If both cleared, cite the two new entries against the two old items.

## Close with dependencies

Build the calendar backwards from the owner's reporting deadline and real source arrival dates. Run independent reconciliations together. Identify what blocks another task. For example, final stock movements affect cost of sales, which affects gross profit and the management report.

- **Cutoff.** Test deliveries, customer acceptance, returns, unbilled services and later credits either side of period end. Compare timing to the agreement and accounting policy. Inspect the next period for delayed bills or early revenue.
- **Assets.** Roll forward cost and accumulated depreciation separately by class. Tie additions to receipts, commissioning and availability for use. Check transfers, disposals, depreciation start, useful life and evidence of continued use. Flag missing assets and repairs recorded as additions for review.
- **Journals.** For each proposed adjustment identify entity, effective date, accounts, debit, credit, basis, supporting evidence, reviewer and reversal condition. Show its effect on profit, balances and cash separately. Trace prior estimates to the eventual invoice before proposing another accrual.
- **Example.** Services worth 12,000 were accepted before close. A 7,000 invoice is already in expenses. Subject to the accounting policy, propose only the supported 5,000 balance as additional expense and accrued liability. Show how the accrual will be released when billed. There is no new bank movement.
- **Daily update.** Compare yesterday's open work with today's proof. Report the longest dependency delaying completion, overdue evidence and who can unblock it. Reopen affected tasks when late entries change the numbers.

Use the existing [cutoff](finance-procedures.md#cutoff-check), [journal](finance-procedures.md#journal-entry-review) and [close](finance-procedures.md#close-readiness-scorecard) procedures if useful. Only describe the scope actually checked. A management estimate may be enough for a reversible decision while the accounting close remains open.

## Rebuild the three statements

Map each ledger balance once, preserve contra accounts and identify unmapped items. Link net sales less cost of sales to gross profit, then overhead, financing, tax and net result. Reconcile assets to liabilities plus equity. Explain direct equity movements, distributions and prior adjustments separately.

Bridge net result to operating cash through noncash items and movements in operating assets and liabilities. Distinguish purchases of equipment, borrowing, principal repayments and owner funding. Tie the final cash movement, including currency effects where relevant, to independently evidenced closing cash. Keep restricted funds separate from spendable cash.

If these links disagree, isolate the first period and first broken link. Show the founder the range that can be supported and which decision should wait.

## Audit a spreadsheet before relying on it

Read the model as its owner uses it. Identify hidden tabs, filters, manual overrides, stale links, cached results and formulas that stop before the last row. Compare neighboring formulas across periods. Distinguish intentional assumptions from unexplained constants. Keep identifiers with leading zeros, originals of ambiguous dates and the original row count. Flag potential duplicates for evidence before excluding them.

Make a reversible change to one input on an authorized copy. Predict the direction and amount of change. Recalculate, trace dependent totals, restore the input and confirm the original output returns. If the host cannot recalculate, say which outputs remain untested. Leave a short repair list showing location, old value, proposed change, reason and effect.
