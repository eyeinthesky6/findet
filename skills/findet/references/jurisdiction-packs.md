# Jurisdiction Packs & Professional Source Index (IN, UK, UAE, US)

FinDet keeps universal financial and operational checks (`duplicates`, `matching`, `completeness`, `vendors`, `revenue`, `spend-summary`, `custom-rules`, `controller`, `fpa-audit`, `forensics`, `bank-*`, `operational-review`, `treasury-audit`) **jurisdiction-neutral**. Statutory, tax, and payroll rules are strictly isolated by legal entity and jurisdiction.

---

## Investigation only

Use tax records to investigate a business problem. Compare the books, supplier or customer documents, delivery records, bank settlements, portal exports, prior returns and later amendments. Check entity, registration, currency, period, document version and coverage first. A difference may reflect timing, a missing export, a reversal or a duplicate. Seek independent evidence before attributing intent or loss.

Give the owner the supported difference, cash potentially exposed, what remains uncertain and the next check. Separate the register calculation from any final liability or recoverable credit. Distinguish calendar dates from verified legal deadlines. A matching record or a completed finance review cannot establish compliance.

For the Chartered Accountant (CA) or appropriate local practitioner, prepare a private exception list with references to the original and amended records, calculation, assumptions, unanswered questions and possible impact. Keep unresolved matters open. Check later corrections, acknowledgements, rejections and settlements against the exact case. A filing receipt can document somebody else's action.

FinDet has no filing authority. Do not generate submission-ready returns, sign, certify, file, amend, upload or take portal actions, including accepting or rejecting invoices. Never route these through email, automation, a browser, another agent or a third-party plugin. This applies even when the owner requests filing or a CA has reviewed the case. Continue the investigation and prepare a private handoff. Sending the handoff separately requires the owner's approval.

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

Repeat `--input` for authorized CSV, JSON arrays or JSONL exports. For spreadsheets and supported documents, inspect and map the relevant fields first. All packs support `bank`, `invoices`, `ledger`, `balance-sheet` and `payroll` focuses. The US also supports `contractors`, `sales-tax`, `form-941-returns`, `corporate-tax` and `mileage`. The UK and UAE support `vat`, `vat-invoices` and `vat-registration`, with `corporation-tax` and `dormancy` for the UK and `corporate-tax` for the UAE. Discovery lists evidence, source rows and unreadable inputs, then proposes the next supported check or one blocking request.

When the document supplies a role that its columns cannot establish, add an `evidence_role` to the mapped records after checking the original. UK roles are `uk_vat_books`, `uk_vat_return`, `uk_payroll_register`, `uk_rti_remittances`, `uk_dormant_entities`, `uk_revenue` and `uk_tax_summary`. UAE roles are `uae_vat_books`, `uae_vat_return`, `uae_payroll_register`, `uae_wps_transfers`, `uae_tax_summary` and `uae_revenue`. For financial statement totals, use `balance_sheet` with a verified account type (`asset`, `liability` or `equity`) and signed or debit/credit values as required by Controller. A published cash or tax total does not establish the underlying ledger, filing or bank transactions.

For UK and UAE paired checks, provide a common `entity_id`, `currency` and `period` in both records. VAT also needs `filing_registration_id` or `vat_registration_id`, identifying the registration on the return and its books. Preserve any dates, amounts, scope and role citation when making these assignments.

### How the UK, UAE and US checks read records

These points are the same in all three countries.

- **Credit notes.** A row whose `side` or `record_type` says credit note lowers the total, whether its amount is stored as a positive or a negative number. The result says when it read a positive credit note this way.
- **Registration numbers and IDs.** `GB 434 0314 94` and `434031494` are one number, and so are `12-3456789` and `123456789`. A `.0` that a spreadsheet adds to the end of a number is ignored. IDs match when only spaces, letter case or leading zeros differ, such as `001` and `1`. If two files hold different registration numbers, the comparison stops and shows both.
- **Tax numbers changed by a spreadsheet.** A UAE TRN, UK VAT number or US taxpayer number written as `100111122223333.00` or `1.00111122223333E+14` is restored. If digits are lost, as in `1.00111E+14`, the result says so and does not conclude that the number is invalid, that it is missing or that the business must register. Export that column as text.
- **The same row twice.** Rows are compared by what they mean: the company, person, period, dates and amounts that the check uses. A different date style, number format or extra column does not make a row new. Two different dates or payment references do.
- **A file loaded twice.** When most of a file, or of one company and period, repeats, the result asks once whether it was loaded twice. If some rows changed between the loads, the question names those rows and both values. The comparison then uses the version that leaves the smaller difference, so check which version is right. Any difference that remains is reported separately. If every payment repeats without changes, the question also gives the payees and the possible overpayment.
- **A few repeated rows.** When only a few payments repeat, the result asks "Was this paid twice?" and gives the payee and the possible overpayment. When only a few book or payroll lines repeat, it asks whether they are real. A repeated wage transfer is kept when it makes that employee's pay agree, so two equal part payments are not a shortfall. A tax summary row that appears twice is tested once. If two versions of the same year differ, the check stops and asks for the final one.
- **Already registered for VAT (UK and UAE).** The check looks in every file loaded for the company. Its own registration number, a VAT return or `vat_registered` counts as registered, so the result does not say it must register. If a file only suggests it, such as a number that does not say whose it is, VAT charged on sales, or a return for a company that may be this one, the result asks you to confirm. Sales that may be counted twice also give a question instead of a conclusion.
- **VAT that was left out on purpose.** When a return excludes exactly the VAT that the check questions on some bills, that is not reported as a mismatch and carries no amount. Add `vat_reclaimed` to each bill to settle it: 0 for VAT that was not reclaimed.
- **Provision signs.** A tax provision stored as a negative number is accepted when its size matches the estimate. Otherwise the result asks which sign the file uses.
- **Very large numbers.** An amount too large to be real, such as a reference number in an amount column, is listed as unreadable. The rest of the file is still checked.

### UK rules and checks

`uk-audit` reads dated rules from [the UK rules file](uk-statutory-rules.json). Each rule gives its source, its start date, and what kind of page was read. The results still need review by a UK accountant or tax adviser.

| Question | Records to supply | What the check does |
| --- | --- | --- |
| Is VAT on our bills right? | `--vat-books`: `side`, `net_amount`, `vat_amount`, `vat_treatment`, `vat_number`; optional `supply_date`, `invoice_date`, `place_of_supply`, `supplier_country`, `vat_reclaimed`, `expense_category`, `vehicle_type`, `acquisition`, `vehicle_use`, `private_use_available`, `entertained` | Checks the VAT in pounds against the stated treatment on the supply date, including the 2026 temporary rates. Questions VAT on cars, car leases and business entertainment. Screens the format of VAT numbers |
| Does the return match, and when is it due? | `--vat-return`: `period`, `box1`, `box4`, `box6`, `box7`; optional `period_end`, `filed_date`, `paid_date`, `net_vat_due`, `vat_scheme` | Compares each box shown with books for the same company, registration and period, and gives the due date |
| Do we need to register for VAT? | `--revenue`: `entity`, `period` (a month), `amount`, `vat_treatment`; optional `own_vat_number`, `vat_registered`, `registration_date`, `category` | Adds taxable sales for each rolling 12 months and compares them with the limit at that month end: £85,000 to 31 March 2024, then £90,000 |
| How much Corporation Tax should we set aside? | `--tax-summary`: `entity`, `period_start`, `period_end`, `taxable_profits`, `associated_companies`, `exempt_distributions`, `ct_provision`; optional `filed_date`, `paid_date`, `close_investment_holding`, `uk_resident` | Estimates tax with marginal relief and gives the payment and return dates. If associated companies or distributions are missing, it gives a range. A period outside April 2023 to March 2028 is not calculated |
| Does payroll match what we paid HMRC? | `--payroll-register`: `period`, `paye_tax`, `employee_nic`, `employer_nic`; `--rti-remittances`: `period`, `remitted_amount`, `employment_allowance`, `statutory_pay_recovered` | Compares each period after the allowance and recovered statutory pay. Enter 0 if there was none. If the allowance is not shown and could explain a gap, the result says so and gives no amount |
| Is each employee's pay right? | `--payroll-register`: `employee_id`, `pay_date`, `pay_frequency`, `ni_category`, `director`, `gross_pay`, `date_of_birth` or `age`, `hours_worked`, `minimum_wage_pay`, `apprentice`, `apprenticeship_start_date`, `employer_pension`, `employee_pension`, `pension_basis`, `pension_opted_out` | Estimates employer National Insurance, tests the minimum wage for the age and date, and tests pension minimums for eligible workers on weekly, monthly or annual pay. Two monthly paydays of similar size in one tax month, with no period column, are tested separately when at least one is right on its own. Otherwise the result shows both readings, a moved payday and an extra payment, and gives no amount |
| Is a dormant company still dormant? | `--dormant-entities`: `entity`, `company_status`, `movement_amount`, `purpose` | Lists movements other than Companies House filing fees |

Read `estimates`, `obligations`, `upcoming_rules`, `not_covered` and `coverage_limitations` in the result as well as the findings. A missing or unreadable figure, date or label stays unknown and is listed with its source row. The notes below on dates, companies and repeated amounts apply to the UK too.

For Northern Ireland, domestic electricity is tested at 5% to 31 March 2027. The Budget expects 0% there from April 2027, but the order had not been found, so from April to June 2027 either rate is accepted and the result says so. When a bill marked as reduced rate mentions electricity and the 0% rate may apply on its date, the result asks whether it qualifies.

The VAT number screen uses check-digit rules published by the Austrian finance ministry, because no UK government page that states them was found. It includes the number ranges that document rules out. A failure means "check this number". A pass does not show that the number is registered.

With `--scope-json`, revenue is limited to the scoped period, so run the registration check on the full revenue history without it.

### UAE rules and checks

`uae-audit` reads dated rules from [the UAE rules file](uae-statutory-rules.json). Each rule gives its official source, its start date, and whether the text itself was read. The results still need review by an FTA-registered tax agent.

| Question | Records to supply | What the check does |
| --- | --- | --- |
| Do we need to register for VAT? | `--revenue`: `entity`, `period` (a month, such as 2026-07 or Jul-2026), `amount`, `vat_treatment`; add `own_trn` and `registration_date` if registered; optional `taxable_expenses`, `category` | Adds taxable supplies for each rolling 12 months and compares them with AED 375,000 and AED 187,500. Sales marked `capital_asset` and repeated rows are left out and reported. Expenses above AED 187,500 also open voluntary registration |
| Is VAT on our bills right? | `--vat-books`: `side`, `net_amount`, `vat_amount`, `vat_treatment`, `trn`; optional `expense_category`, `vehicle_use`, `personal_use_available`, `supply_date`, `invoice_date`, `credit_event_date`, `vat_reclaimed` | Compares the VAT amount with the stated treatment, allowing 0.05 for rounding, and checks supplier TRNs, blocked input VAT, late invoices and late credit notes. Label `side` as sale or purchase. Other labels are reported and left out |
| Does the return match, and when is it due? | `--vat-return`: `period`, `output_vat`, `input_vat`; optional `period_end`, `filed_date` | Compares each figure shown on the return with books for the same company, registration and period, and gives the due date |
| How much Corporate Tax should we set aside? | `--tax-summary`: `entity`, `regime`, `taxable_income`, `ct_provision`; optional `losses_brought_forward`, `revenue`, `highest_prior_period_revenue`, `small_business_relief`, `period_start`, `period_end` | Estimates mainland tax for periods that start on or after 1 June 2023, tests Small Business Relief conditions and gives the due date. With no start date, it assumes 12 months before the end and says so |
| Were wages paid in full and on time? | `--payroll-register` and `--wps-transfers`: `period`, `employee_id`, amount; optional `labour_card_no`, `transfer_date` | Compares each employee and the total, and checks timing for wages from June 2026. If the files use different employee numbers, add `labour_card_no` beside `employee_id` in payroll. When unmatched people on both sides have the same pay, the result asks whether they are the same people and gives no amount |

Read `obligations`, `upcoming_rules`, `not_covered` and `coverage_limitations` in the result as well as the findings. A missing or unreadable figure, date or label stays unknown and is listed there with its source row. A month that is in only one file is not compared.

Dates can be YYYY-MM-DD, DD/MM/YYYY or DD-MM-YYYY. For another format, pass `--date-format`. With several companies in one file, put `entity_id` on every row. If some rows have none, the comparison stops and says so. Similar company names are kept apart and reported.

Several findings can question the same VAT or wages. Only one of them carries the amount, so the amounts can be added up.

Gratuity, pension, free-zone qualifying income, designated zones and transfer pricing are not calculated. For those, prepare the records and the question for a UAE practitioner.

The wage timing rule and the 85% test come from quoted extracts because the ministry's document could not be opened. The 85% test counts only pay sent on time, up to what each person is owed. Confirm the resolution before acting on either. With `--scope-json`, revenue is limited to the scoped period, so run the registration check on the full revenue history without it.

### US federal rules and checks

`us-audit` reads dated federal rules from [the US rules file](us-statutory-rules.json). Each rule gives its official source and its dates. The results still need review by a CPA, enrolled agent or tax attorney.

| Question | Records to supply | What the check does |
| --- | --- | --- |
| Which contractors and landlords need a Form 1099? | `--vendor-payments`: `vendor_id`, `vendor_name`, `paid_amount`, `payment_date`, `payment_method`, `service_type`; `--vendors`: `tax_classification`, `w9_on_file`, `tin` with `tin_type`, `form_1099_filed` | Adds payments by payer, payee, kind and year paid. The general limit is $600 before 2026, $2,000 in 2026 and $2,100 in 2027. Royalties ($10) and gross proceeds to an attorney ($600) have their own. Card and payment-network payments are left out. The IRS pages read for this pack do not say whether Zelle is a payment network, so a total that depends on Zelle is a question with no amount. Corporations are also left out, except for legal and medical payments. When no taxpayer number is recorded, the amount shown is the possible backup withholding, not the whole payment. The total paid is a separate figure. A payment whose vendor ID is not in the vendor file is matched by name |
| Is payroll tax right? | `--payroll-register`: `employee_id`, `pay_date`, `social_security_wages`, `medicare_wages`, `futa_wages`, the tax columns such as `employee_social_security`, and `prior_ytd_social_security_wages`, `prior_ytd_medicare_wages` and `prior_ytd_futa_wages` when the file starts mid-year | Tests Social Security up to the yearly wage base, Medicare, Additional Medicare above $200,000 and federal unemployment tax on the first $7,000. The 0.6% rate is used only when `full_state_credit_confirmed` is yes. If an employee's first pay row is after January and earlier wages are not given, tests that depend on them are left open. Enter 0 for someone hired during the year |
| Do payroll, deposits and Form 941 agree? | `--payroll-register` with `federal_tax`, `employee_fica`, `employer_fica`; `--form-941-payments` with `period`, `paid_amount`; optional `--form-941-returns` with `period`, `total_tax`, `filed_date`, `all_deposits_on_time` | Compares each company and quarter, and gives due dates. Payroll counts in the quarter it was paid |
| How much federal income tax should a C corporation set aside? | `--tax-summary`: `entity`, `tax_classification`, `taxable_income`, `tax_provision`, `tax_year_start`, `tax_year_end`; optional `expected_tax` | Gives a rough 21% estimate, the return date and the four payment dates. A year that ends in June and began before 2026 has its earlier return date. Book profit is not used as taxable income |
| Is pay above the federal floor? | `--payroll-register`: `hours_worked`, `gross_pay`, `workweek_end`; optional `exempt`, `tipped`, `tips`, `work_state` | Tests $7.25 an hour only. A state or city rate can be higher |
| What are business miles worth? | `--mileage`: `trip_date`, `miles`, `trip_type`; optional `claimed_amount` | Uses the rate for each trip date. 2026 has two rates |

State sales tax, state income tax and state minimum wage are never estimated. `state_sources` lists each state in the records and where to look. The sales tax check only compares the books with the return.

Read `obligations`, `estimates`, `state_sources`, `upcoming_rules`, `not_covered` and `coverage_limitations` as well as the findings. A missing or unreadable figure, date or label stays unknown and is listed with its source row. Due dates move past weekends, the 11 federal holidays and Emancipation Day in the District of Columbia. State and one-off holidays are not included.

Use YYYY-MM-DD, or pass `--date-format %m/%d/%Y`. Without it, a date such as 03/04/2026 is not read, because it can mean two days. If `employee_fica` already includes Additional Medicare, leave out the separate column.

A 1099 total covers a full year. With `--scope-json`, only the scoped period is loaded, so run that check on the full year without it.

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

Map US dates with `--date-format %m/%d/%Y` when the source uses that layout. Use USD as the fallback when the scoped source is confirmed to be in US dollars. Confirm whether separate files come from independent underlying records, especially for copies and component reports. A ready route indicates recognized data and a candidate check. The US statutory pack is still pending practitioner validation. The 1099 threshold follows the date each payment was made, so include payment dates. Confirm exceptions before acting on a screen.

Resolve proposed evidence requests through authorized sources first. If the requested result still depends on a missing record or an unresolved scope, ask for the single export or clarification that unlocks that result. Continue useful checks supported by the evidence already in the case.

---

## 3. Codebase Inventory: Universal vs. India-Specific vs. Mobility-Specific

| Layer | Universal (Jurisdiction-Neutral) | India-Specific (`IN` Only) | Mobility / EV Examples (`operational_review.py`) |
| --- | --- | --- | --- |
| **Core checks** | Bank activity and close, supplier and invoice matching, vendor bank and contacts, payroll to bank, collections and credit notes, cash forecast, Controller, budget vs actual, marketplace, treasury and inventory, process, and investigations. | `gst_reconcile.py`, `tax_crossfile.py`, `statutory_caro.py` and the confirmed Indian branches of matching, payroll, invoice forensics, vendor identity, procurement grouping, and spend. | `operational_review.py` includes fuel and charging vehicle examples alongside leases, equipment, repairs, payroll, and recovery of contractual deductions. |
| **Profiles & Hypotheses** | `profile_manager.py` (currency-agnostic presets, COA roles, thresholds, declarative recipes); `propose_hypotheses.py` (accepts any `--business-model` JSON) | `references/india-statutory-guardrails.md` & `.json` | `references/acfe-fraud-tree.json` maps generic fraud/leakage patterns to existing checks |
