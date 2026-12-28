# What FinDet can verify from each source

Start with the account and dates the user can authorize. Add the smallest record that could explain an observed movement or prove that money was due. Keep the result, open questions and original source rows in one FinDet case and report. See the [capability review order](https://github.com/eyeinthesky6/findet/blob/13a65af1636a489d9a6fcd93a47712ef233a5568/docs/ROADMAP.md#capability-review-order).

## Bank Statement Review

**Reviewed for now.** The real-company close remains pending FinDet usage validation.

| What we have | What FinDet can establish | What to get for the next decision |
| --- | --- | --- |
| One posted statement for a known account and currency | Money in, money out, net movement, repeated export rows where a stable ID proves they are copies, and conflicting records. Printed totals, opening and closing balances, and running balances each give a separate arithmetic check. | Get a fresh bank-origin copy for any doubtful row or version. Read the posted reference and recipient before assigning a payment to an invoice, salary or expense. |
| Four comparable months and a stable mandate or payee | A posted monthly debit increased relative to a steady three-month baseline. | Get the latest bill and prior contract to explain usage, tax or a change in terms. |
| A confirmed failed payment or refund notice and the relevant statements | Whether the expected cash came back, how much posted net of reversals, and any verified overdue amount within complete statement coverage. | Get the original payment and return references, any missing statement period or a bank confirmation. |
| Both posted sides of a transfer and the company’s account register | An exact same-currency transfer between two accounts the same company owns. The transfer figure counts each pair once. | Confirm the recipient account and opposite posting for ambiguous references. Look for bank conversion or fee records if currencies or amounts differ. |
| A company-supplied statement and a separately obtained bank copy for the same period | An agent can compare the posted references, amounts and balances when both originals are registered. | Build a repeatable two-copy comparison with missing and changed row evidence. Preserve both originals and request the bank's confirmation for material differences. |
| Statement plus the cash book or bank ledger | Which scoped cash postings match and where the source records differ. Exact references, amounts, legal entity, currency and dates support stronger conclusions. | Get brought-forward reconciliation items, outstanding cheques, remittance detail or the voucher explaining an unmatched item. |

`bank-activity` and `bank-patterns` work independently from the cash book. `bank-close` checks the two opening balances, each side's postings and closing balance, documented timing and any remaining difference. A prior-period receipt verifies the carry-forward. The controlled consecutive-period case passes and the full-company pilot remains open. The two-copy comparison for disputed documents is an agent-led check. [Bank-to-cash-book workflow](../playbooks/general-leakage-triage.md#close-the-bank-account-against-the-cash-book) · [CAG comparison of submitted and bank-origin statements, chapter IV](https://cag.gov.in/uploads/download_audit_report/2024/Kerala_Au_I_Report-No4-of-2024_LSGIs_English-0668fa28a07f4a6.86175693.pdf)

### Scope of evidence

Check balances and gross movements separately. Look for missing accounts, timing differences and transfers between owned accounts. A matching net movement can conceal offsetting differences. Ask for the corresponding journal and bank reconciliation before closing the question.

## Supplier payment review

FinDet runs the bounded checks and tracks changes to a case. The agent verifies document meaning and release authority, checks allocation and withholding evidence, resolves legitimate advances or recurring charges, and prevents overlapping checks from counting the same balance twice. The [supplier playbook](../playbooks/vendor-payments.md#review-the-payment-run-and-the-posted-bank-activity) covers the handoff from the draft payment run to posted activity.

## Customer receipts and receivables review

FinDet can compare invoice allocations, age the residual balance, screen receipt allocation and credit controls, and compare a processor batch with a bank credit. The agent verifies source authority, prepares shared identifiers and explains documented deductions, credits, timing and reversals. Keep the actual cash deposit, outstanding customer balance and any recoverable discrepancy as separate amounts. [Receivables playbook](../playbooks/revenue-receivables.md#trace-invoice-to-bank)

## Payroll and employee payout review

The payroll check compares employee totals on a prepared, scoped register and bank export. A matching employee ID with an explicit destination outside that employee's supplied approved accounts now leaves the comparison unresolved. The public declaration run preserved the missing-bank warning, and the money map showed which approval and bank links need evidence. [Payroll workflow](../playbooks/controller-audit.md#trace-an-approved-pay-run-to-the-bank)

## Financial Controller review

Compare each reported result with its signed components, prior closing balances, period movements and any cumulative columns. Preserve conflicting figures. A calculation can identify a discrepancy without proving which source needs correction.

See the [public examples and validation history](https://github.com/eyeinthesky6/findet/blob/13a65af1636a489d9a6fcd93a47712ef233a5568/docs/EVIDENCE-REPLAYS.md) for the limits of prior testing.

## Where independent records extend the bank review

| Add this source | How it joins to the bank | Existing capability | Gap to verify or build |
| --- | --- | --- | --- |
| Tally, ERP or general ledger and bank reconciliation | Company, bank account, currency, UTR or cheque reference, posting and clearance dates, voucher and allocation IDs | Mapping presets, `bank-close`, supplier-payment `match`, treasury item checks, durable cases | Run the full close on authorized company exports, capture stable mappings and use an approved allocation for split postings. |
| Supplier invoices, bills, credit notes and reimbursements | Supplier ID, invoice number, settlement allocation, original source receipt, company and currency | Invoice duplicates, AP matching, credit follow-up, expense claims, card and petty cash checks | Exercise split settlements, reversals, withholding and one bank payment applied to several bills. Test ordinary lookalikes and masked payout data. |
| Purchase orders, receiving records, job cards, leases, tariffs and contracts | PO line, service or asset ID, agreed terms and due date, independent acceptance, then invoice and bank reference | Procurement and operational review, rate and quantity checks, asset continuity, bank fees | Validate operational evidence before committing spend. Test real contract and receiving formats and run the same check before and after payment. |
| Payroll register, staff roster, attendance, payout or processor detail | Employee ID, employment and attendance period, pay run and payout line, then settled bank debit or reconciled funding batch | Payroll reconciliation, eligibility and hours checks, approved pay changes, full and final settlement | Prove that a funding debit reaches individual employees through processor or bank payout detail. Keep payroll identity and amounts scoped to authorized reviewers. |
| Sales invoices, CRM, orders, deliveries and processor settlements | Order, invoice, shipment, payment and settlement IDs. Carry fees, refunds and chargebacks through to the actual bank credit. | Sales and register checks, receivables, marketplace reconciliation and credit memo review | Test one merchant’s full order-to-bank chain. Confirm finance-approved adjustments and the difference between revenue, net cash and timing. |
| Relevant emails, attachments, internal policies, approvals and prior audits | Thread and message IDs, attachment or document version, exact approval or invoice reference, author, date and applicable policy version | Host connector discovery, registered snapshots, document-supported checks and persistent evidence gaps | Validate return completeness and source access per connector. An email can prove what was communicated. Where payment or delivery matters, get independent bank or operating proof. |
| Account ownership, vendor master, historical bank changes and company records | Legal entity, source-system supplier or employee ID, effective-dated payee and account reference | Beneficiary reassessment, supplier and payroll lookalikes, exact own-account transfers, connected investigations | Test entity collisions and master changes across dates. Use fuzzy names to suggest records for review. Verify the beneficiary and ownership against an independent source. |
| GST filings, TDS records, statutory challans, debt schedules and commitments | Tax period, registration, return or challan ID, bank payment, voucher, contract and due dates | India-first tax checks, cash forecast and spend analysis | Validate current rules against official sources for the scoped period. Confirm expected cash with the controlling agreement and bank activity. |

### Follow one flow at a time

- **Supplier payment.** Connect vendor and approval → purchase order and receipt → bill and credit note → payment allocation → posted bank debit or refund. The bank supports movement, the contract supports the agreed amount, and the receipt supports performance.
- **Customer receipt.** Connect sale and delivery → invoice → payment or processor settlement → fees, refunds and chargebacks → bank credit. The processor explains the gross-to-net difference.
- **Payroll.** Connect a dated staff roster and attendance → approved pay run → employee payout detail → bank settlement. A bulk transfer to a payroll provider supports funding. Individual settlement depends on payout detail.

Use the existing [money map](../playbooks/money-map.md) for those links. Its account and event references carry source rows through each step. Run the checks supported by the evidence already available, then record the unresolved link and the next document needed.

## Use mature tools for the parts they already solve

| Product or tool | What it contributes | FinDet decision |
| --- | --- | --- |
| TallyPrime, Zoho and ERPNext | Statement import, ledger matching and accounting workflow. ERPNext’s bank reconciliation also explains cash-book timing items. | Treat the company's accounting system as the source of its books, vouchers and accounting decisions. Read approved exports or connector results and preserve the original references. [TallyPrime](https://help.tallysolutions.com/auto-bank-reconciliation/) · [Zoho ERP](https://www.zoho.com/en-in/erp/help/accounting/banking/reconciliation-rules.html) · [ERPNext](https://docs.frappe.io/erpnext/bank-reconciliation) |
| RazorpayX and FinBox or Perfios | Payment and payout records, bank feeds or statement extraction and enrichment, depending on the service. | Reuse an authorized source the business already has. Test actual extraction against original balances and references before treating enrichment as evidence. [RazorpayX](https://razorpay.com/x/terms/) · [FinBox](https://docs.finbox.in/bank-connect/fraud.html) · [Perfios](https://perfios.ai/in/products/bank-statement-analyser/) |
| TieOut and Anthropic Finance & Accounting | TieOut publishes which Indian layouts it has exercised, including a separate HDFC corporate layout. Anthropic's plugin documents reconciliation, close and audit support workflows. | Keep the bank-format test matrix and the investigation playbook distinct. Compare a parser to the originals. Use the agent to gather evidence, explain the outcome and track the next action. [TieOut bank layouts](https://www.tieout.in/banks/) · [Finance & Accounting plugin](https://github.com/anthropics/knowledge-work-plugins/blob/main/finance/README.md) |
| DuckDB | Embedded SQL and exact decimal aggregation. FinDet already has a hardened read-only command for profiling, querying and comparing local tables. | Use for independent totals and larger joins within the existing case. Adopt saved columnar working copies only when measured files strain the current path. [DuckDB](https://duckdb.org/docs/stable/sql/data_types/numeric.html) |
| hledger | Balance assertions check that the transactions in a ledger reach a specified balance. | Use the assertion pattern in `bank-close` on both the bank and accounting sides. DuckDB independently reproduces the amounts used in the pilot. [hledger balance assertions](https://hledger.org/checking-for-errors.html) |
| Splink | Probabilistic record linkage when stable IDs are missing. | Trial as a way to suggest candidate links only after there is a labelled holdout from the real problem. Keep deterministic IDs and independent source checks as the basis for monetary claims. [Splink](https://github.com/moj-analytical-services/splink) |
| PM4Py | Process mining with event logs. | Consider when a case has dependable event IDs and timestamps across purchase, receipt, invoice and payout. Verify license fit and measure whether it finds meaningful control issues. [PM4Py](https://processintelligence.solutions/pm4py) |
| OpenFoundry and OpenMetadata | Two repositories call themselves OpenFoundry. One describes a cloud platform with 42 services and production hardening in progress. The other describes an infrastructure skeleton with the ontology layer pending. OpenMetadata provides a catalog and lineage across shared data systems. | Borrow shared record definitions and lineage concepts now. Consider a catalog when an organization already uses one or has a measured multi-team discovery problem. The current bank case uses one evidence store, one money map and the existing report. [OpenFoundry platform](https://github.com/aisoftware/openfoundry) · [OpenFoundry skeleton](https://github.com/smilebank7/OpenFoundry) · [OpenMetadata](https://github.com/open-metadata/OpenMetadata) |

### What we can promise

> Give FinDet authorized financial and operating records for a company and period. It will check the controls those records support, show what agrees, explain discrepancies with their source rows, and tell you exactly what additional evidence would change the conclusion.

Reliability comes from the evidence contract. Keep connectors and parsers replaceable. Keep case identity, scoped access, source hashes, exact amounts and review status in FinDet. Require repeatable outputs, an independent calculation for material figures, failure and recovery tests, and report parity. For a shared service, prove tenant isolation, access revocation and evidence retention before promising hosted investigation. For a larger deployment, measure parser coverage, analytical capacity and concurrent case handling before expanding the operating model.
