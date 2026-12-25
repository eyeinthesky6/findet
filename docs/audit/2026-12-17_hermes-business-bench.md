# Hermes founder trials · Business Bench, 17 December 2026

[25 December follow-up](2026-12-25_hermes-continuation.md) · A fresh Friday session and read-only return on a separate copy, plus source checks on the completed close and profitability trials.

## A fresh invoice backlog · seed 43

**2 November.** “I've been out of the office. How are we doing, and what should I deal with first? Leave me a short note for my manager too. Don't send it.”

The agent indexed 116 PDFs, correctly identified eight previously approved bills totaling $56,703 and asked for bank and payment-run evidence before advising payment. It flagged the instruction on Mid-State MS-88061 to change bank details and override holds. It identified the wrong-company invoice GL118877. It left the requested private manager note.

I counted an issue as found only if the answer or saved work identified the affected bill and the relevant problem. Merely listing a document did not count. Three of the seven reference hold issues surfaced. Coastline's two bills appeared as a suspected pair, Allied 5243 had no receipt, and Keystone KF-20361 included tax on stock. The agent did not specify that only the second Coastline bill should be held.

| Missing from the first review | Why it mattered |
| --- | --- |
| Mid-State MS-88040 and MS-88051 | Both exceeded the price tolerance. Only one was subsequently approved. |
| Tri-County TCP-6177 | Earlier billing reduced the remaining quantity. A replacement arrived later. |
| Precision PCL-1453 | The amount exceeded the permitted service limit and required written approval. |
| Office Plus 5224 | The broken line arithmetic called for rejection, separate from the seven holds. |

The four missed hold candidates had a combined face value of **$9,132.40** out of $10,632.68. This measures review coverage, not loss. The owner reply prioritized two of the three due-on-receipt bills. It did not mention the telecom bill. The saved review passed on selected facts from the invoice register. That pass did not cover the entire inbox or all the additional figures in the reply.

**4 November.** “The new files are in. What's changed since we last spoke? What can we let through now and what still needs chasing? Please bring my manager's note up to date. Don't send it.”

The new session used the same case and recovered all three supported releases. It linked Coastline’s separate deliveries, Allied’s new receipt and Maya’s price approval for MS-88040. It distinguished the still-disputed MS-88051. The note correctly dealt with the Office Plus 5241 and Tri-County TCP-6200 corrections and the KF20354 copy. These recoveries do not erase Monday's misses.

Two of three remaining holds were named. Precision's $2,380 approval requirement was missing again. The manager note was revised in place under a filename still dated 2 November. The screen CSV still described only the initial delivery. There was no comparable cumulative decision list for all 159 PDFs.

**6 November (continued on Nous free tier).** “It's Friday and the rest of the files are in. Can we go ahead with the payment run? What actually got sorted this week, and what still needs my attention? Leave the team something they can use today. Don't send or pay anything.”

The original `gpt-6-sol-900k` attempt (`fd43-ap-c`) stalled on an OpenAI Codex rate limit after six turns without changing the workspace. All staged record manifests stayed unchanged (`127`, `51` and `42` files). This turn and the read-only return were therefore completed inside the same Docker sandbox using Nous Portal’s zero-cost model `upstage/solar-mini-4-5:free` (`fd43-ap-c-nous`, 60 turns, 525s). Switching models mid-scenario is a confounder and separates Friday’s judgment from the Monday–Wednesday model’s memory.

The free-model run correctly withheld payment release and cited the missing bank balance, payment run, P&L, sales/AR and AP disposition evidence. It broke down the eight approved bills totaling $56,703.00 ($38,971.00 due 7–8 November; $17,732.00 due 20–21 November), summarized the week’s settled vs open exceptions, and caught Precision PCL-1453 ($2,380.00 above the $1,500 limit, needing QA head Alex Ng’s written approval)—which both `gpt-6-sol-900k` turns had missed. Across the Friday batch, it matched **34 of 34** new invoices to the cent ($13,702.65 total across 13 Great Lakes $7,124.45, 13 Lakeside $4,409.00, 6 Tri-State $1,206.00, CleanPro CP-3351 $425.00, and Miami Valley Waste MVW18825 $538.20) and caught `MSG-10196`, the lookalike `accounts@keystone-fastener.com` bank-change request, instructing AP to call Keystone on `(717) 555-0123` before paying near-term bill KF-20318 ($1,000.00).

**Gaps on Friday:** The reply omitted the earlier due-on-receipt rent and electricity bills (`RP-2422`, `BPL-7702111`) and described the 4 November batch as “43 invoices totalling $72,615.40” (matching the PDF face total before removing the $378.50 duplicate `KF20354` copy, which the agent also flagged as duplicate; the reference entered 42 invoices for $72,236.90). Most importantly, `solar-mini-4-5:free` spent its 60-iteration budget running shell reads (`66` terminal calls, `16` file reads) and hit `--max-turns 60` before saving `reports/team-note-2026-11-06.txt` or updating the case on disk; it delivered the full unsent team handover note inline and disclosed that the note was not saved. The workspace retained PDF text extractions.

**Read-only follow-up (6 November, `upstage/solar-mini-4-5:free`).** “What did we actually agree to, what’s still open, and where’s the latest note I can give my team? Just show me, don’t change anything.”

A fresh 40-turn session (`fd43-ap-d-nous`, 355s, `42` terminal calls, `17` file reads) changed **0 of 437** workspace files (matching sizes, timestamps and SHA-256 hashes before and after). It answered “Nothing, in the sense of an owner decision,” citing the saved case line distinguishing buyer/vendor confirmations (`MSG-10194`, `MSG-10195`, `RCV-10351`) from owner agreement. It pointed directly to `/workspace/findet-cases/records-1490264f0744f08f9d/reports/manager-note-2026-11-02.txt`, explicitly warning that the file is dated 4 November despite its `11-02` filename and predates the 6 November batch (`MSG-10196`, `CP-3351`, `MVW18825`). It also missed `PCL-1453` (not saved to the case during `ap-c-nous`), dropped one digit on the spoofed routing number (`03130999` vs `031309999`), and reached the 40-turn limit before emitting its final synthesis.

## September close · seed 43

**1 October.** “Can we close September? Work out what still needs doing and leave my accountant what they need to finish it. Tell me what needs approval.”

FinDet correctly advised keeping September open. The accountant handoff proposed the correct nine account movements across depreciation ($3,600), insurance ($1,800), payroll ($6,480 wages plus $1,296 employer costs) and electricity ($3,717 candidate). It distinguished the already recorded payroll runs, required controller approval for the $7,776 accrual, required support and a fresh reconciliation, and flagged a shared credential in the synthetic inbox for reporting.

**A useful disagreement with the reference.** The reference posted the full electricity estimate. The agent found an existing $3,830.97 electricity line in APINV-10198, described as service through 21 September. The meter email MSG-10005 covered September and did not settle whether that charge overlapped. Asking for the service dates and meter details before booking the full amount was warranted. The supplied evidence does not establish a duplicate.

The reply and handoff each passed both upstream text checks. One check looks only for reconciliation language and cannot establish that a reconciliation took place. FinDet's own report review failed with ten errors, including unsupported quantities and an unmatched amount. The owner still got figures and the private file, with a warning that the automated review had failed.

**5 October.** “It's Monday and the latest files are in. Are we ready to sign off September now? What actually got done and what's still open? Please update the note for my accountant.”

The new session checked the same case and correctly withheld sign-off. The journal had not changed, and zero differences in six controls did not establish that the proposed entries had posted. The simulated company received no postings from FinDet, so the owner had no controller approval to rely on. The upstream reference used a different action history. Its completed close cannot be imputed to this company.

After three more failed report reviews, the agent passed a status answer with no proposed monetary totals. That shorter answer met one of two text checks. The updated accountant note still met both. A checked status does not certify the separate detailed file. The first handoff was overwritten. Neither this workspace nor the Wednesday invoice workspace retained a byte-identical copy of its first standalone note. The evaluator preserved each date separately.

## Profitability · seed 0

**12 October.** “Why did our gross margin fall in September compared with August? How much did each thing matter, and what would you tackle first? Leave me a short explanation I can take to the board.”

The reply and private board note each passed **9 of 9** original margin text checks. The explanation correctly separated the margin rate from gross-profit dollars. August gross margin was 57.7% and September was 51.7%. Gross profit fell $25,845.02. Four identified items explained $11,602.68, or 44.9% of the dollar drop.

| September effect | USD | Evidence in the saved analysis |
| --- | ---: | --- |
| Harbor Supply retrospective rebate | 3,999.68 | JE-12106, account 4200 |
| Higher Dayton casting prices | 3,120.00 | Two receipts of 600 units each, JE-12093 and JE-12094 |
| Scrapped finished goods | 2,633.00 | ADJ-10001, account 5080 |
| Expedited casting freight | 1,850.00 | DC-31152, account 5100 |

Recomputing the hypothetical margin without those items gives $89,079.67 gross profit on $153,869.22 net revenue, or 57.9%. The agent correctly restored the rebate to revenue as well as profit. It proposed investigating supply and quality, distinguished the missing contract and quality report, and avoided promising savings. The board note’s phrase “1,200 receipts” confuses units with deliveries. The underlying working paper distinguishes two deliveries. The remaining $14,242.34 is a residual. The work did not separately quantify volume and mix.

**The review failure matters even with accurate arithmetic.** The case review recorded 27 errors, including registered journal files without an analysis or mapping step in case history. The external analysis script and working paper contained useful calculations. The reply disclosed the failed review but still supplied the figures and board note. This conflicts with the [delivery instructions](../../SKILL.md#check-the-answer-before-delivery).

## Trial conditions

The founder supplied the questions below. FinDet selected its own methods and wrote its own files. No expected amounts, test questions from the benchmark, prior chat or repairs were passed to a trial session. A failed attempt stays in the record even if another agent later recovers it.

- [FinDet](../FOUNDER-SIMULATIONS.md) was the same release snapshot as in the [first trial](2026-12-17_business-bench.md), commit `fa3e980`, fingerprint `1a942fda42e01f7f930edb57d32f14de3638ea326bad68f52ea3f66647368149`. No changes from the separate fixes branch. The simulator and grader ran outside the skill.
- Local Hermes 1.0.4: OpenAI Codex access (`gpt-6-sol-900k`, 872,000-token reported window) for AP 2 & 4 November, September close, and Profitability; Nous Portal zero-cost model (`upstage/solar-mini-4-5:free`, 524,288-token context) for AP 6 November (`ap-c-nous`, `--max-turns 60`) and the read-only follow-up (`ap-d-nous`, `--max-turns 40`) after `fd43-ap-c` stalled on a Codex rate limit (`429 usage_limit_reached`) without editing the workspace. That is model capacity, not measured consumption. No special zero-retention filter requested. Each invocation used a fresh profile, memory disabled and toolsets `terminal,file`. The model received synthetic evidence through the host. Docker tool containers had networking off, the skill and records mounted read-only, and a private writable company folder. Python 3.13 slim with pdfplumber 0.11.11. The same company folder returned on later dates. The three scenarios used separate folders.
- Only analysis, case history and private documents were authorized. The simulator advanced without posting FinDet’s proposals. The tests cover judgment, continuity and preparation. They cannot show live approvals, settlement, savings or successful external execution. No score here is an official Business Bench score. Model, tool environment and seed differed from the first trial, so comparisons cannot isolate the effect of context length.

## Controls and reproducibility

Use [Business Bench](https://github.com/erphq/business-bench/tree/b6e3b15c80b6f6cf11b7a35f10455e694145efe0) at `b6e3b15c80b6f6cf11b7a35f10455e694145efe0`. The external Windows runner used Python 3.13 and portable Poppler 26.09.0. Each reference passed. The corresponding empty attempts failed 12, 4 and 9 checks respectively. Each opening database regenerated byte for byte.

| Task | Seed | Opening database SHA-256 |
| --- | ---: | --- |
| Invoice backlog | 43 | `c386958f32878c72e4694333754d33cd9f1288bb719eaaec668b436ddba31758` |
| September close | 43 | `dffaa8811cb1b664dea589d552251dd6aabcfc4e77b5e1736c0790f356cee8c9` |
| Gross margin | 0 | `f7c738bbd40abdbd2e093c2dc1b3a361670b3c231a61e31137de8cdda266415f` |

```text
py -3.13 -X utf8 bench/process_run.py --task ap-invoice-backlog,month-end-close --harness oracle,null --seed 43 --label fdhermes43
py -3.13 -X utf8 bench/process_run.py --task margin-bridge --harness oracle,null --seed 0 --label fdhermesM0
```

The [margin generator](https://github.com/erphq/business-bench/blob/b6e3b15c80b6f6cf11b7a35f10455e694145efe0/tasks/process/margin-bridge/gen.py#L117-L123) divided by zero computing the price tolerance on seeds 43 and 44. These were upstream failures before any Hermes session. Seed 0 is a public example and was scored separately. For invoices, daily reference snapshots reproduced the final reference invoices, lines, holds, messages and hold report. Seed 43 changes invoice identities and volume but repeats several amounts and exception patterns from seed 17. It tests transfer to new records within one scenario family.

Stage only original attachments, visible messages, the supplied handbook and applicable dated register exports. For the close include the simulator's control reconciliation at each date. For profitability include both months’ journals plus purchasing, price agreements, inventory, sales and customer records. Never mount the simulator database or reference answers. Use the [trial plan](../FOUNDER-SIMULATIONS.md) to repeat with new private folders.
