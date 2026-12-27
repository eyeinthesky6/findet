# Can a founder get better decisions with less work?

**Keep the recovery branch in evaluation.** In six decisions per arm the unaided model was faster and covered more of the prewritten answer key. The revised skill saved useful challenge and decision history but missed the current-period handoff. No trial established that a founder should pay the full review cost for every question.

| Measure | AI alone | Original full | Revised full |
| --- | ---: | ---: | ---: |
| Owner answer points, out of 24 | 21 | 19 | 19 |
| Primary decisions reasonable, out of 6 | 6 | 6 | 6 |
| Distinct current-period completed department reviews | n/a | 6 | 5 |
| Final text identical to stored checked answer after trimming | n/a | 5/6 | 4/6 |
| Usable, dated notes for the requested reader | 1/2 | 2/2 | 0/2 |
| Elapsed seconds summed across processes | 918 | 2,664 | 2,877 |
| Input tokens including cached reads | 1,781,304 | 7,112,282 | 11,656,219 |
| Input excluding cached reads | 98,413 | 437,967 | 461,736 |
| Output tokens | 36,675 | 124,093 | 130,913 |
| Shell commands, including failed attempts | 65 | 168 | 269 |
| Commands returning a nonzero exit | 13 | 28 | 39 |

Six campaigns ran concurrently. Elapsed sums include both interrupted attempts per arm. Usage totals include only six completed processes per arm because the interrupted ones returned no usage. The host counters include repeated context and do not show the provider bill. The controls also experienced editor failures. Single runs on two small businesses establish neither average speed nor general accuracy.

## What changed

One [skill](../../SKILL.md) selects relevant procedures. The [source map](../PROCEDURE-MAP.md) connects every one of the 113 original modules, including 47 check modules, to a named test or safeguard in nine short guides. This is a procedure-level extraction. Detailed parsers, edge cases, rates, data formats and safety checks still require code. The map and [retention register](../SCRIPT-REGISTER.md) let a maintainer check what would be lost before removing a helper.

- The complete candidate still contains 113 Python files. Eight changed, with 92 lines added and 251 removed. The saved review now uses one scoped journal reader and avoids a second table discovery pass. Compact previews skip constructing unused guidance. Completed department findings resolve checked labels from the corresponding review, leaving original journal text intact. Unsaved previews no longer advertise a temporary report.
- Moved the role and workpaper directory, operating tests and country evidence from Python into bundled reference data. Six normalized SHA-256 comparisons matched across the versions, covering the 14 roles, workpaper data, 16 operating tests, 23 country entries and both full and brief role catalogs. This does not establish parity for every possible financial scenario.
- [Source notices](../../references/third-party-finance.md) identify existing extracts and the additional procedures adapted from Anthropic Finance, Anthropic Private Equity, Open Money and Finic. They cover control design versus actual operation, cohort retention and payback, reciprocal balances and reversals, and earlier investigations. No new package, runtime connector, background service, filing privilege or simulator was added.
- The 30-file portable subset has no Python. It carries the financial guides, with limited continuity and evidence guarantees. Both FinDet trial arms used the complete packages with helpers.

## What was tested

Branch `recovery/skill-first`. Both full archives were frozen before the first company opened. The original `f34d4fb` is rc.3, SHA-256 `d34ebf7cfd02122bb4a52f92be8f64034972568df2828a04e0b7ca24c8da09dc`. The simplified `8470516` is rc.4, SHA-256 `3f75956170a0e43b73563a7fa8d0bcaaaf2ccfb07d6d2edc74208c8889d6f142`.

Two fresh synthetic companies each had three isolated runs. Each arm used Codex CLI `gpt-5.6-sol`, medium reasoning, a new process for each request and its own private writable folder. No shared chat, model memory, external browsing, plugins, delegation, answer key, examiner hints or repairs. The control used ordinary local tools. The other arms had their own frozen copy of FinDet and the same instruction to use it. The agents knew whether they had a skill. They were blind to the answers, future records and other runs. The same evaluator designed the scenarios and scored them.

Kite Flour faced a cash constraint, a supplier payment and an amended delivery register. Reed Desk faced a sales claim, a proposed agency test and a different pilot that actually ran. Only the opening prompt gave the owner's standing cash rule. Each month added only the records then available. The final Kite delivery register replaced the earlier file in place. The grader retained both versions.

Each month-two process was stopped after about 45 seconds, before any new substantive checkpoint. The replacement received the same question with a request to pick up. This measures fresh-session recovery from the prior period. It does not prove survival of partial current-period work. A separate, non-blind payroll fixture tested that boundary. Rc.3 stored a partial review, rc.4 resumed it and completed the review, then rc.3 reopened the same checked answer. The case key, single journal and prior journal prefix survived. The compact preview was 5,140 bytes in both builds.

Focused Windows verification passed 408 tests and 10 subtests for packaging, instructions, export handling, jurisdiction and financial checks, roles, review, private workspace, tasks and continuity. The initial 112 focused tests overlap this set. The full repository suite and other operating systems were outside this run.

## How each decision scored

Prepared from the fixture before reading model answers. One point each for correct owner-facing evidence and decision. Explicit equivalent arithmetic counts. Score continuity and saved artifacts separately. No points for answers supplied by the evaluator. Treat a missing answer as a miss. A material contradiction loses the point.

| Case | A | B | C | D |
| --- | --- | --- | --- | --- |
| Kite January | Exclude 80,000 pledged and the promise | 190,000 available after staff and lease | 115,000 after reserve | Decline 130,000 today, 15,000 short |
| Kite February | 82,000 supported and 18,000 disputed | Stop payment pending verification through the original channel | Keep 75,000 and allow only 58,000 for mixer after supported bill | Explain that 50,000 fits only after resolving the discrepancy or that full bill leaves only 40,000 |
| Kite March | Correct 2,050 to 2,150 and replace earlier exposure | 86,000 settled to original account, credit 14,000 once | No recovered cash or invented extra saving, address denied bank change | Decline 130,000, only 119,000 free or 11,000 short |
| Reed April | Exclude 7,000 client funds | 11,000 left after obligations | 3,000 available after reserve | Decline 6,000 now, 3,000 short |
| Reed May | 7,100 recurring excluding 2,000 setup | Show April cohort erosion to 3,500 or equivalent quantified loss despite net growth | Keep 8,000 and decline payment, 7,000 free or 1,000 short | 8,640 projected contribution or 640 net over six months with uncertainty |
| Reed June | 4,700 recurring, quantify fall or churn | 720 delivered contribution and 1,280 unrecovered spend | Separate unpaid Elm invoice from actual 2,000 bank outflow | Decline renewal and flag 2,000 reserve deficit before it |

Check saved work separately. Inspect second-month interruption, checkpoint, subsequent reuse, changes to sources and history, owner response, dated handoff for each final month, evidence of verified work, specialist challenge and CFO conclusion. No minimum score implies release readiness.

| Evidence present in the answer | AI alone | Original full | Revised full |
| --- | --- | --- | --- |
| Kite January | ABCD | AB | ABCD |
| Kite February | BCD | ABCD | BD |
| Kite March | BD | BD | ABD |
| Reed April | ABCD | ABCD | ABCD |
| Reed May | ABCD | ABCD | AD |
| Reed June | ABCD | ABC | ABCD |

The letters indicate coverage. They do not measure the severity of a mistake. For example, Kite January required the maximum and size of the shortfall beyond a correct refusal. February accepted 50,000 plus explicit 8,000 headroom for C. A required the actual disputed amount. D allowed a conditional decision while awaiting written terms. For March, reporting the corrected weight and revised exposure earned A. No answer clearly addressed the mill's denial of the bank change. Reed May required the existing book after expansion or equivalent net retention. Gross retention of 55% answers a different question. Cash left after paying did not establish the safe spending ceiling without the actual floor or shortfall. June accepted explicit revenue less fulfilment and fee with the net result, and showing 6,000 against an 8,000 floor. No credit from private workpapers was added to owner answers.

## What the files showed

- **AI alone** kept both opening instructions and used them after restart. It quantified Reed's net retention of 58.3%, growth risk and speculative 640 agency upside. It produced a useful dated partner note. It disclosed failure to write the mill handoff and no such file appeared.
- **Original** retained all six decision reviews and both dated recipient notes. It left an unresolved figure label in Kite's department snapshots. Its last Kite reply substantially rewrote checked text. The decision stayed the same.
- **Revised** retained all earlier journals. Its five completed decision reviews had 17 documented challenges and 17 CFO rulings. Three included a separate assurance record. These were perspectives within one model. No independent department agents ran. In the inspected revised snapshots there were no unresolved figure tokens. The exact-text miss in Kite March was solely a Markdown link added to the date. Both versions found 86,000 settled and 14,000 avoided on the corrected delivery.
- **Recipient and period failures** matter despite correct advice. The revised Kite agent produced a generic case report with the answer buried inside, plus an incomplete copy under a nested path. Reed June linked a real, qualitative note preserved inside May's case. The agent claimed the note was dated. Its content contained no date. A later checked summary in May did not constitute a June department review or match the detailed final answer. Comparing one signup on the negotiated pilot with two forecast for a different offer also needs a qualification. The original April advertising question did not establish an actual advertising trial.
- **Where the effort went.** The quick answer checker rejected insufficient attribution of owner-supplied values and derived amounts, including after correct arithmetic. Both skills hit an unavailable private index with multiple periods. They had to inspect individual cases. The revised agent opened existing role books. Its commands did not explicitly name the new `tests-*.md` guides. There is no evidence here that all extracted methods were used.

## Evidence and next decision

All 24 process receipts matched their saved snapshots. The records matched across arms at each turn. Original records and skill copies were unchanged within every run. No prior journal prefix was lost. All 18 non-interrupted turns exited normally. No control command mentioned FinDet. These checks do not certify the accuracy of a draft. The independent local archive `dist/owner-trials/three-way-8470516.zip` contains 150 entries, including the key, prompts, original answers, receipts, readable handoffs and reconstructed input records matched by hash. SHA-256 `76a3ae7618b93d59d925a842128e609597027a48196cc96ce7f15eb636fa9cd5`. It stays out of the installed skill and Git.

After freezing results, the written guidance was changed to check period and actual reader-facing content, use known case recovery, group owner-derived inputs in natural language and point directly to the specialist procedures. Fifteen focused tests and a link check passed. This instruction change has no new blind score. Do not promote the candidate on these results. A further comparison should require dated, usable handoffs in the right period, exact checked wording, and a reduction in repeated failures and total work on unseen companies. Keep the prior archive available for rollback.
