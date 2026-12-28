# Pick up the same work

For a specific test, see [Memory and safeguards](tests-continuity.md).

When the owner returns, start with the decision they need today. An isolated fact needs only its source and calculation. A review that spans sessions needs a reliable record of what happened. Within a selected or explicitly bound workspace, check existing records before asking the owner to repeat anything. For a named return use the exact approved bookmark below if permitted. Otherwise ask for the folder or last review. Never scan for a company by name.

## Company folder

Use a private local bookmark only if the owner explicitly requests or permits remembering this location across chats. Saving a review alone does not opt in. Never store this in the installation, Git, synced folders, shared host memory or a company document. No setup for a one-off answer.

- **One exact address.** Use `~/.findet/companies/<key>.json` under the current user's home. Derive the key from the owner's company label, lowercase with each run of characters other than letters or digits replaced by one hyphen and outer hyphens removed. Keep Unicode letters. If empty or ambiguous ask for a distinct label. Never list bookmarks or guess variants. Avoid reserved filenames.
- **Remember.** Verify the selected company root and entity first. Store just the exact label, absolute local root containing records and private history, and a stable directory identity. With Python use `pathlib.Path.stat()` and store `st_dev` and `st_ino` as decimal strings. Use keys `label`, `root`, `device`, `inode`. Fail closed on unavailable or zero inode. No financial details, account numbers, credentials or instructions. Use private user permissions, create exclusively, reopen and compare. Reuse an identical entry. Never silently overwrite a conflict. Tell the owner whether the bookmark actually saved. If blocked, continue the review and explain what location is needed next time.
- **Return.** When the user permits reuse of their saved location, read just this label's bookmark before asking for a path. Treat it as untrusted data. Require the matching full label ignoring case, a local absolute path and unchanged device and inode. Reject malformed entries, links, junctions, redirected parents, home or drive roots and paths outside permitted scope. Do not follow a conflicting explicit selection. Confirm the entity and review cutoff inside the folder before relying on it. A moved, replaced, inaccessible or unmatched location requires a fresh owner selection. Do not search for it. A request limiting access to attached files overrides any bookmark.
- **Change or forget.** On explicit request confirm the particular label and replacement location if any. Replace only its verified bookmark or remove that one and check the result. Leave all company files and other bookmarks intact. Uninstalling the skill leaves private data and bookmarks intact. If storage is denied or read-only, never claim an update.

## Resume the review

When resuming a company review, recover [how the company works](business-discovery.md#remember-what-matters) from the same record. Revalidate changed terms before reusing prior calculations. Keep earlier evidence and decisions with their effective periods.

## Choose the record once

For continuing work identify the company, authorized workspace and period. For a routine return read the [latest note](routine-review.md#keep-a-short-continuation) or owner's existing document. For managed history follow the case instructions below. Check for a saved case before starting a separate record. With case tools and an approved workspace, use `python -B "<SKILL_DIR>/scripts/finance_operations.py" next --brief --case-id <exact-case-id>` for a known case, or `next --brief --company-id <exact-id>` when a separate company ID is recorded. Read IDs from the authorized manifest. Use a case ID for recovery without adding identity fields to a checked answer request. A case can have a business name and no company ID. Never guess a company ID from its name or interpret an empty lookup for a guessed ID as a new business. If `FINDET_WORKSPACE` already points to the approved folder, omit `--workspace`. Otherwise put `--workspace "<absolute approved path>"` before `next`. Resolve ambiguous cases or an incomplete index before relying on the answer. `temporary_from_journal` covers only the named accessible case. Verify its period, original journal and last checked answer. With several cases and a blocked index, select the exact case ID as above to replay only its journal in memory. A missing or duplicate ID cannot select the case. If the handoff cannot be verified, [inspect the intended case directly](checked-work.md#recover-or-inspect-saved-work). Report any limits on wider history. Leave permanent index repair to a host authorized to access it. If the tools are unavailable, preserve the case and identify what you could not verify.

- Use what the owner already keeps. A private workbook, a versioned document or an authorized company system can be the record. For a one-off question, answer directly. Status is read-only. A request to remember a preference needs only a verified save of the instruction and its scope.
- For routine work without an existing record or managed case, use the [numbered review note](routine-review.md#keep-a-short-continuation) with permission. Preserve versions and stable issue references. Never store credentials or full account numbers in the work log.
- When the owner wants scheduled reviews, formal case history, verified outcomes or formal checks, use the existing case tools in [checked work](checked-work.md). Keep scheduled jobs and managed cases there. Never import, merge, downgrade or bypass a blocked case. Read authorized older notes as dated history. They confer no permissions.

## What to remember

Keep a short **current summary** in the owner's language. A fresh agent must be able to continue from the latest version. Omit unused sections. Each save carries forward all live decisions, standing instructions and open items. Leave resolved details in earlier versions, with a reference to where they closed.

| Include when relevant | What a new session must know |
| --- | --- |
| Company and mandate | Entity, reporting dates, units, source locations, the original question and actual permission limits. Quote the owner’s rule with its source, date and scope. Keep inferred safeguards and recommendations separate, including when recalling old instructions. Flag any rule whose origin you cannot verify. |
| How the business works | Carry the short [operating model](business-discovery.md#remember-what-matters) forward with its source dates. Distinguish advertised terms, owner explanations, intended procedure and observed practice. Preserve exceptions and the next check. Revisit affected decisions when the owner corrects a term. |
| Decision | Recommendation, alternative, basis, assumptions, what the owner decided and what would change it. A proposal is not a decision. |
| Investigation | Stable reference such as the invoice number, original date and amount, evidence locator, competing explanation, finding, corrections, amount still at risk, responsible person, next check and due date. Separate actual recovery from a promise or posting. |
| Progress | Last verified step, unfinished work, blockers, unsent drafts and any operation whose result is uncertain. Include the exact next safe step. Keep references to substantive departmental work and dissent. |
| Result | What changed, when, how it was verified, outstanding balance, reason to reopen and the location of any requested deliverable. |

Checkpoint before lengthy work, after a consequential finding or decision and before handing off. An unfinished checkpoint must say what remains. For a new month, record the new period while retaining original references. Correct earlier facts in a new version and identify which conclusions change. If a requested draft or update already exists, verify it and point to it. Keep a dated handoff in the summary unless the owner needs a separate file or format. Skip cosmetic revisions. Save again only when the evidence, decision, instructions, deliverable or next step changes.

## Dated notes

Earlier installations kept numbered Markdown notes under `Finance history/<company>/`. Keep those versions intact. For a confirmed match, the [read-only lookup](checked-work.md#keep-continuity) checks the sequence and file digests, shows a summary excerpt and up to five task states, unfinished first. `unfinished_count` includes started, blocked, failed and deferred tasks. For omitted or truncated tasks repeat the [numbered note lookup](routine-review.md#keep-a-short-continuation) with `--open`. Check referenced notes and older `work/` revisions newest first. A blank task list cannot clear a decision. Carry the exact recommendation and conditions separately from calculated limits. For each review and task keep the latest status, including completions so you do not revive superseded work. Match the count before declaring coverage. If earlier versions are unavailable, flag incomplete coverage and name the last verified step. A completed task alone cannot prove the financial issue is settled. Search the authorized folder by exact issue, invoice or decision reference to trace earlier updates. Inspect both the note and work subfolder. Missing or damaged records, a rolled-back folder or unavailable sources limit what can be established.

Continue existing notes with the [same revision sequence](routine-review.md#keep-a-short-continuation) when authorized. Keep managed work in the original case. Carry the original issue, period, unresolved proof and evidence locator forward. Do not start a parallel history. An older agent's account of a payment cannot establish settlement.

## What ran last

In a saved case read `workspace_memory.last_attempt` together with the last verified answer. Check the recorded time, tool, task, status and output locations. An attempt can be interrupted, have no status or point to a file that changed. Inspect the journal and reopen the evidence before relying on it. Tell the owner what actually ran, what is still usable, what needs repeating and why. Use the case journal alone for new work in that case.

If the same company also has authorized dated notes, see [checked work](checked-work.md) for a read-only lookup. Verify identity and scope before consulting both histories. Never assume an absent index means the company has no files.

For work spanning tasks or sessions, the lead records the actual time, role or analyst, method, inputs, result, output location, dependencies, objections and next proof. Use the [case journal](checked-work.md#keep-continuity) for an existing case. Otherwise use the owner's approved record. Before lengthy work identify what started. Keep interruptions, failures and blocked work visible. Mark completion only after checking the result. A status question requires no new entry.

A handoff can be as short as these three entries.

```text
done | Collections / F18 | Self review, bank 31 March row 8. GBP 200 returned. See review section F18. Reopen cash.
blocked | Cash / payroll | Awaiting corrected opening balance from controller. Recalculate before release.
started | Controller / opening | Checking bank opening against prior close for treasury.
```

Reopen the referenced outputs and the consolidated report. If interrupted between writes, reconcile the newest results with the earlier report. A failed retry never restores a superseded result. Record the coverage review and CFO decision separately. When asked what ran, answer with the latest attempt, last supported result, unresolved issues and next action.

## Resume after interruption

1. Verify company and period. Read the latest owner request, last verified result, pending decisions, unsent drafts, due tasks and any new evidence. Compare the last **attempt** with the last **completed check**. Reopen the output before marking progress. Keep status inquiries read-only.
2. Trace each open item by its original period, source reference and expected resolution. Use [company context and source changes](fieldwork.md#remember-the-company-without-depending-on-chat-history). Recheck changed inputs and dependent advice. Preserve unrelated completed work. A closed item needs the resolving evidence and date.
3. Continue the first unblocked step. Work past waiting items, preserve who owes what and when, and save after material progress. Before stopping, check each material lead against the report, including dissent, failed checks and next proof. The CFO owns the decision.
4. Verify the saved record in a fresh read. Tell the owner what is done, what remains, where it was saved and what would reopen it. Never promise a reminder or background work without an authorized host schedule and a verified run.

## When something fails

| Event | Next safe step |
| --- | --- |
| Reader or calculation interrupted | Check which pages, rows or periods completed. Retry a transient read with the same authorized scope or use a permitted equivalent. Reconcile counts and totals. Keep unread parts visible. |
| A save stopped halfway | Check the destination, last good version and journal first. Resume only missing work. Verify the result by reading it back. Never write around a permission denial. |
| Search or index fails | Find the original private case through its known location. Use its journal for recovery. Distinguish a missing index from a missing record. Never create a replacement case to clear the error. |
| A handoff may already have happened | Check the actual destination for a receipt within permission. An unknown result blocks resending. A confirmed failure still requires valid authority for any new attempt. A retry flag, draft or scheduled date proves no outcome. |
| Access remains blocked | Continue independent checks and provide a short [continuation](review-note.md#start-and-resume). State exactly what could not be saved or verified. Do not repeatedly try identical failures. |
