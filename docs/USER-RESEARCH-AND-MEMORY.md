# User Pain Research & Anti-Gap Memory Architecture

**Date:** 2026-11-23  
**Purpose:** Document real-world Indian SMB/startup founder and CA finance pains alongside context-engineering findings that shaped FinDet V1.

---

## 1. Research-Validated Indian SMB, Startup & CA Pain Points

Cross-referencing practitioner reports across Indian CA/startup/tax discussions (`r/CharteredAccountants`, `r/IndiaTax`, `r/StartupsIndia`), LinkedIn founder/finance workflows, and GST portal specifications surfaces five recurring monthly bottlenecks where teams currently fall back to brittle Excel `VLOOKUP` / Power Query sheets due to cost, privacy, and Tally/cloud mismatches:

1. **GSTR-2B vs. Purchase Register Monthly Fire Drill (11th–14th of every month):**
   - Under Section 16(2)(aa) and Rule 36(4) of CGST Rules, ITC is restricted to invoices appearing in GSTR-2B.
   - Practical friction: invoice-number formatting differences (`INV/2026/001` vs. `1`, slashes/hyphens, leading zeros), ₹1 rounding tolerances, late supplier GSTR-1 filings, malformed 15-character GSTINs, and building supplier follow-up lists before GSTR-3B filing.
   - **Implemented in FinDet:** `scripts/checks/gst_reconcile.py` (`verify_checks.py gst-itc`) + `playbooks/gst-itc-reconciliation.md`, natively ingesting both flat Excel/CSV registers and nested GST Portal GSTR-2B JSON (`data.docdata.b2b[].inv[]`).
2. **Net-of-TDS & Payment-Gateway Bulk Settlement Mismatches:**
   - Service invoices in India are routinely settled **net of TDS** (e.g., 1%/2% under 194C or 10% under 194J computed on taxable base excluding GST), while D2C/SaaS startups receive **Razorpay / Cashfree payouts net of MDR + 18% GST** (e.g., 2% + 18% = 2.36%). Exact-amount matchers break on every such payment.
   - **Implemented in FinDet:** `--deduction-rates` & `--deduction-tolerance` in `scripts/checks/matching.py`, testing explicit `tds_amount`/`fee_amount` columns plus configured rates against both `taxable_amount` and `gross_amount`.
3. **Revenue != Cash, AR Traps & Silent Spend Spikes:**
   - Founders mistake booked revenue for cash while receivables age past 60–90 days and SaaS/vendor spend creeps up month-over-month.
   - **Implemented in FinDet:** `check_finance_ops_summary()` (`verify_checks.py spend-summary`) producing monthly currency-grouped burn totals, top-10 vendor concentration, >30% spend spikes, and `current` / `1–30` / `31–60` / `61–90` / `90+` AR/AP ageing buckets.
4. **Reimbursement & Daily Cash-Limit Leakage:**
   - Informal Google Sheet claims, weekend/travel claims, and split cash vouchers exceeding India's Section 40A(3) ₹10,000 daily cash threshold expose SMBs to both leakage and tax disallowance.
   - **Implemented in FinDet:** `--cash-daily-limit` screening in `spend-summary` + declarative company policy rules via `verify_checks.py custom-rules`.
5. **Re-explaining Export Quirks Every Month:**
   - Founders and small finance teams abandon tools that ask them to manually re-map HDFC/ICICI/Tally columns every month.
   - **Implemented in FinDet:** Persistent local Company Profiles (`scripts/profile_manager.py`) saving reusable `map_table.py --preset` column maps, currency/FY defaults, approved benign exceptions, and user-approved rule recipes.

---

## 2. Why Models Alone Drop Context — And FinDet's 3-Layer Anti-Gap Architecture

Research on long-running agent harnesses (e.g., Anthropic's *Effective Harnesses for Long-Running Agents* and context-engineering patterns) shows that **raw LLM context windows and automatic conversation compaction cannot reliably preserve multi-step execution state**:
- Compaction compresses older turns, losing exact numbers, currency/date constraints, or secondary questions asked early in a prompt.
- On resumption or large evidence folders, agents often suffer from **"premature victory"** (declaring an audit complete while authorized files or open hypotheses remain unchecked) or silently skipping an authorized file.
- Generating free-form "dynamic skills" at runtime risks baking hallucinated tax/accounting rules into future runs.

### FinDet's Simple, Deterministic Solution (Zero Frameworks)
1. **Within-Case Intent & Task Memory (`case_manager.py`):**
   - `user-inputs.jsonl`: append-only verbatim log of user concerns, constraints, clarifications, and approvals (`record-input`) so compaction never erases what the user asked for.
   - `tasks.json`: explicit checklist (`upsert-task`) linking every user request to findings or explicit blockers (`done` / `blocked` / `insufficient_evidence`).
   - `check-gaps`: deterministic gate verifying zero `pending`/`in_progress` tasks, zero `open` hypotheses, zero live file-hash alerts, and **every authorized file in `evidence-manifest.json` appears in at least one analysis/mapping journal run**.
2. **Cross-Month Company Memory (`profile_manager.py`):**
   - Stores company currency, FY, saved `map_table` presets, verified benign exceptions, and validated declarative JSON rules (`recipes/*.json`) outside Git/cloud sync.
3. **Declarative Primitives Instead of Dynamic Code/Skill Generation (`ADR-011`):**
   - Agents compose safe, typed JSON rules (`max_amount`, `max_daily_per_group`, `disallowed_weekdays`, `required_fields`, `fee_ratio_bounds`) evaluated deterministically in `Decimal`—never `eval()` or improvised `SKILL.md` generation.
