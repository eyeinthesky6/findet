# FinDet — Financial Detective

**Follow the money. Find what doesn't add up.**

FinDet is an **India-first, India-validated**, local-first AI skill for startup founders, finance teams, and CAs to run quick monthly finance checks, GST/TDS/payment-gateway reconciliations, pre-audit reviews, and deep forensic investigations on their own files—without uploading books to a new cloud app, creating accounts, or learning CLI commands. *(Validated for India across GST, TDS, MSME, ICAI FAIS/SA 240, and Indian banks/ERPs; currency-agnostic core checks also work for overseas subsidiaries, foreign-currency vendor bills, SWIFT/wire/ACH, Stripe, QuickBooks/Xero CSV/XLSX exports—kept unvalidated outside India while preventing foreign tax/regulatory logic from contaminating Indian checks.)*

**Status:** V1.5.3 (`findet-v1.5.0` core) validated across **6 kind-aligned blinded synthetic benchmarks** (`0` lookalike FPs, `0` `kind_mismatches`, `100%` verifiable recall), **`54 / 54` unit tests** (including XXE/zip-bomb XML safety, Windows NTFS junction install safety, Mod-36 GSTIN & GSTIN↔PAN consistency / CGST Sec 17(5) / Sec 16(4) Nov-30 cutoff / Rule 37 & Rule 37A unfiled 3B / RCM self-invoice exclusion & probable typo match / Sec 40A(3) ₹35k GTA / MSME Sec 43B(h) Micro-Small scope, 13-week CFO cash flow w/ safety buffer & AR stress tests, cross-vendor duplicates & excess credit notes, SoD/backdating/IFSC/bank-change SoD/GL journal keywords & reversing entries/`N>=300` 2-digit Benford, V1.5.3 spirit-vs-letter forensic checks & cross-signal correlation, cross-border FX/ACH isolation, `.xlsb` `python-calamine`, opt-in `--ocr-trial`, optional `duckdb`/`rapidfuzz` scale pack & `>= 25k`-row `scale_advisory` mocks, JSON reference-to-code parity checks, **mandatory pre-presentation number/report validation gate (`scripts/review_report.py`)**, codebase math/logic audit regression coverage (`TestCodebaseMathLogicAuditFixes`), and a 5,000-row scaling smoke test), AND **20+ real/open Indian format datasets** outside the repository (HDFC/UPI/NEFT CSV & HTML-`.xls`, `DR/CR` `.csv`, digital/scanned/password-locked bank PDFs, Tally binary `.xls` & GST `.pdf`, Flipkart tax invoice `.pdf`, official multi-tab GSTR-2B & Rekvia `.xlsx`, ReconX Razorpay, SAP INR P2P, and `.ods`/XML-`.xls`). Pure Python 3.9+ stdlib core, with optional `--with-doc-libs` (`xlrd`, `pdfplumber`, `python-calamine`), `--with-scale-libs` (`duckdb`, `rapidfuzz` for high-volume SMBs), and opt-in `--with-ocr-trial` (`requirements-ocr-trial.txt`). *(Optional V1.6 controller, statutory cross-filing, adaptive FP&A & AR modules are deferred in [`docs/V1.6-OPTIONAL-MODULES-ROADMAP.md`](docs/V1.6-OPTIONAL-MODULES-ROADMAP.md).)*

---

## Start in 2 Minutes (For Founders & Small Teams)

### 1. Install once
```powershell
git clone https://github.com/eyeinthesky6/findet.git
cd findet
python scripts/install_skill.py                  # stdlib core (.csv, .xlsx/.xlsm, .ods, html/xml .xls, .json)
python scripts/install_skill.py --with-doc-libs  # also enable binary .xls (xlrd), digital .pdf (pdfplumber), and .xlsb/fast Excel (python-calamine)
python scripts/install_skill.py --with-scale-libs # optional SMB high-volume SQL (duckdb) + fast fuzzy matching (rapidfuzz)
# Optional experimental local CPU OCR for simple scanned PDFs (ask user permission first):
# python scripts/install_skill.py --with-ocr-trial
```
Installs FinDet into Claude Code (`~/.claude/skills/findet`) and/or OpenAI Codex (`~/.agents/skills/findet`), reports `document_format_readiness` and `default_save_locations` (`~/findet-cases` and `~/findet-profiles`), and verifies all tools.

### 2. Just talk to your agent in plain English
FinDet remembers your company setup across months (`profile_manager.py`), tracks every question you ask so nothing gets dropped (`check-gaps`), and adapts depth automatically:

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
| **High-volume SMB exports (`25k–500k+` rows, multi-month D2C/Razorpay/Tally)** | **Yes (Optional)** | `map_table.py inspect` emits `scale_advisory` at `>= 25,000` rows; installing MIT-licensed `--with-scale-libs` enables immediate `rapidfuzz` fuzzy acceleration inside `finmath` plus read-only `extract_optional.py duckdb-profile` & `duckdb-query` for fast SQL slicing/joins before deterministic `verify_checks.py` checks. |
| **Scanned PDFs without opt-in OCR** | **Limited** | Rejects scanned PDFs by default (`SCANNED_PDF_UNSUPPORTED`) until native CSV/XLSX is exported, `--with-ocr-trial` is explicitly authorized (`[TRIAL_OCR]`), or an external OCR-VLM is approved (`references/ocr-and-document-extraction.md`). |

---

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

# Run 54 unit tests and 6-case blinded synthetic evaluation
python -m unittest discover -s tests -v
python eval/run_blind_eval.py --seed 20261123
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
- [Mark Nigrini Benford conformity bands (JSON)](references/nigrini-benford-bands.json)
- [OCR, `.xlsb`, & document extraction strategy](references/ocr-and-document-extraction.md)
- [High-volume SMB scale & optional tools (`duckdb` + `rapidfuzz`)](references/scale-and-optional-tools.md)
- [Fraud patterns & false-positive guardrails](references/fraud-patterns-and-false-positives.md)
- [Blind evaluation results](docs/EVALUATION-RESULTS.md)
- [Real-world pilot results & lessons](docs/REAL-WORLD-PILOT-AND-LESSONS.md)
- [OSS evaluation results](docs/OSS-EVALUATION-RESULTS.md)
- Playbooks: [vendor payments](playbooks/vendor-payments.md), [revenue & receivables](playbooks/revenue-receivables.md), [GSTR-2B ITC](playbooks/gst-itc-reconciliation.md), [monthly founder review](playbooks/monthly-founder-review.md), [CFO 13-week cash flow & runway](playbooks/cfo-cashflow-runway.md), [general triage](playbooks/general-leakage-triage.md)

No financial records, customer data, credentials or case files belong in this repository.
