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

Use CFO for trade-offs, priorities and management decisions. The controller owns the close and financial statement checks. Treasury owns cash and bank work. Payables, receivables, payroll and tax handle their respective evidence and obligations. Planning connects budgets, forecasts and margins. Controls investigates patterns and failures, and finance systems traces and assesses reports and tools. In a small business the same person may own several decisions. For a larger group run the work within each entity, period and currency and use existing approval chains for handoffs.

For cash tied up in operations, run `--module working_capital` or use the receivables, treasury, planning or CFO role. Start with the [working-capital evidence plan](monthly-founder-review.md#working-capital-and-collections-follow-up). Use `collections-close` when original invoices, receipts, allocations and posted bank credits become available.

## Review an existing dashboard or operating report

Use `dashboard_review` when the existing report influences a decision. Confirm the operator, coverage and definition of each material metric. Supply `reported_metrics` and `metric_controls` from separate authorized sources. Both use `metric_key`, explicit `basis`, `unit`, `value`, `data_through` and review scope. Controls also give `required_through`, the confirmed freshness requirement for that metric. Percentages use the same basis and scale on both sides. A difference compares the two exports on the agreed basis and date. Independent source evidence and the approved calculation support any correction.

The close can prepare a local review decision for a stale or differing metric. Use the original workpapers and authorized report tools to investigate the cause, then prepare a corrected calculation, revised report or workflow change where it would improve a decision. Record the outcome after the finance owner reviews it. Use the [decision workflow](monthly-founder-review.md#business-line-profit-and-decisions) for scoped approval and evidence. External changes require authority for the target system and action. Use [recurring finance operations](recurring-finance-operations.md) to run this and other approved workstreams as fresh records arrive and resume their open decisions.
