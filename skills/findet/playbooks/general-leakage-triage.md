# General leakage triage (broad or unspecified concern)

**Contents:** [Trigger](#trigger) · [Start with one export](#start-with-one-export) · [Incomplete-evidence discipline](#incomplete-evidence-discipline) · [Stopping rule](#stopping-rule)

## Trigger
The user reports unexplained margin erosion, cash shortfall, or broad concern ("something feels off") without yet pointing to vendor payments, revenue, or a single process.

## Start with one export

Review the file the user supplied as soon as its source, company and period are clear. Register the original in the case. Use `map_table.py inspect` and its field suggestions to map only the fields needed for the first check. Preserve the original rows. If a field is ambiguous, use checked fields for independent work and ask one focused question about the decision that depends on it.

Use the [evidence and capability map](../docs/EVIDENCE-AND-CAPABILITY-MAP.md) when a posted movement needs to be traced into invoices, payroll, settlement records or approvals. It gives the source that can establish each part of the conclusion.

| What the user supplied | Start here | What you can give them |
| --- | --- | --- |
| Bank statement | Run `bank-activity` on posted rows for one confirmed bank account. Verify the amount sign from the original statement. Pass `--positive-means inflow` if the mapper used `credit_positive`, or `outflow` for `debit_positive`. Pass `--movement-id-field` only for an ID confirmed to identify one posted movement in that account. | Money in and out for the dates and currencies supplied, repeated export rows removed, and the first evidence needed for excluded entries or to explain what the money settled. |
| Supplier invoice or payment register | Run `duplicates` on the mapped register where the date, amount, currency and business references are clear. Run `completeness` where the expected scope or sequence is known. | Specific repeated bills or payment entries worth checking, with exact source rows. Follow with the bank export or original invoices for the flagged IDs. |
| Expense ledger | Run `spend-summary --review-expense-heads` after confirming the postings represent one accounting basis. | Where spend went, which heads lack reliable mappings, and what stands out within the period compared. |

```text
python "<SKILL_DIR>/scripts/verify_checks.py" bank-activity --input "<case-dir>/working/bank.csv" --positive-means inflow --case-dir "<case-dir>" --out "working/bank-activity.json"
```

Use the same triage, report and review gate for the checkpoint. Say what the figures measure and give the posting dates and source. If no stable movement ID is available, the amounts count the supplied rows and uniqueness is unverified. If an ID conflicts or a row is unusable, report the excluded rows and the resulting coverage limit. When interpreting cash out, check what it paid for before calling it expense, overpayment or leakage. Continue additional authorized checks where their inputs are already available.

### Check that the bank statement adds up

Map the original running balance if the statement prints one. Keep the original posting order, including same-day rows. Include the statement's printed opening and closing balances as separate amounts. Give their original row or page-and-line locators when available. Map amounts in the account currency. Use positive balances for cash and negative balances for overdrawn cash, regardless of the sign convention used for transactions.

```text
python "<SKILL_DIR>/scripts/verify_checks.py" bank-activity --input "<case-dir>/working/bank.csv" --positive-means inflow --opening-balance 100.00 --opening-row 2 --closing-balance 70.00 --closing-row 6 --running-balance-field running_balance --statement-order newest-first --case-dir "<case-dir>" --out "working/bank-activity.json"
```

Read the full-period result and the running balance result independently. When the statement supplies only a running balance, the first printed value can anchor checks from the second posting onward. If a running balance is missing, that breaks the row-by-row comparison at that point. If a transaction is excluded or disputed, resolve it before checking the statement balances. Report the first broken comparison and both source rows if available. A difference can come from an omitted row, wrong sign or order, an extraction problem, or the source itself. Confirm the original bank record before assigning a cause.

When the same original statement prints total debits or credits, pass `--printed-debits` and/or `--printed-credits` with `--totals-row` if its locator is available. FinDet checks those gross amounts independently. Errors in both directions can cancel in the net balance. Preserve conflicting published figures and test any proposed correction on a separate working copy.

### Follow the cash patterns that can change a decision

- **Check arithmetic at intake.** hledger uses the bank's running balance to check each imported posting. FinDet applies that idea to the supplied statement and can find a row error even when the opening and closing balances agree. [hledger balance assertions](https://hledger.org/checking-for-errors.html)
- **Find the cash low point.** Ocrolus reports balance and cash metrics by account and period. FinDet shows the lowest printed running balance with its source row. Use it to identify when payroll, tax or a critical supplier payment might need attention. Check a future obligation against its real due date and funding sources. [Ocrolus cash flow analytics](https://docs.ocrolus.com/docs/export-cash-flow-analytics)
- **Keep document and transaction findings distinct.** FinBox and Perfios describe separate checks for document changes and transaction irregularities. Route a suspected export or PDF issue to the original bank download and available document checks. A failed balance calculation alone cannot assign intent. [FinBox fraud documentation](https://docs.finbox.in/bank-connect/fraud.html) · [Perfios Bank Statement Analyser](https://perfios.ai/in/products/bank-statement-analyser/)
- **Review repeat debits before the next renewal.** Plaid groups recurring streams by description, amount and cadence. With enough history, compare dated, posted amounts for the same verified counterparty and currency. Check mandate or contract terms before calling a price change an overcharge. Use existing spend and fee checks when those inputs are available. [Plaid recurring transactions](https://plaid.com/blog/recurring-transactions/)
- **Find the other side of a movement.** Actual Budget links transfers across accounts with identifiers. Use the money map to check both statements and company ownership before excluding a transfer from company-wide spend. If a credit could be a refund or a failed-transfer reversal, find its original debit and bank reference before classifying the credit. Follow supplier credits through the existing settlement review. [Actual Budget transfer reference](https://actualbudget.org/docs/api/reference/#transfers)
- **Document the action on the open item.** Anthropic's Finance & Accounting plugin uses reconciliation and audit support as separate workflows. Save FinDet's evidence and its exact next question in the existing case and report. [Finance & Accounting plugin](https://github.com/anthropics/knowledge-work-plugins/blob/main/finance/README.md)

### Run the bank pattern checks

Use the same case as the balance check. Register the original statements and the evidence behind any expected return, coverage claim or account ownership. Map posted rows to `entity_id`, `bank_account_id`, `currency`, `movement_id`, `date` and signed `amount`. Keep original row locators, bank references and any explicit `posting_status`. Use consistent signs across the supplied statements.

```text
python "<SKILL_DIR>/scripts/verify_checks.py" bank-patterns --bank-statements "<case-dir>/working/bank-a.csv" --positive-means inflow --as-of-date 2026-04-30 --case-dir "<case-dir>" --out "working/bank-patterns.json"
```

| Decision | Fields and evidence | Result |
| --- | --- | --- |
| **Did money that was due back arrive?** | Add `--return-expectations` for confirmed notices with the scope fields, `return_id`, `original_movement_id`, `return_kind` (`refund` or `failed_transfer`), `return_amount` and `return_due_date`. If the posted debit itself records the expected return, use the same return fields on that row. Its movement ID can serve as the return ID, and a confirmed failed transfer can use the original debit amount. Map a credit's exact `return_ref` or its `reverses_movement_id` when it points to the original debit. For a debit that claws back a return, use `reverses_movement_id` to identify the posted credit. Supply `--bank-coverage` with the scope, `statement_file` matching the original statement locator, `coverage_from` and `coverage_through`. Certify this interval only when the supplied original statement contains all posted movements and relevant references in that account and currency. | Shows observed credits net of documented reversals and, with complete usable coverage from the debit through the review date, the outstanding balance. A balance still expected on its due date becomes overdue on a later review date. Pending authorizations and future postings stay outside the calculation. Check the applicable payment rail and failure type before using an RBI deadline. [RBI failed-payment circular](https://rbi.org.in/Scripts/NotificationUser.aspx?Id=11693) |
| **Which repeat charges got more expensive?** | Map a stable mandate or service ID to `recurring_key`. When the statement gives only a reliable payee, map it to `payee`. Supply three baseline monthly charges and the subsequent month, with one comparable posted debit in each month. FinDet expects a regular cadence of 24–38 days between postings and a steady baseline amount. | Shows the old amount, new amount, change and four source rows. A payee-only grouping is a lead. Check plan, usage, tax or contract terms before treating the change as an overcharge. [Plaid recurring transaction data](https://plaid.com/docs/api/products/transactions/#transactionsrecurringget) |
| **Did we just move money between our own accounts?** | Repeat `--bank-statements` for the receiving account. Match an exact `transfer_ref` from the bank on both entries. Include `counterparty_account_id` when supplied and `--owned-accounts` with `entity_id` and `bank_account_id`. Adjust `--transfer-days` if the bank documents a different posting window. | Confirms one opposite, equal-amount pair in the same currency across two accounts of the same company. Counts each transfer once in the consolidated transfer figure. Retain both original statement entries. Ask for the opposite statement or ownership evidence when a reference stays open. [Actual Budget transfer workflow](https://actualbudget.org/docs/transactions/transfers/) |

Keep only one current bank-pattern result for the case scope. Rerun with the active statements and supporting records when new evidence arrives. The FinDet Report shows the latest inspected date, counts, priority actions and source rows under Audit Coverage. The saved check holds the full return reviews, recurring leads and matched transfer pairs. If a claim was already investigated as a supplier credit, use the existing case reference and explain any difference in scope before quoting a recovery total.

For a return spanning multiple months, provide one coverage row per original statement. Adjoining or overlapping periods can establish coverage. A date gap or a posted entry from an uncovered statement leaves the outstanding amount unverified.

For a deeper bank review, tie unusual movements back to the payment register, original invoice, approved mandate, processor settlement or loan schedule. Use the specific posted row to pick the next source. Reconcile deposits and withdrawals against the books independently when those records arrive, including timing items and fees. This lets the user see both what the statement supports and what still needs a business explanation. [Bank reconciliation guide](https://www.ojp.gov/sites/ojp/files/media/document/FMSC_Bank_Reconciliation_Guide_Sheet_Final_508.pdf) · [Ocrolus account and cash flow metrics](https://docs.ocrolus.com/docs/export-cash-flow-analytics)

- Match bank debits to the cash book and the supporting payment vouchers. Trace receipts in the books to the corresponding bank or treasury entries. The CAG manual calls out both directions. In Karnataka, CAG checked reported remittances against the treasury schedule and asked the bank to confirm missing credits. In FinDet, use `match` for scoped supplier payments and the money map or the relevant receivables check for collections. [CAG reconciliation manual §5.11.4.2](https://www.cag.gov.in/uploads/media/PRI-Manual-20201127173825.pdf) · [CAG Karnataka audit, chapter II](https://cag.gov.in/uploads/download_audit_report/2024/EN-Chapter-2-066a241b7d79a24.15125666.pdf)
- When a transfer's destination or purpose remains unclear, use the exact reference to find the other account record, transfer confirmation, cancelled cheque or deposit slip. Use authorized records to distinguish customer receipts from loans, reversals, capital and transfers before treating deposits as revenue. [ACFE bank-account investigations](https://cms.acfe.com/fraud-magazine/all-issues/issue/article?s=2017-janfeb-investigate-this)

### Consolidate accounts before reporting spending or forecasting cash

```text
python scripts/verify_checks.py bank-register --bank-statements <bank-a> --bank-statements <bank-b> --bank-statements <card> --owned-accounts <accounts> --statement-controls <controls> --positive-means inflow --as-of-date YYYY-MM-DD --case-dir <case> --out working/cash-register.json
python scripts/verify_checks.py cfo-cashflow --cash-register <case>/working/cash-register.json --case-dir <case> --out working/forecast.json
```

- Use one person or legal entity per register. Map posted `movement_id`, `entity_id`, `bank_account_id`, `currency`, `date`, and signed `amount`. Use one sign convention across the supplied statements, including negative card charges and positive card credits. The owned accounts file contains those entity and account IDs and `account_type` of `bank` or `card`.
- Use `transfer_ref` for a shared reference on candidate own-account transfers or card repayments. Use the bank's transaction reference as `movement_id` when it identifies a single posting. Preserve both matched legs and source rows. Consolidated spending uses card purchases. Bank cash flow uses the bank debit for the card repayment. Both views exclude confirmed bank-to-bank transfers within the same owner and currency. Leave ambiguous and FX transfers unresolved.
- Supply one statement-control row per original file with the same entity, account and currency, `statement_file` matching the mapped locator, `period_from`, `period_through`, `opening_balance` and `closing_balance`. Add `posting_count`, balance locators, and `running_balance_field` with `statement_order` when available. Record an independently confirmed count of zero for an empty month. Stable posted IDs remove overlapping copies. Missing periods, conflicting rows and balance differences stay visible.
- The forecast can use the consolidated bank closing cash when the register has reconciled boundaries at its cutoff and the forecast currency is clear. Partial histories stay provisional. Use the latest saved register when rerunning the forecast or bill review. Build a new register for an earlier forecast cutoff.

### Open password-protected statements

Find the issuer's password instructions in the authorized statement email. Ask once for the PDF document password per confirmed group of statements that share it, using the host's private secret input when available. Otherwise use `--prompt-pdf-password` in the user's local terminal for `map_table.py inspect`, `map_table.py map`, `extract_optional.py pdf-extract` or `extract_optional.py ocr-pdf`. Supply repeated `--input` paths to `map_table.py map` for statements with the same password and layout. One hidden entry covers that batch, including an OCR fallback if selected. A later command that needs the original PDF asks again unless the host has provided the password through `FINDET_PDF_PASSWORD` for an isolated process scoped to that group.

Keep the encrypted original read-only and use the mapped rows with original source locators for downstream checks. Keep the password and identity details out of chat, command arguments, shell history, case files, logs and mapping presets. Ask only for the completed document password. If hidden entry is unavailable, ask for an authorized CSV or PDF export. Record only the blocked source and what access it needs, then run checks that can use the other evidence.

### Review bills, claims and renewals

```text
python scripts/verify_checks.py bank-review --cash-register <case>/working/cash-register.json --bill-lines <bill-lines> --rates <dated-terms> --renewals <usage-and-renewal-records> --case-dir <case> --out working/bank-review.json
python scripts/verify_checks.py bank-review --invoice-summaries <printed-summaries> --as-of-date YYYY-MM-DD --case-dir <case> --out working/bank-review.json
```

| Decision | Evidence to map |
| --- | --- |
| **Check the bill before payment evidence arrives** | Supply `entity_id`, `service_account_id`, `currency`, `bill_id`, `bill_date`, `due_date`, `previous_balance`, positive `payments` and `credits`, signed `current_charges`, and `amount_due`. Include any separately shown signed `adjustments`, the printed `amount_after_due` and both `net_charges` and `tax_amount` for a charge check. Map `period_from` and `period_through` for adjacent bills. Preserve printed zeros and record when a field is not shown. A negative reconciled due is provider credit. Track how it carries forward or is returned. A later amount printed on an invoice is conditional. Confirm whether it was actually charged from subsequent evidence. |
| **Check a paid bill or bank fee** | Map the bill's account, entity, currency, exact posted `movement_id`, `bill_id`, `line_id`, `bill_date`, `payee`, `charge_code`, shared tax and unit `basis`, positive whole-unit `quantity` and signed `billed_amount`. The separate terms file uses the same entity, currency, payee, charge code and basis with `effective_from`, `effective_through`, `unit_rate` and `terms_ref`. A bank fee can be checked directly from a posted debit with `payee`, `fee_code` and `fee_basis`. FinDet requires the bill total to tie to one posted payment. Escalate split or partial payments for an allocation. |
| **Check a duplicate or posted refund** | A verified original bill reference on additional posted rows maps to `bill_ref`. Identical export copies are already removed. Confirm multiple posted payments against the provider's ledger. A credit that expressly settles the bill's overcharge can map to `movement_kind=bill_overcharge_refund`, `return_ref` equal to its bill ID, and `reverses_movement_id` equal to the debit's ID. Inspect other refund purposes separately. Use the prepared claim draft only after checking the source bill, terms, posted debit and credits. For known expected returns use `bank-patterns`. |
| **Cut an upcoming renewal** | Give recurring debits a stable `recurring_key`. A payee-only group is a lead. Map `entity_id`, `currency`, `recurring_key`, `decision` (cancel, downgrade or switch), `renewal_date`, `usage_ref`, `terms_ref`, `monthly_replacement` and `one_off_cost`. Use comparable amounts on the same tax and service basis. The check estimates first-year savings from three steady monthly charges. It reports the reduction on a later paid comparable bill only when `change_effective_date`, `after_movement_id`, `after_bank_account_id` and `after_bill_ref` tie to a compared bill. A missing debit alone cannot close a cancellation as savings achieved. |

This workflow works for personal and company exports. A phone bill needs its itemized plan and add-ons. A company cost project needs its actual usage or seat counts, effective terms and the next paid bill. Keep each proposed claim, observed credit and future saving linked to its own source rows. Use the general ledger and P&L for recognized expenses and margins.

#### Explain card charges and initiate waivers

1. Match the prior bill, its full and minimum amounts due, and its due date to payment receipts and the dates the issuer credited them. Look for refunds, reversals and earlier payments in the ledger and authorized email. Explain why a balance was carried and how much remained before new charges. Paying the minimum by the due date can address lateness while the unpaid balance still accrues interest under the issuer's terms. Verify the terms that applied during the billing cycle. Show the finance charge, late fee and the GST on each. Request the issuer's daily balance, day count, rate, allocation and eligible interest base when the exact interest cannot be reproduced.
2. Use the `bank-review --invoice-summaries` input with `statement_kind=credit_card` on the cycle that shows the charge. Map `previous_balance` from the prior bill, `payments` from actual repayments, `credits` from other posted credits, and `current_charges` as gross debit charges before credits. Supply `prior_due_date`, `prior_minimum_due`, and `card_interest`, `card_interest_tax`, `card_late_fee`, `card_late_fee_tax` from the source records. Use zero only where the review confirms the absence of that charge. Supply `first_payment_received_date` only when the earliest cycle payment is established by the dated issuer records. Place the supporting statement and receipt locators beside those facts. Dates and amounts describe the documents, and the bank's rate and method determine the exact interest and whether a fee was correctly assessed.
3. Name the actual merchant and service for a recurring charge, with the statement descriptor and a matching bill, receipt or mandate when available. A matching issuer mandate and one posted charge plus a later success notice support a renewal lead. Label the later charge as an issuer confirmation until it posts. Give the observed cost per comparable renewal. Ask about use only if it changes the decision. Keep multiple alerts for the same mandate event together.
4. Proactively offer the right action. For a supported charge, offer a goodwill waiver. For a demonstrated billing error, offer a correction. Give the amount, short reason and issuer channel. If the user asks FinDet to proceed, prepare and submit the request through the verified issuer channel available to the host. Use the minimum evidence needed and keep passwords, PINs, OTPs and full card numbers out of the message and case. If the portal needs the user's sign-in, request that step and continue with the approved channel once access is available. Track the request in the case taskboard with the submission receipt or service reference. Update the user with the issuer's reply on the next authorized review, then verify the posted credit before marking money recovered.

#### Agent objective for statement reviews

Find money the user can recover, charges they can avoid and payments they need to make on time. Start with one owner and review period. Read only the authorized records needed to support the decision. Use provider bills for assessed charges, email confirmations for terms and stated outcomes, and posted statements to verify cash movement. Link them with account, amount, date and reference before calculating a claim.

| Input | Decisions to cover |
| --- | --- |
| Bank statements and payment notices | Uncredited refunds and reversals, duplicate debits, account fees and waivers, transfers and upcoming cash shortfalls. |
| Cards and issuer terms | Late fees, GST, annual fee waivers, cash-advance fees, installment conversions and disputed charges. Get the preceding balance, payment posting dates and applicable rate before testing interest. |
| Loans and lender disclosures | Compare promised to posted charges and confirm principal, interest and fees. Get the Key Facts Statement, rate-reset notices and amortization schedule before testing APR, foreclosure costs or savings from refinancing. |
| Telecom and utilities | Verify carry-forward, credits, rental proration, measured-use charges and tax. Compare plans using documented usage, service equivalence and exit costs. Obtain meter readings and the applicable slab schedule before making an electricity or water claim. |
| Other financial products | Check agreed deposit rates against maturity or interest credits and insurance charges against policy and consent. Obtain product-specific terms and detailed statements before calculating a remedy. |
| Authorized email | Look for statement attachments, itemized bills, proofs of payment, credits, plan or rate changes and complaint responses. Match an acknowledged or promised credit to the bank entry before closing it. |

For each actionable item give the exact amount, owner, deadline, proof and next record that could change the result. Label claim candidates, provider credits, posted recoveries, conditionally avoidable costs, and achieved savings in their own fields. Escalate an unexplained balance or missing proof by showing the smallest useful follow-up. Review the collected evidence and calculations before the user submits a dispute or changes a plan.

### Close the bank account against the cash book

Use `bank-close` when bank postings and accounting vouchers are available for the same account and dates. Run `bank-activity` and `bank-patterns` whenever their own inputs are ready. A missing cash book or unresolved join only limits the close.

```text
python scripts/verify_checks.py bank-close --bank-statement <mapped-bank> --cash-book <mapped-books> --close-balances <balances> --vouchers <posted-vouchers> --timing-items <approved-schedule> --previous-close <prior-receipt> --case-dir <case> --out working/<period>-bank-close.json
```

| Input | What to prepare and verify |
| --- | --- |
| Posted bank and cash-book records | Register the original bank export as `independent_financial` and the cash book as `internal_accounting`, each with its actual source owner. Map `entity_id`, `bank_account_id`, `currency`, `entry_id` (or `movement_id`), `bank_ref`, `date` and signed `amount`, with receipts positive. Preserve original file and row locators. Use the exact posted UTR, cheque or remittance reference. Leave splits and reused references open until an approved allocation is available. |
| One row of balance controls | Include the same scope, ISO `period_from` and `period_through`, `bank_source_file` and `book_source_file` as mapped, and `bank_opening`, `bank_closing`, `book_opening` and `book_closing` from the original records. Include `bank_balance_row` and `book_balance_row` for the page, sheet or cell and independently sourced `bank_posting_count` and `book_posting_count` where available. Supply the verified count for a zero-posting period. |
| Posted vouchers for a voucher-backed close | Register the original voucher export as `internal_accounting`, separately from the cash book. Map the same scope, `voucher_id`, `book_entry_id` matching the cash-book `entry_id`, `date` as the voucher's posting date, and the signed bank-leg `amount`. Use one voucher record per posting in the bank ledger. Missing, conflicting or reused voucher references keep the close open. A close without this option covers bank-to-book agreement only. |
| Optional approved timing schedule | Register it as `internal_accounting`. Supply the scope, exact original cash-book `entry_id`, `bank_ref`, `date`, `amount`, `timing_kind` (`deposit_in_transit` or `outstanding_cheque`), `support_ref` pointing to remittance or cheque evidence, and ISO `review_date`. Carry outstanding items into the next month with their original posting identity. |
| Optional prior close | Pass the latest saved preceding-period JSON for the same account. FinDet verifies its case receipt and checks that both opening balances and all carried items agree. A voucher-backed close with carried items needs a voucher-backed prior close. Keep each period's receipt at a separate path. |

Read the result and open issues from Audit Coverage in the FinDet Report and the linked receipt. Follow the exact bank row and amount. When Accounting confirms a missing voucher or Treasury confirms clearance, rerun using the updated records. Explain which differences cleared, which are documented timing, and which still need a specific record. [ERPNext bank reconciliation](https://docs.frappe.io/erpnext/bank-reconciliation) · [CAG audit manual](https://www.cag.gov.in/uploads/cms_pages_files/OAD-Manual-05fd07b2e69b242-03032691.pdf)

## Strategy (`ADR-002` — bound before deep scanning)
Do **not** dump or blindly scan every file in a shared drive. Spend one short pass bounding where leakage is plausible:
1. **Confirm period & scope:** Establish the review window, reporting currency, and which high-level summaries exist (bank statement summary, P&L / expense summary by vendor or account, AR/revenue summary). Inspect messy exports with `python "<SKILL_DIR>/scripts/map_table.py" inspect`.
2. **Identify material concentrations:** Check top cost categories, newly added high-spend vendors, unusual credit-note/refund ratios, and unmatched cash movements.
3. **Select a focused playbook:** Pivot as soon as evidence points to procurement/AP (`<SKILL_DIR>/playbooks/vendor-payments.md`) or billing/AR (`<SKILL_DIR>/playbooks/revenue-receivables.md`).

## Incomplete-evidence discipline
- Never issue an "all clear" when major sources (bank statements, vendor masters, delivery logs, or specific months) are absent.
- Use `python "<SKILL_DIR>/scripts/verify_checks.py" completeness --invoices "<working/invoices.csv>" --expected-start YYYY-MM-DD --expected-end YYYY-MM-DD --default-currency <CUR>` to surface missing calendar periods and missing operational proof explicitly.
- Run `"<SKILL_DIR>/scripts/triage.py"` (passing `--profile-dir "<dir>"` when configured) so approved company exceptions filter cleanly and `coverage_limitations` persist as `insufficient_evidence` findings paired with the exact minimum document needed next.

## Stopping rule
Stop at the first meaningful checkpoint once either:
- 1–5 concrete, evidence-backed leads emerge to deepen with the user, **or**
- Initial triage identifies which single domain playbook and additional records are required to proceed.
