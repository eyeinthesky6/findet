# Work with FinDet's finance roles

Start from the user's question. A founder can ask how the business is doing, a controller can ask for one reconciliation, and a finance systems lead can ask why a dashboard disagrees with the books. Use the same company case and evidence history for the work. Load the role, playbooks and tools the question needs.

**Contents:** [Start an owner review](#start-an-owner-review) · [Start with the available records](#start-with-the-available-records) · [Invoke one role or coordinate work](#invoke-one-role-or-coordinate-work) · [Answer the decision behind the question](#answer-the-decision-behind-the-question) · [When to involve a specialist](#when-to-involve-a-specialist) · [Review an existing dashboard or operating report](#review-an-existing-dashboard-or-operating-report)

## Start an owner review

Start with the decision the person can still change. Use `decision_test` to challenge it and `handoff` to involve another team only when that would change the answer. For a junior operator, give the exact record to open, what to compare and whom to ask if the records disagree. For the owner, explain the consequence and one useful step today. Preserve cleared items and avoid unnecessary follow-up.

Use `checked_summary` only as a route to the reviewed check and its original records. Check the source hash, coverage and warnings. A checked workstream can still have open findings. A role with no access to an input cannot invalidate a colleague's result. When Strategy has a confirmed cash plan, its review can run that check before forecasting. A forecast-only request stays narrow. Check with Treasury when the result requires bank evidence outside the selected work.

### When two teams recommend different actions

1. Verify the underlying event, scope and decision date. Consider different timing, versions, units, registrations or obligations before treating the views as alternatives. Retrieve [current company decisions](company-history.md) and the actual owner objective.
2. For competing recommendations in a monthly case use `finance_decisions.py propose` with the **same stable question key** and each option's own owner, action, evidence and deadline. Include `--goal-id` only for a confirmed active goal. Use separate keys for obligations that can both be valid. For a decision before month end, put the immediate deadline on a case task.
3. On `compare_with` or `needs_cfo_review`, read the linked options with `finance_decisions.py list --case-dir <case>`. Use [CFO review](financial-inquiry.md#resolve-competing-objectives) to produce one recommendation. State the strongest objection, the owner's non-negotiable conditions, the cost of waiting and what would change the choice. Propose a revised option if needed. No vote or priority score selects the winner.
4. Preserve the user's actual words. Apply explicit rejection of the other open alternatives before recording acceptance. Never infer rejection from silence. If the person has not decided between the options, keep them visible. Carry the chosen conditions to the next team. Verify completion against the actual outcome. An accepted course of action still needs separate approval for an external operation.

### Prepare the next step

Apply [the action guide](from-finding-to-action.md) to the leading decision. Read the selected role's `owner_choice`, `team_work`, `prepare` and `verify_outcome`. Produce the smallest useful next artifact in the same response and keep the evidence and follow-up with the case. When the business lacks a capability, [choose the smallest adequate tool](analysis-options.md).

An owner or junior colleague may only know that something feels wrong. Discover the decision and do the investigation. Use these prompts internally. Keep the reply in the language of the person's job.

1. **Understand the business.** Resume the case. Look at how work becomes revenue and then cash, who bears the cost until payment, how the company funds itself and which commitments keep it operating. Learn the owner's goal, how the team judges progress, and who can actually change the outcome. Use existing reports and authorized systems. Save confirmed facts with their scope, date and source. Keep explanations that still need testing as hypotheses.
2. **Find the question they missed.** Start with `finance_department.py catalog --brief` for goals. Select perspectives that could change the answer. Use `catalog --brief --role strategy --role treasury` for competing priorities or `catalog --role <role>` for questions and tools. Adapt the prompts to this business. When the command is unavailable, read only the relevant [role questions](../references/role-questions.json). Have the [CFO resolve competing objectives](financial-inquiry.md#resolve-competing-objectives) under the owner's direction.
3. **Test the explanation.** Ask what would have to be true for the existing report or plan to hold. Trace that assumption into operational records and check for newer, independent evidence. Follow a shared reference across departments. Compare plausible alternatives. Distinguish an observed change from its suspected cause. If records disagree, check dates, completeness, definitions and actual postings before calling either source wrong.
4. **Choose a feasible response.** Compare the time an action takes with the last date it can help. If a remedy comes too late, find a separate way to protect the immediate commitment and pursue the underlying fix in parallel. Explain what breaks if an option fails. Check existing terms, available authority and operational consequences before recommending a delay, funding source or change in spending. Use the owner's goal to rank the options. A tool's priority number is a starting point.
5. **Verify and hand over.** Use the native checks where applicable. For a decision spanning exports, use exact arithmetic on the complete scoped rows and retain the calculation with source locators. Reconcile subtotals against detail, and avoid adding a batch or snapshot to its own components. Check period, source, units, accounting basis and formula. Finish the case gap and report review before delivering figures. A blocked check leaves affected quantities unverified. Continue with any safe source-backed observation.

Lead with the consequence and the action still possible, who can take it and by when. Give the strongest evidence and one fact that could change the advice. Explain what is working too. For a junior colleague, prepare a short note they can give the decision maker. Keep detailed work in the reviewed case. Do not send, pay or change source records without scoped approval.

Use the existing taskboard, hypotheses and decisions for follow-through. Record the pending decision, owner when known, due date, evidence that would change the advice and a specific outcome to check. On return, reconcile new records to the last verified position. Retire only the resolved concern, preserve its history and tell the user what changed and what remains. A forecast improving does not establish a payment.

Read each selected role's `owner_review` in the department receipt. Follow a lead through the linked workstream, receipt and original record. Test the competing explanation. When a check passes, ask what operational step still needs evidence. A reopened task or newly available source can change what to do first. Compare with the earlier case and explain the change. Never claim a loss from a task status. If the report failed, withhold figures. Use [tasks and workflows](tasks-and-workflows.md) to prepare or complete the next authorized step and preserve a record of the outcome. Give the founder one prioritized answer in business language.

### Keep the owner answer and the case consistent

With `--case-dir`, use `--out working/<name>.json` or an absolute path under the case. A relative output already starts inside the case. Use the returned absolute path as the next command's input. Keep original customer and bank records unchanged.

For MRP/planning runs, net requirements **per need-date bucket** (demand − on-hand − scheduled receipts, then safety stock, lead-time offset, MOQ/order multiple, firm fence): never consolidate quantities across need dates into one release, and state explicitly whether forecast and firm sales orders are additive or max-per-period for the business before netting — silently choosing one changes every quantity. Update item lead times from vendor notices first; expedite only open orders that are late against the need date.

When a planner lists future obligations, [check timing](cfo-cashflow-runway.md) before making a cash recommendation. For a planned outflow use the documented `known_on` date and the separate `due_date`. A future invoice issue `date` is excluded at the current cutoff. Check that the forecast actually includes the obligations and no later receipt has been counted early.

- Check `finance_operations.py next` and resume before starting a case. For a new scoped monthly review use `case_manager.py init --department-month` with the usual case fields, `--period YYYY-MM`, `--scope-json` containing matching period, entity_id, currency and jurisdiction, and the company's `--store-dir` and `--company-id`. Record an as-of day separately. A single-source or non-monthly investigation can use the native tools directly. When one tool needs a different scope, keep the existing case and use supported checks. Do not start parallel cases to get around a failed command.
- Use the actual register, including all batches, to test feasibility. Treat wage, statutory and contractual dates as constraints unless a lawful, authorized alternative is established. Check what a supplier would stop delivering before proposing a timing change. Keep a bank posting separate from the allocation of that payment to a particular invoice. An older open-items snapshot cannot negate a later credit.
- Reuse existing check findings. For an additional conditional projection use `case_manager.py upsert-finding --basis forecast --status unexplained_anomaly` with source citations, assumptions, calculations and alternatives. Use a numeric `--impact` with currency only when justified. State what will resolve it. Keep ordinary performance changes in the brief. A lower profit alone is not evidence of an accounting discrepancy.
- Record the actual analysis of each material source and the relevant next action in the case. Use the taskboard for immediate deadlines and the decision register for close follow-ups. Follow the [owner delivery gate](../SKILL.md#check-the-answer-before-delivery). Compare both report and reply to their sources. Correct conflicting classifications and resolve or disclose warnings. A report with an empty investigation queue cannot substantiate an exception in chat.
- On a cash update, show today's posted balance, what is still committed, and what will remain after those commitments, each once. Tie any instruction to set money aside to the outstanding obligation itself. Check any amount in the action sentence against the same dated source row as the corresponding fact. Matching a number elsewhere in the report does not prove the action is correct. Keep the previous reviewed report under its dated name and save a new version for a refresh.

## Start with the available records

1. Resume the case when it exists. On a new request, use the private setup in [the FinDet skill](../SKILL.md). Start with an authorized file, relevant source already in the case, or an approved connection. Confirm the company, date range and financial scope only when they matter to the next check.
2. Use authorized local source inspection or [host tool discovery](connected-evidence-and-public-research.md#find-the-next-source). Follow clues to the transaction owner, operating process and report already in use. Search broadly for tool availability and narrowly for company records. Inspect `finance_department.py inspect --case-dir <case> --input <file>` for a compact preview of named files. Supported files can proceed when another input cannot be read. Use [the process-discovery playbook](process-discovery.md) to identify the operational or control gap, even when there is no known loss.
3. Confirm what fields mean and map the needed rows with `map_table.py`. Reuse confirmed mappings and keep original locators. A normalized file or plan in `working/` is a derived artifact. Register its original evidence when appropriate.
4. Preview or run the selected work in the scoped monthly case. Tell the user which result matters, what FinDet can do next, and which missing input would materially change the answer. Use existing sources and read permissions before asking the user for a new export or grant.

## Report a defect and hand over work

When a check crashes or its output fails verification, start with `repair_first` in the case handoff. If another team spots a software fault in a plausible answer, record it with `finance_department.py flag-defect --case-dir <case> --role <reporter> --module <affected-check> --reason "<short reproduction>"`. Use a safe description. Never paste private rows. Keep missing inputs and business exceptions in the ordinary evidence queue.

1. Identify the last trustworthy source, affected conclusion and consumers. Tell the owner which advice is on hold. Prioritize reproducing and fixing the defect within your authority. Keep the original evidence intact. If a package fix needs a maintainer, hand off the smallest synthetic reproduction. Continue only independent work.
2. After fixing the cause and checking it against the original source, run `finance_department.py run --case-dir <case> --plan <plan.json> --module <affected-check> --repair-ref <ref>`. Check `verified_repair` and the reviewed receipt. Reassess any dependent recommendations. If the repair receipt or underlying check is later missing or changed, the hold returns. A successful rerun can still have open financial findings.
3. Read `roles.<role>.handover` in the department receipt. Pass the evidence reference, open question, existing task and next check to the receiving team. Use `shared_with` for overlapping responsibilities. Verify the underlying records and approval before action. This is an internal handover, with no permission to send a message or initiate a transaction.

## Check coverage and investigate gaps

Identify how the company earns, delivers, pays and settles. Check [process reviews](process-reviews.md) for each material activity. Carry applicable questions to the responsible teams, including Commercial Finance for delivery billing and marketplace settlements. Keep public research separate from private evidence.

On a broad review, use `finance_department.py catalog --brief` to account for every role. Use the company's actual cycle, risk limits and open decisions. A narrow request stays with the relevant roles. Leave scheduled work within its approved scope.

1. **Start with the records.** For each applicable role use `catalog --role <role>` and test its `review_guidance.pattern_test` against this business. Adapt the test and seek contrary evidence. Distinguish missing records, an irrelevant activity and an untested risk. Continue independent checks while blocked.
2. **Look for suspicious movements even when the books balance.** Compare payment and invoice IDs, beneficiary history, approval limits, cash in and out, reversals and manual journals. Check duplicates, vendor links and forensics separately. A payment may be an instalment, refund or internal transfer. Follow the money to settlement and verify delivery or authority independently. For bank-only records start with the [bank checks](investigation-steps.md#bank-and-card-records). Keep one exposure per incident.
3. **Map the available checks.** For a scoped monthly case with a company store, use the [confirmed plan](monthly-founder-review.md#run-the-monthly-close). Include `forensics` when payments, vendors, employees, inflows or journals support it. For example, add `"forensics": {"inputs": {"payments": "working/payments.csv", "inflows": "working/receipts.csv"}}` inside `modules` after confirming each mapping. A single supported input can start the check. Add `duplicate_payments`, `vendor_controls` and other supported modules explicitly. Never infer a column's meaning from its name alone.
4. **Check recency.** Run `finance_department.py coverage --case-dir <case> --plan <plan.json>`. [Set the review frequency](#choose-review-frequency) before relying on due dates. Investigate `gaps`, including unmapped checks. Update the private plan from confirmed evidence. For an authorized broad run add `--until-blocked --batch-size 3`. It refreshes coverage after each batch and attempts each supported check once. Read every receipt in `runs`, then review `still_due`, `repair_first`, each relevant `owner_review`, warnings and original rows. The result describes the remaining work. The single-pass `--run-due` option shows pre-run coverage and one receipt. Repeat the read-only check after material changes. Finish the [peer challenges and CFO decision](../references/full-review.md) before reporting the review complete.
5. **Follow up.** A recent run means that the check ran for the supplied inputs. It proves neither professional review nor a clean result. Inspect `follow_up` and any unresolved case findings even if nothing is due. Do not loop over a failed attempt. Resolve its cause first. For a material blind spot or an unfamiliar pattern, [research and test it](connected-evidence-and-public-research.md#keep-the-pattern-catalog-useful). Report the consequence, remaining gap and next check, including a useful addition to the company's review.

The command uses this case's department receipts. Changed settings, changed inputs, unverifiable history and the age limit trigger a fresh check. Several roles can share one run. A Treasury check alone cannot speak for Planning. The queue can include cash to support a forecast or controller tie-out. A partial payroll check leaves settlement open. A standalone tool, a previous month and a preview never clear this queue.

For a folder without a case or an unmapped export, use the same role tests with the applicable [native checks](../references/cli-routing.md) and original records. Check prior dates and evidence manually where available. With no saved history, treat coverage as unknown and start with the supported checks now. Respect no-save mode. Never claim the monthly runner ran.

### Choose review frequency

Set and reassess the interval for each mapped check when starting a company, resuming work or seeing a material change. Use 30 elapsed days only when there is no better basis. Read existing owner instructions and agreed limits first. Explain any recommended change in plain language and keep the reason and reassessment point in the private handover when saving is allowed.

- **Organization and data.** Match the operating cycle, volume, seasonality, settlement terms and when reliable new records arrive. If a feed is late, flag the data gap and seek current evidence. Rechecking an old export cannot establish today's balance.
- **Financial health and criticality.** Shorten reviews when cash headroom falls, collections slip, exceptions repeat or a critical payment approaches. A suspicious beneficiary change or a deadline before the next review needs attention now. A routine interval must never postpone that check.
- **User priorities and changes.** Respect requested timing and scope. If risk conflicts with the agreed timing, flag the conflict and recommend a change. Reassess after a recovery, incident, new data feed or change in priorities. Avoid extending an agreed interval silently.

For example, a company under cash pressure with daily bank exports might need daily cash and three-day collections checks while profitability stays monthly. Preview with `finance_department.py coverage --case-dir <case> --plan <plan.json> --review-every cash=1 --review-every collections=3 --review-every profitability=30`. Use only mapped check names. Leave unrelated intervals alone. Use `--days 7` only when one interval fits the whole review.

Carry the chosen options into each authorized batch. Only checks actually run by `--run-due` save their interval with the case receipt. A preview or a check that is already current does not save the new timing. Reapply the company's choices in a new case. For background work use [the approved recurring workflow](recurring-finance-operations.md). Changing a case interval cannot add or change a scheduled job.

### Work through a broad review in batches

Use `finance_department.py coverage --case-dir <case> --plan <plan.json> --batch-size 3 --run-due`. The batch prioritizes mapped forensics and bank patterns. Cash can be added for a dependent check. Check `repair_first` before relying on results. The role and workstream lists show the starting position. After execution `remaining`, `next_batch` and `improvements` reflect the new position. Repeat while independent work advances. If the same unresolved checks remain in `still_due`, stop retrying them. Fix the cause or record the missing evidence. Resume from the current plan after a restart. Do not run this broad loop under narrower recurring authority.

Map `bank_patterns` separately from cash and forensics. For an April review with confirmed inflow-positive amounts an example plan entry is `"bank_patterns": {"inputs": {"bank_statements": "working/posted.csv"}, "options": {"positive_means": "inflow"}, "history_periods": ["2026-01", "2026-02", "2026-03"]}`. Use one combined statement with scope and posting dates for these months and April. History supplies the recurring debit baseline only. Omit history for current rows alone. Verify return expectations, statement coverage and account ownership separately. An increase can reflect changed usage or terms.

### Find improvements even in a clean month

1. Read `improvements.by_state` and `review_queue`. Start with changed evidence and due reviews. Check owner terms before measuring any accepted trial. The date is the case month end. For a mid-month decision use memory recall with the actual as-of date. Check for a later decision or withdrawal. A missing store leaves history unknown.
2. For each relevant unreviewed team inspect `finance_department.py catalog --role commercial` or its own role. Use `example_hypothesis` as a starting idea. For `find_baseline` look first for the required operating data. For `explore` inspect actual records, even if the shared check was clean. Check for differences in volume, seasonality and mix. Compare with doing nothing and ask the partner role to challenge costs and side effects. Prioritize by the owner's goal, plausible impact, urgency and evidence. Present only the best supported one or two changes. Record a dated lesson when there is a reason to wait. Never invent an opportunity to clear a queue.
3. Keep one lead topic per role, such as `improvement/commercial`. Keep parallel initiatives on separate company topics and link them in the lead note. For example, after adapting this to the records, save `finance_memory.py note --case-dir <case> --topic improvement/commercial --kind proposal --basis hypothesis --text "Replay a smaller discount for comparable quotes" --baseline "Last quarter by segment and win rate" --metric "Contribution per eligible quote after returns" --stop-if "Lower conversion erases the uplift" --owner "Sales lead" --next-check "Check against actual fulfilled orders" --review-on <date>`. Link registered evidence with `--evidence-id` when using case figures. Public research can suggest a test. Company data must establish the result.
4. Resume with `finance_memory.py recall --case-dir <case> --topic improvement/commercial`. Respect declined and deferred choices. Use the existing owner decision and execution approvals before any change. Record an outcome on the same topic with registered evidence of the comparable result, costs and downside. Separate observed changes from attributable gains. Revisit lessons and outcomes in the next period unless a review date was set.

### Resume an investigation

Start with `handoff.department_history.investigations` in `finance_operations.py next --brief`. Use `finance_department.py history --case-dir <case>` without a role for full case detail. Both work for saved ordinary folders. Monthly role dates stay `not_tracked` until the company has a scoped department case.

1. Check repairs first. Compare `changed_or_unavailable` and `updates_since_last_check` with each check's evidence IDs. A registered correction, changed file, missing receipt or engine change calls for verification before relying on that result. Use the latest confirmed source and preserve the original.
2. Inspect `checks` for the latest attempt per tool, input fields and file set. Follow a verified receipt back to its original rows. A check with findings or limitations needs review. Check existing decisions and resolutions before reopening an incident. `calculations` identifies saved quick-answer work, including its question in the full view. A calculation alone never clears a check or proves an answer passed review.
3. Continue open hypotheses, findings, tasks and review leads by ID. Use `finance_review.py show --case-dir <case>` for lead detail and `case_manager.py resume --case-dir <case> --json` for case context. Counts can overlap. Use the full history for lists truncated in the brief.
4. Compare `no_recorded_check` with the company's activities and `without_verified_use` with its registered files. These show gaps in attributable native checks and quick calculations. Other work may exist. Confirm jurisdiction separately. Run relevant supported checks with the selected case and a private saved output. Register authorized inputs first. A missing, partial or legacy record leaves coverage uncertain. A no-save review creates no durable history.

For a fresh delivery in an authorized records folder use `finance_department.py history --case-dir <case> --records <folder>`. This compares supported file names in the folder and visible subfolders with the evidence manifest. It does not read the contents of unregistered candidates, register them, create a plan or run financial checks. Review `blocked`, confirm the company and period and check for duplicates or corrected versions before using a candidate. A status-only request stays read-only.

### What ran last and what needs another look

A folder answer can have a checked result without a department run. When the handoff says `not_tracked`, treat department dates as unknown. On a broad review, compare available records with the role catalog, test relevant leads and record which evidence supports or limits the answer. For a new eligible monthly case use the setup above when the company, scope and private store are confirmed. Preserve the existing case. Never infer a role sign-off from an answer or start another case to bypass an error.

Read `handoff.department_history` in `finance_operations.py next --brief` for a scoped monthly case. The handoff separates the active period from the most recent indexed earlier department case in the same company, entity, currency, jurisdiction, registration and store. Use the earlier dates as context only. A role can have one completed check and several missing ones.

Use `finance_department.py history --case-dir <case> --role controls` for details even without a plan. Omit the role for all departments. Each check shows the latest attempt, its state and receipt when available. A failed retry retains the earlier `last_checked_at` and supporting receipt. A completed check can still require follow-up. A role's summary shows its latest completed check and earliest scheduled review. Dates are UTC. `never_run` means no recorded department attempt for that check in this case.

History verifies saved results. Always compare current evidence with `coverage` before relying on them. Use the agreed company interval when running checks. For repeat checks on unchanged records, use [approved recurring work](recurring-finance-operations.md). A `coverage --run-due` execution saves its interval for the checks it runs. A read-only preview changes nothing. New checks default to 30 days. Treat unresolved findings, failed attempts and changed evidence as work to assess now, even when the next routine date is later. The dates do not schedule a job or authorize action.

## Invoke one role or coordinate work

Run the commands using `python -B "<SKILL_DIR>/scripts/finance_department.py"` with the approved `FINDET_WORKSPACE`.

| Need | Arguments |
| --- | --- |
| See the available roles | `catalog` |
| Index a large run while retaining the full local receipt | `run --case-dir <case> --plan <plan.json> --brief`. Read the selected `roles.<role>.owner_review`, `options_to_compare`, warnings and referenced checks before answering. |
| Load role-specific tools, inputs and playbooks | `catalog --role treasury` |
| Preview a single role's evidence gaps | `plan --case-dir <case> --plan <plan.json> --role treasury` |
| Run one workstream and preserve the case receipt | `run --case-dir <case> --plan <plan.json> --module collections` |
| Coordinate roles for the same case | `run --case-dir <case> --plan <plan.json> --role cfo --role planning` |
| Run the monthly close and the extra workstreams requested in the plan | `run --case-dir <case> --plan <plan.json>` |

Use the [monthly close plan](monthly-founder-review.md#run-the-monthly-close) to declare inputs and workstreams. The plan is optional when previewing gaps. `inputs_present` means that the paths and plan fields are available. The verification step establishes result quality and scope. `depends_on` marks work such as forecasts that can use a pending cash check. The runner gives the agent a list of workstreams, an `attention` queue and links to the management pack, decision follow-through and original check receipts. If an execution stops, `close.json` lists workstreams pending at its last checkpoint. Other work continues when one workstream is blocked. After a run, use any command listed under `run_next`, and pick the right file when it says `choose_from`. Status `reviewed_in_part` means the results under `withheld` must not be used until their source is repaired. The others can be. Native tools in the catalog remain callable independently, including for narrower or non-monthly cases. Use the [CLI reference](../references/cli-routing.md) for their contracts.

## Answer the decision behind the question

Lead with the most consequential supported answer, the source and date, and one action. When the records are incomplete, give the useful part now and name the missing record that could change the decision. A founder can ask any of these questions without selecting a role.

| Question | Role | What to establish |
| --- | --- | --- |
| How is the business doing? | CFO | Explain the biggest supported change in profit or cash. Separate today's position from the forecast and carry forward open decisions. |
| Can I rely on this month's figures? | Controller | Check the books against bank postings, statement totals and balances. Identify timing differences, unexplained balances and missing support. |
| Can we cover the next payments? | Treasury | Compare checked cash with the minimum. Name the first week below it, the lowest projected balance and the payments or receipts to confirm. Keep today's gap separate from the total projected gap. Carry the [Treasury review](cfo-cashflow-runway.md) forward until the owner records an outcome. |
| Which bills should I review before paying? | Payables | Trace bills through approvals, delivery, credits, split payments and bank postings. Distinguish a repeated export from a second payment. |
| Which customers still owe us money? | Receivables | Show dated overdue balances. Reconcile allocations, deductions and posted credits before preparing a collection request. |
| Did employees receive the intended amounts? | Payroll | Start with the register to check gross earnings less total deductions against net pay. Keep payment unverified until the salary bank export arrives. Match by employee and destination, then review differences and missing remittance records separately. |
| Are we getting the terms we agreed? | Commercial finance (`commercial`) | Compare the effective agreement to performance, billing, credits, reversals and settlement. Identify the next notice deadline and the decision it affects. |
| Which tax differences need my CA? | Tax | Compare purchase, sales and withholding records for the confirmed registration and period. Ask for conflicting invoice dates or missing challans before concluding there is a shortfall. |
| We received funding. What must we check before we use it? | CA/CS coordination (`ca-cs`) | Reconcile receipt and terms, then separate accounting, authority and filing questions for the appropriate advisers. |
| Sales grew. Why did we keep less money? | Business and financial analytics (`analytics`) | Trace the change to operations, contribution and collection timing. Test an alternative explanation before proposing a change. |
| What changed against plan and can we afford a hire? | Planning | Compare paired figures, explain what drove the difference, and show the scenario assumptions. A monthly profit estimate alone cannot establish payment capacity. |
| Should we expand, partner or wait? | Corporate strategy (`strategy`) | Compare the opportunity with the best alternative, including the cost of missing the window. Check capacity, concentration and time to cash. Ask what would justify scaling or stopping. |
| Where could money be leaking? | Controls | Trace the strongest signal back to its source. Test a legitimate explanation, give the next independent check and avoid double counting related findings. |
| Why does my dashboard disagree with the books? | Finance systems | Check the definition, units and reporting dates first. Show the two comparable figures or identify the stale source to refresh. |

Read the management pack's review queue and the relevant check receipt. A row count describes coverage. Use the underlying comparisons and original locations to answer the question. A failed review requires correction and a rerun before presenting the affected conclusions. A planned input that has not arrived can leave other checks usable. On refresh, revisit the same case and explain which conclusion changed.

The close records selected authorized files in the case manifest with unverified ownership when no registration exists. Register known owners and independence using the evidence workflow. Keep originals intact, place derived mappings under the case's `working/` directory and retain original locators. Supply a changed export at a new path so earlier evidence remains reproducible. The preview leaves the evidence register unchanged.

In a small business the same person may own several decisions. For a larger group run the work within each entity, period and currency and use existing approval chains for handoffs. Prepare proposed actions locally and check actual authority before acting outside the case.

For cash tied up in operations, run `--module working_capital` or use the receivables, treasury, planning or CFO role. Start with the [working-capital evidence plan](monthly-founder-review.md#working-capital-and-collections-follow-up). Use `collections-close` when original invoices, receipts, allocations and posted bank credits become available.

## When to involve a specialist

Use `catalog --role ca-cs` or `catalog --role analytics` for the relevant questions. Start with the actual event or decision. A document review, call preparation or proposed trial can begin without a monthly close. Select only the relevant `--module` when running financial checks. Keep specialist drafts and original records private. Check the role's `review_limit` even on a clean run.

### CA/CS coordination and corporate governance

1. Find the entity, legal form, jurisdiction, event, date, affected decision and existing advisers. Use the local equivalents of the chartered accountant (CA) and company secretary (CS). For a sole trader, skip corporate meeting questions unless the underlying transaction involves a company. Use the actual engagement and decision rights.
2. Build a short chronology from the agreement, money movement, books and available authority records. Distinguish proposals, executed documents, submissions, acknowledgements and final outcomes. Check amendments and the exact entity. Identify any time limit from current applicable authority or dated advice. Mark a proposed internal follow-up as such. Avoid invented filing dates.
3. Give each necessary reviewer a separate [private brief](from-finding-to-action.md) on an owned task with its supporting records. Keep unrelated client, employee or investor details out. Explain the decision that depends on the reply and what can continue meanwhile. Escalate conflicting conditions to the CFO. A user's approval in FinDet cannot confer corporate authority or replace professional sign-off.
4. Compare replies with the relevant updated books, signed records, registry or portal status. Record unresolved conditions, date, evidence and next check in [company history](company-history.md). A draft, a completed reminder or a clean tax check cannot settle these questions. Leave certification, legal opinions, signing and filing to appropriately authorized people.

Example for money received from a director with draft paperwork only

- **To the accountant** — “The transfer is visible in the bank. Which terms support its classification, and how should we handle the entry while those terms are being confirmed?”
- **To the governance adviser** — “We have a draft for this transaction. Please confirm the authority and records required for this entity, what is already effective, and any applicable filing and deadline. Can you point us to the supporting record?”

### Business and financial analytics

Start from a decision such as changing a price, dropping a customer or opening a location. Agree the measure, period, unit and comparison group. Reconcile the detail to an independent total before comparing segments. Test for duplicated rows, changed definitions, missing groups and seasonal mix. Keep individually identifiable records out of summaries unless essential and authorized.

- **Find the driver.** Compare similar orders, customers or jobs. Trace realized price, volume, mix, returns, variable costs, delivery effort and capacity where supported. Separate the impact on contribution from collection delays, inventory and terms. Keep any unexplained difference explicit.
- **Challenge the proposed action.** Check which costs actually stop, what capacity can be reused and how quickly. A line can contribute before shared overhead and show a loss after allocation. Ask operations what changes on exit. A missing allocation leaves line profit unresolved.
- **Prepare a test.** For example, try revised freight terms on comparable new orders. Agree the baseline, owner, duration and stop condition with the business. Track retained orders, contribution and cleared cash. Reconcile the next comparable period. State what else could explain the change. Use [additional tools](analysis-options.md) only when the question requires them.

Give Planning the tested assumptions, Treasury the timing, Finance Systems any reporting defects and the CFO one recommendation with its strongest objection. Preserve the baseline and the user's actual decision.

### When a commercial term changes the answer

Use `catalog --role commercial` to select only the relevant checks. Start with a single agreement or invoice. A check of payment or collection alone leaves the contractual question open. Verify that the sales or purchase terms apply to this party, period and volume tier. Use the [supplier credit workflow](vendor-payments.md#follow-a-supplier-credit-through-to-settlement) to trace an offset, refund or reversal. Record any [confirmed benefit](monthly-founder-review.md#when-a-decision-has-a-measurable-outcome) once.

For a discount, minimum purchase, rebate, renewal or service credit, identify the effective agreement and amendment, the exact party, the triggering event and the notice window. Ask the operating owner what was delivered or accepted. Have Payables or Receivables trace invoices, offsets, credit notes and settlement. Ask Analytics whether the term remains worthwhile after service costs and cash timing. Avoid counting a credit again as a saving. If the right is disputed, prepare a clause reference and event chronology for counsel. Offer a reconciliation note or a draft clarification, and verify the eventual adjustment before closing.

### Read the money terms before signing

Give the owner one line for each term that matters, with the clause and the most it could cost:

- **Price and increases:** what is fixed, what can rise, by how much and with what notice.
- **Payment:** what starts the clock. "On acceptance" or "when our client pays" can mean never.
- **Liability:** is there a cap, and does it cover both sides? Is anyone giving a personal guarantee?
- **Leaving:** who may end it, the notice, any exit fee, and what must be paid anyway.
- **Renewal:** does it renew by itself, and what is the last day to say no?
- **Commitments:** minimum quantities, exclusivity, penalties, deposits and who owns the work.

Put the last notice date in the owner's tasks. Send a clause that could cost more than the owner can bear to a lawyer.

## Review an existing dashboard or operating report

Use `dashboard_review` when the existing report influences a decision. Confirm the operator, coverage and definition of each material metric. Supply `reported_metrics` and `metric_controls` from separate authorized sources. Both use `metric_key`, explicit `basis`, `unit`, `value`, `data_through` and review scope. Controls also give `required_through`, the confirmed freshness requirement for that metric. Percentages use the same basis and scale on both sides. A difference compares the two exports on the agreed basis and date. Independent source evidence and the approved calculation support any correction.

The close can prepare a local review decision for a stale or differing metric. Use the original workpapers and authorized report tools to investigate the cause, then prepare a corrected calculation, revised report or workflow change where it would improve a decision. Record the outcome after the finance owner reviews it. Use the [decision workflow](monthly-founder-review.md#business-line-profit-and-decisions) for scoped approval and evidence. External changes require authority for the target system and action. Use [recurring finance operations](recurring-finance-operations.md) to run this and other approved workstreams as fresh records arrive and resume their open decisions.
