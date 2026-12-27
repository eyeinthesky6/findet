# Phase 1 & Phase D — Source-Level OSS Evaluation Results

**Inspection date:** 2026-11-23  
**Policy:** Per `docs/OSS-EVALUATION.md` and `docs/ADR-009-SELF-CONTAINED-SKILL.md`, external dependencies are adopted only when source inspection and measured benchmark gaps prove benefit exceeding complexity.

---

## Finished accounts and departmental tools, 26 December 2026

**Keep the standard install dependency-free.** The agent chooses what the records mean and whether existing accounts can be reused. Use [the comparison and decision workpapers](../references/department-analysis.md) for mapped arithmetic and [the existing financial tools](ARCHITECTURE.md#financial-tools) for specialist checks. A fast comparison on the wrong fields is a false reassurance.

### What actually ran

The same [test](../tests/test_department_analysis.py) supplied three small synthetic CSV pairs with different languages, keys, column names and units. A map named the key and two measures, identified a competing field, and cited an independently inspected example. No company rule, translation dictionary or business keyword was used by the join. These were my reconstructions of the owner's examples. No private Dhanvika records were used.

| Synthetic record pair | Exact Python | Restricted DuckDB 2.0.1 |
| --- | --- | --- |
| Workshop | 20 units difference | Same |
| German clinic | 3 hours difference | Same |
| Spanish transport | 90 km difference and one unmatched trip | Same |
| Ordered substituted for accepted | Zero numerical difference, evidence hold | Same |
| Nonexistent column | Reject map | Same |
| Large exact values above the binary-float integer limit | Preserved a difference of 0.000002 | Same |

A separate test reported every one of 18 invalid rows in 240 by original line, plus duplicate keys on the other side. No partial total was offered. The reader checks structure and numeric validity. It cannot detect an omitted page without a population control, prove a witness is independent, or recover missing source material. A broken CSV with ambiguous record boundaries stops at the first uncertain line.

Median elapsed seconds on the Windows development host, three alternating runs per engine. Each side had unique eight-digit keys. Every hundredth key differed by one. This includes reading and validating both files, indexing source rows and producing the result in memory. It excludes writing the report, agent interpretation and installation. Both engines found exactly the planted differences.

| Rows per side | Python | DuckDB |
| ---: | ---: | ---: |
| 100 | 0.0031 | 0.0294 |
| 25,000 | 0.1726 | 0.2641 |
| 100,000 | 0.7261 | 0.9969 |

The shared reader already builds keyed data. Handing those arrays to a database for a one-to-one match adds work. This test says little about native scans, repeated queries, aggregation, Parquet or a large many-way join. Keep the existing bounded SQL path for that work. No old check was retired. Both mapped paths currently materialize inputs. Do not describe them as streaming or unlimited.

### External adoption decisions

| Source | Use and limit |
| --- | --- |
| [DuckDB](https://github.com/duckdb/duckdb) | Reuse the restricted connection, resource limits and external-access lock. Fixed SQL with bound arrays and decimal quantities. The core comparison also runs without DuckDB. |
| [NumPy Financial](https://github.com/numpy/numpy-financial) | Reuse the library's payment function with Decimal inputs via the optional finance extra. Version 1.0.0 was tested from a development-only directory. Level payments, explicit monthly rate, principal tie and final rounding adjustment. Use the actual lender schedule when terms differ. No silent installation. |
| [pdfplumber](https://github.com/jsvine/pdfplumber) | Keep the existing optional digital PDF reader. A synthetic three-line invoice preserved the ID, USD 250.00 and quantity 35 with page and line numbers in a local 0.11.11 run. This does not validate scan accuracy. |
| [Docling](https://github.com/docling-project/docling) | Evaluate difficult scans separately with held-out transcriptions, private processing, model licensing and a measured error rate. No scan deployment or accuracy claim. |
| [hledger](https://hledger.org/) | Consider a separate development verifier for agent-mapped journals when no finished books exist. No installation or import. Recheck the [GPL terms](https://github.com/hledgerorg/hledger/blob/main/LICENSE) before distribution. |
| [StatsForecast](https://github.com/Nixtla/statsforecast) | Defer statistical fitting. Two or three observed months cannot establish seasonality or performance against a naive forecast. Keep assumptions explicit until rolling backtests are possible. |
| [OpenFPA](https://github.com/JeffBrines/openfpa) and [Anthropic's modelling skill](https://github.com/anthropics/financial-services/blob/main/plugins/vertical-plugins/financial-analysis/skills/3-statement-model/SKILL.md) | Reuse the ideas of frozen assumptions, opening balance continuity, forecast-to-actual comparisons and linked cash checks. Avoid a second company store and workbook framework. FinDet's simplified statements are pre-tax and require explicit schedules. These other products were source comparisons only. |
| [Open Money](https://github.com/bankopen/finance-skills/tree/main/approval-routing), [Finic](https://github.com/finic-ai/fraud-investigation-skills) and [India Compliance](https://docs.indiacompliance.app/docs/gst-reports/gst_ims) | Use effective delegation, traceable status changes and corroboration as investigation methods. No default tax treatment, live posting, compliance certification or portal mutation. [Filing stays disabled](ROADMAP.md#tax-evidence-and-future-filing-boundary). |

### Reproduce and roll back

Run `python -m pytest -q tests/test_department_analysis.py tests/test_scenario_plan.py`. Optional tests require the corresponding library in the selected interpreter. The [blind trial report](audit/2026-12-26-department-trials.md) records the separate end-to-end evidence. Earlier installations can continue to read the existing case format. Keep the original scripts, references and playbooks together when restoring an older release. Preserve the private case and JSON workpapers, and do not rely on an old build to enforce the new follow-up checks.

## Saffron owner simulation · 25 December 2026

Three fresh sessions using integrated build `8a9cecf` independently found the simulated excess payment, beneficiary change, missing approval, underbilling and post-exit payment. All three ordinary owner cases lacked department receipts. The [trial and restart results](audit/2026-12-25-saffron.md) record the difference between checked answers and department coverage, the subsequent handoff correction and its limits.

## Business Bench · 17 December 2026

Keep the simulator for development only. The [first founder trial](audit/2026-12-17_business-bench.md) matched all 202 document decisions on seed 17. Three weekend checklist dates differed. In the [Hermes trial](audit/2026-12-17_hermes-business-bench.md) on seed 43, the first answer identified three of seven holds. The close stayed open for good reasons and the margin arithmetic checked out, but figures reached the owner after failed internal reviews. The [25 December verification](audit/2026-12-25_hermes-continuation.md) separates the Friday handoff and restart from those initial findings. This variation makes the simulator useful for catching missed work. Neither trial demonstrates that an owner’s action changed the outcome.

## Finance team coordination and approvals

Research update, 15 December 2026. This extends the [department coordination audit](audit/2026-12-15_department-coordination_architectural_review.md) on the local checkout based on `73dfb0c`. The older reconciliation and forensic evaluations continue below.

**Decision.** Use OfinTech Desk as the first implementation reference. Preserve the portable FinDet skill, SQLite history and the user's existing finance systems. Borrow the distinction between a proposed view, a decision, approval to act and a verified outcome. Give each a durable connection to the same business event. No replacement runtime or database has earned adoption in this review.

### What the strongest implementations do

| Reference and evidence | What FinDet should learn | Boundary |
| --- | --- | --- |
| **OfinTech Desk** · [team execution](https://github.com/OfinTech/ofinTech-Desk/blob/19e466acb6eaf697261facaffbf5572af6651e28/engine/desk_engine/studio/teams.py#L539-L553), [handoff test](https://github.com/OfinTech/ofinTech-Desk/blob/19e466acb6eaf697261facaffbf5572af6651e28/engine/tests/test_agent_studio_teams.py#L433-L453) | Pass only required results into the next step. Keep each agent's access separate. The test has a report consume reconciliation data while excluding unrelated spend results. | Use the existing host for parallelism. Preserve valid shared results even if a narrower role lacks the inputs to reproduce them. |
| **OfinTech Desk** · [approval check](https://github.com/OfinTech/ofinTech-Desk/blob/19e466acb6eaf697261facaffbf5572af6651e28/engine/desk_engine/studio/review.py#L278-L294), [claim](https://github.com/OfinTech/ofinTech-Desk/blob/19e466acb6eaf697261facaffbf5572af6651e28/engine/desk_engine/approvals.py#L154-L188), [changed-data test](https://github.com/OfinTech/ofinTech-Desk/blob/19e466acb6eaf697261facaffbf5572af6651e28/engine/tests/test_agent_studio_approvals.py#L495-L524) | Recheck the actual work, recipients, data and continuing authority when an approved action is taken. Consume each approval once. | Its [dataset fingerprint](https://github.com/OfinTech/ofinTech-Desk/blob/19e466acb6eaf697261facaffbf5572af6651e28/engine/desk_engine/studio/review.py#L96-L101) covers the whole workspace. In a large finance case, unrelated changes would prompt unnecessary reviews. Scope the check to the decision and its dependencies. |
| **OfinTech Desk** · [memory test](https://github.com/OfinTech/ofinTech-Desk/blob/19e466acb6eaf697261facaffbf5572af6651e28/engine/tests/test_memory.py#L37-L72) | A proposed rule stays out of active context until approved. The response records which memory was used. | Carry the relevant FinDet topic and revision into recommendations. Keep observations and unconfirmed suggestions available as such. |
| **Open Money** · [company context](https://github.com/bankopen/finance-skills/blob/8cbec39ce6c121c8d91cd637e8e09f2ba812e5f4/finance-context/SKILL.md#L12-L28), [approval routing](https://github.com/bankopen/finance-skills/blob/8cbec39ce6c121c8d91cd637e8e09f2ba812e5f4/approval-routing/SKILL.md#L20-L28) | Reuse entity, system and delegation details. If applicable approval rules conflict, preserve both, show the conflict and ask the responsible person. | These are instructions. [Open labels the India pack a draft](https://open.money/skills). Never use a skill's default as the customer's approved policy. |
| **openfpa** · [driver sensitivity](https://github.com/JeffBrines/openfpa/blob/2b41a9e8691cd2b70b9fd08bcb2a88fdab3a30a3/pyfpa/bootstrap/diagnostics.py#L257-L285), [ranking](https://github.com/JeffBrines/openfpa/blob/2b41a9e8691cd2b70b9fd08bcb2a88fdab3a30a3/pyfpa/bootstrap/diagnostics.py#L452-L456), [test](https://github.com/JeffBrines/openfpa/blob/2b41a9e8691cd2b70b9fd08bcb2a88fdab3a30a3/tests/test_bootstrap.py#L188-L199) | Ask first about assumptions that could change the lowest projected cash balance. For a hire, compare plausible collection dates and the first full payroll before asking for more data. | The code imposes scenario sizes and uses floating point. Derive ranges from actual terms or clearly labelled assumptions, preserve exact money checks and consider non-cash consequences. |
| **Anthropic financial services** · [month-end agent](https://github.com/anthropics/financial-services/blob/18162e3e891fc005e5e44523e392e73a1a202da8/plugins/agent-plugins/month-end-closer/agents/month-end-closer.md#L7-L32) | Give each role a clear deliverable, the next reviewer and a stopping point. Assemble a package for controller review. | A role template is guidance. It cannot by itself reconcile two concurrent decisions. |
| **Financial claim audit agent** · [verification code](https://github.com/Ghazaleh-Ramezani/financial-claim-audit-agent/blob/35af3fd6298f13047439cbfa6125a4158597c3ad/app/verify.py#L128-L189) | Check that the cited version was available on the requested date and that the amount represents the correct quantity, such as a prior balance versus a change. | The caller must supply the correct scope and version indexes. This is a filing example. No reusable license was established in this review. |

### Patterns outside finance agents

- **Conflicting views.** Loomio separates [a participant's position and reasons](https://github.com/loomio/loomio/blob/f1c30c2f59a5452920f6a093ade541b608cdc1a5/app/models/stance.rb#L63-L92) from [the recorded outcome and review date](https://github.com/loomio/loomio/blob/f1c30c2f59a5452920f6a093ade541b608cdc1a5/app/models/outcome.rb#L58-L70). Use that structure for Strategy and Treasury. Preserve who disagreed and why. The CFO recommends under the owner's direction. Do not resolve finance decisions by majority vote.
- **Retries and revisions.** [Stripe's API](https://docs.stripe.com/api/idempotent_requests) checks whether repeated requests with one key have the same parameters. In FinDet, a genuine retry can return the earlier receipt. A changed proposal must be distinguishable from a retry even when both concern the same branch opening.
- **Shared work.** Dagster records [input and computation versions](https://github.com/dagster-io/dagster/blob/b563349e690130697a3ecd9718f356110e2ee4a1/python_modules/dagster/dagster/_core/definitions/data_version.py#L92-L109) and explains [why dependencies went stale](https://github.com/dagster-io/dagster/blob/b563349e690130697a3ecd9718f356110e2ee4a1/python_modules/dagster/dagster/_core/definitions/data_version.py#L587-L625). Reuse a Treasury result when scope, inputs, assumptions and method still match. If Strategy lacks access, show that limitation locally. Leave the earlier completed check intact.
- **Time.** [XTDB distinguishes effective time from recording time](https://docs.xtdb.com/about/time-in-xtdb.html). Answer both “what applied on 29 April?” and “what did we know on 29 April?” Keep both dates in SQLite. Avoid picking the last inserted record when an old policy is entered late.
- **Authority.** ERPNext uses [company-specific authorization rules](https://github.com/frappe/erpnext/blob/8a6609f0d85f5448aa60fc793fda5b74899d7b6e/erpnext/setup/doctype/authorization_control/authorization_control.py#L24-L89) and [tests identity and role scope](https://github.com/frappe/erpnext/blob/8a6609f0d85f5448aa60fc793fda5b74899d7b6e/erpnext/setup/doctype/authorization_control/test_authorization_control.py#L28-L62). FinDet also needs filing registration when relevant. A missing registration on a tax-sensitive action needs resolution. A group cash view can be explicitly broader.

### What commercial products demonstrate publicly

| Source | Useful product behaviour | Evidence limit |
| --- | --- | --- |
| [Ramp Bill Pay](https://support.ramp.com/bill-pay-approvals/) and [Zoho Books India](https://www.zoho.com/in/books/help/transaction-approval/transaction-approval-workflow.html) | Separate approval from release. Distinguish consequential edits from routine updates. Let an owner reject, amend and resubmit. | Documented workflows. No authenticated product run. |
| [Numeric thresholds](https://help.numeric.io/articles/1681710724-setting-thresholds-for-flux-reports) and [task reminders](https://help.numeric.io/articles/4740715273-overdue-task-nudges-automated-reminders) | Entity and account thresholds, change history, grouping reminders by person and skipping blocked work. Keep FinDet's explicit task dependencies. | Indexed help articles. Direct retrieval failed. No implementation inspection. |
| [Microsoft Dynamics 365 reconciliation](https://learn.microsoft.com/en-us/dynamics365/finance/general-ledger/acct-rec-agent) | Keep exception history and distinguish what the user, automation and agent did. | Microsoft documents this as a preview. |
| [OpenAI Accounting](https://help.openai.com/en/articles/20001709-using-chatgpt-for-accounting-work) and [Anthropic finance agents](https://www.anthropic.com/news/finance-agents) | Reuse host skills and authorized connectors. Check the provider before retrying an uncertain outcome. | Host guidance and templates. No proof of portable cross-month decisions. |
| [Basis](https://www.getbasis.ai/role/cfo) and [Campfire](https://campfire.ai/ai-hub) | Reuse mapping and policy context between workflows. Make a useful one-off investigation repeatable under existing permissions. | Vendor descriptions. No independent performance or reliability evidence. |
| [FoundrCFOs](https://foundrcfos.com/) and [Open Money](https://open.money/agents) | Indian alternatives combine ongoing finance work with human sign-off or banking access. Distinguish the responsible human from the software preparing the review. | Vendor positioning. No customer or compliance validation here. |

### Five local cases that changed the recommendation

Each case used a fresh temporary workspace, the April 2026 fictional maker, a Payables task, one source-backed brief and the same authorized sample email. Ran `finance_tasks.py brief`, `prepare --kind email`, `case_manager.py record-input` and `finance_tasks.py claim` via the [task fixtures](../tests/test_finance_tasks.py) and [case helpers](../tests/test_finance_close.py). Stopped at claim. No provider calls. The two comparison columns were read-only comparisons in the experiment. They are not shipped checks or results from running another product.

| Change after approval | Current local claim | Compare brief and linked original hashes | Compare brief and all case evidence hashes |
| --- | --- | --- | --- |
| No change | Claimed | Allow | Allow |
| Original file changed | Claimed | Hold | Hold |
| Controller replaced the brief and cited a correction | Claimed | Hold | Hold |
| Unrelated training schedule added | Claimed | Allow | Hold |
| A separate supplier-credit correction was registered but had no link to the task | Claimed | Allow | Hold |

The fixture used short synthetic labels. The comparisons tested change detection only. They did not classify financial meaning. The last two rows show why broad invalidation and direct file links each miss part of the problem.

**Proposed behaviour.** When new evidence arrives, relate it to the affected obligation using confirmed entity, period, registration where relevant, supplier and credit or invoice references. Preserve partial or ambiguous matches as leads. Before acting, examine new records since approval that could change this action. A relevant correction blocks the old action. If an unresolved record could materially reverse it, request a targeted check. A new document about an unrelated obligation should leave the action alone. Never infer a match from vendor name alone.

### Three changes to try in order

1. **Protect the handoff.** In [finance_tasks.py](../scripts/finance_tasks.py#L114) bind the task, selected recommendation revision, evidence, exact destination and intended operation. Check current authority and relevant changes at claim. Preserve the existing one-time claim and uncertain-result handling. Medium effort, no hosted service. A standalone calendar request can remain independent of a finance review.
2. **Preserve disagreements and effective decisions.** Extend [the decision register](../scripts/state_store.py#L1088) and [scoped history](../scripts/finance_memory.py#L91). Keep distinct role views under one business question, a reasoned CFO recommendation and a separate owner choice. Explicitly record approval to execute, the provider result and evidence of the outcome. Higher effort because existing IDs, scopes and history must survive migration. A legacy ambiguous decision stays visible for review.
3. **Use the same facts everywhere.** Let [department reviews](../scripts/finance_department.py#L179), [close tasks](../scripts/finance_close.py#L523), [the inbox](../scripts/state_store.py#L1615) and [recurring summaries](../scripts/finance_operations.py#L268) use the same applicable decisions, deadlines and dependencies. Ask the question most likely to change what the business does. Medium effort. Avoid a universal numeric score.

**Acceptance before rollout.** Freeze the five cases above. Add unseen tests with two credits from the same supplier, an unallocated bank credit, a registration mismatch, a later-entered expired policy and role runs in reverse order. A clean approved action must succeed exactly once. Block every stale or wrong-scope action. Keep both conflicting views in either arrival order. Never demote a valid completed task solely because a second role ran. An uncertain provider result requires reconciliation before retry. Any failure keeps the affected path in manual review. Retain the last readable store backup and existing receipt identifiers. Disable new handoffs if needed without replaying old approvals.

**Adoption boundary.** This was source and documentation inspection plus local simulations. No competitor packages were installed, no external tests were run, no commercial subscriptions were used and no customer data was uploaded. The linked GitHub files were checked against the pinned revisions. Repository licenses inspected include [OfinTech](https://github.com/OfinTech/ofinTech-Desk/blob/19e466acb6eaf697261facaffbf5572af6651e28/LICENSE), [Anthropic](https://github.com/anthropics/financial-services/blob/18162e3e891fc005e5e44523e392e73a1a202da8/LICENSE) and [Dagster](https://github.com/dagster-io/dagster/blob/b563349e690130697a3ecd9718f356110e2ee4a1/LICENSE) under Apache 2.0, [openfpa](https://github.com/JeffBrines/openfpa/blob/2b41a9e8691cd2b70b9fd08bcb2a88fdab3a30a3/LICENSE) and [Open](https://github.com/bankopen/finance-skills/blob/8cbec39ce6c121c8d91cd637e8e09f2ba812e5f4/LICENSE) under MIT, [ERPNext](https://github.com/frappe/erpnext/blob/8a6609f0d85f5448aa60fc793fda5b74899d7b6e/license.txt) under GPLv3 and [Loomio](https://github.com/loomio/loomio/blob/f1c30c2f59a5452920f6a093ade541b608cdc1a5/LICENSE.txt) under AGPLv3. Use design references only. No code was imported. Keep any paid or ERP execution inside the user's authorized system. The low-cost fallback is reviewed drafts with a named human approver. Revisit a separate runtime only if measured deployment or recovery needs justify operating it.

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
