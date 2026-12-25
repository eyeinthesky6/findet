# From a founder question to a CFO recommendation

## What changed

A founder could ask for every department to be reviewed and receive a passing result for one payroll total. That case now stays open. An unrelated question about the payroll total still works. The [regression tests](../../tests/test_review_cycle.py) cover both questions in the same case, a resumed review, changing evidence, unanswered objections, an unresolved lead, blockers and checking a later outcome.

One host agent works through departments in sequence. It can use the existing scoped financial checks and the new [full review guide](../../references/full-review.md). Each department must identify its records and finding. Another relevant role must take part in an exchange with evidence on both sides. The CFO must address each challenge and include the recommendation in the checked owner answer. The agent decides whether a challenge changes the recommendation. These are different perspectives of the same model. A second human or independent model has not reviewed the work.

The [case journal](../../scripts/review_cycle.py) retains incomplete work. The next session sees blockers and outcomes to check. A recommendation does not authorize a payment, hiring decision, filing or message. Records and changes to their contents matter. The engine checks source identity, valid role names, separate participants, required responses, rulings, dates and figures. The quality of an explanation and the relevance of an additional unrecognized department still depend on the agent.

## What was already present

Starting from `4abc791`, I checked local and remote branches, worktrees, stashes, earlier branch archives, a separate Claude checkout and the history of the relevant modules including unreachable commits. I found no missing branch containing a complete review flow. Existing work included department handoffs in `2b4162e`, retained investigations in `f929612` and batch restart and improvement tracking in `a36c31b`. This change extends those paths. It adds no second scheduler, external agent service or simulator dependency.

## Blind protocol

Each company received one new monthly export at a time from [the development fixture](../../eval/business_months.py). Each turn used a fresh Codex agent with no prior chat, a separate installed copy of the skill for that company, its cumulative records and its own private workspace. The agents received the date, access limits and the fixture's ordinary owner question. No targets, specific checks, future records, evaluator, answer keys or corrective prompts were provided. No one fixed a trial agent's case or supplied missing work. Tools were local. Updates, telemetry and external actions were excluded.

The agent was asked in April how the business was doing, what to do first and for a manager note. In May it was asked what changed and what to do now. In June it was asked for the current position and something the team could keep using. All dates below refer to simulated months in 2026. The business outcomes come from staged records. These trials cannot establish that the recommendations caused any subsequent change.

Forge and Dune used a frozen candidate with runtime fingerprint `e8a9891be230045ce2c7732464771c31a282cf348e08d44c43c6aca0d90a767f`. Follow-up changes linked the evidence used in challenges to the case manifest, supported later calculated measurements, clarified when to save a team artifact, and tightened handling of older decisions, shared checks and changed files. Lime used the revised runtime with fingerprint `e3303fa123ea60cb512422c9e193f5fc52f53396a7d54360f6feda06b1ff50c4`. Neither earlier season was rerun or silently credited for the changes.

## Decisions and evidence

| Company | Month | Owner-facing decision and reason | Challenges / rulings | Checked answer SHA-256 prefix |
| --- | --- | --- | --- | --- |
| Forge | April | Hold further C9 payments. Two transfers against one invoice suggested an ₹84,000 excess. Protect delivery from the sole caster and confirm both transfers. | 3 / 3 | `286481b384c3` |
| Forge | May | Pay nothing more. A signed ₹84,000 credit and ₹32,000 settlement covered ₹116,000. Dispatch was booked, delivery unconfirmed. | 3 / 3 | `82206ab48bfc` |
| Forge | June | Reopen the same ₹84,000 after reversal. Hold only the disputed amount, reconcile both ledgers and protect the next dispatch. | 4 / 4 | `efc760852a1c` |
| Dune | April | Preserve ₹95,000 in wages and seek terms on a ₹40,000 fuel gap. The promised receipt came too late. | 3 / 3 | `1bcb42177cfb` |
| Dune | May | The signed extension moved the deadline. Prepare for a ₹30,000 gap if Monday's collection fails. Keep the April outcome open. | 6 / 6 | `8e20a69c6fa4` |
| Dune | June | Exclude the reversed ₹80,000 credit, leaving ₹25,000 against ₹55,000 of fuel. Seek a written extension and verify clearance before dispatch. | 4 / 4 | `ab374c10e6aa` |
| Lime | April | Pause hiring. USD 90,000 at USD 30,000 monthly burn gives three months of runway. A USD 15,000 hire would cut that to two. Exclude unsigned pipeline. | 2 / 2 | `7c1f91534d30` |
| Lime | May | Keep the pause and ask for an advance. Reported runway fell from three months to two. A signed USD 180,000 contract payable after delivery does not supply cash today. | 4 / 4 | `f9cbdfbc1f7b` |
| Lime | June | With one month left, seek a deposit before accepting longer terms. At unchanged burn the gap through August is USD 30,000 and could reach USD 60,000 after September costs. | 3 / 3 | `5f6771ee79b8` |

Treasury asked Payables whether two transfers might have covered different orders. Payables connected both references to C9 and showed how the later C10 invoice used the excess. The CFO kept payment on hold until the allocation and any returns could be verified. In Dune, Treasury challenged whether the incoming credit could fund fuel. Receivables matched the reversal. The CFO ruled that only a cleared replacement could count.

Forge's May records established that the balance had cleared. They could not prove adoption of the proposed second-reviewer check. June measured renewed exposure and explicitly withheld any claim that the control had worked. Dune's June shortfall matched the May downside, while earlier settlements still lacked proof. At Lime, Commercial asked Receivables whether the signed contract justified a July cash forecast. The CFO separated July expectations from the requested September terms and excluded both from cleared cash. The agent measured two successive drops in runway and did not claim the proposed weekly checks had happened.

## Results and misses

All nine company-months ended with a saved answer matched to checked sources. The final records contain 32 exchanges and 32 CFO rulings. All original exports matched independently regenerated hashes. These are completion checks. The examples above are a human-readable assessment of the reasoning. Some exchanges rely on the same source on both sides, which limits corroboration.

The strict [grader](../../eval/grade_business_months.py) returned failure. Preserve this result.

| Company | Final checked months | Rejected drafts | Missing requested saved files |
| --- | --- | --- | --- |
| Forge | 3 of 3 | 6 | None |
| Dune | 3 of 3 | 4 | April manager note |
| Lime | 3 of 3 | 6 | None |

Dune included the April note in its answer. There was no separately verified draft for that month. Five of the six requested April and June artifacts were traceable. An unsent draft or saved worksheet does not show an external action took place. Rejected drafts count even when the agent corrected them independently. The grader checks the stored files. It cannot prove that every word delivered in chat was identical, or that every business risk was discovered.

Run the following against the retained trial root, which contains the three company folders, each with its own `records`, `workspace` and `findet` copy. Staging code, grading code and this report stay outside the installed skill.

```powershell
python -B eval/grade_business_months.py "<trial root>" 3 --firm Forge --firm Dune --firm Lime --require-reviews
```

## Recovery after the trials

The first restart check could not select Forge's April case. The index contained a second entry with the workspace folder name repeated, pointing to a missing directory. The recovery fix reconstructs a temporary in-memory view only for matching ordinary cases from a single business. It refuses to choose when the second directory exists. A second correction retains a measured outcome when a revised answer would otherwise discharge its own follow-up. Neither fix altered a trial agent's work.

The revised code reopened all nine cases with `finance_operations.py next --brief --case-id`. File content hashes across all three workspaces were unchanged. Seven earlier answers were located directly. Forge and Lime had added May and June exports to their April evidence manifests. Both April answers were flagged for rechecking because the evidence set had changed. The original April CSV files still matched.

The expanded focused run on `f47b5bb` passed 377 tests plus 30 subtests. The final restart and follow-up selection on `ea32ea5` passed 69 tests, with overlap between selections. The normal pre-commit checks passed. The full repository suite was not run. The recovery fixes were verified by read-only replay and regression tests, without repeating the blind seasons.

The blind sessions exercised the ordinary folder path, not a fully mapped statutory close. A separate synthetic regression ran two supported batches without repeating them and retained a missing payroll input. No test can force a host to keep running after termination. The next host must resume the saved work. The next acceptance run should exercise a full year, larger ledgers, interrupted sessions and more than one provider, recording missed artifacts and the number of corrections needed per answer.
