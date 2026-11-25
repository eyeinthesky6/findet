# Financial Controller Audit Playbook (Trial Balance, P&L & Balance Sheet)

## Trigger
Use when a founder, controller, or CA asks for a month-end / pre-audit review of:
- Trial Balance (`Debits = Credits`) and Balance Sheet (`Assets = Liabilities + Equity`) tie-outs
- Retained Earnings roll-forward continuity (`Prior Equity + Net Profit - Drawings/Dividends = Closing Equity`)
- Persistent suspense, clearing, round-off, or uncleared intercompany balances
- Abnormal contra-natural balances (negative cash, negative inventory, credit fixed assets, debit revenue)
- Shifts in fixed-asset balances relative to operating expenses, and MoM/YoY account balance outliers

## Workflow
1. **Map Trial Balance / Financial Statement exports.** Use `map_table.py inspect` and `map_table.py map`, or pass an already mapped file. Supply closing debits and credits or signed closing balances for one period. Keep account codes and entity and book identifiers consistent across the current and prior exports.
2. **Run deterministic controller checks:**
   ```powershell
   python "<SKILL_DIR>/scripts/verify_checks.py" controller `
     --trial-balance "<working/trial_balance.csv>" `
     [--prior-trial-balance "<working/prior_tb.csv>"] `
     [--bank-closing-cash "1250000"] `
     --flux-pct 25 --flux-min-amount 50000 --capex-jump-pct 30 `
     --default-currency INR `
     --out "<working/controller.json>" `
     --case-dir "<case-dir>"
   ```
3. **Challenge innocent alternatives before reporting:**
   - Contra-assets (`Accumulated Depreciation`, `Bank Overdraft`), input tax credits (`Input GST`), and `Sales Return` accounts are automatically filtered into `lookalikes_filtered`.
   - Confirm whether flux outliers reflect seasonal volume, annual renewals, or unclosed current-year profit.
   - Use the closing trial balance to verify any account movement flagged by `forensics --journals`. The journal figure measures the movement in the supplied rows. It carries no confirmed financial impact in the case report.
   - Trace a rise in the fixed-asset balance to additions, disposals, or transfers before treating it as spending. The cost mix screen compares account balances with operating expenses for the supplied periods.
4. **Consolidate & validate:** Pass `--input "<working/controller.json>"` into `triage.py`, generate deliverables (`case_manager.py report --xlsx`), and run `review_report.py` before presenting numbers.
