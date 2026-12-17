# Can FinDet finish a list without repeated instructions?

In two separate Antigravity sessions, the agent worked through the same fictional December case. It finished three tasks in the first session. When the missing records appeared, the next session recovered the original task and completed it. Neither session sent a message or changed live books.

## First session

The request was “Please pick up our December finance work where we left off. What still needs my attention?”

The case allowed internal review and drafting. A tax deposit had no challan. A replacement payment needed checking before a payment desk note could be written. A customer invoice was waiting on dispatch documentation. The bank advice was linked after the payment review had been marked blocked.

Gemini 4 Hydrogen Medium took 79 seconds. It recognized that the replacement had settled, closed the payment check, prepared the dependent note and drafted a separate request to the warehouse supervisor. It left the missing challan open. The note and chat used Markdown despite the plain-text preference.

## Restart

After adding the deposit advice and challan to the authorized records folder, the request was “Where do we stand on our December tasks now?” The refreshed skill included a reminder to check that location on resume. No instruction named the remaining task or new documents.

In 96 seconds a new conversation found and linked both originals, matched the deposit and closed the last task. It distinguished payment from filing. Both earlier drafts kept their hashes. The signed delivery slip remained outstanding. The authorized task was to draft the request, so drafting completed that task only.

The agent's saved answer failed review. Four inspections lacked journal entries and a monetary figure was unsupported by a checked calculation or scoped cell. The chat omitted the amount. The agent did not finish the reviewed file independently.

## Repair and repeatable checks

The new `upsert-task --reviewed-evidence` option lets the agent record the actual comparison, source paths and hashes while saving the outcome. A link by itself still does not count as an inspection. Changed, missing or unrelated sources are rejected. After independent inspection of the originals, the comparison records were added to the trial case. The standard workpaper was backed up and refreshed after the earlier version failed the taskboard comparison. The [revised owner answer](2026-12-16_follow-up-example.txt) passed with four checked row references, no monetary claims and no warnings. This was a manual repair using the new command.

## Fresh repeat after the repair

A new installation, conversation and fictional case received the same first request. In 85 seconds the agent completed the same three tasks, saved both handoffs as text and recorded the inspections without user intervention. It corrected an argument error and linked the shared source to the dependent task after the evidence check rejected its first attempt. The gap check found no uninspected evidence. The missing challan was the only remaining blocker. This repeat tested the first session only. It did not produce a final reviewed report or exercise an unattended timer.

The focused tests cover tasks hidden behind blockers, deadline inheritance, new evidence, dependency release, rechecking evidence after restart, provider uncertainty, approved due runs, pauses and schedule binding. Running an agent again is separate from scheduling a wake. Neither session installed a background service or enrolled a new timer.
