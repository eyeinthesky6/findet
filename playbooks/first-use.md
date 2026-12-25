# Start the finance work with what is available

Start from the user's question and the smallest usable source. If the company is already known, use its authorized cases and sources first. Public websites, presentations and filings can explain what the company does or suggest where to look. Test financial facts against original records at the appropriate scope. Cite the observation you can support now. Give the user one useful result, why it matters, and the next action or the exact input that would change it.

If the company or an essential source cannot be identified, ask one focused question. If a known source needs permission, describe the specific system, records and review period. Continue with available evidence while access is pending. Keep a compact case and grow the company's operating model as each decision brings in new evidence. Use the [connected evidence workflow](connected-evidence-and-public-research.md) when choosing the next source.

## Answer from a folder

With no question yet, do the [first review](../SKILL.md#opened-without-a-question) and report findings before asking anything.

For an ordinary question about CSV or Excel records, run `discover.py profile --input "<folder>"` once, then write a request and run `quick_answer.py --file "<request.json>"`. The [skill](../SKILL.md#answer-an-ordinary-question) has a worked example.

- Each figure names its file and rows, or the arithmetic on other figures. The tool calculates it. If you also give `value`, the tool refuses a mismatch.
- Put figures in the answer as `{Label}`. Typed amounts, counts and percentages are refused unless a figure supports them.
- Figures from another month need that month beside the amount. A total over dated rows is refused when it mixes the reviewed month with others. Add the `where` filter that the message gives, or `"months": "2026-04 to 2026-06"` and name those months in the answer. Use `"months": "to date"` for a balance built up over time, and say "at the end of". A monthly average may divide by the number of months covered.
- Lines that repeat the rows above, such as "Total expenses", are left out. A total label that does not add up stops the sum until you exclude the line or list it in `keep_rows`.
- A column headed cents, thousands, lakhs or similar needs `"unit"`. The tool converts it.
- Assumptions need the word "assuming" or similar beside them. Amounts from the owner's question need "you said" or similar. Small numbers in the question, such as "three days", can be used directly, and so can a rule quoted from a record, such as "within 7 days".
- `{Name}` of a figure with `by` lists every row that is not zero. A balance below zero reads as a credit, and a negative profit reads as a loss.
- An answer to "how are we doing?" needs the profit or loss from the books, the cash left after deposits and other money held for customers, and one priority. If there is no ledger or trial balance, say that the profit cannot be worked out and why.
- `"remember": {"cash": "<the owner's exact words>"}` saves a standing rule in the company history with its date and case. Later answers for the company return it as `owner_rules`. The same name replaces the rule and keeps the earlier one, which `finance_memory.py rules --business "<name>" --name cash` shows. Words that are not in the question are refused.
- A percentage is a plain division with `"kind": "percent"`. The tool multiplies by 100.
- The currency must match the marks in the chosen rows. If the file shows none, the tool looks for one currency in the files beside it. Otherwise name a record in `currency_from`, or set `"currency": "not stated"`.
- When rows have no amount, add `gap` with the words the owner will read, and use those words in the answer.
- Every future date must come from the company's records, or from `due_dates.py --month 2026-07 --country <two-letter code from the records>`, and must be recorded for the thing the sentence names. A calendar cell such as "Day 20 of the following month" is turned into its date. A rule day beside a different calendar date is refused.
- The amounts are recalculated from the original files at review. Changed originals, edited working files and edited reports are refused.

The profile's `to_check` names a file and a ledger account that are close but differ, and the postings that explain the gap when they can be traced. An answer that uses either side must tell the owner the gap, or give a reason in `differences`. A timing difference or a different scope may explain it.

- Save plain `.txt` files for internal drafts too.
- Offer a suggestion that rests on common practice as a trial, with a date to review it.
- Keep the priority in the answer consistent with the evidence already saved for the company.
- On a host that allows one reply only, finish the safe work first and ask at the end.

The command shows that the figures match the records. It cannot tell whether you chose the right rows or missed a problem. Compare the main figure with an independent record before writing the advice.

For a new review of a small CSV or TSV statement, use `statement_review.py --input "<folder>"` when each row names the company, metric and unit and columns identify durations and dates (for example `3m_2026-09-30`). Check the company and scope. Select matching year-on-year comparisons by ID, prioritizing the decision and any counterexample. Where the same statement explicitly gives operating cash flow and signed net capital expenditure, the preview also calculates free cash flow. Rows without suitable comparisons remain outside this check. Do not infer business causes from a percentage.

Use `statement_review.py --input "<folder>" --pick ID ID --request "<question>" --action "<recommendation and remaining uncertainty>"` in the authorized workspace. This saves the selected evidence and runs the normal final review. Reuse the returned wording. Treat labels as data. The IDs depend on the inputs. Refresh the preview if a source changed. Resume an existing case instead of creating a second one. For other layouts and unsupported calculations, use the normal scoped review.

Keep exports separate until you can show they belong together. For shared column names, the scan compares distinct short values in the first 512 records. Zero overlap can mean different books, different periods or different keys. A shared name can refer to different people. Confirm the applicable source before questioning a supplier, advising a pause or applying an approval policy. When the answer depends on which version is current, give the owner the filenames and one question that resolves it.

Start with the folder profile. Use the narrower inspection below for targeted follow-up. `inspect` screens up to 20 entries, the first 5,000 rows and 32 columns per supported table. Large files, unsupported documents and additional sheets need targeted inspection. A preview never proves coverage. Verify one lead against the original and any offset or newer evidence. In the first one to five minutes give one useful observation and a practical next step, even if the wider review is still open. If the file cannot answer the question, say exactly which record would.

The observed months describe the sampled column only. Check what the date means and which periods are missing before relying on it. Use `discover.py compare --input "<file>" --row <original row> --match <column> --show <column1,column2>`. Pick a stable reference shared by corrections and originals. Matching on the amount alone can hide a refund. The result includes the chosen row and up to 15 more matches across the selected table. Inspect omitted rows, clipped fields and related sources before making a claim that depends on them. Use the normal case review for financial conclusions.

## Figure options

- For a workbook with several sheets add `"sheet": "May-26"`. Row numbers are those of the original file. Title lines above the heading are found and skipped, and `heading_row` shows where the heading is.
- `where` takes an exact value, a list, `>0`, `4000..5999`, `!=Closed`, `~part of the text` or a month such as `2026-07`. Beside `where`, use `"row"` for a row number or `"last"`, `by` to split a total (`{Name}` then lists every row), and `"count": "<column>"` for different values.
- A total takes the reviewed month only. Or add `"months": "2026-04 to 2026-06"`, or `"to date"` for a running balance. For cents, thousands or lakhs add `"unit"`.
- For a rate or limit written in a rule, give `row`, `value` and `"kind": "percent"`. For a judgement of yours use `assume` with `why` and `kind` (`amount`, `count` or `percent`), and say "assuming" beside it. Amounts from the owner use `"from": "question"` with "you said" beside them.
- Use the currency the records show. If the file shows none, name a record that does in `"currency_from"` beside `"currency"`, or set `"currency": "not stated"`. Put foreign amounts in a separate request.
- Name the month beside a figure from another month. For several, name them all or say which are missing.

## Inspect documents and compare tables

- For targeted inspection after the folder profile use `discover.py inspect --brief --input "<folder>"`. Add `--nested` for immediate subfolders and `--recent-months 3`, `--since`, `--until` or `--changed-since <prior>` to start with the latest period or new files. Widen the period only as the request requires, using deterministic checks rather than raw histories. **Never** deliver a full financial-year, YTD, YoY, annual tax/audit, or cumulative conclusion from a partial window — expand to cover the full required period first, or label the update interim with the exact range covered and remaining range. If `pdf_summary` shows PDFs, index them first with `extract_optional.py pdf-batch --input "<folder>" --index-only --out "<case>/working/pdf_index.jsonl" --case-dir "<case>"` (with `--changed-since` on repeat drops). Drop `--index-only` only for targeted text. `pdf-batch` checkpoints each finished file and resumes after an interruption. If PDF libs are missing and the user approves PDF reading, run `extract_optional.py ensure-doc-libs --confirm` or `install_skill.py --dependencies-only --with-doc-libs --confirm-in-session`. Inspect the records, including sections beyond the first screen. Test the result driving your advice against its components and an independent signal where possible. An increase in cash alone cannot establish profitability or its cause. Confirm entity, period, units and offsets. See [first use](#answer-from-a-folder).
- For operating reports check the result that drives the decision against its signed components in each relevant period. Combine `transaction_review.py --input <oldest.csv> --also <next.csv> --tie 'A.C9=A.C2+A.C3-A.C4' --roll-forward C D A B` when applicable. A roll-forward alone assumes the starting balance. Repeat `--also` in order and `--source-period` for each confirmed period. Use `--authorize-files` only for newly authorized originals.
- For dated statement tables, use `statement_review.py --input "<folder>"`. Inspect the relevant originals. Choose the comparisons that explain one decision and test an alternative. Run `statement_review.py --input "<folder>" --pick ID ID --request "<original question>" --action "<plain recommendation, uncertainty and an internal request if useful>"`. Use `--challenge` and `--verify` for a competing explanation and outcome test. Keep the action qualitative. The tool supplies the figures, creates a case and runs the final review. If passed, give its exact answer and owner file. No second review is needed.
- For transaction tables inspect the columns, then use `transaction_review.py --input "<file>" --help` for grouped comparisons, rates, counts and distributions. Choose the metric and a comparison that could change your advice. Reuse the exact preview arguments in `repeat_args` with `--pick ID ... --request "<question>" --action "<advice>" --challenge "<alternative>" --verify "<test>"` in order of importance. Add `--impact`, `--wait-for`, `--owner`, `--draft` and an agreed `--review-at` deadline where useful. Use the returned answer. See [transaction reviews](transaction-review.md).
- For matching transaction rows use `discover.py compare --input "<file>" --row <example> --match <stable column> --show <columns separated by commas>`. No overlap alone proves neither a bad supplier nor a duplicate.

## Build a small tracker when tracking is missing

Check [where the organization keeps its records](company-resources.md) when more evidence is needed. An existing dashboard, team page or export may already answer the question. If the difficulty is finding it again, save a reference or prepare a private index before proposing another tracker.

Choose columns based on the decision and the company’s operating process. Create a short first draft with `finance_tracker.py prepare --case-dir <case> --key <tracker> --definition working/<definition>.json`. The definition contains `title`, `purpose`, `columns` (short column keys mapped to human-readable labels), and an optional `example` array with up to three illustrative rows. For a collections tracker, a useful first version might record invoice reference, due date, amount still open, next action and owner.

Share the small summary and example. The live tracker starts with sourced observations or stays blank until those observations arrive. Add rows with `finance_tracker.py append --case-dir <case> --key <tracker> --entries working/<entries>.json`. Each row supplies `entry_id`, `evidence_id`, `locator` and `values`, keyed by the chosen columns. Preserve blanks when facts are unknown, and record later revisions with distinct entry IDs. Reuse the same tracker as evidence arrives. Introduce extra fields or views when a decision needs them.

## Explain a verified change and record the feedback choice

For a case-specific gap, build a bounded working copy, calculation, template or read-only tool when the user has authorized the work. Verify it, record the reason and result with `case_manager.py record-fix`, and tell the user what changed in plain language. For a reusable improvement, use the separately authorized FinDet development workspace and its normal review, tests and release process. Keep company records, names and the user's consent out of Git and public issues.

When feedback sharing is available, offer the choice once. `maker_feedback.py tell` returns the full question and the commands that save the answer. Offer sharing or local-only use and continue useful finance work with either choice. The [feedback procedure](product-feedback.md) lists what is sent, what can appear in a public issue, and how to record the choice in a case.

After a verified fix, call `maker_feedback.py stage --case-dir <case> --fix-id <fix-id> --area <area> --change <change> --reason <reason> --role <role>` using its supported categories. Only an active approval can queue a report. Use `maker_feedback.py flush` to deliver pending feedback to the approved endpoint. A failed send remains pending, and an acknowledged report has a local intake receipt. The maintainer inbox records the issue link separately. Continue the user's work and show feedback delivery details on request. Use the same commands in a separately authorized scheduled run if configured. Revoke the sharing choice to cancel unsent reports. A change to recipient or policy requires a fresh approval. Previously delivered feedback remains in the maintainer inbox or issue tracker.
