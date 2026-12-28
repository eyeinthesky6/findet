# Review every expense head and find savings

Start with the company's own expense accounts, ledger and evidence scope. In a small business this might be a Tally export, a chart and postings from ERPNext, or the owner's approved spend categories. List all the supplied heads. Build a case flow for each material head and group heads that share the same source, approval and operating process. Use the company's names and controls to select checks. A category missing from a starter catalog still deserves a review.

## Build the expense inventory

```powershell
python "<SKILL_DIR>/scripts/verify_checks.py" spend-summary --input "<expense-postings.csv>" --expense-heads "<expense-account-register.csv>" --case-dir "<case-dir>" --out "working/expense-heads.json"
```

Use one scoped accounting basis for spend. Prefer the expense side of posted entries for a booked-cost review. Keep card statements, bank debits, employee claims and cash vouchers as corroboration or separate payment scopes. Match them to the same underlying expense when possible. Adding all sources together can count an invoice and its payment more than once.

Map `entity_id`, `account_code` or `account_head`, `date`, `amount`, `currency`, and observed `payment_mode`. Filter the inputs to the period you can prove. Supply ledger expense accounts for the same entity and scope. The register provides the list of expense heads even when a head has no supplied postings. Use `--review-expense-heads` to inventory observed heads while the register is pending. Use the source's account codes consistently. Keep an unclassified row visible until it can be mapped.

Use `entry_kind` for known movements. `expense_credit` identifies a dated credit against expense. `internal_transfer`, `card_settlement`, `petty_cash_funding`, `loan_principal` and `supplier_payment` are excluded from booked-cost totals in this view when explicitly classified. The payment itself remains available to check cash movement or approval. Confirm whether the source represents an expense, an advance, a liability settlement, capital expenditure or a transfer when that distinction affects the decision. 

The saved check lists activity, charges, credits, net and monthly balances, currencies, modes and sample locators for each head. The FinDet Report shows the inventory counts. When the check is saved under `working/`, the companion workbook includes the full `Expense_Heads` table. Use it to drive individual reviews and keep outcomes, open questions and actionable issues in the same case. A head with no supplied rows remains a coverage question unless the source scope establishes its actual activity.

## Check how each head spends money

For each head, ask what the company is paying for and what creates the obligation. Compare actual quantity or usage, effective rate, changes and the independent approval or delivery record. Ask how the largest charges, sensitive exceptions and recurring costs arise. Use the known company terms and a genuine normal example to test a lead. Use [the common leakage checklist](hypothesis-driven-investigation.md#screen-for-common-leakage-first) when records omit a control.

The business-flow planner accepts an optional `channels` list, such as `["card", "petty_cash", "bank"]`. Use verified payment modes from the inventory to narrow channel-specific questions. When channels are still unknown, ask whether the business uses them and request one actual example. Keep bank fees, card purchases and float usage distinct when tracing them back to expense heads.

```powershell
python "<SKILL_DIR>/scripts/verify_checks.py" treasury-audit --card-txns "<cards.csv>" --reimbursements "<claims.csv>" --petty-cash "<cash-counts.csv>" --bank-charges "<fees.csv>" --case-dir "<case-dir>" --out "working/spend-channels.json"
```

Supply whichever channels are available. Use one declared scope and stable entity keys. Distinguish the booked amount, cash that moved and what is still in question.

| Channel | First checks and sources |
| --- | --- |
| **Company cards** | Match distinct `transaction_id` or `record_id` values using the same stable masked `card_id`, `merchant_id` or merchant, posting date, currency and amount. Pending authorizations, reversals and repeated export IDs are separated from candidates. Check the original charge and reversal, item receipt, business use, card policy and employee claim or AP payment. |
| **Petty cash** | Use one dated snapshot per `float_id` with `opening_cash`, `replenishments`, `voucher_total`, `bank_returns` and the physically counted `cash_count` in the same currency. Record zero explicitly where the sources establish zero. Verify the count, reconcile the float, then sample serial vouchers, cash custody, off-book reimbursements and independent sign-off. |
| **Bank charges** | Group statement debits by `account_id`, `fee_code` and currency. Compare a posted `amount` with its independently mapped `allowed_amount` and `tariff_ref`, for that date and the same tax, tier and service basis. Read the effective agreement and actual refunds or waivers. Missing terms leave the comparison open. |
| **Suppliers and contracts** | Compare purchase terms, actual receipt, negotiated rates, invoices and payments. Test duplicates, price or quantity changes, unused retainers, unclaimed credits, bank changes and approvals. Include payable duties that protect continuity. |
| **Payroll, contractors and recurring costs** | Compare earned or used amounts with effective terms and actual movements. Check active people and hours, approved rates, cancellation terms, utilization, subscription seats and other commitments. For unusual heads, create a test from the company's process and source records. |

## Run cost-reduction and prevention projects

Define one decision question in the case, such as “Which renewals can we reduce without losing capacity?” or “Which fees can be refunded or avoided at the next renewal?” Establish a comparable baseline, the cost driver, the alternative, effective date, switching or penalty cost and the evidence needed to act. The account inventory supplies candidates. Use contracts, usage, quotations and actual payments to decide which candidates are worth pursuing.

Use the [cash register and bank review](general-leakage-triage.md#review-bills-claims-and-renewals) to connect posted bank or card payments to dated terms and a later paid bill. Feed the same cash register to the forecast so internal transfers do not inflate the gross totals.

| Result | What to record before reporting it |
| --- | --- |
| **Possible future savings** | The baseline and comparable alternative, assumptions, volume, term, and one-off costs. State the decision date and the owner who can verify service impact. |
| **Confirmed overcharge or credit due** | The effective rate or obligation, billed amount, approved changes, same-scope units and the original records. Separate an amount claimed back from cash recovered. |
| **Savings achieved** | The changed contract or process and a later paid invoice, bank credit, or other independent result on a comparable basis. Keep a one-off refund apart from recurring savings. |
| **Fraud or waste prevention** | The control and actual failure mode, the independent check that would prevent it, and a retest. Avoid duplicating today’s exposure as tomorrow’s savings. |

Save the analysis and supporting documents in the existing FinDet case. Record the user's decision and next deadline on its taskboard. Keep one consolidated report with priority actions and the expense inventory behind them.

## Learn from comparable tools

| Tool | What to reuse or learn from |
| --- | --- |
| AppZen | Its documented cross-channel card, invoice and expense audit is a reference for linking evidence before reimbursement. Apply the workflow through FinDet's own checks and the user's authorized data. [AppZen spend audit](https://support.appzen.com/hc/en-us/articles/4408625195539-AppZen-Product-and-Services-Descriptions) |
| MindBridge | Its control-point approach is a reference for testing observable accounting risks separately and showing why an entry was selected. Keep FinDet's source-based findings and case review as the authority. [MindBridge control points](https://support.mindbridge.ai/hc/en-us/articles/360055739874-MindBridge-score) |
| Microsoft Finance Agent | Its period-over-period and plan-versus-actual workflow is a reference for explaining changes rather than returning variance tables alone. Use the customer’s declared basis and comparable periods for the FinDet project. [Microsoft variance analysis](https://learn.microsoft.com/en-us/copilot/finance/variance/analyze-variances) |
| Ramp | Its usage, renewal and pricing workflow illustrates how to connect spend to a commercial decision. Use the customer's contracts and authorized benchmarks for actual savings estimates. [Ramp spend and savings guidance](https://support.ramp.com/how-ramp-can-save-your-business-time-and-money/) |
| ERPNext, DuckDB, Cardinal and FOCUS | Use ERPNext's scoped chart and GL exports when present. Use FinDet's existing optional local DuckDB queries for large extracts. For a specific public tender or technology cost project, consider Cardinal on OCDS records and FOCUS on compatible vendor billing data. [ERPNext accounting](https://docs.frappe.io/erpnext/accounting-introduction) · [DuckDB](https://duckdb.org/faq) · [Cardinal](https://github.com/open-contracting/cardinal-rs) · [FOCUS](https://focus.finops.org/) |
