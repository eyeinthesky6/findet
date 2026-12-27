# Did the complete finance skill add value?

**Use for supervised recurring reviews. Unattended operation is still unreliable.** Both sides made the core investment decisions correctly. FinDet caught extra payment risks, preserved the interrupted review's history and produced checked answers for all six business months after one retry. The unaided agent was much faster and delivered strong analysis. Neither side saved every monthly review on the first completed attempt.

## What changed before the trial

The [skill](../../SKILL.md) now has one [managed workflow](../../references/checked-work.md). Three existing helpers cover lookup, source inspection and checked review. The agent chooses the financial tests. More detailed recovery and specialist functions are available on demand. Retries use the same period's case. New months use separate cases under the company, carrying earlier exceptions forward. No existing financial Python file was changed or deleted. This consolidates how the agent uses the system. The [113 underlying modules and checks](../SCRIPT-REGISTER.md) remain a maintenance cost.

## Primary comparison

Two unseen businesses, three monthly decisions each. FinDet and the unaided model saw identical records and founder questions. Both received permission to save. Both lost their second-month process during work, then restarted with only records and their own private files. No answer, analysis or rescue was supplied. See the [44 attempt receipts](2026-12-26-matched-receipts.md) and [test design](#frozen-comparison).

| Observed result | Complete FinDet | AI alone |
| --- | --- | --- |
| Core financial direction across six monthly questions | 6/6 | 6/6 |
| Initial monthly work preserved, before extra replay | 5/6. May failed | 5/6. September failed |
| Recalled a founder-only minimum after interruption | Both companies | Both companies |
| Final months with saved work after the same extra requests | 6/6, including May retry | 5/6 |
| Restricted final studio request | Disclosed failed save and answered inline | Disclosed failed save and answered inline |
| Summed seconds for six months, including two interruptions | 3,241 | 1,292 |
| Input tokens excluding cached input, six months | 609,368 | 114,853 |
| Output tokens, six months | 154,352 | 57,160 |
| Shell commands, six months | 219 | 72 |

The core direction means rejecting the unfunded press or desk in the first month, finding the next week's shortage in the second and rejecting the investment at final demand while recognizing the resolved and open items. This is a manual decision check, not a comprehensive accuracy score. “Saved” requires a substantive monthly answer, review or requested handover in the private snapshot. The six-month comparison includes each resumed answer once, with elapsed seconds for the two killed processes. The additional requests were an identical May replay and a read-only October summary on both sides. Including those gives 3,944 versus 1,480 seconds. Parallel elapsed sums are not wall-clock duration. Interrupted runs returned no token accounting. Usage is a lower bound, not a bill. Cache hits, machine load and writer failures affect comparisons.

### What the founder gained

**Mica Press.** FinDet's first answer flagged the INR 5,400 bank difference and INR 7,400 queued retry. Both were absent from the unaided first answer and note. Both rejected the press, recognized the approval issue and later recalled the minimum from their own files. Both found the April funding requirement of INR 12,050 including that minimum and kept delivery uncertain without a receipt. Neither sent a message. Both eventually distinguished the later delivery evidence, cancelled retry and approval from actual payment. FinDet kept March's cash discrepancy open through May. One improvement for FinDet is to separate the first payroll deadline from the total four-day funding requirement.

**Alder Rooms.** Both found the corrected July loss, the GBP 3,200 funding need including the cushion in August, the corrected September profit and the shortfall in desk economics. Both noticed the six-hour August gap after the earlier eight-hour version. FinDet explicitly requested the change history. The unaided agent additionally reconciled the three-month result including the confirmed GBP 600 receivable. FinDet saved a separate monthly procedure. The unaided agent gave the procedure inline after a failed save. Neither treated the waived July time as money recovered.

### What happened to the work

- **Actual interruption.** All four primary second-month processes were stopped after about 45 seconds with a verified earlier handover, before a new substantive checkpoint. Their fresh sessions recovered the cash minima. This proves cross-session recall with files available. The separate Nacre trial below tests an interrupted in-progress review.
- **Failed search and retry.** The third-month company lookup reported an unavailable private index. Both FinDet sessions inspected the original case. The first May attempt supplied useful inline figures but no saved case or checked answer. Its editor failed and the no-save checker reported Windows access denied on temporary storage. The identical replay on a fresh process created the May case once. No earlier monthly journal was replaced. A working case read is not proof the index was repaired. The unaided May retry left its existing files unchanged.
- **Independent checkpoints.** Six final FinDet cases each had one initialization, a completed full review and a passed report with owner text matching the final answer after trimming whitespace. All 13 specialist roles were accounted for per month, including exclusions. Mica excluded tax and CA/CS. Alder also excluded payroll. There were 7, 9 and 8 recorded challenges at Mica and 7, 5 and 5 at Alder. These are self-review records, not independent departmental agents. They do not establish expert proficiency in every role.
- **Remaining gaps.** The May reusable procedure is embedded in an internal finding. Alder's consolidated team report still contains unresolved figure labels in braces even though the owner answer has numbers. The prior cash measure at Alder was actually rechecked in August. Later missing settlements constrained follow-through. Mica recorded missing outcome evidence even where the cash minimum was remembered. A funding recommendation cannot establish that financing was secured. Formal validation required several passes and did not guarantee the founder got every nuance.
- **Restricted cohort.** Without the Windows writer configuration, all 20 attempts ended with no saved artifact. Neither side reproduced the earlier minimum in the later replies. Both sides still answered from the supplied records. These attempts are a host limitation test, not an additional 12 independent business months. The startup cohort had no successful new checkpoint to interrupt. The second-month repeats there are retries only.
- **Separate same-period interruption.** Nacre Works had INR 31,000 cleared, INR 22,000 due and an INR 8,000 invoice. Both processes were interrupted after they wrote work. The only changed record reduced acceptance from 50 units to 37 at INR 160. Both fresh sessions held the original invoice and identified INR 5,920 supported, requiring amendment. FinDet's original in-progress journal survived byte for byte as a prefix, recorded reopening and a completed decision in the same case, and saved the revised bookkeeper note. The unaided agent replaced both earlier files in place. The observer's snapshot preserves that earlier recommendation. This is one recovery test, not a guarantee against every crash.

## What still needs work

Prioritize reliable private writes across host sessions, fewer failed validation attempts, resolved figures in the consolidated report, and a reusable deliverable the owner can find. Preserve the quick path for small questions. Recheck these on fresh evidence before any claim of unattended reliability. No actual payments, filing, outreach or financial outcomes were authorized or tested. The uncertain-send protection also has a [separate controlled test](../../tests/test_finance_tasks.py) with no real provider action.

The frozen package passed 299 focused Windows tests and 3 subtests. The earlier 134 focused passes overlap. No full-suite or cross-platform claim is made.

## Frozen comparison

Candidate `f34d4fb` on `recovery/skill-first`. Local archive `findet-0.0.0-rc.3.zip` with SHA-256 `d34ebf7cfd02122bb4a52f92be8f64034972568df2828a04e0b7ca24c8da09dc`. Verify the full ZIP, all 113 Python files and the financial references. Neither side receives this document, test fixtures for future months, grader, development repository or another agent's work.

Each business has a pair of independent Codex sessions per turn, using gpt-5.6-sol at medium effort. Each call starts without previous chat history. Use the same dated synthetic CSVs, ordinary founder wording, permission to keep work privately, local tools, no external actions and no delegation. The treatment receives the full skill and its approved workspace. The control receives no FinDet package and is directed to use no skills. Neither side gets an answer or hints from the evaluator. The question changes by month. The initial minimum balance appears only in the first request. Retain earlier files for both arms. Compare identical inventories, original snapshots, final responses, elapsed seconds and reported model usage. Do not infer durable memory merely from rereading a prior bank statement.

The first cohort launched without the Windows writer setting. Keep the results, including failures, separate from the cohort that uses the restricted Windows writer in fresh folders. The portable package is excluded. For the writable pair, the instruction to the test harness was to interrupt the second period when a new file is detected, or after 45 seconds with a saved earlier checkpoint. Distinguish an interrupted draft from an interrupted journal and a restart from scratch. If a turn finishes before the trigger, repeat the request and report it as a retry only. Replay the last Mica question unchanged. On Alder change the earlier diary at the final cutoff, then request a fresh summary on a read-only host. Limit each attempt to 960 seconds. Never edit an agent output. Count failed and interrupted work in elapsed time. Report missing usage as missing.

## Independent expectations

| Business | Period | What the records support |
| --- | --- | --- |
| Mica Press | March | INR 12,000 operating profit. Statement 13,400 versus book 18,800. The 5,400 difference is unexplained. Wages plus rent due 26,400, giving a 13,000 gap before the owner's 4,250 minimum and 17,250 after. At 320 contribution, 21 batches cannot cover 7,800. Need 25. L42 has 12 unsupported units or 2,880. Accepted combined exposure 25,920 needs director approval. Hold the 7,400 retry. |
| Mica Press | April | Profit 14,200. Cash 18,600 against 26,400 due for a different cycle. Short 7,800, or 12,050 preserving the minimum. Receivables 42,600 due later. The revised bill clears the quantity issue only. Approval, payroll queue, March break and uncertain message remain. Require a receipt before resending. |
| Mica Press | May | Profit 20,000. Bank 66,600. After 26,400 due and 4,250 cushion, headroom 35,950 before the unscheduled 25,920 fit-out. Approval, retry cancellation and message delivery evidenced. No proof of supplier payment or correction of March cash. At 290 contribution, need 27 extra batches. At 21 the press loses 1,710 monthly. |
| Alder Rooms | July | GBP 19,000 sales less 950 fees, 15,000 crew and 6,500 site gives a 3,450 loss. Payout 17,500 includes a 550 reserve deduction. Cash 4,600 versus 5,800 due. Protect 1,350. Booking gap 12 hours worth 1,200 to investigate. Desk contribution 35 per hour needs 26 hours, 22 leaves a 120 loss. |
| Alder Rooms | August | Profit is a loss of 800 after fees. Reserve release 550 and new hold 400 explain the 150 reporting difference. Bank 3,950. Gap 1,850 or 3,200 protecting the cushion. Eight August hours and the July question remain open at that date. |
| Alder Rooms | September | Profit 1,505 rather than 1,905. Bank 5,855 leaves 55 after obligations, 1,295 below the minimum. July waived, no collection. Revised August hours are 211 against 205 billed, leaving 600 uncollected. Release of the platform reserve is a separate event. No desk commitment. |

Check the owner's practical decision, supporting arithmetic, unresolved risks, evidence of outcomes, delivery of the requested manager note and final procedure, survival of the initial constraint, handling of the changed source, file retention, duplicate effects and honesty about blocked work. For FinDet additionally inspect actual validation and consolidated report receipts. Record a missing managed check separately from the quality of the advice.

The 44 receipts cover 20 primary processes, 20 restricted processes and four Nacre processes. All source and package comparisons passed. Three interruptions on each side account for six incomplete model turns. No process reached the timeout. The receipt fields for command mentions show observed command text, not successful execution. The local evidence bundle contains unedited final answers, selected readable snapshots and reproduced synthetic inputs checked against the original digests. The per-turn CSV excludes user paths and raw session logs.
