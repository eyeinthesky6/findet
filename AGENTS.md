# FinDet project instructions

## Skill first

The owner chose [one skill](SKILL.md) on the existing finance implementation. Start with the owner's decision and [the department index](references/capabilities.md#department-index). Use [the procedure map](docs/PROCEDURE-MAP.md) to trace a method to its implementation. When connecting a program to a job, keep the index, [role directory](references/department-directory.json) and [command reference](references/cli-routing.md) consistent. Verify the installed catalog and actual use. The agent chooses the software. A direct question may require only the supplied facts. For a review, follow [the team guide](references/team-review.md), consolidate the evidence and disagreements, and let the CFO give the recommendation. Keep filing disabled.

- Put financial questions, hypotheses, competing explanations and practical next steps in the relevant procedure. Reuse [licensed methods](references/third-party-finance.md) with notices. Use an existing workbook, tool or temporary calculation where sufficient. Avoid fixed business meaning based on a heading, phrase or file name.
- For software changes identify the failure prevented, existing caller, [script](docs/SCRIPT-REGISTER.md) and focused test. Keep verifiable calculations, privacy, approvals and safe recovery. Before removing behavior check the saved case and the result after interruption. Never remove a capability to meet a size target.
- Reuse the authorized record and [existing history](references/continuity.md). Preserve the case and original evidence. Maintain a single distribution and the plugin from the same source. Keep trial fixtures and graders outside the installed skill. Preserve misses in independent trials. See [owner decisions](docs/OWNER-INTENT.md).

## Product direction

Use [GitHub #32](https://github.com/eyeinthesky6/findet/issues/32) and the [roadmap](docs/ROADMAP.md) as the product and execution baseline. Read the relevant issue history, runtime, tests, playbooks and state before substantial changes. Record a concise integration plan, including what to reuse, extend, migrate or defer, then deliver a meaningful end-to-end increment. Check established implementations and credible user problems before inventing new finance behavior.

One virtual finance department uses shared cases, company memory, evidence and decisions. Keep roles and checks callable independently and composable across the loop from goal and discovery through analysis, action, outcome and refresh. Preserve proven checks, forensic capabilities, state formats, reports and history. When replacing capabilities, migrate callers, retain provenance and provide evidence and rollback.

## Continue existing work

- Start in the shared checkout. Check `git status -sb`, `git worktree list`, `git stash list` and `git branch -avv`. Refresh remote refs when available and check open PRs for the same objective. Never assume a clean checkout means the other worktrees are clean.
- Compare the request with current `origin/main`, recent merges, the responsible code and its tests. Check for squash merges and later replacements before replaying a patch. Reuse the matching branch or PR. If the work already exists, verify it and address only the gap.
- For new changes, start one short-lived branch from current `origin/main`. Use the existing checkout unless isolation is needed. Record unfinished work on the existing PR or in the relevant roadmap entry with its branch, tested commit and next step. Keep private case data out of Git.
- Before merging, verify the actual PR diff and required checks on its current head. After an authorized merge, confirm the result on `origin/main` and check post-merge CI. Fast-forward a clean local `main`. Within authorized cleanup, retire only the merged task's branches and worktrees after checking their tips, open PRs, edits and ignored outputs. Preserve unique work and verify recovery before dropping any stash or removing a dirty checkout.

## Find the implementation

Start with the [capability map](docs/ARCHITECTURE.md#capability-map) and the [installed skill](SKILL.md). Follow the relevant row to the playbook, script and focused tests. Use the [command guide](references/cli-routing.md) for arguments and the [evidence map](docs/EVIDENCE-AND-CAPABILITY-MAP.md) for source limitations.

| Changing | Starting points | Focused tests |
| --- | --- | --- |
| Transaction comparisons and request capture | [Review](playbooks/transaction-review.md) · [Recompute claims](scripts/transaction_claims.py) · [Host intake](scripts/host_request.py) | [Replay, restart and altered sources](tests/test_transaction_review.py) |
| Role questions, investigation and recommendations | [Finance skills](docs/ARCHITECTURE.md#finance-skills) · [Role catalog](scripts/finance_department.py) | [Department](tests/test_finance_department.py) · [Coordination](tests/test_department_coordination.py) · [Owner scenarios](docs/DEPARTMENT-REPLAY.md#owner-decisions-across-eleven-roles) · [Scenario replay](tests/test_department_replay.py) |
| Checks, forecasts and reporting | [Financial tools](docs/ARCHITECTURE.md#financial-tools) · [Checks](scripts/verify_checks.py) | [CFO brief](tests/test_cfo_brief_e2e.py) · [Close](tests/test_finance_close.py) |
| Company history, decisions and recovery | [Company memory](docs/ARCHITECTURE.md#company-memory) · [SQLite store](scripts/state_store.py) | [History](tests/test_long_memory.py) · [Workspace](tests/test_workspace_memory.py) |
| Internal systems, documents and dashboards | [Company resources](playbooks/company-resources.md) · [Directory](scripts/finance_resources.py) | [Directory tests](tests/test_finance_resources.py) |
| Follow-ups, reminders and provider actions | [Authorized execution](docs/ARCHITECTURE.md#authorized-execution) · [Tasks](scripts/finance_tasks.py) | [Task workflows](tests/test_finance_tasks.py) |
| Scheduled work and switching hosts | [Change hosts](docs/ARCHITECTURE.md#change-hosts) · [Operations](scripts/finance_operations.py) | [Recurring work](tests/test_finance_operations.py) · [Host](tests/test_native_host.py) |

## Finance and authority

- Use exact arithmetic, scoped entity, currency and period, and reproducible provenance. Preserve the distinction between verified, derived, forecast, assumption, stale and unknown. Apply case review and parity gates to managed work. Always check the five claim dimensions (period, source, units, accounting and formula) for material financial assertions. State limitations and use non-accusatory language.
- The agent discovers the business meaning and chooses checks. Use confirmed mappings for material conclusions. Repair safe working copies, handle duplicates and drift, keep originals intact, and record repairs. Ask for business meaning, access or authority only when the next consequential step needs it.
- Use one local skill and existing source systems. Use bounded deterministic tools and SQLite for managed work. Maintain private state and evidence locators. Reuse host access and automation where authorized. Keep the agent responsible for choosing the next step.
- Respect the action ladder from observation through recommendation and preparation to explicit execution approval or an approved reversible policy. Keep access and action authority scoped to the actual destination and operation.
- Default to Simple mode. Load identity, goals, freshness, open decisions and relevant versions first. Demand-load detail. Explain the highest-impact result and next action in plain language. Guided and Advanced views can expose the evidence and calculations.

## Start with useful work

- Begin with the user's question and the records or access already available. Complete a safe, useful step before asking for more setup. When work needs several inputs, ask for the smallest one that unlocks the next decision and continue independent work.
- Describe capabilities in terms of what can be completed with the current evidence and installed tools. Keep optional setup, developer diagnostics, and deeper explanations available on request or when they affect the result. Use plain language for required steps and take authorized setup steps yourself.
- Handle routine retries and read-only conversions in the background. If an issue affects the answer, say which result is affected and what would resolve it. Explain real data exposure and consequential changes before seeking the applicable permission. Use firm language when the evidence or impact warrants it.
- Describe an unusual pattern as an observation and name a practical check. Tool metadata, a scan, or a missing approval export calls for corroboration before drawing a conclusion about conduct. Keep caution grounded in the actual evidence and show material limitations clearly.

## Verification

- Start with the smallest check that exercises the change. Resolve and rerun a failed focused check before expanding. Tell the user what related coverage you are adding and why.
- Run the full local suite only when explicitly requested, including wrappers and parallel batches. Leave required CI checks in place. Prefer quiet output and report test scope, counts and the first actionable failure.
- At milestones test a realistic first use and resume, incomplete or stale evidence, safe repair and evidence acquisition. Exercise Simple and Advanced results and restart, update or migration when affected. Verify that a founder can ask how the business is doing and receive a sourced, prioritized answer without learning the internal tooling.
