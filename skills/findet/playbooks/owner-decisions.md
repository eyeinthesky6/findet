# Start from an owner's decision

An owner can ask “Can we take this order and still make payroll?” The agent chooses relevant checks and prepares any input files. The owner should see the consequence, the strongest evidence, the uncertainty and a practical next step.

## Choose checks

Is this a new decision using an existing transaction case? If the available data cannot answer it, save the new question, the limitation, what could change the advice and the missing evidence with [transaction review](transaction-review.md). An earlier open task may concern a different decision. A gap check only knows requests already saved. Keep a simple lookup read-only.

Start with the business decision and the evidence you have. The catalog contains examples. For a new question choose relevant modules or roles, or use the checks in a confirmed evidence plan. Supply `--question`, `--challenge` and `--verify` together on the department plan or run. For example, a festival rebate review could check whether dealers received the credit, consider offsets against later invoices and verify the result with the dealer statement. The agent decides what to investigate. Only a run saves the question.

Use `finance_operations.py next --brief` to read the latest questions in the selected scope. Use `--topic-offset` for another page. With a question ID, `--focus` retrieves its latest matching case, competing explanation and outcome test. The company queue still includes other commitments. Matching uses the same question text apart from case and whitespace. Different wording stays separate. Verify that a saved question still fits before reusing it.

Use `finance_department.py catalog --objectives --brief` for starting questions. For a scoped India case, try `finance_department.py plan --case-dir <case> --objective growth --objective liquidity`. Add the confirmed evidence plan with `--plan`. Use `finance_department.py run --case-dir <case> --objective growth --objective liquidity --plan <file> --brief` for execution. Overlapping checks run once. Use individual modules, roles and other tools for questions outside this set. A preview establishes input availability only.

Read the relevant results and original records. Compare conflicting alternatives before acting. Where a source is missing, check approved internal resources before using the suggested request. The draft is internal and unsent. Replace technical field names with the team's names. For an open exception, record the comparison and unresolved blocker with `case_manager.py upsert-task` and `--outcome`. The same findings can stay open without repeating that investigation. Link new records with `case_manager.py add-evidence --task-id <id>` to bring the task back for review. Use `--handling agent` on an ordinary task the agent can progress independently. This grants no access or payment rights.

## Compare dated alternatives

Build one JSON file from confirmed meanings and named assumptions. Register it as case evidence and retain the original supporting records. In this fictional example the order adds 200 of contribution but creates a 250 reserve gap on payroll day.

```json
{
  "scope": {"entity_id":"IN-MAKER","currency":"INR","jurisdiction":"IN","period":"2026-04"},
  "question":"Can we accept this order?",
  "start":"2026-04-01", "weeks":4, "opening":"1000", "reserve":"100",
  "commitments":[{"id":"payroll","date":"2026-04-05","side":"out","amount":"700"}],
  "options":[{
    "name":"Order on credit",
    "events":[
      {"id":"purchase","date":"2026-04-03","side":"out","amount":"450"},
      {"id":"customer","date":"2026-04-17","side":"in","amount":"650"}
    ],
    "economics":{"units":10,"unit_price":"75","unit_cost":"40","discount":"75",
                 "refunds":"25","commission":"40","other_direct_cost":"10"}
  }]
}
```

Run `finance_plan.py --case-dir <case> --options-evidence <id> --supporting-evidence <id>`. Repeat the supporting flag for each original. The working folder contains a text comparison and dated schedule. The proposal stays open for the owner. Review the file and assumptions before using any figures.

Use `--action`, `--owner`, `--challenge` and `--verify` to add the proposed response, responsible role, counterargument and evidence needed later. The cash calculation does not select the business response.

- Include all known commitments once. Use the same opening date, horizon, currency and cash reserve. For an earlier collection, list the existing ID in the alternative's `replace` array and reuse that ID in its events. Preserve payment direction.
- Include dated payroll costs for each hire or each installment for a lease. Include deposits, financing and exit cash flows where relevant. Disclose omitted obligations beyond the horizon. The comparison covers available cash within the horizon. It does not calculate asset value, tax effects or lifetime cost.
- Use `economics` only for a known unit count and price. Discount, refunds, commission and other direct costs are totals. Confirm eligibility and use the applicable agreement. Cash movements and contribution are separate inputs. Explain any differences in timing, tax or collection. Never assume missing costs are zero.
- Use the company decision register to record the owner's choice. Verify subsequent costs, receipts, credits and reversals against independent records before claiming a benefit.

## Reuse a statement

If an earlier cumulative statement arrives, a comparable interim result can sometimes be reconstructed. Select a directly reported control from the preview. Use `statement_review.py --input <folder> --bridge <control-id> --flow <later-file:row> <earlier-file:row>` with one pair per signed component. Choose only additive flows on the same basis with the same start date. The tool subtracts the earlier period, checks both years and shows any residual. Exclude balances, ratios, overlapping subtotals and changes in definition. A zero residual establishes arithmetic agreement only. Confirm definitions and investigate the drivers separately.

The preview reports the effective workspace. Preserve an existing binding. If the tool process lacks one, use a persistent private location authorized for this business. For a returning user, `finance_operations.py --workspace <absolute-path> next --brief` works when the host did not pass the environment variable.

When follow-up would help, include the actual internal request with `--draft` while saving or use `statement_review.py --prepare-case <case> --draft "<wording>"` later. The agent writes the message. The tool stores a separate, unsent text file and checks whether the draft or original records changed. It can be prepared while company identity is provisional. Use the separate approval process before any delivery.

For a single CSV or TSV with renamed headers, supply `statement_review.py --input <file> --confirmed-columns <json>` at preview and save. Map exact source labels to company, scope, metric, unit and dated columns. For example, use `{"Organisation":"company","Division":"scope","Name":"metric","Units":"unit","March 24":"3m_2024-03-31","March 23":"3m_2023-03-31"}` only when both periods are confirmed quarters. A month label alone cannot distinguish a quarter, a year or a balance at a date.

After registering all source files, add `--bridge-case <case> --action "<qualitative next step>"` to the bridge calculation to prepare a checked text answer. The review reconstructs the exact signed lines against the original rows. It requires both years to reconcile. Preserve the earlier answer and the agent's draft separately.

When identity is confirmed include `--company-id`, `--entity-id` and `--jurisdiction` while saving. Include the registration and store where applicable. A provisional answer can be linked later with `statement_review.py --bind-case <case> --business "<exact statement name>" --company-id <id> --entity-id <entity> --jurisdiction <code>`. This retains the statement end date and comparison duration. The monthly register uses the month of the end date. The recommendation remains a proposal.
