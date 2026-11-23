# Execution plan and gates

## Phase 0 — Foundation (complete)
Create charter, architecture, ADRs, evaluation plan and repository hygiene. **Gate:** decisions and scope are documented.

## Phase 1 — OSS technical due diligence (complete for V0)
Inspected Reconify, ForensiQ, LedgerLens, PyOD, Financial Statement Review Skills, and Synthetic CFO at source/package level (`docs/OSS-EVALUATION-RESULTS.md`). **Gate:** explicit adopt/defer/reject verdicts recorded in `ADR-010`; zero premature forks.

## Phase 2 — Investigation skill and state (complete)
Implemented concise `SKILL.md`, Codex `agents/openai.yaml`, demand-loaded playbooks (`vendor-payments.md`, `revenue-receivables.md`, `general-leakage-triage.md`), and authoritative local persistence in `scripts/case_manager.py`. **Gate:** synthetic cases initialize, persist, detect source tampering, and resume cleanly across processes.

## Phase 3 — Narrow verification (complete)
Implemented pure-stdlib `Decimal` verification utilities in `scripts/finmath.py`, `scripts/checks/`, and `scripts/verify_checks.py` with smoke/correctness tests (`tests/test_findet_smoke.py`). **Gate:** byte-identical reproducible outputs and verified `file:row` source citations.

## Phase 4 — Evaluation (complete for V1.1 5-case deterministic suite; live LLM pilot next)
Built blinded synthetic ground-truth benchmark (`eval/generate_synthetic_cases.py`, `eval/run_blind_eval.py`) covering complete P2P (with 6 lookalikes and prompt injection), deliberately incomplete P2P, revenue leakage, Indian SMB monthly operations (GSTR-2B JSON ITC, net-of-TDS/PG fees, AR ageing, Section 40A(3) cash limit, declarative custom rules, anti-gap gate), and messy multi-month Indian pilot exports (10-line HDFC CSV, 4-line Tally `.xlsx` with mixed serial/text dates & `Dr/Cr`, GSTR-2B `cdnr` credit notes & `itcavl="N"`, Month 1 -> Month 2 profile preset reuse) (`docs/EVALUATION-RESULTS.md`). **Gate:** published recall, top-5 precision, false-positive analysis, and failure review.

## Phase 5 — Public & Private Pilots (in progress; real-world public pilots verified)
Validated installed skill outside repo against two public datasets (UK HM Treasury Q1 2026 vendor spend + Rekvia MIT GSTR-2B/Purchase Book `.xlsx`) fixing CP1252 encoding, multi-file merges, multi-line GST aggregation, tax-head swaps, RCM tracking, and OOXML `.xlsx` report generation (`docs/REAL-WORLD-PILOT-AND-LESSONS.md`). Next: 2–3 live private Claude Code / Codex user pilots with explicit authorization and local feedback. **Gate:** independent confirmation of meaningful discoveries, usability and privacy acceptability.

## Phase 6 — Expansion
Broader playbooks, optional local UI, additional formats, integrations, commercial packaging. Only evidence-backed priorities.

## Engineering rules
One owner per responsibility; no speculative adapters; minimal dependencies; small reversible changes; no source data in Git; lint/typecheck/build gates as applicable; smoke tests for MVP plus mandatory benchmark/evidence correctness checks for financial claims.
