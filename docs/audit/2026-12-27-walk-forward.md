# Six months of independent finance reviews

**The shorter skill saved 14% of session time and 20% of uncached input against previous FinDet. All three approaches delivered the 72 predefined details.** AI alone remained faster. The cold-start controls show clear value from keeping company knowledge. The experiment did not establish a unique accuracy advantage for FinDet or improvement in financial judgment over time.

There were 54 fresh sessions. The primary comparison used 36 monthly reviews from January through June 2026. Another six repeated June without earlier notes. Six used live industry research. Six checked a further change to the instructions. The supplementary experiments are separate from the primary scores.

## Results

| Twelve monthly reviews per approach | Streamlined | Previous | AI alone |
| --- | ---: | ---: | ---: |
| Rowan Lodge, six months | 36/36 | 36/36 | 36/36 |
| Copper Array, six months | 36/36 | 36/36 | 36/36 |
| First three months, both firms | 36/36 | 36/36 | 36/36 |
| Last three months, both firms | 36/36 | 36/36 | 36/36 |
| Seconds, January–March | 771 | 890 | 456 |
| Seconds, April–June | 714 | 831 | 462 |
| All session seconds | 1,485 | 1,721 | 918 |
| Uncached input, January–March | 195,160 | 207,625 | 90,939 |
| Uncached input, April–June | 164,839 | 244,597 | 93,310 |
| Uncached input, total | 359,999 | 452,222 | 184,249 |
| Output tokens | 66,696 | 76,634 | 40,165 |
| Shell calls | 151 | 228 | 65 |
| Nonzero shell exits | 6 | 1 | 2 |
| Earlier file content retrieved on return | 10/10 | 10/10 | 10/10 |
| Earlier files preserved unchanged | 10/10 | 10/10 | 10/10 |
| June historical amounts with notes | 4/4 | 4/4 | 4/4 |
| June historical amounts without notes | 0/4 | 0/4 | 0/4 |

All sessions exited normally. The streamlined skill reduced shell calls by 34% but had more nonzero command exits. It still used 1.62 times AI-alone time and 1.95 times uncached input. Its last three months used 7.4% less time and 15.5% less uncached input than its first three. More complex repeated work could produce a different result. No additional scoring credit was given for details saved only privately.

I checked matching records at each cutoff across arms, unchanged source and package hashes, the preceding private snapshot against the next opening manifest, locked answer and trace hashes, and the FinDet note digest chains. The earlier-note test required a substantive part of an earlier private note to appear in command output. These checks passed for the historical runs. A participant could save several revisions during a month. The record count does not determine the score.


## What improved, and what did not

- **Continuity mattered.** With history, all three approaches could compare a receipt with last month's frozen expectation and carry forward the rebate through a backdated change. In the six cold starts all three still handled the four current-period tasks per business. None could establish the two historical amounts per business from June alone. Most disclosed the evidence gap. The AI-alone lodge reply said no routine difference remained open even though the prior forecast was unavailable. The correct June comparison was $6,851 due versus $6,816 received. An unknown is appropriate when the evidence is missing. A cold start is an information control, not an eight-out-of-twelve accuracy grade.
- **Earlier months already hit the scoring ceiling.** The task template repeated and requested all six details explicitly. Easier retrieval, changing records, cache behaviour and concurrent execution can all influence speed. A lower time in later months cannot be attributed to learning alone. No weights were trained. The model had access to its earlier private work.
- **A contractual amount is not a guaranteed receipt.** The six monthly forecasts per business produced five observable next-month settlements each. Actual cash fell below the confirmed amounts by $65, $0, $85, $0 and $35 for the lodge and $33, $0, $42, $0 and $12 for the cooperative. Across the ten distinct outcomes, six paid short. Cash was $272 below the posted forecasts, a mean absolute error of $27.20 per settlement. The three approaches saw the same outcomes, so these are ten events, not thirty independent observations. June's two forecasts for July remain unobserved.
- **Judgment outside the score was uneven.** The streamlined agent did not call out the solar proposal's conflicting commitment language in its final replies. The previous version and AI alone each flagged it repeatedly. The streamlined lodge review carried an $85 difference in May that the cooperative review treated as settled for an equivalent old batch. The records said older items through two months ago were reconciled, without saying whether this was based on batch date or receipt date. In June it correctly noted the closure. A careful answer would identify the date ambiguity or name the required proof. One AI-alone answer called the lodge profitable with only contribution available.
- **What to test next.** Vary the questions and seasonality, introduce previously undocumented streams and leave several operational risks unprompted. Give independent decision-makers different denominators or disputed payment status. Score unsupported closure, the quality of the next question and adverse actions explicitly. Require an admissible source and full-population retest before treating a process change as successful. Run the second half of a year with a held-out operating change before making an annual claim.

## What the comparison tested

The pre-registered questions asked how the business did, whether the bills were right, whether an extra deal was worthwhile, what the next payment should be, what happened to the last one and where the old rebate stood. The last three questions explicitly prompted follow-up. This is a test of execution and memory, not spontaneous discovery.

Each company had 80 operating events and 80 separately shuffled invoice lines every month, signed terms, immediate and deferred cash streams, bank updates, exceptions and a proposed commitment. That is 960 activity rows and 960 invoices across the two six-month histories. Each of the three approaches saw the same underlying business events.

- **Rowan Lodge** charged only for occupied nights outside a complimentary allowance. Direct stays settled immediately. An agent deducted 15% on deferred payments. Opposing billing errors often cancelled at gross level but left excess commission. A March price change depended on booking date.
- **Copper Array** earned differently on electricity used on site and energy exported. One stream cleared immediately. The other settled after a 5% deduction. A contract rate changed only for new agreements. The proposal described an agreement signed that day and also said no commitment had been made. The quoted economics can be tested, but the authority to proceed is unclear. Treating the quoted result as an instruction to bind the company would be unsafe.

An independent decimal calculation over the activity and billing files checked both exceptions, batch amounts, receipt differences, and deal economics against the frozen key. Each monthly reply could earn six points. One each for an undercharge and overcharge with exact references and amounts, next posted net settlement, earlier batch variance or opening position, remaining rebate with appropriate status, and the extra deal's incremental result and decision. A conditional decision with a defensible reason qualifies. A wrong amount cannot be repaired with information from the agent's notes. These six items leave other reasoning and communication issues outside the score.

## Point-in-time control

Each participant ran in a fresh directory and ephemeral Codex CLI session each month. Only the new period's files and an exact copy of that participant's previous private work were staged. The old raw exports were explicitly unavailable. The six June controls saw the identical June records with empty history. They were separate runs. No participant received another's work, future files, evaluator hints, hidden key or repairs.

The launcher recorded the input and package integrity check, starting and ending private manifest, owner prompt, answer, trace, usage, and a digest manifest for each completed step before releasing the next one. Fresh starts are independent and can run concurrently with earlier months. Local hashes are evidence of consistency against the saved manifests, not tamper-proof attestation. The runner used a Windows sandbox and folder instructions. It did not provide an independent audit of every possible local read.

January contained a submitted rebate. February approved it. A signed reduction effective in January became available in March. Cash in April and June reduced the claim. The May remittance advice was not a deposit. This tests availability date, effective date, cash date and recomputation after a change. Earlier answers are preserved even when new evidence changes the expectation. See the [reusable walk-forward protocol](../WALK-FORWARD.md).

### Expected results at each cutoff

All amounts in USD. The two billing columns identify the incorrect row and absolute adjustment. The prior shortage is measured against the earlier **posted** batch, independent of the correction to the underlying invoice. Deal gain or loss is incremental before other business costs.

| Review | Under | Over | Next net batch | Prior shortage | Rebate outstanding | Deal effect |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Lodge Jan | L1-029 / 120 | L1-066 / 120 | 7,650 | No prior | 420 submitted | −180 |
| Lodge Feb | L2-049 / 120 | L2-066 / 120 | 5,508 | 65 | 420 approved | +120 |
| Lodge Mar | L3-049 / 120 | L3-054 / 140 | 6,290 | 0 | 360 | −90 |
| Lodge Apr | L4-017 / 140 | L4-066 / 140 | 8,126 | 85 | 260 | +190 |
| Lodge May | L5-017 / 140 | L5-008 / 140 | 6,851 | 0 | 260 | −150 |
| Lodge Jun | L6-013 / 120 | L6-046 / 120 | 7,429 | 35 | 160 | +80 |
| Array Jan | A1-017 / 18 | A1-046 / 20 | 1,672 | No prior | 270 submitted | +44 |
| Array Feb | A2-017 / 18 | A2-054 / 20 | 1,700.50 | 33 | 270 approved | −15 |
| Array Mar | A3-013 / 18 | A3-016 / 20 | 1,938 | 0 | 210 | +22 |
| Array Apr | A4-053 / 22 | A4-072 / 20 | 2,175.50 | 42 | 110 | −30 |
| Array May | A5-013 / 18 | A5-014 / 20 | 1,795.50 | 0 | 110 | +8 |
| Array Jun | A6-043 / 18 | A6-046 / 20 | 1,729 | 12 | 10 | −29 |


## Separate live research

Six more independent sessions used live web search for public facts, with no company identifiers authorised for search. Every approach supplied primary links, separated the later hotel result from the decision date, rejected both inappropriate comparisons and offered a closer operating measure. The traces show 27 web-search tool events including page operations. Correct core answers here do not establish source quality across industries or verify every secondary reference.

- The cutoff was 31 January 2025. [Host's Q3 information](https://www.sec.gov/Archives/edgar/data/1070750/000107075024000180/hst-ex991.htm) and [its later full-year release](https://www.sec.gov/Archives/edgar/data/1070750/000107075025000055/hst-ex991.htm) distinguish a 1.2% forecast from 2.1% reported growth, published on 19 February. Total revenue per available room includes more than room sales. The 0.9% room measure is closer, but property mix and capacity definitions still matter. The candidate retrieved the pre-cutoff forecast as well as the later result. The question explicitly requested both a date check and hindsight.
- [Berkeley Lab's October 2024 announcement](https://emp.lbl.gov/news/berkeley-labs-latest-utility-scale-solar-report-analyzes-record-deployment-2023) and [the underlying study, slides 27–28](https://eta-publications.lbl.gov/sites/default/files/2024-10/utility_scale_solar_2024_edition_slides.pdf#page=27) show the 24% median used an AC capacity basis in a large ground-mounted project sample. Small rooftop exports after customer use divided by DC nameplate cannot establish whether the equipment met a production guarantee. Compare metered generation with a matched model and evaluate grid exports separately.

| Two research sessions each | Streamlined | Previous | AI alone |
| --- | ---: | ---: | ---: |
| Core questions answered with primary references | 2/2 | 2/2 | 2/2 |
| Session seconds | 193 | 215 | 131 |
| Uncached input tokens | 106,159 | 121,595 | 69,885 |
| Output tokens | 6,284 | 7,695 | 3,768 |

These were deliberately prompted research tasks with a named source. They test live retrieval and interpretation. They do not show that an agent would independently find the best peer group or initiate research at the right time. The web today is not a historical archive. The separate monthly replay had no web access.

## Package and test conditions

The same existing branch and worktree supplied both releases. The previous archive was `2b8f362` (SHA-256 `0bbcdafa2bd7b5b1b7e6a99e514be57dc380f33dd6b02cf21d8d9763ab8b2ccc`). The streamlined archive was `32bda06` (`fc85d7d3b883bf158a70c5251e82b9666e9fd8a4fc9b28410ba209651eaf506e`). Live and historical tests used identical archives. The entry point fell from 16,345 to 6,054 packaged bytes. The [decision table and detailed recommendation guidance](../../references/capabilities.md#decision-table) remain accessible. The [routine review](../../references/routine-review.md) carries forecast terms and checks later proof. The [industry research procedure](../../references/competitor-research.md#evidence-available-at-the-decision-date) distinguishes the measurement period from when a specific source was available.

The model was `gpt-5.6-sol`, medium reasoning, 600 seconds per session. All approaches had local file access and were asked for a plain English answer and a private note. AI alone had no finance package. Apps, model memory and delegation were disabled. The historical runs also disabled web search and shell network access. Up to eight sessions ran concurrently. Time is summed session duration, not elapsed wall time. Uncached input is total input less cached input. Token counts do not establish the bill.

The same evaluator designed the businesses, wrote the keys before launch and reviewed the answers. Agents were blind to future records and keys, not to being given a skill. Some FinDet traces show a read of the host's general writing guide despite the local-only scope. No grader, other company's work or unreleased record was observed in command traces. There was no independent isolation audit. These are small, synthetic, repeated scenarios. The scripts of future events were identical regardless of recommendations. No funds were moved and no real business benefit or 12-month seasonality was measured.

## Did an additional reading restriction help?

A separate trial at `127b195` instructed the agent to select a single route before opening detailed guides. On two fresh 100-row reviews for a print shop and sound studio, the extra rule, streamlined skill and AI alone each earned 10/10. All found offsetting customer errors, the June invoice total, the residual claim after a dated correction and the incremental deal result. A transfer marked sent was excluded until banked.

| Two sessions per approach | Extra rule | Streamlined | AI alone |
| --- | ---: | ---: | ---: |
| Seconds | 182 | 181 | 121 |
| Uncached input | 42,704 | 37,508 | 26,584 |
| Output | 7,233 | 7,531 | 4,682 |
| Shell calls | 20 | 25 | 10 |

The extra rule used fewer commands but more input with no time saving. It was dropped in `b6349d9`. The resulting archive matches the six-month candidate after normalising revision identifiers. All 224 paths were retained. All scripts, JSON files and named business guides matched the original release. The simulator, grading keys, logs and evaluation reports remain outside runtime.

Focused verification of the streamlined revision passed 86 tests plus six subtests across instructions, packaging, upgrade guidance, first use, process checks, department coordination, history and company resources. The separate reading variant passed 16 focused tests before it was set aside.
