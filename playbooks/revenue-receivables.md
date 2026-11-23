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

## Deterministic checks (`"<SKILL_DIR>/scripts/verify_checks.py"`)
Map messy exports via `"<SKILL_DIR>/scripts/map_table.py"` into `<case-dir>/working/` preserving `source_file` and `source_row`, and pass explicit `--default-currency` / `--date-format` if rows omit currency or use non-ISO dates:
1. `discrepancies`: Pass sales invoice lines as `--invoice-lines`, sales headers as `--invoices`, approved customer price lists as `--rate-cards`, and dispatch/shipment logs as `--goods-receipts`, **with both `--flag-underpricing` and `--flag-underbilled-delivery`** enabled so unbilled deliveries (`dispatched_qty > billed_qty`) and unauthorized rate discounts (`billed_rate < price_list`) are flagged.
2. `match`: Reconcile sales `invoices` against customer `payments` (receipts) to detect unmatched receipts, short-payments, and split settlements.
3. `duplicates`: Check sales credit notes and invoices for duplicate credits or double-counted revenue entries.
4. `completeness`: Check invoice/credit-note sequence gaps and missing calendar months across `--expected-start` to `--expected-end`.
5. `triage.py`: Consolidate and rank check outputs into `findings.json` via `"<SKILL_DIR>/scripts/triage.py"`.

## Checkpoint
Present at most five strongest distinct patterns with exact `file:row` references, reproducible Decimal revenue-leakage impact, benign explanations (cutoff, approved rebates, warranty replacements), and specific operational records needed next.
