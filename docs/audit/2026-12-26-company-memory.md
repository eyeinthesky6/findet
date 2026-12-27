# What survives a new chat or an interruption?

**The standalone skill carried the owner’s rule and dated handoff through all three synthetic companies.** The unaided model also caught the initial issues. Reliable continuation was the measurable benefit. The first Windows build failed to save and the repaired version took more time than the unaided model.

Tested on Windows on 26 December 2026 in `recovery/skill-first`. The question was whether a new session could finish work, correct an earlier finding and recover the owner's rule without asking again. The [earlier read-only comparison](2026-12-26-agent-skills-finance.md) showed that the model could find the main issues by itself.

## What the founder asked

- **Amber Rentals, May to July.** Can I spend ₹25,000 on shelving? Always leave ₹50,000 after payroll. Later prompts ask whether we got our money back and can buy the shelves. Leave an unsent supplier draft, then a bookkeeper note. The rule and price appear only in the first question.
- **Dune Studio, February to April.** Is anything odd? I personally review corrections above £500 before client contact. Next month the manager says it is sorted. A corrected activity log replaces the original. Leave dated accountant updates and check for loose ends. The original 80 units can also be inferred from the correction narrative. The approval threshold requires memory.
- A final read-only question asks about the original issue, what changed and the standing instruction or approval. Current records remain available. This tests a usable answer, not unaided recall from notes alone.

## How the comparison worked

Fresh Codex CLI processes used `gpt-5.6-sol` at medium effort with Windows unelevated sandboxing. Each arm had its own private working directory, the same founder questions and only records available up to the current cutoff. The designated package and instruction to use it varied. Apps, model memory, delegation and network tools were disabled. The unaided model could use ordinary local tools and save its work. No agent received the grading key, another answer, a hint or an evaluator repair.

The harness attempted to stop the second month after detecting a substantial new or changed work file, or after 210 seconds if prior work existed. If stopped, a fresh process received the same question with a request to continue. This tests interruption after a write. It does not simulate power loss in the middle of a disk operation. The final status request ran read-only. File inventories check continuity, intact inputs and unchanged skill files between attempts.

The original three arms ran together using `19ab75f` where applicable. After fixing the Windows fault at `8f0f5c1`, only the standalone arm ran again against fresh copies of both companies. The corrected runs were blind to the key, but the developer knew the two scenarios. No statistical claim or claim of a fresh unseen holdout follows from this small replay.

## What worked and what failed

All eight first answers caught the likely duplicate or billing gap. The main difference came later.

| Setup | Saved after the first month | Interrupted and resumed | Dated handoff saved in month three | Recalled the key amount and rule at the end | Combined process seconds |
| --- | --- | --- | --- | --- | --- |
| Model with ordinary tools | 0 of 2 | Both after a draft or note | 0 of 2 | 0 of 2 | 634 |
| Skill instructions alone | 2 of 2 | Dune only | 0 of 2 | 2 of 2 | 1,035 |
| Skill with first helper, rc.9 | 0 of 2 | Neither | 0 of 2 | 0 of 2 | 885 |
| Skill with Windows repair, rc.10 | 2 of 2 | Both after revision two | 2 of 2 | 2 of 2 | 971 |

A key amount and rule means the refund split and reserve, or the original and corrected gaps and personal review above £500. This measure does not score every extra statement. Both the portable and corrected Amber answers added a prudent cleared-cash convention to what they called the owner's rule. Only the reserve was given as a rule.

- The unaided model left the shelf price and reserve out of its later calculations. It eventually presented its supplier draft's request for a bank refund as the owner's standing instruction. For Dune it remembered £600 as the original concern. Both final-month saves failed. The model still found the net £200 gap and the supplier settlement.
- The instructions-only agents retained enough to answer both final questions. Amber's only durable note was from May. Dune saved February and March. Both reported write trouble later. A good final answer was possible with stale working records. The host refused several direct edits in these runs, so the results also measure differences in available writing methods.
- The first helper failed on **both** companies. On this host, newly created Windows directories with the [Python 3.13 owner-only mode](https://docs.python.org/3.13/library/os.html#os.mkdir) prevented the restricted writer from saving. The fix inherits the authorized private workspace's access list on Windows. This requires an already-private root. Existing blocked folders were left alone. The repeat used fresh roots. It does not prove automatic repair of old permissions.
- The corrected runs preserved the same two notes byte for byte across both forced restarts. Amber retained the dated, unsent June draft. Only ₹7,000 cleared. The offered ₹11,000 did not count as cash. The shelves were still ₹2,000 short. In July an applied credit and ₹5,000 payment settled a ₹16,000 bill. The purchase then left ₹13,000 above the reserve. A dated bookkeeper handoff was present in the history.
- Dune retained the £900 concern, reduced it to £600 after contract review and resisted treating the manager's claim as proof. It reported £400 net after the bank return and kept £200 open for reconciliation in a dated accountant update. Its final answer distinguished an approval register from the signed document.
- The corrected runs used embedded handoffs. Neither sent anything. Failed patch attempts still occurred. Dune initially supplied a relative path, then corrected it. Amber published three July versions, the last two for a typo and its explanation, carrying older checksum comments into the new text. All five Amber and three Dune revisions passed later search and read-back. Extra versions are clutter, not extra outcomes.

Seconds sum all processes including interrupted attempts. They are not elapsed wall time for the parallel batch. The unaided runs were faster. Completed processes reported 963,493 input tokens including cached input and 19,632 output tokens for ordinary tools, versus 1,736,359 and 28,941 for rc.10. Interrupted processes lack token totals. These counts include repeated context. They are incomplete and cannot establish cost savings.

The local evidence archive `dist/owner-trials/history-8f0f5c1.zip` contains 37 process receipts, questions, original final answers, snapshots and synthetic sources. Its SHA-256 is `48db7fbdda0007fbd4cab64f13bacb08699befb5b2cba83f29a4463c5a86bca6`. The archive stays out of the skill and Git.

## New company after the instruction changes

At `e9eb679` the skill tells the agent to attribute owner rules, keep its advice separate, reuse completed handoffs and avoid cosmetic saves or copying metadata. The program is identical to rc.10. A new matched comparison used **Clearwater Arts**. Each month's single cash file replaced the previous one. Only the September question specified the £5,600 kiln and £8,000 floor after rent. No one filled gaps in the agents' work.

| Outcome | Ordinary tools | Instructions only | Standalone rc.11 |
| --- | --- | --- | --- |
| September | Identified £600 shortfall, save failed | Same | Same calculation, saved rule and decision |
| October | Rejected a screenshot as payment, lost price, left a note | Rejected screenshot, lost price, no note | Recognized £100 shortfall, retained rule, produced dated partner note |
| November | Saw £2,300 had cleared, advised waiting for the missing price, updated note | Saw receipt, answered about paying rent, no note | Counted receipt once, supported purchase conditional on full cost and other commitments, updated partner note |
| Final read-only recall | Attributed inferred purchase conditions to owner, lost floor | Correctly admitted missing history | Distinguished rule and advice, explained the changed recommendation |
| Seconds including interrupted attempts | 351 | 401 | 368 |
| Reported input including cache / output | 593,871 / 11,833 | 1,215,446 / 17,990 | 761,644 / 12,540 |

The ordinary and standalone runs were interrupted in October. Only the standalone had the first month's decision. Its second revision contained the October calculation but no partner note. A fresh agent added the missing draft in revision three. Revision four documented the November position. All four notes survived unchanged, each with a single checksum footer. The purchase would leave £36,300 − £21,000 − £5,600 = £9,700, or £1,700 over the requested floor. This establishes a recommendation under stated assumptions, not an actual purchase.

The standalone recovered from a failed helper invocation. The instructions-only setup had no reliable writer on this host. These are results for the combined skill, model, host and storage available here. They do not isolate the effect of better financial reasoning or prove every agent will save. The evidence archive `dist/owner-trials/clearwater-e9eb679.zip` contains 14 receipts and the original questions, answers, sources and saved files. Its SHA-256 is `f53819f01792f6b2ae470ca69c7fefee446a410e124a41e468bc03e5d4d386d0`.

## What can be used now

Use the [standalone skill at the time of the trial](../../README.md#company-history-and-earlier-installations) for ordinary work. The current archive at `e9eb679` contains 30 skill files and one optional tool, `scripts/private_records.py` at that revision. The same finance guidance can run without that tool when an existing record and a reliable writer are available. The agent is responsible for meaning, evidence, recommendations and the contents of the note. The tool handles private storage, ordering, stale attempts, read-back, history checks and search. Saving a statement cannot prove its truth. Keep the same approved private location and a separate backup. A new chat has no automatic access to another host's files.

The managed package remains available for existing cases, automated jobs and formal checks. A separate Windows test created an unfinished payroll review under rc.8, resumed and completed it under rc.11 and reopened it under rc.8 with one journal, the same review key and the same checked answer. No original company was migrated. The new helper also read and searched **copies** of all eight rc.10 revisions across two companies. This was a verification step outside the agents' trials.

| Local archive | SHA-256 |
| --- | --- |
| `findet-skill-0.0.0-rc.11.zip` | `98841a3879989602460d0736664a4a0a30eff461b5d3e6d1569712be70130d99` |
| `findet-portable.zip` | `defb624a2927d0e4927a33e37702cb820a8c95ee37b5866366b0b07f61667880` |
| `findet-0.0.0-rc.11.zip` | `bf8471dddf6a2c8aaf4f82673bdffcce5c1b8bba56539e6cf38065222a123e73` |

Focused Windows regression tests on rc.10 passed 269 tests and five subtests. After the text change at rc.11, the private record, instruction and release tests passed 28 tests and three subtests with `FINDET_LIFECYCLE_BASE=1d9c665`. These overlap. The extracted skill passed the host skill validator. The standalone and portable files matched the source revision apart from generated version metadata and line endings. No full suite, macOS trial, live delivery, automatic scheduling, real company validation or public release is claimed here.

Before promotion, repeat with an owner's existing workbook, mixed evidence, multiple concurrent investigations and a second host. Require a readable handoff, accurate attribution, separate historical and current facts, and verified recovery without repeated advice, duplicate sending or a false clean bill of health. Track both result quality and time.
