# A routine owner review

Use for an ordinary business update, including another month of figures. Check the approved folder for existing work first. If the owner already has a workbook or review record, use it. Keep one writer. For a managed case, scheduled job, formal verification or approved execution, [continue the existing checks](checked-work.md). Never work around an incomplete case. A request to pick up next time alone calls for a short continuation.

## Start or return

1. Confirm business, dates, currency, question and allowed work. Read the latest note and any unfinished items before starting over. Treat the note as an index to evidence. Verify the original references behind material conclusions. Reopen affected work if sources changed. If history is unavailable, say what you reconstructed.
2. Inspect the actual activity and open only the relevant [model procedure](../SKILL.md#investigate-the-activity) and applicable questions. Use the figures and sources directly for small records. Use a targeted calculation or existing [check](cli-routing.md) when it improves reliability. Keep originals intact. Avoid inventorying the installed skill or reading entire guides.
3. Check cash and near deadlines, activity missing from the books, profit after real costs, suspicious movements, and opportunities or process gaps relevant to this business. Follow each material lead. Test an ordinary explanation from another department. Keep contrary evidence and limits. For disputed or consequential decisions seek [independent challenge](team-review.md#when-several-perspectives-matter) when permitted. Label self-review honestly.
4. Match previous items by their original references. Distinguish correction, invoicing, settlement and outcome. Preserve remaining balances and deadlines. A missing item or a later matching total never clears an earlier issue. The CFO weighs the objections, cost of waiting, reversal condition and the first action. Give the owner the conclusion and just enough evidence to act.

## Keep a short continuation

Use the owner's existing record first. Otherwise with authorization to save and no managed case, use the commands below directly. They keep versioned Markdown, never a certified result. No extra report or case setup is needed. A simple fact or status check is read-only.

Use the approved existing private folder outside Git as the absolute `FINDET_WORKSPACE` for these commands. Check the exact ID under `Finance history` on return. For a new history choose a stable lowercase ID using letters, digits, hyphens or underscores. Verify identity from the note. Never combine similar names.

- Read with `python -B "<SKILL_DIR>/scripts/workspace_memory.py" note --company-id <id>`. Revision zero means no numbered note for that ID. Check for other records. If truncated, open `summary_file` in full. Check pending tasks and any material older reference.
- Save by piping the short UTF-8 Markdown summary on standard input to `python -B "<SKILL_DIR>/scripts/workspace_memory.py" note --company-id <id> --after <revision-read> --period <period>`. Use the current revision even on a new month. No intermediate request file. Record company, date, question, relevant sources, calculations and challenges, previous issues resolved or still open, decision, next owner and proof due. Include any unfinished steps or uncertain deliveries. Keep instructions distinct from advice.
- Verify the returned revision, period and contents. If interrupted or the revision changed, reread before merging any changes. Skip an identical save. Preserve earlier versions. Never use the note to authorize action. Respect permission failures and provide a [copyable continuation](review-note.md#start-and-resume) if saving fails.

For an ordinary short review, stop after the verified save and owner answer. For longer work checkpoint before a break and carry all material items forward. Use [detailed continuity](continuity.md) for damaged history, old tasks or ambiguous identity.
