# Finance decisions across registrations, departments and months

15 December 2026. Working checkout on `main` at `73dfb0c` with existing unpublished changes.

## Scope

Can an owner trust the amount, the next action, the decision after restart and the benefit reported later? The [acceptance matrix](../FINANCE-DEPARTMENT-ACCEPTANCE.md) separates local behavior from practitioner, host and field evidence.

## Evidence checked

Reviewed the eight open GitHub issues and their comments, the [execution order](../ROADMAP.md), both earlier architecture reviews and the case, approval, close, recovery and installed-role paths. [#32](https://github.com/eyeinthesky6/findet/issues/32), [#33](https://github.com/eyeinthesky6/findet/issues/33) and [#30](https://github.com/eyeinthesky6/findet/issues/30) guide the product work. The deployment receipt and engineering-harness experiment provide no business acceptance evidence.

## Tool baseline

Reused the existing checks, typed case inputs, original-file hashes, SQLite transactions, task briefs and decision register. The [prior tooling comparisons](../OSS-EVALUATION-RESULTS.md) cover heavier engines. None resolves an improperly scoped database read, a lost decision link or a repeated recovery claim. No service or extra package was added.

## Agent-led review

The agent chooses the relevant terms, scope, comparison, event reference, draft and explanation. Commercial finance coordinates roles with the same underlying records. The owner must confirm attribution and the economic event. Software validates supporting records and identifiers, preserves earlier outcomes and prevents a second entry under the same event key. Tests supplying the mapping or wording do not measure unprompted reasoning.

## Findings

1. The CFO path combined ₹1,800 from different scopes instead of the selected ₹100. Saved comparisons and planning could reuse a different registration. The [registration replay](../../tests/test_department_coordination.py) now covers the source, restart, history, forecast baseline and tax preview.
2. The approval trail lost a decision link between a draft and a later action. A cancelled linked draft is now hidden on the agenda and cannot be claimed. The link still has to be established by the agent.
3. A legacy information request changed type when synchronized. The supplier-credit replay now retains it through interrupted writes, settlement and reversal. Receipt matching also treated a reference as delivery and accepted conflicting approvals according to input order. The new tests distinguish a compensating review from delivery proof.
4. A completed recommendation lacked a scoped route into the impact report. The [decision workflow](../../playbooks/monthly-founder-review.md#when-a-decision-has-a-measurable-outcome) now posts supported value with the owner's completion, flags changed proof and excludes full reversals. Different aliases for one event and partial reversals still require reconciliation.
5. Restore previously tolerated an absent checksum and an existing target. A database can be intact while cases or evidence are missing. The [recovery test](../../tests/test_long_memory.py) now checks those separately. The manifest protects against accidental mismatch. It does not authenticate a maliciously replaced backup.

## Recommended fixes

The fixes above are local. Before upgrading, back up the database and the other private workspace files separately. Keep the matching reader for rollback. Rebuild scoped historical figures from originals where required. Do not resume providers on the strength of a database restore.

## Verification

- Across focused batches, 131 distinct pytest cases passed, plus 11 subtests. The count excludes repeated runs and includes failed cases only after repair and a passing rerun. Coverage included department coordination, close, approvals, memory, recovery, supplier credit, release links and code safety. The capability guard, circular import check and runtime security audit passed. The full local suite was outside the requested verification scope.
- `python -B eval/role_runs.py --brief` exercised the fourteen roles separately from a temporary installation. Four selected checks still required review. The role runner confirmed evidence links, open work and restart.
- `tests/test_company_year.py`, `_run_months(root, 3)` in a fresh temporary workspace exercised all 24 workstreams in April, May and June 2025. The fictional manufacturer's cumulative revenue was ₹120,000,000 and ending cash ₹39,997,000. These are controlled test figures. The replay includes deliberate discrepancies and is not a clean audit.

## Follow-up

The [remaining gates](../FINANCE-DEPARTMENT-ACCEPTANCE.md#how-to-read-the-issue-audit) include original-record closes and practitioner validation, private connector and provider recovery, other country workflows, the document benchmark, procurement indicator coverage and independent package acceptance. Do not claim these from the controlled replay. No company records, external messages, purchases, schedules or releases were used to establish these results.
