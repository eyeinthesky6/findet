# Architecture decisions and rejected alternatives

## ADR-001 — Skill-first, not SaaS-first
**Chosen:** Portable local agent skill. **Why:** Immediate access for users already on Claude/Codex; low infrastructure and onboarding friction.
**Deferred:** Polished hosted SaaS, desktop installer, hosted MCP. Revisit after demonstrated investigation quality and user demand.

## ADR-002 — Investigation-first, not scan-everything-first
**Chosen:** User concern → Case Brief → hypotheses → targeted evidence → autonomous analysis → findings checkpoint. **Why:** Lower noise, clearer value and limited sensitive data exposure.
**Alternative:** Universal blind financial scan. Retain as explicit general-review mode, not default.

## ADR-003 — Deterministic verification, LLM investigation
**Chosen:** LLM chooses investigative steps, interprets context and challenges hypotheses. Deterministic tools perform financial arithmetic and matching. Statistical classifiers are lead generators only.
**Rejected:** LLM-only arithmetic or universal fraud probability model.

## ADR-004 — Local-first case persistence
**Chosen:** Simple structured files and append-only journal before adding SQLite. **Why:** Inspectable, portable, resumable, minimal dependencies.
**Deferred:** Database server, cloud sync, shared multi-tenant state.

## ADR-005 — Reuse before build, but prove value
**Candidates:** ForensiQ, Reconify, LedgerLens, PyOD, existing financial statement skills. No tool is approved yet. Avoid duplicated parsers, owners, reconciliation logic and state managers.
**Rule:** Adopt only after license, security, accuracy, portability and benchmark review.

## ADR-006 — Privacy and consent
No automatic data uploads or telemetry; original evidence read-only. Model-provider data processing must be disclosed. Feedback export requires preview and affirmative approval.

## ADR-007 — Evaluation before feature expansion
Use synthetic accounting cases with known ground truth, benign lookalikes and incomplete evidence. Report precision, recall, top-five finding usefulness, false positives, source traceability, autonomy and state recovery.

## ADR-008 — Narrow validated claims, broad investigative literacy
The agent may reason about many leakage categories but only claim verified detection procedures for benchmarked domains. No fraud accusation or certification claim.

## ADR-010 — V0 stdlib verification toolkit & OSS adoption verdicts (2026-11-23)
**Chosen:** Implement all V0 case state (`scripts/case_manager.py`) and deterministic verification checks (`scripts/verify_checks.py`) in pure Python 3.9+ standard library with `Decimal` arithmetic.
**OSS verdicts (per source inspection in `docs/OSS-EVALUATION-RESULTS.md`):**
- **ForensiQ:** Rejected as dependency/fork (heavy UI/AI stack, India/Tally coupling, 3 commits); generic concepts (word-boundary cash exclusion, vendor name normalization, shared bank/tax ID checks) reimplemented independently in stdlib.
- **Reconify:** Deferred (MIT Go binary adds install friction; bounded subset-sum matching independently implemented in `scripts/checks/matching.py`). Wrap optionally later only if >100k-row performance requires it.
- **LedgerLens:** Deferred (upstream GitHub returned 404; float arithmetic in `jet.py`; GL-only scope).
- **PyOD:** Deferred (heavy scientific deps; no measured top-5 recall gap on V0 cases).
- **Synthetic CFO:** Do not bundle or redistribute (dataset terms prohibit redistribution/competing-product eval); FinDet ships an MIT deterministic generator under `eval/`.

## ADR-011 — Anti-gap task ledger, company profiles & declarative recipes (2026-11-23)
**Chosen:** Persist verbatim user inputs (`user-inputs.jsonl`), a structured task ledger (`tasks.json`), a deterministic exact-boundary `check-gaps` gate in `scripts/case_manager.py`, cross-month company memory (`scripts/profile_manager.py`, wired into `map_table.py`, `verify_checks.py --profile-dir`, and `triage.py --profile-dir` for `benign_exceptions`), and typed declarative JSON rule recipes evaluated by `scripts/checks/finance_ops.py`.
**Rejected:** Relying purely on LLM context compaction to remember constraints/tasks, storing PDF passwords in reusable presets, or letting agents dynamically generate new `SKILL.md` / Python rule files on the fly (which risks hallucinated tax rules, skill-routing bloat, and unverified float math).

## ADR-012 — Competitive CFO/GL parity, Indian statutory precision, `python-calamine` & opt-in trial OCR (2026-11-23)
**Chosen:**
1. Keep FinDet's core 100% pure Python 3.9+ stdlib (`Decimal` math only), adopting high-value patterns from competitive Virtual CFO and GL reconciliation skills without bundling heavy OSS engines (`Reconify`, `ForensiQ`, `LedgerLens`, `PyOD`). Added 13-week rolling CFO cash flow & runway modeling (`cfo-cashflow`), segregation-of-duties (`self_approved_transaction_sod`), >30d backdated posting (`backdated_entry_anomaly`), GL manual journal imbalance (`unbalanced_journal_entry`), period-end manual spikes (`period_end_journal_spike`), and `N >= 300` Nigrini First-Two-Digits Benford testing (`benford_first_two_digits_anomaly`).
2. Tighten Indian statutory precision: official GSTN Mod-36 GSTIN check-digit validation (`is_valid_indian_gstin`), RBI IFSC format checks (`invalid_vendor_ifsc`), PAN 4th-char entity helper (`indian_pan_entity_type`), CGST Sec 17(5) blocked-credit screening (`gst_sec17_5_blocked_credit_risk`), CGST Rule 37 180-day unpaid ITC check (`gst_rule37_unpaid_180d_itc_risk` with RCM first-proviso & TDS/on-account lookalike guards), Sec 40A(3) ₹35,000 GTA exception (`sec_40a3_gta_35k_exception`), and MSME Sec 43B(h) Micro/Small scope guard filtering Medium/Trader suppliers (`msme_43bh_non_applicable_excluded`).
3. Keep `python-calamine>=0.2.0` (MIT) optional inside `requirements-optional.txt` for `.xlsb` and `>= 2 MB` Excel acceleration, and isolate experimental CPU OCR (`pypdfium2` + `rapidocr-onnxruntime`) behind a separate opt-in `requirements-ocr-trial.txt` (`--with-ocr-trial` / `--ocr-trial`) alongside an explicit OCR/OCR-VLM evaluation reference (`references/ocr-and-document-extraction.md`) requiring user consent before installation.
**Rejected:** Bundling PyTorch/Transformers/vLLM OCR-VLMs or native Go binaries into FinDet's default skill install.

## ADR-013 — Optional `duckdb` & `rapidfuzz` scale pack for high-volume SMBs (2026-11-23)
**Chosen:** Recognize that small companies (D2C, retail, B2B distribution, Razorpay/UPI, annual Tally/GSTR-2B ledgers) regularly exceed 25,000–500,000+ rows. Expose MIT-licensed `duckdb>=1.1.0` and `rapidfuzz>=3.9.0` immediately via `requirements-scale.txt` and `install_skill.py --with-scale-libs` (explicit user approval required), surface automatic `scale_advisory` in `map_table.py inspect` at `>= 25,000` rows, dispatch `finmath.id_similarity`/`name_similarity` to `rapidfuzz` automatically when installed (keeping `max(ratio, token_sort_ratio)` with stdlib fallback), and provide read-only `extract_optional.py duckdb-profile` / `duckdb-query` (blocking DDL/DML/IO/stacked SQL).
**Rejected:** Treating >25k–100k+ row volume as "enterprise-only" or gating `duckdb`/`rapidfuzz` behind an artificial wait when both libraries are mature MIT packages that accelerate real SMB workloads immediately.

## ADR-014 — No case-directory encryption; support the documents a company normally uses (2026-12-04)
**Decided by the product owner:**
1. **Case-directory encryption is not required.** Cases rely on operating-system access controls and on the user keeping them in a private folder that is not synced. FinDet will not build encrypted case storage.
2. **Support the documents a company normally uses:** spreadsheets (`.csv`, `.tsv`, `.xlsx`, `.xlsm`, `.xls`, `.xlsb`, `.ods`, HTML/XML `.xls`), PDFs (digital and scanned), Word documents, images of invoices and receipts, plain text, email and structured exports (`.json`, `.jsonl`).
3. **Scanned PDFs are read on demand**, when the agent or the user needs one.
4. **Other file types are out of scope.** Ask for a standard export instead of adding a parser for database backups, proprietary ERP files or media.

**Implemented:** Word documents (`.docx`, `.docm`, legacy Word 97-2003 `.doc`; main-body text and tables; macros and embedded objects are never opened; password-protected Word files are refused; a Word file that holds only pictures and no text is refused as `[WORD_IMAGES_ONLY]` because its content could not be cited), images (PNG, JPEG, WEBP, BMP, TIFF; multi-page TIFF; `.tif`; `.tiff`; HEIC photos need export as JPEG), scanned PDFs and printed photographs/scans read on demand after opt-in `--ocr-trial`, with every OCR result flagged unverified (`[TRIAL_OCR]`); the optional local OCR pack needs explicit permission to install (`references/ocr-and-document-extraction.md`). `invoice-forensics` separately inspects document metadata on PDFs and images.

## ADR-015 — Keep case evidence and scoped company state in their existing owners

Case files retain the original evidence references, registered hashes, investigation history and reviewed findings. SQLite retains reusable company semantics, snapshots, decisions and evidence requests. To reuse a decision in a scoped brief, use its explicit review scope or the single-scope case it belongs to. Unscoped historical work stays available in the company workspace.

The agent discovers sources and interprets business meaning. Deterministic code enforces scope, calculation, evidence review and permissions. Evidence collection stays read-only. FinDet can prepare work locally and uses an explicit approval policy for authorized external actions. [Implementation roadmap](ROADMAP.md#india-first-execution-order)

## Open decisions
Release audience, license and commercial terms for the [versioned Agent Skills package](GTM-STRATEGY.md#4-distribution-and-updates). The package works locally, with the release channel and any host listings still to be chosen. Hosted MCP depends on a confirmed need for a remotely executable tool.

Performance and context budgets above 50k rows.
