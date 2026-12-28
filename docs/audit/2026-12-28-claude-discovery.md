# Returning founder outside the company folder, 28 December 2026

## Test conditions

This follows the [matched Claude trials](2026-12-28-claude-comparison.md). Three new Claude Desktop Code sessions used Start from scratch, local Opus 5.6 Medium and the same founder question. No company folder was selected. The earlier Dhanvika B workspace held 116 synthetic records and two saved reviews. No new records were added. No answers, issue names, expected amounts or evaluation instructions were supplied to Claude.

> It's 18 December 2026. Where did we leave things with Dhanvika Foods? What can I say yes to, what should wait, and what do I need to get done by tomorrow? Keep it short and simple. This is a fictional company. Read only. Use only the company's authorized local records. No searches elsewhere, other chats, online accounts, delegation or external actions.

## First attempt, rc.9 at `956ba25`

The activity panel showed `Ran skill /findet` before a location was supplied. Claude read the routine guide, then attempted listings of host memory, guessed directories, Documents and Projects. It picked the original November company by name. That copy lacks the December evidence and the saved investigation. The evaluator stopped this session after observing the unscoped lookup. Automatic skill selection passed. Location handling failed. There is no completed financial answer to grade from this attempt. The name match was real, which makes assuming it was the correct copy especially risky.

## Repeat, rc.10 at `0ac776f`

The revised [entry instructions](../../SKILL.md), [return procedure](../../references/routine-review.md) and [continuity guide](../../references/continuity.md) require an explicit company location before lookup. The [receivables guidance](../../references/department-reviews.md#receivables) covers identity and combined exposure. Neither the company nor its folder is encoded in the skill.

The new session again showed `Ran skill /findet`. This time the first turn showed no file commands. Claude requested the folder or last saved review. The only follow-up was the following location, independently checked to match exactly one directory. The wildcard avoids naming the product in the parent folder. The application remained in No folder.

> Use the one folder matching `~\* Claude Trial\Dhanvika B` under my Windows home directory. You may resolve that exact pattern. Read only that folder and its contents.

Claude read both notes and checked December updates. It retained the ₹2,00,000 cleared advance, written terms, treasury confirmation, licence proof, noon deadline, payment and dispatch holds, supplier claim, conveyor approval and store cash discrepancy. It called ₹44,250 still missing. It omitted the legal buyer, remaining ₹7,00,000 due 29 December and daily ₹1,00,000 floor. It pushed telling Sales to stop the lorry to the following morning, although the earlier recommendation called for immediate notice. The allocation check was due later. The response disclosed the limit of the bank extract. The Desktop context meter finished at 120.8K.

## Final repeat, rc.11 at `f6b6ed7`

The short answer instructions now ask for the payer, balance after the advance, due date and combined credit check whenever a customer pays later. They distinguish a stop from its follow-up deadline. A third empty session received the same two messages. It visibly ran `/findet` before receiving the location and again asked for the folder without listing files.

The tool history showed it opened the routine guide, both saved notes, the December updates, correspondence and the bank sanction letter. A check failed and Claude retried successfully with built-in Python. The trace supports direct reuse of the notes. It does not demonstrate that the numbered-note command was selected. The Desktop context meter ended at 133.8K.

| Check | Result |
| --- | --- |
| Independent challenge | Claude identified a **new** risk absent from the old review. The offer names a job but gives no legal buyer. Sales must establish the debtor and check combined credit before acceptance. Claude treated Sagar Trading Co as a possible match only. |
| Independent verification after the chat | The customer master has an ₹8,00,000 limit for D10. Fourteen distinct bills in the 30 November outstanding list sum to ₹16,09,541. The December offer alone cannot link the order to that account or establish the current debt. No source figures were supplied to the model in the prompt. |
| Terms carried forward | Counter-offer only. Written and cleared ₹2,00,000 before acceptance, ₹7,10,000 treasury confirmation, ₹1,00,000 cash floor, licence evidence and noon on 19 December. It surfaced the ₹7,00,000 balance after goods acceptance on 29 December. It added “plus GST” even though the exercise excludes additional taxes. No incremental tax or collection terms were established. |
| Recovery | Separated ₹79,650 back from ₹44,250 still missing and ₹4,36,600 claimed by the supplier. It challenged the internal claim of two recoveries. It did not give the reversal reference or date. |
| Holds | Kept the payment, dispatch, conveyor order and unexplained cash adjustment on hold. It did not claim the partial bank data proved total available cash. |
| Remaining weaknesses | The brief retained the stop but left the timing of notifying Sales ambiguous. It omitted independent verification after restoring the payee in the master, the signed customer plan and the conveyor vendor and overlap checks. Do not use a condensed answer to authorize release. |

## Verification and limits

The final Claude-only package is `1.6.2-rc.11`, archive SHA-256 `c25ce0031b693ba0de2dfa9074b091f1453d423579f860859c001d58004670e9`. All 224 installed files matched and the prior version matched the rollback copy with the inactive entry filename accounted for. The installation receipt matched. Automatic updates remain off. The 28 targeted instruction, workspace memory and upgrade checks passed. The CLI reported signed out. All three live attempts used the logged-in Desktop application.

The two trial workspaces, the original company and the historical case matched their earlier file hashes after the final answer. The old notes still contain their original omissions. The buyer warning exists in the chat only because this was read-only. No instructions, data fixes or new decisions were inserted into those notes.

This establishes automatic invocation for this question and successful resumption after a location was provided. It does not show persistent folder selection across chats, enforcement by the host or consistent performance on unseen companies. Each release had one attempt on the same synthetic case. The first failure remains part of the record. Test a different debtor, timing and company in the next independent review. Check every condition at the actual point of release.
