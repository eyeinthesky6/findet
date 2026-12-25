# Department reviews and recovery, 25 December 2026

## What changed

The starting point was [PR #91](https://github.com/eyeinthesky6/findet/pull/91) at `aa56637`. The separate Claude checkout at `9ac3a8f` contained 68 edited and 11 additional files. The integration keeps the newer report typing fix, uses the existing company case and journal, and adds the unfinished review and finance checks to the same skill. There is no second product or simulator dependency.

- A first folder review identifies records across 14 finance roles. The suspicious payment checks give the investigator leads to verify against the rows. Similar amounts alone cannot establish a round trip.
- A completed monthly workstream records activity for its actual roles. A checked answer credits the files used for its figures. An unopened, changed or missing file can still require review. The history lookup stays within the named company and records folder. A status request stays read-only.
- Payroll, supplier payments, collections, bank reconciliation, tax, close and owner answer checks use the existing tools. The forecast can test customer payment timing separately from contractual dates. The [upgrade notes](../../references/upgrade-impact.md) identify prior results to verify.
- The OpenCode scenario snapshot predated the stricter calculations on main. Older Claude drafts included superseded matching and answer wording. The US discovery variants supplied two additional tests for independent payroll exports and hard-linked bank files. The existing bank replay already checks the cash movement and source row.

## What was exercised

The local Dhanvika Foods replay used the clean synthetic export alone. The folder profile returned 70 file entries and marked its output as shortened. The department check identified records for 14 roles. It surfaced 18 prompts for investigation across six roles, including bank, supplier, payroll and control questions. Prompts can overlap. They do not establish 18 losses or prove that a model completed the investigation.

To repeat, run `discover.py profile --input "<records>"` and `department_reviews.py due --input "<records>" --business "Dhanvika Foods" --workspace "<empty private workspace>"` from the installed scripts directory. Keep exports, answer keys, transcripts and workspaces outside the runtime and Git.

The regression tests exercise changed and removed records, partial reviews, other companies, rejected answers, dated rules, and independent evidence. Start with `tests/test_suspicious_and_departments.py`, `tests/test_department_runs.py`, `tests/test_department_checks.py`, `tests/test_department_defects_two.py`, `tests/test_country_rules.py`, `tests/test_owner_review_defects.py` and `tests/test_full_audit_regressions.py`.

## Additional trial findings

The follow-up uses the same company and review tools. It distinguishes an individual bill from a claim about the whole period, reads dates from a quoted letter, and directs unconfirmed supplier bank changes to payables. The subtotal check asks about a possible omission only when the same rows explain the differences in multiple columns. Confirm the intended scope of the total before making a correction.

See `tests/test_trial_findings.py` for both legitimate cases and cases the reviewer must reject. The table scan cache lasts for one review. A later review reads the records again. The command guide and fraud references describe the matching rules used by the checks.

## Remaining acceptance

Give a fresh agent an ordinary founder question and only the records available for that month. Resume with later records and grade the saved work independently. Check whether it follows each material lead, preserves earlier findings, involves the CFO when evidence changes a decision and records actual outcomes. Do not supply the expected findings or complete missed work for the agent.
