# Phase 1 & Phase D — Source-Level OSS Evaluation Results

**Inspection date:** 2026-11-23  
**Policy:** Per `docs/OSS-EVALUATION.md` and `docs/ADR-009-SELF-CONTAINED-SKILL.md`, external dependencies are adopted only when source inspection and measured benchmark gaps prove benefit exceeding complexity.

---

## Summary Matrix

| Candidate | Version / Commit | License | Runtime / Deps | Decision | Basis |
| --- | --- | --- | --- | --- | --- |
| **Reconify** | `v0.7.0` (`2ca491fd`, pushed 2026-10-08) | MIT | Go 1.25+, `excelize/v2`, `modernc.org/sqlite`, `cobra`, `huh/v2` | **DEFER** (optional future wrap for >100k-row matching) | Clean integer minor-unit math and bounded subset-sum, but external Go binary friction; reconciliation != fraud legitimacy. |
| **ForensiQ** | `df7d73d4` (pushed 2026-07-23, 3 commits) | MIT | Python + `pandas`, `PySide6`, `reportlab`, `pdfplumber`, `openpyxl`, `python-docx` | **REJECT** as dependency/fork | Heavy desktop/UI/AI stack, India/Tally hardcoding (`PAN`/`GSTIN`/`TDS`), overlapping ownership. Useful generic ideas studied and reimplemented cleanly in stdlib. |
| **LedgerLens** | PyPI `0.3.0` (`yuzonglinsam/ledgerlens` returned HTTP 404) | MIT | Python >=3.9, `numpy`, `pandas`, `scipy`, `openpyxl` (+ optional `streamlit`) | **DEFER** | Upstream GitHub returned 404; `jet.py` uses `float` rather than `Decimal`; GL/Benford scope only. |
| **PyOD** | `v3.6.9` (`e9d86709`, pushed 2026-11-22) | BSD-2-Clause | Python + `numpy`, `scipy`, `scikit-learn`, `numba`, `joblib` | **DEFER** | Heavy compiled stack; statistical outliers != fraud; FinDet V0 achieved 100% recall and 0 lookalike FPs without ML. |
| **Financial Statement Review Skills** | `5b0206b1` (pushed 2026-05-29) | MIT | Python + Claude Code skill layout | **REFERENCE ONLY** | Helpful structural example (`SKILL.md` + `references/` + `scripts/`); annual FS tie-out scope differs from forensic screening. |
| **Synthetic CFO** | Client `31bb9ae5` / PyPI `0.2.3`; Terms 2026-11-23 | MIT (client); **Restrictive Terms** (datasets) | Python >=3.8 stdlib client (`SCFO_API_KEY` required to generate) | **DO NOT BUNDLE** (optional local user hook) | Sample/free tier prohibits file redistribution and competing-product evaluation; FinDet ships its own MIT generator in `eval/`. |

---

## Detailed Source Notes & Attribution

### 1. Reconify (`https://github.com/reconifyhq/reconify`)
- **Inspected artifacts:** `go.mod`, `skills/README.md`, `.agents/README.md`, `engine/matching/match_subset_sum.go`.
- **Strengths verified:** Uses `int64` minor-unit amounts (avoiding floating-point drift), deterministic bounded subset-sum (`max_candidates`, `max_subset_size`, `max_alternatives`, `timeout_ms`), optional disk-backed SQLite indexing for scale, and clean multi-harness skill distribution (`.agents/`, `.claude/`, `.codex/`).
- **Why deferred:** Adds an external Go binary installation gate for end users, and focuses on accounting reconciliation rather than vendor/delivery legitimacy. FinDet independently implemented bounded subset-sum in pure Python stdlib (`scripts/checks/matching.py`) and aligned `SKILL.md` + `agents/openai.yaml` with cross-harness conventions.

### 2. ForensiQ (`https://github.com/pradeeppatra107-lab/ForensiQ`)
- **Inspected artifacts:** `requirements.txt`, `correlation/matcher.py`, `engine/tests/duplicate_transaction.py`, `engine/tests/vendor_risk.py`.
- **Strengths verified:** `matcher.py` and `vendor_risk.py` use `Decimal` and `difflib.SequenceMatcher`; `duplicate_transaction.py` documents a real-world word-boundary `\bcash\b` exclusion so petty cash does not flood duplicate alerts without accidentally excluding names like "Cashew Traders".
- **Why rejected as dependency/fork:** Bundles a PySide6 desktop GUI, custom AI copilot, SQLite persistence, and India-specific Tally/GST/TDS/PAN schemas across a 3-commit repository. Adopting it would violate ADR-009 (single state owner, minimal dependencies, portable skill). FinDet independently reimplemented jurisdiction-neutral versions of word-boundary cash exclusion, corporate suffix stripping, and shared bank/tax ID screening in Python stdlib.

### 3. LedgerLens (`https://pypi.org/project/ledgerlens/`)
- **Inspected artifacts:** PyPI `0.3.0` metadata and `bdist_wheel` contents (`__init__.py`, `jet.py`, `datasets.py`, `LICENSE`). Upstream URL `https://github.com/yuzonglinsam/ledgerlens` returned HTTP 404 on 2026-11-23.
- **Strengths verified:** Clean Python API covering 13 GL journal-entry tests (`unbalanced_entries`, `weekend_holiday_postings`, `round_amounts`, `just_below_threshold`, `period_end_cutoff`, `backdated_entries`, `user_anomalies`) plus Nigrini Benford tests and Beneish/Altman/Piotroski scores.
- **Why deferred:** Upstream repo 404 prevents full source-history audit; `jet.py` uses `pandas`/`numpy` floating-point math (`Decimal` absent in `jet.py`); and FinDet V0 targets vendor-payment and revenue/dispatch screening before GL-wide Benford analytics.

### 4. PyOD (`https://github.com/yzhao062/pyod`)
- **Inspected artifacts:** `requirements.txt`, `pyod/utils/ad_engine.py`, `pyod/mcp_server.py`, `pyod/skills/od_expert/`.
- **Why deferred:** Requires `numpy`, `scipy`, `scikit-learn`, and `numba`. On FinDet's blind evaluation suite (`docs/EVALUATION-RESULTS.md`), deterministic domain checks achieved 100% verifiable scheme recall and 0 lookalike false positives without statistical outlier scoring. Revisit only if Phase 5 field pilots surface high-volume GL datasets where ranked multivariate outliers improve top-5 discovery.

### 5. Synthetic CFO (`https://github.com/syntheticcfo/syntheticcfo`)
- **Inspected artifacts:** `LICENSE`, `README.md`, PyPI `0.2.3`, and terms/sample pages at `https://app.syntheticcfo.com/terms` and `https://app.syntheticcfo.com/sample`. HuggingFace API (`syntheticcfo/synthetic-cfo-sample`) failed TLS connection reset (`WinError 10054`) from this test environment.
- **Decision:** Keep completely optional and unbundled. Users who independently download the public sample (seed `20260801`, 12,028 rows, 38 fraud labels) under its non-commercial research terms can reference it locally, while FinDet ships its own MIT-licensed deterministic generator in `eval/generate_synthetic_cases.py`.

---

## 6. Issue #30 Reuse-First Spikes: Cardinal, PyOD & Splink (2026-12-10)

| Candidate | Version / License | Observed Footprint & Deps (PyPI / Local Spike) | Verdict & Evidence |
| --- | --- | --- | --- |
| **Cardinal (`ocdscardinal`)** | `0.0.9` / MIT | Python `>=3.11`, prebuilt `win_amd64` wheel (`415,693 bytes` installed, 0 runtime deps). Installed & tested in isolated venv (`scratch/oss_spike/.venv`). | **DEFER from default / OPTIONAL OCDS coverage only.** Local Python test (`0.858 ms` on 2-line OCDS JSONL) confirmed `ocdscardinal` v0.0.9 Python bindings only expose `coverage(file)` (JSONL field counts), **not** the procurement red-flag indicators (which live in the separate Rust `cardinal-rs` CLI and require OCDS JSONL rather than SME CSV/XLSX files). FinDet's pure-stdlib `procurement.py` + `process_gaps.py` cover private-SME bid collusion, threshold splitting, and missing receipts with zero deps. |
| **PyOD** | `3.6.9` / BSD-2-Clause | Pure-Python wheel (`421 KB`), but pulls heavy compiled stack (`numpy`, `scipy`, `scikit-learn`, `numba`, `joblib`, `matplotlib`). | **RETAIN DEFER / OPTIONAL ONLY.** Anomaly scores are prioritization leads only, not deterministic `Decimal` proof; revisit only if high-volume field pilots show unmet GL outlier recall. |
| **Splink** | `5.0.0` / MIT | `2.19 MB` wheel requiring `duckdb>=0.9.2`, `pyarrow>=18.0.0`, `sqlglot>=17.6.0`. | **RETAIN DEFER / OPTIONAL ONLY.** FinDet's optional `requirements-scale.txt` (`duckdb` + `rapidfuzz`) already provides entity similarity and large-export querying without `pyarrow` + `sqlglot`. |
