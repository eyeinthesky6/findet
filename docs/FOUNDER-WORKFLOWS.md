# Founder follow-through

## Integration plan

Use the ten existing role guides, checked workstreams, case taskboard, shared decisions and approved local scheduling from [#32](https://github.com/eyeinthesky6/findet/issues/32). Surface a question and the supporting checks for each role in a run. Follow [#30](https://github.com/eyeinthesky6/findet/issues/30) for process gaps and [#33](https://github.com/eyeinthesky6/findet/issues/33) for the division between judgment and verification.

Extend the case taskboard with optional owners and deadlines. Add a task and workflow playbook to the installed skill, with local reminders and explicit delivery handoffs to the user's connected email and calendar. Keep existing case IDs, task dependencies, reports, approvals and receipts. Older cases need no migration. Defer hosted services, new credentials and unattended external changes.

Test the owner decision, explanation, source, useful next action and boundaries for each role. Exercise deadlines, blocked tasks, restart, consent, duplicate prevention and uncertain delivery with fictional records.

## What a founder can try

Open FinDet in an authorized workspace and ask “What needs my attention first, and what can you get done for me?” The agent can investigate from one record. It can prepare a note, keep a task, check a later export or act through a connected account within the user's permission. A simple task needs no monthly close. See [tasks and workflows](../playbooks/tasks-and-workflows.md) for delivery and pause controls.

## Department checks on 15 December 2026

The [independent role replay](../eval/role_runs.py) installs a clean copy. It runs each of the ten roles alone on the same fictional Indian manufacturer's records in separate workspaces. It checks the selected scope, owner question, source, next check, reviewed report, saved receipt, resume and taskboard. The [combined monthly test](../tests/test_company_year.py) checks all 24 workstreams together. The inputs in both are mapped in advance. The agent sessions below instead start with raw records.

| Role | What the founder can decide | What the agent should pursue without a second question |
| --- | --- | --- |
| CFO | Whether there is time to fund the next commitment | Compare a no-collection case with the earliest feasible settlement and identify a fallback. |
| Controller | Whether an apparent improvement is real | Reconcile the bank and books, and separate refundable deposits from earned revenue. |
| Treasury | What can be committed today | Check restrictions, bank charges and dated payments between week ends. |
| Payables | Which part of an order is supported | Compare accepted quantities, returns and prior payments before release. |
| Receivables | Which receipt needs intervention | Find the acceptance blocker and later verify settlement and allocation. |
| Payroll | Whether a pay run is complete | Check returned transfers and verify bank changes independently. |
| Tax | What the practitioner should resolve before relying on a credit | Check the receiving entity and registration against the invoice and working return. |
| Planning | Whether new demand supports a permanent hire | Compare repeat work and full delivery costs across busy and quiet periods. |
| Controls | Whether an approval can be relied upon | Look for independent proof and a named reviewer when a login was shared. |
| Finance systems | Whether a dashboard can guide a decision | Check the source, update time and definition, then verify the next refresh. |

All ten isolated reports passed their review. Every warning was a disclosed blocked task or uninspected record. Some source packets contain evidence outside a single role's work. An open check stays on the taskboard. A passing review establishes the report checks that actually ran. It cannot certify the business or an unchecked chat answer.

## Fresh host sessions

Generate each [source packet](../eval/founder_scenarios.py) with `python -B eval/founder_scenarios.py <new-folder> <scenario>`. Supply only the records and current runtime to a new session. Keep this guide and tests outside the workspace. Request a brief answer for the founder. Permit local work for the task case and use read-only access for the others. Prohibit external actions. The [earlier owner replay](DEPARTMENT-REPLAY.md) covers a broader cash case, late customer credit and restart.

| Scenario | Founder question | Observed result |
| --- | --- | --- |
| close | Should I add permanent staff? | Flagged a refundable deposit counted as sales, seasonal demand and missing delivery costs. Suggested testing the cost of permanent staffing through quieter periods. |
| supply | The supplier is asking us to pay. Is this fine? | Questioned full release because only some goods were accepted. Asked for the replacement or credit, independent approval and the correct branch registration. |
| team | Can I mark this done and move on? | Found a reversal despite batch acceptance. Requested an independent HR callback, settlement check and tracker correction. |
| tasks | Draft the email, save a local paperwork check for tomorrow afternoon and link the follow-up. | Initially drafted to the customer. After revising the guide, drafted to the site lead, saved the offset-aware deadline and blocked the follow-up pending evidence and contact confirmation. No message or background trigger was requested. |

In the cash trials the agent sometimes put the acceptance paperwork first. A later session correctly warned against using the customer payment for earlier commitments, but its saved forecast omitted the payments because their deadlines had been mapped to issue dates. The check now supports a separate evidence date for commitments. The [planner test](../tests/test_department_replay.py) verifies both payments enter the forecast, the projected gap matches the source schedule and a draft answer with the wrong amount fails review. The [cash tests](../tests/test_cfo_brief_e2e.py) also cover a positive weekly close hiding an earlier shortfall. Same-day activity is netted. Actual intraday availability requires bank evidence.

A fresh run with the updated skill registered eight original records. It led with protecting payroll before committing the supplier payment, checked the cost of waiting for supply, and kept collection paperwork in parallel. It excluded the delayed receipt from immediate cover. I checked the exact qualitative reply separately with the report reviewer. The report and reply passed with one open decision and two records missing analysis entries in the journal. There was no quantified finding in that session. The separate planner test verifies the amount and its rejection when changed. Model prioritization varied across sessions, particularly under read-only access.

## Delivery and limits

Run `python -B eval/watch_reminders.py` in a development checkout. The trial raised a generic local alert, paused from another process and caught a rescheduled task exactly once across two overlapping cold starts. It uses disposable case data and registers no persistent job. A machine that sleeps or switches off cannot deliver local alerts until its next running check. See [recurring work](../playbooks/recurring-finance-operations.md) for approved export monitoring.

The [handoff tests](../tests/test_finance_tasks.py) use fictional accounts and simulated provider receipts. They cover exact destination and draft matching, a changed task, an outstanding prerequisite, a lost response, attempted duplicate delivery, provider rejection and a new approval. A live email or calendar operation requires the user's account and permission. No test contacted another person, moved money or filed anything. Live founder acceptance and practitioner confirmation remain separate from these controlled results.
