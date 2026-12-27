# What can a department do on its own?

Start with [the skill](../SKILL.md) for a direct question, [one role or a team](../references/team-review.md) for an investigation and [the work log](../references/continuity.md#what-ran-last) when returning. The agent chooses the work. The right-hand column shows when to use the included case tools. Do not start a shadow record for a managed company.

See the [department upgrades](DEPARTMENT-UPGRADES.md) for what belongs in each skill and which calculations and safeguards to retain. The [paired comparison](audit/2026-12-27-paired-departments.md) tests independent monthly sessions against AI alone.

See the [independent founder trials](audit/2026-12-26-department-handoffs.md) for the differences in time, evidence and follow-through.

## What carries across

“Matched” below means a particular calculation produced the same output on a controlled example. It says nothing about whether an agent chose the right check, mapped the source correctly, confirmed the outcome or challenged its conclusion. The middle column is the selected case in the existing [managed replay](../eval/role_runs.py), including whether it asked for review. A checked result can still have missing evidence and open tasks.

| Responsibility | Managed replay | Independent work and handoff | Use case tools for |
| --- | --- | --- | --- |
| Controller | Inventory | Compare movement and ending stock to signed counts. Hand unresolved differences to operations and close. | Native stock valuation tests, journal assurance and managed close |
| Treasury | Expense channels | Dated cash ladder, restricted funds, returns and debt schedules. Give the first shortfall and usable headroom to planning. | Channel coverage and verified cash history |
| Payables | Supplier payments | Compare bill, accepted quantity and bank. Test grouped approval. Pass holds to treasury separately from settled spend. | Supplier identity, registered payment checks and native population tests |
| Receivables | Collections | Compare delivery to billing and trace settlement, return and retry. Give the controller remaining exposure. | Reusable processor mappings and full managed collection evidence |
| Payroll | Needs review | Compare approved pay to disbursements, reconcile reversals and give cash dates to treasury. | Payroll-specific checks, controlled case access and recovery |
| Tax | Purchase GST | Tie purchase and tax schedules with the correct registration and period. Refer discrepancies for professional review. | Country-specific validators and managed reconciliation. Filing remains disabled everywhere. |
| CA and company secretary | Needs review | Trace original, rejected and replacement acknowledgements. Hand the adviser missing evidence and specific decisions. | Registration-bound history and specialist controls |
| Analytics | Profitability | Reconcile contribution changes, including unexplained residuals. Give commercial the sales mix and margin questions. | Persisted profitability population and native analytics checks |
| Commercial | Collections | Test effective pricing and unbilled activity. Check accepted credits once across sales and collections. | Native follow-through, outcome linkage and duplicate credit controls |
| Planning | Profitability | Run dated baseline and downside, preserve the file and compare later actuals against it. | Automatic retrieval of prior plans and managed decision history |
| Strategy | Profitability | Compare project economics, capacity and break-even against treasury headroom. Give the CFO alternatives and reversal conditions. | Approval-bound options and tracked policy outcomes |
| Controls | Needs review | Test split requests and unusual changes. Preserve contrary explanations and seek independent proof. | Broader native anomaly, linked-party and forensic checks |
| Finance systems | Needs review | Verify grain, mapping, control totals, unread lines and alternative columns before relying on a comparison. | Document extraction, managed evidence inventory and sealed DuckDB support |
| CFO | Cash | Compare the raw findings with the joint report. Resolve disagreements or retain a hold. Name a decision, owner, deadline and observable outcome. | Programmatic review gates, automatic coverage history and approved execution |

## Choose the record

- For an isolated fact, verify and answer. No new record is required.
- For ongoing work use the approved company record. In an existing case use [the case lookup](../references/checked-work.md#keep-continuity) and the original journal. For earlier dated notes inspect the verified sequence, then read the authorized versions for the original issue. A later failure requires checking the evidence again.
- Keep the investigation reference stable across periods. On resumption compare the latest attempt, last verified result and report. Preserve actual workpapers in their approved location. Record a correction without rewriting the earlier report.
- Agent-written entries are declarations. They do not provide independent execution receipts, guarantee every role ran or launch a schedule. Use the [managed workflow](../references/checked-work.md) for formal evidence, automatic due checks, recurring jobs, verified delivery, approval history or earlier managed cases. Keep a single writer and never silently downgrade failed checks.
- If a tool needs adapting, work on a private copy, retain the input and original version, explain the changed assumption and verify the result independently. Do not weaken workspace, permission or evidence checks. Do not edit a managed installation in place.

## Workpaper evidence

At `f24f141` the standalone workpapers were compared in separate Python processes against the programmatic checkout at `53b2aeb`, using identical inputs. All eight JSON comparisons matched. The monthly forecast also matched. [Packaged regression tests](../tests/test_skill_procedures.py) compare to the full current code in three concurrent workers. The previous commit comparison was a separate local replay.

| Check | Example exercised |
| --- | --- |
| Compare | Matched work IDs, one hours discrepancy, controls and independent sample |
| Cash ladder | Restricted opening funds and an obligation creating a shortfall |
| Approvals | Two individually smaller promises to spend exceed the job limit together |
| Timeline | Payment followed by return |
| Contribution bridge | Changed units, selling price and cost reconciled to both contribution totals |
| Pilot | Capacity, demand, price floor and break-even |
| Loan | Twelve monthly payments using the optional numpy-financial library |
| Forecast and variance | Two months, delayed collection, actual cash mismatch and missing profit. An altered forecast was rejected. |

The same installation includes file readers, exact arithmetic and privacy checks. Normal comparisons use Python. DuckDB is optional and uses the existing sandbox. Loan calculations need the optional dependency or an independently checked schedule. Store a forecast in the approved workspace or use the existing case and verify the journal.

An earlier Windows comparison passed 142 tests plus three subtests. It covered portable links, packaged workpapers, restart, case handoff, correction, intervention, department replay, release and instruction tests. The separate full-package role replay completed all fourteen role examples and verified their handoff and restart receipts. These exercises do not validate every department on unseen real companies.
