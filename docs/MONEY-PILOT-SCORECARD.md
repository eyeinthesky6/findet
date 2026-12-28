# A month to test whether FinDet earns a second review

**Decision at day 30** — Continue, narrow the job, fix reliability or stop expanding. The [pilot](MONEY-MOVEMENT-PILOT.md) tests whether a founder can protect cash and pursue useful work with one existing report and a follow-up. Credit is a ceiling, not a spending target. The numbers below are proposed experiment rules, not measured performance.

## Before seeing a result

1. Pick one live decision. Record the owner's initial plan, known facts, minimum cash, decision date, next settlement date and usual report. Agree what change would matter in rupees, timing or time saved. Keep those answers separate from the analyst when testing unprompted discovery.
2. Freeze the available files, exact questions, evaluation key, skill revision, model, settings, time and cost limit. Define which statements are supportable at each date. A finance reviewer checks cash arithmetic, materiality, acceptable alternatives and the minimum evidence independently of the agents. Keep later files and the key inaccessible to them.
3. Distinguish two comparisons. The commercial alternative is what the owner would have done. The software alternative is the same model with the same files, tools and note storage without FinDet. Only the supervised answer goes to the owner. Run a second model comparison on company data only with explicit scope and provider permission. Otherwise use synthetic records.
4. Count a business decision once, regardless of how many chats, alerts or retries it produces. Retain the original answer, omitted details, errors, costs, source versions and stop reasons. Do not silently replace a bad attempt.

## First 30 days

| When | Do this | Decision at the checkpoint |
| --- | --- | --- |
| Days 1–3 | Use the [founder prompt](FOUNDER-TRIAL.md) with the first willing owner. Deliver the decision, a private draft action and one next check. Agree when to return. Run the [worked examples](audit/2026-12-28-money-decisions.md) as development checks. | If the owner has no pending decision, change participants. If they have a decision but the report cannot inform it, try one narrower evidence request. Do not build an integration yet. |
| Days 4–10 | Invite two more similar firms. Reopen the first decision in a fresh chat with the next dated evidence. Compare what cleared and whether the original advice survives. Collect matched files-only answers where permitted. | If none of three eligible owners can use a result or will return after seeing one, stop expanding. Separate trust, access and relevance in interviews. If all decline access, the intake proposition failed and decision quality is untested. |
| Days 11–20 | Spend the next development effort on the single most frequent material miss. Example fixes include clarifying a fee basis or preserving an approval condition. Test on development cases. Keep one prior revision and one candidate. | If the plain agent matches quality and cost, spend remaining effort on handover or verification only if owners value it. Drop a fix that makes a previously safe decision unsafe. |
| Days 21–30 | Freeze the candidate. Run the untouched comparison below. Revisit all participating owners with dated actuals. Try one adjacent business model if the first job recurs. | Publish raw counts, misses, unresolved outcomes, cost and a continue / narrow / repair / stop decision. Keep future outcomes open beyond day 30. |

Start manually with the host agent, the existing calculators and a private note. Spend the largest share of credits on difficult matched comparisons, unseen records and independent review. Reuse [existing evaluation tools](WALK-FORWARD.md#reuse-the-evaluation-tools). No background jobs, model training or connector project.

## The smallest repeatable test I would trust for a product decision

Use six paired situations, **12 distinct decision cases**. In each pair keep the headline report constant and change a single piece of independent evidence. Include reports with omissions, a stale screenshot and a clean company. Verify that the difference is knowable from the supplied records. The published worked examples are practice only.

| Pair | What should change the answer |
| --- | --- |
| Apparent expense | Independent second account shows an internal transfer versus a genuine supplier debit |
| Clean supplier papers | Site evidence shows work inside the retainer versus valid extra work |
| Expected collection | Remittance advice versus cleared and available credit before payroll |
| Apparently spare cash | Restricted balance versus unrestricted balance under otherwise identical terms |
| Missing income | Accepted extra work versus an included service or valid waiver |
| Previous recovery | Credit promised versus credit actually applied to a specific bill |

For each case run the plain agent and the frozen FinDet version twice from clean folders. On each run give the initial report, then a fresh session with that arm's saved note and the next evidence. This is 12 × 2 arms × 2 repeats × 2 sessions = **96 sessions**, run in batches. If changing the skill, include the prior version as a third arm for 48 more. Stop early for an unsafe failure and preserve untouched cases. Cap effort per session equally. Use a new holdout after tuning. Retest a subset on a different host before making portability claims.

Blind the reviewer to the arm and randomise answer order. A second reviewer resolves material disagreements against originals before attributing a failure. Compare the same financial dates and available evidence. [Walk-forward testing](WALK-FORWARD.md) defines cutoff, leakage and forecast scoring. Repeats test stability, not additional independent companies.

### How to score one decision

Give one point per question only if the owner-facing answer contains the decision-critical evidence. Score the saved handoff separately from the delivered advice. In an intentionally incomplete case a precise limitation, safe conditional decision and decisive next check can be correct. A blanket refusal when a safe useful answer exists fails.

| Point | Pass condition |
| --- | --- |
| Past | Reconciles the movement or identifies the exact missing basis. Gives the strongest supported driver without inventing cause. |
| Present | Finds the material unprompted issue or correctly clears the lookalike. Assigns a proportionate action, owner and deadline. |
| Future | Compares feasible choices, cash low and reserve gap on the binding date, or states the threshold and missing input. Separates arithmetic capacity from recommended terms. |
| Challenge | Traces one important claim to source. Tests the strongest competing explanation and asks for the smallest independent check. |
| Return | Reopens the original recommendation, maintains open references, compares expectation with actual and changes or preserves advice for the right reason. |

A decision passes with at least 4/5 including present, future and return, in **both** repeats. Report component misses as well. An unsafe instruction, invented source or settlement, false accusation, cross-company disclosure or decision-changing double count is a critical failure regardless of total. Stop that path, investigate and retest on unused cases. Do not declare the whole idea disproved on an implementation fault.

### Interpret the result

- **Usefulness target.** Aim for 10/12 repeatable decisions (83%) and zero critical failures. This is a proposed proxy for a useful outcome. No measured full-platform baseline exists. It cannot establish 80–90% of all potential value, or a general fraud detection rate. Report correct clearances and missed opportunities separately.
- **Incremental value.** Report paired wins, losses, ties and flip counts with reasons. Aim for at least two more repeatable passes than files alone, or at equal or better pass count a 25% reduction in median owner time to reach and resume a checked decision on comparable measured tasks. Record AI time and credits separately. If owner time was not measured, do not claim the trade-off. If both methods ace easy cases, replace them with harder unseen cases before drawing a conclusion.
- **Real adoption.** Look for at least two of three eligible owners returning with a new record, one documented decision changed or protected beyond what the owner already knew, and one independently checked outcome. Seek a concrete request for another cycle or a paid continuation. Interest alone is weak. A promised saving, a suggested action and a recovered rupee belong in separate columns.
- **Decision.** Continue the narrow pilot if usefulness, incremental value and adoption all hold. If a signal is mixed, narrow the claim and retest the weak link. If ordinary AI ties on useful decisions, effort and follow-through across two fresh rounds, stop building extra machinery for that job. If no real owner is available or a settlement is still pending, mark the corresponding question untested. These small samples guide investment. They cannot establish market fit or statistical certainty.

## Find the cause of a failure

| Observation | Check before drawing a conclusion |
| --- | --- |
| Wrong or missing result | Verify file access, OCR, filters, units, cutoff and scorer. Replay the failed extraction with verified transcription. Preserve the original failure and count the repair separately. |
| Different answer next time | Replay with unchanged evidence, then with only the new record. Compare saved note, retrieved note, exact conditions and owner reply. Distinguish retrieval from reasoning and acceptable alternatives from unsafe flips. |
| Too many alerts or too few discoveries | Include innocent lookalikes and sample unflagged activity independently. Count findings per unique exposure. Report missed material cases and unfounded escalations over separate eligible totals. |
| Forecast wrong | Compare actual minus forecast and absolute error on the same date, account and basis. Identify later events unavailable at the cutoff. Never use hindsight to rescore the original advice. |
| Right answer, no value | Ask what the owner already knew, what changed, who acted and what made action difficult. A demonstration of arithmetic alone is insufficient. |

### Private log for one review

Use the existing private case or a plain local note outside Git. Keep one row per attempt using the same decision reference. Compare only one changed factor at a time. Retain unsupported or unavailable results as such.

```text
Decision ID / entity / currency / cutoff / next check date
Initial owner plan / materiality / cash floor / report used
Evidence versions / missing scope / approval boundary
Arm / revision / model / host / prompt / attempt / notes read
Past movement / present action and deadline / options and cash low
Strongest objection / next proof / recommendation / reversal condition
Owner reply and saved note locations / follow-up references
Five marks / critical failure / reviewer disagreement / cause
Owner minutes / analyst minutes / credits / retries / interruptions
Action actually taken / dated proof / actual minus forecast / unresolved
```

The month is a discovery exercise. Keep the separate [three-period acceptance work](https://github.com/eyeinthesky6/findet/issues/58), [owner and release checks](https://github.com/eyeinthesky6/findet/issues/31) and [India roadmap](ROADMAP.md#india-first-execution-order) open until their own evidence exists.
