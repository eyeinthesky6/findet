# Vendor payments and invoice legitimacy

## Trigger
Suspected inflated, repeated, fictitious or unauthorized vendor payments, or unexplained cost growth.

## Hypotheses
- Duplicate invoices/payments; invoice number variants; split settlements or partial payments as innocent alternatives.
- Billed rate/quantity exceeds contract, PO or independently observed delivery.
- Payment beneficiary differs from authorized vendor master, with approved changes as an alternative.
- Invoice/PO/ledger entries agree but goods or services were never independently delivered.
- Split purchases just below authorization thresholds, with operational batching as an alternative.
- Unexplained vendor concentration, shared beneficiary or repeated bank-detail changes.

## Evidence ladder
Start with authorized invoices, payment exports, vendor master and contracts/POs. Seek independent operational proof (goods receipt, trip logs, delivery confirmations, asset usage, customer records) where possible. Bank records prove movement, not legitimacy. If only partial records exist, explicitly separate detectable anomalies from unverifiable claims.

## Checks
Validate date windows, currency, taxes, refunds, credit notes and partial payments first. Compare normalized invoice identifiers and amount/date/vendor combinations. Verify totals with decimal-safe arithmetic. Identify unmatched invoices/payments and source coverage. Investigate unusual sequences, price/quantity variances and beneficiary changes. Treat duplicate-looking entries as leads, not conclusions.

## Checkpoint
Present at most five strongest distinct patterns with source-row references, reproducible calculations, benign explanations and exact next evidence requests. If no credible lead, state what was examined and what cannot be concluded.
