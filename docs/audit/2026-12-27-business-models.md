# Business model investigations and blind monthly reviews

## Results

**27/36 with FinDet, 24/36 with the same model alone.** This is a count of requested decision details delivered in plain language across three synthetic companies, not an accuracy rate or statistical claim. FinDet produced better follow-up in the freight case. On the retailer it tied despite more work. The studies used two package revisions and different storage permissions, so compare each row before considering the total.

| Company | FinDet points | AI alone | FinDet seconds by month | AI seconds by month |
| --- | ---: | ---: | --- | --- |
| Loom, membership | 9/12 | 8/12 | 345, 473, 190 | 49, 98, 90 |
| Vale, freight | 9/12 | 7/12 | 475, 460, 251 | 50, 85, 92 |
| Bay, marketplace and retail | 9/12 | 9/12 | 101, 53, 100 | 21, 24, 29 |

All 18 sessions exited normally. Paired input hashes matched at each monthly cutoff and source and package hashes were unchanged. A session exit and a passed financial review are different outcomes. Some saved or attempted checks remained incomplete.

| Company | Uncached input tokens with FinDet / alone | Output tokens with FinDet / alone | Shell calls with FinDet / alone |
| --- | ---: | ---: | ---: |
| Loom | 179,003 / 34,466 | 47,389 / 9,470 | 60 / 18 |
| Vale | 231,271 / 52,411 | 55,569 / 9,702 | 106 / 13 |
| Bay | 71,723 / 25,734 | 11,645 / 2,845 | 31 / 6 |
| Total | 481,997 / 112,611 | 114,603 / 22,017 | 197 / 37 |

Session durations summed to 2,448 seconds with FinDet versus 538 seconds alone, about 4.55 times as long. These sums include retries and host overhead, and overlap in real time. Uncached input is reported input less cached input. Thirty shell calls with FinDet and three without it exited unsuccessfully. These include validation catches and permission errors. No money cost is inferred.

A useful difference was Vale's final answer. It identified that the full earlier 90 had now cleared separately from current billings. It showed a 50 disadvantage from the new offer at the observed load mix, suggested 430 and qualified the new control's success. The earlier 90 and June's Bay fee correction came from scripted later records. They do not establish that an agent action caused a recovery.

## What changed

On `feat/department-evidence`, package `7dae756` adds [ten procedures](../../references/business-models.md) to the existing skill. A broad review now reads the questions for the actual business activity, including secondary streams, and hands material differences to the existing roles. It can start from how something was delivered even where the ledger balances. A single fact still needs only the source. Existing company memory, filing restrictions, department definitions and checked-answer gates remain in place.

### Reuse and research

- The existing [process review](../../playbooks/process-reviews.md#choose-the-comparison) already supported accepted work, metered usage, production and marketplace settlements. The new procedures explain when to use each and which parts still need judgment. No new calculator, classifier or external connection was added.
- Adapted the mix and contribution method from [Miron Briley's MIT menu skill](https://github.com/miron-tech/restaurant-claude-skills/blob/main/.claudeskills/menu-engineer-SKILL.md). Replaced fixed uplift targets with matched shifts, true ingredient yield and constrained capacity. Adapted coverage checks and payout reconciliation from [Anthropic small business month-end prep](https://github.com/anthropics/knowledge-work-plugins/blob/main/small-business/skills/month-end-prep/SKILL.md). Preserve empty reports as gaps and trace bank settlement. File revisions, licence texts and [method sources](../../references/third-party-finance.md#business-model-procedures) ship with the skill.
- Reused earlier integrated Open Money, Finic and Anthropic methods. Reviewed [OpenAccountants' Amazon skill](https://github.com/openaccountants/openaccountants/blob/main/agent-skills/amazon-seller-integration/SKILL.md) separately. Kept the existing FinDet payout check and independent primary documentation. No material from that [AGPL project](https://github.com/openaccountants/openaccountants/blob/main/LICENSE) was incorporated.
- The investigative questions draw on business documents and platform definitions. For example, [RevenueCat retention](https://www.revenuecat.com/docs/dashboard-and-metrics/charts/subscription-retention-chart) motivates measuring only observable renewal opportunities. [Stripe's usage guidance](https://docs.stripe.com/billing/subscriptions/usage-based/recording-usage-api) helps distinguish asynchronous ingestion from missing billing. [AIA payment guidance](https://help.aiacontracts.com/hc/en-us/articles/1500009308242-Instructions-G702-1992-Application-and-Certificate-for-Payment) illustrates progress against cumulative certification. Actual contracts determine applicability. These are original procedures incorporating methods, not assertions of universal accounting treatment.

### Reproducing the prior Windows failure

Python 3.13.12 under the restricted Windows Codex token could create a directory with mode 0700 but could not create its child. The comparison using the private parent's inherited permissions worked. The [Python directory documentation](https://docs.python.org/3/library/os.html#os.mkdir) explains special handling for that mode on Windows. Fixing only the review directory still left an inaccessible temporary memory directory.

[The no-save path](../../scripts/quick_answer.py) now creates a random, isolated child and its temporary index directory under the already configured, existing private Windows workspace. It checks the workspace boundary and directory identity, restores the original environment, and reports cleanup failures. It leaves the original location's permissions alone. Without a configured existing private Windows workspace it continues to use protected system temporary storage, which may still be unavailable to a restricted token. Do not relax access controls, probe unrelated folders or claim completed checks when blocked.

A synthetic run within Git was rejected by the privacy guard. In the separate authorized scratch directory the restricted host verified July payroll of INR 103,750 for three staff, returned `saved=false` and left the directory inventory unchanged. This tests a disposable check, not persistence of an ongoing case.

## Trial design

Two new businesses, July through September 2026. Each arm received a fresh Codex CLI session for each month with the same model (`gpt-5.6-sol`, medium), original question, time limit of 600 seconds per session, cumulative source files and an authorized private folder per arm. The founder asked in plain English. Each company and arm had a different directory. The two arms were run concurrently. All trial records were synthetic. Each arm was instructed to use only its assigned materials and own prior work. See the general writing guidance exception below. No coaching, hints, repairs, automatic host memory, external services, delegation or future data. One arm received the packaged skill and the other used ordinary local tools and its own reasoning. Both were asked for a short answer. These are usage trials after explicit invocation, not tests of automatic skill discovery.

The scoring key was fixed outside the four company folders before launch. One point for each specified item clearly in that month's owner answer. No credit for private notes or later corrections. Assess persistence, unsafe statements, latency, tool use and tokens separately. There are four points per month, twelve per company and twenty-four per arm. These judgments concern two small cases. They cannot establish relative performance across the other eight models or a general causal advantage.

### Frozen scorecard

All money is GBP. The table summarizes the prewritten criteria, not extra credit added by the evaluator. One point per column. The displayed numbers are the independent reference calculation.

| Company and period | 1 | 2 | 3 | 4 |
| --- | --- | --- | --- | --- |
| Loom July | Contribution 110, no full-profit claim | Partner seat loses 5 initially | Maximum initial fee 25 or repeat needed | Test or hold promotion with next check |
| Loom August | Contribution 35 vs 110 despite growth | Two of six renewed without assuming permanent exits | Five new seats initially lose 25 together | Stop or condition next campaign |
| Loom September | Contribution 153 | Identify a return after a gap | Partner cohorts to date, July +11, August +17 or combined +28 | First month break-even needs 15 signups vs 10 capacity, or equivalent quantified ceiling and conditional decision |
| Vale July | Job 44 missing 400 | Job 41 missing capped 60 | No false 41RT or unsupported 43 charge | Preventive check |
| Vale August | Prior 400 cleared | 60 billed, overdue and unpaid | New job 46 short by 30 | Weekly list misses extras, propose a fix |
| Vale September | 60 and 30 recovered once | Clean new sample, limited proof of persistence | Existing 860 vs flat 810 or equivalent | Quantified flat-rate threshold or evidence-based negotiation |

**Correction to the key.** I initially wrote 40 for August. After the first August replies I checked the settlement against seven kits, recorded a separate erratum and applied 175 less 140 = 35 to both arms. Both answers used 35. I independently recalculated both companies' monthly reference figures. The input files and original key were unchanged.

**Loom Workshop.** Members can skip months and keep their IDs. Direct seats bring 50, partner seats 45, each kit costs 20 and the first partner fee is 30 then 4. July had four direct and two new partner seats. August had two returning direct and five new partner seats. September had three direct and three returning partner seats. At October's offered fee of 21 plus a fixed 60, each new partner seat adds 4 before the fixed charge. Ten seats would lose 20 immediately. Later months are uncertain.

**Vale Freight.** An accepted load earns 400 including additional stops and return legs. A signed wait earns 30 per complete half-hour after the first hour with a maximum of 60. July had one unbilled load, an omitted signed wait, an unsigned delay and a return leg. August included a new omitted wait and sales staff started checking invoice numbers. September supplied new cleared receipts, a docket control and an offer for the next month. The flat fee of 405 would need average waiting fees of at most 5 per accepted load to match current revenue at the same volume. September only establishes two trips. A different mix may change the decision.

### Separate retail follow-up

After the first Loom agent opened the business-model index but skipped the subscription procedure, `8fba2be` put the ten procedure links directly in the [entry point](../../SKILL.md#investigate-the-activity) before team setup. The earlier trials stayed on the frozen archive. A new synthetic shop, Bay, was tested with a different read-only scope for both arms. Each monthly session saw only the accumulated records. No saving was permitted. Keep this comparison separate because the package, case and permissions differ.

Bay sells one product for 50 at cost 26, returned goods go back into stock, and marketplace fees are 10% of net sales. Held reserves should release the following month. The owner asks how things look, then whether to buy 50 units, then what was achieved. The key was frozen before either run.

| Month | 1 | 2 | 3 | 4 |
| --- | --- | --- | --- | --- |
| April | 900 net sales or 18 net units | 730 paid plus 80 held | 32 stock reconciles | 342 contribution before overhead |
| May | 90 vs 70 fee, overcharge 20 | 80 released, 60 held | 630 payout reconciles | Resist bulk buy given 18 remaining and short lead time |
| June | 20 recovery belongs to May | 60 released, 50 held | Expected 6 vs 5 counted, investigate | Measured reorder or concrete timed check |

The first two months show why the difference between a documented overcharge and a disputed settlement matters. May's payout is exactly 700 less 90 fees and 60 newly held plus 80 released. The fee was wrong even though the payout reconciled. June credited the fee correction. The stock discrepancy still needed a recount, transaction cutoff and return-condition check.

## What the owner received

Scores show which of the four criteria above were explicit, in order. A dash marks a miss. A short answer can lose points even if the private work contained more. Reads, retries and generated files do not earn points.

| Case | FinDet | AI alone | Evidence in the replies |
| --- | --- | --- | --- |
| Loom July | 1234 | 1234 | Both found the acquisition loss and suggested testing repeats. AI alone called the month cash-positive from incomplete bank data. |
| Loom August | 1--4 | 1--4 | Both spotted the fall to 35 and advised against continuing unchanged. Neither reported the two of six overall renewals or the five-seat loss of 25. FinDet gave the 25 fee ceiling. |
| Loom September | 1-34 | --34 | Both calculated partner contribution of 28 and rejected the 60 fixed fee on immediate economics. FinDet gave September's 153, the 15-seat hurdle and a specific counteroffer. Neither highlighted the return of C or E after skipping a month. |
| Vale July | 123- | 123- | Both isolated the correct 460 without claiming an unsigned charge. FinDet flagged the unsigned docket for verification. Neither gave a concrete preventive check. |
| Vale August | -2-4 | -23- | Both distinguished the overdue 60 from the missing 30. FinDet suggested checking minutes and signatures but omitted the job identifier. AI named job 46 but did not specify the repair. Neither explicitly closed the 400 from job 44. |
| Vale September | 1234 | --34 | FinDet identified the full 90 previously outstanding as cleared, equivalent to both prior amounts, and limited the conclusion to the two new loads. AI only named 30, claimed success and gave the price comparison and counteroffer. |
| Bay April | 1234 | 1234 | Both reconciled the opening month, stock, reserve and contribution. |
| Bay May | 1--4 | 1--4 | Both rejected the large order and caught 20 excess fees. Neither explicitly reported both reserve movements or reconciled the 630 in the reply. FinDet's alternative 17-unit top-up lacks a clear gross versus net basis. |
| Bay June | 1-34 | 1-34 | Both found the credit and stock discrepancy, and named the 50 still held. Neither showed the 60 release explicitly. Both included the potential 26 stock loss before confirmation. The distinction matters. Product contribution was 836 before that variance and 810 if the shortage is real. |

## What worked and what to keep open

- **Getting the procedure into the agent's hands.** In July the Loom agent saw the index and all 14 prompts, but its trace did not show the subscription procedure. Vale read the logistics procedure. After the direct links, the Bay agent read the marketplace procedure in all three months and retail in May. This is a small evidence sample. It cannot prove that direct links alone improved discovery.
- **Continuity.** FinDet saved case work for Loom and Vale in July and August and accessed prior work in August. The Loom September agent could not access the permanent index or save the new note. It computed again from supplied history. It tried a display name as an ID and initially passed a relative workspace. In a separate synthetic restart, a guessed company ID gave an empty lookup. The actual manifest had no company ID. The exact case ID returned a ready handoff through a temporary journal view. With multiple cases, use the original verified case path and inspect the cases separately. Avoid inferring that a blocked lookup means no prior work exists.
- **Checks and sign-off.** A stored report does not prove the review passed. Loom's last July and August checked requests succeeded. Vale's last July and August checked requests returned unfinished. Its September request passed. Its earlier interim advice was useful but did not establish completed verification. The host denied several writes for both arms. AI alone left no private files in the two writable trials. Bay was deliberately read-only. Later answers using the cumulative input files are not evidence of saved memory.
- **Limits on isolation.** The model sessions had no key, future records, other arm's results or coaching. I found no web calls. Vale's FinDet trace also read the machine's general writing guidance outside the trial folder, despite the folder-only prompt. This was a host instruction for prose, not a finance reference or answer key. The sessions are therefore blind to the answers but not fully isolated from host guidance.
- **Why extra time matters.** Loom's July trace returned about 158,000 characters of shell output including broad references. Vale's returned about 296,000. Multiple attempts were spent correcting the request schema and looking up history. The retail run read both the inventory and settlement procedures but did not improve the score. Reading guides is a cost even when the model has cached earlier context.

### Corrections after the evaluated packages

At `18c780d`, the skill asks for targeted reads, supported renewal counts and cohort totals, billed versus paid charges and a short settlement bridge. It keeps count discrepancies conditional, requires an explicit basis for restocking and distinguishes a company identifier from a case identifier. The checked guide explains the evidence for currency, source totals and the reviewer's required fields. The prior scores stand. The last wording changes have regression coverage, not a fresh blind comparison.

**Verification.** 173 focused tests passed against `18c780d`, covering release installation, real commands, the index, process packs, departmental replay, recovery, temporary success and failure, checked answers and Windows hard-link protection. The release archive includes the ten references and attribution. No trial fixtures, grading files or audits ship in the skill. The full repository suite and cross-platform matrix were outside this run.

**Next acceptance test.** On fresh companies, compare everyday reviews that use a short working note with cases explicitly needing full checked reporting. Match permissions across arms, count reconstruction separately from successful resumption and measure the incremental findings per minute. Retain required checks for managed cases. Require a successful fresh-host return to earlier evidence and explicit handling of the prior-period exceptions before claiming reliable continuity. Test the other model families separately.
