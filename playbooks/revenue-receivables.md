# Revenue, billing completeness, and receivables

## Trigger
Suspected unbilled deliveries/services, unexplained revenue drops, unauthorized discounting, excessive credit notes/write-offs, or receipt-to-invoice mismatches.

## Hypotheses
- Delivered goods or rendered services never billed or under-billed (`dispatched_qty > billed_qty`), with timing cutoff or warranty replacements as innocent alternatives.
- Billed unit rate falls below approved contract/price list without authorization, with approved promotional tiers or volume rebates as alternatives.
- Fictitious or duplicate credit notes/write-offs reducing collectible AR, with bona fide returns or quality adjustments as alternatives.
- Customer receipts do not reconcile to invoices (unapplied cash, lapping, short-pays), with batch settlements or bank fee deductions as alternatives.
- Unusual period-end revenue spikes or missing invoice sequence numbers, with legitimate quarter-end fulfillment as an alternative.

## Evidence ladder
Prioritize independent operational proof over billing ledgers:
1. Operational proof: warehouse dispatch notes, shipping manifests, service completion tickets, metering/usage logs.
2. Commercial baseline: signed customer contracts, price lists, approved discount/rebate memos.
3. Billing & AR: sales invoices, credit notes, AR sub-ledger.
4. Cash movement: customer bank receipts / remittance advices.

If operational logs or price lists are missing, mark unbilled-delivery or rate hypotheses as `insufficient_evidence` rather than inferring completeness from invoice totals alone.

## Trace invoice to bank

1. Start with the issued invoice, its currency and agreed due date. For scoped monthly collections, use `collections-close` with issued invoices, recorded receipts, actual allocation rows and independently posted bank credits. Map `invoice_id` and `available_to_allocate` from the invoice balance before the scoped receipts. Map a unique `allocation_id`, `invoice_id`, `receipt_id` and `allocated_amount` on allocations. For each receipt map `receipt_id`, `gross_receipt`, `expected_bank_amount`, the confirmed bank account and the settlement reference. For a net settlement include the source reference for the deduction or hold. Select the actual customer credits on the bank side and keep each bank movement's original ID and locator. The check traces split and batched receipts, separates incomplete links from amount differences, and leaves unallocated receipts visible. Use `match` with the customer identifier mapped to `vendor_id` for a simpler invoice-to-credit comparison. Use `ar-close` for customer-identity and write-off controls.
2. Link recorded receipts to the provider's individual capture or the cash deposit batch. Compare gross collections with net settlement after fees and included tax, refunds, chargebacks, reserves and other documented adjustments. Add each deduction once. A checkout record opens this trace. It takes a posted bank credit to confirm the deposit.
3. Use `bank-activity` to validate the statement signs and remove confirmed export copies. Match the settlement to the posted credit by the bank reference or UTR, account, currency and period. Use `fpa-audit` to compare amounts where both exports carry a common batch or payout key, and `money_map.py` to retain the full trace. Request the settlement or bank record when two rows have the same amount with different references.
4. Age the remaining customer balance as of the close after applying supported receipts and credits. Pass that balance and the agreed due date to `spend-summary --open-invoices` with `ledger_side=AR`. Keep deposits in transit, unapplied cash and open disputes visible with the next evidence and its owner.

## Deterministic checks (`"<SKILL_DIR>/scripts/verify_checks.py"`)
Map messy exports via `"<SKILL_DIR>/scripts/map_table.py"` into `<case-dir>/working/` preserving `source_file` and `source_row`, and pass explicit `--default-currency` / `--date-format` if rows omit currency or use non-ISO dates:
1. `discrepancies`: Pass sales invoice lines as `--invoice-lines`, sales headers as `--invoices`, approved customer price lists as `--rate-cards`, and dispatch/shipment logs as `--goods-receipts`, **with both `--flag-underpricing` and `--flag-underbilled-delivery`** enabled so unbilled deliveries (`dispatched_qty > billed_qty`) and unauthorized rate discounts (`billed_rate < price_list`) are flagged.
2. `match`: Reconcile sales `invoices` against customer `payments` (receipts) to detect unmatched receipts, short-payments, and split settlements.
3. `duplicates`: Check sales credit notes and invoices for duplicate credits or double-counted revenue entries.
4. `completeness`: Check invoice/credit-note sequence gaps and missing calendar months across `--expected-start` to `--expected-end`.
5. `triage.py`: Consolidate and rank check outputs into `findings.json` via `"<SKILL_DIR>/scripts/triage.py"`.

## Checkpoint
Present at most five strongest distinct patterns with exact `file:row` references, reproducible Decimal revenue-leakage impact, benign explanations (cutoff, approved rebates, warranty replacements), and specific operational records needed next.
