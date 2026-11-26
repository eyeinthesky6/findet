# FinDet — Financial Detective

**Follow the money. Find what doesn't add up.**

FinDet is an India-first investigation skill for founders, finance teams and chartered accountants. It checks the financial exports you supply, shows the source rows behind its findings, and saves a case you can resume. Use it for bank and vendor reconciliation, GST and TDS screening, pre-audit review, and cash runway. The financial checks run locally. Your agent may use a cloud model to interpret excerpts.

The repository includes six synthetic investigation cases and a record of Indian bank, Tally and GST format pilots. See the [evaluation results](docs/EVALUATION-RESULTS.md) and [format pilots](docs/REAL-WORLD-PILOT-AND-LESSONS.md) for the evidence behind those claims. Core checks support currency separation. India-specific tax screens require practitioner review.

---

## Get started

### 1. Install once

With access to the repository and Python 3.11, 3.12, or 3.13, run the installer before setting `FINDET_WORKSPACE` for an investigation.

```powershell
git clone https://github.com/eyeinthesky6/findet.git
cd findet
python -B scripts/install_skill.py --target codex --copy
```
The installer checks the copy in `~/.agents/skills/findet`. For Claude Code, use `--target claude`. Optional flags add document readers (`--with-doc-libs`), large-file tools (`--with-scale-libs`), or trial OCR (`--with-ocr-trial`).

On a Mac, run the same commands in Terminal and use `python3` for the installer. The Apple Silicon smoke test covered macOS 15, Python 3.12, and trial OCR. Use Python 3.12 for the current trial OCR packages.

For a versioned local release, see [install, update and rollback from a package](docs/INSTALL-SKILL-PACKAGE.md). From the repository root, `python -B -m tools.build_skill_release --version 1.0.0-rc.3 --ref main` builds the archive and SHA-256 checksum in `dist/`. Select a new version when the package contents change.

### 2. Try it with sample data

From the repository folder, create a two-row synthetic invoice export and run the duplicate check.

```powershell
$sampleFile = Join-Path ([IO.Path]::GetTempPath()) ("findet-demo-{0}.csv" -f [guid]::NewGuid())
@'
invoice_id,invoice_no,vendor_id,date,amount,currency
INV-001,BILL-123,V-001,2026-04-02,1000.00,INR
INV-002,BILL-123,V-001,2026-04-02,1000.00,INR
'@ | Set-Content -LiteralPath $sampleFile -Encoding utf8
python -B scripts/verify_checks.py duplicates --input $sampleFile --default-currency INR
```

Expect one finding citing rows 2 and 3 and an excess invoice entry of INR 1,000. Payment status requires a payment record.

### 3. Use FinDet with your records

In Codex, type `$findet` and select FinDet from the skill picker. The CLI and IDE extension also support `/skills`. If an installed skill does not appear, restart Codex and reopen the project. A copy install uses its own scripts and instructions. Run the installer again to update an existing copy.

FinDet can reuse company settings across months. Its case taskboard tracks recorded requests, and `check-gaps` shows open tasks and evidence that still needs inspection.

- **Monthly GST & bank check (Indian SMB / CA):**
  > *"Use FinDet to reconcile `C:\exports\purchase_register.xlsx` with `C:\exports\GSTR2B_Apr2026.json`, match `C:\exports\bank.csv` against vendor bills accounting for 1%/2%/10% TDS, and save our company setup in `C:\private\findet-profiles\acme`."*
- **Founder monthly burn, Razorpay & ageing review:**
  > *"Use FinDet to check our May burn and vendor spend spikes, verify Razorpay payouts (2.36% fee), list receivables overdue >60 days, and flag any cash vouchers over ₹10,000."*
- **Custom team expense policy:**
  > *"Use FinDet to flag any field rep claiming over ₹1,500/day in travel or submitting Sunday fuel claims in `C:\exports\reimbursements.xlsx`, and save that rule for next month."*
- **Deep forensic investigation:**
  > *"Use FinDet to investigate suspected vendor leakage in `C:\private\audit-2026`. Check goods receipts, build hypotheses with innocent alternatives, preserve exact citations, and save the case report in `C:\private\findet-cases`."*

**Privacy & cloud-model disclosure:** FinDet keeps original files strictly read-only on disk, stores case state and company profiles outside Git and cloud-synced folders, and sends zero telemetry. When run inside a cloud-hosted Claude or Codex session, excerpts you authorize the agent to inspect may still be sent to your configured model provider.

---

## What Works Well vs. What FinDet Does Not Replace

| Use Case | Supported Today? | How FinDet Handles It |
| --- | --- | --- |
| **GSTR-2B vs. Purchase Register (ITC reconciliation)** | **Yes** | Reads native GST Portal `.json`, **official multi-sheet GSTR-2B `.xlsx`** (`B2B`, `B2BA`, `CDNR`, `CDNRA`, skipping `Read me`/stacked headers), or flat Excel/CSV; validates **GSTN Mod-36 check digits** (`--skip-gstin-checksum` for mocks), screens **CGST Sec 17(5) blocked credits** (`--no-blocked-credit-screen`), checks **CGST Rule 37 180-day unpaid ITC** when `--payments` is supplied (filtering RCM first-proviso & on-account/TDS settlements), aggregates multi-rate invoices, detects IGST/CGST/SGST tax-head swaps, flags `itcavl=N`, applies ₹1 rounding tolerance, and builds a vendor follow-up workbook sheet. |
| **Bank / Tally / Razorpay matching (with TDS & PG fees)** | **Yes** | Handles HDFC/SBI/ICICI `.csv`/`.xls`/`.xlsx`/`.xlsb`/`.pdf` (including `--pdf-password`, `Type=DR/CR`, lakh commas, `/-` notation), matches exact, split settlements, net-of-TDS (`1%`, `2%`, `10%`), and net-of-PG-fee (`2.36%`) payouts. |
| **Virtual CFO 13-week rolling cash flow, runway & Sec 40A(3)/43B(h)** | **Yes** | `cfo-cashflow` computes historical net burn/runway (`short_cash_runway`) and a 13-week scheduled AR/AP forecast (`projected_cash_crunch`, keeping overdue AR out of immediate collection assumptions); `spend-summary` summarizes vendor spikes, Micro/Small MSME Section 43B(h) ageing (filtering `medium`/`large`/`trader` rows into lookalikes), and Sec 40A(3) cash flags (respecting the ₹35,000 GTA goods-carriage limit). |
| **Custom business rules & cross-month memory** | **Yes** | Company profiles remember messy CSV/XLSX presets, currency/thresholds, approved `benign_exceptions` (`triage.py --profile-dir`), and declarative JSON rule recipes (`verify_checks.py custom-rules --profile-dir`). |
| **Pre-audit, GL journals, SoD & 2024–2026 forensic fraud investigations** | **Yes (P2P, O2C, Payroll, GL)** | Checks BEC lookalike vendors (token-sorted multi-word similarity, blocking interstate same-PAN pairs), vendor RBI IFSC & vendor-employee bank/contact/PAN overlaps, Segregation of Duties (`self_approved_transaction_sod`), >30d backdated postings (`backdated_entry_anomaly`), ghost payroll, unbacked round sums, rapid onboarding / dormant spikes, round-trip flows, rolling 30d weekend clusters, First-Digit & `N>=300` First-Two-Digits Benford deviations (with range/floor-truncation guards), GL manual journal imbalance & period-end spikes (`--journals`), line math, PO/GRN overbilling, and tamper hashing. |
| **Legacy spreadsheets, `.xlsb`, & PDFs without manual conversion** | **Yes** | Magic-byte auto-detection reads `.ods`, HTML-`.xls`, Excel 2003 XML `.xls`, `.xlsm` (including `date1904`), binary BIFF `.xls` (`xlrd`), `.xlsb` & `>= 2 MB` Excel acceleration (`python-calamine`), and digital `.pdf` (`pdfplumber` with `--pdf-password` or `FINDET_PDF_PASSWORD`); blocks XXE/zip-bombs, surfaces `conversion_notice` and exact save `locations`, exports Excel 2007+ compatible `.xlsx` (`xl/styles.xml`), and fails fast on scanned (`[SCANNED_PDF_UNSUPPORTED]`) PDFs unless the user opts in to `--ocr-trial`. |
| **Bookkeeping entry, GSTR-3B/TDS portal filing, or statutory CA sign-off** | **No** | Read-only screening and investigation layer; your CA / Tally / Zoho Books remains the system of record and statutory filer. |
| **Large tabular exports** | **Optional profiling and slicing** | At 25,000 rows, intake suggests local DuckDB profiling and SQL slicing before running the relevant checks. The scale pack also enables faster fuzzy matching. End-to-end capacity depends on the checks, file formats and machine. |
| **Scanned PDFs without opt-in OCR** | **Limited** | Rejects scanned PDFs by default (`SCANNED_PDF_UNSUPPORTED`) until native CSV/XLSX is exported, `--with-ocr-trial` is explicitly authorized (`[TRIAL_OCR]`), or an external OCR-VLM is approved (`references/ocr-and-document-extraction.md`). |

---

## Where case files live

Use the user's chosen private workspace if the host grants write access. Otherwise use the host's private writable workspace. For CLI runs, set `FINDET_WORKSPACE` to its absolute path. The default case folder is `<workspace>/findet-cases/<case-id>`. A user-selected `--case-dir` inside the workspace takes precedence. With no setting, `init` uses the current directory as the base for its default case path, subject to the private-directory check.

| Files | Location |
| --- | --- |
| Case manifest, hypotheses, journal and taskboard | Case folder |
| Working exports, snapshots, drafts, and check output | `<case-dir>/working/` |
| Markdown, Excel, and requested diagnostics | `<case-dir>/reports/` |
| Reusable company profiles | `<workspace>/findet-profiles/` |

Case-relative `--out` paths resolve from the case folder, and all case outputs must stay inside it. Original sources may be in other read-authorized locations. Run `python -B` in workspace-bound agent sessions to keep Python import caches out of the installation directory.

## Direct CLI Reference (Optional)

```powershell
# Inspect headers/encoding/date hints and merge monthly exports or reuse saved presets
python scripts/map_table.py inspect --input bank_mar.csv
python scripts/map_table.py map --input jan.csv --input feb.csv --input mar.csv --profile-dir C:\private\findet-profiles\acme --preset hdfc-bank --out working\bank.csv

# Run Indian SMB / audit checks (bounded stdout + full --out JSON)
python scripts/verify_checks.py gst-itc --books working\purchases.csv --gstr2b gstr2b.json --payments working\bank.csv --as-of-date 2026-08-15 --out working\gst.json --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py cfo-cashflow --input working\bank.csv --open-invoices working\ar_ap.csv --cash-balance 1250000 --as-of-date 2026-06-01 --default-currency INR --out working\cfo.json --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py match --invoices working\bills.csv --payments working\bank.csv --deduction-rates 0.01,0.02,0.10,0.0236 --default-currency INR --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py spend-summary --input working\bank.csv --open-invoices working\ar.csv --cash-daily-limit 10000 --default-currency INR --max-stdout-findings 10 --out working\ops.json --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py custom-rules --input working\claims.csv --recipe C:\private\findet-profiles\acme\recipes\travel_cap.json --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py forensics --payments working\bank.csv --vendors working\vendors.csv --employees working\employees.csv --inflows working\inflows.csv --journals working\journals.csv --default-currency INR --out working\forensics.json --case-dir C:\private\findet-cases\apr26

# Verify zero dropped tasks or uninspected files, generate reports, and validate numbers before presenting
python scripts/case_manager.py check-gaps --case-dir C:\private\findet-cases\apr26 --json
python scripts/case_manager.py report --case-dir C:\private\findet-cases\apr26 --xlsx
python scripts/review_report.py --case-dir C:\private\findet-cases\apr26 --json

# Run the stdlib tests and six-case blinded synthetic evaluation
python -m unittest discover -s tests -v
python eval/run_blind_eval.py --seed 20261123
```

CI exercises case recovery on Windows. The optional dependency jobs resolve the Excel, PDF, OCR, and large-ledger packages with Python 3.12 on each runner. To repeat a scan, put OSV Scanner v2 on your path and run `python tools/run_osv_scan.py --require-osv --resolve` with Python 3.12.

For mutation testing, use a disposable checkout on Linux or WSL and install `mutmut==3.8.1` and `pytest` in a virtual environment:

```bash
mutmut run --max-children 4 '*assess_payout*' '*check_invoice_payment_matching*' '*is_amount_grounded*'
mutmut results --all true
```

## Documentation
- [Skill entrypoint](SKILL.md)
- [Product charter](docs/PRODUCT.md)
- [Architecture](docs/ARCHITECTURE.md)
- [User pain research & anti-gap memory](docs/USER-RESEARCH-AND-MEMORY.md)
- [Build order & gates](docs/ROADMAP.md)
- [V1.6 optional modules & research blueprint](docs/V1.6-OPTIONAL-MODULES-ROADMAP.md)
- [Decisions & ADR-013](docs/DECISIONS.md)
- [CLI routing guide](references/cli-routing.md)
- [India-first statutory guardrails](references/india-statutory-guardrails.md) ([JSON schema](references/india-statutory-guardrails.json))
- [ICAI FAIS / SA 240 standards alignment (JSON)](references/icai-fais-sa240.json)
- [ACFE Fraud Tree -> FinDet check mapping (JSON)](references/acfe-fraud-tree.json)
- [Collect connected evidence and research company risks](playbooks/connected-evidence-and-public-research.md)
- [Mark Nigrini Benford conformity bands (JSON)](references/nigrini-benford-bands.json)
- [OCR, `.xlsb`, & document extraction strategy](references/ocr-and-document-extraction.md)
- [High-volume SMB scale & optional tools (`duckdb` + `rapidfuzz`)](references/scale-and-optional-tools.md)
- [Fraud patterns & false-positive guardrails](references/fraud-patterns-and-false-positives.md)
- [Blind evaluation results](docs/EVALUATION-RESULTS.md)
- [Fraud stress-test coverage and gaps](docs/FRAUD-STRESS-TEST-COVERAGE.md)
- [Real-world pilot results & lessons](docs/REAL-WORLD-PILOT-AND-LESSONS.md)
- [OSS evaluation results](docs/OSS-EVALUATION-RESULTS.md)
- Playbooks: [vendor payments](playbooks/vendor-payments.md), [revenue & receivables](playbooks/revenue-receivables.md), [GSTR-2B ITC](playbooks/gst-itc-reconciliation.md), [monthly founder review](playbooks/monthly-founder-review.md), [CFO 13-week cash flow & runway](playbooks/cfo-cashflow-runway.md), [general triage](playbooks/general-leakage-triage.md)

No financial records, customer data, credentials or case files belong in this repository.
