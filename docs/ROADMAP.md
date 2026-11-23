# Execution plan and gates

## Phase 0 — Foundation (complete)
Create charter, architecture, ADRs, evaluation plan and repository hygiene. **Gate:** decisions and scope are documented.

## Phase 1 — OSS technical due diligence (complete for V0)
Inspected Reconify, ForensiQ, LedgerLens, PyOD, Financial Statement Review Skills, and Synthetic CFO at source/package level (`docs/OSS-EVALUATION-RESULTS.md`). **Gate:** explicit adopt/defer/reject verdicts recorded in `ADR-010`; zero premature forks.

## Phase 2 — Investigation skill and state (complete)
Implemented concise `SKILL.md`, Codex `agents/openai.yaml`, demand-loaded playbooks (`vendor-payments.md`, `revenue-receivables.md`, `general-leakage-triage.md`), and authoritative local persistence in `scripts/case_manager.py`. **Gate:** synthetic cases initialize, persist, detect source tampering, and resume cleanly across processes.

## Phase 3 — Narrow verification (complete)
Implemented pure-stdlib `Decimal` verification utilities in `scripts/finmath.py`, `scripts/checks/`, and `scripts/verify_checks.py` with smoke/correctness tests (`tests/test_findet_smoke.py`). **Gate:** byte-identical reproducible outputs and verified `file:row` source citations.

## Phase 4 — Evaluation (complete for V1.5.2 kind-aligned 6-case suite & 43-test suite; live LLM pilot next)
Built blinded synthetic ground-truth benchmark (`eval/generate_synthetic_cases.py`, `eval/run_blind_eval.py`) covering complete P2P (with 6 lookalikes and prompt injection), deliberately incomplete P2P, revenue leakage, Indian SMB monthly operations (GSTR-2B JSON ITC with Mod-36 GSTINs, net-of-TDS/PG fees, AR ageing, Section 40A(3) cash limit, declarative custom rules, anti-gap gate), messy multi-month Indian pilot exports (10-line HDFC CSV, 4-line Tally `.xlsx`, GSTR-2B `cdnr` & `itcavl="N"`, `--profile-dir` preset/check/triage reuse), and the 2024–2026 forensic fraud suite (`case_forensic_fraud_suite`: 8 fraud schemes + 6 innocent lookalikes), verified with kind-aligned grading (`kind_mismatches = 0`, `100%` verifiable recall), plus V1.5 / V1.5.1 / V1.5.2 unit coverage for 13-week `cfo-cashflow` (safety buffer & AR delay/haircut stress scenarios), counterparty concentration, cross-vendor duplicate invoices & excess credit notes, CGST Sec 17(5) keywords + numeric HSN/SAC, Sec 16(4) Nov-30 cutoff, Rule 37 & Rule 37A unfiled GSTR-3B, book RCM self-invoice segregation & probable typo matching, Sec 194C PAN rate-class, Sec 40A(3) ₹35k GTA & MSME `udyam_no`/Micro-Small scope filters, SoD/backdating/IFSC/GSTIN↔PAN/bank-change SoD/GL journal keywords, reversing entries, JE SoD, weekend manual JEs & `N>=300` 2-digit Benford, `.xlsb` `python-calamine`, opt-in `--ocr-trial`, optional `duckdb`/`rapidfuzz` scale pack & `>= 25k`-row `scale_advisory` mocks, JSON reference-to-code parity checks, mandatory pre-presentation validation gate (`scripts/review_report.py`), India-only regulatory anti-contamination guardrail, and a 5,000-row scaling smoke test across 43 unit tests (`docs/EVALUATION-RESULTS.md`). **Gate:** published recall, top-5 precision, false-positive analysis, and failure review.

## Phase 5 — Public & Private Pilots (in progress; India-first public pilots verified)
Validated standalone installed skill (`--with-doc-libs`) across Indian open sample files and portal formats (HDFC/UPI/NEFT CSV & HTML-`.xls`, `DR/CR` `.csv`, scanned & password-locked bank PDFs, Tally binary BIFF `.xls` & GST invoice/daybook `.pdf`, Flipkart tax invoice `.pdf`, official multi-sheet GSTN GSTR-2B `.xlsx` & Rekvia GST-ITC, ReconX Razorpay settlements, SAP INR 3-way P2P CSVs, Indian `.ods`/XML-`.xls`)—fixing footer/balance row skipping, Indian `DD/MM/YY`/`DD MMM YYYY`/`Type=DR/CR`/`INR` hints, `[PASSWORD_PROTECTED_PDF]`, `p15` Benford floor-truncation false positives, zero-amount duplicate exclusion, derived `unit_price`, older-Office `xl/styles.xml`, transparent `conversion_notice`, and explicit save `locations` (`docs/REAL-WORLD-PILOT-AND-LESSONS.md`). Next: 2–3 live private Claude Code / Codex user pilots with explicit authorization and local feedback. **Gate:** independent confirmation of meaningful discoveries, usability and privacy acceptability.

## Phase 6 — Expansion (Optional Blueprint)
Optional V1.6 read-only expansion blueprint (Trial Balance/P&L/BS controller audit, GSTR-1/3B & 26AS statutory cross-filings, business-model-adaptive BVA/FP&A skills, and AR collections/lapping/watchlists) is documented in [`docs/V1.6-OPTIONAL-MODULES-ROADMAP.md`](V1.6-OPTIONAL-MODULES-ROADMAP.md) with references to industry tools and similar open-source setups. Only evidence-backed priorities.

## Engineering rules
One owner per responsibility; no speculative adapters; minimal dependencies; small reversible changes; no source data in Git; lint/typecheck/build gates as applicable; smoke tests for MVP plus mandatory benchmark/evidence correctness checks for financial claims.
