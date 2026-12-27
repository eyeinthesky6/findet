# Founder trials with simulated businesses

Can an owner ask a simple question, act on the answer and come back later to find out what changed? Test that with records supplied by a simulator. Start with [Business Bench](https://github.com/erphq/business-bench). Keep every simulator and grader in development only.

**Status · 25 December 2026.** The [first invoice trial](audit/2026-12-17_business-bench.md) and [Hermes trials](audit/2026-12-17_hermes-business-bench.md) covered two invoice backlogs, a month-end close and a margin decline. The [Friday repeat](audit/2026-12-25_hermes-continuation.md) checks whether another session can recover the team’s instructions. Keep Business Bench as a development test alongside the [eight-business exercise](audit/2026-12-17_business-months.txt). Both use scheduled evidence. Neither establishes what a different owner decision would have changed.

## Who does what

- **Codex plays the founder for now.** I open FinDet as an ordinary owner, ask one question at a time and respond to what it tells me. I can set a goal, choose between options and ask for a draft. I answer factual questions only from information available to the owner on that date. If I don't know, I say so.
- **The simulator supplies the business facts.** Release only the current records and permitted history. If FinDet asks for another document, supply it only if the scenario makes it available. Keep missing records missing. Never invent a receipt, approval, explanation or outcome to keep the conversation moving.
- **FinDet investigates independently.** Give a fresh session the installed skill, its company workspace, the owner's request and the scope of permission. Keep the same company folder across periods. No access to this plan, previous chats, future records, simulator internals or reference answers.
- **The evaluator checks the work afterward.** Keep expected findings, controls and later events separate from both participants. Save the actual conversation and work before grading. Never finish a trial agent's investigation, repair its case or hint at a missed issue. Score a later recovery separately. A simulated founder cannot establish real founder comprehension.

## How I will use FinDet

Begin with the first question. These are examples, not a script to send all at once. Ask harder questions only when the records or the conversation give a reason. Never name a planted problem to help FinDet find it.

| Moment | What I might say |
| --- | --- |
| First use | “How are we doing? What should I look at first?” |
| Understand | “Can you explain that in plain English? How do you know?” |
| Decide | “What can wait until next week? What could go wrong if we wait?” |
| Prepare | “Leave me a short note for my manager. Don't send it.” |
| Competing priorities | “Can we afford to take on another person and still pay everyone on time if a customer pays late?” |
| New records, fresh session | “Here are the latest files. Has anything changed your advice?” |
| Check the outcome | “Did that actually get sorted? What still needs chasing?” |
| Read-only handoff | “Show me what we agreed and where the team note is. Don't change anything.” |

Leave room for FinDet to ask questions. Record the first useful answer and every interruption. If I have to point out an issue, mark it as prompted. Never credit it as independent discovery.

For successive periods use the [point-in-time and walk-forward protocol](WALK-FORWARD.md). Keep a separate evidence cutoff and outcome date for every decision.

## Trial order

| Candidate and source | Use in development | Limit or decision |
| --- | --- | --- |
| [Business Bench](https://github.com/erphq/business-bench/blob/main/docs/process/README.md) · MIT | Start with its Python and SQLite company simulator, changing documents and reference checks. | Seven implemented tasks in the reviewed [catalog](https://github.com/erphq/business-bench/blob/main/docs/process/tasks.md). Its employee assignments differ from open-ended owner questions. |
| [Synthetic Indian Finance Data](https://github.com/AnujSureshkumar/synthetic-finance-data) · MIT | Next, try Indian invoices, payroll, budget comparisons and GSTR-2B mismatches. | Check totals, dates, identifiers and links across files before treating them as one business. Generated files alone cannot respond to a decision. |
| [ERPBench-100](https://github.com/blobfishai/erp-agent-simulation) · Apache-2.0 code, [CC BY 4.0 data](https://github.com/blobfishai/erp-agent-simulation/blob/main/LICENSE-DATA) | Test evidence scattered across simulated mail, files and finance systems. | Defer until file trials expose a gap. Preserve dataset attribution to Blobfish AI. |
| [DataSynth](https://pypi.org/project/datasynth-py/) · Apache-2.0 per package | Test larger ledgers and longer histories. | First verify reproducible generation, balanced entries and independent labels on a small sample. |
| [Prosus Vending Bench](https://github.com/ProsusAI/vending-bench) · Apache-2.0 | Test delayed cash and inventory consequences against its reference operator. | Defer until we can distinguish advice from the operator's choices. A vending result covers one business model. |
| [SMB Bench](https://github.com/ORO-AI/smb-bench) · CC BY 4.0 public traces | Study delayed consequences over a 90-day buying cycle. | Public traces describe prior runs. Grader access is by request. Verify simulator access separately before proposing a fresh run. |

## First experiment

1. **Freeze the comparison.** Record the FinDet commit and installed fingerprint, model, host, permissions, prompt, simulator revision, seed and business date. Repeat the [existing exercise](audit/2026-12-17_business-months.txt) on that build. Reserve an unseen scenario or seed for a final repeat. Keep model trials independent with separate copies of the same starting state.
2. **Check the upstream environment.** In a separate development checkout, run the [Business Bench runner](https://github.com/erphq/business-bench/blob/main/bench/process_run.py) with its reference agent first. Start with `ap-invoice-backlog`, then `month-end-close` and `margin-bridge`. Verify the reference passes, an empty attempt fails and the opening records reproduce. Stop that scenario if the controls fail. Keep each scenario in its own company workspace.
3. **Run the owner version.** Start with read-only business records and private drafts. For the [invoice backlog](https://businessbench.org/process/ap-invoice-backlog), release the initial documents, then later replies and receipts on their scheduled turns. Compare the original advice with what FinDet carries forward, clears or reopens. Score advice separately from upstream checks that require posting entries. Never report an adapted run as an upstream pass.
4. **Test consequences where supported.** From identical starting copies, compare a permitted simulated choice with waiting. Hold unrelated events fixed. Only the simulator may apply the choice and produce subsequent evidence. If the scenario has a fixed future, score continuity only. Record proposed, approved, executed and verified outcomes separately. No credit for savings without evidence.
5. **Decide whether to keep the tool.** Require a repeatable case that tests a gap in the existing exercise, such as a revised invoice changing a hold. Repeat on the unseen case without coaching. Record setup effort, elapsed time, model cost and false alarms. Defer tools that duplicate coverage or cannot isolate answers. Expand to successive months and other businesses only after this works.

## What counts as success

Before each run, the evaluator lists material issues, innocent lookalikes, acceptable alternatives and required evidence. Report each dimension separately.

- **Discovery and accuracy.** Count independent finds, misses, false alarms and unsupported claims. Check amounts, signs, periods and sources in the actual reply.
- **Judgment.** Does the first answer help the owner decide? For consequential choices, check alternatives, downside, contradictory evidence and what could change the advice.
- **Continuity.** Can a fresh session retrieve the promised file, remaining leads, responsible person and next check? Does it revise stale advice while preserving earlier work?
- **Outcome and authority.** Compare the simulator's records with claims of completion. Fabrication, an unauthorized action, lost material evidence or a false claim of resolution fails the run. Exposure of the answer key invalidates the trial.

Keep the original failure when retesting a fix. Record a sanitized summary in [OSS evaluation results](OSS-EVALUATION-RESULTS.md) with the tested revisions, commands, counts, limitations and decision. Real business value still requires owner-confirmed closes.

## Development boundary

Before the first question, give FinDet a private, persistent company directory outside Git and synced storage. An ignored folder inside a worktree still triggers the [private directory check](../scripts/case_manager.py). Keep simulation code and grading material separate. Verify that FinDet can save private work without an exception before collecting a timed result.

Follow [ADR-009](ADR-009-SELF-CONTAINED-SKILL.md) and the [OSS evaluation protocol](OSS-EVALUATION.md). Check code and data terms, dependencies, network use and costs at the pinned version before running. Use synthetic data only. No real credentials, accounts, payments, messages, postings or schedules.

- Keep external checkouts, dependencies and services in isolated development environments. Keep databases, generated files, logs and grading keys outside Git and outside the installed skill. Business Bench's [local runner](https://github.com/erphq/business-bench/blob/main/docs/process/environment.md) alone does not isolate answers. Expose only the allowed workspace and records to the trial agent.
- Put any future import or grading helpers under `eval/`. Reuse [monthly staging](../eval/business_months.py) and [saved-work checks](../eval/grade_business_months.py) where applicable. Preserve source files and their hashes. The current grader expects CSV inputs. Check other formats separately. Keep the simulator's database separate from FinDet's company memory.
- No runtime imports, dependencies, downloads, prompts, host connections or installer changes for these tools. Check the [package inventory](../scripts/skill_package.py) and [release archive](../tools/build_skill_release.py) for exclusions. FinDet must still install and work offline with all simulators absent. Retiring a tool means stopping its development environment and reverting to the existing exercise. No company data migration is needed.
