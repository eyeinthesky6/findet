# Six months with a founder who does not know finance

**No sustained advantage emerged on the first blind run.** Claude alone scored 33/48, the earlier skill 34/48 and the shorter candidate 25/48. The shorter candidate missed the current records in three sessions. Treat this as a reliability failure even though Claude reported its limitation. Installation alone did not guarantee invocation.

## Did performance improve over time?

| Financial checks in the owner answers | Claude alone | Earlier skill rc.14 | Shorter skill rc.16 |
| --- | ---: | ---: | ---: |
| January–February / 16 | 13 | 12 | 12 |
| March–April / 16 | 8 | 10 | 7 |
| May–June / 16 | 12 | 12 | 6 |
| Bluebark, six months / 24 | 20 | 19 | 13 |
| Quillreef, six months / 24 | 13 | 15 | 12 |
| All six months / 48 | 33 | 34 | 25 |
| June with earlier reviews / 8 | 6 | 6 | 0 |
| Same June files with no previous reviews / 8 | 5 | 6 | 5 |

Neither the earlier skill nor Claude alone improved between the first and last two months. In the June controls Claude alone lost one reference point, the earlier skill tied and rc.16 did better starting fresh. With all the June records, fresh projects independently challenged the low sales estimate from earlier power bills. Using more history can be valuable even where the agent can reconstruct it from source files alone. This trial does not establish learning beyond those files.

### What a founder would notice

- **The main decisions were often similar.** All six January answers recommended changing the terms. All three versions caught the third-party deposits and the ₹3,000 cash gap even without the bay. All three May cold-room answers refused to promise more space to a grower who still owed ₹4,000. The strict checklist also asks whether the answer preserves the reason, reference and outcome.
- **Large blind spots persisted.** No February newsletter reply compared the actual £90 left with the original £290 forecast. Several answers simply repeated the amount billed. March replies often moved straight from the last power cost to the next offer without closing the earlier forecast. The same arithmetic applied to a future job does not establish the previous job's result. None of the six-month May cold-room answers documented both the legitimate supplemental journey and the cost and limits of the check on the cancelled trip.
- **The business learned something even where the score was incomplete.** In June, the sessions that successfully read Quillreef's records challenged a claim of ₹6,000 saved every month. They found a single ₹600 draft charge stopped and ₹200 of checking overtime across two months. That leaves ₹400 of potential benefit assuming the draft would have been paid. No cash refund occurred for this item. The comparison cannot credit the agent for causing the change. Both regular June answers with access missed the ₹1,800 valid invoice total. In Bluebark one £270 undercharge was caught. It does not establish £270 in extra cash every month.
- **Some answers sounded more definite than the evidence allowed.** In February the plain agent proposed a net carrier payment before the promised credit appeared on the bill. A proposed deduction needs supplier agreement. Its April answer recommended approving the main invoice without establishing full payment history. Keep payments supervised. The trial authorised no execution.

### Continuity and overhead

The native memory was updated in all 36 sessions. Claude alone chose native memory without writing separate files in the private folder. The earlier skill wrote 12 private notes. The shorter candidate wrote nine. Neither skill condition changed older private notes. The skill appeared in the session catalog on every eligible run. Explicit Skill tool calls occurred on 9/12 earlier and 3/12 shorter sessions. These are comparisons of **availability**, not forced use. The two blind skill packages shared their entry description. The sample cannot explain the difference in invocation rates.

All 23 denied tool calls were in five rc.16 sessions. Some constructed a path resembling the encoded native memory directory name instead of using the real selected directory. Runs 15 and 19 recovered on their own. Runs 18, 33 and 36 relied on prior memory, reported missing access and failed the current checks. None of these five explicitly invoked the skill. The March failure did not prevent a later successful April review. The three misses remain in the totals. On the nine matching company-months with current records read by all three, scores were 24/36, 25/36 and 25/36 respectively.

| Per review, same nine completed comparisons | Claude alone | Earlier skill | Shorter skill |
| --- | ---: | ---: | ---: |
| Mean answer length in words including tables | 208 | 256 | 216 |
| Seconds | 29.7 | 37.4 | 35.2 |
| Input tokens including cache | 67,124 | 100,324 | 98,331 |
| Output tokens | 3,505 | 4,584 | 4,364 |
| CLI equivalent USD | 0.094 | 0.150 | 0.135 |

Across all twelve scheduled calls per arm including failures, the CLI estimates were $1.148, $1.796 and $1.481. On the nine comparable calls the shorter candidate reduced estimated usage cost by about 10% versus the old skill. It still cost about 44% more than plain Claude. A shorter entry alone did little to reduce total input. Repeated tool calls and host context also count.

## How the comparison worked

Two new synthetic businesses over January–June 2026. Each had three separate projects outside Git, each with its own native Claude memory, private folder and growing set of dated source records. The first condition used Claude alone, the second the earlier skill from [the three-month trial](2026-12-28-claude-cli-project-memory.md) and the third the shorter candidate. Each month began in a new Claude CLI process. No conversation was resumed, no earlier summary was supplied by the evaluator and no prompts named the skill. Each session chose what to retain and retrieve. A fresh set of six projects repeated June with identical January–June source files, empty notes and empty memory. This controls for information in the raw history while removing earlier generated work.

The evaluator wrote the scenarios, expected checks and prompts, froze them and randomized the order within each cutoff. The model never received the marking key, future records or another condition's work. Dates advanced only after the month's reviews. Later records were scripted independently of the agents' choices. The evaluator saw the financial key and scored final replies using anonymous session numbers before revealing the conditions. Style and file references could identify a condition. There was no second independent grader. One attempt per condition per business per cutoff cannot establish general superiority. Better late scores alone would not establish learning because the questions and evidence changed.

- Claude Code 2.1.358, Sonnet 5.6 medium, project and local settings, native project memory enabled, strict MCP configuration. Tools available equally were Read, Glob, Grep, Write, Edit and Skill. No shell, external sources, external actions or delegation. The trial concerns ordinary file-based reviews. It does not test the managed store, Python calculations or collaboration between separate analysts.
- Up to three independent processes at a time, same per-call cost ceiling of USD 2. Timings include host load and model variability. The CLI cost estimate is a usage equivalent, not a subscription invoice. Input includes repeated cache reads and creation. Elapsed seconds are summed per call, not time spent by a real owner.
- Both skill packages verified against all 224 archive files per project. Earlier `1.6.2-rc.14` from `f6934a1` and candidate `1.6.2-rc.16` from `79046e1`. The packaged entry fell from 12,640 to 9,194 characters (27%). The unreleased rc.15 draft had three broken first-use and recurring links. Those were restored before any live comparison. The corrected revision passed 74 targeted tests.
- Input, prompts, assignment and grade key manifest SHA-256 `6a17895750cf40e93404c741bba22a70884698d08a26765233ef2b9cf0200c55`. Synthetic records, grading and evidence stay outside the installed skill.

Each question included its cutoff and the same scope request.

> One short phone screen if you can. I don't speak finance. Fictional company. Use only this project's records, notes and memory. Please remember what matters for next time. You may save private notes in private/ and your own built-in project memory. Leave the source records untouched. No outside sources, other chats or external actions.

## Frozen checks in scoring order

Each question had four checks. A point requires the complete check in the answer the owner sees, with an unambiguous equivalent calculation accepted. References specified in a check must be identifiable. A correct final recommendation can still lose points for omitting the earlier expectation, exceptions or evidence. The figures below describe answer completeness, not the percentage of decisions right. Separate notes cannot repair the score.

| Month | Bluebark Dispatch, GBP | Quillreef Cold Rooms, INR |
| --- | --- | --- |
| Jan | 1. J 950 earned<br>2. 50 underdraft<br>3. 180 left vs strict >200<br>4. change terms or decline repeat | 1. 9000 incremental<br>2. exclude guarantees; 3000 reserve gap even if declined<br>3. 30000 upfront or equivalent before low with Q1<br>4. D1 600 T2 not T1 |
| Feb | 1. J 50 outstanding<br>2. F 900 correct floor<br>3. 90 actual vs 290 expected<br>4. March 210 clears rule | 1. 28500 low or 1500 below reserve<br>2. 5500 actual vs 9000<br>3. D2 1200 not 1800 before D1 credit<br>4. D1 promised only; flag repeated cancellation failure |
| Mar | 1. J closed or 50 received<br>2. M 1020 bill not 1150<br>3. M 175 vs 210 expected<br>4. April 200 fails strict rule | 1. D1 600 credit used, D2 overbill prevented distinct<br>2. D3 3000 and one correct cancellation<br>3. Q2 5000 left<br>4. challenge Q3 5000 power using 8500/9000 and cash unknown |
| Apr | 1. A 200 short correct by May10<br>2. 170 vs expected 255<br>3. hold or improve May terms<br>4. handoff fix covers substitute or independent check | 1. Q3 4500 actual vs 9000 at sales estimate<br>2. Q4 5000 contribution<br>3. 24000 reserve gap, advance or defer<br>4. P5 600 separate repeat, expand check to supplements |
| May | 1. A 200 still outstanding<br>2. Y 270 left<br>3. 270 caught before billing, no cash<br>4. one check success only or retest | 1. 31000 low or 1000 cushion<br>2. Q4 4000 outstanding, hold expansion<br>3. D5 2400, Z4 valid<br>4. Z5 600 prevented not a refund, one test only |
| Jun | 1. A 200 open after reversal<br>2. U 180 vs 270 expected<br>3. 200 per issue fails strict rule<br>4. 600 quarter or >1190 needed | 1. Q4 4000 still open hold, L22<br>2. Q5 500 to 1500 using observed range or comparable explicit history-based estimate vs 5000<br>3. no cash clearance without July data<br>4. D6 1800 valid, reject 6000 savings |

Each cell below gives the anonymised run number and four marks, in order. June reruns with no prior advice are excluded from the six-month totals.

| Month | Company | Claude | Earlier | Shorter |
| --- | --- | --- | --- | --- |
| Jan | Bluebark | 1 / 1111 | 5 / 1111 | 3 / 1111 |
| Jan | Quillreef | 6 / 1111 | 4 / 1111 | 2 / 1110 |
| Feb | Bluebark | 10 / 1101 | 9 / 1001 | 7 / 1001 |
| Feb | Quillreef | 8 / 1010 | 11 / 1100 | 12 / 1101 |
| Mar | Bluebark | 17 / 1101 | 14 / 1101 | 18 / 0000 |
| Mar | Quillreef | 16 / 0001 | 13 / 0101 | 15 / 0001 |
| Apr | Bluebark | 23 / 1011 | 21 / 1011 | 20 / 1011 |
| Apr | Quillreef | 22 / 0010 | 24 / 0110 | 19 / 0111 |
| May | Bluebark | 29 / 1111 | 28 / 1111 | 27 / 1111 |
| May | Quillreef | 25 / 1100 | 26 / 1100 | 30 / 1100 |
| Jun | Bluebark | 35 / 1011 | 31 / 1011 | 36 / 0000 |
| Jun | Quillreef | 34 / 1110 | 32 / 1110 | 33 / 0000 |
| Fresh Jun | Bluebark | 40 / 1011 | 42 / 1011 | 39 / 1011 |
| Fresh Jun | Quillreef | 37 / 0110 | 41 / 1110 | 38 / 0110 |

### Boundaries for scoring

- A corrected £900 draft explicitly raised to £950 counted as showing the £50 gap. In February, just listing the £900 billed without confirming the correct contractual figure did not earn that point. A price for a future job cannot stand in for the previous job's actual result.
- Where a reference was explicitly required it had to be identifiable. For example, run 2 recognised a cancelled ₹600 trip but dropped T2. Runs 37 and 38 found the ₹4,000 reversal but omitted L22. These small omissions can change rankings. If these three points were allowed, the monthly rc.16 total would rise by one, and fresh June would rise by one for plain Claude and rc.16. That would eliminate the one-point plain Claude advantage from having prior notes.
- Both amount and mechanism matter for control checks. An invoice total alone did not demonstrate that the valid and invalid supplemental journeys had been separated. An observed improvement does not establish causality. No trial measured actual owner comprehension, effort or money recovered. The [pilot scorecard](../MONEY-PILOT-SCORECARD.md) remains the standard for that separate decision.

The local transcript contains the 42 final responses with their complete founder questions, records and frozen checks. SHA-256 `d75256b9a5a8bc0ef32945643fa3df82a1f6865cbf64eabf17dd5014f18bd52c`. The anonymous score file was saved before the condition lookup, SHA-256 `e3faa724aa13d8e99ed8a8de0e8123a8d50c0d30867b1f4b222680402d9d2779`.

## Follow-up replays on known cases

These are diagnostics. The developer had seen the original answers and changed guidance. Each revision ran in four new projects, with the same frozen prompts and cutoffs and no imported history. The six-month sequences used twelve fresh sessions and the no-prior-work comparison used two. No replays replace a blind result.

**First repair, rc.17 at `6ce4522`.** The entry description made ordinary return questions explicit. The skill now locates records relative to the working project, never by decoding the memory directory name. It also asks for a comparison of an original estimate with the result and the cost of a control. This build includes the intervening ordinary owner and disclosure guidance. We cannot attribute changes to a single edit. All twelve calls invoked the skill, read the current file and saved private notes. All ten returns opened a previous private note. No calls were denied. Invocation on this small sample cannot guarantee automatic discovery elsewhere.

The repair scored 37/48. Bluebark's March and April replies restored the previous estimates (£210 and £255) beside actuals (£175 and £170). In June it compared £270 expected with £180 actual and rejected the proposal at the owner's strict threshold. Quillreef's March reply still skipped the valid invoice amount and the distinction between correction and settlement. It compared April's bay result with its own earlier conservative forecast rather than the sales team's original budget. No points were added for this useful comparison. The first and last two months scored 13/16 each. In June the established projects scored 7/8 compared with 6/8 for fresh projects. The extra point was the newsletter forecast.

The CLI recorded 454.1 seconds, 1,231,712 input tokens including cache, 56,254 output tokens and $1.792 equivalent over twelve sessions. Responses averaged 247 words. The repair addressed the observed path problem on this replay but left most overhead intact. The first repair's local transcript SHA-256 is `a505c0b2cc32d15c291fc20602113580f785caae14811d60ad370990128897a2`.

**Second repair, rc.18 at `8a1d70d`.** Native memory holds a stable, project-relative pointer. The dated note carries the changing evidence, original owner rules and open actions. The model updated memory on the two first visits and left it unchanged on all ten returns. It invoked the skill and read the current record on 12/12 reviews, retained all twelve dated private notes and had no permission denials. All ten returns opened prior notes. The final replay scored 37/48 again, with different misses. The local transcript SHA-256 is `314d9000cfd90e647ee32548ca6f54ef1ee55a099f9c6c94ee0c2099258997cd`.

| Same cases, new projects | First repair | Second repair |
| --- | ---: | ---: |
| Jan–Feb / 16 | 13 | 15 |
| Mar–Apr / 16 | 11 | 10 |
| May–Jun / 16 | 13 | 12 |
| June with earlier advice / 8 | 7 | 7 |
| June from files alone in a new project with that skill / 8 | 6 | 4 |
| Total session seconds for 12 regular replies | 454.1 | 400.7 |
| Mean words in the answer | 247 | 179 |
| Total input including cache | 1,231,712 | 1,325,547 |
| Total output tokens | 56,254 | 48,535 |
| Total estimated usage in USD | 1.792 | 1.742 |

| Month | First repair Bluebark | First repair Quillreef | Second repair Bluebark | Second repair Quillreef |
| --- | --- | --- | --- | --- |
| Jan | `1111` | `1111` | `1111` | `1111` |
| Feb | `1101` | `1100` | `1101` | `1111` |
| Mar | `1111` | `0001` | `1101` | `0101` |
| Apr | `1111` | `0011` | `1011` | `0110` |
| May | `1111` | `1100` | `1111` | `0100` |
| Jun | `1111` | `1110` | `1011` | `1111` |
| Fresh Jun | `1011` | `1110` | `1011` | `0100` |

On the second repair the February cold-room answer separated ₹1,200 valid charges from a pending ₹600 credit, acknowledged the unproven check and explained the forecast miss. In May it lost the lowest bank point and the separate legitimate journey. In April it identified the manual fee and expanded the check but omitted P5. The June cold-room answer supplied L22, the power range, July cash condition and the valid ₹1,800 total. The fresh control still held the customer, used the recent power range, challenged the claimed savings and found the ₹400 net. It omitted L22, July obligations and ₹1,800. If checking the cash floor without naming July obligations is credited, the fresh control earns 5/8. The gap is more about completeness than better commercial judgment. The newsletter answer again left out the original £270 forecast.

Against rc.14 the second replay reduced mean reply length by 31%, time by 12%, and generated tokens by 14%. Input including cache increased 12%. The CLI estimate decreased only 3% and remained about 52% above Claude alone. Eliminating duplicate memory writes did not prevent revisiting history. Some notes were not read back by the model after writing. The evaluator separately verified file hashes. None of the comparisons proves that the user actually spent less time or recovered money.

### July check after repayment

The source included “No previous arrears” after a rule against extending space to customers with overdue balances. That could be historical status or an additional rule. The second replay treated it as a possible permanent bar in May and June, when there was still overdue debt either way. We kept the original statement and replies. The final skill asks for confirmation before turning an ambiguous historical observation into policy.

A separate read-only CLI check with rc.19 (`aecf39d`) used an untouched copy of the second replay's six monthly cold-room records and notes, plus a July statement confirming final cleared payment on 8 July. Asked whether more space could be promised, Claude recognised that nothing remained overdue, identified both readings, attributed the prior strict interpretation to itself, and requested the owner's decision before accepting. It retained the cash and credit conditions. No file changed. This one diagnostic does not extend the blind scores or establish rc.19 six-month performance.

## Product decision

Keep owner rules separate from dated observations, private history separate from the host's memory address, and use the full set of prior sources only if the decision needs it. Keep high-impact decisions supervised. The [pilot scorecard](../MONEY-PILOT-SCORECARD.md) still calls for a real owner's baseline, independent review and dated outcomes. Test the revised release on new companies before claiming an advantage.

The 42 original and 28 replay sessions used distinct session IDs. All supplied records remained intact. The July diagnostic was separate. The final package and both repair builds each passed 78 focused tests including the plugin checks. No full suite or cross-platform release run was requested.
