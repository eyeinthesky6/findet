<div align="center">

# FinDet — Virtual Finance Department

An India-first, local-first AI skill for founders, finance teams and Chartered Accountants. Use it to run a month-end close, ask a CFO question, check one finance process, or investigate leakage. FinDet keeps financial calculations and evidence on the local case, with exact `Decimal` arithmetic and source-row citations.

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Synthetic Eval](https://img.shields.io/badge/synthetic%20eval-scripted%20baseline-blue.svg)](docs/EVALUATION-RESULTS.md)
[![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Claude%20%26%20Codex-blueviolet.svg)](SKILL.md)

</div>

---

## Install FinDet

Use Python 3.11–3.13 and a local Codex or Claude Code client. Follow the [package install guide](docs/INSTALL-SKILL-PACKAGE.md) for a versioned archive, the included sample and rollback. While the first stable package awaits publication, use a development installation.

### Development install with `npx skills`

Requires Node.js and installs from the current development branch.
```bash
npx skills add eyeinthesky6/findet --skill findet --agent codex claude-code --copy
```

### Development install with Git and Python
```bash
git clone https://github.com/eyeinthesky6/findet.git
cd findet
python scripts/install_skill.py --with-doc-libs    # adds binary .xls, digital .pdf, .xlsb
# Optional for 25k–500k+ row exports:
# python scripts/install_skill.py --with-scale-libs  # adds DuckDB + RapidFuzz
# Optional OCR for scanned PDFs and printed images (asks for your permission first):
# python scripts/install_skill.py --with-ocr-trial  # adds local OCR; results stay flagged as unverified
```
*(Core CSV, TSV, XLSX/XLSM, ODS, HTML/XML `.xls`, JSON, Word `.docx`/`.docm`/`.doc`, and other built-in formats work with **zero external dependencies** on Python 3.11+ stdlib. Scanned PDFs and images read on demand after opt-in `--ocr-trial`. Plain-text, Markdown, `.eml`, PDF and Word documents can be read as evidence with source citations.)*

---

## Paste This Starter Prompt Into Claude Code or Codex

Just open Claude Code (`/findet`) or Codex (`$findet`) and paste:

> "Tell me how my business is doing and what I should do next. Start with the finance records I’ve authorized for this review."

Start with one file or a specific question, such as “Are these receipts in the bank?” FinDet can call one specialist role or coordinate the close, then tell you what it found and which missing record would change the answer. [Finance roles and workstreams](playbooks/finance-department.md)

---

## Start With Whatever File You Have

US, UK and UAE businesses can start with one authorized bank export, invoice register, ledger or balance sheet. FinDet uses the records in hand to choose a check and looks for supporting evidence within the sources you've authorized. When a gap affects the result, FinDet asks for the one record or clarification that can resolve it. [Country evidence discovery](references/jurisdiction-packs.md#evidence-first-intake)

| What You Have Today | What FinDet Checks Immediately |
| --- | --- |
| **1 Bank Statement** *(CSV, XLS, XLSX, or digital/password PDF)* | Monthly cash burn, sudden recurring SaaS/vendor hikes, failed/returned payments, own-account transfers, cash limits. |
| **Vendor Bills / Invoice PDFs** *(CSV, XLSX, PDFs, images)* | Exact/near-duplicate bills (`INV-1001` vs `INV 1001`), GST slab math errors, sequence inversions, cloned templates, Photoshop/AI-edited PDFs. |
| **Bank Statement + Vendor Bills** | Double-paid bills, unbacked payments, TDS (`1%`/`2%`/`10%`) & Razorpay/PG fee (`2.36%`) shortfalls, stale unadjusted advances. |
| **Purchase Register + GSTR-2B** *(GSTN JSON or multi-sheet XLSX)* | Missing credits, Sec 17(5) blocked credits, Rule 37 180-day unpaid ITC, Rule 37A unfiled 3B, Mod-36 GSTIN/PAN checks + vendor follow-up workbook. |
| **Tally / Zoho Trial Balance, P&L & Balance Sheet** | `Dr = Cr` & `Assets = Liabilities + Equity`, Retained Earnings roll-forward, stuck suspense/intercompany accounts, negative inventory, contra-natural balances, CapEx jumps, MoM/YoY flux outliers. |
| **Payroll + Bank / Challans / Exit List** | Unapproved bank payouts, duplicate overtime, post-resignation salary leaks (leaving genuine delayed F&F/gratuity alone), F&F recovery leakage, unpaid EPF/ESIC/PT/TDS challans. |
| **Sales Register + GSTR-1 / 3B + Form 26AS** | Unreported sales, missing e-Invoice IRNs, RCM Table 3.1(d) vs 4(A) mismatches, short TDS deductions, late deposit interest (Sec 201(1A)), unbooked 26AS credits. |
| **Open AR/AP + Contracts + Inventory/BRS** | 13-week rolling cash crunch & runway, MSME 45-day Sec 43B(h) & Sec 16 interest, CC/OD Drawing Power gaps, AR receipt lapping, write-off SoD, SaaS deferred revenue cutoff, BRS stale items, FX revaluation. |

---

## Financial checks and discovery

<details>
<summary><strong>View core checks by domain</strong></summary>

- **Banking & POS:** `bank-activity`, `bank-close`, `bank-patterns`, `bank-register`, `bank-review`, `register`
- **AP, Procurement & Assets:** `duplicates`, `match`, `vendors`, `completeness`, `discrepancies`, `procurement`, `operational-review`, `asset-continuity`, `invoice-forensics`
- **Financial Controller & Close (V1.6):** `controller`, `payroll`, `tax-crossfile`, `ar-close`, `fpa-audit`, `statutory-audit`, `treasury-audit`, `check-delta`
- **Tax, Cash & Forensics:** `gst-itc`, `spend-summary`, `cfo-cashflow`, `custom-rules`, `forensics`

</details>

---

## Architecture & Guarantees

1. **Read-Only & Private:** Original files are never modified; cases and company profiles live in your private local folder outside Git and cloud sync (`OneDrive`/`Google Drive`/`Dropbox`), with zero telemetry. *(When using cloud-hosted Claude/Codex, inspected excerpts are sent to your configured model provider.)*
2. **Agent + Deterministic Code Split:** The agent handles messy Chart-of-Accounts classification (`profile_manager.py save-coa-map`), company-calibrated materiality & bank DP margins (`set-thresholds`), contextual `lookalikes_filtered` judgment, and ID-less cross-module correlation; Python handles all `Decimal` arithmetic, statutory rules, and SHA-256 tamper protection.
3. **Mandatory Number-Parity Gate:** Every case report (`.md` + Excel 2007+ `.xlsx`) must pass `review_report.py` (`"passed": true`) verifying exact `Decimal` parity and `file:row` citations before numbers are presented.

---

## Verification & Quality Gates

```powershell
# Run stdlib unit & property suite (zero external dependencies)
python -m unittest discover -s tests -v

# Run full pytest + benchmark/workflow suite (requires requirements-dev.txt)
python -m pytest -q --benchmark-disable

# Run deterministic synthetic benchmark evaluation (scripted paths; see docs/EVALUATION-RESULTS.md for scope & limits)
python eval/run_blind_eval.py --seed 20261123
```

---

## Documentation
- [Skill Entrypoint](SKILL.md) · [Founder Capabilities Guide](references/capabilities.md) · [CLI Routing Guide](references/cli-routing.md) · [Jurisdiction Packs (IN/UK/UAE/US)](references/jurisdiction-packs.md)
- [Product Charter](docs/PRODUCT.md) · [Architecture](docs/ARCHITECTURE.md) · [V1.6 Modules Roadmap](docs/V1.6-OPTIONAL-MODULES-ROADMAP.md) · [License (MIT)](LICENSE)
- [Blind Evaluation Results](docs/EVALUATION-RESULTS.md) · [Real-World Format Pilots](docs/REAL-WORLD-PILOT-AND-LESSONS.md) · [Install From Package](docs/INSTALL-SKILL-PACKAGE.md)
- Playbooks: [Controller Audit](playbooks/controller-audit.md) · [Vendor Payments](playbooks/vendor-payments.md) · [Revenue & Receivables](playbooks/revenue-receivables.md) · [GSTR-2B ITC](playbooks/gst-itc-reconciliation.md) · [CFO 13-Week Cash Flow](playbooks/cfo-cashflow-runway.md) · [General Triage](playbooks/general-leakage-triage.md)

*No financial records, customer data, credentials, or case files belong in this repository.*
