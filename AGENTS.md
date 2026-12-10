# FinDet project instructions

## Local verification

- Start with the smallest check that exercises the change. Select one test or one test file and run it on its own. For example, for a Controller change, run `python -m unittest discover -s tests -p test_controller_audit.py -q`.
- If a focused check fails, investigate it and rerun it before adding another batch. Expand coverage only to workflows the change can affect. Before expanding, tell the user which checks you are adding and why.
- Run the full suite locally only when the user explicitly asks for it. This also applies to wrapper commands and parallel batches that together run the whole suite. Leave required CI checks in place.
- Use quiet output where available. Report the scope, pass or fail counts, and the first actionable failure. Show the relevant excerpt when needed and keep long logs out of chat.

## Product upgrade program — execute holistically, not as disconnected features

The durable product direction is tracked in GitHub issue #32. Treat it as the product blueprint and preserve its history. Do not replace it with a simplified interpretation or delete existing useful capabilities merely because a newer architecture is being introduced.

### Start with discovery before code

For substantial work under #32:

1. Read the current product blueprint and relevant existing issues/decisions.
2. Inspect the current repository implementation, tests, playbooks, reports, state formats and user journey.
3. Identify which requested capabilities already exist fully, partially or under another name.
4. Map the desired end-to-end product experience against the current architecture.
5. Record a concise implementation plan: what will be reused, extended, migrated, newly added, deferred and why.
6. Consider all major phases and integration points before beginning implementation. Do not optimize Phase 1 in a way that makes later phases awkward or creates a throwaway architecture.
7. Then implement in coherent increments sized for useful product outcomes. The coding agent may choose file/module boundaries and implementation mechanics.

Discovery is not permission to stall indefinitely. Once the current state and integration path are sufficiently understood, begin execution.

### Preserve and extend before replacing

- Prefer extending proven FinDet primitives—case/profile state, mapping, deterministic checks, triage, money-map, reports, playbooks, evidence/review gates—over building parallel replacements.
- Do not delete working checks, playbooks, reports, tests, documentation, country logic, forensic capability or historical state merely because they are not part of the immediate phase.
- When migration is necessary, keep compatibility or provide an explicit migration path and rollback. Preserve source provenance and historical reproducibility.
- Remove or deprecate something only when its replacement is demonstrably complete, references are migrated, tests/evidence support the change, and removal materially reduces harmful duplication.
- Avoid broad cleanup/refactoring unrelated to the product outcome.

### Build one cohesive product with composable capabilities

FinDet should behave as one AI Finance & Business Performance function, not a collection of unrelated commands or visible mini-agents.

Individual capabilities must remain independently callable when:
- a user explicitly requests that task;
- another FinDet workflow needs the capability;
- a test/evaluation needs isolated execution.

But every capability should also integrate into the shared product loop where applicable:

`goal -> discover -> acquire -> repair/map -> understand/model -> prioritize -> analyze/investigate -> simulate -> recommend/prepare/act -> record outcome -> learn/refresh`

New features should consume and update shared company/business/financial state rather than creating isolated state silos.

### Progressive loading and progressive execution

Do not load every FinDet playbook, historical finding, metric, schema or capability into agent context.

At the beginning of a normal run, load only the minimum control context:
- company identity/business summary;
- active user goals;
- current role/interaction mode;
- source freshness/availability;
- highest-priority open decisions/information needs;
- relevant version/schema state.

Demand-load detailed capabilities, evidence, history and professional references only when the active decision requires them.

Likewise, do not expose the full internal finance-maturity/gap map to the user by default. Resolve the most urgent/high-impact problem first and progressively introduce missing infrastructure when it becomes useful.

### Default UX: simplest useful explanation

Assume Simple mode unless the user requests or demonstrates a need for deeper finance detail.

- Lead with what happened, why it matters, expected impact, recommended action and what FinDet can do next.
- Avoid unexplained jargon, internal command names and implementation details.
- Ask for only the next material input/access/decision.
- Guided and Advanced modes may expose more concepts, formulas, reconciliations and professional detail without changing underlying truth.
- A sophisticated internal workflow should still produce a simple external answer.

### Data quality is an active responsibility

Do not merely report that data is messy.

Where safe and reversible:
- normalize and repair working representations;
- reconcile duplicates and schema drift;
- reuse known mappings;
- preserve originals and provenance;
- record data-health issues and repairs.

Ask the user/source owner only when business meaning, authorization or consequential source-system correction is genuinely ambiguous.

Bad data should reduce confidence/precision downstream rather than silently producing precise-looking results.

### Evidence and trust remain non-negotiable

New CFO/MIS/business-performance capabilities must preserve FinDet's existing financial correctness contracts:
- exact/reproducible arithmetic where deterministic calculation is appropriate;
- entity/currency/period isolation;
- source provenance;
- explicit distinction between verified, derived, forecast, assumption, stale and unknown;
- 5-dimension claim verification (`period`, `source`, `units`, `accounting`, `formula`) via optional `evidence_verification` in `findings.json` / `review_report.py` when asserting material monetary/rate/variance claims;
- evidence limitations;
- non-accusatory forensic language;
- review/parity gates where applicable.

Agent flexibility applies to discovery, schema interpretation, and disposable read-only `Decimal` scan scripts in `working/` (never hardcode brittle filename/column regexes to guess business meaning), not to inventing financial facts or silently changing definitions.

### Local-first architecture

The target architecture is Skill + deterministic local tools + local SQLite persistent state + existing local/source files/apps + native machine automation when useful.

- Use Python standard-library SQLite where practical; no database server/Docker merely for persistence.
- Keep raw source documents in their authorized existing locations by default; store references, hashes, structured facts and derived state locally.
- Prefer host connectors, exports and native machine capabilities before building proprietary connector/runtime infrastructure.
- Scheduling/reminders/refresh can use the user's OS or host automation where appropriate and authorized.
- A hosted FinDet runtime is not the default solution to persistence or scheduling.

### User involvement and autonomy

Attempt safe authorized work before asking the user to perform manual steps.

When human involvement is required, explain:
- exactly what is needed;
- why it matters to the current decision;
- the smallest acceptable input/action;
- how the user can provide it.

Respect graduated authority: observe -> recommend -> prepare -> execute with approval -> auto-execute only within an explicit approved policy. Do not infer consequential authority from unrelated prior approvals.

### Research before reinventing substantial product behavior

For significant new product behavior, inspect relevant existing implementations/products/patterns and credible user complaints before designing from scratch. Record only actionable lessons.

This is especially important for:
- finance semantic models;
- data quality/entity resolution;
- FP&A/forecasting/scenarios;
- CFO/management reporting;
- decision/action queues;
- accounting/close automation;
- local-first state/backup/migrations;
- source acquisition/integration.

Do not copy proprietary implementations. Reuse proven interaction and architecture patterns where they reduce unnecessary iteration.

### Implementation increments should be meaningful, not microscopic

Do not mechanically create one issue/PR per file, table or tiny helper.

A good increment should deliver or materially enable a coherent product outcome—for example:
- persistent company/business state with migration and recovery;
- autonomous discovery + source freshness + information acquisition;
- data repair + semantic mapping + lineage;
- unified decision/action experience;
- CFO/MIS model and progressive reporting.

The executing agent may split work further when risk, reviewability or dependencies justify it, but should keep the end-to-end objective visible.

### Validate the integrated experience

Module tests are necessary but insufficient.

At meaningful milestones, test an end-to-end user journey using realistic messy/incomplete records and minimal instructions, including:
- fresh user;
- resumed user;
- non-finance/simple mode;
- finance/advanced mode;
- stale/missing data;
- safe data repair;
- evidence acquisition;
- restart/update/migration where relevant.

A key release question is:

> Can a user say “Tell me how my business is doing and what I should do,” and receive a correct, understandable, prioritized answer without understanding FinDet's internal architecture?

