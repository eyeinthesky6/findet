# Complete an owner review

For a managed review use one lead writer and one private case per company and reporting period. On a retry reuse the same case. For a new month [bring forward open work](checked-work.md#keep-continuity) under the same company. Follow the checked [answer request](answer-request.md). Keep the owner's exact question. Extend it with `review`. Use `full` for a business update and `decision` for a specific consequential choice. For a single factual question leave it out.

Use [team review](team-review.md) to split material work, record reviewer objections in `review.assurance` and check the consolidated report before responding. A blocked review can preserve evidence-linked drafts. Keep its original scope open.

Before the first checked request, verify the [input fields](answer-request.md) against the template. Use `business` for identity. Keep `company_id` in the history lookup, outside this request. If currency comes from another record, set `currency_from` to the source filename. A quote supports a stated value. To support a total of separate amounts, show the components and calculation.

For `review.assurance`, set `mode` to `self` for one agent or `host_peer` for an actual separate reviewer. Give nonempty text in `coverage`, `dissent` and `resolution` describing the evidence tested, disagreements and disposition. If none arose, state that accurately. Use `open` as a list of unresolved objections, empty only when none remain. Keep missing data and material objections visible. Use the checked feedback to fix the specific problem. Do not drop material work or repeat unchanged requests.

1. [Reuse finished work and test mappings](department-analysis.md) before rebuilding any schedule. Read `finance_operations.py next --brief` for the right company, earlier decisions and outcomes due. Examine the records, including new files and changes to earlier periods. Use each relevant [department's questions](department-reviews.md). If you have yet to see the prompts, search the [bank](role-questions.json) for `proactive_check` with one preceding line now. The final check may run too late to guide investigation. File and heading matches are search hints. Inspect the contents, units and actual event. A file named “Bank” might list payout instructions with no proof of settlement. List it in the suggested role's files and record the limitation, then give the relevant evidence to the role it actually supports. Account for unfamiliar or unmatched files too. A missing bank statement still blocks confirmation of cash. Follow each lead to its source, including ordinary explanations, missing items and independent counterevidence. For a mapped monthly plan use `finance_department.py coverage --case-dir <case> --plan <plan> --until-blocked --batch-size 3`. Resolve outstanding checks before relying on them.
2. In a full review, account for all 13 specialist roles in `review.roles`. Check relevant roles even when no file was suggested. When a role genuinely does not apply, record `{"status":"excluded","reason":"No customer contracts in this scope"}` under its key. Include any mapped filenames. Missing material evidence requires a blocker and follow-up, never an exclusion. A decision review uses just the relevant roles. Put the CFO only in `review.cfo`, never in the roles or as a challenger. Separate the accounts, controls, systems and filing history questions. Run `quick_answer.py` with the checked figure definitions and `"review":{"scope":"full"}` before writing the answer. Read `review.files`, `leads`, `outcomes_due` and the remaining checks. Omit `--brief` for `questions`, `role_checks` and `progress` when needed. With private storage this saves review progress. Keep the same question, period, records folder and scope when resuming. Changed inputs require a fresh review. Without storage use one complete request via `quick_answer.py --file - --no-save` on standard input. This still needs disposable space. On a restricted Windows host with an approved, existing private workspace outside Git, use that directory as `FINDET_WORKSPACE` for the command. The temporary review inherits its access and is removed at exit. No approved space means the check may be blocked. Never relax permissions or select a public folder. If denied, retry only with a known permitted working location. Avoid write probes and changes to permissions. Report the incomplete check and continue authorized read-only work.
3. Work through all remaining items in this turn. Resolve one department's claim against another's evidence. Challenge the strongest interpretation, look for disconfirming records, then record the actual reply and any revision. Cover every checked role in at least one exchange. Don't invent independent people, approvals, disagreements or records.
4. As CFO weigh every reply, rank the largest business impact, and decide what to do first. Compare doing nothing with a reversible change to the process that caused the gap. State what could go wrong, who acts, when to check and what evidence would reverse the choice. Put that recommendation in the short owner answer. Leave disputed payments on hold. No recommendation authorizes action.

Add this shape to the request. Replace every example with the business evidence. Use actual relative file names and checked figure labels. The recommendation must appear verbatim in the answer template.

```json
{
  "review": {
    "scope": "decision",
    "roles": {
      "receivables": {"finding": "Invoice A remains open on the sales list.", "files": ["sales.csv"]},
      "treasury": {"finding": "The bank shows only a pending transfer.", "files": ["bank.csv"]}
    },
    "challenges": [
      {"from":"treasury","to":"receivables","file":"bank.csv","reply_file":"sales.csv",
       "question":"Can the pending transfer be counted as available?",
       "response":"The invoice remains open and there is no settlement reference.","result":"revised"}
    ],
    "strategy": {"gap":"Pending receipts enter the cash plan too early.","baseline":"Open balance",
      "do_nothing":"The next payment could bounce.","trial":"Require settlement references for one week.",
      "downside":"The team could delay a safe payment.","metric":"Open balance","owner":"Controller","due":"2027-01-08"},
    "cfo": {"rulings":["Keep the transfer outside available funds until it settles."],
      "recommendation":"Wait for settlement before spending.","why":"The transfer is still pending.",
      "assumption":"No other funds arrive.","reverse_if":"The bank confirms settlement."}
  }
}
```

- If prior decisions conflict, compare them and give a reason for each decision ID in `cfo.options`. Keep action on hold until the conflict is settled by the authorized person.
- Use one of `upheld`, `revised` or `disputed` for each result. Give one reasoned CFO ruling per exchange in order. Re-submit all exchanges after changing a finding. Never use a shared check as proof that a department answered.
- Cover every listed file for its role. A false match needs `{"status":"excluded","reason":"...","files":["..."]}`. Add `"leads":{"<id>":{"status":"explained","file":"...","finding":"..."}}` under review for each lead, or use `confirmed` with evidence. Assess open case leads via `finance_review.py`. A blocked or deferred role or lead needs status, reason, owner, due date and any files. Finish unaffected work. If only blockers remain give a limited update and the smallest missing input. Never call it complete or retry unchanged.
- Keep `strategy.metric` identical to the checked baseline label. For outcomes due, include `"outcomes":{"<key>":{"figure":"Open balance","assessment":"..."}}` under review, with a checked later measurement of the same metric, or `{"missing":"which evidence is missing"}`. Use the same figure label, measure, aggregation, calculation and filters. An alias of that figure is fine. If an old baseline lacks a measurement definition, report the missing comparison and re-establish the baseline from source. Compare actual with baseline. Explain links cautiously. Intent, a new promise and silence prove no outcome.
- Read the active departments' `role_checks`. Use each `proactive_check` to [test relevant unasked questions](department-reviews.md#find-unasked-questions) against company evidence. Produce the relevant working detail and apply each hold condition. Ask the suggested peer question or a more material one grounded in the case. Check both answers against the records. One agent taking two perspectives is not independent assurance.
- For each requested file, follow the [recipient handoff](#recipient-handoff) before sign-off.
- Check `passed` and `review.complete`. Fix all errors and continue until both are true or there is a real blocker. Send only checked owner wording.


## Recipient handoff

Declare purpose and basename, for example `"deliverables":{"Manager note":"manager-note.md"}`. Preview with a workspace, an empty answer and explicit review scope. Verify the returned absolute `case_dir`, company and period. Resolve `working/deliverables` from that case once. Inspect the destination after a failed write before retrying. Respect access restrictions.

Write the requested document directly for its reader. Include the as-of date in the document, the decision, supporting figures, unresolved evidence, action and next check. Keep internal instructions and diagnostic reports out of the note. A renamed case report cannot serve as a handoff.

Reopen the exact destination, then check `review.preserved` and read the preserved copy. Check that the intended reader can find the date and answer without opening another file. File preservation proves only that bytes were retained. If anything is missing, correct the draft and check again or report exactly what failed. Keep drafts unsent. Never claim a missing date, a successful save or a delivery on the strength of a filename.
