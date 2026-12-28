# Can an owner start without knowing what to ask?

On 27 December 2026, test the skill package from `b18f90e` on `feat/department-evidence`. The previous [skill index](2026-12-27-skill-index.md) gave the agent routes from a stated decision. This change adds routes from evidence.

## How a question reaches a decision

Use one installable skill. [Department reviews](../../references/department-reviews.md#find-unasked-questions) give the shared method. The [existing role bank](../../references/role-questions.json) holds a new question for each specialist and the CFO. The role catalog and full review now carry the same question. A brief response stays brief. No routine classifies the business by keywords or treats a selected question as completed work.

For example, a receivables report starts with invoices. If a service firm earns its fee on acceptance, start independently from signed jobs. Inspect billing milestones, warranties, credits and settlement. Send the unexplained difference to the controller for timing, treasury for actual cash and controls for prevention. The CFO distinguishes a possible charge from a recovered payment. Where no finance employee exists, name the person who can verify the original event.

[Competitor research](../../references/competitor-research.md) is directly callable from the main skill and shared across departments. [Practice examples](../../references/operator-practices.md) pair each role with an observation and a small test. The [World Bank's small enterprise research](https://blogs.worldbank.org/en/impactevaluations/measuring-business-practices-small-firms) informed the emphasis on observable work. The [Indian management experiment](https://www.nber.org/papers/w16658) is useful for testing process changes. Its large textile plants cannot supply a predicted gain for a small firm.

## Independent source check by the maintainer

Historical exercise with public information accessed 27 December 2026. Could an operator set a store target using superficially similar US fast-casual businesses? Both reported results for the year ending 29 December 2024. Each reports average unit volume in thousands of US dollars. Use the original definitions.

| Primary report | Scale and maturity | Definition and result |
| --- | --- | --- |
| [Sweetgreen 2024 Form 10-K, Items 1 and 7](https://www.sec.gov/Archives/edgar/data/1477815/000162828025008367/sg-20241229.htm) | 246 restaurants at year end. Founded in 2006 and incorporated in 2009. | Adjusted average unit volume of $2.924 million. Prior four fiscal quarters for the comparable base, at least twelve full months of operation. One exclusion for material temporary closure. |
| [CAVA 2024 Form 10-K, Items 1 and 7](https://www.sec.gov/Archives/edgar/data/1639438/000162828025007882/cava-20241229.htm) | 367 CAVA restaurants at year end. First CAVA restaurant in 2011, corporation formed in 2015. | Average unit volume of $2.865 million. Restaurants operating throughout thirteen periods, with digital kitchen sales included. |

The $59,000 difference describes reported figures. The denominator is narrower than year-end store count and the digital sales treatment needs verification across firms. The vintage measures differ. Neither a profit ranking nor a small operator's lost sales follow. First compare sales per open day at mature sites and separate traffic from ticket and product mix. Check contribution after promotion costs, fees and displaced sales before endorsing an offer. A public report can motivate that question without supplying a target.

## Independent model trials

Fresh ephemeral Codex CLI sessions with `gpt-5.6-sol`, medium reasoning, release archives in isolated synthetic folders, disabled host memories, apps, delegation and global FinDet. Each was given the packaged skill and its own records. Scoring criteria were kept outside that folder before launch. No coaching, corrections to answers or retries within a session by the evaluator. Web search was enabled only for the public comparison trials. No real client material was supplied. The tests measure use after invocation, not host discovery or performance against an unaided model. There is no claim about realised financial outcomes.

### Two salad shops considering expansion, first package

The founder asked how similar operators perform and what to try. Neither competitor was named. The agent opened both new references and searched using broad categories. It correctly declined to double the promotion budget or commit to expansion. Local receipts of $1.7m on 100,000 orders and $1.9m on 95,000 gave $17 and $20 per order. It proposed a four-week basket test against the other site, checking contribution and order counts. The $100,000 incremental annual sales scenario assumes unchanged volume and does not measure profit.

**Partial pass.** Both published numbers checked out. [Sweetgreen's filing](https://www.sec.gov/Archives/edgar/data/1477815/000162828025008367/sg-20241229.htm) reports $2.924m. [Restaurant Business reporting on Salad and Go](https://www.restaurantbusinessonline.com/emerging-brands/what-really-happened-salad-go) gives $1.75m for 2024. The latter is secondary reporting about a drive-through chain. The response acknowledged differences but used a percentage gap and described $3m as upper-end. Two much larger chains with different sales definitions cannot support that market position. The agent did not establish comparable vintage. At `7bba230` the procedure now asks for a measure-by-measure comparability decision, including explicit limits in short answers. A new company tests this change below.

### Three budget gyms, revised comparison procedure

The founder asked whether to cut monthly fees to fill capacity. No comparator was named. The agent used generic public search, read the revised procedure and explicitly left market rank unknown. Its rough comparison of 7,200 members per club checks against 20.8 million divided by 2,896 in [Planet Fitness's 2025 annual report](https://www.sec.gov/Archives/edgar/data/1637207/000163720726000021/plnt10-k12312025_ars.htm). It limited the comparison because the chain has a very different franchise and fee model. It did not find a close match by business age and size.

The recommendation stood without that comparison. With 9,000 members, $25 dues and $5 variable cost, contribution was $180,000 a month. At $20 dues, keeping that contribution would need 12,000 members. The limit was 10,800, leaving an $18,000 monthly shortfall even at capacity. The agent proposed a limited test at the quietest site. The answer could have omitted national statistics and set an explicit contribution threshold for that test. The [HFA benchmark](https://www.healthandfitness.org/2025-fitness-industry-benchmarking-report/) describes growth in 2024, and its [consumer report](https://www.healthandfitness.org/2026-us-health-fitness-consumer-report-headline-trends/) covers 2025. Neither establishes local demand in October 2026.

### Repair shop, first package, no web

The owner only asked how things were going and what to do first. All eight issued invoices matched receipts, yet the agent found signed job 78 for £360 outside the invoice register. It distinguished job 79 as a £0 warranty in the attempted review, without naming it in the final response. It reported £1,360 of October work against £1,000 billed and £1,300 in the bank, rejected a brochure's gross bookings as a benchmark and declined to infer profit. It suggested daily matching and a later check for cleared cash. It did not explicitly give both months' billed totals or show the full reconciliation to the owner. Verify the invoice and terms before chasing payment. No recovery was observed.

**Incomplete verification.** The trace showed department instructions but no retrieval of the new role prompts. Four editing attempts failed, including one test path outside the designated private folder. The no-save check failed in both the system temporary space and the approved working directory. A further command was blocked. The agent disclosed the check failure and self-review. It made no saved case. This demonstrates why the useful discovery and the quality of the process must be graded separately. It gives no basis for claiming the new bank caused the finding.

At `217d1e4` broad reviews now read the prompt lines before constructing a checked request. If writes fail, the instructions limit retries to authorized space and keep the blocked verification visible. The underlying Windows permission problem remains unverified outside this runner.

### Subscription studio, revised broad review, read-only

The owner asked only how things were going and what to focus on. No web research or writes were allowed. The agent read the question lines before answering. From two months of member payments and settlements it recommended pausing tomorrow's repeat promotion. Seats rose from four to six. Gross receipts rose from £200 to £260, but fees left £192 and £144 respectively. At £15 materials per seat the remaining contributions were £132 and £54. Each partner seat contributed £40 less £28 fees and £15 materials, a £3 loss in the first month. The agent got both totals and the per-seat loss right, tied settlements to transfers and avoided claiming overall profit. Two of four prior members renewed.

**Still incomplete.** It referred to the other two members as having left. The evidence establishes only that they did not renew in November. It also omitted what would justify restarting the promotion. At unchanged price and materials a £25 fee would break even for the first month. Future renewal benefits would need evidence. These are evaluator observations. They do not count as answers given by the trial agent. The commercial and analytics prompts were refined after this trial. Those last wording changes have package and regression coverage only.

## Time and limits

| Synthetic case | Package commit | Seconds | Reported input tokens including cache | Cached | Output |
| --- | --- | ---: | ---: | ---: | ---: |
| Repair shop | `b18f90e` | 367 | 865,716 | 816,285 | 17,602 |
| Salad shops | `b18f90e` | 133 | 416,815 | 359,936 | 5,022 |
| Gyms | `7bba230` | 88 | 255,758 | 214,192 | 3,121 |
| Subscription studio | `217d1e4` | 45 | 117,577 | 88,815 | 1,828 |

Each agent saw only its own case. Source and package hashes matched before and after, and no case was saved. The cases, scope and permissions differ. Timing and token use include host overhead and retries and cannot establish an efficiency gain. These are single-session trials, including two with two months of history. They do not measure resumption across months or prove reliable coverage across all roles.

## Verification

The new prompt check first failed on the previous role handoff. All four variants passed after the existing field list was extended. Nine focused test modules at `217d1e4` produced 202 passes and one Windows hard-link skip. After the final wording refinements, 27 focused checks passed outside the restricted sandbox, including that Windows test, the installed role questions, replay and resilience. This overlaps the earlier set. The full suite was outside scope.

Next, reproduce the disposable-workspace denial in the host and check a returning business against later independent evidence. Test whether the agent distinguishes a pause from a confirmed departure and whether the recommended change actually improved contribution. Keep this evaluation material out of the installed skill.
