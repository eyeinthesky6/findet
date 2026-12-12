# Work with FinDet's finance roles

Start from the user's question. A founder can ask how the business is doing, a controller can ask for one reconciliation, and a finance systems lead can ask why a dashboard disagrees with the books. Use the same company case and evidence history for the work. Load the role, playbooks and tools the question needs.

## Start with the available records

1. Resume the case when it exists. On a new request, use the private setup in [the FinDet skill](../SKILL.md). Start with an authorized file, relevant source already in the case, or an approved connection. Confirm the company, date range and financial scope only when they matter to the next check.
2. Use authorized local source inspection or [host tool discovery](connected-evidence-and-public-research.md#find-the-next-source). Follow clues to the transaction owner, operating process and report already in use. Search broadly for tool availability and narrowly for company records. Inspect `finance_department.py inspect --case-dir <case> --input <file>` for a compact preview of named files. Supported files can proceed when another input cannot be read. Use [the process-discovery playbook](process-discovery.md) to identify the operational or control gap, even when there is no known loss.
3. Confirm what fields mean and map the needed rows with `map_table.py`. Reuse confirmed mappings and keep original locators. A normalized file or plan in `working/` is a derived artifact. Register its original evidence when appropriate.
4. Preview or run the selected work in the scoped India monthly case. Tell the user which result matters, what FinDet can do next, and which missing input would materially change the answer. Use existing sources and read permissions before asking the user for a new export or grant.

## Invoke one role or coordinate work

Run the commands using `python -B "<SKILL_DIR>/scripts/finance_department.py"` with the approved `FINDET_WORKSPACE`.

| Need | Arguments |
| --- | --- |
| See the available roles | `catalog` |
| Load role-specific tools, inputs and playbooks | `catalog --role treasury` |
| Preview a single role's evidence gaps | `plan --case-dir <case> --plan <plan.json> --role treasury` |
| Run one workstream and preserve the case receipt | `run --case-dir <case> --plan <plan.json> --module collections` |
| Coordinate roles for the same case | `run --case-dir <case> --plan <plan.json> --role cfo --role planning` |
| Run the monthly close and the extra workstreams requested in the plan | `run --case-dir <case> --plan <plan.json>` |

Use the [monthly close plan](monthly-founder-review.md#run-the-monthly-close) to declare inputs and workstreams. The plan is optional when previewing gaps. `inputs_present` means that the paths and plan fields are available. The verification step establishes result quality and scope. `depends_on` marks work such as forecasts that can use a pending cash check. The runner gives the agent a list of workstreams, an `attention` queue and links to the management pack, decision follow-through and original check receipts. If an execution stops, `close.json` lists workstreams pending at its last checkpoint. Other work continues when one workstream is blocked. Native tools in the catalog remain callable independently, including for narrower or non-monthly cases. Use the [CLI reference](../references/cli-routing.md) for their contracts.

## Answer the decision behind the question

Lead with the most consequential supported answer, the source and date, and one action. When the records are incomplete, give the useful part now and name the missing record that could change the decision. A founder can ask any of these questions without selecting a role.

| Question | Role | What to establish |
| --- | --- | --- |
| How is the business doing? | CFO | Explain the biggest supported change in profit or cash. Separate today's position from the forecast and carry forward open decisions. |
| Can I rely on this month's figures? | Controller | Check the books against bank postings, statement totals and balances. Identify timing differences, unexplained balances and missing support. |
| Can we cover the next payments? | Treasury | Compare checked cash with the minimum. Name the first week below it, the lowest projected balance and the payments or receipts to confirm. Keep today's gap separate from the total projected gap. Carry the [Treasury review](cfo-cashflow-runway.md) forward until the owner records an outcome. |
| Which bills should I review before paying? | Payables | Trace bills through approvals, delivery, credits, split payments and bank postings. Distinguish a repeated export from a second payment. |
| Which customers still owe us money? | Receivables | Show dated overdue balances. Reconcile allocations, deductions and posted credits before preparing a collection request. |
| Did employees receive the intended amounts? | Payroll | Match net pay to employee and destination. Separate unclear payouts, confirmed amount differences and missing remittance records. |
| Which tax differences need my CA? | Tax | Compare purchase, sales and withholding records for the confirmed registration and period. Ask for conflicting invoice dates or missing challans before concluding there is a shortfall. |
| What changed against plan and can we afford a hire? | Planning | Compare paired figures, explain what drove the difference, and show the scenario assumptions. A monthly profit estimate alone cannot establish payment capacity. |
| Where could money be leaking? | Controls | Trace the strongest signal back to its source. Test a legitimate explanation, give the next independent check and avoid double counting related findings. |
| Why does my dashboard disagree with the books? | Finance systems | Check the definition, units and reporting dates first. Show the two comparable figures or identify the stale source to refresh. |

Read the management pack's review queue and the relevant check receipt. A row count describes coverage. Use the underlying comparisons and original locations to answer the question. A failed review requires correction and a rerun before presenting the affected conclusions. A planned input that has not arrived can leave other checks usable. On refresh, revisit the same case and explain which conclusion changed.

The close records selected authorized files in the case manifest with unverified ownership when no registration exists. Register known owners and independence using the evidence workflow. Keep originals intact, place derived mappings under the case's `working/` directory and retain original locators. Supply a changed export at a new path so earlier evidence remains reproducible. The preview leaves the evidence register unchanged.

In a small business the same person may own several decisions. For a larger group run the work within each entity, period and currency and use existing approval chains for handoffs. Prepare proposed actions locally and check actual authority before acting outside the case.

For cash tied up in operations, run `--module working_capital` or use the receivables, treasury, planning or CFO role. Start with the [working-capital evidence plan](monthly-founder-review.md#working-capital-and-collections-follow-up). Use `collections-close` when original invoices, receipts, allocations and posted bank credits become available.

## Review an existing dashboard or operating report

Use `dashboard_review` when the existing report influences a decision. Confirm the operator, coverage and definition of each material metric. Supply `reported_metrics` and `metric_controls` from separate authorized sources. Both use `metric_key`, explicit `basis`, `unit`, `value`, `data_through` and review scope. Controls also give `required_through`, the confirmed freshness requirement for that metric. Percentages use the same basis and scale on both sides. A difference compares the two exports on the agreed basis and date. Independent source evidence and the approved calculation support any correction.

The close can prepare a local review decision for a stale or differing metric. Use the original workpapers and authorized report tools to investigate the cause, then prepare a corrected calculation, revised report or workflow change where it would improve a decision. Record the outcome after the finance owner reviews it. Use the [decision workflow](monthly-founder-review.md#business-line-profit-and-decisions) for scoped approval and evidence. External changes require authority for the target system and action. Use [recurring finance operations](recurring-finance-operations.md) to run this and other approved workstreams as fresh records arrive and resume their open decisions.
