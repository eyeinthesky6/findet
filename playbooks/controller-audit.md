# Financial Controller Audit Playbook (Trial Balance, P&L & Balance Sheet)

## Trigger
Use when a founder, controller, or CA asks for a month-end / pre-audit review of:
- Trial Balance (`Debits = Credits`) and Balance Sheet (`Assets = Liabilities + Equity`) tie-outs
- Retained Earnings roll-forward continuity (`Prior Equity + Net Profit - Drawings/Dividends = Closing Equity`)
- Persistent suspense, clearing, round-off, or uncleared intercompany balances
- Abnormal contra-natural balances (negative cash, negative inventory, credit fixed assets, debit revenue)
- Shifts in fixed-asset balances relative to operating expenses, and MoM/YoY account balance outliers

## Workflow
1. **Classify messy Chart of Accounts / narrations & calibrate materiality first (Agent -> `profile_manager.py`):** Inspect the company's Trial Balance or Journal account names and classify custom/abbreviated ledgers (`"Diff in Op Bal"` -> `suspense`, `"Kotak OD 4412"` -> `contra_asset`, `"Prov for Exp"` -> `accrual`, `"Rev Entry"` -> `reversal`) via `profile_manager.py save-coa-map --profile-dir "<dir>" --coa-map-json ...` (or pass `--coa-map` / `account_role` / `journal_role` columns). Calibrate materiality (`flux_min_amount`, `mom_min_amount`, `min_variance_amount`) to company revenue scale and bank/RBI terms (`dp_margin_pct`, `rbi_bank_rate_pct`) via `profile_manager.py set-thresholds` instead of relying on generic defaults.
2. **Map Trial Balance / Financial Statement exports.** Use `map_table.py inspect` and `map_table.py map`, or pass an already mapped file. Supply closing debits and credits or signed closing balances for one period. Keep account codes and entity and book identifiers consistent across the current and prior exports.
3. **Run deterministic controller checks:**
   ```powershell
   python "<SKILL_DIR>/scripts/verify_checks.py" controller `
     --trial-balance "<working/trial_balance.csv>" `
     [--prior-trial-balance "<working/prior_tb.csv>"] `
     [--profile-dir "<dir>"] [--coa-map "<coa_map.json>"] `
     [--bank-closing-cash "1250000"] `
     --flux-pct 25 --flux-min-amount 50000 --capex-jump-pct 30 `
     --default-currency INR `
     --out "<working/controller.json>" `
     --case-dir "<case-dir>"
   ```
3. **Challenge innocent alternatives before reporting:**
   - Contra-assets (`Accumulated Depreciation`, `Bank Overdraft`), input tax credits (`Input GST`), and `Sales Return` accounts are automatically filtered into `lookalikes_filtered`.
   - The equity roll-forward accepts prior books from the same year, or from a year since closed into retained earnings. Fresh capital still shows as a difference to explain.
   - Confirm whether flux outliers reflect seasonal volume, annual renewals, or unclosed current-year profit.
   - Use the closing trial balance to verify any account movement flagged by `forensics --journals`. The journal figure measures the movement in the supplied rows. It carries no confirmed financial impact in the case report.
   - Trace a rise in the fixed-asset balance to additions, disposals, or transfers before treating it as spending. The cost mix screen compares account balances with operating expenses for the supplied periods.
4. **Consolidate, correlate & validate:** Pass `--input "<working/controller.json>"` (and any `check-delta`, `ar-close`, `treasury-audit`, `invoice-forensics` outputs) into `triage.py`, manually correlate **ID-less temporal events** across outputs (e.g., a `check-delta` bank-account change on Day $T$ with an ID-less `controller` suspense entry or `ar-close` unreversed accrual on Day $T+2$), generate deliverables (`case_manager.py report --xlsx`), and run `review_report.py` before presenting numbers.

## Prepare the auditor's list

Auditors and lenders ask for much the same records every time. Keep one list with the period, who has each record, and whether it is ready, missing or disputed:

- Trial balance, ledgers and the year's adjusting entries with their reasons.
- Bank statements and confirmations, with each account agreed to the books.
- Customer and supplier lists by age, and proof of what was received or paid after the year end.
- Stock count sheets, how stock was valued, and slow or damaged items.
- Fixed asset list with bills for additions, sales and depreciation.
- Loan agreements, statements and conditions, and any guarantees.
- Payroll summary, tax and staff fund returns, with proof of payment.
- Contracts, leases, board minutes, deals with owners and relatives, and open disputes.

Test each item before handing it over. A blank cell is not a zero, and an export that stops part way through the month looks complete.

## Review published statements before testing the close

1. Use `controller --balance-sheet … --pnl …` for one entity, period and reporting perimeter at a time. Preserve the PDF page and row. Exclude duplicate subtotals, keep the sign of credits and losses, and convert lakhs or crores to actual currency units before passing the data to FinDet.
   To verify a printed net profit or loss, map it as `account_role=reported_net_profit` with its signed `amount`. Include the complete income and expense lines for the same entity, book and period. Map any displayed intermediate totals as `account_role=subtotal`.
2. Compare re-presented and original prior-year figures before measuring a year-over-year change. Recompute cash and equity movements from their statements. Include disclosed disposals, distributions, currency effects and other comprehensive income. Use the original unrounded balances to follow up on a displayed rounding difference.
3. Obtain trial balances and journals for accounts, entries and consolidation checks. Tie reported cash to the original bank statements and reconciliation schedules for the same entity, period and scope. Track each missing source against the specific close control it would support.

## Trace an approved pay run to the bank

1. Start with the signed version of the pay run. Confirm legal entity, period, currency, employee and approved net pay. Keep dated HR eligibility, attendance approvals and changes to destination accounts with the run. Review arrears, final settlements and off-cycle adjustments with their own approvals.
2. Get the payout release and item-level bank or processor outcomes. Preserve the payroll batch, employee ID, destination token, item reference, amount, currency, posting date, status and any return or reissue link. Use the returned item-level references to resolve a shared batch identifier. The employer statement establishes funding for the batch.
3. Use `bank-activity` to check posted totals and classify identical copies where stable bank IDs support that conclusion. Use `payroll --payroll-register … --bank-payments …` for one entity, currency and approved run after preparing the posted employee-level rows. Keep rejected or pending instructions and returns visible, and verify the resulting posted net amount before comparing totals. A conflicting explicit account leaves the affected employee unresolved. An amount match alone leaves beneficiary ownership open.
4. Tie funded, posted, returned and still-pending money back to the batch without counting reissues twice. Use the money map to trace the approved run and individual item references to bank evidence. Record any unresolved employee or batch with the exact source and owner needed for follow-up.
