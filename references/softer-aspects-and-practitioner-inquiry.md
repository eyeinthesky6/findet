# Softer Aspects, Qualitative Signals & Practitioner Inquiry Guide for AI Agents

**Disciplines Synthesized:** Indian Chartered Accountants (ICAI SA 240 / FAIS), Forensic Fraud Examiners (ACFE), Corporate Controllers, Commercial Bankers (CMA / Working Capital), and FP&A Leaders.

> **The Forensic Investigator's Axiom:** Financial ledgers and spreadsheet exports only show what was typed into an ERP. Real-world fraud and operational leakage pass arithmetic and syntax checks deliberately. An AI agent must not stop at calculating numerical variances; it must evaluate **commercial substance, human incentives, and independent operational reality**.

---

## 1. Non-Accounting & Operational Red Flags (The Softer Signals)

When analyzing financial transactions, the agent should actively look for and document the following qualitative markers:

| Qualitative Red Flag | What the Numbers Show | What is Actually Happening (The Human / Operational Reality) |
| :--- | :--- | :--- |
| **Sole-Person Control** | Vouchers are balanced and have an "approval" flag. | One person (founder, accounts manager, or plant head) controls vendor creation, invoice verification, and bank token release without secondary segregation of duties (SoD). |
| **Reluctance to Disclose Native Files** | User or client provides camera photos, scanned PDFs, or re-typed Excel sheets instead of native digital exports. | Track-covering or tampering with invoice metadata, cancellation marks, or original GST e-invoice QR codes. Native files preserve timestamps and unedited tax rates. |
| **Off-Hours / Holiday Urgency** | High-value payments processed on Friday evenings, post-midnight, or before long holiday weekends. | Exploiting reduced managerial oversight, fatigue, or banking cut-off deadlines under the pretext of "urgent shipment release" or "customs emergency". |
| **Vague Commercial Narrations** | High-value invoices describing services as *"Management Advisory"*, *"Software Consulting"*, *"Market Research"*, or *"Professional Services"*. | Fictitious service billing where no physical goods change hands. Real commercial services have Statements of Work (SOW), deliverables, timesheets, and milestone approvals. |
| **Residential / Ghost Addresses** | Vendor GSTIN or master data lists a residential flat, shared co-working virtual desk, or chawl for an industrial chemical or heavy equipment supplier. | Shell company or accommodation-entry provider lacking physical godowns, factories, or transport capacity. |
| **Sequential Invoice Numbers** | Vendor invoices over 6 months have consecutive numbers (e.g. `INV-001`, `INV-002`, `INV-003`). | The vendor exists solely to bill this company (captive or paper billing entity with no other commercial clients). |

---

## 2. The Four-Level Independent Corroboration Ladder

When an anomaly is detected, the agent must determine where the evidence sits on the corroboration ladder before presenting it or elevating suspicion:

1. **Level 1 (Lowest Weight — Easy to Fabricate):**
   - Accounting entries, ERP vouchers, self-printed PDF invoices, and vendor-provided debit notes.
   - *Rule:* Never treat Level 1 documents as definitive proof of commercial reality.
2. **Level 2 (Internal Operational Corroboration):**
   - Factory gate inward registers, Goods Received Notes (GRN), weighbridge slips, storekeeper bin cards, and engineering issue logs.
   - *Check:* Does the receipt date precede or match the invoice date? Was the GRN signed by an independent storekeeper?
3. **Level 3 (Government & Statutory Independent Trails):**
   - Government **E-Way Bill** portal verification (`>= ₹50,000`), **FASTag** highway toll timestamps along claimed transport routes, **GSTR-2B** supplier filing status, and **MCA Director Identification Numbers (DIN)** linking directors.
   - *Check:* Did the transport vehicle physically pass toll plazas on the claimed transit dates?
4. **Level 4 (Highest Weight — Direct External Confirmation):**
   - Bank-stamped UTR payment confirmations directly from the financial institution, out-of-band telephone callbacks to verified pre-existing supplier numbers, and physical site inspections.
   - *Check:* Did funds reach the supplier's genuine corporate account or an unrelated individual's savings account?

---

## 3. Practitioner Interview & Inquiry Ladder (Questions for Agents to Pose)

When presenting findings, the AI agent must arm the business owner, CA, or controller with **calm, non-confrontational, professional questions** to ask the accounts department or vendors:

### A. Procurement & P2P Inquiries
- **On Spend Spikes & Category Drift:**
  > *"We noticed spend with Vendor [X] increased from ₹[A] to ₹[B] this quarter under a new description '[Y]'. Could you share the approved Statement of Work, purchase order amendment, or project change order that authorized this scope expansion?"*
- **On Bank Account Changes (Ping-Pong):**
  > *"The registered payout account for Supplier [X] was changed on [Date 1] to Account [B] and reverted to Account [A] on [Date 2]. Did our accounts team perform an out-of-band telephone callback to the supplier's pre-registered finance controller before processing payments to Account [B]?"*
- **On Split Invoices (Approval Threshold Evasion):**
  > *"We observed 3 separate purchase orders of ₹[49,000] issued to Supplier [X] within 4 days, when single purchases above ₹[50,000] require CFO approval. Was this work contracted under a single master agreement?"*
- **On Stale Unadjusted Advances:**
  > *"There is an unadjusted advance of ₹[Amount] to Vendor [X] outstanding for [Y] days with zero matching GRN or invoice. What is the contractual delivery milestone, and do we hold an active bank guarantee or advance recovery clause?"*

### B. Income, AR & Banking Inquiries
- **On Cash Receipts $\ge ₹2,00,000$ (Sec 269ST):**
  > *"We observed a cash receipt of ₹[Amount] on [Date] from customer [X]. Under Income Tax Section 269ST, cash receipts of ₹2 Lakhs or more carry a 100% statutory penalty. Was this deposited directly by the customer into our bank account at their branch counter, or received physically in cash at our office?"*
- **On Banker Drawing Power (Ineligible Debtors > 90 Days):**
  > *"Our open AR contains ₹[Amount] in receivables outstanding past 90 days. Under banking CC/OD loan covenants, $>90$-day debtors are strictly ineligible for Drawing Power. Has this amount been deducted from the monthly stock & debtor statement submitted to our lending bank?"*
- **On Period-End Sales Washing (Credit Notes):**
  > *"Invoice [X] for ₹[Amount] billed on March 29 was credited 90% via Credit Note [Y] on April 8. Did the customer physically return the goods with a delivery challan and gate inward entry, or was the original invoice cancelled due to commercial renegotiation?"*

---

## 4. Multi-Currency & Cross-Border Operations: Agent Boundaries

When working with multi-currency datasets (USD, EUR, GBP, SGD, AED, INR):

1. **Strict Currency Isolation:** Always verify that the engine maintains separate totals and summaries per currency. Never sum USD and INR into a single aggregate number.
2. **Cross-Border Scope Boundary:** FinDet's statutory rules (GST, TDS, MSME 43B(h), 40A(3), 269ST, CARO) are **India-first and validated for India**.
   - If an Indian company pays an overseas vendor in USD (e.g. AWS, foreign consultants), screen for **Indian GST Reverse Charge Mechanism (RCM)** under IGST Act Section 5(3) and Section 195 withholding tax.
   - Do **not** attempt to calculate foreign domestic sales tax, value-added tax, or overseas withholding compliance; explicitly inform the user that foreign country statutory tax regimes are unvalidated and out-of-scope.
3. **Implied Exchange Rate Sanity:** When an invoice is in USD and payment is in INR, check whether the implied exchange rate falls within normal market bands (e.g., ₹82–₹86 per USD) to rule out concealed diversion or excessive banking charges.

---

## 5. Innocent Commercial Explanations (Never Jump to Accusations)

An investigative agent must always maintain an open, objective mindset. Apparent anomalies frequently have legitimate operational causes:

| Anomaly Pattern | Legitimate Commercial Explanation (Innocent Hypothesis) |
| :--- | :--- |
| **Spend Spike** | Annual enterprise software license renewal, pre-monsoon raw material bulk stock-up, or scheduled project milestone completion. |
| **Round-Sum Payouts** | Pre-agreed monthly retainer fees, contractual mobilization advances, or refundable security deposits under a formal lease agreement. |
| **Vendor Category Drift** | Corporate acquisition or business expansion where an approved vendor absorbs an ancillary logistics or IT services contractor. |
| **Weekend Disbursements** | Automated bank standing instructions, recurring server hosting debits, or Friday-night NEFT payment runs time-stamped over the weekend by the clearing house. |
| **Consecutive Invoices** | A specialized boutique supplier (e.g., bespoke patent attorney, specialized architect) that handles only 2–3 major clients a year. |
| **Unadjusted Advances** | Turnkey capital equipment procurement with a 6-to-12 month manufacturing and commissioning lead time. |
