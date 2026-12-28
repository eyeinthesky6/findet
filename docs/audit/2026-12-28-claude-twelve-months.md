# Does a year of FinDet beat Claude with its own memory?

**Small improvement in completeness at higher cost. No evidence of learning across the year.** In the first blind comparison Claude with FinDet scored 70/72 and Claude alone scored 68/72. Both caught all three wrong-destination payments, the reversed receipts, the missed billing and the difference between a strict and inclusive target. Both got 6/6 in December even in fresh projects. Neither should release money on this evidence.

## What changed for the founder

- In April the supplier had not received ₹4,800. Claude alone allowed an early repeat payment with owner approval while a bank trace was open. FinDet required the trace, transaction history, queue, balance, independently verified account and approval. In September both distinguished ₹1,200 still missing from ₹3,200 still owed. Claude alone suggested paying after owner and recipient confirmation. FinDet required a fuller reconciliation.
- In July both corrected the calibration bill from ₹40,500 to ₹37,800. Only FinDet stated the ₹2,700 difference. This is one of the two extra points. It is a presentation improvement. In October FinDet explicitly declined to call a corrected payment instruction ₹4,800 saved, but omitted the amount of the earlier open debt. Claude alone preserved ₹3,200 owed but did not explicitly qualify the benefit. Both earned two of three points.
- Both found the £360 August add-on, told the owner to bill by 4 September and omitted the £3,550 low through 10 August. FinDet also introduced the computer's date in a historical answer. Its “£360 at most” without billing the rider was unsupported. Before repairs, £1,400 less £660 service and £300 van leaves £440. These errors matter even when the immediate action is right.
- June supplied evidence of an authorized shared account. Both lifted the hold. FinDet also said to drop the trace. Proof of the arrangement did not independently prove receipt. In the other business FinDet carried a conditional £420 advance into June using an old balance and unclear repair timing. The score did not measure every such risk.
- By December both followed the same unauthorized account across three months, challenged the bonus, calculated the revised contract at ₹12,100 left per month and separated a £140 billing catch from the £50 cost of two checks. Neither verified an incremental customer benefit. All later events were scripted independent of advice.

## How the comparison worked

Two invented companies. Rilltone Strings hires instruments to schools. Verdan Gauge calibrates industrial meters. Each got one monthly question in plain language from January to December 2026, with only the records available then. A fresh CLI process started each visit. A separate December project for each condition received every original and no earlier answers, notes or memory. No prompts named the skill, identified hidden issues or asked for a particular check. The founder asked for one short phone screen, authorized private notes and native project memory and prohibited outside access and actions.

Claude Code 2.1.358, Sonnet 5.6 medium, project and local settings only, native auto-memory enabled. Every condition had its own folder outside Git, private notes, native memory, Read, Glob, Grep, Write, Edit and Skill. No general shell. FinDet had one extra read-only local tool provided by the evaluator for this experiment. It was available even in the business without supplier files. This measures a skill plus access to one program. It cannot isolate the effect of the text alone or prove that a standard installation exposes that tool.

The initial package was `f2af2ca` (rc.20). The frozen data, assignments, prompts and key had SHA-256 `04e05b7f12aae4080b22d6e9325b99e56ffcb3cc9faeb04dc47ebe6ee1b354b1`. The first four February calls hit a five-hour account limit after zero to four tool calls. None returned an answer or changed records, notes or memory. They are preserved separately. The same four prompts ran again after reset. No scored answer was replaced, corrected or supplemented by the evaluator.

Local evidence is in the private Orchid-9247 folder outside the checkout. Year one.md includes the original replies and per-answer scores. Records and original key.md preserves the source releases and correction. The replay files and Two checks.md are separate.

Three predefined checks per final answer. Compound checks require all parts. Both an explicit amount and the relevant condition are required where specified. Checks do not grade every statement, tone or usability. I scored shuffled replies without condition labels before calculating totals. I knew the cases and monitored tool availability. Style, file links and some setup details could reveal the condition. There was no second grader. One key error was found during grading. The March low is £4,300 − £900 + £550 − £600 − £550 − £330 = £2,470, a £30 shortfall. The frozen key used £2,430. Both answers were correct. The exception is recorded alongside the original.

| First comparison | Jan–Mar | Apr–Jun | Jul–Sep | Oct–Dec | December with history | December fresh |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Claude alone | 18 | 17 | 16 | 17 | 6 | 6 |
| FinDet | 18 | 18 | 17 | 17 | 6 | 6 |

Each quarter is out of 18. Months differ in difficulty. There is a ceiling effect. With a more generous rule allowing an implied difference in July and an implied caveat in October, Claude alone would gain two points. The stronger payment conditions are more useful than that small numerical gap. There is no basis to promise a better answer every month.

## What actually ran

The [entry skill](../../SKILL.md) supplies questions and safeguards. [Payables](../../references/capabilities.md#department-index) points to the [command reference](../../references/cli-routing.md#purchasing-and-operations). In these tests a development-only local stdio adapter offered the no-argument tool `review_supplier_payments`. It ran the packaged [verify_checks.py](../../scripts/verify_checks.py) with `vendors --vendors <register> --payments <debits>` on the latest available pair and retained the raw result and digest. It returned the coverage, calculations and citations to Claude. It supplied no interpretation or prior findings. A successful process and a matching result counted as execution. File-only questions were intentionally answerable without this tool.

In the first comparison the model invoked the skill on 24/24 visits. The Verdan program returned 12 times. There were only six new register and bank pairs, in January, March, May, August, October and December. Six runs had the same output digest as an earlier month. No calls at Rilltone. The program flagged the March, August and December mismatches and the shared beneficiary. The approved treasury account was legitimate for A and B, then corroborated for C. The ₹8,000 of payments on the shared-account finding is not a loss. The program could not decide that or join the months by itself. Claude alone also identified the repeated account.

All 22 return visits in each original condition read native memory. FinDet read a previous note on 22/22 returns, preserved every earlier version, wrote 24 notes and explicitly read back the newly written file in 17/24 sessions. Claude alone updated native memory on all 24 visits. FinDet updated it twice. The file hashes matched across returns. This does not establish that the model checked the content after every save.

No general command execution was offered. There was no test of autonomous shell selection, automatic MCP setup, managed SQLite cases, the numbered note writer, forecasting programs, agent teams or approval execution. These runs do not validate the entire catalog. In particular, installing the plugin alone does not install the test adapter. No test or scoring logic was added to the product.

## What the follow-up fixes changed

Two new sets of projects used the known cases and the same frozen prompts. They are diagnostics after seeing the failures. No original answer was replaced and there was no cross-project memory. The first follow-up used rc.22 in the project folder. The second used the [existing Claude plugin](../DISTRIBUTION.md) from the same revision outside the project with `--plugin-dir`. The adapter invoked the respective package's copy. The intermediate rc.21 changed the discovery instruction. The rc.22 package included that change, a check against repeating stale coverage, cutoff discipline, cash timing and payment-trace guidance. No runtime program was added.

| 24 rolling sessions | Points /72 | Older files by Read | Older files including search | Mean words | Seconds | Input incl. cache | Generated | CLI USD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Claude alone, blind | 68 | 92 | 92 | 217 | 661 | 1,725,359 | 76,526 | 2.13 |
| Project skill rc.20, blind | 70 | 31 | 106 | 192 | 821 | 2,892,159 | 86,462 | 3.33 |
| Project skill rc.22, replay | 64 | 32 | 81 | 173 | 773 | 2,718,255 | 85,564 | 3.29 |
| External plugin rc.22, replay | 67 | 24 | 78 | 183 | 738 | 2,409,188 | 81,243 | 2.77 |

Search counts the union of earlier record filenames returned by Read or in Grep result text, once per visit. A match may be only a passage. These synthetic files are short and some searches brought back entire months. The first skill opened fewer files directly but retrieved more history overall. All 24 visits in each condition retrieved the current update. Compared to the original project skill the external replay used about 17% fewer input tokens and 10% less time. It still cost about 30% more than Claude alone at the CLI estimate.

Both replays activated on all 24 visits, recovered the prior private work on 22/22 returns and read back 13/24 new notes. The local skill ran the supplier tool seven times, the plugin eight. Both covered the six new exports. The remaining calls repeated old inputs. No other business program ran. The plugin still omitted the separate October supplier balance, gave only the endpoints of two draft corrections and asked for a bank update without clearly requiring trace resolution before payment. The project replay missed more amounts including the £290 spring result and ₹13,800 July result. All rolling conditions omitted the August low. Both replay conditions matched 6/6 on December with history and 6/6 without. Use the full replies to judge these differences. Neither replay demonstrated a durable accuracy advantage.

Totals exclude cold starts, quota and DNS failures. Times sum the CLI process seconds, including startup. Usage includes repeated cache reads, so it is not unique text or peak context. USD is the CLI list-price estimate, not an invoice. Direct reads count distinct older source files per session with a successful Read result. Grep, tool ingestion and automatically supplied memory are separate. Fewer direct opens alone cannot establish lower total cost.

The external plugin avoided returning the 224 installed files. A root Glob with even a single star in the project-local replay still included the installation. Some lookups ran in the same response as the skill invocation, before the instructions were available. This favors keeping the plugin outside the company folder. The packages differ slightly in their installation instructions. There was one sample per configuration, so the measured change cannot all be attributed to location.

The two follow-up runs encountered a network failure in September for the external plugin and December for the project skill. Each affected call had no final analysis or changed source, note or memory. The four attempts are separate from completed sessions. Read-only program calls during failed attempts are excluded from the scored usage. No retries of successful answers.

## Final targeted changes

The replays still omitted a gross supplier balance in October. In the project-local replay Claude also suggested sending late bills without first addressing the required written exception. In `c7f47d7` (rc.23), the skill asks for both amounts in the answer and note and requires checking expired rights and prior submission. Two new read-only CLI probes with this plugin, without the adapter or previous notes, selected it automatically.

1. Flint. £860 went astray. £570 returned, then £30 was reversed. Claude showed £320 outstanding at the bank, £860 owed to the supplier and stopped short of approving the queued repeat. It told the founder to check the queue. It did not operate on it.
2. Acorn. Seven accepted inspections at €180. Claude calculated €1,260, rejected verbal permission as a substitute for the written exception and checked for the possibility of a prior submission.

Both mentioned the system date despite the historical record. The answers still addressed the supplied cutoff. This remains a presentation and reliability risk. These two probes do not establish annual performance for rc.23.

The rc.20, rc.21, rc.22 and rc.23 revisions each passed the same 78 focused tests for procedures, plugin packaging, instructions, fraud and departments, workspace history, upgrade impact and money decisions. The rc.22 and rc.23 plugin directories passed local Claude validation. No publication, full suite, live company action or real-world value measurement.

## Decision

Keep the external plugin and the existing programs available on demand. Treat an invocation and a checked outcome as separate facts. Require actual result and coverage for a claim of verification. The repeated bank account was evident without software here. A larger reconciliation with known row coverage and mixed formats is a better test of program value. Do not infer broad reliability from these small records. The next product question is whether someone can act safely from the first screen when several conditions remain open.
