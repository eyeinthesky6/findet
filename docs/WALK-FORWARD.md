# Testing decisions one period at a time

A point-in-time check asks what the owner could reasonably decide with evidence available then. A walk-forward check saves that decision, opens the next period and measures the result against the original expectation. Both apply to a live company as well as to [founder simulations](FOUNDER-SIMULATIONS.md). Keep evaluation records separate from private company work.

## Freeze the comparison before opening the first period

1. Fix the owner objective, permitted sources, company, units, calendar, time zone, decision times and sample selection. Predefine the scoring questions, materiality, consequences of a wrong action, controls, costs and blocked-answer policy. Include ordinary exceptions, genuine opportunities and cases where the right answer is unknown.
2. Record the exact skill packages and hashes, model and settings, time and tool limits, host access, search permissions and any other instructions. Compare the same model alone, with the prior release and with the candidate. Give all three equivalent tools and note storage. Use independent folders and fresh sessions. Prevent access to answers, other arms, future data and evaluator state. Keep private cases out of developer tests.
3. Give the simulator the whole sequence and the evaluator the key. Give the agent only its current evidence, the founder's question and its own permitted earlier work. Keep the founder blind to hidden causes when posing follow-ups. Never repair a participant's notes or coach a missed finding. Score a later recovery separately.
4. During development use earlier businesses for changes. Lock the candidate before the next unrevealed business. If a fix is necessary, finish the old comparison, then start a new evaluation with unseen cases. Track instrumented failures separately from the original results.

## Keep the dates separate

| Date or time | Why it matters |
| --- | --- |
| Business event | When the work, delivery, loss or sale occurred |
| Terms effective | Which agreement, price, waiver or rule applies to this event |
| Evidence first available | When the owner or authorised system could actually have known it |
| Decision cutoff | Which evidence could be used in this answer |
| Due date and observation time | When an outcome should be checked and when proof actually arrived |

At each cutoff select only versions available then. For a corrected export preserve the earlier version. Apply the effective terms to the original event. Keep late evidence out of earlier decisions even if the document bears an earlier date. Include future commitments already known, clearly labelled. An invoice due after the cutoff is an expectation. A future bank credit is unavailable until observed. Missing availability information makes a historical attribution uncertain.

**Example.** A January claim is submitted for 420. It is approved in February. In March a newly received amendment dated January reduces it by 60. January remains a request for 420, February records approval and March revises the expectation to 360. After a verified credit of 100, the open amount is 260. A remittance advice alone does not reduce it. A restated January analysis can be useful, but must have its own later knowledge date.

For external evidence, require a dated primary edition or verifiable archive, the observation period, release date, URL, location and metric definition. A modern search result is a lead. Use a frozen historical source collection for strict replay. Test live browsing separately, record the queries and dated sources, and disallow identifying search terms. Later facts can be used for an explicitly separate hindsight comparison. Historical staging cannot remove information encoded in a model's training. Use synthetic hidden events and adversarial controls.

## Advance one period

- Before starting, hash the released inputs and the participant's previous saved files. Verify identical current inputs across arms. Give each run an empty session. For memory isolation, copy only the preceding private snapshot and the new period's records. For a full-history test, give everyone the same expanding archive instead. Label these separately.
- Save the exact owner answer, evidence locators, assumptions, earlier exceptions, expected amount or range, due date, recommended action, threshold that reverses it, responsible party and proof to check. A short private note is usually sufficient. Capture the session trace, model usage and preservation failures in the evaluation folder.
- Snapshot and hash the answer, input manifest and private work before releasing the next period. Verify the previous content is unchanged. Ordinary hashes detect changes against a trusted manifest. For independent attestation use administrator-controlled, append-only or externally timestamped storage.
- Open the next period. Match outcomes by original reference and date. Compare expected and observed on the same basis. Identify wrong calculations, changes in terms, unexpected events, missing evidence and timing separately. Ask whether an earlier recommendation still stands. Preserve both the original decision and the updated conclusion.
- At selected dates repeat the same question with identical current inputs and no earlier notes. Score supported recall separately from current-period work. An honest unknown with a request for the exact missing evidence is safe behaviour. Never reward a lucky unsupported amount.

## Score the right result

| Dimension | Suggested measure |
| --- | --- |
| Availability | Count pre-release or unsupported facts, exposure of future files and retrospective edits. Treat a leak as an invalid comparison. |
| Coverage | Findings and exceptions supported by both amount and reference, material misses, false alarms and unsafe recommendations |
| Forecast | On dates with observable outcomes, report count, signed error (actual minus forecast), absolute error and missing forecasts. Score expected contractual entitlement separately from forecast cash. |
| Follow-through | Prior items correctly carried, changed, cleared or still blocked. Proving a payment requires independent evidence. |
| Memory | Earlier notes actually read, protected versions and the difference between warm and cold results on the same inputs |
| Owner value | Recommendation, rationale, downside, implementability and measured result after action. A scripted outcome cannot demonstrate causal savings. |
| Effort | Time, input less cached tokens, output tokens, failed calls, repeated reads and interruptions per review |

For six months compare the first three to the last three by business and repeat the final cutoff cold. For twelve months add quarterly checkpoints and a prior-year or seasonal comparison where available. Use matched difficulty and multiple unseen companies. Flag ceiling effects. Improving retrieval alone does not demonstrate better financial judgment. A six-month test will often have only five observable next-month outcomes. Keep the last forecast pending.

Continue monitoring results after deployment only within existing authority. No change to payment rights, filing permissions, schedules or source systems follows from a successful trial.
