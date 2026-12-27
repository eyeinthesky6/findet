# One FinDet skill on the existing implementation

A founder can ask what happened last month, pick up an unfinished investigation, or ask just one department for help. Use the same installation. The agent chooses the questions, checks, challenge and recommendation. Existing case tools preserve work, control access and verify results. Filing remains disabled.

The [previous comparison](2026-12-26-department-handoffs.md) explains the choice. The earlier full installation kept the business case in its short recommendation when the smaller candidate stressed cash and omitted the value question. The smaller candidate also answered a simple calculation without running a model. Both behaviors are useful. Keep the tools available and let the skill choose when to use them.

## What changed

- The [entry point](../../SKILL.md) leads into [department work](../../references/team-review.md) and [continuity](../../references/continuity.md). Analysts can work independently or in parallel when permitted. A coverage reviewer checks for omissions. One lead records the findings and dissent, and the CFO makes the final recommendation. The host controls actual delegation.
- The [role directory](../../references/department-directory.json) now carries tool choices previously selected by Python branches. Selecting a role reveals its procedure, available workpapers and challenges. Any agent can use the procedure directly.
- [Objective review](../../scripts/finance_department.py) returns evidence gaps and alternatives. It no longer drafts a fixed message asking for the first missing field. No repository caller consumed `internal_draft`. Outside callers relying on that field must use `evidence_gaps`. The compatibility hint `next_input` remains. Existing CFO brief hints still feed dated requests in close and department work. Preserve those dependencies before changing them.
- The [case lookup](../../references/checked-work.md#keep-continuity) exposes the most recent indexed attempt, including available time, tool, task, status and up to three saved outputs. It also indexes department and review cycle journal entries. Earlier unindexed entries remain in their original journal. A status may be absent. Consult the case, source and outcome proof before treating an attempt as successful.
- For the same confirmed, eligible lowercase company ID, `--with-notes` adds an opt-in read of earlier summary and task excerpts. It does not import a note or transfer authority. The complete task history remains available in the approved record. SQLite can create coordination files during reads. Original company files were checked for changes.
- The release builder produces one standard skill archive. The plugin shares the source. The earlier `--skill-only` switch is retired. Keep previously saved notes in the original workspace. The instructions-only list remains a developer check. Outside a case, forecast file output needs a new JSON path in the approved workspace. A missing case fails before the forecast is written.

## Windows evidence

Checked commit `c5cd457` on `recovery/skill-first`. The earlier implementation `53b2aeb` is an ancestor. No original script path was removed. The additional private note reader and writer preserves previously recorded work. The [script register](../SCRIPT-REGISTER.md) describes why the helpers remain.

| Check | Observed result |
| --- | --- |
| Extracted candidate versus earlier implementation | All 14 explicitly selected roles retained their earlier workstreams, playbooks and 85 role-to-tool links. Eight additional links expose existing comparisons, timelines and a margin bridge. These links do not prove a department ran. |
| Two saved synthetic team histories | Starting a fresh Python process recovered both histories. One contained eight completions across two periods and five current tasks. The other contained three starts and three completions. Searching the prior issue worked. All copied files were byte-identical afterward. |
| Interrupted synthetic review, rc.8 to rc.15 and back | The same case, report and unfinished work were recovered. Completion preserved the earlier journal prefix. Rolling back retained the owner answer and one journal. |
| Earlier notes plus an indexed case | The private lookup separated a similarly named company, reported a changed output and surfaced a blocked review. Damaged notes failed explicitly while the original case remained accessible. |
| Distribution and update | The Windows package tests used `a29e6e8` as the previous revision. Archive integrity, skill metadata, installed instructions, plugin inventory, update and rollback passed. |

Focused pytest results on the committed code follow. Run the named files under `tests/` with `python -B -m pytest -q`. Use `FINDET_LIFECYCLE_BASE=a29e6e8` for the second group.

| Files | Passed |
| --- | ---: |
| test_private_records.py, test_portable_skill.py, test_workspace_memory.py, test_finance_department.py | 29 |
| test_scenario_plan.py, test_finance_operations.py, test_department_coordination.py, test_review_cycle.py, test_department_progress.py, test_department_analysis.py, test_department_runs.py, test_department_resilience.py, test_instruction_contracts.py, test_release_readiness.py, test_plugin.py | 159 and 3 subtests |
| test_department_replay.py, test_department_coverage.py, test_department_checks.py | 61 |

The local archive `findet-0.0.0-rc.15.zip` has 210 entries and 1,560,556 bytes. SHA-256 is `031bc0f8676587515d06d87dae9c8a0ecd1671f7d2c787ec543ec33712e376a6`. The standard Python invocation uses sibling imports. Python's isolated `-I` flag hid those modules in an initial check. The fresh-process case lookup passed with `-E -s -B` and the bundled scripts available.

## Limits and next decision

These checks cover execution, compatibility and retrieval. No new blind model trials, hosted OS matrix or live installation were run. Actual selection of checks, resistance to conflicting analyst advice and the quality of the final decision on an unseen company remain separate questions. A saved note is an agent's account of work. An outcome still needs evidence.

Before retiring another code path, identify its callers and any decision, permission, evidence or recovery rule they rely on. Move the financial reasoning into the relevant procedure, keep the verifiable safeguard, and compare the affected output and restart behavior. For a previously installed managed copy use its verified rollback snapshot. Preserve the company folder and avoid overwriting prior reports.
