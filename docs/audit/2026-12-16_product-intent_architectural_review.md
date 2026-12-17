# Can a founder hand FinDet a finance problem and expect it to stay handled?

16 December 2026 · Local build 2298a7a · Product review only

**FinDet can deliver a useful first decision. It cannot yet be relied upon to keep the whole finance agenda current.** The most important failure is between successful steps. A reviewed answer can leave the company without a record of the action it recommended. Even an explicitly saved task can disagree with the company inbox.

## Scope

The [charter](../PRODUCT.md) and [issue 32](https://github.com/eyeinthesky6/findet/issues/32) ask FinDet to explain what happened, investigate why, anticipate what comes next, help management act and check the outcome. The owner should be able to ask an ordinary question at every stage. The agent interprets business meaning. FinDet owns evidence, reliable calculations, authority and continuity. The host can provide access, timers and delivery. Financially relevant controls and proposed procedures are in scope. Running the whole business is optional work delegated by the owner.

## Evidence checked

The [requirement trace](2026-12-16_issue-coverage.txt) maps all ten GitHub issues and nineteen comments returned for this repository. It covers 2,224 nonblank source lines in 159 section ranges, all 83 numbered blueprint sections, 120 individual checklist items and 53 additional scenario or requirement entries. Line numbers are relative to the linked body or comment on the audit date. Headings, research references, status updates and related lines are grouped. The checklist and scenario entries overlap the sections. They are not a denominator for product completeness.

| Checklist assessment | Items | Meaning |
| --- | ---: | --- |
| Observed gap | 9 | A concrete failure or design conflict affects the requested behavior |
| Partial | 54 | Some implementation exists, with a substantive step or integration missing |
| Tested slice | 15 | Evidence for a bounded behavior, without assuming the entire user journey |
| Field proof | 12 | Independent use, operator or longitudinal evidence needed |
| Research | 12 | Compare or evaluate before adopting |
| Separate or deferred | 17 | Engineering experiments or later product options |
| Keep | 1 | An explicit boundary to preserve |

- [#32](https://github.com/eyeinthesky6/findet/issues/32), [#30](https://github.com/eyeinthesky6/findet/issues/30#issuecomment-7540738090) and [#33](https://github.com/eyeinthesky6/findet/issues/33) are the product contract, including continuity and adaptability. Agent judgment and deterministic checks both belong.
- [#28](https://github.com/eyeinthesky6/findet/issues/28) and [#31](https://github.com/eyeinthesky6/findet/issues/31) require professional, mixed-business and independent installation evidence. The India-first order stands. [#1](https://github.com/eyeinthesky6/findet/issues/1) is a retained verification foundation.
- [#52](https://github.com/eyeinthesky6/findet/issues/52) is a document trial. [#29](https://github.com/eyeinthesky6/findet/issues/29) is development automation, [#22](https://github.com/eyeinthesky6/findet/issues/22) closed local-model research and [#47](https://github.com/eyeinthesky6/findet/issues/47) synthetic feedback. None proves finance adoption or requires a new runtime.

## Tool baseline

The local commit includes the latest statement fixes. At inspection, remote main was 2b4162e and [draft PR 56](https://github.com/eyeinthesky6/findet/pull/56) was at 2e0079a. The GitHub releases list returned no entries. Separate local, branch and independently installable product claims. The [architecture](../ARCHITECTURE.md), [roadmap](../ROADMAP.md), [earlier acceptance review](../FINANCE-DEPARTMENT-ACCEPTANCE.md), [department replay](../DEPARTMENT-REPLAY.md) and [follow-through trial](2026-12-16_follow-through.md) provided the baseline. Earlier recorded failures were not assumed to persist.

## Agent-led review

**What worked.** In the previous isolated runs the same broad owner question over selected public Infosys statements yielded checked replies on Codex, Hermes and Antigravity within five minutes. This audit reopened those workspaces. A role catalog returned 14 roles and 24 distinct workstreams. The close defines 16 standard and eight on-demand checks. There are additional independent checks outside the close. Current tests exercise shared decisions, a Treasury objection that stops a Strategy handoff, duplicate benefit prevention, a forecast compared with bank actuals, partial inputs and restart. These are valuable building blocks.

**What the owner should experience.** “How are we doing?” should produce one priority, why it matters, a limitation and something useful already prepared. “What happened with that?” should retrieve the same decision, test new evidence, finish the next authorized work and explain what remains. A status question stays read-only. A timer requires an approved operation and a demonstrated wake. A recommendation alone does not authorize execution or automatic enrolment.

## Findings

### 1. The fastest answer can be a dead end

[Statement save](../../scripts/statement_review.py#L61) uses a full date, a key derived from the first selected comparison, and one completed task. It saves the recommendation as text. It supplies no company ID, store or review scope. In a new sample case, decision listing and recurring preparation rejected the missing scope. The company inbox rejected the absent store. A second identical selection was refused as existing. Reversing the same two selections produced two cases. This establishes duplicate case identity, not double-counted exposure.

In the earlier real-agent workspaces Hermes and Antigravity returned one done task, no open tasks and no company context. Codex reported pending reindex. The saved answer existed. The reason for the absent usable index was not established. Finishing a one-off answer is valid. Losing the ability to recall the proposed next investigation as an open proposal is the gap.

### 2. The owner and the agent can see different work

In a temporary scoped INR company, add a pending past-due salary verification via [upsert-task](../../scripts/case_manager.py#L2247). The case agenda had the work. The company inbox showed zero until an explicit resume. After marking it done the inbox retained the request until the second resume. [Resume synchronizes the store](../../scripts/case_manager.py#L2555). The [inbox reads the projection](../../scripts/case_manager.py#L3746).

Open a second monthly case after synchronizing the first. The new company inbox still included the old obligation. [The next-work lookup](../../scripts/finance_operations.py#L397) returned no open tasks from the selected case. The older task remained accessible by direct agenda. These observations show inconsistent retrieval, not destroyed records. Ready case tasks are also [classified as needs_you](../../scripts/state_store.py#L1926) even when an agent could inspect the evidence. Readiness and the need for owner intervention are different questions.

### 3. Selection is too dependent on recency and the host

The lookup examines five recent cases before deciding whether the company is unambiguous. In two unbound cases with distinct business names, the second was automatically selected. In a seven-case run one company disappeared from the five-case window. This is an ambiguity risk. No unauthorized transfer was observed.

After a source edit, lookup still located the intact saved answer. [Full resume](../../scripts/case_manager.py#L2479) correctly flagged the changed source. Keep both checks. A located document must not become a current conclusion by implication.

### 4. Automation exists for configured work

[Recurring operations](../../scripts/finance_operations.py#L617) watch approved monthly folders and skip those without a plan. [The approval policy](../../scripts/finance_operations.py#L78) expects a scoped Indian monthly case and shared store. A due trigger can advance an approved plan, check evidence, preserve receipts and prevent re-running completed work. Ordinary case continuation suggests next steps. It does not itself run arbitrary new objectives. An attempted advance without an identified approved workflow was refused. Keep this protection.

### 5. Standard questions need repeatable evidence paths

| Owner question | Available today | What remains dependent on the agent or further proof |
| --- | --- | --- |
| Can we make payroll and pay suppliers on time? | Treasury, Controller and Payroll check dated commitments, cash and individual credits | Build the schedule from ordinary files, resolve priority conflicts and track returns to settlement |
| Why did profit rise while cash fell? | CFO, Treasury and Analytics compare statements, balances and working capital | Separate tax, investment, timing and collections using compatible periods. Evidence is needed for causes |
| Where is margin disappearing? | Planning and Analytics compare budgets, contribution, overhead and allocation | Link price, volume, mix and direct cost to original jobs or customers. Show which explanation survives |
| Who should we collect from or pay first? | Receivables and Payables check allocations, terms, acceptance and duplicate risks | Rank by dates and consequence, prepare the internal request, recheck credits before outreach, confirm settlement |
| Which contract, commission or refund is costing us money? | Commercial and Controls can compare terms and transaction evidence, follow selected credits | Cover eligibility, thresholds, rebates, reversals and renewals without an improvised calculation |
| Can we hire, expand or take a large order? | Strategy, Treasury and Planning compare scenarios and competing recommendations | Model collection delays and dated obligations together. Record the owner’s choice and revisit the actual return |
| What is due and what needs the adviser? | Tax and CA/CS screens, evidence gaps, specialist handoffs | Verify applicability, obligation dates, sign-off and later filing or payment receipts with a practitioner |
| Which reports can we trust and what control should change? | Finance Systems, Controller and Controls compare dashboards, source records and process evidence | Link a gap to a draft control, adoption decision and later conformance. Preserve zero-loss weaknesses |

The [planning model](../../scripts/finance_plan.py#L20) provides six bounded inputs. Profitability is organized by business line. Specialist guidance broadens judgment but cannot supply missing contracts, client allocations or evidence. In a layout probe, changing headers to Organisation, Division, Name, Units and month labels removed all fast comparisons. The tool directed the agent to the normal workflow. This does not prove the whole product cannot map those records. It exposes the gap between [general discovery](../../scripts/discover.py) and [the optimized path](../../scripts/statement_claims.py#L68). The review checks specific computations. A correct comparison alone cannot prove a causal sentence.

## Recommended fixes

1. **One company handoff.** Use the existing case journal for task history, the company store for decisions and outcomes and the workspace index for location. Reconcile missing or stale projections after writes and at startup. Select by authorized company and objective before recency. If the company is unknown, keep a provisional case. Bind it after confirmation without retyping or inventing jurisdiction. Preserve the original reporting interval.
2. **One active objective across periods.** Preserve a recommendation as proposed, not approved. Link it to the existing request, evidence, owner, next action, blocker, due date or event, decision and success test. Close the calculation separately from the issue. Surface one ranked list across cases and reconcile opposing recommendations in the CFO view.
3. **A small startup response.** Return identity and scope, goal, last verified outcome, changed sources, top actionable work, the smallest blocker and wake status. Add counts, a continuation cursor and source handles. Detailed receipts, evidence and history stay on disk. Keep the full resume for investigation and recovery. Run integrity checks locally even when returning a short answer.
4. **Make common decisions callable.** Extend [role guidance](../../references/role-questions.json) and existing workstream definitions with evidence requirements, mappings, contradiction checks, safe partial answers, action drafts and closure tests. Use company-approved meanings. Allow novel questions. Keep host scheduling optional and company memory portable.
5. **Measure behavior across sessions.** Trigger the next safe step after a real state change or authorized wake. Stop when complete, waiting, paused or outside authority. Distinguish work FinDet can do from decisions only the owner can make. If no wake is active, disclose that fact once. Suppress repeated unchanged alerts.

## Verification

- Ran 80 focused tests for operations, workspace, tasks, host contracts, memory, coordination and department flows. Ran 61 further tests with 11 subtests for novice flow, statements, first use, CFO brief, company replay, close, resources and process gaps. All passed. The company-year pytest entry runs one prepared month. Its separate twelve-month execution is earlier evidence.
- Fresh subprocess probes used disposable cases. With one versus sixty pending tasks in a scoped company, next-work output grew from 2,998 to 4,776 bytes. Full resume grew from 7,101 to 69,757 bytes. Agenda grew from 561 to 11,586 bytes. The continuation preview held three actions. The brief role catalog returned 1,592 characters versus 10,389 for the general catalog. These are output sizes, not measured token costs. No full suite, deployment, new autonomous model trial, user contact or live financial action was performed.

## Follow-up

Make one supplier or bank investigation the release exercise. Start with an ordinary export and a vague question. Introduce a competing payroll deadline. Restart with no chat history. Provide a correction, a second month and an unrelated company with the same supplier name. Require the agent to find the right work, avoid a duplicate, produce the next document, respect approval, and check the outcome before claiming recovery. Then repeat across cash, collections, margin and statutory work. Score wrong conclusions, missing actions, unnecessary questions, repeated evidence requests, context size, first useful result and final verified outcome separately. Keep the reported ₹50 crore business reaction as a positive signal. It does not establish repeatable independent operation.
