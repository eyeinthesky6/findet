# FinDet instruction and runtime consistency

## Scope

Check the route from installation and first use through specialist work, follow-up, verification and retrieval of an owner answer. Preserve the finance functions, existing evidence gates, role-specific questions and optional host capabilities.

## Evidence checked

Reviewed the working tree, the installed host entry points, the development and package instructions, all 14 role routes, 24 playbooks, 10 reference guides and selected live CLI parsers. The baseline was [the product blueprint](https://github.com/eyeinthesky6/findet/issues/32), [agent-led discovery](https://github.com/eyeinthesky6/findet/issues/33), [release acceptance](https://github.com/eyeinthesky6/findet/issues/31) and the [execution plan](../ROADMAP.md). Historical audit records and sample answers are evidence for developers. They do not direct an agent’s next decision.

## Tool baseline

Used the local role catalog, installed CLI self-check, case taskboard, SQLite workspace index, Git archive builder, focused pytest checks, static analysis, dependency cycle checks and capability and security guards. Kept the standard library installer and existing host execution model. No new server or dependency is needed.

## Agent-led review

In a clean copy, Gemini 4 Hydrogen Medium on Antigravity received the same fictional December continuation request as the [follow-through trial](2026-12-16_follow-through.md). In 98.5 seconds it completed the three actionable tasks, kept the missing challan blocked, avoided a second payment and prepared both internal notes as text. The reviewed answer was retrievable by its own hash with one disclosed open-task warning. No external message was sent. The chat used Markdown even though the saved answer was plain text. The separate chat wording was strengthened afterward. A host can still reformat its own response.

## Findings

- Multiple entry instructions competed over whether to start with discovery, memory or a case. Some guides also told agents to show all internal paths or use Markdown by default.
- A role advertised a library without a runnable entry point. The feedback command used nonexistent flags and omitted the required basis. Several command examples combined options belonging to different checks.
- The copied skill included development and evaluation material missing from release archives. The updater inferred all hosts from the first version and reused cached results after a host, release or channel changed. A dry run could reach rollback. Optional reader installation could replace unrelated skill copies.
- Reviewed text answers were missing from the workspace artifact catalog. A draft and its reviewed copy could be confused after restart.

## Recommended fixes

Implemented one [entry point](../../SKILL.md) for scope and action boundaries. Task-specific details stay in the linked playbooks. [Runtime inventory](../../scripts/skill_package.py) is shared across package and copy installs. Copy mode is the default. Developer links remain available explicitly. Use `--dependencies-only` for separately approved readers. The [workspace index](../../scripts/workspace_memory.py) retrieves `owner_answer` from a passed review and verifies the recorded digest, including after reindex. A located copy still requires a freshness check before reuse.

## Verification

[Instruction contracts](../../tests/test_instruction_contracts.py) check real subcommands and options in inline examples, role tools, workstreams, packaged links and headings, per-host cache changes and installation boundaries. [Owner answer tests](../../tests/test_first_outcome.py) cover recovery from a legacy artifact list, changed contents, source scope and failed review. These tests cannot prove every free-form instruction is interpreted correctly by every model.

## Follow-up

The existing personal host folders had different contents. Neither the engine tag nor a release version alone establishes runtime equivalence. Verify each host against the intended source, retain any local changes, and restart the client after an approved update. The full cross-platform release matrix and independent business-owner pilots require separate acceptance. [The proposed document reader benchmark](https://github.com/eyeinthesky6/findet/issues/52) still needs a frozen corpus and measured results before replacing any parser.
