# Reuse finished accounts and test the mapping

Use these methods with existing tools or the optional calculator. Where available, run `python -B "<SKILL_DIR>/scripts/department_analysis.py" <job> --plan <json-file>`. The plan is an agent-prepared working copy in the authorized private location. Small jobs return JSON directly. A successful process can still report a hold. Check the actual status, exceptions and coverage. Never invent omitted inputs. If adapting a calculation, work on a private copy, preserve the original and record the change, version and independent check. Do not weaken privacy or authority controls.

Start with the best work already done. Inventory signed accounts, trial balances, customer and supplier lists, completed reconciliations, payroll batches, stock counts and returns. Describe the grain (what one row represents), entity, period, currency, version, missing pages, control totals and superseded copies. Check the underlying source independently. A repeated number copied between reports is one source. Keep an evidence list of what you reused, repaired, rebuilt and could not verify.

Check opening plus movements against closing. Tie the bank to actual settlements, profit to sales and costs, debtors to invoicing less receipts and credits, and liabilities to the unpaid register. Verify cutoff, completeness and omitted rows even if totals agree. Use the existing checks in `references/cli-routing.md` when they fit. Correct only a working copy. Record the original row, old value, new value, basis and independent retest. Ask where missing schedules are kept. Apply the [owner confirmation rule](books-and-close.md#take-over-existing-books) before creating company files. Build only the confirmed missing schedule, then investigate residuals and challenge the most consequential alternative explanation.

## Map unfamiliar records

Read a sample, definitions, contracts and a counterexample. Identify a key, one comparable measure and any plausible competing column on each side. Code reads the rows. You decide what they mean. If ordered and accepted quantities differ, inspect a signed source for a row that distinguishes them. A witness copied from the candidate map cannot validate it. A difference is a lead, never proof of conduct.

Run `department_analysis.py compare --records <folder> --plan <private.json>` on two scoped CSV exports. Use the default Python engine. You can also use `--engine duckdb` with its sandbox and optional dependency. Both engines use the same validated inputs. A plan looks like this.

```json
{
  "scope":{"entity":"Example","period":"2026-03","unit":"hours","basis":"One engagement and period in each export. Checked both headers and contract."},
  "left":{"file":"charges.csv","key":"Work","value":"Hours","expected_rows":2},
  "right":{"file":"service.csv","key":"Job","value":"Signed","alternate":"Reserved","expected_total":"25"},
  "witnesses":[{"key":"Q","left":"12","right":"10","basis":"Charge Q line 2 and signed work ticket Q line 5"}]
}
```

To test a finished report, map one side to the reported column. On the other side use `"value":{"plus":["Sales"],"minus":["Costs","Rent"]}` or opening balance plus additions less reductions. Check the relevant rows with an independently inspected witness. This tests arithmetic only. Test a bank control or subledger against a separate source before relying on it. Verify that the included cost fields cover the measure claimed.

The optional controls are independent population totals. Differences are left less right, keyed to source line numbers. Inspect both unmatched lists. A hold blocks reliance even if no difference appears. Locate rejected lines in the originals. Inspect conflicting maps, duplicates and coverage before retrying. Choose one row per key or prepare an evidenced aggregate first. Never force a many-to-many match. For multiple entities, units or periods, split with confirmed mappings first. A scoped plan records your claim about the slice. It cannot verify that business meaning.

## Decision calculations

If the case already has registered alternatives and evidence IDs, use [the dated options comparison](../playbooks/owner-decisions.md#compare-dated-alternatives) through `finance_plan.py --options-evidence`. It preserves the proposal, dated cash effects and supporting records together. Avoid duplicating a verified schedule in separate plans.

**Can we commit?** If the dates matter, run `ladder` for waiting and for each real option. Compare the lowest usable balance with the owner's floor, even if cash never goes negative. If new business must pay for the investment, pair it with `pilot` over the recovery period. Count only additional paying units after substitutions, free work and duplicates. Check whether stated capacity means all units processed or additional billable units. When the mix matters, constrain gross volume before applying its billable share. Do not apply that share twice. If both readings are plausible, show both and explain whether the recommendation changes. Compare the actual result with the original hurdle on return. Use a verified equivalent schedule or model where one exists.

**Is growth healthy?** Start with distinct billable events and customers. Compare the same opening customers before adding newcomers. Use `bridge` for contribution when units, prices, costs and independent totals exist. With fees alone, reconcile the revenue change by customer directly. Never invent zero costs to fit the calculator.

For an unsaved cash or investment calculation in an authorized local Python session, the same calculator accepts an in-memory plan. Use the trusted installed skill's `scripts` directory on the import path and the same scope and fields as below. For example, `department_analysis.run("ladder", plan, records_folder)` after `import department_analysis`, with `records_folder` the approved `pathlib.Path`. Use `"pilot"` for investment economics. When displaying results as JSON, use `json.dumps(result, default=str)` to preserve exact decimal values. This only calculates. Respect access restrictions and required case checks. Disclose any failed save and leave the handoff open.

**Did the money arrive?** Use `timeline` to order a return and reissue when several events could count the same obligation twice. Verify the actual beneficiary and authority separately. Use `approvals` for a documented cumulative limit. A callback or signatory rule needs the original policy and proof it was followed.

Use `department_analysis.py <job> --plan <private.json>`. Include the same four scope fields, using the currency as unit. Use decimal strings or integers. The agent supplies the facts and source locations. Keep originals, plan and output together as working evidence. Recheck inputs and any owner-facing numbers against their sources through the ordinary answer checks.

| Job | Plan in addition to scope | Check before recommending |
| --- | --- | --- |
| `ladder` | `opening`, `restricted`, and `rows` with `id`, `date` (YYYY-MM-DD), `kind` (settled inflow, obligation, reversal or promise, using the literal `settled`, `obligation`, `reversal`, `promise`), positive `amount`, `basis` | Include only changes after the opening balance. Promises contribute zero. Check available cash on each due date, bank returns and retries, then intraday order. |
| `approvals` | `threshold`, `rule` and `rows` with a distinct `id`, `group` per the actual delegation, `amount`, boolean `approved_for_group`, `basis` | Use for cumulative authority above a stated threshold only. Check settlement, acceptance and independent beneficiary verification separately. |
| `bridge` | Independent contribution controls `prior_total`, `current_total`, and `rows` with `line`, `old_units`, `old_price`, `old_cost`, `units`, `price`, `cost`, `basis` | Use variable unit costs and net prices. Reconcile both populations. Volume at prior margin includes mix between lines. Give `comparable_unit` only when continuing lines genuinely share a unit to split volume and mix. Isolate new and lost lines. Hold attribution on any residual. |
| `pilot` | `price`, `variable_cost`, incremental `fixed_cost`, incremental `demand`, incremental `capacity`, `basis` | State the time horizon. Test the whole-unit break-even and price floor against demand and capacity. Compare waiting, a limited test and committing. Check funding separately. |
| `timeline` | `rows` with `item`, unique `id`, date `at`, `state`, `basis` | Use one obligation and version chain per item. For acknowledgements use submitted, rejected and accepted. For payment traces use settled, returned, retry and cancelled (retry cancellation only). Resolve same-day order manually. |
| `loan` | `opening` principal, contractual `monthly_rate_pct`, `months`, `basis` | Requires optional numpy-financial. Model level payments in arrears. Compare interest, principal and the final payment to the contract before passing schedules into the forecast. Otherwise use the lender's schedule. |
| `variance` | `forecast` filename under `--records`, its preserved `sha256`, and `rows` with `period`, `basis`, `revenue`, `profit`, `cash_collected`, `cash_end` | Compare later actuals with the original dated baseline on the same entity and accounting basis. Use null for unknown actuals. Check the largest miss against contracts and settlements. |

Use `--out working/paper.json` for a new file relative to the configured workspace. Keep it under the intended case by including the case-relative path from the workspace root. Check the full file for omitted and unmatched items. When asked for a saved deliverable, [preserve it in the review](review-note.md) and check the receipt. No other workflow needs an optional tool installed.

For a CA handoff reconcile reported values, registration and amendments, then separately track submission, rejection and replacement evidence. No compliance certification, filing, portal change or transfer is authorized. For a failed control, [draft a procedure](operations.md#turn-a-pattern-into-a-decision) and check a later batch. Report actual outcome, evidence still missing and what could change the recommendation.

## Forecast and compare

For a simple cash question calculate directly. For repeatable scenarios, where supplied, use `python -B "<SKILL_DIR>/scripts/scenario_plan.py" --baseline base.json --scenarios alternatives.json --months 2 --out working/forecast.json` with an approved private workspace. Use distinct filenames. Retain the original forecast, digest, assumptions and dates. Outside a case set `FINDET_WORKSPACE` to the approved folder and use a new JSON path inside it. For a saved case specify `--case-dir`, keep outputs in its working folder and verify its journal.

For a monthly operating model the baseline can be `{"currency":"GBP","start_month":"2026-08","opening_cash":100,"monthly_operating_expenses":20,"prior_receipts":[0,0],"sales_plan":[{"name":"service","basis":"pilot","price":100,"units":[2,3],"unit_cost":30,"lag_months":1}]}` with **two** months and alternatives such as `[{"name":"delay","extra_collection_months":1}]`. Match the horizon to the input series. Verify collection delays, debt, payroll, tax and working capital against actual obligations. State omissions. Use the preserved file and later actuals with `variance`. Keep missing actuals unknown. Reopen dependent cash and strategy decisions when a miss matters.
