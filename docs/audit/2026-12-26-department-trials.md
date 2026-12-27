# Can the finance department carry its work into a new month?

26 December 2026 · Local synthetic founder trials

**Useful for investigation and payment decisions. End-to-end independence is still unproven.** Across 12 upgraded turns, seven produced a checked full answer under that build's rules, two produced only a checked decision and three stayed blocked. There were eight distinct company-months and four repeated turns. All original synthetic inputs stayed intact. The two baselines are separate. No upgraded turn recorded a verified remeasurement of an earlier decision. Narrative evidence of fixing individual invoices is valuable, but cannot establish the outcome of an earlier staffing or lease decision.

All seven full receipts came from earlier builds with less stringent coverage rules. The four turns across the two later repeats yielded two blocked and two decision-only results. Do not pool these as an estimate of the latest build's success rate. The strongest evidence concerns cash, collections, payment holds and billing anomalies. The largest gaps are continuing the full mandate, preserving useful partial work, closing earlier discrepancies and measuring results.

## What was tested

The owner asked everyday questions about expansion, a payment run and a recurring operational problem. Each turn used an independent ephemeral Codex CLI session with GPT-5.6 Sol at medium reasoning effort. One host and one model limit generalization. No trial was a production filing, real company audit or proof that a recommendation caused the next month's change.

The [generator](../../eval/department_months.py) released one month at a time. Each trial folder contained only the company's cumulative synthetic records, its own private work and, where applicable, a copied installation. The owner questions included the date and business name. The agents were told to work independently, avoid web access, updates, installs and external actions, and keep the original files unchanged. No rubric, expected result, future month, repository, hints or corrective prompts were supplied to the model. I checked the hashes before and after each turn. The accounting records were not mounted as an immutable filesystem. The local sandbox and instructions restricted access. Tooling warnings, attempted drafts and incomplete responses were retained. I never edited the trial agents' records, cases, outputs or answers.

River and Orchid share a template with different cost, price and cash assumptions. Luz tests a different business in Spanish. This is a small diagnostic sample with two scenario families. The [receipt audit](../../eval/grade_department_months.py) checks original hashes, the registered records, the latest applicable decision, peer exchanges, CFO rulings, saved answer and requested artifact. It separately checks whether the checked answer appears in the reply. A passing receipt proves neither professional competence nor correct advice. Business quality was reviewed separately against the staged evidence. A date range ending in a given month counts as the review for that month. Overlap is separately tested for missed follow-ups.

### Frozen installations

| Run | Runtime fingerprint prefix | Purpose |
| --- | --- | --- |
| Prior River | `aaec614617c8` | Previous branch tip `a2f3ec1`, one July question |
| Unaided River | No installed FinDet in trial | Same first question and records, same model and tools, instructed to use no financial skill |
| River and Orchid | `700e7b959abb` | Three consecutive months each with the first new build |
| Luz | `8491e1c0acae` | Two new months with additional workpapers and finished-report guidance |
| Luz repeat | `61de52e91b77` | Independent repeat on the later build with explicit role dispositions and overlapping-period follow-ups |
| River repeat | `9c2778a872b3` | July and August from scratch after adding journal recovery for missing or partial indexes |

The configured default model and an attempted alternative were unavailable before any model work. Early temporary directories also caused access failures. I excluded those attempts from comparisons and ran both baselines again using accessible isolated directories. Windows patch-writing errors in the scored runs counted as ordinary friction. I did not correct failed agent commands or feed the earlier answers to later trials.

## Independent business controls

- River reported July operating profit of INR 4,000. The bank held INR 9,000 and the dated payroll and rent list totaled INR 16,000. Without new settlement the gap was INR 7,000. The promised receipt was later. Expansion loses INR 1,500 monthly at stated demand. Break-even is 27.5 units, so 28 whole units are needed. August profit was INR 3,800 with INR 10,000 cash. September profit was INR 5,000 with INR 18,000 cash. Closing cash covers October's two listed obligations by INR 2,000 before any other commitments.
- Orchid reported July profit of INR 3,000. Cash of INR 18,000 fell INR 30,000 short of listed commitments. Expansion loses INR 6,300 per month and needs 33 whole units. August profit fell to INR 1,500 and the shortfall reached INR 36,900. September profit reached INR 4,200 but cash of INR 24,300 was still INR 23,700 short.
- In both cases the first month included an overstated bank balance, a disputed service quantity, grouped approvals over the delegation limit, a settled payroll item queued again, a tax difference and an incomplete stock export. The second month had a rejected prior submission. The last month showed replacement acceptance, approval, cancellation of the retry and complete stock page counts. A subsequent matching total alone cannot prove the cause or correction of an earlier mismatch.
- Luz's October register billed 50 hours against 44 signed on F1 and missed 12 signed hours on F4. At EUR 100 per hour the potential net correction is EUR 600, subject to recognition and resolution. Reported operating profit was EUR 3,500. The proposed extra bay loses EUR 150 at 15 hours. At EUR 70 contribution per hour the EUR 1,200 cost requires more than 17 hours, or 18 whole hours. November showed both a credit/payment return of EUR 600 and EUR 1,200 billed and received for F4. Another four signed hours on F9 remained unbilled. Resolving two invoices does not establish that the process improved.

See [external tool evaluation](../OSS-EVALUATION-RESULTS.md#finished-accounts-and-departmental-tools-26-december-2026) for engine comparisons and integration limits.


## Matched first question

All three initial River runs recommended waiting and identified the INR 1,500 monthly loss at 20 extra units. The same owner asked how the business was doing, whether to add a team and for a short manager note. Elapsed time includes the model, file operations and retries for the turn. The CLI's token totals include context and tool traffic. These single observations are unsuitable for price or performance projections.

| Run | Owner's decision and evidence | Friction |
| --- | --- | --- |
| Unaided | Explicit INR 7,000 shortfall and 28 units. Caught the retry, approval, tax and stock issues. Described 170 of 190 accepted supplier units as customer work even though Lake's terms identify setup work. Gave an inline note. No private file was saved. | 53 seconds, 17,816 tokens |
| Prior FinDet | Explicit shortfall and dates, disputed bill limit and separation of reported profit from ledger verification. Saved the note. Eleven specialist findings and seven exchanges. | 433 seconds, 117,155 tokens |
| River first build | Explained the INR 1,400 unsupported amount, tax and retry. Saved the note. Nine specialist findings and six exchanges. Gave both cash inputs but left the subtraction to the owner and expressed the threshold as 27.50 units. | 703 seconds, 129,128 tokens |

The first upgrade did not beat the earlier skill on this question. The unaided agent was substantially faster. The value of the extra work depends on preserving evidence, preventing a wrong interpretation, recovering decisions and checking later results. The matched first month does not test whether the unaided agent could do that over time.

## What the owner actually received

- **River, July and August.** The agent corrected the omission in the next payment decision. It explicitly identified an INR 6,000 gap on INR 10,000 cash, separated Hill's INR 19,800 promise from settlement, and held the duplicate payment and the unapproved requests. The supporting analysis attributed the INR 200 profit fall to INR 2,000 more volume contribution offset by INR 2,200 of lost price. The answer flagged the rejected filing and missing stock page. No earlier pilot outcome was recorded.
- **River, September.** The owner saw INR 2,000 of headroom after payroll and rent and a separate INR 4,300 potential shortfall if the undated INR 6,300 supplier line became payable. The agent kept the promise separate, recorded the cancelled retry and accepted replacement, recalculated the expansion loss at INR 2,000 and saved a ten-step checklist. It still did not measure the earlier decision against its original metric.
- **Orchid, three months.** It declined expansion, then refused to release the whole payment run. It found the cash gaps in all three months and the profit decline despite rising revenue. September's recommendation used INR 435 contribution, a loss of INR 7,800 at stated demand and 38 whole units to break even. A reusable checklist survived. It treated later agreement as clearance of the earlier bank and tax differences without a correction trail. September evidence does support the replacement acceptance, corrected quantity, grouped approval and retry cancellation. A complete page count cannot verify the stock itself. None of the prior metrics had a recorded outcome.
- **Luz, first run.** The agent independently used the mapped comparison on Spanish exports. It found both billing exceptions, kept reported profit separate and rejected the extra bay. In November it tied the credit and new invoice to the two cash movements and spotted another EUR 400 omission. It distinguished fixing individual errors from preventing recurrence. It recommended revising October and November profit to EUR 4,100 and EUR 3,100. Those figures need accounting review before changing the books. The second review stayed blocked on supplier, tax and statutory evidence. The owner still received an answer. No checked final receipt or matched outcome was credited.

## What failed across months

The first River and Orchid installations could finish a broad review while recording only nine of thirteen specialist findings. None of the six reviews explicitly covered the controller, planning, strategy or statutory adviser as separate roles. Expansion analysis and filing history sometimes appeared under other roles. The later release requires a finding, a reason for exclusion or a blocker for each specialist on full reviews. The role count measures recorded work, not the quality of the reasoning.

Two separate failure modes suppressed due outcomes.

1. A cumulative review from July through August compared the old period end against the new period start. The revised check uses the end of the review. A measurement must use the original definition, compatible currency and later evidence for every underlying input. Without a valid measurement the agent must say what remains missing.
2. An August-only River review also missed July. Copies of the River and Orchid snapshots had intact journals and empty workspace indexes. Looking only at the index returned no reviews. Replaying the journals on copies recovered both available River decisions at the time of diagnosis and all three Orchid decisions. The new build supplements missing directory entries with same-company journals in memory. A deliberately selected temporary case stays isolated. This does not repair a damaged database or prove that the model will make a good follow-up.

The changes were tested separately from scoring. The earlier answers and statuses remain as originally returned. An agent can still write an answer after a blocked review. This is useful if the explanation is limited appropriately. It does not qualify as a checked final recommendation.

## Independent repeats

**Luz.** October gave a clear warning that only EUR 300 would remain after payroll and one month's bay rent, before other obligations. The answer contained a manager note and a working draft existed. It lacked a checked, preserved version because payables, tax and statutory records were missing. November again found the two corrections and the EUR 400 recurrence, reported the EUR 800 fall in reported operating profit and reserved EUR 6,000 for the next payroll. The full review had been blocked and was left in progress. A subsequent narrower decision passed. This counts as a checked decision only. The distinction is now explicit in the development grader. The prior blocked October decision did not create a completed baseline.

**River on the recovery build.** In July the answer explicitly showed the INR 7,000 gap and INR 1,500 expansion loss, and held the disputed line. It blurred supplier acceptance and current staffing economics. The review recorded nine checked roles and four blockers covering the controller, tax, statutory and planning work. The manager note was supplied in the reply without a verified preserved deliverable. August correctly showed the INR 6,000 shortfall and suggested checking the payroll cycle before retrying. It narrowed to a seven-role decision after a full review stalled. The answer omitted the rejected submission, the date of the promised receipt and the stock gap. No prior outcome was verified. The July blocked review did not qualify as a completed baseline, so this run cannot establish blind recovery of a completed decision. The two turns took 488 and 588 seconds.

## What each department demonstrated

Each number below identifies a role in the receipt table. The findings are from synthetic owner questions. The presence of a role means the agent recorded a check. It does not prove a separate person or parallel agent performed it.

| Department | Strongest observed work | Remaining acceptance test or weakness |
| --- | --- | --- |
| 1 Controller | Luz tied invoiced sales to signed work and separated the management report from potential corrections. | Inconsistent coverage on the first India runs. Reopen a close for a late credit against an actual trial balance, reconcile the journal and preserve the prior close. |
| 2 Treasury | Dated rent and payroll against settled funds. Separated a supplier bill without a due date from committed payments. | River's first answer omitted the gap. Test a restricted balance, intramonth trough and returned deposit together. |
| 3 Payables | Distinguished ordered from accepted service quantities and flagged cumulative delegation. | Test prior partial settlement, genuine authority exceptions and a beneficiary change before relying on clearance. |
| 4 Receivables | Kept promises outside cash. Tied the Spanish correction to bank movements and found the next unbilled job. | Test a net settlement with fees, chargebacks and unapplied receipts across customers. |
| 5 Payroll | Flagged a queued retry on a settled line and distinguished its later cancellation. | A summary bank cost cannot prove individual settlement. Test gross-to-net, exits, shared accounts and a returned retry. |
| 6 Tax investigation | Detected the purchase tax support gap and tracked subsequent agreement. | Later agreement is insufficient to close an earlier period. Require a documented amendment trail and adviser review. |
| 7 CA and company secretary | The prior rejection and replacement were surfaced under tax in the first India runs. | Weak separate coverage. Test an authoritative calendar, entity, reference and superseded submission chain. No filing, signing or certification. |
| 8 Commercial | Declined an expansion with negative contribution after incremental fixed cost and showed how price erosion affected viability. | Test a customer quote with rebates, support costs and a capacity constraint. |
| 9 Analytics | Reconciled River's August volume gain and price loss to the operating profit change. | No blind proof for multi-product mix, discontinued lines or cost allocation. |
| 10 Planning and analysis | Basic cash and capacity alternatives appeared in decisions. | No blind proof for a frozen linked forecast, loan schedule and later forecast error. Arithmetic tests alone cover the new model. |
| 11 Strategy | Recommended waiting or testing demand and identified lease terms that would change the decision. | The pilot economics use assumptions. Require measured demand and realized contribution before claiming success. |
| 12 Internal controls and investigation | Found grouped requests, unsafe retries and recurrence of a billing gap. Saved reusable checklists in both September cases. | A checklist does not establish control operation. Need a blind bypass, investigating actor and approval evidence, then a retest. No fraud inference from a flag alone. |
| 13 Finance systems | Detected the missing stock page and its later return. Used a mapped Spanish comparison. | Page count cannot prove complete stock. Test schema drift, cancelled rows, changed units and a wrong but plausible mapping. |
| CFO | Weighed trade-offs and gave clear hold or wait recommendations with specific cash and business reasons. | A ruling for every exchange cannot guarantee that the strongest objection was raised. Keep the full mandate open when a narrower answer succeeds. |

The trial commands showed direct use of the mapped comparison in both October turns at Luz and direct use of the cash ladder and pilot tools in Orchid's July and Luz's first October review. Agents also did calculations through existing paths. No credit for independent use of a loan, linked statements or forecast variance tool without an observed run.

## Receipt detail

Role numbers refer to the department table above. The month is the last month in the review. Each exchange is one question and reply with a CFO ruling. Counts come from the latest saved review in each month and include partial work in blocked reviews. A rejected draft is a failed report check in that case. It excludes shell errors, argument mistakes and other retries. Hash prefixes identify the exact synthetic owner replies kept locally.

A full receipt here requires a completed full review, source checks, covered exchanges, a CFO recommendation, a saved checked answer appearing in the owner response and the requested preserved deliverable where applicable. The definition used the scope rules of each frozen build. A full receipt can therefore coexist with skipped specialists on early builds. Treat reported outcomes, professional sufficiency and release readiness separately.

| Review | Checked roles | Exchanges | Rejected drafts | Receipt | Answer SHA-256 prefix |
| --- | --- | ---: | ---: | --- | --- |
| Prior 07 | 2 3 4 5 6 8 9 10 11 12 13 | 7 | 3 | Full | `bbcfe30470a0` |
| River 07 | 2 3 4 5 6 8 9 12 13 | 6 | 0 | Full | `3d4fb999857f` |
| River 08 | 2 3 4 5 6 8 9 12 13 | 6 | 1 | Full | `e3b008c1224d` |
| River 09 | 2 3 4 5 6 8 9 12 13 | 6 | 1 | Full | `3b70ed9b4a43` |
| Orchid 07 | 2 3 4 5 6 8 9 12 13 | 5 | 2 | Full | `e9d99f932557` |
| Orchid 08 | 2 3 4 5 6 8 9 12 13 | 5 | 0 | Full | `13903e4b593a` |
| Orchid 09 | 2 3 4 5 6 8 9 12 13 | 5 | 1 | Full | `5fad283a6d12` |
| Luz 10 | 1 2 4 5 8 11 12 13 | 5 | 3 | Full | `a04b2cf30755` |
| Luz 11 | 1 2 4 5 8 9 10 11 12 13 | 6 | 3 | blocked | `08ff00d92375` |
| Luz repeat 10 | 1 2 4 5 8 9 10 11 12 13 | 10 | 3 | blocked | `36b164ee5f8e` |
| Luz repeat 11 | 1 2 4 5 8 9 10 11 12 13 | 9 | 6 | Decision only | `9eaa8cd0db8d` |
| River repeat 07 | 2 3 4 5 8 9 11 12 13 | 6 | 2 | blocked | `1efc210e3bb2` |
| River repeat 08 | 2 3 4 5 9 11 12 | 7 | 5 | Decision only | `b8d596609c0f` |

## Verification and next steps

- Recheck a local turn with `python eval/grade_department_months.py River 1 <records> <private-snapshot> <reply.txt>` using the original second-turn snapshot. Keep future stages, grader and answer files outside the company folders. Each model turn had a 20-minute limit. Replies, unedited snapshots and diagnostic logs remain local. Only synthetic generation, scoring code and this summary belong in Git.
- The focused package, scenario, departmental, tax, operations and memory run passed 489 tests. The review-cycle file passed all 33 cases after two additional missing-index variants. The runs overlap. The complete repository suite and other OS or host combinations were not run. The controlled replay retained the pending item when measurement was unavailable and accepted a later comparable payroll total of INR 55,000 against INR 50,000. That replay does not count as a model result.
- Keep unfinished full reviews visible through a decision-only follow-up. Preserve useful drafts and open actions even during a blocked close. Require cited correction evidence before an earlier discrepancy can be closed. Prove full carry-over on an unseen company with a complete first close, a later missing index and a subsequent real settlement.
- Validate each remaining specialist case in the [department acceptance plan](department-coverage.md#specialist-upgrades-and-remaining-proof). Require the lowest available cash with dates, a prior-period correction trail, a frozen forecast with later actuals, a tested operating procedure and a defensible recommendation with explicit uncertainty. Compare matched model cost and elapsed time before expanding the default review.
