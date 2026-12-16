# Can the finance team act on the same decision?

15 December 2026 · Working checkout on `main` based on `73dfb0c`, including unpublished changes.

**Release recommendation.** Keep cross-department recommendations under human review. Validate the first three findings before relying on unattended handoffs. The main risk is losing the connection between advice, the underlying facts and what the owner allowed.

**Follow-up.** The [owner decision review](../DEPARTMENT-REPLAY.md#owner-decisions-across-eleven-roles) records subsequent changes, tests and limits. The findings below describe the earlier checkout.

## Scope

Follow one issue across role selection, checks, company memory, CFO review, owner decision, tasks and handoff. Check whether role order, late evidence or different company registrations change the result. Assess business defaults separately from arithmetic and permission controls. This is a focused review of these paths. No product code changed.

## Evidence checked

The [roadmap](../ROADMAP.md), [architecture and earlier assumption inventory](../ARCHITECTURE.md), [CFO instructions](../../playbooks/financial-inquiry.md#resolve-competing-objectives), [history rules](../../playbooks/company-history.md), [action approvals](../../playbooks/tasks-and-workflows.md#approval-and-delivery) and the live CLI paths below. The relevant product decisions are in [#30](https://github.com/eyeinthesky6/findet/issues/30), [#32](https://github.com/eyeinthesky6/findet/issues/32) and [#33](https://github.com/eyeinthesky6/findet/issues/33).

## Tool baseline

Inspected the working tree, role definitions, scripts and tests. Ran real local commands in temporary private workspaces using fictional cases. Used existing helpers in [test_finance_close.py](../../tests/test_finance_close.py), [test_finance_tasks.py](../../tests/test_finance_tasks.py) and [test_company_year.py](../../tests/test_company_year.py). No external provider operations, live money, company records or live scheduling.

## Agent-led review

The instructions ask the agent to compare feasible choices and preserve dissent. The agent can currently put two views into one proposal through `finance_memory.py note --perspective`. That is useful when a single agent already knows both views. Independently submitted `finance_decisions.py` proposals have different storage rules. Neither that register nor the task handoff requires a link to the selected history revision. This explains why a plausible answer in one chat does not prove agreement after restart.

The agent should retain judgment over what matters, when two choices conflict and which alternative best advances the owner's goals. FinDet should enforce scope, revision identity, source integrity, dependency state and approval boundaries. The trials below exercise those mechanics. They do not measure how often a particular model notices and compensates for them.

## Findings

### 1. An outdated action can still be claimed

**High priority.** In a ready Payables task, prepare a source-backed brief, prepare an email and record the exact fictional approval. In separate runs, replace the brief with a Controller recommendation to close internally, or modify the original file without changing the task. Both times `finance_tasks.py claim` returned `claimed` for the original email. With the replacement brief the agenda already identified Controller. The trial ended before any provider call.

[Proposal and claim](../../scripts/finance_tasks.py#L114) bind the task and message. [The brief](../../scripts/finance_tasks.py#L232) verifies originals when drafted, then stores its link outside the task object. A changed brief or file leaves the approved task digest unchanged. This affects an action based on a finance review. A standalone calendar request need not have financial evidence.

**Acceptance.** For an action based on a review, bind the specific brief, decision revision and supporting evidence. Recheck those dependencies before the first claim. Return a specific change and require review on a mismatch. Preserve single-use claims and reconcile uncertain provider outcomes before retrying.

### 2. Two departments can disagree and both receive a success response

**High priority.** Use the same company, April case and `--key pune`. Strategy proposes reserving a branch by 30 June using EV-001. Treasury proposes holding for funding by 30 April using EV-002. Both `propose` calls reported `registered` with the same ID. Listing showed only Strategy, its original action, date and source. A separate run rejected the original and proposed a free trial with new evidence. It again returned `registered`, left only the rejected version and produced an empty inbox.

[The store](../../scripts/state_store.py#L1088) hashes scope and key, then ignores conflicting inserts. [The command](../../scripts/finance_decisions.py#L171) reports success regardless. Identical retries should be harmless. A different action, date, owner or source deserves a visible revision or conflict.

**Acceptance.** Retry an identical proposal once, then submit changed views in both orders. Keep all distinct evidence and prior owner decisions. Have the CFO explain the trade-off and identify which view the owner adopted. Changing a rejected proposal must never reactivate it silently. A material change should surface for review.

### 3. Case and registration context can be lost

**High priority.** With one company and two otherwise identical April scopes, propose a tax-credit review from REG-EAST. REG-WEST could list it and record acceptance against it. The East record then showed West as the accepting case. [FinanceDecisions](../../scripts/finance_decisions.py#L33) drops registration and [the store](../../scripts/state_store.py#L1123) checks entity, currency, jurisdiction and period. A company-wide cash decision may legitimately span registrations. A filing-specific decision needs an explicit scope.

Separately, for a different entity within the same company, the scoped decision list was empty as expected. [The inbox](../../scripts/case_manager.py#L3642) still included the first entity's branch proposal and [workspace recall](../../scripts/workspace_memory.py#L268) returned it in company context without its originating entity. The company-wide view is intentional. The gap is the lack of a clear boundary between group information and applicable case work. This test did not show cross-company access.

**Acceptance.** Keep the group overview available and label each item's scope. Default case advice to applicable records. Bind registration-sensitive actions to their original registration. Treat ambiguous legacy rows as needing confirmation. Preserve history when migrating identifiers.

### 4. A narrower role run can undo completed work

Using the same fictional maker case and evidence plan, run `finance_department.py run` with Treasury, then Strategy, then both. The forecast task went from `done` to `blocked` to `done` with no input change. [Strategy requests forecast without cash](../../scripts/finance_department.py#L58). [Forecast](../../scripts/finance_close.py#L447) looks for the current run's cash check, and [task recording](../../scripts/finance_close.py#L523) overwrites one common task.

**Acceptance.** Resolve authorized prerequisites or validate and reuse a matching receipt. If the role cannot access a dependency, report that role's limitation without undoing valid work. Reopen for genuinely changed evidence. Never expand an approved recurring workflow automatically. Test reverse role order and stale or mismatched bank records.

### 5. The inbox can show the wrong priority and next step

- Give growth goal “Open Pune branch” priority 1 and control goal “Review vendor account changes” priority 5. A branch proposal with no amount was aligned solely to vendor account changes in both Simple and Advanced. [Goal alignment](../../scripts/state_store.py#L1666) uses source type and amount presence. The growth category never participated in this match.
- In the April IN-MAKER case, create `option-0` through `option-11`. Set option 8 due on 30 April, the others on 15 December. It came first in the decision list, tenth in Advanced and was absent from the five Simple items. Both inbox modes omitted follow-up due dates. [Inbox selection](../../scripts/state_store.py#L1635) omits decision deadlines and [sorting](../../scripts/state_store.py#L1806) ultimately uses the ID. Timed case tasks have a separate due-date path.
- After the owner accepted a proposal subject to a pilot, the decision list said accepted. The inbox still showed the original recommendation under `needs_you` without the acceptance or condition. Keeping it open until evidence of completion is correct. The next action should reflect what was accepted and who owes the next step.

**Acceptance.** Preserve actual goal links, owner direction, due date, acceptance conditions and next responsible person across list, inbox and resume. Unknown alignment stays unknown. Select the compact view after considering deadlines and materiality. Avoid ordering unlike currencies by raw value.

### 6. Entering an old policy late can hide the current one

First record two reviewers effective 20 April. Then enter a historical rule for one reviewer effective 1 April and expiring 19 April. Recall for 14 April correctly returns one reviewer. Recall for 29 April returns the expired earlier rule. [Applicable history](../../scripts/state_store.py#L898) orders eligible rows by insertion revision. The newer effective rule is missing from the selected baseline.

**Acceptance.** Distinguish effective dates from entry dates. Preserve corrections and explicit withdrawals. Handle overlapping or ambiguous terms visibly. Test both entry orders, same-date correction, expiry and withdrawal without reviving an expired rule.

### 7. Business assumptions are embedded in checks and recommendations

| Reproduction or code observation | Change |
| --- | --- |
| At revenue 1,000,000 and prior gross margin 50%, current costs of 519,900 produced 48.01% and no margin action. Costs of 520,000 produced 48.00% and advice about subcontractors and unbilled revenue without business-model evidence. [CFO actions](../../scripts/cfo_brief.py#L883) | Retain the calculation. Show the movement and impact. Treat the threshold as a labelled screening default, use confirmed company policy where available and let the agent investigate plausible causes. |
| The same positive PO invoice with no matching goods receipt produced no finding or coverage limitation when labelled `maintenance`. It produced a missing-proof finding with `parts` or explicit `category_role=goods`. [Completeness](../../scripts/checks/completeness.py#L353) | Use confirmed mappings. If unclear, disclose that delivery applicability is unresolved and seek the right proof. A service might need acceptance instead of a warehouse receipt. |
| [Generated follow-ups](../../scripts/finance_decisions.py#L68) assign several owners by generic role and dates seven days after month end. [Scheduled summaries](../../scripts/finance_operations.py#L583) take the first three attention rows. These are code observations, with no missed live deadline demonstrated. | Identify proposed owners and dates as defaults. Reuse confirmed responsibilities and actual deadlines. Show a short prioritized handoff with access to the remaining records. |

## Recommended fixes

The [implementation comparison and five local handoff cases](../OSS-EVALUATION-RESULTS.md#finance-team-coordination-and-approvals) show which patterns to borrow and why new evidence needs an explicit link to the affected decision.

1. Protect scope and stop outdated finance actions at claim time. Keep manual, independent tasks working.
2. Extend the existing decision record with revision links to evidence, role views, the owner's choice and the action. Preserve exact retries. Surface competing or changed proposals to the lead agent. Reuse the existing history, agenda and receipts.
3. Fix effective-date recall and derive list, inbox and handoff from the same scoped decision state. Make role execution order irrelevant for unchanged inputs.
4. Move unsupported business interpretations to the agent or confirmed company policy. Keep exact arithmetic, identity checks, authorization, bounded reads and deterministic verification in code.

## Verification

15 focused tests passed across finance memory, combined role review, task approvals, CFO isolation and one fictional maker month. The additional cases above ran outside that suite in disposable workspaces. The regression suite did not contain these counterexamples. No full suite or real provider exercise was run.

## Follow-up

Promote the reproductions to failing tests before repairs. Replay a supplier credit from Payables through Treasury, Controller, the CFO and an owner decision. Restart the host, add a bank correction and attempt the earlier handoff. The owner should see one current recommendation, evidence for both perspectives, the superseded draft and the next authorized action. Include a clean case where the unchanged approved action remains available exactly once.
