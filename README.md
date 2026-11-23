# FinDet — Financial Detective

**Follow the money. Find what doesn't add up.**

FinDet is an **India-first**, local-first AI skill for startup founders, small finance teams, and CAs to run quick monthly finance checks, GST/TDS/payment-gateway reconciliations, pre-audit reviews, and deep forensic investigations on their own files—without uploading books to a new cloud app, creating accounts, or learning CLI commands. *(Built on a currency-agnostic core so additional countries can be added cleanly later.)*

**Status:** V1.4 (`findet-v1.4.0`) validated across **6 kind-aligned blinded synthetic benchmarks** (`0` lookalike FPs, `0` `kind_mismatches`), **`25 / 25` unit tests** (including XXE/zip-bomb XML safety, Windows NTFS junction install safety, MSME Sec 43B(h) `--ageing-basis`, end-to-end `--profile-dir` exceptions/checks/triage integration, and a 5,000-row scaling smoke test), AND **20+ real/open Indian format datasets** outside the repository (HDFC/UPI/NEFT CSV & HTML-`.xls`, `DR/CR` `.csv`, digital/scanned/password-locked bank PDFs, Tally binary `.xls` & GST `.pdf`, Flipkart tax invoice `.pdf`, official multi-tab GSTR-2B & Rekvia `.xlsx`, ReconX Razorpay, SAP INR P2P, and `.ods`/XML-`.xls`). Pure Python 3.9+ stdlib core, with optional `--with-doc-libs` (`xlrd`, `pdfplumber`) for legacy binary `.xls` and digital `.pdf`.

---

## Start in 2 Minutes (For Founders & Small Teams)

### 1. Install once
```powershell
git clone https://github.com/eyeinthesky6/findet.git
cd findet
python scripts/install_skill.py            # stdlib core (.csv, .xlsx/.xlsm, .ods, html/xml .xls, .json)
python scripts/install_skill.py --with-doc-libs  # also enable binary .xls (xlrd) & digital .pdf (pdfplumber)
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
| **GSTR-2B vs. Purchase Register (ITC reconciliation)** | **Yes** | Reads native GST Portal `.json`, **official multi-sheet GSTR-2B `.xlsx`** (`B2B`, `B2BA`, `CDNR`, `CDNRA`, skipping `Read me`/stacked headers), or flat Excel/CSV, aggregates multi-rate invoices, detects IGST vs. CGST/SGST tax-head swaps, flags `itcavl=N` / RCM / unbooked credit notes, applies ₹1 rounding tolerance, and builds a vendor follow-up workbook sheet. |
| **Bank / Tally / Razorpay matching (with TDS & PG fees)** | **Yes** | Handles HDFC/SBI/ICICI `.csv`/`.xls`/`.xlsx`/`.pdf` (including `--pdf-password`, `Type=DR/CR`, lakh commas, `/-` notation), matches exact, split settlements, net-of-TDS (`1%`, `2%`, `10%`), and net-of-PG-fee (`2.36%`) payouts. |
| **Founder monthly burn, MSME ageing & Section 40A(3) cash screen** | **Yes** | Monthly net spend totals (credit-adjusted), >30% vendor spikes across any month, `current / 1–30 / 31–60 / 61–90 / 90+` ageing buckets (supporting MSME Section 43B(h) `--overdue-alert-days 45 --ageing-basis invoice_date`), and >₹10,000/day cash flags for CA review. |
| **Custom business rules & cross-month memory** | **Yes** | Company profiles remember messy CSV/XLSX presets, currency/thresholds, approved `benign_exceptions` (`triage.py --profile-dir`), and declarative JSON rule recipes (`verify_checks.py custom-rules --profile-dir`). |
| **Pre-audit & 2024–2026 forensic fraud investigations** | **Yes (P2P, O2C, Payroll)** | Checks BEC lookalike vendors (blocking & filtering branch/interstate same-PAN pairs), vendor-employee bank/contact/**10-char PAN (direct or inside 15-char GSTIN)** overlap, ghost payroll, unbacked round sums, rapid onboarding / dormant spikes, round-trip flows, rolling 30d weekend clusters, Benford deviations (with `p95/p05` range, floor-truncation & deficit guards), line math, PO/GRN overbilling, and tamper hashing. |
| **Legacy spreadsheets & digital PDFs without manual conversion** | **Yes** | Magic-byte auto-detection reads `.ods`, HTML-`.xls`, Excel 2003 XML `.xls`, `.xlsm` (including `date1904`), binary BIFF `.xls` (`xlrd`), and digital `.pdf` (`pdfplumber` with `--pdf-password` or `FINDET_PDF_PASSWORD`); blocks XXE/zip-bombs, surfaces `conversion_notice` and exact save `locations`, exports Excel 2007+ compatible `.xlsx` (`xl/styles.xml`), and fails fast on scanned (`[SCANNED_PDF_UNSUPPORTED]`) or locked (`[PASSWORD_PROTECTED_PDF]`) PDFs. |
| **Bookkeeping entry, GSTR-3B/TDS portal filing, or statutory CA sign-off** | **No** | Read-only screening and investigation layer; your CA / Tally / Zoho Books remains the system of record and statutory filer. |
| **Scanned image PDFs without text or >100k-row ERPs** | **Limited** | Stops with `SCANNED_PDF_UNSUPPORTED` until OCR'd or exported; optional OSS/SQL scale wrappers remain deferred until pilot gaps require them. |

---

## Direct CLI Reference (Optional)

```powershell
# Inspect headers/encoding/date hints and merge monthly exports or reuse saved presets
python scripts/map_table.py inspect --input bank_mar.csv
python scripts/map_table.py map --input jan.csv --input feb.csv --input mar.csv --profile-dir C:\private\findet-profiles\acme --preset hdfc-bank --out working\bank.csv

# Run Indian SMB / audit checks (bounded stdout + full --out JSON)
python scripts/verify_checks.py gst-itc --books working\purchases.csv --gstr2b gstr2b.json --out working\gst.json --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py match --invoices working\bills.csv --payments working\bank.csv --deduction-rates 0.01,0.02,0.10,0.0236 --default-currency INR --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py spend-summary --input working\bank.csv --open-invoices working\ar.csv --cash-daily-limit 10000 --default-currency INR --max-stdout-findings 10 --out working\ops.json --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py custom-rules --input working\claims.csv --recipe C:\private\findet-profiles\acme\recipes\travel_cap.json --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py forensics --payments working\bank.csv --vendors working\vendors.csv --employees working\employees.csv --inflows working\inflows.csv --default-currency INR --out working\forensics.json --case-dir C:\private\findet-cases\apr26

# Verify zero dropped tasks or uninspected files before Markdown + older-Office Excel (.xlsx) reporting
python scripts/case_manager.py check-gaps --case-dir C:\private\findet-cases\apr26 --json
python scripts/case_manager.py report --case-dir C:\private\findet-cases\apr26 --xlsx

# Run 25 unit tests and 6-case blinded synthetic evaluation
python -m unittest discover -s tests -v
python eval/run_blind_eval.py --seed 20261123
```

## Documentation
- [Skill entrypoint](SKILL.md)
- [Product charter](docs/PRODUCT.md)
- [Architecture](docs/ARCHITECTURE.md)
- [User pain research & anti-gap memory](docs/USER-RESEARCH-AND-MEMORY.md)
- [Build order & gates](docs/ROADMAP.md)
- [Decisions & ADR-011](docs/DECISIONS.md)
- [CLI routing guide](references/cli-routing.md)
- [Fraud patterns & false-positive guardrails](references/fraud-patterns-and-false-positives.md)
- [Blind evaluation results](docs/EVALUATION-RESULTS.md)
- [Real-world pilot results & lessons](docs/REAL-WORLD-PILOT-AND-LESSONS.md)
- [OSS evaluation results](docs/OSS-EVALUATION-RESULTS.md)
- Playbooks: [vendor payments](playbooks/vendor-payments.md), [revenue & receivables](playbooks/revenue-receivables.md), [GSTR-2B ITC](playbooks/gst-itc-reconciliation.md), [monthly founder review](playbooks/monthly-founder-review.md), [general triage](playbooks/general-leakage-triage.md)

No financial records, customer data, credentials or case files belong in this repository.
