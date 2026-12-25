# Can the finance department carry its work into a new month?

26 December 2026 · Local synthetic founder trials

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
