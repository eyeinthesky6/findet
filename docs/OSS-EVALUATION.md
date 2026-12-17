# OSS evaluation protocol

**No dependency is approved merely because its README advertises capabilities.**

For simulated businesses, use the [founder trial plan](FOUNDER-SIMULATIONS.md). These tools supply test records and independent checks in development only. Keep them out of the installed skill and evaluate them separately from candidate runtime engines.

## Candidates
- ForensiQ — https://github.com/pradeeppatra107-lab/ForensiQ — forensic accounting and cross-source tests
- Reconify — https://github.com/reconifyhq/reconify — reconciliation CLI and agent skills
- LedgerLens — https://pypi.org/project/ledgerlens/ — ledger/journal-entry specialist
- PyOD — https://github.com/yzhao062/pyod — statistical anomaly discovery and agent tooling
- Financial Statement Review Skills — https://github.com/r-goldring/financial-statement-review-skills — agent skill design reference
- Synthetic CFO — locate and verify dataset and license before benchmark ingestion
- IBM AMLSim — https://github.com/IBM/AMLSim — optional future graph/AML simulator

## For each candidate record
Repository URL, commit SHA/version, license and commercial compatibility, active maintenance, build/install reproducibility, runtime footprint, OS support, offline/local behavior, network/telemetry, dependencies, security issues, data model, API/CLI contract, source traceability, benchmark results and limitations.

## Controlled comparison
Run the same cases under:
A. Bare agent without FinDet skill
B. FinDet skill with no specialist engine
C. FinDet plus one candidate engine at a time
D. Combined tools only if complementary performance is demonstrated

## Case types
Duplicate payments; near-duplicate invoices; fictitious vendor indicators; shared beneficiary details; approval splitting; unbilled operations; inflated quantities/rates; accounting journals; benign lookalikes; incomplete evidence; corrupted/misaligned files; hostile document instructions.

## Metrics
Scheme-level recall; finding precision; top-5 usefulness; false-positive review time; calculation reproducibility; source coverage; correct alternative explanations; missing-evidence request quality; interruption count; resumption success; runtime/cost.

## Decision standard
Choose the simplest tool that demonstrably improves a target metric. Do not combine tools merely to maximize feature count. Record rejected options and reasons. Never import datasets into Git without checking license, privacy and size.
