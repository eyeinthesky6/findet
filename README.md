# FinDet — Financial Detective

**Follow the money. Find what doesn't add up.**

FinDet is a local-first AI skill for startup founders, small finance teams, and CAs to run quick monthly finance checks, GST/TDS/payment-gateway reconciliations, pre-audit reviews, and deep forensic investigations on their own files—without uploading books to a new cloud app, creating accounts, or learning CLI commands.

**Status:** V1 validated across 4 blinded synthetic benchmarks (complete P2P, incomplete evidence, revenue leakage, Indian SMB monthly GST/TDS/PG/burn). Pure Python 3.9+ standard library; zero external dependencies.

---

## Start in 2 Minutes (For Founders & Small Teams)

### 1. Install once
```powershell
git clone https://github.com/eyeinthesky6/findet.git
cd findet
python scripts/install_skill.py
```
Installs FinDet into Claude Code (`~/.claude/skills/findet`) and/or OpenAI Codex (`~/.agents/skills/findet`), checks Python 3.9+, and verifies all tools.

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
| **GSTR-2B vs. Purchase Register (ITC reconciliation)** | **Yes** | Reads native GST Portal `.json` or Excel/CSV, normalizes `INV/001` vs `1`, applies ₹1 rounding tolerance, checks GSTIN format, and lists missing-in-2B suppliers to chase. |
| **Bank / Tally / Razorpay matching (with TDS & PG fees)** | **Yes** | Matches exact, split settlements, net-of-TDS (`1%`, `2%`, `10%` on taxable base or gross), and net-of-PG-fee (`2.36%`) payouts. |
| **Founder monthly burn, AR/AP ageing & Section 40A(3) cash screen** | **Yes** | Monthly spend totals, >30% vendor spikes, `current / 1–30 / 31–60 / 61–90 / 90+` ageing buckets, and >₹10,000/day cash flags for CA review. |
| **Custom business rules & cross-month memory** | **Yes** | Company profiles remember messy CSV/XLSX presets; approved declarative JSON rules check daily caps, weekday policies, and fee ratios deterministically. |
| **Pre-audit & deep forensic investigations** | **Yes (P2P & O2C)** | Verifies line math, PO rate/GRN quantity overbilling, ghost/shared vendors, approval splitting, tamper hashing, and anti-gap request tracking. |
| **Bookkeeping entry, GSTR-3B/TDS portal filing, or statutory CA sign-off** | **No** | Read-only screening and investigation layer; your CA / Tally / Zoho Books remains the system of record and statutory filer. |
| **Scanned image PDFs without text or >100k-row ERPs** | **Limited** | Depends on host agent OCR/transcription; optional OSS/SQL scale wrappers remain deferred until pilot gaps require them. |

---

## Direct CLI Reference (Optional)

```powershell
# Save a reusable company profile & messy CSV/XLSX mapping preset once
python scripts/profile_manager.py init --profile-dir C:\private\findet-profiles\acme --company "Acme Pvt Ltd" --currency INR
python scripts/map_table.py map --input bank.xlsx --profile-dir C:\private\findet-profiles\acme --preset hdfc-bank --out working\bank.csv

# Run Indian SMB checks (GSTR-2B, TDS/PG-aware match, monthly spend/ageing/cash, custom rule)
python scripts/verify_checks.py gst-itc --books working\purchases.csv --gstr2b gstr2b.json --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py match --invoices working\bills.csv --payments working\bank.csv --deduction-rates 0.01,0.02,0.10,0.0236 --default-currency INR --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py spend-summary --input working\bank.csv --open-invoices working\ar.csv --cash-daily-limit 10000 --default-currency INR --case-dir C:\private\findet-cases\apr26
python scripts/verify_checks.py custom-rules --input working\claims.csv --recipe C:\private\findet-profiles\acme\recipes\travel_cap.json --case-dir C:\private\findet-cases\apr26

# Verify zero dropped tasks or uninspected files before reporting
python scripts/case_manager.py check-gaps --case-dir C:\private\findet-cases\apr26 --json
python scripts/case_manager.py report --case-dir C:\private\findet-cases\apr26

# Run unit tests and 4-case blinded synthetic evaluation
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
- [Blind evaluation results](docs/EVALUATION-RESULTS.md)
- [OSS evaluation results](docs/OSS-EVALUATION-RESULTS.md)
- Playbooks: [vendor payments](playbooks/vendor-payments.md), [revenue & receivables](playbooks/revenue-receivables.md), [GSTR-2B ITC](playbooks/gst-itc-reconciliation.md), [monthly founder review](playbooks/monthly-founder-review.md), [general triage](playbooks/general-leakage-triage.md)

No financial records, customer data, credentials or case files belong in this repository.
