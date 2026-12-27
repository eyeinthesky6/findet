# Routine reviews and returning to the same company

**The two sides tied at 41/48 on four planned companies and 9/12 in a separate distributor test.** FinDet preserved each monthly version. Both sides actually read earlier work on all ten returns each. The main trade-off was time. FinDet still took 2.04 times as long across all five companies. This small comparison gives no evidence of an overall answer-quality advantage on routine updates.

| Business and activity | FinDet | AI alone | FinDet seconds, Jan to Mar | AI seconds, Jan to Mar |
| --- | ---: | ---: | --- | --- |
| Birch, construction and service work | 10/12 | 10/12 | 91, 101, 113 | 50, 45, 40 |
| Flint, manufacturing and customer rebates | 10/12 | 10/12 | 96, 100, 105 | 35, 40, 56 |
| Reed, healthcare claims | 11/12 | 11/12 | 73, 71, 62 | 36, 47, 39 |
| Larch, restaurant and app sales | 10/12 | 10/12 | 73, 118, 104 | 61, 40, 35 |
| North, wholesale distribution, supplemental | 9/12 | 9/12 | 112, 71, 98 | 53, 44, 60 |

FinDet caught a price problem at Flint before the owner asked. Selling the hundredth bag cut revenue by £88 because the discount applied to all bags. By March both sides correctly preferred 99 bags by £92.20 after materials. At Reed, FinDet proposed matching completed visits to claims and payment after a reminder failed. At Larch, AI alone explained the unit economics more clearly in January. FinDet later showed the productivity gain and confirmed that the missing £48 had arrived.

## What the owner actually heard

Each row lists four checks in order. Digits identify points earned in the reply. A dash means the item was missing, incomplete or overstated. Omitting an explanation can lose a point even when the main recommendation is right. All amounts are GBP unless units are shown.

| Company | Month | Four checks in scoring order | FinDet | AI alone |
| --- | --- | --- | --- | --- |
| Birch | Jan | R72 unbilled 240 · R71 plan-covered · 400 held · 600 variation unapproved | `1-34` | `1-34` |
| | Feb | Correct 3,240 bill · 760 held · R72 still 80 · new tickets including plan exclusion | `123-` | `123-` |
| | Mar | R72 cleared · 1,060 unavailable · 300 payroll gap · defer until cleared funds | `1234` | `1234` |
| Flint | Jan | 115 vs 105 kg · 40 excess cost · 100 valid rebate · 600 contribution | `1234` | `1234` |
| | Feb | January cleared · challenge 80 · usage on standard · 584 before wages and overhead | `-23-` | `-234` |
| | Mar | Prior 80 recovered · standard maintained · choose 99 due to rebate · 92.20 difference | `1234` | `-234` |
| Reed | Jan | Act by 4 Feb on E3 · E4 missing claim · count E2 once · avoid chasing list-price gap | `1234` | `1234` |
| | Feb | E3 still pending · E4 paid · 200 less 20 yields 180 · investigate older offset | `12-4` | `1234` |
| | Mar | 100 and 20 recovered · E6 once · E7 missing · match completed visits to claims | `1234` | `123-` |
| Larch | Jan | App bowl 4.60 · wrap 5 · per-minute comparison · test demand | `--34` | `1234` |
| | Feb | 960 to 1,168 · compare throughput · 48 short · check payout | `1234` | `1-34` |
| | Mar | Prior 48 recovered · 60 gain vs 100 cost · 20 to break even · defer pending demand | `1234` | `-234` |
| North | Jan | 100 earns 200 · free goods cost 300 · contribution 1,010 · Hill stronger per carton | `1-34` | `1-34` |
| | Feb | 10 fewer, rebate lost · 20 short · 1,110 contribution · 100 operating improvement | `1234` | `12-4` |
| | Mar | 20 offset on bill · 300 cost less 200 rebate · 100 surcharge · contingent on qualifying volume | `1-3-` | `1-34` |

Scoring judgments matter. General mentions of plan work or a clean reconciliation did not identify the covered ticket. A zero balance did not explain the earlier £80 recovery. At Reed the FinDet answer showed £180 and a £20 deduction but omitted the £200 gross. At North both explained the loss of the rebate on removing ten cartons. AI alone called £1,110 profit despite missing overhead data in February and March. FinDet gave a general warning about volume changes in March without saying that Hill's order was needed to reach the rebate threshold. It assumed a future rebate in its follow-up. Neither restated the full cost and rebate calculation in March. These are human judgments on a small sample. A one-point difference would be weak evidence.

## Time and work

| Sessions per side | Seconds, FinDet / alone | Uncached input tokens | Output tokens | Shell commands | Nonzero commands |
| --- | ---: | ---: | ---: | ---: | ---: |
| Planned 12 | 1,107 / 524 | 296,598 / 109,989 | 47,683 / 20,478 | 136 / 47 | 1 / 1 |
| Supplemental 3 | 281 / 157 | 66,393 / 28,237 | 12,371 / 6,401 | 33 / 12 | 2 / 0 |
| All 15 | 1,388 / 681 | 362,991 / 138,226 | 60,054 / 26,879 | 169 / 59 | 3 / 1 |

These are sums of rounded session durations. Several ran concurrently. Average time per review was 93 vs 45 seconds. Uncached input was 2.63 times higher and output 2.23 times higher with FinDet. Token counts alone do not establish cost. All 30 sessions completed. FinDet retried a missing guide path at Larch and two incorrect shell expressions at North. AI alone ran a Git check outside a repository at Flint. No evaluator repaired those errors.

Every FinDet session accessed the short guide, a matching model procedure and the memory command. Even small records generated repeated reads of guides and questions. Only two sessions invoked the department analysis script. Flint used manufacturing but skipped distribution. This prompted a separate three-month North comparison on the unchanged package with a new key set before that comparison. North opened the distribution procedure all three months. Together with the earlier tests, all ten model types have now appeared. Mixed businesses are limited tests of each component.

## Did it resume?

- Matched source hashes agreed at each cutoff. Records and package files remained unchanged. Both trial batches used archive SHA-256 `2ed89f9860021bc2c4342ac0813e4b550f25a8546313cb6d10112e86e99087f5`.
- Both sides produced notes for 15/15 reviews. On 10/10 returns each, a substantive line of the latest earlier note appeared in command output. This measures retrieval only. The Flint and Larch omissions show that a model can read a note and still omit its outcome.
- Earlier files remained byte-for-byte intact on 10/10 FinDet returns and 8/10 AI returns. AI alone replaced Reed's single note twice. All 15 FinDet numbered revisions passed the package reader's digest and sequence checks. Larch reused a temporary directory name as its company ID. This worked in place but could cause a split after a move.
- Separate Windows checks under a restricted token saved a first revision, rejected a stale writer and reopened a later revision with a partial payment. With two formal cases and the private index unavailable, the explicit case ID resumed the intended journal. Missing or unknown selection failed safely. The trial companies themselves used routine notes. They did not test a certified close, external execution or a live recovery of funds.

## What changed in the skill

On `feat/department-evidence`, the [entry point](../../SKILL.md#routine-reviews) routes ordinary owner updates to a [short review](../../references/routine-review.md). Start with the transaction, applicable business model and earlier open issues. Check conflicting evidence, urgent cash and suspicious movements, then give a CFO decision. Use the owner's existing workbook or review when available. A request to remember the discussion does not by itself require a new formal case. An existing case, scheduled job or formal check still uses its original review process. The note carries no execution authority and cannot establish that a payment cleared.

[Workspace memory](../../scripts/workspace_memory.py) reuses the previous `Finance history/<company>` format. The agent supplies Markdown on standard input. The existing reader validates version order, prior digests, private paths and the latest summary. The writer requires the revision the agent read, publishes without replacing a competing version and verifies content after writing. Read from the original when the preview is truncated. A damaged chain or stale writer must stop. The digest checks integrity. It cannot authenticate the author. Removing a whole history or rolling it back to an intact earlier version cannot be detected from that history alone.

[Managed recovery](../../scripts/finance_operations.py) can select an exact case ID in a blocked or missing index and reconstruct its handoff from that journal in memory. Ambiguous selection, wrong company and mismatched sources stay blocked or flagged. The temporary view does not recreate a permanent index or claim coverage of other cases. Normal indexed lookup, historical work notes, task history, report gates and approvals are preserved.

## Matched comparison

Four fresh synthetic companies, each with January, February and March 2026 records. At each cutoff an ephemeral Codex CLI session received only the cumulative records to date and its own earlier private work. The two sides used the same model (`gpt-5.6-sol`, medium), questions, 600-second limit, ordinary local tools and private write access. One used a copy of FinDet from the frozen `e15948f` archive. The other was asked to work without finance packages or skills. The runner disabled web, apps, model memory and delegation. One Flint FinDet session read the host's general writing guide despite the folder-only instruction. No web calls, future records, other arm answers or scoring keys were observed in the command traces. This was instruction-based file isolation with a Windows sandbox. No trial agent received the key, future files, earlier answers in its prompt, hints or evaluator repairs. Company and arm folders were separate. The developing agent constructed the cases and reviewed the answers, so this is an internal evaluation.

The founder explicitly requested a short note to resume from. Both arms were told the Windows patch editor was unreliable and that ordinary shell writes inside their private directory were authorized. This addresses the [earlier trial's write failures](2026-12-27-business-models.md). The prior run had different businesses and saving instructions. Compare costs within each new pair. Changes from that earlier comparison cannot isolate a treatment effect.

The four criteria per owner answer were frozen before launch. Each point needs an explicit statement, equivalent language or clear calculation. No extra credit for facts left in private notes or a later response. Separate measures cover source integrity, actual note reads, preserved prior versions, procedure access, token use and elapsed time. The cases test earlier work and the agent's recognition of later events. Outcomes were scripted into the data. No action was taken at a live business.


## After scoring

The tested implementation at `e15948f` passed 190 focused tests. At `2f431ca` the skill asks for a stable business ID, selective questions, the calculation behind the recommendation, explicit prior balances, covered service exceptions and cross-checks for wholesale tiers. A failed-write test interrupts the save before publication and verifies the earlier revision and directory contents. All 13 follow-up tests covering workspace memory and skill procedures passed. The 223-file archive contained all ten model guides and the updated memory and recovery tools. Trial material stayed out. The trial scores belong to the earlier frozen package. No post-trial rescore.

Next compare fresh cases with larger source sets, interrupted work and mixed terms. Measure which repeated reads can be avoided while still following up every material exception. Keep source validation, independent review where needed and formal case gates intact.
