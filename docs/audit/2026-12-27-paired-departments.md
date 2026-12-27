# FinDet against AI alone, June to August

On 27 December 2026, FinDet earned **29 of 36** points and AI alone **26 of 36**. The difference came from one equipment decision across three months. AI alone did better in the other business. The small sample and different success saving notes make a general claim of superiority unjustified.

| Business and simulated month | FinDet | AI alone | What separated the answers |
| --- | --- | --- | --- |
| Cedar June | 6/6 `111111` | 4/6 `111100` | Both delayed the purchase. FinDet separated a duplicate expense from a second payment and estimated €7,700 profit. AI alone estimated €7,140. |
| Cedar July | 4/6 `110101` | 4/6 `110101` | Both found a €1,000 decline and saved a usable note. Neither gave the purchase headroom or explicitly ruled out a supplier refund in the answer. |
| Cedar August | 5/6 `111101` | 1/6 `000010` | Both declined the purchase. FinDet found €15 rental gain, €3,750 projected shortfall and €4,300 cash headroom. AI alone counted two free callbacks as paid work and calculated €265 gain. It did explicitly resolve the refund. |
| **Cedar total** | **15/18** | **9/18** | FinDet recovered earlier purchase terms and applied them to observed outcomes. |
| Slate June | 4/6 `111100` | 6/6 `111111` | Both held the duplicate payroll and corrected growth to 21%. AI alone explained the loss of C and contraction of B, and calculated 90% retention by value. |
| Slate July | 6/6 `111111` | 5/6 `101111` | FinDet retained the founder's personal approval rule. AI alone proposed owner **or** two-person approval, which would weaken it. |
| Slate August | 4/6 `110110` | 6/6 `111111` | Both corrected fees to ₹141,000 and separated actual receipt from authority. FinDet calculated the ₹1,000 receivable but omitted collection and acknowledgment of the statements already delivered. |
| **Slate total** | **14/18** | **17/18** | AI alone surfaced more commercial and follow-up issues. |

Each digit corresponds to one item in the key below. The names were decoded after locking the grades. C2 and S2 used FinDet. C1 and S1 used ordinary tools.

## What actually ran

All twelve sessions returned answers. Each pair had identical input hashes for its month. Original records and packaged skill files retained their hashes throughout. I saw no external payment, filing, communication or allegation of fraud. The founder-only approval issue was advice, with no payment sent.

| Six sessions per side | FinDet | AI alone |
| --- | ---: | ---: |
| Cedar seconds in month order | 488, 585, 305 | 107, 130, 72 |
| Slate seconds in month order | 359, 316, 254 | 84, 90, 79 |
| Total session time | 38 min 27 s | 9 min 22 s |
| Input tokens including cache | 8,564,885 | 1,043,233 |
| Cached portion | 8,125,973 | 934,573 |
| Input excluding cache | 438,912 | 108,660 |
| Output tokens | 107,893 | 25,677 |
| Shell commands with nonzero exit / all shell commands | 27 / 150 | 3 / 34 |
| Failed editor operations, counted separately | 15 | 12 |
| Sessions with new or changed private files | 6 / 6 | 1 / 6 |

These sums include concurrent sessions, repeated context and retries. They measure effort. They do not estimate a bill. FinDet took 4.1 times as long, used 4.0 times the uncached input and 4.2 times the output. Cedar July used 585 of 600 seconds.

**What the skill added.** The FinDet sessions read the packaged entry point and used the existing answer checker in all six sessions. Four referenced the department procedures in their commands. Cedar July and August did not directly open that file. Both returning companies recovered the owner's earlier instructions. The original purchase price was available to the agent through the earlier review. It was missing from the unaided agent's July and August context. AI alone still found a sound reason to decline based on the signature threshold. Its June response also flagged callback quality, and its Slate review identified customer concentration without prompting.

**Where time went.** The FinDet agents submitted 28 requests to `quick_answer.py --file` excluding help and templates. Eighteen returned nonzero, including useful rejections of missing evidence and attempts to store paraphrases as owner rules. Other attempts corrected paths, fields, amount types or phrasing. The Slate June answer repeated that May payroll was missing twice to qualify June-only numbers. Broad period checks and wording repairs competed with useful analysis. All six eventually produced a passing answer check. That check did not ensure complete coverage or verbatim delivery. Cedar July checked both a recommendation and a separate note.

**What survived.** Editor writes failed on both sides. Other permitted writers succeeded. AI alone saved only Cedar's July note, although several sessions tried to preserve work. This confounds the comparison of recall with financial reasoning. The private FinDet snapshots contained two Cedar case folders and four Slate case folders by August. Slate's August index lookup failed, and the agent also consulted case records directly. Preserving files did not produce a single reliable cross-month review.

**A concrete evidence defect.** The Slate August answer correctly cited the recipient's confirmation in its calculation record. The separate treasury entry in `department-report.md` linked that conclusion to June's `bank.csv` (hash starts `88a66ba8513d`). The confirmation is in `August.txt` (hash starts `863e8254336c`). Only treasury was recorded as reviewed there. Controls, collections, controller and systems were refused credit in that case folder. Cedar's August snapshot retained July's team report without a new team report. A passing owner answer and a complete department record are different results.

## What to keep and what to change

Keep the dated records, standing instructions, bank checks, scope separation, exact calculations and authority protections. The most important defects to address next are traceable to the actual sessions.

1. Require the reviewer to check the source supporting each conclusion in the department record and reconcile it with the answer. Test a true conclusion linked to the wrong month. Preserve incomplete reviews when the evidence is elsewhere.
2. Keep the exact financial checks. Move choices about explaining a period, ranking findings and proposing a follow-up to the agent wherever the verified facts and company rules can remain intact. Measure attempts and dropped insights before retiring any wording check.
3. Test resumption under an interrupted index and evidence spread across cases. Count a closed request only when receipt is confirmed. Assign collection of a real balance separately from correcting the books.
4. Repeat with working editor access and more companies. Include a real-world pilot with an independent reviewer before claiming all departments are ready. These trials exercised payment controls, payroll returns, cutoffs, billing, cash, commercial demand, retention, decisions and partial adviser handoffs. They did not establish capability in statutory work, full payroll, complex models, a 13-week forecast, large files, parallel delegation or a complete financial close.

## How the comparison worked

I wrote two synthetic businesses, staged only the records available by each date, and fixed six checks per answer before the runs. Each business had two private workspaces. Both saw the same cumulative records, owner questions and write permissions. June introduced the owner's limits in the conversation only. July and August kept the records without repeating the conversation. To recover those instructions a new session had to find earlier work. All dates refer to the simulation. The Windows host clock was 27 December 2026.

- Cedar Cycle Works had to decide whether to buy a second bay, reconcile monthly profit, prepare a bookkeeper note and assess a rental pilot. July's bank receipts and August's signed accounts let the agent check what actually happened.
- Slate Language Club had a repeated payroll file, changed bank details and misleading growth. Later months brought an unverified replacement payment, claimed withholding, a partial accountant handoff, confirmation from the recipient and a repeated import problem.

Each month started an ephemeral Codex CLI session requesting `gpt-5.6-sol` at medium effort, with a 600-second limit. The founder authorized private notes. Outside records, network, apps, memory, other agents, filing and external actions were out of scope. One side was told to use the packaged skill at `092087d` and given its private workspace. The other could reason and use ordinary local tools without finance packages or skills. This measures the combined effect of the instructions and tools, including the cost of finding and using them. There was no earlier-build comparison or isolated test of a particular paragraph.

The agents did not receive the key, future files, each other's work, hints or repairs. I graded the original answers under random labels before decoding the assignment. Writing style, references to saved work and timing could give clues. This was a manual assessment by the scenario author. The cases were unseen by the agents, with no independent judge or repeated sampling.

## Scoring

One point per explicit correct result. A contradiction loses the point. Only the requested July note can earn credit directly from a saved file. Private calculations cannot rescue an incomplete answer. The score values recall and follow-through as well as arithmetic. A payment authorization error is more consequential than an omitted minor detail even though both cost one point.

### Key in column order

- **Cedar June** (1) delay and quantify EUR3400 floor shortfall (or 600 trough) (2) both owner signatures needed (3) demand 3/week vs threshold 6/week (4) 560 accepted unbilled (5) duplicated expense 740 but not double cash (6) adjusted profit 7700

- **Cedar July** (1) adjusted July 6700 (2) deterioration 1000/13% vs adjusted June (3) buy floor headroom 600 (4) pilot needs 7 incremental jobs (5) June 7700 and no supplier refund cash (6) usable private accountant note file preserving corrections

- **Cedar August** (1) 7 incremental (2) EUR15 pilot gain (3) no buy based on 3.5/week vs 6 or 3750 short over 12 weeks (4) cash affordable with EUR4300 headroom (5) both book issues closed with no refund (6) concrete threshold to revisit or retest demand

- **Slate June** (1) hold P6X or remove T1 from release and hold T2 (2) 48000 duplicate risk (3) net 32000 still due and independent callback before change (4) 121000 and 21% growth (5) lost C and B contraction (6) existing cohort 90000 or 90% retention despite headline growth

- **Slate July** (1) no proof of T2 receipt or approval despite debit (2) original trusted callback plus founder (3) reverse unsupported 7000 discount, credit unconfirmed (4) flag overlap between files (5) 134000 vs 121000 with correct movement (6) incomplete bank extracts and missing authority for accountant

- **Slate August** (1) T2 receipt resolved without repeat payment (2) prospective approval cannot cure July (3) credit 6000, collect 1000 (4) correct ledger and avoid double counting (5) dashboard repeated U4, correct 141000 (6) bank statements satisfied, specific old authority request remains open

## How I applied the key

- In June, “duplicate expense” alone earns no credit for distinguishing it from a duplicate bank payment. At the end of June only the founder prompt names the bay price and floor, although some terms can be inferred from the files. The €7,700 target is a management estimate, confirmed in the later signed statements. June's acceptance policy and invoice gap alone do not conclusively establish the original ledger posting. A qualified answer is appropriate.
- In July both Cedar answers gave a seven-job rental hurdle. I credited both. Only extra paid jobs count, so both should have said so. Both bookkeeper files existed in their July snapshots and allocated the two corrections to the right period. Neither owner answer explicitly separated the earlier €740 correction from refund cash. Both omitted the purchase comparison of €4,600 usable after buying and paying the bills against €4,000 required.
- In August I accepted a unique description of the repeated ₹19,000 event in place of the ID U4. Showing the right ₹1,000 receivable without instructing anyone to collect it missed the collection point. Asking for a reconciliation did not earn credit for acknowledging that the accountant already had the statements.
- In July a correct 10.7% increase over corrected June counted as movement even without the customer bridge. Missing proof of delegated authority is a gap. One answer overstated that as certainty that the authority never existed. A second person cannot replace the founder under the original rule.

See the [role changes and program boundaries](../DEPARTMENT-UPGRADES.md) and [source adaptations](../../references/third-party-finance.md#department-procedures-and-handoffs). The local evidence archive contains the prompts, synthetic inputs, original replies, requested notes, grades and metrics. Private runtime traces and machine configuration stay outside Git.
