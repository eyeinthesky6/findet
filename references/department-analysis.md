# Reuse finished accounts and test the mapping

Start with the best work already done. Inventory signed accounts, trial balances, customer and supplier lists, completed reconciliations, payroll batches, stock counts and returns. Describe the grain (what one row represents), entity, period, currency, version, missing pages, control totals and superseded copies. Check the underlying source independently. A repeated number copied between reports is one source. Keep an evidence list of what you reused, repaired, rebuilt and could not verify.

Check opening plus movements against closing. Tie the bank to actual settlements, profit to sales and costs, debtors to invoicing less receipts and credits, and liabilities to the unpaid register. Verify cutoff, completeness and omitted rows even if totals agree. Use the [existing checks](cli-routing.md) when they fit. Correct only a working copy. Record the original row, old value, new value, basis and independent retest. Ask where missing schedules are kept. Apply the [owner confirmation rule](company-books.md) before creating company files. Build only the confirmed missing schedule, then investigate residuals and challenge the most consequential alternative explanation.

## Map unfamiliar records

Read a sample, definitions, contracts and a counterexample. Identify a key, one comparable measure and any plausible competing column on each side. Code reads the rows. You decide what they mean. If ordered and accepted quantities differ, inspect a signed source for a row that distinguishes them. A witness copied from the candidate map cannot validate it. A difference is a lead, never proof of conduct.

Run `department_analysis.py compare --records <folder> --plan <private.json>` on two scoped CSV exports. Add `--engine duckdb` when installed and useful. Both engines use the same validated inputs. A plan looks like this.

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

Use `--out working/paper.json` for a new file relative to the configured workspace. Keep it under the intended case by including the case-relative path from the workspace root. Check the full file for omitted and unmatched items. When asked for a saved deliverable, [preserve it in the review](full-review.md) and check the receipt. No other workflow needs an optional tool installed.

For a CA handoff reconcile reported values, registration and amendments, then separately track submission, rejection and replacement evidence. No compliance certification, filing, portal change or transfer is authorized. For a failed control, [draft a procedure](../playbooks/process-discovery.md#draft-and-test-a-procedure) and check a later batch. Report actual outcome, evidence still missing and what could change the recommendation.
