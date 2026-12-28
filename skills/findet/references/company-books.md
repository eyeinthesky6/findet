# When a company has no books or register

First inspect authorized finished work, including the owner's spreadsheets, accounting exports, statements, prior working papers and adviser records. Keep that system as the source of truth. Read [source and comparison checks](department-analysis.md). A missing file in the current folder is an access gap.

**Ask before creating any lasting register, accounts, cash plan or strategy file.** Ask once for the material missing items, in business terms. For example, “Do you or your accountant already keep a sales register, perhaps in another spreadsheet? If it doesn't exist, would you like me to start one in your finance folder?” Acknowledge prior answers. If it exists, use its location or ask for an export. If uncertain or no response, keep it open. Continue independent checks. Private investigation notes may be saved under existing authority. Do not quietly promote an investigation extract to the owner's books.

When the owner confirms absence and requests creation, agree the folder, person responsible, period, accounting basis and currency. Record the actual owner instruction and location in company memory. Create an owner-controlled file at the approved destination. Register its location and purpose with the company's resources. Keep dated versions and a change record. On the next visit look for the live version before starting another. Avoid transient case paths for the live book. Keep a separate private reference to the reviewed version.

## Which tool suits this owner?

- If the business already uses Excel, Tally or another system, reconcile existing exports. Avoid a second ledger.
- For a small business working in spreadsheets, offer the FinDet starter workbook below. It needs the optional MIT [openpyxl](https://pypi.org/project/openpyxl/) package for generation and rechecking. The workbook is a local Excel format with no macros. The owner may use a compatible spreadsheet application. Test recalculation there first.
- For a US sole trader who needs an income and expense tracker, [Kanto Bookkeeping Lite](https://github.com/kanto-labs/free-spreadsheet-templates/tree/main/bookkeeping-lite-us) is a separate spreadsheet option. Review its sample rows, capacity, currency and tax assumptions before use. It is a single-entry template and has not been validated here.
- If the owner wants an established offline bookkeeping application, show [GnuCash](https://www.gnucash.org/) and [Frappe Books](https://frappe.io/books). Confirm platform, current features, local reporting needs and migration with the accountant. Keep their books there and investigate exports with FinDet. Neither is bundled. Never download, set up, post or migrate without the relevant authority.

## Extract once and preserve the evidence

Have the agent inspect the document and define the fields. Use existing [file readers](cli-routing.md) to extract exact rows or page text. For a PDF select the digital reader first. For scans, request the approved local OCR or native visual route. Check the page image for confusing characters, tax components, currencies, dates, signs, totals and material identifiers. For spreadsheets check hidden rows, duplicated headings, formula caches and sheet coverage. For an unsupported or partial file, record which pages or rows are unreadable. Do not replace a missing amount with zero.

With explicit authority to create a new register use `company_books.py stage --file <staging.json> --records <originals> --out Finance/Review.xlsx`. Supply `owner` as in the example below, `company` and `files` as an explicit list of original names instead of `book`. This is a separate decision from establishing company accounts. Review PDF lines, Word main-body blocks and raw text lines with their locations. Review unsupported files and skipped pages manually. The agent fills the proposed fields on a working copy using the inspected business meaning. No inferred posting is created. Preserve file, hash, page or worksheet, row, raw text, proposed fields, confidence, exception, independent check and reviewer. One line can require several postings. Reconcile row counts and source totals before proposing account allocations. Keep duplicates, unclear transfers, loans, deposits and disputed classifications outside the journal until resolved. For each proposed entry confirm both sides, entity, accounting basis and evidence. Use an approved chart, original opening balances and confirmed mappings. Never infer revenue from a bank credit alone.

## Start a small double-entry workbook

Use only after the owner confirms that the books are absent and wants this workbook. Put the plan in private storage and set FINDET_WORKSPACE to the approved company location. Run `company_books.py create --file <plan.json> --records <originals> --out Finance/Books.xlsx`. The confirmation fields are an audit declaration by the agent. They cannot authenticate the owner. A missing library requires separate setup approval. An example plan follows. Replace every value including the file fingerprint.

```json
{
  "owner":{"confirmed_missing":true,"approved_creation":true,"confirmation_ref":"Owner's dated instruction and private locator"},
  "book":{"company":"Example Works","currency":"INR",
    "accounts":{"Bank":"Cash","Trade receivables":"Asset","Owner capital":"Equity","Services":"Income","Rent":"Expense","Suppliers":"Liability"},
    "sources":{"invoice.pdf":"replace with verified original SHA-256"},
    "journal":[
      {"date":"2026-10-01","ref":"INV-01","account":"Trade receivables","debit":"500.00","credit":"0","file":"invoice.pdf","locator":"page 1","memo":"Approved service invoice"},
      {"date":"2026-10-01","ref":"INV-01","account":"Services","debit":"0","credit":"500.00","file":"invoice.pdf","locator":"page 1","memo":"Approved service invoice"}
    ]}
}
```

Inspect the saved workbook and run `company_books.py check --file <book.xlsx> --records <originals>`. Check recalculation in the owner's spreadsheet program. Review shows cumulative amounts across the journal. It does not determine accounting periods or validate opening balances. Balances shows account debits, credits and net movement. Enter the confirmed unrestricted starting cash and dated assumptions for 13 rows in Cash plan. Leave unknowns blank. Record alternatives, owners, deadlines and subsequent measurements in Actions. The evidence index binds original names to their SHA-256 digests.

For a later period, retain the original, edit a dated copy of the live book with permission, extend the journal and copy down the difference formula, extend filters, add new source fingerprints, reconcile and run the check again. Check every manual correction against its original. This command recalculates journal arithmetic from literal inputs. It does not verify that a source actually says what the journal claims, check Excel formulas or reconcile a bank statement by itself. No approvals, system postings, filings, tax determinations or statutory financial statements are produced. Keep different entities and currencies separate. The starter is limited to 500 accounts and 20,000 journal lines. Move to an appropriate ledger system before exceeding its scope.
