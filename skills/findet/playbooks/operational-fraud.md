# Investigate suspected fraud, deliveries, tenders and repairs

The everyday patterns, such as double payments, fake suppliers, staff paid after leaving and split orders, are tested by `discover.py profile`. Settle those first with [suspicious payments](../references/department-reviews.md#suspicious-payments). This guide covers what to do when a finding is serious, and cases that need independent proof of what really happened.

**Contents:** [When it looks serious](#when-it-looks-serious) · [Review a commitment or payout before its deadline](#review-a-commitment-or-payout-before-its-deadline) · [Paid assets, usage and business continuity](#paid-assets-usage-and-business-continuity) · [Tender and award history](#tender-and-award-history) · [Sales, tenders, returns, and voids](#sales-tenders-returns-and-voids) · [Input tax credit and evidence of receipt](#input-tax-credit-and-evidence-of-receipt) · [Related-party funding and approvals](#related-party-funding-and-approvals) · [Published Indian cases behind the tests](#published-indian-cases-behind-the-tests)

## When it looks serious

**Money may just have gone to the wrong account.** Minutes matter, so do this before any analysis:

1. The owner calls the bank's fraud line now, on the number printed on the card or the bank's own site, and asks for a recall and a hold at the receiving bank. Have the amount, time, reference and receiving account ready.
2. Stop every queued payment to that account and to any other account changed lately.
3. Report it through the country's official channel. Find the current one on the police or central bank site. For India see [report cyber fraud](../references/india-statutory-guardrails.md#report-cyber-fraud).
4. Call the real supplier on a number the company had before the change. Do not reply to the message that asked for the change.
5. Keep the emails with their full headers, chats, call times and logs. Change the passwords of the mailbox and the bank login, and check for forwarding rules nobody set up.

**Someone inside may be involved.**

1. Do not confront the person or ask them for the records. Get copies straight from the bank, the supplier, the payroll provider or the system.
2. Keep originals and note who found what, and when. Do not search private phones or accounts.
3. Tell one trusted person who has no part in it, such as a co-founder, the outside accountant or a lawyer.
4. Hold only the payment in question. Quietly take over the approval step instead of cutting all access at once, unless money is still leaving.
5. Finish checking the ordinary explanations. Then have two people talk to the person, with open questions and without accusing. Take legal advice before any deduction, dismissal or police report.
6. Check the insurance policy. Many set a short time limit for reporting a loss.

Afterwards close the gap that let it happen, and check the same pattern in earlier months.

Use independent records to test whether a documented transaction matches what happened. Keep original exports read-only, map working copies with source row information, and use the same identifiers across systems. Document the full period, locations, buyers, and lots in scope before interpreting a missing row.

## Review a commitment or payout before its deadline

For raw emails, contract PDFs and other unstructured records, start with the [hypothesis and document intake playbook](hypothesis-driven-investigation.md). It shows how to prepare observations for `operational-review --evidence-packet` while keeping the original source lines attached to the decision.

Start with the approved business scope and identify upcoming commitments from authorized procurement, renewal, change-order, invoice, dispatch, or payroll records. For a one-time commitment, review before signing or the first payment. For a recurring commitment, capture the last date to decline renewal, then verify the first invoice and material changes. Ask who chose the supplier or approved the payout, who benefits, what the company needs, which terms apply, and what independently proves delivery, use, or eligibility. Record specific questions as case hypotheses. Check authorized sources before asking for missing records.

Use ICAI's implementation guide for evidence handling and the public procurement manuals for control and scenario examples. Adapt public-sector procedures to the company's approved policy. [ICAI FAIS Implementation Guide](https://publication.icai.org/publication/1160), [Department of Expenditure services manual](https://doe.gov.in/en/manual-procurement-non-consultancy-services-2025), [World Bank fraud and corruption handbook](https://documents.worldbank.org/curated/en/100851468321288111/pdf/575040WP0Box351Corruption1Awareness.pdf)

| Scenario | Evidence to map |
| --- | --- |
| `lease_authority`, `lease_conflict_review`, `lease_price` | Independently confirm who can lease the premises and who gets paid. Review disclosures and approval for the actual payee. Compare firm quotes or signed leases using the same location, usable area, fit-out, included services, escalation, deposit and term. An intermediary may provide real services. Give each renewal decision its own incident ID. |
| `equipment_cost`, `equipment_acceptance` | Compare buy and lease costs over the same term and expected use, including maintenance and exit terms. For delivery, verify the serial or agreed asset identifier from independent acceptance records. |
| `fuel_vehicle`, `charging_vehicle` | Compare the billed vehicle with independent dispatch, access or charger records for the same event. Use the documented substitute or authorized pooled vehicle in the approval record if applicable. |
| `repair_rate`, `repair_completion` | Compare the billed rate with the effective negotiated rate for the same job, units, parts, tax basis and warranty coverage. Use an independently approved exception where it applies. Verify the job against asset-level inspection. Leave a rate unresolved if all you have is a public rate card. |
| `payroll_eligibility`, `payroll_hours`, `payroll_rate` | Compare the proposed payout basis with dated HR records, independent hours approval and the effective pay rate. Check arrears, final settlements and authorized corrections. Use worker IDs and separate incident IDs for distinct pay periods or revisions. |
| `sales_commission`, `campaign_delivery`, `stock_movement` | Recompute commission from earned sales and any required collections and returns. Verify campaign placements against company-controlled records. Trace warehouse and field movements to independent physical or recipient evidence. |

The CLI takes mapped CSV or JSON records. Register the decision and independent sources separately in the case. `--operational-proof` can be omitted to put scoped questions with missing proof into the review queue.

```powershell
python "<SKILL_DIR>/scripts/verify_checks.py" operational-review --reviews reviews.csv --operational-proof proof.csv --as-of-date 2026-04-15 --case-dir "<case-dir>" --out "working/operations.json"
```

- Both inputs use exact `entity_id`, `incident_type`, `incident_id`, and `scenario`. One incident can have several scenarios. `reviews` supplies `decision_date` and `claimed_value`. Use the decision date relevant to the founder, such as the notice deadline. An absent claimed value leaves the decision open. Optionally set `function` and `flow` to values from the incident index below.
- Supply a single applicable proof row per incident and scenario. It needs `supported_value`, `proof_date`, and a `document_ref`. For authority, conflict review, and payroll eligibility, use the required `approved` state and map the independent record to `approved` or `denied`. For asset and vehicle checks, use exact identifiers. For numeric checks, both rows need the same `unit` and, for money, the same `currency`. Map the authorized limit or a comparable benchmark. The check compares the supplied records as of the review date. It does not infer source completeness or estimate a loss from a benchmark.
- A difference against a supported record goes into the case as a discrepancy. A proposed price above a comparable benchmark stays an anomaly. Missing evidence, multiple competing proof rows, or incompatible terms leave a decision open. Re-run when dated independent evidence arrives. A supported match clears that scenario and retains the earlier finding in the evidence history.

### Consolidate the case across workflows

Run all relevant check outputs through the same case and triage. When different checks describe the same underlying event, reconcile them to an exact incident ID using the source records. A shared vendor or approver can connect separate incidents and does not merge them.

```powershell
python "<SKILL_DIR>/scripts/triage.py" --input "<case-dir>/working/operations.json" --input "<case-dir>/working/payables.json" --incident-links incident-links.csv --case-dir "<case-dir>"
python "<SKILL_DIR>/scripts/case_manager.py" report --case-dir "<case-dir>" --xlsx
python "<SKILL_DIR>/scripts/review_report.py" --case-dir "<case-dir>" --strict-evidence
```

The optional incident index has `check_kind`, `citation_file` (exactly as emitted by the check), `citation_row`, `entity_id`, `incident_type`, `incident_id`, `function`, and `flow`. Use the primary event row, backed by an exact join to the event. Avoid mapping a reused master-data or policy row. Functions are Procurement, Payroll, Sales, Marketing, Operations, Finance, and Unassigned. Flows are Payables, Receivables, Payroll payouts, and Controls. Optional `link_basis` and `link_ref` record a corroborated shared approval, control role, counterparty or payout destination using `shared_approval`, `shared_control`, `shared_counterparty`, or `shared_payout_destination`. Retain the supporting source and use an opaque reference in the index. Use supported roles independent of the deal and route approvals involving the usual decision maker to another authorized reviewer.

The Markdown report includes one action per open incident and a short, anonymous map when incidents are connected. Expand the same report for the case evidence and full list of findings. The connection map supports follow-up about ordinary role overlap, failures in approval controls, or possible coordination. Retain evidence and let authorized reviewers determine intent.

## Paid assets, usage and business continuity

Start from settled capital purchases and equipment leases, the ERP fixed-asset or fleet register, and independent use records. Include a unit or pooled asset only where the accounting and receiving records explicitly support that link. A bank payment shows cash movement. The register identifies the recorded asset. Check receiving records, serials or physical custody when the question is whether it exists. Use the same company and stable asset ID across sources and keep leases or non-capitalized assets in the operating register where useful.

```powershell
python "<SKILL_DIR>/scripts/verify_checks.py" asset-continuity --asset-purchases purchases.csv --asset-register assets.csv --asset-usage usage.csv --open-payables ap.csv --operating-dependencies terms.csv --as-of-date 2026-04-15 --case-dir "<case-dir>" --out "working/asset-continuity.json"
```

Supply only the available sources. Add each source to the case with its owner and provenance. For corroborated decisions, register the records under distinct owners and identify the independent operational source. Use ISO dates and exact scoped IDs.

| Input | Minimum mapped fields |
| --- | --- |
| Paid asset purchases | `entity_id`, `acquisition_id` unique per reviewed line or allocated unit, `settled_date`, and `asset_id` if supported by the evidence. Use settled purchases identified from authorized finance records with the receiving link when available. |
| Asset register | `entity_id`, `asset_id`, `snapshot_date`, `asset_state`. Use `in_service`, `standby`, `maintenance`, `seasonal`, `disposed` or `in_storage`. Supply `in_service_since` to assess idle time after commissioning. Use the actual snapshot at the review date. |
| Usage | `entity_id`, `asset_id`, `window_start`, `window_end`, `coverage_complete` and `activity_count`. A `true` window ending at the review date must cover all applicable activity for that asset. Use an independently owned dispatch, machine, booking or similar source. Default minimum observation is 90 days. |
| Accounts payable | `entity_id`, `payable_id`, `snapshot_date`, `open_balance`, `currency`, and actual `due_date` when known. Supply the balance after recorded credits or payments as of the review date. |
| Operating dependencies | `entity_id`, `payable_id`, `confirmed_date`, `settle_by`, `continuity_impact` and optional `payment_lead_days` in calendar days. Impacts are `service_suspension`, `asset_access`, `supply_hold`, `coverage_lapse` or `site_access`. Use signed terms, a supplier notice or another independently confirmed cutoff. For closed items, include a dated AP row with zero balance and independent `settlement_ref` and `settled_date`. |

The check returns the recorded asset inventory, exact purchase links, usage coverage and the follow-ups to triage. A paid purchase with no verified asset link needs reconciliation. A complete usage window with zero activity for an in-service asset is an idle candidate once enough time has passed since commissioning. Review deliberate spare capacity, maintenance or seasonal demand before suggesting a transfer to another site, replacement of rented capacity, or a smaller lease at renewal. A missing usage log is a coverage gap.

The payable check uses the earlier of the actual due date and operating cutoff, less any documented lead time. Overdue and upcoming items within the lookahead appear in the review queue with a balance, action date and operating consequence. Compare the deadline with other documented deadlines. Before recommending release, confirm approval, amount, beneficiary, disputes and the latest written supplier terms. If the payment is held, ask the owner about a grace period, alternate supply or another approved way to protect service. Review payment affordability with the existing cash forecast where relevant.

Use `--idle-days` and `--horizon-days` for a case-specific window supported by the asset's operating cycle or the time needed to prevent interruption. With `--profile-dir`, approved `asset_idle_days` and `critical_payable_horizon_days` settings saved through `profile_manager.py set-thresholds` apply unless a case flag overrides them. Without either, the check uses 90 and 14 days. The result and case journal record the effective windows. A one-off choice leaves the company profile intact. If an upcoming payable falls outside the selected window, the report records that reason and retains the evidence.

Submit the result to the same `triage.py` run. Use a verified incident index to link existing invoice findings to the same scoped payable or asset acquisition. Keep the follow-up and any existing exposure in one incident.

## Tender and award history

Run `procurement` with the full bid log, including qualified, losing, disqualified, and withdrawn bids. Include award history when testing repeated winner rotation.

```powershell
python "<SKILL_DIR>/scripts/verify_checks.py" procurement --bids bids.csv --awards awards.csv --case-dir "<case-dir>" --out "<check.json>"
```

| File | Columns |
| --- | --- |
| Bids | `buyer_id`, `tender_id`, optional `lot_id`, `bidder_id`, `bid_status` (`qualified`, `submitted`, `withdrawn`, `disqualified`). For submission overlap, include `submission_account` or `submission_ip`. Map `approved_submission_agent_id` and `agent_approval_ref` from documented approval evidence when applicable. |
| Awards | `buyer_id`, `tender_id`, optional `lot_id`, `category_id`, `winner_id`, `award_date`, `award_basis`. Use `competitive` for a competitive award. A documented `framework_rotation` or `scheduled_rotation` includes an `approval_ref`. |

Export one final bid per bidder and lot and one final award per lot. Use a stable `category_id` and `lot_id` for comparable awards over time. The rotation check requires two complete award cycles with the same qualified bidder pool in the same order. A shared IP is a low-confidence lead. Corroborate it with buyer-side portal logs, bid documentation, and independently approved arrangements. The check reports patterns without estimating damages.

## Sales, tenders, returns, and voids

Compare the point-of-sale (POS) journal with transaction-level bookkeeping and independent payment records. In India, those records may come from a UPI acquirer, card processor, or linked deposit allocations. Set the reporting cutoff and the posting or settlement lag used for this case.

```powershell
python "<SKILL_DIR>/scripts/verify_checks.py" register --pos-events pos.csv --bookings sales.csv --settlements tender.csv --return-evidence returns.csv --scope-start 2026-04-01 --as-of-date 2026-04-30 --lag-days 3 --case-dir "<case-dir>" --out "<check.json>"
```

| File | Columns |
| --- | --- |
| POS events | `location_id`, `event_id`, `date`, `event_type` (`sale`, `refund`, `void`), `amount`, `currency`. Include `original_sale_id` for refunds and `actor_id` and `tender_token` when recorded. |
| Bookings and settlements | Same event identifiers and gross positive sale or refund amounts, with the respective posting or settlement date. Include the pseudonymous `tender_token` on settlement refunds for tender-diversion review. |
| Return evidence | `location_id`, refund `event_id`, `date`, authorized `amount`, `currency`, `document_ref`, `evidence_type` (`return` or `approved_exception`). An exception includes `approved_by` and requires a different recorded account from the one that entered the refund. |

Use zero movement for a pre-capture void. Supply earlier original sale and partial refund rows when a current refund refers to them. Refunds use positive gross amounts and a separate `refund` type. Aggregate splits, fees, and deposit groups only when the source evidence explicitly allocates the gross movement to the matched event. Aggregate-only or net-only settlement rows without event links are coverage gaps. Exact links and independent books comparisons still run. The same movement can support more than one discrepancy, so avoid adding overlapping amounts.

## Input tax credit and evidence of receipt

For a disputed claim, run `gst-itc` as usual and add `--receipt-evidence receiving.csv`. In books, include the explicit `itc_availed_amount`, `itc_claim_date`, `recipient_gstin`, `supplier_gstin`, `invoice_no`, and `invoice_date` for each claim. Use the same invoice identifiers in the receiving file, with `evidence_date`, `document_ref`, and `receipt_status` (`received`, `deemed_received`, `not_received`, `partially_received`, or `rejected`). Map the status from warehouse, carrier, acceptance, or nominated-recipient records. The check uses the latest dated status on or before the claim date and reports the **amount of the claim under review**. Resolve contradictory statuses or missing evidence before the CA concludes on eligibility.

## Related-party funding and approvals

Run `statutory-audit --transactions transfers.csv --relationship-register relationships.csv --rpt-approvals approvals.csv`. Use the actual paying `entity_id`, the `counterparty_id`, and a unique `transaction_id` scoped to that pair. Include transaction `date`, positive INR `amount`, `is_related_party` in the books, and `txn_type` (`loan_advanced`, `intercorporate_advance`, `intercorporate_deposit_placed`, or `related_party_transfer`).

Use an independent relationship register with `entity_id`, `counterparty_id`, `effective_from`, optional `effective_to`, `relationship_ref`, and `approval_required` from the applicable policy. Map approval history with those party IDs, `transaction_id`, `approval_date`, `approval_ref`, `status`, and `approved_amount` in INR. Include revocations. The check compares the relationship and approval in effect on the transfer date and reports the **transfer amount under review**. Supply the complete approvals register for the reviewed scope before drawing conclusions from an absent entry.

## Published Indian cases behind the tests

| Case | Scenario exercised | Evidence still needed in a live case |
| --- | --- | --- |
| CCI Indian Railways protective-tube tenders, June 2022 | Shared submission IP including a withdrawn bidder, repeated winners, approved agent and rotation alternatives, and missing competing bids. The Commission's order cited both portal and communications evidence. [CCI case release](https://www.cci.gov.in/images/pressrelease/en/press-release1654768719.pdf) | Full tender history, portal audit trails, contemporaneous approvals, and evidence of an agreement. |
| Delhi Weights and Measures collections, CAG Report No. 3 of 2018 | The audit observed a collection-to-deposit mismatch. The synthetic cases extend the reconciliation across POS, books, and settlement and exercise an unsupported refund, a void with a financial movement, and delayed settlement. [CAG report, section 2.3.2](https://www.cag.gov.in/uploads/download_audit_report/2018/Chapter_2_Performance_Audit_of_Report_No_3_of_2018_-_Social%2C_General_and_Economic_Sectors_%28Non-PSU%29_Government_of_Delhi.pdf) | Complete tender activity, actual cash deposits or transaction-level processor records, and signed return or exception records. |
| DGGI Gurugram fake-ITC investigation, September 2021 | The agency reported allegations of invoices issued without underlying supply. The synthetic case reconciles financially but the receiving record shows the goods outstanding on the claim date. [DGGI release](https://www.pib.gov.in/PressReleasePage.aspx?PRID=1755070&lang=2&reg=48), [CBIC Circular 171](https://cbic-gst.gov.in/pdf/Circular-171-03-2022-GST.pdf), [ICAI practitioner's ITC evidence guide](https://cajournal.icai.org/article-details/input-tax-credit-challenges-and-notices-under-section-74-74a-of-cgst-act-2017) | Independently sourced receipt or acceptance records and the filed claim and any correction. |
| SEBI's January 2023 Coffee Day order | The order described subsidiary transfers to a related entity and gaps in board or audit committee approval. The synthetic case exercises a relationship omitted in books, late approval, revoked approval, and a valid prior approval. [SEBI order](https://www.sebi.gov.in/sebi_data/attachdocs/jan-2023/1674623639923.pdf) | Subsidiary bank and ledger records, dated ownership or control records, and the full approval history for each transaction. |

Use the normal triage and case-review workflow after each check. For ambiguous leads, record the specific document that could resolve the working explanation.
