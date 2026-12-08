# Jurisdiction Packs & Professional Source Index (IN, UK, UAE, US)

FinDet keeps universal financial and operational checks (`duplicates`, `matching`, `completeness`, `vendors`, `revenue`, `spend-summary`, `custom-rules`, `controller`, `fpa-audit`, `forensics`, `bank-*`, `operational-review`, `treasury-audit`) **jurisdiction-neutral**. Statutory, tax, and payroll rules are strictly isolated by legal entity and jurisdiction.

---

## 1. Entity & Jurisdiction Resolution Rules

1. **Resolve before applying any statutory rule:** Confirm the legal entity, jurisdiction, legal form, tax registrations, applicable reporting framework, period, currency, local tax/payroll identifiers, and accounting software.
2. **Never infer tax jurisdiction from currency or practitioner location:** A USD invoice for an Indian entity, or an Indian CA reviewing a UK/UAE/US client, does **not** change the entity's statutory jurisdiction.
3. **No Indian defaults on overseas records:** Never apply GSTIN/PAN/TDS/MSME Sec 43B(h)/Sec 40A(3)/Rule 37 checks to UK, UAE, or US entities.
4. **Multi-entity & group isolation:** Isolate ledgers and checks by `(legal_entity, currency, period)`. Reconcile intercompany flows and shared-cost allocations only on documented terms; never double-count group transfers as duplicate expenses.
5. **Fail closed on unvalidated rules:** Do not invent tax rates, assume the US has national VAT, or equate the UK with the EU. When a local statutory rule is unvalidated or missing, report `unvalidated` / `insufficient_evidence` rather than a compliance verdict.

---

## 2. Country Packs & Validation Status

| Jurisdiction | Validation Status | Professional & Regulatory Scope | Authoritative Standards & Directories (Link Out Only; No Scraped PII) | Representative Evidence |
| --- | --- | --- | --- | --- |
| **India (IN)** | **Validated baseline** (`india-statutory-guardrails.md`) | ICAI (CA / forensic / internal audit / CFO); AS / Ind AS, MCA Companies Act 2013 / CARO 2020, CGST/IGST/SGST, Income Tax Act (TDS, Sec 40A(3), 269ST), MSME Sec 43B(h), EPF/ESIC/PT | - [ICAI CA Connect](https://caconnect.icai.org/search-your-ca)<br>- [ICAI Member Lookup](https://www.icai.org/post/list-of-members)<br>- [IFRS India Profile](https://www.ifrs.org/use-around-the-world/use-of-ifrs-standards-by-jurisdiction/) | TallyPrime, Zoho Books, GSTR-2B JSON/XLSX, Form 26AS, bank statements, EPF/ESIC/TDS challans |
| **United Kingdom (UK)** | **Universal checks supported; statutory pack `unvalidated_pending_practitioner_review`** | ICAEW / ACCA / ICAS, bookkeepers / controllers; FRC UK GAAP (FRS 102 / FRS 105 — note FRC 2026 effective-date updates to revenue & leases) or UK-adopted IFRS; HMRC VAT, PAYE, Corporation Tax; Companies House | - [ICAEW Directory](https://www.icaew.com/about-icaew/find-a-chartered-accountant)<br>- [ACCA Member Directory](https://www.accaglobal.com/an/en/member/find-an-accountant/directory-of-member.html)<br>- [UK FRC Standards](https://www.frc.org.uk/library/standards-codes-policy/accounting-and-reporting/uk-accounting-standards/) & [FRC Sep 2026 FRS 102/105 reminder](https://www.frc.org.uk/news-and-events/news/2026/09/frc-issues-reminder-of-significant-change-now-effective-in-uk-gaap/) | Xero, QuickBooks UK, Sage, HMRC VAT returns, PAYE RTI payroll, Companies House filings, Faster Payments / BACS |
| **United Arab Emirates (UAE)** | **Universal checks supported; statutory pack `unvalidated_pending_practitioner_review`** | Accountants, registered auditors, and FTA-registered tax agents; FTA VAT & Corporate Tax; applicable IFRS; mainland vs. free-zone regimes (including DIFC / ADGM where applicable); WPS payroll | - [UAE FTA Registered Tax Agents](https://tax.gov.ae/en/tax.support/tax.agents/registered.tax.agents.aspx)<br>- [IFAC UAE Jurisdiction Profile](https://www.ifac.org/about-ifac/membership/profile/united-arab-emirates) | ERP exports, FTA VAT returns, corporate tax records, WPS SIF/payroll files, UAE bank statements |
| **United States (US)** | **Universal checks supported; statutory pack `unvalidated_pending_practitioner_review`** | State-licensed CPAs, Enrolled Agents (EAs), bookkeepers / controllers; US GAAP (FASB) or cash/tax basis; IRS federal tax & payroll (1099 / W-2); state/local sales tax & entity-specific regimes | - [FASB Authoritative Standards](https://fasb.org/standards)<br>- [IRS Preparer Directory Scope](https://www.irs.gov/tax-professionals/faqs-directory-of-federal-tax-return-preparers-with-credentials-and-select-qualifications)<br>- [NASBA CPAverify](https://cpaverify.org/) (verify state CPA license separately) | QuickBooks Online/Desktop, Xero US, ACH/wire/card statements, Stripe/merchant settlements, 1099/W-2/payroll |

*Note on cross-border practice:* A practitioner's home credential (e.g., Indian CA, UK ICAEW, US CPA) does **not** automatically confer statutory audit or tax-agent signing rights in another jurisdiction. Always distinguish advisory/investigative screening from licensed statutory audit or tax representation.

---

## 3. Codebase Inventory: Universal vs. India-Specific vs. Mobility-Specific

| Layer | Universal (Jurisdiction-Neutral) | India-Specific (`IN` Only) | Mobility / EV Examples (`operational_review.py`) |
| --- | --- | --- | --- |
| **Core Engines** | `duplicates.py`, `matching.py` (core 1:1 / batch / advance matching), `completeness.py` (core sequence / split / SoD / backdating), `vendors.py` (core bank/tax/contact overlap), `revenue.py`, `finance_ops.py`, `controller.py`, `fpa_audit.py`, `forensics.py`, `bank_*.py`, `treasury.py` | `gst_reconcile.py`, `statutory.py` (26AS, 201(1A), MSME 43B(h), 40A(3), 269ST), `payroll.py` (EPF/ESIC/PT/TDS challans), `invoice_forensics.py` (`_STANDARD_GST_SLABS`, CGST/SGST/IGST), `matching.py` (194C PAN rate-class), `verify_checks.py` (`gst-itc` / `treasury-audit` `INR` fallback) | `operational_review.py` includes `fuel_vehicle` and `charging_vehicle` alongside generic `lease_*`, `equipment_*`, `repair_*`, `payroll_*`, and `delay_deduction_recovery` rules |
| **Profiles & Hypotheses** | `profile_manager.py` (currency-agnostic presets, COA roles, thresholds, declarative recipes); `propose_hypotheses.py` (accepts any `--business-model` JSON) | `references/india-statutory-guardrails.md` & `.json` | `references/acfe-fraud-tree.json` maps generic fraud/leakage patterns to existing checks |
