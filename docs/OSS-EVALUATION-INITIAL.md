# Phase 1 — OSS evaluation: initial evidence and decision (2026-11-15)

> **Superseded notice:** This is the historical 2026-11-15 surface review kept for audit history. See [OSS-EVALUATION-RESULTS.md](OSS-EVALUATION-RESULTS.md) (2026-11-23) and **ADR-010** in [DECISIONS.md](DECISIONS.md) for verified source-level findings and final V0 verdicts.

## Scope and limitation
This is a **documentation and repository-surface review**, not a successful local code execution or accuracy benchmark. Attempts to clone GitHub repositories from the available runtime failed due to DNS/network resolution. Do not represent tools as tested or approved. Next work must run actual source inspection and benchmarks in an environment with repository access.

## Product-first decision
FinDet's core is a **concern-driven autonomous investigator**: question → hypotheses and innocent alternatives → minimum evidence → batch investigation → first meaningful checkpoint → selected deeper investigations → evidence-backed case report. Reconciliation or anomaly detection is not proof of transaction legitimacy. No vendor is permitted to own the case lifecycle.

## Candidate assessment

### Reconify — first operational candidate
Source: https://github.com/reconifyhq/reconify
Documented: MIT Go CLI; CSV/JSON/NDJSON/XLSX/XLSM input; integer-minor-unit amounts; exact/grouped matching, duplicate annotations, source hashes, machine-readable diagnostics, verification/replay; Windows/macOS/Linux release binaries; installable agent skills. Go 1.25+ for building from source. Temporary SQLite disk indexes may be used.
**Fit:** transaction consistency and verification. **Not fit:** proving invoice or vendor authenticity.
**Next:** benchmark matching, ambiguous groups, false duplicate scenarios, provenance, no-network behavior and installation friction. Prefer CLI; no fork initially.

### LedgerLens — simplest specialized forensic checks
Source: https://pypi.org/project/ledgerlens/
Documented: MIT Python package, 13 journal-entry procedures, Benford tests, Excel workpapers; local Streamlit Studio with smart ledger import; no hosted AI/API key. Includes synthetic GL generator.
**Fit:** ledger-based screening and source-preserving workpapers. **Limit:** only when suitable GL exists; Benford is not fraud proof. **Next:** compare against ForensiQ on identical GLs; prefer library use, not a second UI.

### PyOD — optional statistical anomaly discovery
Source: https://github.com/yzhao062/pyod
Documented: BSD-2-Clause, mature general-purpose anomaly library, 60+ detectors, od-expert skill, ADEngine and optional MCP.
**Fit:** ranking unusual patterns where sufficient comparable records exist. **Limit:** outlier != fraud; can add dependencies, tuning and noisy results. **Decision:** defer from baseline; add only if benchmarked top-five finding quality improves.

### ForensiQ — compare, do not adopt yet
Source: https://github.com/pradeeppatra107-lab/ForensiQ
Documented: MIT; importers, cross-source correlation, vendor tests, reports, MCP; very small repository history (3 commits on inspected snapshot). Author documents a real duplicate-detection false-positive issue caused by Tally continuation lines.
**Fit:** ideas and possible forensic checks. **Risk:** maturity, parser correctness, overlapping architecture. **Next:** inspect code/tests and compare specific procedures; no wholesale fork.

### Existing skills and benchmarks
Study Reconify's skills and financial-statement-review-skills for compact skill packaging. Evaluate Synthetic CFO as primary multi-table planted-scheme benchmark **only after verifying dataset availability, licensing, truth labels and provenance**. Add independent benign lookalikes and incomplete evidence. PaySim/IEEE-CIS are payment-fraud classifiers, not substitutes for internal forensic investigations.

## Proposed lean experiment
1. Run a bare Claude/Codex investigation on one blinded multi-source synthetic case.
2. Run the same case with FinDet's short methodology skill and persistent Case Brief, without specialist engines.
3. Add **one** relevant engine at a time: Reconify for cross-record matching, LedgerLens for journal-entry tests.
4. Add PyOD only if unexplained anomalies remain and it measurably improves actionable top-five leads.
5. Compare scheme recall, top-five precision, false-positive workload, calculation reproducibility, alternative explanations, evidence gap questions, autonomy interruptions, resumption, install burden, and time/cost.
6. Record per-tool adopt/wrap/reject ADR. Never combine tools because they are available.

## New risks to benchmark
- Fabricated invoices and ledger entries reconcile with each other.
- Same compromised source presented as several apparently independent records.
- Incomplete or deliberately selected data; no false 'all clear'.
- Incorrect field mapping, currency, units, refunds, split settlements and date windows.
- Prompt injection in invoices/PDFs.
- Misleading model-generated confidence or claims of employee wrongdoing.
- Sensitive case data accidentally stored in repo/cloud-synced folder or sent to models.
- Silent failures and agent stopping without a meaningful checkpoint.

## Next gate
Source-level review + reproducible tests must precede dependency adoption. First milestone is a working case investigation with **no external engine**, then demonstrate incremental benefit from specialist tools. No new hosted infrastructure or required user logins.
