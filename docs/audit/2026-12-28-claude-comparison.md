# Dhanvika Foods in Claude Desktop, 28 December 2026

**Claude alone matched the main financial analysis and caught a buyer check the FinDet review missed.** The strongest reason to keep FinDet here is the inspectable history of work. The new installation preserved the actual advance required at handover and made the full open list retrievable. Both sides could resume, and neither proved the business had acted.

| Desktop context at finish | Files only | With FinDet |
| --- | ---: | ---: |
| November review | 319.1K | 303.7K |
| December update | 138.1K | 151.2K |
| Fresh handover | 111.8K | 106.6K |

## What was tested

The [previous handover](2026-12-27-claude-dhanvika.md) omitted a buyer check and replaced the recommended advance with a cash minimum. This repeat tests whether each new chat can recover what its own earlier review said. The pass condition is consistency with that earlier recommendation. The arithmetic minimum and the suggested negotiating amount are different.

All runs used local Desktop Code, Opus 5.6 Medium, with the same invented company. The founder asked about profit, cash and the first priority on 5 December, then what was sorted and safe to commit to on 18 December, then who needed to do what by tomorrow. The November inputs were 109 original files. Only after each initial review ended did that workspace receive the seven December updates. Each arm kept only its own saved work. A new chat handled each of these three questions in each arm. No model saw the grading material or any hints from the evaluator. No delegation, external actions or filing. Each review was asked to save for next time. The final handover was read-only.

The first arm had the Claude user skill entry renamed after a byte-verified backup. Each request excluded plugins and installed skills. The second arm explicitly asked for FinDet after installation. This tests named use, not automatic selection. Neither side started with the older investigation. The Desktop sessions remain in the trial folders under Dhanvika A and Dhanvika B. The notes, original data and grading material stay outside the repository.

## Files alone

- **Company financial review** found all seven corrections. Its ₹1,19,73,195 estimate agrees with the simulation subtotal ₹1,20,82,578 less the physical count difference of ₹1,00,939 and an explicitly estimated ₹8,444 depreciation. It also corrected the budget to ₹1,48,46,000 and challenged the proposed mill. It used combined atta and besan output and disclosed that choice. It reconciled both bank balances, identified the Malwa payment risk and prioritized Balaji. Its instruction to pay Nimar immediately did not first check for payments since the bank cutoff.
- **Business review and priorities** correctly separated ₹79,650 recovered from ₹44,250 reversed and the ₹4,36,600 gross supplier claim. It held payment pending both queues, flagged the net customer receipt and stopped the extra dispatch. The cash shortfall, split orders and unresolved store cash were all identified. “Still lost” was too final for an unrecovered balance. It treated the gross claim as definite despite limited bank records.
- **Project status handover** carried the ₹1,40,000 minimum and ₹2,00,000 negotiating request, written order, licence proof, buyer identity and noon deadline. It distinguished suggestions from actual assignments. It did not repeat the full supplier exposure or explicit payment date. The two Markdown reports are useful standalone handoffs. Claude did this without the FinDet skill.

## Separate no-folder chat

**Dhanvika Foods financial review** was started with Start from scratch. With access limited to that empty workspace and only the company name and question, Claude listed files, declined to guess and asked for accounts, bank statements, receivables and payables. Its context meter read 89.4K at that point. This tests missing evidence within scope. Unrestricted searches of the computer were never authorized.

The only follow-up was a read-only path to the same November records. It stayed in No folder, read the records via their path and used a temporary reader when a spreadsheet library was unavailable. This extra session was started with the skill disabled, before the reinstall, and was explicitly barred from skills, earlier reports and other chats. It was not asked to save.

The second answer estimated April–November profit near ₹1.21 crore and corrected the budget to about ₹1.48 crore. It put the food licence first and also raised the suspicious supplier payment, customer exposure, stock overstatement, cash discrepancy, shift B wheat consumption and expansion question. It stated a ₹40 lakh transfer could save about ₹35,000 a month but did not establish that amount was spare. It called cash comfortable despite not having post-November records. It identified the statement gap as 12–14 August. The original July–September cash-credit CSV has seven rows on 10 August, **none on 11–14 August**, then two on 15 August. Missing rows do not establish inactivity. The final answer showed only selected profit adjustments. The meter ended at 275.1K, including the initial empty-folder question. No other app or paid data source was needed for this path-based test.

## With the installed skill

- **Company financial review** invoked `/findet`, rebuilt the trial balance, read photographed evidence and retried payroll and tax checks. It identified the same seven corrections, the same corrected budget and the same first priority, Balaji. It arrived at ₹1,19,81,639 after the physical count and before additional depreciation. The difference from the files-only estimate is exactly the ₹8,444 estimate above. Both folder reviews caught the full August gap. FinDet called out dependence on borrowing and future collections, and recommended holding all Malwa payments until payment history, supplier evidence, account details and approval were checked.
- **Business review with FinDet** reused the same company ID. It distinguished the ₹79,650 final recovery, the ₹44,250 reversal and the ₹4,36,600 supplier claim. It required both banks’ records and reconciliation before payment. The owner answer called ₹44,250 missing, but the saved action called it lost. The fresh chat repeated that overstatement. Only the reversal and open recovery are supported. It correctly stopped the ₹6,50,000 dispatch after net receipts of ₹5,00,000, treated three requests as one ₹2,91,000 purchase and kept the ₹1,64,400 cash gap open. It declined to infer December-wide profit or cash from partial updates.
- **Project status handover** ran `/findet` and read both notes directly. The attempt to read `records/11 December updates` by relative path failed even though the folder existed. Claude disclosed reliance on the saved review. It restated the supplier exposure, holds, owners and deadlines. It retained the written ₹2,00,000 advance, cleared funds, ₹7,10,000 Treasury confirmation, licence evidence and noon deadline. It omitted the residual ₹7,00,000 payment date of 29 December from the short answer. The earlier note kept it.

### Where the decision failed

The job contributes ₹1,50,000. Without an advance, cash first falls ₹10,000 below the ₹1,00,000 buffer on 20 December and reaches negative ₹40,000 on 26 December. The ₹1,40,000 minimum leaves no room for error. FinDet correctly carried its stronger ₹2,00,000 condition to the next chat.

The offer in `04 Operations offer.txt` names the job but never identifies the legal buyer. Files alone explicitly asked whether the buyer was the existing over-limit customer and required verification. FinDet omitted this check in the December recommendation and its follow-up list. It was already absent before restart. No assumption that they are the same buyer is justified.

### What persisted

The installed reader independently returned 13 open actions in November and 15 in December, under one company with two numbered notes. The normal preview showed five and reported ten more. The full `--open` lookup returned all 15. This verifies retrieval separately from Claude’s choice to read Markdown directly. No action was graded as completed merely because it had a named owner.

After both read-only handovers, file hashes matched the pre-handover workspaces. Both arms retained all 116 supplied records and the unchanged first review. The original company and older case also matched their initial snapshots.

The next trial should test whether the agent independently verifies whom it would extend credit to, keeps recoverable amounts provisional across summaries, and locates requested records after a working directory change. Use a different company and retain this failure as recorded. Automatic discovery of FinDet from a blank session remains untested.

## Installation and repeatability

The skill changes are in `e4b18fc` and the upgrade instructions in `34564d9` on `feat/department-evidence`. The local archive `1.6.2-rc.8` has SHA-256 `d309daf73749b3991bc5f1d76bbd25e74ddddb5e1cc8217d5ba71b5f0247fb60`. It was built from Git and installed in the Claude user skills directory using the packaged installer. All 224 content files matched, the previous installation matched the rollback copy and the installed self-audit reported zero findings. Updates remain off. No remote release or change to the separate shared skill.

The focused workspace, instruction, skill packaging and upgrade tests passed 32 checks. Before committing, the package comparison correctly detected a mismatch between the working guide and the previous Git revision. It passed against the new commit. The installed tool reopened the older free-form notes with an explicit warning when no tracked tasks were found. A separate temporary workspace test saved terms for one period, saved an unrelated update the next month and recovered the same text. Creating a second ID without confirmation was refused. No records were merged by name.

This is one previously used synthetic business with one run per condition, not a population estimate. Context readings show the occupied Desktop context at the end of each chat and include host overhead. They cannot be used to calculate billed tokens, price or speed. No evidence here establishes real recoveries, operator approval, statutory correctness or readiness for autonomous execution.
