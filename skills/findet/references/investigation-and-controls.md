# Investigate a concern and repair the process

For a specific test, see [Investigations and controls](tests-investigation.md).

Adapted and rewritten for FinDet from Finic, Anthropic Finance and Open Money. [Sources and changes](third-party-finance.md#procedure-sources). Use this when an owner suspects a loss, a process repeatedly fails, or a broad review needs an independent challenge.

## Start with exposure

If money may still be moving to an unintended payee, tell the owner immediately which payment, amount, date and instruction are at risk. Recommend contacting the bank through a trusted channel and holding an unverified retry. Preserve the evidence. Do not contact anyone or change an account.

Write down the precise question. “Did we pay twice?” requires settlement evidence. “Could a supplier change its bank account without independent review?” requires the change history and approval process. Keep these investigations connected without confusing the conclusions.

## Look for problems the current checks missed

[Check earlier cases](tests-investigation.md#find-a-genuinely-new-exposure) before calling a lead new. For repeated exceptions, [test both control design and operation](tests-investigation.md#test-whether-a-control-actually-works).

- Establish the population, period, number and value of records, missing sources and available identifiers. Start with the business process and how money or goods could be diverted. Look for unpaid work, duplicate outflows and unrecorded credits as well as misleading records.
- Compare rates and amounts against a relevant group, such as the same product, branch, approver or seasonal window. Examine changes before and after a new supplier, access change, incentive or system migration. Check whether volume or a new export explains the difference.
- Pivot from a questionable event to related invoices, beneficiaries, requesters, approvers, credentials recorded in access logs, devices where authorized, credit notes and later settlements. Redact sensitive identifiers in owner-facing work. Limit the search to the authorized scope.
- Check prior findings for overlap. Preserve useful negative results with the population and exclusions. If a hypothesis fails, say what evidence contradicted it. No signal in an incomplete export cannot support a clean conclusion.

## Decide which connections matter

Use [linkage guidance](finance-procedures.md#linkage-attributes) and [triage](finance-procedures.md#triage). Separate the event, person, business and destination. A shared office, similar name or common network is weak evidence. Even the same bank destination may be a documented collection agent. Test ownership, timing and independent identifiers before grouping parties. Look for relationships that the proposed explanation predicts and check for counterexamples.

Rank by preventable harm, urgency, evidence strength and the cost of the next check. Keep a distinct issue for each loss mechanism. Link overlapping alerts to one transaction so a repeat invoice, missing approval and changed beneficiary never become three losses.

## Prove or narrow a lead

Build a dated sequence from original request through approval, delivery, posting, payment, return and recovery. For each step identify who could act, who actually acted according to the records, what changed, what independent evidence exists and what is absent. Test the strongest legitimate explanation with the same care as the suspicious one.

| Observation | Compare with | What could change the conclusion |
| --- | --- | --- |
| Supplier instructions changed just before payment | Previous validated beneficiary, change request, access history, approval and bank destination | Independently confirmed change or a legitimate financing arrangement |
| Two payments appear against a single bill | Bank settlement identifiers, rejected batches, credits and later reversals | A failed first attempt, partial payments or duplicate export |
| Customer refunds concentrate under one operator | Original sale, return evidence, destination, workload and rights | Centralized handling, a product recall or a shift assignment |
| Stock disappears after an apparent transfer | Dispatch, receipt, unit conversion, count and cutoff on both sites | Goods in transit, a delayed posting or a pack-size conversion |

For each case state the observed event, supported exposure, actual cash loss if established, amounts recovered and unresolved remainder. A confirmed failed control can exist without a proven loss. An approved refund can still be unpaid. Use the [investigation procedure](finance-procedures.md#investigation) to challenge the conclusion before escalating.

## Test the control and draft the SOP

Walk one normal transaction and one exception from beginning to end. Ask for the actual record at each handoff. Distinguish the written rule, the permissions in the system, the action taken and the evidence retained. Check whether the same person can create a vendor, change payment details and release funds.

First ask whether the design would prevent or detect the problem in time. Then test whether it operated across the period. Verify the population against an independent total. Select high-risk events and ordinary cases from different staff, periods and locations. Record why they were selected. Never extrapolate a targeted exception rate to the whole business. Expand when exceptions cluster or missing evidence could hide a material exposure.

Draft the smallest workable improvement in the owner's language. State the trigger, required inputs, person responsible, independent check, authority, evidence to retain, deadline, exception route and backup. In a small team, test whether an independent owner review of the actual bank release can compensate for limited staffing. Do not invent an approval limit.

**Example procedure for changed bank details.** The request handler keeps the original message and logs the proposed change. A second authorized person verifies it using a pre-existing trusted contact and records how and when it was confirmed. The payment reviewer checks the destination against that confirmation before release. An uncertain match stays on hold. Test a legitimate update, a misleading email and an unavailable reviewer. After the next actual change inspect the confirmation and settlement evidence. If the process failed, identify exactly which step failed.

## Leave evidence someone else can continue

Use the [shared review](review-note.md) and the owner's existing filing convention. Keep the original question, evidence locations, rejected explanations, prior amount, unresolved point, next test and proof needed. Do not copy unrelated personal data. When continuing, compare every old open item with the evidence for that specific item. Preserve unresolved items even when a total has improved. A later clean period alone closes nothing.

## Test patterns across departments

Start with the actual event and a legitimate explanation. Use the [fraud reference](acfe-fraud-tree.json) to generate additional tests only where relevant. Never infer dishonesty from a score, digit pattern or unfamiliar name.

- **People and payroll.** Compare the employee list effective in each pay period with joining, termination, attendance, agency and final-settlement records. Test payments after departure, unexpected bank changes, recurring round allowances and overtime without operating activity. Check arrears, notice pay, reimbursements and shared family accounts before escalation. Tie the person and cycle to actual payment, not just batch totals.
- **Circular activity.** Trace a sale, funding, subsequent return, refund or onward transfer through dated references. Test whether amounts come back through a related entity after fees or splits. Distinguish documented intercompany funding, routine sweeps, reversals and reciprocal trading. Without independent evidence of the return path, describe only the observed legs.
- **Period manipulation.** Look for unusual manual postings around cutoff, later cancellations, unsupported adjustments, reversed sales, unapproved credit notes and other entries that make a target appear met. Check user permissions, automation, business dates, supporting work and next-period reversals. Test whether incentives or reporting rules changed and quantify the affected measure.
- **Missing activity.** Compare expected rent, payroll, processing fees, routine receipts and stock usage to reality. A disappearing cost can reflect an omitted posting or an operating change. Trace both. Where the same person controls data entry and evidence, seek another source before treating the records as independent.

For a suspected scheme, connect the events by time, identity, authority and economic benefit. Test a comparable unaffected group. Tell the owner which link would most change the assessment. Offer an anonymized relationship sketch for complex connections and keep identity evidence in the private work.
