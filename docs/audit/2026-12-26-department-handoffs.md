# Do the department handoffs survive a restart?

The [capability comparison](../DEPARTMENT-CAPABILITIES.md) distinguishes the original managed controls from what a standalone agent can do. The test below checks natural use. It is separate from the deterministic workpaper and 14-role tests.

## Independent founder comparison

A fresh synthetic printer, Beacon Print, faced a November press decision. The only first-month records were a closing cash and payroll line, a sales ledger, three bank entries and an expense note. The founder set a minimum cash reserve, asked about a £2,200 press and invited other concerns. The founder explicitly asked to keep who checked what, when and what they found. This tests satisfying that request. It does not prove automatic logging on every unprompted review.

Fresh ephemeral Codex CLI sessions used the same model (`gpt-5.6-sol` at medium reasoning), founder text and cutoff-specific source bytes on Windows. Each arm had its own private directory. Host memory, connected apps, network tools, delegation and external actions were disabled in the matched comparison. The model chose its own analysis and saving tools. December added only a written update and asked for the changed decision, same review and a dated accountant note. A third, read-only session asked for the last check, changes and open items. No future records, scoring keys, competing responses, hints or repairs were supplied. The month-end dates were simulated. The host clock was 26 December.

**November.** All four configurations advised against buying, found the £1,200 reserve shortfall and flagged both unexpected issues. Invoice F17 was marked paid, yet the bank entries netted to £1,400 after £600 came back. Two £950 requests for one signage job exceeded the £1,500 owner limit together. No order, obligation, payment or loss was established. The instructions-only answer inferred a deliberate attempt to bypass approval from the grouping alone. That intent was unsupported.

**December.** The update reported a £600 replacement receipt already reflected in closing cash. After payroll, rent and the proposed press, the balance would be £2,600, or £600 above the floor. The bank export still stopped in November. The standalone distinguished reported clearance from bank verification, retained the signage hold and included a dated accountant note. The unaided agent also reached a useful conditional decision and saved a report and note. The instructions-only agent appended a dated continuation and kept a verification request open.

| Setup | November | December | Status | Total seconds | Input including cache | Output |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| General model | 127 | 208 | 33 | 368 | 621,215 | 17,207 |
| Portable, current instructions | 254 | 267 | 56 | 577 | 1,431,152 | 27,901 |
| Standalone, rc.12 | 207 | 184 | 34 | 425 | 1,326,972 | 19,009 |
| Previous full package, rc.11 | 404 | 504 | 59 | 967 | 3,207,848 | 47,430 |

Seconds are per-process durations summed within each arm, not the parallel batch duration. Reported input includes cached context. Token counts are not price quotes. These single runs cannot establish a ranking. The previous full package also had earlier instructions, so this comparison does not isolate code size. All inputs and package files were checked against the initial inventory on each turn. The read-only turns left working files unchanged.

**Where the earlier full package was stronger.** It retained the business case in its short answer. Demand, capacity benefit, maintenance and payback were missing. The standalone report recorded that evidence gap but the short recommendation stressed bank confirmation and delivered cost. The full run recovered the dated accountant note as unchecked and unsent. It reported no formal open tasks despite listing practical follow-ups, so a task counter alone was insufficient. The older workflow also spent time correcting rejected structured requests, including missing labels for amounts. It did complete.

**Changes after scoring.** The skill now requires the short CFO answer to retain material objections about value as well as funding and to distinguish observed control failures from unproven intent. The team instructions preserve the original analyst findings and separate attempt timestamps from reporting dates. These are subsequent instruction edits. The matched results above belong to rc.12.

**What the standalone actually used.** It checked help for the two calculation tools and used ordinary calculation for the small inputs. The separate regression compared their outputs. The agent used the private writer to record a single review ID with two summaries and two batches of four task results. It did not log a start before the November work. The task records identify the performer as self-review, source locations, findings and dependencies. The second CFO task label included the new period, so the current view still has two distinct CFO labels. The other three tasks used stable names. Compare the full timeline before declaring tasks missing.

**Retrieval.** A fresh session reported the actual save date separately from the simulated cutoff, explained the change from £1,200 short to £600 spare, identified the bank gap and the outstanding owner decision. A separate read-only check on a copy of the final records found F17 across history, selected just the latest treasury task by review and name, and recovered all eight entries. No file changed. Free text in some entries calls the simulated reporting date a review date. Use the machine-recorded UTC save time for the write, and the source cutoff for the decision. Neither establishes an exact calculation time.

## Two analysts and one writer

A separate fresh November-only run requested two read-only analysts on the same sources, enabled host delegation and restricted onward delegation. Its startup hit a missing-thread error. The lead retried, reported receiving both analyses, recorded Books and Operations, Cash and Performance, and its own CFO consolidation, and produced one report with a challenge section. The team reconciled the same three amounts. The lead provided coverage review itself. There was no third independent reviewer or live disagreement to arbitrate.

The host recorded collaboration waits and two subagent hook warnings, but its event export did not identify both worker lifetimes. The record supports an agent-reported two-analyst review. Exact concurrency and independence could not be audited from those events. The review took 304 seconds versus 207 for the single-agent standalone November review. Read-only recall took 36 seconds. The log retained three starts, three completions and the referenced outputs. The fresh reader found all three current results and the original issues. The handoff contains a summary of each analyst's work, not a verified archive of each original return.

## What to keep testing

Keep current managed users on their original journal. Exercise the same company workbook with a source correction invalidating one department's recommendation, contradictory peers and an actual verified outcome. Measure retention of the original returns and whether every material item is revisited without coaching. Never treat a work-log entry as evidence of a payment or motive. Compare skill value with an unaided model on speed as well as owner decisions.

The local unedited text evidence bundle is `dist/owner-trials/beacon-f24f141.zip`, SHA-256 `244f503051b5ce7d04b4c2b102dbf8ce8a58fc81b206337b401b41bd4caa1366`. It contains synthetic records, prompts, answers, selected private text snapshots, command mentions and per-process receipts. No model event streams, databases or trial machinery are distributed in the skill. Standalone archive SHA-256 `481f97b3f42190dcffd12928f96c20083709c0de703114951571e4e67bee16a0` from `f24f141`.

## Short answer check after the comparison

A fresh read-only October investment example at `ef3880a` separated affordability from missing payback evidence. It still suggested attempted evasion without corroboration, omitted the €3,000 margin and gave no practical demand test. The harness also asked the agent to keep its work despite a read-only sandbox. The agent reported the blocked save correctly. No records changed. The next instruction revision includes factual wording for an approval gap, the amount left after the purchase and a test of expected benefits. The earlier matched trial above remains unaltered.

A fresh session at `d7466a0` on the same source bytes and founder question correctly held the purchase, stated the €3,000 headroom, distinguished missing return evidence and required the director’s signature for the combined €12,000 project. It did not imply intent. It asked to verify demand without giving a concrete measurement. The harness removed its conflicting request to save. The read-only response took 36 seconds and left the folder unchanged. The local `dist/owner-trials/mica-d7466a0.zip` includes both answers and the shared evidence. This is a targeted retest, not an independent new scenario.

The final standalone archive `findet-skill-0.0.0-rc.14.zip` has SHA-256 `024ca368d66f3e7db3d8d952b2729d1bd6f4d9beb7d1db129bcb1b1c99d661ff`. Both post-comparison changes were instructional. The last focused rerun passed 24 instruction, package and private record tests. It overlaps with the earlier regression suite.
