# FinDet — Financial Detective

**Follow the money. Find what doesn't add up.**

FinDet is a local-first AI skill for founders, small finance teams, and auditors to run quick financial sanity checks, pre-audit reviews, and deep forensic investigations on their own files—without uploading books to a new cloud app, creating accounts, or learning CLI commands.

**Status:** V0 MVP validated on blinded synthetic benchmarks (complete P2P, incomplete evidence, revenue leakage). Pure Python 3.9+ standard library; zero external dependencies.

---

## Start in 2 Minutes (For Founders & Small Teams)

### 1. Install once
```powershell
git clone https://github.com/eyeinthesky6/findet.git
cd findet
python scripts/install_skill.py
```
This installs FinDet into Claude Code (`~/.claude/skills/findet`) and/or OpenAI Codex (`~/.agents/skills/findet`), verifies Python 3.9+, and runs a self-check.

### 2. Just talk to your agent in plain English
You never need to write Python or remember flags—FinDet adapts depth to what you ask:

- **Everyday finance check:**
  > *"Use FinDet to check `C:\exports\march_bills.xlsx` and `C:\exports\bank_payments.csv` for duplicate bills, unmatched payments, or unexpected bank account changes. Keep the case notes in `C:\private\findet-cases`."*
- **Pre-audit / quarterly review:**
  > *"Use FinDet to run a pre-audit review of our Q1–Q2 vendor invoices, POs, and payment exports in `C:\private\q1-q2-ap`, flag any gaps or rate/quantity overbilling, and store the case in `C:\private\findet-cases`."*
- **Deep forensic investigation:**
  > *"Use FinDet to investigate suspected vendor leakage in `C:\private\audit-2026`. Build hypotheses, check delivery receipts for phantom billing, preserve exact citations, and save a formal report in `C:\private\findet-cases`."*

**Privacy & cloud-model disclosure:** FinDet keeps original files strictly read-only on your machine, writes case workspaces outside Git and cloud-synced folders, and sends zero telemetry. When run inside a cloud-hosted Claude or Codex session, excerpts you authorize the agent to inspect may still be sent to your configured model provider.

---

## What Works Well vs. What FinDet Does Not Replace

| Use Case | Supported Today? | How FinDet Handles It |
| --- | --- | --- |
| **Quick finance checks** (duplicate bills, payment tie-outs, bank detail mismatches, line math) | **Yes** | Adaptive fast path: inspects CSV/XLSX headers, maps columns cleanly, runs `Decimal` checks, cites exact `file:row` entries. |
| **Structured AP/AR & pre-audit reviews** (rate/qty variances, split approvals, sequence/period gaps, unbilled dispatches) | **Yes** | Runs full `vendor-payments` or `revenue-receivables` playbook, deduplicates alerts via `triage.py`, surfaces coverage gaps. |
| **Deep forensic investigations** (hypotheses + innocent alternatives, GRN delivery proof checks, tamper hashing, multi-session resume, formal report) | **Yes** | Authoritative local workspace via `case_manager.py`, SHA-256 verification, prompt-injection defense, non-accusatory reporting. |
| **Messy CSV / multi-sheet Excel (`.xlsx`) exports** | **Yes** | Built-in zero-dep `map_table.py` inspects sample rows, handles `--skip-rows`, non-ISO dates, Excel serial dates, and separate Debit/Credit columns. |
| **Everyday bookkeeping, GST/tax filing, or certified statutory audit sign-off** | **No** | FinDet is a read-only screening and investigation tool—not accounting software or a licensed statutory audit. |
| **Unreadable scanned PDFs without text** | **Limited** | Relies on your host agent to transcribe or OCR PDFs into working tables; transcription errors remain a risk until spot-checked. |
| **100k+ row many-to-many ERP reconciliations or collusive all-forged ledgers** | **No (V0 limit)** | Optional OSS wrappers (e.g., Reconify) or SQL/DuckDB scale are deferred until live pilot gaps justify them. |

---

## Direct CLI Reference (Optional / For Automation & Evaluators)

```powershell
# Inspect and deterministically map a messy Excel or CSV export
python scripts/map_table.py inspect --input path\to\bank_export.xlsx --rows 5
python scripts/map_table.py map --input path\to\bank_export.xlsx --out working\payments.csv `
  --columns-json '{"payment_id":"Ref","date":"Txn Date","vendor_name":"Payee","beneficiary_account":"Acct"}' `
  --date-col date --date-format "%d/%m/%Y" --debit-col Debit --credit-col Credit --default-currency INR

# Initialize private case, run checks, triage, resume, and report
python scripts/case_manager.py init --case-dir C:\private\findet-cases\case-01 `
  --case-id CASE-01 --title "AP Review" --concern "Duplicate billing" `
  --period "2026-01..2026-06" --business "Wholesale" --objective "Verify AP leads" `
  --authorized-root C:\private\client-exports --cloud-disclosure-acked
python scripts/verify_checks.py duplicates --input working\payments.csv --out working\dup.json --case-dir C:\private\findet-cases\case-01
python scripts/triage.py --input working\dup.json --playbook vendor-payments --case-dir C:\private\findet-cases\case-01
python scripts/case_manager.py resume --case-dir C:\private\findet-cases\case-01 --json
python scripts/case_manager.py report --case-dir C:\private\findet-cases\case-01

# Run unit tests and blinded synthetic evaluation
python -m unittest discover -s tests -v
python eval/run_blind_eval.py --seed 20261123
```

## Documentation
- [Skill entrypoint](SKILL.md)
- [Product charter](docs/PRODUCT.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Build order & gates](docs/ROADMAP.md)
- [Decisions & ADR-010](docs/DECISIONS.md)
- [Self-contained skill ADR-009](docs/ADR-009-SELF-CONTAINED-SKILL.md)
- [Blind evaluation results](docs/EVALUATION-RESULTS.md)
- [OSS evaluation results](docs/OSS-EVALUATION-RESULTS.md)
- [OSS evaluation protocol](docs/OSS-EVALUATION.md)
- Playbooks: [vendor payments](playbooks/vendor-payments.md), [revenue & receivables](playbooks/revenue-receivables.md), [general triage](playbooks/general-leakage-triage.md)

No financial records, customer data, credentials or case files belong in this repository.
