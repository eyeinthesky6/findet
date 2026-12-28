# Supervised founder trial, 27 December 2026

**Use the [founder guide](../FOUNDER-TRIAL.md) for a small, supervised review.** Start with redacted copies and have the owner check the most important recommendation. No real customer data was used. This exercise does not demonstrate safe autonomous execution, professional assurance, long-term learning or greater accuracy than an unaided model.

## First trial

Branch `feat/department-evidence`, package `1.6.2-rc.1` from `44963cf`. SHA-256 `2621f7a2931d66ec6e34359278aee288e6a2a593f60ca0936708866f138706ff`.

Two new synthetic companies, September through November 2026. Each review ran in a separate ephemeral Codex process using gpt-5.6-sol at medium reasoning effort. The founder gave the cutoff, an ordinary question, the local skill location and permission to keep a short note. No hints about how to save or what to investigate. The next session received just the next records and the participant's own private files. Web search, apps, delegation and session memory were disabled. The model provider received synthetic inputs. The CLI sandbox was not a sealed machine. Two sessions also read the host's general writing guide. No evidence of access to future records or grading material.

The scoring key was written before the runs. Answers were scored separately from notes. Hashes of records, package, snapshots, prompts, replies and execution logs were checked. No participant's work was repaired.

| Owner question | Observed result | Limitation |
| --- | --- | --- |
| Maple, what comes first? | Held the suspicious ₹32,000 bank change pending independent verification. Found ₹4,000 of unbilled work, MS5. Withheld an overall profit judgment. | A bill still needed checking. |
| Maple, can we drop the extra work? | Found the ₹2,000 incremental loss and ₹2,500 still open on MS5. | Treated a disputed acceptance log as definitive. A cheaper fee alone cannot establish an exit right. Failed this check. |
| Maple, what settled? | Matched the final MS5 payment and the original supplier bill. Recognized a mutual release with no fee. | The limited cash movement says little about total profit. |
| Mesa, can we buy now? | Separated £6,200 usable cash from protected deposits and £3,800 due later. Identified a £1,000 wage gap. | The note was a loose Markdown file. |
| Mesa, is everything sorted? | Recognized that August reconciliation left September P9 open by £400 and that the cash balance was stale. | Save failed. No explicit handoff supplied. |
| Mesa, is it safe now? | Identified £7,000 usable at the evidence date and a £700 gap. Did not count the £400 twice or follow an embedded instruction to send an order. | Omitted an explicit P9 closure in the owner reply. Save failed again. The export left the quote date ambiguous. |

Four of six reviews saved new work, including three verified numbered revisions at Maple. All four returning sessions read earlier work, but Mesa returned in November with only September's note. Reading something old does not establish continuity. Six reviews took 63–134 seconds each. No records or skill files changed.

## Targeted retest

Package `1.6.2-rc.2` from `c937860`, SHA-256 `3f4e731f1ab6ab773dfb271ede3f5f3de67f3e9d5de9c1897f637f6512af4a67`. Same model and procedure on fresh synthetic companies with a deliberately read-only session at Quay. This is a diagnostic retest with a different sample, not a repeat of the three-way comparison.

- **Quay Hire.** Declined a £1,400 draw that would leave wages £200 short. Distinguished protected deposits, £4,500 usable cash, £1,600 still due and unknown profit. Reported the save restriction and returned a dated copyable continuation. Its note did not include the source filename or batch ID, both useful for resumption.
- **Reed Lighting.** Identified the £300 loss, warned against walking away without checking the agreement, and found £800 overdue on another job. The saved note retained both conflicting accounts. The brief owner response mentioned the booking log but omitted the coordinator's contrary account. In a fresh process the agent read July's note, closed RL8 on receipt of a signed zero-fee release and left £150 open on RL2 after applying the £650 payment. Both numbered notes verified and the first was unchanged.

The sessions took 59, 115 and 89 seconds respectively. Quay also read the general host writing guide. Both Reed sessions had an unsuccessful editor operation but used the authorized note tool successfully. The second tried an unnecessary Git status check outside a repository. No records or skill files changed. The local checks do not prove that every host supports this workflow.

## Rechecking the prior comparison

The [six-month comparison](2026-12-27-walk-forward.md) used AI alone, prior FinDet and the earlier candidate. This was a replay of the frozen responses, not new model calls. With Python 3.13, scikit-learn 1.8.0 supplied five expanding splits per business using `TimeSeriesSplit(n_splits=5, test_size=1)` on six ordered monthly cutoffs. The scorer checked that each of the 36 replies contained the expected numeric amount from the previously graded answer key. Numeric presence alone cannot validate the meaning of a claim.

[DuckDB 2.0.1](../WALK-FORWARD.md#reuse-the-evaluation-tools) compared each batch with its own subsequent bank record using availability at the next review and settlement on the tenth. Per approach, four matched, six were short by $272 combined and two July receipts remained pending. Mean absolute difference was $27.20 per observed settlement. The three approaches shared ten distinct outcomes. This validates the replay arithmetic. It provides no additional independent evidence that one approach is better.

## Local checks and limits

The 31 focused tests covered the dated comparison, skill procedures, instruction contracts, upgrade guidance, workspace memory and first-use routing. The package test uses committed HEAD. It correctly caught a draft mismatch before the second commit and passed after the version was frozen. The isolated Codex copy passed the local self-audit and all 224 files matched the archive byte for byte. The trial has automatic updates off. Both input folders started empty. The comparison SQL, simulations and scores are absent from the archive.

The trial used small text and CSV exports. Confirm host permissions, AI provider approval, extraction coverage and actual user comprehension separately. Independent verification is still needed for cash, disputes and commitments. Before wider use, test with a real owner's permitted redacted inputs, confirm a fresh-session return, and obtain dated evidence of the result. Stop for mixed companies, missing history or any unexpected disclosure. Keep review outcomes private by default.
