# What FinDet Can Do (Plain-English Founder & Team Guide)

This guide covers helpers included with the full skill. Start with the [finance skill](../SKILL.md). Use the [checked workflow](checked-work.md) for managed cases. Retain their verification requirements.

Use this guide whenever a user asks *"What can you do?"*, *"Check my finances"*, or shares one file without knowing where to start. Keep jargon out of the conversation—start from **whatever file they already have**, deliver one clear answer first, and ask for only one next file at a time.

For a US, UK or UAE business, start with the authorized records already available. One bank export can show posted activity, one bill register can surface repeated invoices, and one trial balance can let you check whether the books balance. Use the entity, account, currency and period from the evidence to scope each check. [Country evidence discovery](jurisdiction-packs.md#evidence-first-intake)

---

## 1. Start With Whatever You Have Right Now

For “What needs my attention today?”, check the current case, overdue work and decisions first. The [tasks and workflows guide](../playbooks/tasks-and-workflows.md) covers task lists, reminders, approved emails, calendar events and following a request through to the outcome.

| What You Have Today | What FinDet Checks Immediately | Best Next File to Unlock More |
| --- | --- | --- |
| **Just 1 Bank Statement** *(HDFC/ICICI/SBI CSV, XLS, XLSX, or digital PDF)* | Monthly cash burn, sudden jumps in recurring SaaS/vendor debits, failed or returned payments, own-account transfers, and large cash withdrawals/deposits. | Add your **vendor bills** or **cash book** to see which payments have no bill. |
| **Just Vendor Bills / Invoice PDFs** *(CSV, XLSX, PDFs, or receipt images)* | Duplicate bills (`INV-1001` vs `INV 1001`), GST calculation errors, out-of-sequence invoice numbers, cloned templates across vendors, and Photoshop/AI-edited PDFs. | Add your **bank statement** to see if a duplicate or tampered bill was actually paid. |
| **Bank Statement + Vendor Bills** | Bills paid twice, payments with no matching bill, TDS (`1%`/`2%`/`10%`) or payment-gateway fee (`2.36%`) shortfalls, and old unadjusted vendor advances. | Add **POs / Goods Receipts (GRNs)** to check overbilling or missing deliveries. |
| **Purchase Register + GSTR-2B** *(GST Portal JSON or XLSX)* | Missing GST credits, blocked credits (Sec 17(5)), suppliers who didn't file GSTR-3B (Rule 37A), 180-day unpaid bills (Rule 37), and invalid GSTIN/PANs—plus a vendor follow-up Excel sheet. | Add **bank payments** to catch 180-day unpaid ITC reversals automatically. |
| **Tally / Zoho Trial Balance, P&L & Balance Sheet** | Unbalanced books, stuck suspense/clearing accounts, negative cash or inventory, abnormal account balances, CapEx-vs-OpEx shifts, and month-over-month expense spikes. | Add **last month's Trial Balance** and **bank closing balance** for full flux & cash tie-out. |
| **Open Receivables & Payables + Bank** | 13-week cash crunch forecast & runway, overdue customer collections, MSME 45-day Sec 43B(h) & Sec 16 interest exposure, and CC/OD Drawing Power gaps. | Add **customer receipts & credit notes** to screen for receipt lapping or write-off conflicts. |
| **Payroll Sheet + Bank / Challans / Exit List** | Bank payouts to people missing from HR payroll, duplicate overtime, salary still paid after resignation (ignoring genuine delayed F&F/gratuity), unrecovered F&F advances, and unpaid PF/ESIC/PT/TDS challans. | Add **last month's payroll** to catch unexplained salary/CTC jumps. |
| **Sales Register + GSTR-1 / 3B + Form 26AS** | Unreported sales, missing e-Invoice IRNs, RCM tax-vs-ITC mismatches, short TDS deductions by section, late TDS deposit interest (Sec 201(1A)), and unbooked 26AS TDS credits. | Add **customer contracts** to check SaaS deferred-revenue cutoffs or marketplace settlements. |

---

## 2. Real-World Use Cases & Accepted Workflows (Share as Examples)

When guiding a founder or finance owner, offer concrete scenarios like these:

1. **The 15-Minute Monthly Founder Review:**
   - *Scenario:* "I want to know where our cash went this month and if anything looks off."
   - *Accepted files:* Bank CSV/PDF + open bills/receivables.
   - *Outcome:* Real cash burn & 13-week runway, top vendor spend spikes, Razorpay/PG fee shortfalls, overdue customer collections, and MSME 45-day bills due soon.
2. **Pre-GST Filing Sanity Check (Before Your CA Files GSTR-3B):**
   - *Scenario:* "Make sure we aren't losing GST input credit or claiming blocked credits."
   - *Accepted files:* Purchase Register (Tally/Zoho `.xlsx`/`.csv`) + official GSTR-2B (`.json`/`.xlsx`).
   - *Outcome:* Exact ITC match vs. mismatch list, Sec 17(5) blocked items, Rule 37/37A reversal risks, and a ready-to-send vendor follow-up workbook.
3. **"Something Feels Off" / Suspected Leakage Review:**
   - *Scenario:* "Vendor bills are rising fast or a vendor changed their bank account recently."
   - *Accepted files:* Payments + Vendor Master + Employee Master (+ optional POs/GRNs/PDFs).
   - *Outcome:* Flags lookalike vendor names, staff sharing bank accounts/PANs/phones with vendors, split approvals just below your sign-off limit, round-sum unbacked payouts, and edited PDFs—while keeping innocent lookalikes (branch offices, fixed leases) separate.
4. **Month-End Close & Board/Investor Prep:**
   - *Scenario:* "Check our Tally Trial Balance before we lock the month or share numbers with investors."
   - *Accepted files:* Current + prior month Trial Balance (`.xlsx`/`.csv`), bank closing cash, and close journals.
   - *Outcome:* Catches stuck suspense accounts, negative inventory, unexplained MoM flux outliers, CapEx capitalization jumps, missing depreciation/accrual reversals, and bank cash differences.
5. **HR & Payroll Clean-Up:**
   - *Scenario:* "Verify that what HR approved is exactly what left the bank and statutory dues were deposited."
   - *Accepted files:* HR Payroll Register + Bank Payouts + EPF/ESIC/PT/TDS challans + Exit/F&F sheet.
   - *Outcome:* Unapproved bank transfers, post-resignation salary leaks (leaving genuine delayed F&F/gratuity untouched), unrecovered notice/advance dues, and deducted-but-unpaid statutory challans.

---

## 3. What FinDet Always Accepts & Built-In Guardrails

- **Accepted formats:** `.csv`, `.tsv`, `.xlsx`, `.xlsm`, `.xlsb` (with optional doc libs), `.ods`, legacy/HTML/XML `.xls`, official GSTR-2B `.json`/`.xlsx`, digital or password-locked `.pdf` statements/invoices, and Word evidence including Word 97–2003 `.doc` files.
- **Read-only & private:** Never modifies original files, never posts entries to Tally/Zoho/QuickBooks/Xero, never auto-sends emails, and keeps case files in your private local workspace outside Git and cloud sync.
- **Honest boundaries:** Always cites exact `file:row` sources, separates confirmed contradictions from anomalies needing context, and tells you clearly if a scanned PDF or a photo of a bill needs opt-in OCR or a date format is ambiguous.

---

## 4. Universal Operating-Model Coverage & Multi-Business Adaptation

FinDet adapts to whatever business lines a company actually runs (without a rigid industry classifier). On first context, infer legal entities, jurisdiction, business lines, revenue/fulfillment flows, cost drivers, and activity units; trace **commercial terms -> operational event -> invoice/settlement -> cash -> ledger**; isolate intercompany flows; and report `checked`, `not_applicable`, or `missing_evidence` (never double-counting shared costs).

| Business Area | Native FinDet Checks Available Today | When Additional Operational Records Are Needed |
| --- | --- | --- |
| **Sales, pricing, marketing, acquisition** | `revenue` (price-list variance, unbilled dispatches), `spend-summary` (channel/vendor spikes), `custom-rules` | Ad-platform attribution or CRM/referral commission logs (`not_assessable` without source logs) |
| **Revenue & collections** | `revenue`, `matching` (PG/MDR fee & TDS net-of-deduction), `ar-audit`, `bank-review`, `fpa-audit` | Customer contracts for SaaS deferred-revenue cutoffs or marketplace GMV vs. net commission |
| **Procurement & vendor management** | `duplicates`, `matching`, `completeness`, `vendors`, `invoice-forensics`, `operational-review` | Signed rate cards, SLAs, or goods receipts (`GRN`) for 3-way quantity/rate proof |
| **Operations, delivery & inventory** | `revenue` (dispatch vs. billed), `controller` (negative inventory), `operational-review` (`fuel_vehicle`, `charging_vehicle`, `repair_*`, `equipment_*`) | Telematics/trip/kWh/meter/worklog exports for unit economics (trips, km, kWh, vehicle-days) |
| **Assets, capex & working capital** | `controller` (CapEx/OpEx shifts, depreciation), `cfo-cashflow`, `treasury-audit`, `operational-review` (`lease_*`, `equipment_*`) | Asset registers, fleet utilization logs, or facility lease schedules |
| **People, HR & payroll** | `payroll` (bank vs. HR, post-exit pay, challans), `operational-review` (`payroll_eligibility`, `payroll_hours`) | Attendance, shift, or contractor worklog records |
| **Customer service & retention** | `revenue` / `matching` (credit notes, refunds), `ar-audit` (write-off/lapping signals) | Support ticket, warranty, or chargeback logs |
| **Corporate & financial controls** | `controller`, `forensics` (SA 240 JEs, SoD, Benford), `statutory` (IN), `gst-itc` (IN), `bank-close` | Statutory/tax packs outside India (`UK`, `UAE`, `US`) are universal-only until practitioner-validated ([jurisdiction-packs.md](jurisdiction-packs.md)) |

**US evidence discovery** uses `verify_checks.py us-discover` to route common bank and card, invoice and bill, ledger, contractor and W-9, state sales-tax, and payroll tax deposit exports. Use the suggested check after confirming what the source covers. Use authorized sources to resolve the suggested follow-up before asking the user.

**Composite EV & mobility operators** (e.g., running own/leased rentals, driver-operated logistics, marketplace aggregation, EV charging/swapping, and dealership/aftermarket together) compose the relevant checks per revenue stream while keeping shared fleet/energy pools and intercompany transfers isolated.
