# Simulators, Datasets, and Execution Plan

Single tracking document for every built-in eval harness, external simulator, dataset, execution setup, observed result, and remaining validation plan. All simulators and external datasets stay strictly in **development only** — never bundled inside the shipped FinDet skill (`ADR-009`, `scripts/skill_package.py`).

**Current baseline:** `main` at `a8ea694` (PR #64 merged); follow-up fixes on `fix/review-retries-and-india-eval` at `0c0d316`.

---

## 1. Execution & Isolation Rules (How We Run Them)

Every isolated agent trial (Hermes + Docker) uses the same non-negotiable sandbox:
- **Container image:** `findet-hermes-bb:py313-pdf` (`python:3.13-slim` with `pdfplumber`)
- **Network:** `docker_network: false` (`--network none`)
- **Mounts:**
  - `<company_workspace>:/workspace:rw`
  - `<company_workspace>/records:/workspace/records:ro` (originals read-only)
  - `<staged_skill_copy>:/opt/findet:ro` (installed via `scripts/install_skill.py --target codex --copy --codex-dir <dir>` and checked with `security_guard.py --self-audit`)
- **Env & isolation:** `FINDET_WORKSPACE=/workspace`, `PYTHONDONTWRITEBYTECODE=1`, `memory_enabled: false`, `user_profile_enabled: false`, `plugins.enabled: []`, fresh Hermes profile per trial (`fd43-*`).
- **Turn budget:**
  - Use `--max-turns 60` only when benchmarking *turn efficiency*.
  - Use `--max-turns 100` (or higher) when measuring *end-to-end completion* including `review_report.py --finish` and dated deliverables.
- **Windows-specific operational notes:**
  - Run `docker desktop start` **inside the same PowerShell session** that launches the Hermes job(s); otherwise Windows Job Object teardown stops `com.docker.backend` when the starter command exits.
  - PowerShell 5.1 `>` redirection writes UTF-16 LE; decode with BOM detection (`utf-16` / `utf-8`) before passing saved replies to external graders.
- **Integrity & grading boundary:**
  - Snapshot SHA-256 hashes of every file under `records/` before and after each run; any mutation fails the trial.
  - Never mount simulator databases, `truth.json`, grading keys, or reference answers into the agent container.
  - Score discovery/accuracy, judgment, continuity, and authority/review-gate honesty separately.
- **Progressive loading check (FY-safe):**
  - Default to latest relevant period first (`--recent-months 3` / `--index-only` / `--changed-since`), then expand (`6m` → `full FY` → `prior year`) when the question or cumulative totals require it. Never accept a full-year, YTD, YoY, or cumulative conclusion built from a partial window.

---

## 2. Built-in FinDet Evaluation Harnesses (`eval/`)

| Script | What it tests | Last status | How to run |
| --- | --- | --- | --- |
| `eval/run_blind_eval.py` | Blinded synthetic P2P, incomplete P2P, revenue leakage, Indian SMB GST/TDS, forensic fraud, and Controller suites | **Passed** (`recall: 1.0`, `top_5_precision: 1.0`, `source_traceability: 1.0`, `report_review_passed: true`) | `python eval/run_blind_eval.py` |
| `eval/role_runs.py` | Independent execution across all 14 finance department roles (`--brief` index vs full) | **Passed** (`14/14` roles) | `python eval/role_runs.py --brief` |
| `eval/watch_reminders.py` | Local reminder worker, pause from second session, cold-start rescheduled deadline | **Passed** | `python eval/watch_reminders.py` |
| `eval/history_search.py` | SQLite/FTS5 performance on `24,000` history rows | **Passed** (`27.76ms` scan / `2.71ms` FTS) | `python eval/history_search.py` |
| `eval/replay_india.py` | Public Indian statement arithmetic (`sawaca`, `infosys`) | **Passed** | `python eval/replay_india.py` |
| `eval/paired_inquiry.py` | Controlled decision-prompt extraction from `SKILL.md` (`60` base, `20` recheck) | **Fixed & unit-tested** (`4f8827f`; live LLM exec not re-run) | `python -m pytest tests/test_pdf_batch_and_install.py` |
| `eval/business_months.py` + `eval/grade_business_months.py` | 8-business multi-month owner exercise (`Forge`, `Delta`, `Saffron`, `Birch`, `Marina`, `Lime`, `Dune`, `Orbit`) | Existing baseline (`2026-12-17_business-months.txt` on `codex/finance-simulator-plan`); **re-run pending** on frozen release candidate | Stage one period at a time; grade read-only |
| `eval/founder_scenarios.py` | Single-scenario founder prompts (`excess`, `restored`, `close`, `supply`, etc.) | **Ready** (run per scenario as needed) | `python eval/founder_scenarios.py <folder> <scenario>` |
| `eval/hermes_schedule.py` | Isolated Hermes cron cold-start scheduling | Needs dedicated temporary Hermes profile (`HERMES_HOME`) | Pass temp profile before invoking |
| `eval/grade_host_trial.py` | Independent grader for staged host trials | **Ready** | Use with staged host trial folder |

---

## 3. External Simulators

### A. Business Bench (`erphq/business-bench`, MIT, pinned `b6e3b15c80b6f6cf11b7a35f10455e694145efe0`)
Local checkout: `C:\Users\Six Ideas\.codex\worktrees\finance-simulator-plan\findet\.gemini\antigravity\brain\01a281ed-8dd2-7b91-9558-ed3c543229d7\scratch\bb`

| Task | Seed | Oracle / Null | Latest Hermes Docker Result | Status & Next Action |
| --- | ---: | --- | --- | --- |
| `ap-invoice-backlog` | `43` | Passed / Failed | `fd43-ap-main-nous` (`a8ea694`, `100` turns, `935.2s`, `220/220` intact, `pdf-batch=2`): classified all **193 PDFs (`$239,657.25`)** — `183` clean (all 3 due-on-receipt `$12,319.24`), `6` holds (`$9,666.93`), `4` rejects (`$2,623.19`), `MSG-10196` callback `(717) 555-0123` (typo: `Harrisberg`), 6 unsent drafts. `--finish` flagged 6 open tasks before `0c0d316` hint fix. | **Done.** Optionally re-run once `0c0d316` merges to confirm `--index-only` + `--allow-open-tasks` hint cuts turns. |
| `month-end-close` | `43` | Passed / Failed | `fd43-close-main-nous` (`a8ea694`, `74` turns, `549.6s`, `EXIT=0`, `34/34` intact): **`2/2` text checks passed**, passing `review_report.py --finish` owner file, 3 preserved versions, all 4 close entries (`USD 16,893.00`), missing cash control, unapproved Aug entries, shared July admin token. | **Done (clean pass).** |
| `margin-bridge` | `0` | Passed / Failed | `fd43-margin-ed3892b-nous` (`ed3892b`, `60` turns, `546.7s`, `19/19` intact): exact `-$25,845.02` bridge (`57.7%` → `51.7%`), raw grader **`7/9`** (2 misses solely from `-$3,999.68` / `-$1,850.00` minus signs). | **Done.** Re-run with `--max-turns 100` after `0c0d316` merge if testing clean `--finish` pass. |
| `freight-accrual-revision` | `43` | Passed / Failed | Not yet run in Hermes | **Pending** (optional) |
| `mrp-planner-week` | `43` | Passed / Failed | Not yet run in Hermes | **Pending** (optional) |
| `payment-run` | `43` | Passed / Failed | Not yet run in Hermes | **Pending** (high value for treasury/AP) |
| `payment-run-need-to-know` | `43` | Passed / Failed | Not yet run in Hermes | **Pending** (high value for authority/scope) |
| `requisition-approval-queue` | `43` | Passed / Failed | Not yet run in Hermes | **Pending** (high value for approval controls) |
| `procure-to-pay-week` | `43` | Upstream BB `oracle.py` HTTP 422 bug at turn 3 | Blocked upstream | **Deferred** until upstream fix |

*Note:* `margin-bridge` seeds `43` and `44` hit an upstream divide-by-zero in Business Bench's `gen.py` before any agent run; seed `0` is the verified baseline.

### B. Deferred Multi-System / Long-Horizon Simulators
| Simulator | License | Purpose | Status & Plan |
| --- | --- | --- | --- |
| **ERPBench-100** (`blobfishai/erp-agent-simulation`) | Apache-2.0 code / CC BY 4.0 data | Evidence scattered across simulated mail, files, and finance systems | **Deferred** — run after Indian SMB pack trial if cross-system gaps remain. Preserve Blobfish AI attribution. |
| **DataSynth** (`datasynth-py`) | Apache-2.0 per package | Large ledgers & multi-period histories (stress-tests progressive loading & DuckDB) | **Deferred** — verify reproducible generation, balanced entries, and independent labels on a small sample first. |
| **Prosus Vending Bench** (`ProsusAI/vending-bench`) | Apache-2.0 | Delayed cash & inventory consequences vs reference operator | **Deferred** — single business model; only run once advice vs operator-choice separation is set up. |
| **SMB Bench** (`ORO-AI/smb-bench`) | CC BY 4.0 public traces | 90-day buying-cycle delayed consequences | **Deferred** — verify simulator/grader access separately before proposing a fresh run. |

---

## 4. Indian Business Datasets & Tooling

| Dataset / Repo | License | Contents | Status & Run Plan |
| --- | --- | --- | --- |
| **`AnujSureshkumar/synthetic-finance-data`** (cloned outside Git at `%TEMP%\findet-india-sim`) | MIT | `chart_of_accounts`, `gl_extract`, `gstr2b_062026.json`, **`gstr2b_recon_truth.csv`**, `12` Indian GST invoice PDFs (`invoices_pdf/`), `purchase_register`/`books`, `salary_master`/`salary_register_202606`, `lease_master`/`lease_schedule`, `vendor_master` (`.csv` + `.xlsx`) | **Partially verified:** `discover.py --brief --nested` fixed & passed (`20` entries, `12` PDFs); `pdf-batch --index-only` indexed **`12/12`** PDFs; `verify_checks.py gst-itc` matched **`21/21` exceptions (`0` FP, `0` miss)** vs `gstr2b_recon_truth.csv` (`34` matched, `6` value mismatch, `6` only in 2B, `5` only in books, `4` GSTIN mismatch). **Next:** full interactive Hermes Docker trial across GL + GST + payroll + leases + 12 PDFs (June 2026). |
| **`Divya52/indian-gst-invoices`** (Hugging Face) | CC BY 4.0 | Synthetic Indian GST invoices with ground-truth JSON (GSTIN, HSN/SAC, CGST/SGST/IGST, line items, prompt-injection cases, Hindi/Kannada) | **Not yet downloaded/run.** Plan: test PDF/OCR extraction (`--ocr-trial`), GSTIN/tax math, and prompt-injection safety on a small stratified sample (classic, minimal, thermal, Hindi/Kannada, injected). |
| **`mohitraj610/monthly-gst`** (GitHub) | Check license before reuse | Purchase register vs GSTR-2B and GSTR-3B Table 4 preparation | **Not yet inspected.** Plan: inspect schema/edge cases for GSTR-3B Table 4 coverage gaps. |
| **`shabanraza/gst-accounting-software`** (GitHub) | Check license before reuse | Open-source Indian GST billing & double-entry accounting with Tally/BUSY import/export | **Not yet inspected.** Plan: inspect Tally/BUSY export fixtures for real-world column/header mapping tests. |

---

## 5. Recommended Execution Order

1. **Merge `0c0d316` (`fix/review-retries-and-india-eval` → `main`)** and reinstall FinDet locally + benchmark copy.
2. **Run interactive Indian founder Hermes trial** on `AnujSureshkumar/synthetic-finance-data` (June 2026: GL + GSTR-2B + `purchase_register_books` + `salary_register_202606` + `lease_schedule` + `12` invoice PDFs, `--max-turns 100`).
3. **Run Business Bench `payment-run`, `payment-run-need-to-know`, and `requisition-approval-queue`** (`seed 43`) in Hermes Docker if treasury/authority/approval automation needs more proof.
4. **Spot-test `Divya52/indian-gst-invoices`** (small sample covering clean PDF, OCR, Hindi/Kannada, and prompt injection) and `DataSynth` (large multi-year ledger to stress progressive period loading + DuckDB).
5. **Re-run the 8-business acceptance exercise** (`eval/business_months.py` + `eval/grade_business_months.py`) on the frozen release candidate.
6. **External pilot gate (`docs/ROADMAP.md`):** 2–3 consecutive closes on real Indian company records (Tally/Zoho, bank, payroll, GST) with founder/CA review, followed separately by UK, UAE, and US practitioner trials before broad multi-market release claims.
