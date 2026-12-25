# Investigate how money or assets could go missing

Start with the business workflow and the decision the user needs to make. A bank entry can match an invoice while the work was billed above the agreed rate, the wrong vehicle received the fuel, or the vendor was selected through a conflict. Look upstream at what created the obligation and downstream at what the business actually received.

**Contents:** [Generate and test hypotheses](#generate-and-test-hypotheses) · [Work from the real formats](#work-from-the-real-formats) · [Prepare and run a document-backed check](#prepare-and-run-a-document-backed-check) · [Learn from investigators' cases](#learn-from-investigators-cases)

## Generate and test hypotheses

```powershell
python "<SKILL_DIR>/scripts/propose_hypotheses.py" --business-model "<case-dir>/working/business-model.json"
python "<SKILL_DIR>/scripts/propose_hypotheses.py" --workflow procurement --workflow billing --workflow operations
python "<SKILL_DIR>/scripts/propose_hypotheses.py" --check-kind unmatched_payment
```

With no filters, the command lists the full [scenario catalog](../references/acfe-fraud-tree.json). It covers sourcing and award, supplier billing and spend, disbursements, payroll, reimbursements, sales and collections, operating use, tax and approval overrides. Each candidate includes a first test and a legitimate explanation. When the supplied records support a native check, use the available route. An empty command list means use a documented manual or external check. The catalog is a starting point. Add a company-specific hypothesis whenever the workflow or evidence suggests one.

Use [optional process reviews](process-reviews.md) to extend a business flow. Check the suggested packs, private mappings, missing records and ordinary explanations before using a specialized test.

### Screen for common leakage first

Use each flow's `common_leakage` list before broad forensic searches. It covers common ways money leaves or fails to come back, including overbilling, undelivered work, duplicate claims or payments, changed beneficiaries, self-approval, unsupported receipts, inflated pay, uncollected takings or credits, unused spend and unauthorized asset use. Use the `first_pass` comparisons to test ordinary explanations for the signals you find. Run deeper hypotheses on material residual differences, repeated breakdowns, contradictory evidence or credible tips. Start time-sensitive checks as soon as the evidence supports them.

When an export has no useful check result, establish what it can see. A payments export can show an actual debit while omitting a paper approval, a reused receipt or a required confirmation that never happened. Add the omitted fields or coverage to the flow's `record_gaps` object, keyed by the record role. The generator returns the applicable `process_questions` and the records to request. This also works when only a process description is available.

Ask the owner to walk through one recent normal item and one exception. Select the questions relevant to the owner's workflow. For example:

- Who can submit a claim, approve it, and release the payment? Show the actual approval trail for a recent claim.
- When a receipt is handwritten or has no date or number, who verifies the supplier or approves the exception? Show a real example.
- How do you stop the same receipt being submitted by two people or claimed after the company paid by card? Show two claims for the same trip or merchant and how they were checked.
- Who compares billed rates with signed terms, confirms delivery and follows up credits? Show a billed line, its acceptance and any correction.

Record owner answers and observed examples distinctly. Keep “the record is not kept,” “we cannot access it,” “the export omits the field,” and “we tested it and found no exception in this scope” distinct. If the required control is absent, report the process gap even when the amount is unknown. Link it to the existing hypothesis and case task with the expected control, observed behavior, business scope, and exact record or decision needed. A single answer does not establish how often the control failed.

1. **Map the money flow.** Identify who creates the obligation, confirms the delivery or entitlement, approves it and receives the funds or goods. Find what those people actually record. Select hypotheses relevant to the company, recent changes, imminent decisions and amounts.
2. **Find an observable signal.** Screen the evidence already in scope. Name a concrete event or cohort before opening a case hypothesis. Record which source or exception can support or disprove it. Use `case_manager.py add-hypothesis` with the question, a plausible ordinary explanation and the records required. Add a task if an unresolved record has an owner or deadline.
3. **Trace the source and test the explanation.** Discover authorized mail, files and business tools. Compare the same company, ID, period, effective terms, currency and unit. Use the actual incumbent process as a comparison and include a valid example. Try another explanation such as a reversal, an approved rate exception, advance, partial delivery or posting lag. Use independent sources when the decision requires them. Preserve every original locator.
4. **Record what changed.** Reproduce material figures and save the check results. Link the hypothesis to its finding, including what you tested and the exact result. Report the amount billed or paid, the discrepancy on the comparable basis, and any verified loss or recovery separately. Update the same incident after new evidence. Continue usable checks while optional joins or unrelated records are pending.

### Start with common explanations

Once you know how the business operates, prepare a short flow map from what the user and their authorized records already establish. Capture the scope being tested, what creates the charge or movement, who is supposed to check it, and which records are available. Separate flows that follow different policies. A repair invoice, fuel card charge and asset lease may all go through the same ledger and still require different comparisons.

```json
{
  "business": "Fleet operator",
  "flows": [
    {
      "id": "branch-a-repairs",
      "workflow": "billing",
      "scope": "Branch A, April repair jobs",
      "process": "Ops issues a job card. The garage invoices by job. Procurement checks the negotiated rate and approving manager confirms completion.",
      "records": {
        "claim_records": "Garage invoice lines",
        "effective_terms": "Signed repair rate schedule",
        "operating_records": "Approved job cards"
      },
      "template_ids": ["B01", "B02"]
    }
  ]
}
```

Use the workflow names returned by the generator. `template_ids` optionally focuses the deeper questions and leaves the first-pass checks available. The record inventory tells the agent where to start. A record reference is a discovery lead until the agent retrieves it and checks the scope. A null reference means the agent should discover that record or continue with the parts it can test. Use native tools, controlled extracts or other authorized tools as the evidence warrants.

1. **Validate the comparison.** Start with overlapping exports, period and posting dates, identity and units. Find whether one real event became two rows or a mapping changed its meaning. Rerun safe corrections in the working copy.
2. **Test normal business explanations.** Check posted credits, fees, taxes, discounts, advances, split settlements and effective amendments. A documented explanation closes the portion it explains. Keep the residual open. Compare a known good job, payout or sale from the same workflow.
3. **Find ordinary control failures.** Compare the agreed process with what happened. Ask where the handoff stopped, who owned the check and whether it repeats. Describe the evidence-backed failure. Use an error or training explanation when the records support it. The same missing approval can result from an unclear handoff or a deliberate override.
4. **Investigate what remains.** Prioritize money still unexplained, repeated failures and independent signals of an override or diverted payment. If an urgent payout or critical operation is at risk, start its time-sensitive check in parallel. Common checks never delay a decision with a documented deadline.

Use `case_manager.py add-hypothesis --common-causes-json "<case-dir>/working/common-causes.json"` with the usual case ID, hypothesis, alternative and evidence arguments. The file is an array of tests. A completed result cites original evidence. A pending result says what is missing. Compare complete populations when available. For a sample, record the actual sample scope and keep conclusions within it.

```json
[
  {
    "cause": "A posted credit cancelled the second charge",
    "scope": "Branch A, April, job JOB-1",
    "outcome": "ruled_out",
    "basis": "The supplier statement and complete April credit register contain no credit for this job.",
    "citations": [{"file": "supplier-statement.csv", "row": 8}, {"file": "credit-register.csv", "row": 24}]
  },
  {
    "cause": "An emergency-rate approval applied",
    "scope": "Branch A, April, job JOB-1",
    "outcome": "needs_evidence",
    "basis": "Ask the maintenance manager for the approved rate exception for JOB-1.",
    "citations": []
  }
]
```

Use `explains` for a supported cause, `ruled_out` when the records rule out the cause within the stated scope, and `needs_evidence` when the test is incomplete. The FinDet Report and companion workbook show these outcomes beside the evidence and scope. A blank export or missing coverage stays open. Keep the company's decision, exposure, correction and pending action in the existing case.

### Check employee claims and incomplete receipts

Run `verify_checks.py treasury-audit --reimbursements <claims.csv>` on approved claims data. Add `--card-txns <card.csv>` when available. A reimbursement input can be screened on its own. Use one row per distinct claim or uniquely identifiable claim line in one declared business scope. Supply `entity_id` when the extract includes multiple entities.

| What the agent can obtain | How to prepare the comparison |
| --- | --- |
| Claim and approval history | Use `claim_id` or `record_id`, stable `employee_id`, `submitted_by` when known, and the actual `approved_by`. Use authoritative identities instead of display names. Same IDs prompt a check of independent approval, shared accounts and approved exceptions. |
| Original attachment | Use `receipt_sha256` from the original bytes or authorized attachment metadata. Record the source locator. Two distinct claims referencing the same digest merit review even when a date or number is absent. |
| Inspected handwritten or printed receipt | Populate `receipt_number`, `receipt_date`, `merchant` and `receipt_format` where actually known. Set `receipt_reviewed` only after inspecting the original. Leave unobserved values blank. A missing column in the claim export cannot establish that an original receipt is undated or unnumbered. |
| Different photographs or incomplete receipt identifiers | Extract a specific trip, job, delivery or comparable event into `receipt_event_ref`. Use the exact merchant, claim amount, currency and employee ID. Two different employees with the same event context and amount merit review. Check the originals and any legitimate allocations or repeated charges. |
| Amounts and dates only | Add `--expense-samples 5` to get repeated amounts, denominators and source rows grouped by available entity, posting month, branch, category and currency. The output describes export rows. Compare fixed allowances, shift patterns and overlapping exports before using it to select receipts or approvals. For deeper review, look for changing concentrations by approver and bunching near the company's actual thresholds. Equal amounts alone leave receipt reuse unresolved. |

For scanned or visually similar originals, use the authorized document workflow to extract event-specific details. Treat an OCR or visual match as a lead and open the cited images before closing a result. Trace claim amounts to distinct actual bank or card debits and account for splits, credits and authorized sharing before stating any overpayment.

In a documented Indian case, the CAG compared handwritten LPG bills with supplier records, employee payments and stock records. The supplier's response and the discrepancies in actual issues gave the investigators something concrete to test. Expense investigations also look at repeat reimbursements and who approved them. [CAG Madhya Pradesh audit, chapter III](https://agmp.cag.gov.in/ag%20gssa/Link%20Material/Audit%20Reports/REPORT_CIVIL/civil-2015-16/CIVIL_2015-16_ENGLISH.pdf) · [ACFE expense reimbursement examination guidance](https://cms.acfe.com/-/media/files/acfe/word-documents/fundamentalsofcomputerandinternetfraud2019_samplechp.pdf)

## Work from the real formats

| Source usually available | What the agent should capture |
| --- | --- |
| Vendor email, invoice attachment, or repair quote | Exact original job, invoice or PO ID, affected item, claimed quantity or rate, attachments and the commercial context. Separate a claim from an approval. |
| Signed contract or amendment in a digital PDF | Page and clause, document date, effective period, unit and tax basis, signed version and any applicable exception. Compare only the text that governs the event. |
| Dispatch email, paper receipt, timecard or independent acceptance | Event or worker ID, device or source owner, timestamp, record of the actual vehicle, work, shift or delivery, and any documented substitution. Ground comparable quantities using the actual records. |
| CRM, ERP, collaboration or help-desk entry | Use the authorized connector or UI to export the relevant records. Save a traceable authorized text snapshot when the tool provides only a view. Record stable record, thread or message IDs and retrieval scope. Screenshots and OCR are leads until their values have been checked against the original. |

For a digital PDF, use `extract_optional.py pdf-extract --input "<pdf>" --out "<extract.json>" --mode lines` to find candidate page and line numbers. Register the original PDF as evidence. For a plain `.eml` file, cite the decoded plain-text body and its one-based line. For `.txt` or `.md`, use one-based physical lines. Keep blanks when counting. For DOCX, HTML-only messages, scanned sources or attachments, use the host's authorized read or supported extraction, identify the particular paragraph, page or message, and save a verified text snapshot or use the established structured review. Label a snapshot as derived from its source and keep the same source owner. A copy is never an independent second source. [Extraction guidance](../references/ocr-and-document-extraction.md)

## Prepare and run a document-backed check

The agent prepares the packet from inspected records. The checker rereads the original cited line, verifies that the exact event and value are there, and keeps original citations in the case. Separate the publisher, vendor, accounts, operations and other genuinely distinct sources according to who produced the evidence. A proof row also needs a document date displayed in the same section. Use `source.date_line` if it is on a different line. Use `--date-format` for the known date convention when needed. The decision date is the case deadline for the question. Numeric comparisons need the same unit and currency basis. If a line contains several figures, establish which column or clause carries the value before mapping it.

**Illustrative repair example.** The original plain-text invoice email contains `Job JOB-1 invoice requests INR 1100 per job.` on body line 1. Independent, approved terms contain `2026-04-08` on line 1 and `Job JOB-1 approved rate INR 850 per job.` on line 2. Register these separately using `case_manager.py add-evidence` and use the returned evidence IDs. Save this pair in the case's working directory.

```json
{
  "observations": [
    {
      "role": "claim",
      "entity_id": "DEMO",
      "incident_type": "repair",
      "incident_id": "JOB-1",
      "scenario": "repair_rate",
      "decision_date": "2026-04-15",
      "currency": "INR",
      "unit": "job",
      "source": {
        "evidence_id": "REPLACE_WITH_INVOICE_EVIDENCE_ID",
        "section": "body",
        "line": 1,
        "excerpt": "Job JOB-1 invoice requests INR 1100 per job.",
        "value_text": "1100"
      }
    },
    {
      "role": "proof",
      "entity_id": "DEMO",
      "incident_type": "repair",
      "incident_id": "JOB-1",
      "scenario": "repair_rate",
      "proof_date": "2026-04-08",
      "currency": "INR",
      "unit": "job",
      "source": {
        "evidence_id": "REPLACE_WITH_TERMS_EVIDENCE_ID",
        "line": 2,
        "date_line": 1,
        "excerpt": "Job JOB-1 approved rate INR 850 per job.",
        "value_text": "850"
      }
    }
  ]
}
```

```powershell
python "<SKILL_DIR>/scripts/verify_checks.py" operational-review --evidence-packet "<case-dir>/working/evidence-packet.json" --as-of-date 2026-04-10 --case-dir "<case-dir>" --out "working/operations.json"
python "<SKILL_DIR>/scripts/triage.py" --input "<case-dir>/working/operations.json" --case-dir "<case-dir>"
```

Expected result, subject to verifying the rate applies, is a **₹250 difference per job**. Use the invoice and agreed rate to request a correction before release, or a credit if already paid. A confirmed total requires the supported quantity and any applicable adjustments. A bad excerpt, conflicting claims or missing independent proof leaves only the affected question open. For approval, eligibility and conflict declarations, read the complete signed record and use the existing structured approval workflow. The exact-value packet handles cited facts. The agent verifies what the source means, who produced it, and whether the terms and population are comparable.

Link the finding to its case hypothesis, generate the FinDet Report and run `review_report.py --strict-evidence`. If evidence tasks remain, show the outstanding action and use the existing interim checkpoint. See the [full proof and reporting workflow](monthly-founder-review.md#prove-the-result-and-finish-the-work).

## Learn from investigators' cases

- **Occupational fraud.** Use ACFE’s classification to check that the business review covers billing, payroll, reimbursements, payment tampering, cash handling and noncash theft. Use its surveyed cases to generate questions for the company. [ACFE Report to the Nations](https://www.acfe.com/about-the-acfe/newsroom-for-media/press-releases/press-release-detail?s=report-to-the-)
- **Procurement.** Look across requirement, bid, award, amendment, delivery and acceptance. A shared bidder submission record or high invoice-to-award value can justify a closer look. Check eligibility, approvals and legitimate shared services before drawing conclusions. [Open Contracting Partnership red flags guide](https://www.open-contracting.org/resources/red-flags-in-public-procurement-a-guide-to-using-data-to-detect-and-mitigate-risks/) · [World Bank investigator handbook](https://documents.worldbank.org/curated/en/309511468156866119/pdf/877290PUB0Frau00Box382147B00PUBLIC0.pdf)
- **Real wages and attendance.** The Uttarakhand CAG report describes different attendance totals recorded on different copies of the same muster roll. For a private business, test versions of contractor attendance or timesheets against the approved payroll inputs and actual transfers. Multiple claims within one audit PDF share a source. [CAG Uttarakhand MGNAREGS audit, chapter 5](https://cag.gov.in/webroot/uploads/download_audit_report/2025/Report-No.-6-of-2025_PA-on-MGNAREGS_UK_English_signed-21-11-2025-069b03389eefe86.70319852.pdf)
- **Real delivery and deductions.** India's CAG procurement appendix includes PO, invoice, payment-order and assessed delay-damage fields. Trace one cited row back to its acceptance, contractual waiver or effective terms, and cash movement. A CAG assessment and a bank recovery answer different questions. [CAG equipment audit appendix, Appendix 3.1.5](https://cag.gov.in/uploads/download_audit_report/2021/Appendices-061c346eff3a564.19097627.pdf)
- **Payroll and expense leakage in one business.** A US lumber-company case involved unauthorized pay and hours, plus questionable expenses. A private-business checklist can compare HR rate authority, attendance, payroll evidence and bank records independently and check adjacent reimbursement accounts for related exceptions. [US DOJ case announcement](https://www.justice.gov/usao-or/pr/former-oregon-lumber-company-bookkeeper-pleads-guilty-embezzling-nearly-1-million)
