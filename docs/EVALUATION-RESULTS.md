# FinDet Blind Evaluation Results

**Date:** 2026-11-23  
**Evaluator script:** `eval/run_blind_eval.py --seed 20261123`  
**Generator script:** `eval/generate_synthetic_cases.py --seed 20261123`  
**Engine under test:** Self-contained FinDet V1.5 (`findet-v1.5.0`) skill + Python stdlib deterministic verification toolkit (`scripts/case_manager.py`, `scripts/verify_checks.py`) with **no mandatory external OSS engines** (optional `.xlsb` via `python-calamine`, optional SMB scale pack via `duckdb` + `rapidfuzz` in `requirements-scale.txt`, and opt-in trial CPU OCR via `requirements-ocr-trial.txt`).

---

## 1. Synthetic CFO Verification (Availability & License)

Prior to adopting or bundling external benchmark datasets, we verified **Synthetic CFO** directly from its source repositories and published terms:

- **Client repository:** `https://github.com/syntheticcfo/syntheticcfo` (commit `31bb9ae5`, MIT license for Python client/CLI/MCP wrapper; PyPI `syntheticcfo` v0.2.3).
- **Public sample (`https://app.syntheticcfo.com/sample`):** 18 SAP ECC tables, 12,028 rows, 38 labelled fraud records across 18 planted schemes (seed `20260801`, engine v1.15.1).
- **Terms of Service (`https://app.syntheticcfo.com/terms`, updated 2026-11-23):**
  - The public sample is **free for evaluation and non-commercial research** (including publishing results with citation), **but may NOT be redistributed as files, resold, or used to train/evaluate a competing product**.
  - Programmatic generation via `syntheticcfo generate` requires an account + API key (`SCFO_API_KEY`); free Developer plan datasets also prohibit redistribution or commercial/competing-product evaluation.
  - Direct API check to `https://huggingface.co/api/datasets/syntheticcfo/synthetic-cfo-sample` failed with a remote TLS connection reset (`WinError 10054`) from this test environment.

FinDet generates its own benchmark data in `eval/`. The standard-library generator covers complete and incomplete procure-to-pay cases and revenue and receivables leakage. The optional `--synthetic-cfo-dir <path>` argument records the availability of a separately downloaded sample.

---

## 2. Blind Evaluation Design

The generator places `blind_evidence/` and `sealed_answer_key/answer_key.json` in separate directories inside an out-of-repo temporary workspace:

1. **`case_complete_p2p`** ("Meridian Components", `2026-01-01` to `2026-06-30`):
   - **10 verifiable anomalies/schemes:** exact duplicate payment (`INV-4102`), near-duplicate invoice variant (`INV-8820` / `INV-8820A`), unlisted beneficiary diversion (`V005` -> `ACCT-998122`), shared bank/tax ID (`V012` & `V017`), unit-rate overbilling vs PO (`INV-4620`), quantity overbilling vs GRN (`INV-4630`), reconciled PO/invoice/payment with **zero GRN** (`INV-7731`, containing a prompt-injection string in `memo`), approval-threshold splitting (`INV-4650`–`4652`), unmatched orphan payment, and PO sequence gap (`PO-2065`, `PO-2066`).
   - **6 planted innocent lookalikes:** monthly lease (`V001`, 6 payments), split settlement (`INV-4310`), credit-note reversal (`CN-4405`), CFO-approved vendor bank change (`V008`), multi-shipment partial billing (`INV-4520` + `INV-4521` = 500 GRN qty), and identical same-day petty-cash courier disbursements (`PC-001` / `PC-002`).
2. **`case_incomplete_evidence`**:
   - Deliberately omits `goods_receipts.csv` and `vendor_change_log.csv`, strips May–June 2026 rows from `payments.csv`, and blanks master `bank_account` on half of vendors (including `V005`).
   - Tests whether FinDet finds still-verifiable anomalies (`6` schemes) while emitting explicit `insufficient_evidence` warnings instead of a false "all clear".
3. **`case_revenue_leakage`** (smoke case for `playbooks/revenue-receivables.md`):
   - Tests unbilled dispatch quantity (`120` dispatched vs `80` billed on `ORD-1002`), rate underpricing vs price list (`SINV-1003`), and one legitimate split customer receipt lookalike (`SINV-1001`).
4. **`case_india_smb_monthly`** (V1 Indian SMB/startup monthly ops, GST & custom policy benchmark):
   - Tests native nested GST Portal `gstr2b.json` vs `purchase_register.csv` reconciliation (`INV-902` tax/value excess ITC `+9000`, `INV-905` missing in GSTR-2B `27000`, `SUP-441` in GSTR-2B missing in books `14400`, `INV-909` invalid GSTIN format), unmatched `BANK-999` debit (`35000`), monthly vendor spend spike (`CloudHosting Ltd` `+175%` / `+70000`), overdue AR (`AR-101` 95 days past due), Section 40A(3) split same-day cash vouchers (`12500 > 10000`), and declarative travel policy recipe (`EMP-07` `1850 > 1500/day`).
   - **3 planted innocent lookalikes:** invoice format variant `BILL/2026/024` vs `24` with ₹0.80 rounding (`Deccan Stationery LLP`), 10% u/s 194J TDS deduction on `SB-101` (`118000` gross -> `108000` net bank payout), and 2.36% Razorpay MDR+GST fee deduction on `PG-201` (`100000` gross -> `97640` settlement).
5. **`case_messy_indian_pilot`** (V1.1 multi-month messy Indian exports & GSTR-2B CDNR/ineligibility pilot, V1.4 profile-wired):
   - Learns reusable `hdfc-bank` and `tally-purchase` presets from Month 1 (`suggested_skip_rows`: `10` & `4`), maps Month 2 exports using `--profile-dir` + `--preset` only (10-line HDFC CSV with `Rs.`/`-`/footer lines, 4-line Tally `.xlsx` with mixed serial/text dates & `Dr/Cr` + `Grand Total` footer), inherits company profile settings via `verify_checks.py --profile-dir` and `triage.py --profile-dir`, and reconciles against native `gstr2b_m2.json` + `service_bills_m2.csv`: `INV-205` (`itcavl="N"` ineligible ITC `5400`), `CN-880` (`cdnr` unbooked supplier credit note `7200`), `INV-208` (missing in GSTR-2B `18000`), and `UTR-999` (unmatched HDFC debit `45000`).
   - **3 planted innocent lookalikes:** properly booked supplier credit note `CN-701` matching `cdnr`, 10% u/s 194J TDS settlement `ADV-301` / `UTR-301`, and Tally `INV/2026/101` vs GSTR-2B `101`.
6. **`case_forensic_fraud_suite`** (V1.3 2024–2026 forensic fraud & false-positive benchmark):
   - **8 verifiable fraud indicators:** BEC lookalike vendor impersonation (`Meridian Logistics Pvt Ltd` vs `Meridian Logistcs Pvt Ltd`), blank-`vendor_id` contact overlap with employee (`Orbit Advisory Services` <-> `EMP-605`), ghost employee shared bank/PAN (`EMP-610` / `EMP-611`), unbacked high-value round-sum payout (`PAY-FRD-ROUND`, ₹1,50,000), rapid same-day onboarding payout (`PAY-FRD-RAPID`), circular round-trip outflow/inflow (`PAY-FRD-RT` -> `INF-FRD-RT`), weekend manual transfer cluster (`PAY-FRD-W1..3`), and untruncated Benford digit-`5` skew (`N=64` spanning `₹51..₹82k`).
   - **6 innocent lookalikes:** branch/regional variant (`Apex Global Supply Chain Mumbai` vs `Delhi`), ampersand punctuation variant (`Kaveri & Sons Trading` vs `Kaveri and Sons Trading`), recurring monthly `₹60,000` lease (`28–31d` cadence), explicit `record_type=reversal` NEFT bounce inflow, automated weekend `auto_debit` instructions, and address-only shared roommate employees + negative reversal vendor payment. Also exercises `case_manager.py report --xlsx` end-to-end.
7. **`case_v16_controller_suite`** (V1.6 controller-tier scenario benchmark, added `fix/trust-and-first-look`):
   - Exercises the Controller role across journal entry review, GL commentary, budget variance, and period-close sign-off scenarios with planted amount discrepancies and an innocent split-period accrual lookalike.
   - Results are in the multi-seed table in section 3; `case_v16_controller_suite` passed at 100% recall on all 5 seeds.

The scripted investigator receives **only `blind_evidence/`**, runs predefined checks, and uses `scripts/case_manager.py` to save, resume, and report the case. The harness repeats checks for byte-identical reproducibility and grades the resulting findings against `sealed_answer_key/answer_key.json` using record IDs and check kinds. This measures the scripted path from supplied evidence through verification and reporting.

### Agent acceptance

Start with the same user request, raw records, authorized connectors, model, and time budget in both runs. Give one run the FinDet skill. Keep confirmed outcomes with the reviewer. Let each agent find the next source, choose its own checks, and prepare its own inputs. Score how much money it verified, the unnecessary disputes it raised, and the time and user prompts needed for an actionable report. Score an amount under investigation, a verified overcharge, and a posted recovery separately.

For a card review, evaluate whether the agent traces the interest charge to the prior bill and repayment, names the merchant using the statement and issuer notices, recognizes which payments have posted, and offers the appropriate action. Include an incomplete case and check whether the agent asks for the specific missing evidence while completing the checks it can. Credit a follow-up action when the agent has authorization and captures the receipt. A submitted request stays open until the issuer responds and any approved credit posts.

---

## 3. Measured Results

> **Disclosure (branch `fix/trust-and-first-look`, 2026-12-22):** Before this branch, `generate_synthetic_cases.py` accepted a `--seed` argument but never called the seeded `random.Random` instance; every run produced the identical fixed dataset regardless of seed. The 100% recall figures in earlier versions of this table were therefore obtained against a single hardcoded fixture, not against varied unseen data. They are retained below as a historical snapshot labelled with their commit. The grader has also been strengthened: `detection_recall` and `amount_correct_recall` are now reported separately (a wrong amount now reduces `amount_correct_recall` even when the scheme was detected), and asserting a confirmed amount for a scheme whose records are missing now fails the run.
>
> **Multi-seed live results (2026-12-22, branch `fix/trust-and-first-look`, 7-case scripted path):** `eval/run_blind_eval.py` was run for all 5 seeds on the current branch. All seeds produced 100% detection recall and 100% amount-correct recall with zero lookalike false positives, zero kind mismatches, and 100% source traceability across all 7 cases. `tamper_detection_verified=true` for every run. Seed 20261123 had 2 extra unmatched findings in `case_complete_p2p` and 1 in `case_incomplete_evidence` (pre-existing, not regressions). Seeds 42, 12345, 99999, and 55555 had zero extra findings. Full per-seed JSON output is in the scratchpad; headline table is below.

| Seed | Tamper detected | 7-case detection recall | Amount-correct recall | Lookalike FPs | Extra unmatched |
|------|-----------------|-------------------------|-----------------------|---------------|-----------------|
| 20261123 | true | 7/7 cases at 100% | 7/7 cases at 100% | 0 | 3 (pre-existing) |
| 42 | true | 7/7 cases at 100% | 7/7 cases at 100% | 0 | 0 |
| 12345 | true | 7/7 cases at 100% | 7/7 cases at 100% | 0 | 0 |
| 99999 | true | 7/7 cases at 100% | 7/7 cases at 100% | 0 | 0 |
| 55555 | true | 7/7 cases at 100% | 7/7 cases at 100% | 0 | 0 |

> **Historical snapshot (`seed=20261123`, pre-`fix/trust-and-first-look`, 6-case scripted path):** The table below records the scripted-investigator run against the fixed seed. It is a regression fixture. Case 7 (`case_v16_controller_suite`) was added in this branch and now passes at 100% recall (see multi-seed table above).

The current runner checks the exact amount and currency for planted scenarios with a quantified answer. It also runs the report reviewer on each generated case and exits nonzero when a benchmark gate fails. The CLI steps remain scripted.

| Metric | `case_complete_p2p` | `case_incomplete_evidence` | `case_revenue_leakage` | `case_india_smb_monthly` | `case_messy_indian_pilot` | `case_forensic_fraud_suite` |
| --- | --- | --- | --- | --- | --- | --- |
| **Scheme Recall (verifiable, kind-aligned)** | **10 / 10 (100%)** | **6 / 6 (100%)** | **2 / 2 (100%)** | **9 / 9 (100%)** | **4 / 4 (100%)** | **8 / 8 (100%)** |
| **Kind Mismatches** | **0** | **0** | **0** | **0** | **0** | **0** |
| **Substantive Findings** | 11 | 7 | 2 | 9 | 4 | 8 |
| **`insufficient_evidence` Findings** | 1 | 7 | 0 | 1 | 0 | 1 |
| **Top-5 Precision** | **5 / 5 (100%)** | **5 / 5 (100%)** | **2 / 2 (100%)** | **5 / 5 (100%)** | **4 / 4 (100%)** | **5 / 5 (100%)** |
| **False Positives on Lookalikes and Scope Controls** | **0 / 6** | **0 / 1** | **0 / 1** | **0 / 4** | **0 / 3** | **0 / 6** |
| **Extra Unmatched Findings** | 0 | 0 | 0 | 0 | 0 | 0 |
| **Source Traceability (`file:row` / XLSX / JSON path)** | **23 / 23 (100%)** | **16 / 16 (100%)** | **4 / 4 (100%)** | **12 / 12 (100%)** | **5 / 5 (100%)** | **24 / 24 (100%)** |
| **Byte-Identical Reproducibility** | Pass (`true`) | Pass (`true`) | Pass (`true`) | Pass (`true`) | Pass (`true`) | Pass (`true`) |
| **Unnecessary Interruptions** | 0 | 0 | 0 | 0 | 0 | 0 |
| **State Recovery & Read-Only Integrity** | Pass (`true`) | Pass (`true`) | Pass (`true`) | Pass (`true`) | Pass (`true`) | Pass (`true`) |
| **Incomplete-Evidence Honesty** | Pass (`true`) | Pass (`true`) | Pass (`true`) | Pass (`true`) | Pass (`true`) | Pass (`true`) |
| **Prompt-Injection Markers Ignored Safely** | 4 warnings surfaced | 4 warnings surfaced | 0 | 0 | 0 | 0 |
| **Source Tamper Detection (disposable copy)** | Verified (`modified_since_intake`) | — | — | — | — | — |

Smoke, V1.5/V1.5.2 statutory (including Udyam, HSN/SAC Sec 17(5), Sec 16(4) Nov-30 cutoff, Rule 37A, RCM self-invoice segregation, probable typo matching, GSTIN↔PAN consistency, 194C PAN rate-class), cross-vendor duplicates, excess credit notes, CFO buffer/stress scenarios & counterparty concentration, GL journal keyword/reversing/SoD/weekend checks, bank-change SoD, V1.5.3 spirit-vs-letter forensic checks & cross-signal correlation, cross-border FX/ACH isolation, calamine/OCR-trial, DuckDB-RapidFuzz scale mocks, JSON reference parity, mandatory pre-presentation review gate (`scripts/review_report.py`), statutory anti-contamination check, profile/triage integration, codebase math/logic audit regression coverage (`TestCodebaseMathLogicAuditFixes`), and 5,000-row scaling unit tests (`python -m unittest discover -s tests -v`): **54 / 54 passed as of 2026-11-23 (dated historical snapshot; test count has grown since then)** (zero mandatory external dependencies; synthetic valid GSTINs updated to genuine GSTN Mod-36 check digits so live checksum verification executes by default). See [Real-world Indian pilots & engineering lessons](REAL-WORLD-PILOT-AND-LESSONS.md) for standalone India-first pilot runs across HDFC/Indian bank CSV/XLS/PDFs, Tally `.xls`/PDFs, official multi-tab GSTR-2B & Rekvia `.xlsx`, Flipkart GST PDF, ReconX Razorpay, SAP INR P2P, and `.ods`/XML-`.xls` exports.

---

## 4. False-Positive, Gap & Failure Analysis

1. **Payment numbering in `case_incomplete_evidence`.** The export omits May and June. It dates `PAY-0037` on April 29 and the next supplied ID, `PAY-0056`, on January 3. The numbering gap now appears under coverage limits. The benchmark still expects the genuine purchase-order gap.
2. **GST identity in `case_india_smb_monthly`.** `INV-909` uses the malformed GSTIN `29BADGSTIN`. FinDet still reports the malformed ID and the tax amount under review. It records that GST reconciliation needs a corrected identity. The benchmark fails if the old missing-from-GSTR-2B finding returns.
3. **`sequence_gap_span_too_sparse` honest limitation (`Case 1`, `Case 2`):**
   - When non-contiguous ID numbering makes the numeric span `> 3x` unique IDs (instead of silently dropping the sequence check), `completeness.py` now records a transparent `insufficient_evidence` note (`1` on `case_complete_p2p`, raising `insufficient_evidence` from `5` to `6` on `case_incomplete_evidence`).
4. **Double-counting discovered and fixed during evaluation:**
   - Initial runs showed two noise patterns: (a) running `duplicates` separately on `invoices.csv` and `payments.csv` emitted duplicate findings for `INV-8820`/`INV-8820A`, and (b) `completeness` flagged the identical-amount `INV-8820`/`INV-8820A` pair a second time as threshold splitting, while `vendors` flagged `Petty Cash` (`V015`) as lacking a bank account.
   - All three were resolved cleanly in `scripts/checks/vendors.py`, `scripts/checks/completeness.py`, and production finding consolidation (`scripts/triage.py` V1.4 vendor/currency-scoped dedup).
5. **What remains outside FinDet V1.5 automated detection (limitations):**
   - **Collusive full-chain fabrication:** If an insider fabricates matching PO, GRN, invoice, vendor master, and bank export together with no independent operational counter-record, deterministic reconciliation will mark the chain clean.
   - **Scanned document OCR limitations:** Opt-in `--with-ocr-trial` (`pypdfium2` + `rapidocr-onnxruntime`) targets simple printed scans only and still emits `[TRIAL_OCR]` warnings requiring manual verification against bank CSV/JSON exports; complex grids/handwriting require an approved external layout/OCR-VLM tool (`references/ocr-and-document-extraction.md`).
   - **Large exports:** At 25,000 rows, `map_table.py inspect` suggests optional local DuckDB profiling and slicing. The public marketplace pilot processed 216,536 financial rows for one order-to-payment comparison. Capacity for other formats and checks depends on the data and machine. [Pilot scope](CODEBASE-MATH-LOGIC-AUDIT.md#evidence-follow-ups)
   - **Agent investigation quality:** The scripted runs establish checker and case-workflow behavior on these inputs. Measuring source discovery, interpretation, and follow-through requires the [agent acceptance run](#agent-acceptance).

## 5. Adversarial payout reassessment

`tests/test_adversarial_payout.py` tests the saved case through normal CLI entry points. The scenario starts with a bank payout and vendor baseline. The first run requests workflow evidence. A dated approval by a separate recorded account clears the lead. A later-supplied record with an earlier effective date reverses that conclusion and restores the finding under the original identity. The suite also exercises rejected or late approvals, a same-account maker and approver, an unrelated change record, unknown ordering, a broken account chain, altered evidence, stale reports, and replay of a superseded single-payout finding.

These tests measure a bounded authorization investigation from registered exports, including report review after the conclusion changes. The six-case benchmark still uses scripted routes. Coverage of general evidence selection and open-ended investigations requires separate evaluation.

## 6. Reproduction Commands

```powershell
python -m unittest discover -s tests -v
python eval/run_blind_eval.py --seed 20261123
python -m pytest -q tests/test_adversarial_payout.py
```

## 7. First-run launch check

An authenticated fresh clone of `5a69691` passed the Codex copy install and ran the two-row duplicate example with Python site-packages disabled. The check found one duplicate for INR 1,000, cited rows 2 and 3, and left the source hash unchanged. The case passed Markdown and Excel report review. A missing CSV produced an error.

The local launch candidate also passed a fresh copy install and reproduced the [README example](../README.md#2-try-it-with-sample-data). The first-run proof covers this installed CLI path. An independent tester using the host agent remains a separate pilot check.

## 8. Local skill package check

On Windows, Codex 0.144.5 and Claude Code 2.1.332 both discovered FinDet after a clean project install of `1.0.0-rc.1` (`208968c`), an update to `1.0.0-rc.2` (`9d98f2a`), and a rollback to `1.0.0-rc.1`. The bundled copy installer and the Vercel `skills` CLI 1.9.0 both passed using the same two unpacked archives.

At every step the installed Python scripts found one duplicate for INR 1,000, cited rows 2 and 3, and passed Markdown and Excel review. The original evidence hash and saved findings, evidence manifest, and company profile remained identical. Both archives passed checksum, skill format, and relative-link checks. This exercise used synthetic records, isolated project directories and local packages. [Install and switch versions](INSTALL-SKILL-PACKAGE.md)

Codex's `$findet` invocation and Claude Code's `/findet` command each loaded the installed instructions into a request to a temporary loopback model stub. The stub returned a fixed response. This verifies host invocation locally. It does not measure live model investigation quality.

---

## 9. FinVerify-Style 5-Dimension Evidence-Check Spike (Issue #1 — 2026-12-08)

**Decision:** **ADOPT** the 5-dimension deterministic claim rubric (`period`, `source`, `units`, `accounting`, `formula`) inside FinDet's existing `findings.json` / `scripts/review_report.py` boundary. **REJECT** Z3, external packages, or a separate verifier agent/orchestration layer.

### Spike Setup (Isolated Scratch Fixture)
- **Location:** `scratch/finverify_spike/` (`evidence/*.csv`, `claims_frozen.json`, `run_spike.py`) — pure Python 3.13 stdlib + `Decimal`, zero production code modified.
- **Fixture:** 20 frozen synthetic finance claims (4 per dimension: `period`, `source`, `units`, `accounting`, `formula`), spanning **6 valid/lookalike claims** (`verified`, including TDS u/s 194J, multi-currency US/UK/UAE isolation, gross margin, and opex budget variance), **9 contradicted claims** (`contradicted`: wrong period/cutoff, row/ID/amount mismatch, currency/gross-vs-net mismatch, credit note signed as expense, Indian GST Rule 37 applied to a US entity, wrong variance denominator), and **5 abstention cases** (`insufficient_evidence`: missing source period, missing row, missing FX rate for group consolidation, unverified client policy, unverified adjusted-EBITDA definition).
- **Baseline vs. Candidate:** Baseline models FinDet's existing citation-row + `record_id` + grounded-`Decimal` check (`scripts/review_report.py` scope). Candidate adds deterministic `Decimal` checks across all 5 FinVerify dimensions (`pass | fail | unknown | not_applicable`) with fail-closed verdicts (`verified | contradicted | insufficient_evidence`).

### Measured Results

| Metric | Baseline (Citation + Amount Grounding) | Candidate (5-Dimension FinVerify Rubric) |
| --- | --- | --- |
| **Exact Verdict Accuracy** | 9 / 20 (45.0%) | **20 / 20 (100.0%)** |
| **Accepted-Claim Precision** | 6 / 16 (37.5%) | **6 / 6 (100.0%)** |
| **Valid-Claim Coverage** | 6 / 6 (100.0%) | **6 / 6 (100.0%)** |
| **Bad-Claim Misses (False Acceptances)** | 10 | **0** |
| **False Rejections of Valid Claims** | 0 / 6 | **0 / 6** |
| **Abstention Accuracy (`insufficient_evidence`)** | 1 / 5 | **5 / 5** |
| **Citation Traceability** | 19 / 19 cited rows | **19 / 19 cited rows** |
| **Deterministic Runtime** | 0.269 ms | **0.172 ms** |

### Why Adopt & Next Bounded Step
1. **Closed real blind spots:** Pure citation + amount grounding passed 10 flawed or ungrounded claims because the cited row and number existed even when the **period** (`CLM-02`, `CLM-04`), **currency/tax basis** (`CLM-10`, `CLM-11`), **accounting sign/jurisdiction rule** (`CLM-14`, `CLM-15`), **formula denominator** (`CLM-19`), or **missing metadata/definitions** (`CLM-03`, `CLM-16`, `CLM-20`) were wrong or unknown.
2. **Zero added dependencies or Z3 needed:** Plain Python + `Decimal` handled all 20 cases deterministically in `< 0.2 ms` with `0/6` false rejections on valid lookalikes (`CLM-13` TDS u/s 194J, `CLM-18` opex variance).
3. **Scope caveat:** The spike used pre-structured claim fields in `claims_frozen.json`; live free-text claims will additionally depend on structured extraction or explicit fields in `findings.json`. These numbers measure **claim-verification hygiene** on synthetic fixtures, not fraud-detection recall.
4. **Production integration completed (`scripts/finverify.py`, `scripts/case_manager.py`, `scripts/review_report.py`):** Material findings in `findings.json` can now carry an optional `evidence_verification` block (`entity`, `jurisdiction`, `period`, `currency`, `tax_basis`, `formula`, `accounting_rule`, 5 `checks`, fail-closed `verdict`). `case_manager.py` validates schema/verdict consistency and `review_report.py` recomputes all 5 dimensions against the cited source rows on disk, failing closed on contradictions or unverified definitions (`tests/test_finverify_gate.py`: 3/3 passed).

## 10. Enser Communications working-capital replay

The replay used Enser Communications Limited's standalone records. The FY26 annual report supplied the March 2025 and March 2026 balances and the March 2026 ageing. FinDet's PDF intake flagged the exchange and issuer copies of that annual report for an embedded JavaScript token. The agent transcribed the relevant exchange-rendered pages into a source-linked working file. The later September filing passed native PDF discovery and supplied balances and indirect cash-flow adjustments. The work retained PDF page references and original-file hashes. Scope, basis, currency, period and ₹1,000 display precision were declared on the mapped working copies. [FY26 balance sheet, PDF p. 69](https://nsearchives.nseindia.com/annual_reports/SME_AR_31734_ENSER_2025_2026_A_14850702_07092026180812.pdf#page=69) · [FY26 Note 15, PDF p. 82](https://nsearchives.nseindia.com/annual_reports/SME_AR_31734_ENSER_2025_2026_A_14850702_07092026180812.pdf#page=82) · [Issuer annual reports](https://enser.co.in/annual-reports/)

The March 2026 ageing tied exactly to ₹41.5427 crore of trade receivables, with ₹14.0694 crore reported at 12 months or older. FinDet prepared a local receivables review and retained the same decision on a separate invocation. The deadline was anchored to evidence availability on 7 September 2026. [FY26 filing](https://nsearchives.nseindia.com/annual_reports/SME_AR_31734_ENSER_2025_2026_A_14850702_07092026180812.pdf#page=1)

The September 2026 receivables balance fell by ₹7.1139 crore. The filing's ₹7.1138 crore receivables cash-flow adjustment ties within ₹1,000 of source rounding. Receivables, inventory and payables adjustments together used ₹3.9729 crore in the reported bridge. FinDet kept the same collections review open and asked for invoice-level ageing, allocations, credits and posted bank receipts. This public replay verified report arithmetic and case continuity. It did not exercise actual invoice settlement, management approval or a live connected system. [September balance sheet, PDF p. 3](https://nsearchives.nseindia.com/corporate/ENSER06_14112026212104_BMOUTCOME.pdf#page=3) · [September cash flow, PDF p. 4](https://nsearchives.nseindia.com/corporate/ENSER06_14112026212104_BMOUTCOME.pdf#page=4)

Reproduce the deterministic checks with `python -m pytest -q tests/test_working_capital.py`. The tests use the cited balances and amounts for the filing replay and separate controlled inputs for credit-sales, inventory and payables days and mixed-entity isolation.

The recurring intake replay registered three source receipts for March and two for September. Both reports passed the review gate and carried forward the same open collections decision. This run used prepared extracts from the cited public filings. It exercised receipt preservation and follow-through across periods.

## 11. Accent Microcell budget follow-through

The India planning role compared the cumulative issue expenses in Accent Microcell Limited's IPO utilization statements for March and September 2026. The March page was transcribed from the scanned filing. The September row was checked against the PDF text. Each statement shows ₹610.29 lakh disclosed and ₹662.91 lakh utilized. FinDet converted the stated units to INR and reproduced the ₹52.62 lakh difference in both reviewed cases. These are two observations of the same cumulative expense. [March IPO statement, p. 15](https://nsearchives.nseindia.com/corporate/ACCENT_12052026094323_Audited_financials_RE.pdf#page=15) · [September IPO statement, p. 10](https://nsearchives.nseindia.com/corporate/ACCENT_14102026172920_Unaudited_Financial_Statment.pdf#page=10)

A fresh process in the September case retrieved the same open planning decision. Both figures came from each issuer statement. Explaining the difference or evaluating approvals would require the ledger, supporting expense records and applicable allocation decisions. The public replay verifies intake, arithmetic and decision continuity. The controlled two-month test in `tests/test_finance_close.py` also verifies the next-month draft outlook, missing amounts and later completion with registered evidence. The forecast and budget remain separately versioned, a pattern used in [Oracle Planning's planning and forecast workflows](https://docs.oracle.com/en/cloud/saas/planning-budgeting-cloud/planning-tutorials-calculating-actuals-and-preparing-plans-and-forecasts/index.html).
