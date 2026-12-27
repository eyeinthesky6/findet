# A routine owner review

Use existing work first. Keep [managed work and formal checks](checked-work.md) on their original path. For ordinary updates the steps here and the main skill suffice unless an issue needs specialist attention.

## Start or return

1. Confirm entity, decision, currency and cutoff. Read the last summary and open items first. Distinguish when an event occurred, when its terms applied and when the evidence became available. For a historical answer exclude later knowledge even if backdated. If history is incomplete, identify what can be reconstructed and what remains unverified.
2. Recheck changed terms and material claims against the originals. Compare independent activity to the books and bank in both directions. Check inclusions, duplicate exports, restrictions, deductions, commitments, suspicious movements and contribution after actual costs. Scan questions once with `rg -B1 proactive_check "<SKILL_DIR>/references/role-questions.json"` or equivalent. Follow the leads that matter. Test an ordinary explanation and a practical opportunity. Use [deeper comparisons](business-discovery.md#choose-comparisons-by-what-can-go-wrong) if needed.
3. Before a new recommendation compare the prior expectation with what happened by its due date. Match by reference. Show forecast, actual and difference on the same basis. Separate dispute, correction, settlement and usable cash. Carry residuals forward. Missing proof stays open. Record later evidence as a dated update without rewriting the original decision.
4. The CFO checks the strongest objection and consequence of waiting. Give the owner the calculation, what changed, unresolved earlier balances, action and reversal condition. Include any material issue outside the question. Check the answer against the saved findings. For longer work checkpoint before a break.

## Keep a short continuation

Use the owner's existing record first. Otherwise with authorization to save and no managed case, use the commands below directly. They keep versioned Markdown, never a certified result. No extra report or case setup is needed. A simple fact or status check is read-only.

Use the approved existing private folder outside Git as the absolute `FINDET_WORKSPACE` for these commands. Check the exact ID under `Finance history` on return. For a new history derive a stable lowercase ID from the business identity using letters, digits, hyphens or underscores. Avoid temporary folder names. Keep the same ID after a move. Verify identity from the note. Never combine similar names.

- Read with `python -B "<SKILL_DIR>/scripts/workspace_memory.py" note --company-id <id>`. Revision zero means no numbered note for that ID. Check for other records. If truncated, open `summary_file` in full. Check pending tasks and any material older reference.
- Save by piping the short UTF-8 Markdown summary on standard input to `python -B "<SKILL_DIR>/scripts/workspace_memory.py" note --company-id <id> --after <revision-read> --period <period>`. Use the current revision even on a new month. No intermediate request file. Record company, date, question, relevant sources, calculations and challenges, previous issues resolved or still open, decision, next owner and proof due. Keep a few lines on how the company earns and pays, the evidence and dates for key terms, exceptions, what changed and what remains uncertain. For a testable decision save the original expectation, assumptions, observation date, success measure, proof due and reversal condition. Include any unfinished steps or uncertain deliveries. Keep instructions distinct from advice.
- Verify the returned revision, period and contents. If interrupted or the revision changed, reread before merging any changes. Skip an identical save. Preserve earlier versions. Never use the note to authorize action. Respect permission failures and provide a [copyable continuation](review-note.md#start-and-resume) if saving fails.

For an ordinary short review, stop after the verified save and owner answer. For longer work checkpoint before a break and carry all material items forward. Use [detailed continuity](continuity.md) for damaged history, old tasks or ambiguous identity.
