# What should be paid, held or collected?

For a specific test, see [Revenue and customer money](tests-revenue.md) or [Suppliers, employees and operations](tests-operations.md) or [Accountant evidence](tests-tax.md).

Adapted and rewritten for FinDet from Open Money and Anthropic Finance. [Sources and changes](third-party-finance.md#procedure-sources). Recommendations and drafts only. Do not initiate payments, upload bank batches, alter supplier details or file anything.

## Cash available today

Before recommending a payment, identify the service or payroll cycle, counterparty, obligation ID, due date and settlement reference. A repeated amount and date pattern cannot allocate an earlier debit to a later bill. If allocation is unknown, lead with the funding gap assuming the scheduled obligations are still due. Give the gap if confirmed settlements are removed, identify which proof changes it and plan for the earliest deadline now. Prevent duplicate release without advising the owner to miss a valid obligation.

Start by bank account, legal entity and currency. Tie the prior close to posted inflows and outflows. Identify uncleared items, restricted deposits, customer money, cash already committed and any transfers counted on both sides. Separate bank-reported available funds from a calculated amount so a pending debit is never deducted twice. Confirm transfer restrictions before combining funds. Keep undrawn borrowing as a separate option.

List obligations by actual cutoff, lead time and consequence of delay. Identify critical services, payroll, lender limits, adviser-confirmed obligations, disputed bills, qualifying supplier deadlines and expiring discounts. One bill may have several reasons to pay but only one amount. Test which obligations can be met without relying on promised receipts. For each gap name the latest safe intervention, the lowest cash point and the evidence required to release a hold. Extend with the [weekly forecast](finance-procedures.md#13-week-cash-forecast) when warranted.

A discount of 150 to pay 9,850 now instead of 10,000 later saves 150 before funding costs. If early payment would break payroll coverage, show that conflict first. Never assume a deadline can move without agreement.

### Choose a feasible payment sequence

Use the owner's priorities and verified obligations. For each eligible account show cleared usable balance, minimum reserve, any overdraft already drawn and remaining headroom. Mark stale balances. Show the expected end of day separately from the current position. Check account concentration against supplied limits only.

Walk the proposed order by urgency, operational consequence and cutoff. Keep a running balance by account. Count a discounted amount only if all conditions hold. Show face amount and saving. When a payment cannot fit, mark it unfunded and examine the remaining items. Do not silently use money reserved for a more important obligation. Compare protecting that reserve with paying smaller items and show the cost of each choice. Never assume splitting, deferral or moving money between accounts is allowed.

## Suppliers and bills

1. **Identity.** Compare the onboarding record, contracting entity, tax registration, approved payee, beneficiary and change history. For a new account, obtain independent confirmation through a previously trusted route. A valid format does not prove ownership. Keep the original and revised instructions separate.
2. **Intake.** Capture invoice identity, service or supply dates, contract, description, base amount, taxes, credits, currency and terms. Rebuild the gross bill. Propose the account and cost centre using the actual business purpose and a comparable accepted entry. Explain uncertain coding.
3. **Match by line.** Compare ordered, delivered, independently accepted, returned, previously billed and newly billed units at the agreed price. Convert pack sizes explicitly. For milestones, verify acceptance and retention. Search both for unsupported bills and accepted work without a bill. Inspect [duplicate candidates](finance-procedures.md#duplicate-invoice-detector) before computing exposure.
4. **Authority.** Aggregate related requests according to the actual delegation policy. Verify the approver, effective dates, related parties and independent release. A bill can be supported and still lack approval.
5. **Supplier statement.** Normalize both sides to amount owed. Match references before amounts. Separate missing invoices, unapplied advances, withholding, returns, credits and timing. Tie opening plus charges less settlements and supported reductions to closing. Trace each credit to an offset or refund. A credit note alone proves neither. Give every source row one disposition. Bridge from the supplier closing total by removing supplier-only effects, adding book-only effects and adjusting supported differences to reach the book total. Show the residual. Repeated references and near-date amount matches remain candidates until independently linked.
6. **Return.** Show supported, disputed, already settled and still payable amounts. Give the distinct reasons to hold a payment without adding overlapping exposures.

**Example.** Of 60 accepted units, 25 were already billed. A new bill for 40 at 80 has 35 supported units worth 2,800 and 5 disputed units worth 400. A separate approval defect on the same bill can hold all 3,200. Potential overbilling remains 400.

## Collect what is actually owed

Before chasing a customer, check unallocated receipts, advances and credits for the same entity, party, currency and account. Confirm the remittance and invoice reference. Show how much is genuinely unpaid versus already received and awaiting allocation. Clearing an allocation does not improve bank cash. Draft corrections for approval.

Trace delivery to invoice, due date, disputes, receipts and allocation. Compare subsequent credits, refunds and write-offs. A processor paying 960 on a 1,000 sale may have withheld a fee, a reserve or a deduction. Obtain the settlement breakdown before treating 40 as unpaid. Match batch totals to the bank and constituent sales back to orders. Keep unapplied deposits separate.

Rank collection actions by amount, recoverability, cash deadline and the owner's relationship constraints. Draft the exact question or missing proof for each disputed item. Record each promise and compare it with the bank on the promised date. Carry short payments forward.

## Payroll and employee spending

- Build a bridge from last period through starters, exits, changed rates, attendance, variable pay, deductions, employer on-cost and net pay. Tie each batch to bank settlements, returns and reversals. A retry needs proof of failure for the same employee and cycle. Do not expose individual payroll details unnecessarily.
- For claims compare receipt, employee, purpose, merchant, dates, currency, tax, payment method and approval against the policy effective then. Report missing policy as a gap. Separate unreadable evidence from a genuine discrepancy.
- Tie card transactions to statements, claims, reversals and reimbursement history. Look for repeated receipts across employees, cards and cash. Check group meals, shared travel and duplicate exports before alleging excess. Isolate the amount actually claimed twice.
- Compare travel dates, nights, bookings, included meals, advances, grade and location against the applicable policy. For a confirmed policy gap draft limits as choices for the owner. Include exceptions, evidence, review responsibility and a way to appeal.
- Prepare a review schedule of approved unpaid amounts less supported advances and prior payments. Explain every exclusion. Check each advance is used once and reconcile the schedule to payroll and the cash plan. Keep disputed items apart. Never output a ready-to-send bank instruction.

## Indian evidence for the accountant

Keep one line per original document and return period. Separate the current comparison from the earlier exception. Where totals now agree, trace the specific correction through original reference, amendment period and response. Without that link report the old amount as still open and the current amount as matched separately. Never use an unrelated rejection as evidence that a purchase difference was corrected.

Apply only to a confirmed entity, registration and period. Obtain current official sources and the accountant's view before relying on classifications or dates. No assumed rates, deadlines or eligibility.

- Compare purchase and expense invoices with the register and GSTR-2B by registration, supplier, document, date and amendment chain. Keep original keys alongside normalized ones. Compare taxable value and each tax component separately. Identify missing records on either side, duplicates, credit notes and incorrect recipient details. Numerical agreement alone does not establish entitlement.
- For withholding, inspect the contract and actual service, payee status, booking and payment chronology, cumulative totals and any documented exceptions. Reconcile recorded withholding to the vendor balance and deposit evidence. Send unresolved classification or base differences to the CA.
- For small suppliers check evidence of classification, applicable dates, acceptance, written terms, documented objections and actual settlements. Keep unknown status visible. Ask the adviser to determine applicability before assigning a statutory deadline.
- For the CA or company secretary provide the exact discrepancy, affected documents, potential exposure, current portal status, deadline source and a question. Keep proof of submission, acceptance, correction and payment separate. A rejected submission remains open.
