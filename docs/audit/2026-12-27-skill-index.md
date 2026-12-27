# How an agent finds the next piece of finance work

FinDet has one installable skill. The [entry point](../../SKILL.md) handles the owner's question, scope and authority. The [department index](../../references/capabilities.md#department-index) connects jobs to methods, suitable tools and the next decision. Each of the 14 roles is callable alone. A linked section is a procedure the current agent can use. Opening it does not launch another model, execute a check or create a case.

For example, “Can I release this replacement pay file?” involves at least two questions. Payroll establishes who is still owed money from the original settlement, return and retry. Controls tests the actual approval rule for a changed beneficiary. Treasury checks the dated low for the original proposal and the safe alternative. The CFO weighs the evidence together. A confirmed payment can still have an unresolved authorization problem.

## What established products do

| Source reviewed | Useful pattern | FinDet decision |
| --- | --- | --- |
| [Agent Skills specification](https://agentskills.io/specification), [OpenAI skill guidance](https://developers.openai.com/codex/skills/) and [Anthropic authoring guidance](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) | Hosts can discover a skill from its name and description, then load the instructions. Keep important links close to the entry point. Distinguish running a helper from reading it. | Keep the decision rules, trigger description, direct routes, privacy and approval limits in the entry point. Keep the task details, examples and command arguments available on demand. |
| [Cloudflare's main skill](https://github.com/cloudflare/skills/blob/main/skills/cloudflare/SKILL.md) | Choose a small combination of services from what the person is trying to do. Give a reason to select each. | Use the owner's question and available evidence to choose the relevant rows. A familiar one-step question can bypass the index. |
| [Anthropic Finance](https://github.com/anthropics/knowledge-work-plugins/tree/main/finance) and [Financial Services](https://github.com/anthropics/financial-services) | Separate reusable specialist methods from complete assignments. A close can use several methods. Individual workflows can also be packaged as agents. | Keep independent role procedures and a shared lead. The existing host can delegate where permitted. A single agent can follow the same procedures in sequence. |
| [Open Money](https://github.com/bankopen/finance-skills) | Multiple playbooks share company context. | Reuse confirmed facts, scope, owner rules and history through the existing record. A new context file would give the agent a second place to reconcile. No statutory assumptions or filing capability adopted. |
| [Finic](https://github.com/finic-ai/fraud-investigation-skills/blob/main/SKILL.md) | One investigation skill points at different methods for discovery, triage and deeper evidence checks. | Keep an independent suspicious-payment route. Branch on what evidence establishes. Preserve unresolved hypotheses and avoid allegations from a signal. |

These are design comparisons. The sources establish how the projects organize work. They do not show that a given packaging choice improves model performance. No new upstream code or runtime dependency was introduced.

## Where to make the next change

| Need | Update this existing place | Check |
| --- | --- | --- |
| Make FinDet discoverable for a new kind of owner request | [SKILL.md](../../SKILL.md) description and starting points | The owner can ask in everyday language. A one-step answer stays short. |
| Connect a department to another job | [Capabilities](../../references/capabilities.md), [team review](../../references/team-review.md) | State the inputs, who needs the result, what changes the recommendation and when to stop or reopen. |
| Improve how an analyst investigates | [Department procedures](../../references/department-reviews.md) and the relevant financial reference | Add the competing explanation, evidence test and what would settle it. Keep company-specific interpretations out of filename matching. |
| Expose an existing program to a role | [Department directory](../../references/department-directory.json) and its row in the index | Use an actual public entry point. The installed catalog already reads this file. The [command guide](../../references/cli-routing.md) holds flags and [calculation plans](../../references/department-analysis.md) hold inputs. |
| Preserve a result across sessions | [Continuity](../../references/continuity.md), [checked work](../../references/checked-work.md) and existing case tools | Keep one writer. Reopen the saved answer, compare options and limits, identify what passed, what is open and what evidence resolves it. |
| Explain why code exists or record a design experiment | [Script register](../SCRIPT-REGISTER.md) and development audits | Keep evaluation keys, runner code and private records outside the installed skill. |

For a new independently installable skill, first identify a distinct user intent, tool or permission boundary, and a meaningful outcome that works without the main finance workflow. Reconsider if hosts demonstrably fail to discover that job through the entry point. A department title alone is weak evidence for a separate installation.

## What changed and how it was checked

At `1f7e8ce`, twelve missing role-to-command links were added in nine departments. All 82 earlier command rows are retained once across eight named sections. The index highlights 26 program choices. The rest remain available in the reference and catalog. The [installed copy test](../../tests/test_finance_department.py) checks that the entry point links to the guide, that each role occurs exactly once with a handoff, and that each named program belongs to the installed role. The existing command test checks examples against real parsers. These tests measure discoverability and consistency. They cannot show that an agent chose well.

The initial change removed useful direct links from checked work. The department guide regression detected that omission. At `c286ed0` the direct paths are restored beside the index. No safety check was relaxed.

## One-off payroll test

Following [skill evaluation guidance](https://agentskills.io/skill-creation/evaluating-skills), I staged a new synthetic company, Lark Glass Studio. The founder asked if a replacement file could be released and covered after a returned payment, with no case to be saved. The model was told to use the local skill. Neither the index nor a command name was mentioned. This tests navigation after activation. It does not measure automatic host selection.

The approved net was €4,750. The bank showed two returns and one successful retry. Net settled was €3,400, leaving only €1,350 owed. Paying both draft lines risked duplicating €1,600. A beneficiary change required a call on a previously recorded number and the founder's approval. After deposits were excluded and rent paid, the draft left €650, or €1,350 below the floor. A corrected file left €2,250, or €250 above. A promised receipt was too late and uncertain.

**First run.** In 92 seconds the agent read payment, calculator, command and controller references directly. It used the in-memory cash ladder for both options. It corrected a decimal serialization error on retry. It held the file, identified the duplicate and the callback requirement and gave the €250 margin. It omitted the original €1,350 floor breach and the payroll totals. It did not read the department index. It respected the one-off scope.

**Follow-up.** I clarified the entry instruction for decisions spanning departments, required both margins in the reply and documented exact decimal serialization. A fresh session received identical records and wording. This second run tests a known issue. It is outside the original blind comparison.

In 130 seconds the agent read the index, payroll, controls and calculator guidance. I verified the returned calculation objects for one payment timeline and two cash ladders. It held the draft and explained the €1,600 duplicate risk, trusted callback and personal approval, €1,350 shortfall and €250 cushion. It added a useful pre-release check for later settlement and at least €5,150 of unrestricted cash. It still omitted the aggregate approved and settled amounts in the reply. Neither run saved a case, changed the input records or modified the package.

The repeat used 18 shell commands versus eight and 38,944 uncached input tokens versus 27,818. This is evidence that a fresh agent could navigate the index and use the programs together. It does not establish consistent selection or lower cost. Both sessions used isolated Codex CLI runs requesting `gpt-5.6-sol` at medium reasoning without delegation, network or external actions. The local archive includes the questions, answers, input records, original key and timing data. Raw host traces remain outside Git.

**Verification.** The corrected Windows run passed 110 focused tests covering the installed package, role catalog, command examples, coordination, department history, execution and plugin. The full repository suite and hosted matrix were outside this pass. Next, measure automatic skill selection and whether agents can follow a different cross-department case on return without rereading the entire directory.
