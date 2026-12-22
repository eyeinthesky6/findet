# Jurisdiction Packs & Professional Source Index (IN, UK, UAE, US)

FinDet keeps universal financial and operational checks (`duplicates`, `matching`, `completeness`, `vendors`, `revenue`, `spend-summary`, `custom-rules`, `controller`, `fpa-audit`, `forensics`, `bank-*`, `operational-review`, `treasury-audit`) **jurisdiction-neutral**. Statutory, tax, and payroll rules are strictly isolated by legal entity and jurisdiction.

---

## 1. Entity & Jurisdiction Resolution Rules

1. **Resolve the scope before applying a statutory rule.** Confirm the legal entity, jurisdiction, period and currency. Verify the legal form, tax registration, reporting basis or identifiers when the selected rule depends on them. Use the accounting platform as a source clue when it helps find or interpret a report.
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

### Evidence-first intake

Start from the files, registered evidence and already authorized sources associated with the user's question. Use known account names, entity IDs, filing periods and transaction IDs to find supporting records. A sole proprietor can begin with a single export. For a group, map stable legal entity, account or book, currency and period fields before checking balances or matching transactions. Slice exports to the common legal entity, currency, filing registration where applicable, and period before running a suggested comparison. Preserve original row references and complete comparison periods. See the [large-export guide](scale-and-optional-tools.md) and the [connected evidence playbook](../playbooks/connected-evidence-and-public-research.md#find-the-next-source).

```text
python "<SKILL_DIR>/scripts/verify_checks.py" us-discover --input "<bank-export.csv>" --input "<ledger.jsonl>"
python "<SKILL_DIR>/scripts/verify_checks.py" uk-discover --focus vat --input "<mapped-vat-books.csv>"
python "<SKILL_DIR>/scripts/verify_checks.py" uae-discover --focus payroll --input "<mapped-payroll.csv>"
```

Repeat `--input` for authorized CSV, JSON arrays or JSONL exports. For spreadsheets and supported documents, inspect and map the relevant fields first. All packs support `bank`, `invoices`, `ledger`, `balance-sheet` and `payroll` focuses. The US also supports `contractors` and `sales-tax`. The UK and UAE support `vat` and `vat-invoices`, with `dormancy` for the UK and `corporate-tax` for the UAE. Discovery lists evidence, source rows and unreadable inputs, then proposes the next supported check or one blocking request.

When the document supplies a role that its columns cannot establish, add an `evidence_role` to the mapped records after checking the original. UK roles are `uk_vat_books`, `uk_vat_return`, `uk_payroll_register`, `uk_rti_remittances` and `uk_dormant_entities`. UAE roles are `uae_vat_books`, `uae_vat_return`, `uae_payroll_register`, `uae_wps_transfers` and `uae_tax_summary`. For financial statement totals, use `balance_sheet` with a verified account type (`asset`, `liability` or `equity`) and signed or debit/credit values as required by Controller. A published cash or tax total does not establish the underlying ledger, filing or bank transactions.

For UK and UAE paired checks, provide a common `entity_id`, `currency` and `period` in both records. VAT also needs `filing_registration_id` or `vat_registration_id`, identifying the registration on the return and its books. Preserve any dates, amounts, scope and role citation when making these assignments.

### UAE rules and checks

`uae-audit` reads dated rules from [the UAE rules file](uae-statutory-rules.json). Each rule gives its official source, its start date, and whether the text itself was read. The results still need review by an FTA-registered tax agent.

| Question | Records to supply | What the check does |
| --- | --- | --- |
| Do we need to register for VAT? | `--revenue`: `entity`, `period` (YYYY-MM), `amount`, `vat_treatment`; add `own_trn` if registered | Adds taxable supplies for each rolling 12 months and compares them with AED 375,000 and AED 187,500 |
| Is VAT on our bills right? | `--vat-books`: `side`, `net_amount`, `vat_amount`, `vat_treatment`, `trn`; optional `expense_category`, `vehicle_use`, `personal_use_available`, `supply_date`, `invoice_date` | Checks the rate against the stated treatment, supplier TRNs, blocked input VAT and late invoices |
| Does the return match, and when is it due? | `--vat-return`: `period`, `output_vat`, `input_vat`; optional `period_end`, `filed_date` | Compares each figure shown on the return and gives the due date |
| How much Corporate Tax should we set aside? | `--tax-summary`: `entity`, `regime`, `taxable_income`, `ct_provision`; optional `losses_brought_forward`, `revenue`, `highest_prior_period_revenue`, `small_business_relief`, `period_end` | Estimates mainland tax, tests Small Business Relief conditions and gives the due date |
| Were wages paid in full and on time? | `--payroll-register` and `--wps-transfers`: `period`, `employee_id`, amount; optional `transfer_date` | Compares each employee and the total, and checks timing for wages from June 2026 |

Read `obligations`, `upcoming_rules`, `not_covered` and `coverage_limitations` in the result as well as the findings. A missing figure stays unknown. Gratuity, pension, free-zone qualifying income, designated zones and transfer pricing are not calculated. For those, prepare the records and the question for a UAE practitioner.

The wage timing rule comes from quoted extracts because the ministry's document could not be opened. Confirm it before acting on a late-payment finding. With `--scope-json`, revenue is limited to the scoped period, so run the registration check on the full revenue history without it.

### Multi-country investigations

Start one case for the business objective. A US supplier, a UK bank account and a UAE filing registration can belong to one operation and still answer different questions. Use the governing entity or filing registration for the check. Keep management consolidations, standalone books and equity-accounted investments as separate reporting scopes. Identify a branch or subsidiary where its evidence can affect the answer. Keep statutory packs limited to the relevant jurisdiction. Other explicitly named two-letter country codes can use universal scoped checks.

Map `entity_id`, `jurisdiction`, `currency` and `period` on each checked row using verified scope from the source. Add `registration_id` for a particular filing population. Identify the entity from the account owner, ledger or return. Keep the transaction's original units and provenance. For historical comparisons give the applicable case period to the working data and preserve each original transaction date. Add `prior_period` and prepare a separate prior export when the command takes a prior trial balance, payroll file or snapshot.

For example, save a case-local `uk-scope.json` with the confirmed values and use it for the relevant checks. This invoice check can safely take a mapped multi-entity export and keeps the selected source row references.

```json
{"entity_id":"UK-OPERATING-ENTITY","jurisdiction":"UK","currency":"GBP","period":"2026-11"}
```

```text
python "<SKILL_DIR>/scripts/verify_checks.py" duplicates --case-dir "<case>" --input "<mapped-invoices.csv>" --scope-json "@<case>/working/uk-scope.json" --out "working/uk-invoices.json"
```

Run the same mechanism for supported bank, supplier, collections, payroll, Controller, forecasting, process and local statutory checks. Keep an independent task for each material scope. Missing or conflicting scope fields stay out of the calculation and appear in coverage. A blocked check leaves other entity tasks running. Prepare separate case inputs for workflows that enforce their own evidence contracts, including bank close, India GST portal returns and document evidence packets. Review all results through the existing case report.

For cash forecasting or spend trends, add `"history_periods": ["2026-02", "2026-03"]` to include those rows from the transaction history. FinDet includes the current period automatically. Open invoices still use the selected current period. If there are no usable rows for a requested month, the check reports that gap.

Payment matching can reconcile a supplied deduction in any supported currency. Indian contractor rates, invoice GST, vendor PAN/GSTIN and IFSC checks, payroll challans, and statutory cash and ageing rules require confirmed Indian scope. An INR amount supplies currency only. For a prepared single-jurisdiction export with no row-level jurisdiction, pass `--jurisdiction IN` after confirming its scope. Explicitly conflicting row fields remain outside the Indian checks.

For Controller's bank comparison, identify the matching trial balance accounts with the `cash_bank` role in the records or company account map. Confirm any unmapped accounts the check flags as possible cash accounts. For foreign-currency comparisons, supply approved monetary floors with `--flux-min-amount` or `--mom-min-amount`, or use a company profile in the same currency. Without a floor, FinDet reports the missing input and continues the tie-outs it can perform.

For a spend review, use approved `--min-spike-amount`, `--cash-daily-limit` or `--cash-receipt-daily-limit` values in the review currency. Company profile amounts stay in their configured currency.

The amount-based forensic screens use `--min-round-amount`, `--large-amount` and `--weekend-min-total` in the review currency. FinDet reports missing floors and continues checks such as vendor identity, beneficiary validation and journal balance that use other evidence.

For a cross-entity or cross-currency settlement, use `cross-border-transfers` with posted bank rows (`entity_id`, `bank_account_id`, `currency`, `movement_id`, `date`, `amount`), an account owner register (`entity_id`, `bank_account_id`, `group_id` for separate entities), and independently sourced settlement records. Map each `transfer_ref` to exact `from_` and `to_` entity, account, currency and movement IDs. Include `settlement_date`, `from_principal`, `from_fee`, `to_fee` and `fx_rate` in destination units per source unit. A documented zero fee is valid. The check keeps the native principals and actual fees visible, blocks reused or reversed legs, and does not calculate a translated group balance. On the case taskboard, keep unresolved movements and report the first missing original. Use dated FX, ownership, eliminations and the approved reporting basis before reporting a consolidated amount.

Keep original source locators when mapping. Two mapped files or workbook tabs from one cited original do not establish independent evidence. Use an independently obtained record when FinDet asks for one. Confirm the actual origin with the case evidence before relying on a comparison.

| Evidence on hand | First check |
| --- | --- |
| One bank or card activity export | Confirm the account, dates, currency and amount direction from the statement, then use `bank-activity`. Keep accounts separate until their ownership and transfers can be established. |
| Invoice or bill register | Map the reference, date, currency, amount and counterparty, then run `duplicates`. Follow a specific flagged item to the original invoice or posted payment when that evidence can resolve it. |
| Trial balance or detailed general ledger | Run `controller --trial-balance` for trial balances or `forensics --journals` for posted journal lines with entry IDs. Check completeness against the source report before relying on balance totals. |
| Contractor records, sales-tax records or payroll tax records | Verify the underlying sources and match the filing entity and period before running the relevant `us-audit` screen. For sales tax, also match the state and registration. Confirm federal payroll deposit liability periods from the source. |

Map US dates with `--date-format %m/%d/%Y` when the source uses that layout. Use USD as the fallback when the scoped source is confirmed to be in US dollars. Confirm whether separate files come from independent underlying records, especially for copies and component reports. A ready route indicates recognized data and a candidate check. The US statutory pack is still pending practitioner validation. Confirm period-specific rules, including the applicable 1099 reporting threshold and exceptions, before interpreting a screen.

Resolve proposed evidence requests through authorized sources first. If the requested result still depends on a missing record or an unresolved scope, ask for the single export or clarification that unlocks that result. Continue useful checks supported by the evidence already in the case.

---

## 3. Codebase Inventory: Universal vs. India-Specific vs. Mobility-Specific

| Layer | Universal (Jurisdiction-Neutral) | India-Specific (`IN` Only) | Mobility / EV Examples (`operational_review.py`) |
| --- | --- | --- | --- |
| **Core checks** | Bank activity and close, supplier and invoice matching, vendor bank and contacts, payroll to bank, collections and credit notes, cash forecast, Controller, budget vs actual, marketplace, treasury and inventory, process, and investigations. | `gst_reconcile.py`, `tax_crossfile.py`, `statutory_caro.py` and the confirmed Indian branches of matching, payroll, invoice forensics, vendor identity, procurement grouping, and spend. | `operational_review.py` includes fuel and charging vehicle examples alongside leases, equipment, repairs, payroll, and recovery of contractual deductions. |
| **Profiles & Hypotheses** | `profile_manager.py` (currency-agnostic presets, COA roles, thresholds, declarative recipes); `propose_hypotheses.py` (accepts any `--business-model` JSON) | `references/india-statutory-guardrails.md` & `.json` | `references/acfe-fraud-tree.json` maps generic fraud/leakage patterns to existing checks |
