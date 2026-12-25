# Write a request for quick_answer.py

`quick_answer.py --template` prints a worked example. `SKILL.md` has the steps. This page explains each field.

- "How are we doing?" needs the profit or loss from the books (or why it cannot be worked out), the cash left after money held for others, and one priority with its reason.
- If the owner states a standing wish ("from now on ..."), add `"remember": {"cash": "<their exact words>"}`. The same name replaces an earlier rule. Never save your own suggestion.
- Set `"period"` to the whole range under review, such as `"2026-04 to 2026-11"` for a first review. For one bill, order or deposit selected by its identifier, the month may be given in the review note. A total still has to cover the range or name its months.
- For a workbook with several sheets add `"sheet": "May-26"`. Row numbers are those of the original file. Title lines above the heading are found and skipped, and `heading_row` shows where the heading is.
- `where` takes an exact value, a list, `>0`, `4000..5999`, `!=Closed`, `~part of the text` or a month such as `2026-07`. Beside `where`, use `"row"` for a row number or `"last"`, `by` to split a total (`{Name}` then lists every row), and `"count": "<column>"` for different values.
- A total takes the reviewed month only. Or add `"months": "2026-04 to 2026-06"`, or `"to date"` for a running balance. For cents, thousands or lakhs add `"unit"`.
- In a `calc`, plain numbers are for unit changes only, such as 12 months, 100 or 1000. Any other number, such as a rate, is a figure of its own with a source, or an `assume`. To take a percentage of an amount, multiply by the percent figure and divide by 100.
- Lines that repeat the rows above, such as "Sales Accounts" over its ledgers, are left out of sums. To use such a line, name its row in `keep_rows`.
- For a percentage write the plain division: `{"label": "Fund share", "calc": "{Employer fund} / {Gross pay}", "kind": "percent"}`. The figure you divide by is the one after "of": "{Fund share} of gross pay".
- For a rate or limit written in a rule, give `row`, `value` and `"kind": "percent"`. For a judgement of yours use `assume` with `why` and `kind` (`amount`, `count` or `percent`), and say "assuming" beside it. Amounts from the owner use `"from": "question"` with "you said" beside them.
- Use the currency the records show. If the file shows none, name a record that does in `"currency_from"` beside `"currency"`, or set `"currency": "not stated"`. Put foreign amounts in a separate request.
- Name the month beside a figure from another month. For several, name them all or say which are missing.
- Take every future date from the company's calendar or bills and name what is due beside it. A cell such as "Day 20 of the following month" becomes a date: `{"label": "GST due", "from": "filing_calendar.csv", "where": {"Filing": "GSTR-3B"}, "column": "Due"}`. `due_dates.py --month 2026-07 --country IN` gives the few with a recorded rule. Take the country from the records. Never work a date out from memory.
- For GST, VAT or sales tax add `"country"` from the records. `quick_answer.py` then works the tax out from the tax register and compares it with the ledger, bank, invoices and calendar. Use its `tax_check` and its ready figures, such as `{Net tax to pay}`. For other tax, payroll or filing questions first run the statutory check for the company's country in the [command guide](cli-routing.md). If there is none for that country, say so.
- For a tax question `"figures"` may be an empty list. If only sales or only purchases carry tax, FinDet gives that side alone and says the tax to pay is not known.
- To use a bill, contract, mail or photo as the source, quote it: `"from": "oven-bill.pdf", "quote": "Total GBP 1,250.00", "value": "1250"`, with `"page"` or `"line"` when helpful. For a date add `"kind": "date"`. A photo or scan is marked "read by eye", so look at the number once more.
- If FinDet names a difference behind your figures, tell the owner the gap and what it does to the result. If it does not matter, give the reason in `"differences": {"<file>": "<reason>"}`.
- Write amounts in figures, never in words. Say "paid" or "filed" only beside a figure from the bank, payment or filing record.
- For a business review or high-impact decision include [the full review](full-review.md). Only `passed` together with `review.complete` finishes it. `figures_passed` alone means only that the answer cleared its other checks.
- To record a narrow check by one or more departments add `"departments": {"payroll": "one line on what was found or agreed"}`. At least one figure must come from that department's records.
