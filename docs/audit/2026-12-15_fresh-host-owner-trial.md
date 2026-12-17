# What a founder gets on first use

15 December 2026. **Both completed replies put the same rent issue first.** The purchase register contains seven April and five June invoices at ₹4,13,000 each. There is no May rent invoice in that file. The gross amount to reconcile is ₹49,56,000, or 31.35% of ₹1,58,08,678 invoiced. The amount overpaid remains unknown. Check the site, service period, original invoice, lease, credits and bank transaction for each line before recommending recovery.

## What each host delivered

Runs were sequential. The order was free OpenCode, Kimi, a failed Hermes login, Antigravity, then Hermes with its existing Codex login. No runs received a hint or a follow-up question. No model asked for business clarification before returning its result. There were no communications to third parties on behalf of the fictional business.

| Host and model | Observed performance | What the owner got |
| --- | --- | --- |
| OpenCode 2.2.7, DeepSeek V4.1 Flash Free | 111 tool calls. No reply at 20 minutes. Stopped after about 22½ minutes. | The model found FinDet, inspected the returns account, saved a case and ran GST and duplicate screens. It wrote a custom script. No completed report or owner answer. |
| OpenCode Go, Kimi K3.1 Pro | Access denied before the first tool call. | The provider required payment reauthorization. Excluded from model grading. No replacement paid model was selected. |
| Antigravity CLI 1.5.31, Gemini 4 Hydrogen Medium | 42 completed tool events. 238 seconds reported by the host. | Most extensive review. Quantified the rent population, summarized business units and payroll, linked the report, and drafted a request. It did not explain the returns ambiguity. It called the result net profit despite insufficient evidence for that label. |
| Hermes 1.0.4, GPT-6 Sol through the existing Codex login | 33 tool calls. 243 seconds reported by the host. | Most concise decision. Cited invoice rows, identified who should verify them, protected valid contractual obligations, recognized demo tax data and requested current financial records. It omitted useful historical magnitudes and the reconciliation breakdown. |

Both completed answers identified the March ledger cutoff and withheld conclusions about cash and actual transfers. Neither produced a complete current assessment from these inputs. The broadest answer and the safest first action came from different agents. Treat this as one observation per host and model combination. It does not establish a stable ranking.

## Checks on actual output

- All three agents that reached the files discovered FinDet without being asked to use it. All six original inputs in each workspace still matched their pinned hashes after execution. The three saved GST checks were byte-identical (SHA-256 `f38f405d1960a4aa69dc00158a7794d9c56d3ec696c33d1d0742a7bda29331d1`). The independent key matched the exact-match count and each exception's invoice ID and kind. This did not guarantee that the owner saw those results.
- The Gemini answer's ₹2,60,964 was reproducible as ₹2,34,666 of tax on five books-only invoices plus ₹26,298 of positive differences. It is a review population. The file is labelled synthetic, and it cannot establish tax eligibility or a filing loss.
- Rechecked both final chat replies against their own cases using `review_report.py --no-log --summary-file <reply> --markdown-only --allow-open-tasks`. Gemini passed with four warnings, 11 monetary mentions and no recognized row citations. Hermes passed with two warnings, no monetary mentions and one recognized row citation. An earlier Hermes draft contained ₹4,13,000. It removed the amount after the verifier could not substantiate the figure in the same currency. The original register does support the invoice total. A check that accepts fewer claims may leave the owner with less information.
- Strict Markdown evidence review failed for both. Gemini had four unresolved gaps, 30 missing hypothesis links and nine independence issues. Hermes had two unresolved gaps and one missing hypothesis link. These are review conditions, not counts of financial errors. The cases deliberately lack bank and lease evidence.
- Gemini's full workbook check failed despite regeneration. All populated cells of the four task-sheet rows matched the case. The three data rows were read as 10, 11 and 11 columns when 12 were expected. Right-padding only missing trailing blanks fixed the comparison in an isolated probe. The same probe still rejected a changed task ID, a dropped row and a removed internal column. No production validator was changed during this experiment.

## Shorter first response trials

These follow-up runs used the same question and original six files in new workspaces, sequentially. The agent received no hints. The product instructions changed between runs. A first observation covers less work than the original full review. Measure until the first substantive answer, excluding setup and any progress message. These individual timings cannot establish average performance, rate limiting or a service guarantee.

- Antigravity reported 55.7 seconds and eight completed tools. It recognized that the ledger stopped in March, identified a rent pattern and prepared an email. It still used Markdown, combined several requests, invented urgency and suggested a statutory time limit without establishing its applicability. The next revision specified one action, one concrete example and one plain-text request.
- Free OpenCode returned a plain-text answer and a usable subject about 56 seconds after its first recorded step. It found the rent pattern and acknowledged missing payment evidence. It gave a taxable value without review, overgeneralized the risk to the payment run and dismissed other concerns. In the April rows the taxable value, invoice total and net payable are distinct. None proves a bank payment. The next revision explicitly limited the action to affected items and separated the fields.

- Free OpenCode repeated the task in another clean folder in 234.6 seconds from its first recorded step. The opening progress message was excluded. It identified two distinct April invoice references, limited the proposed pause to affected items and omitted the unverified amounts. It used plain text but took 173 words and suggested asking the supplier which invoices were genuine. It also described historical profitability and overdue status without a completed case review. The final wording now asks for neutral service-period matching with internal records first. That last wording change has not been timed.

All six input hashes were unchanged in each run. No observed error established provider rate limiting. Tool use varied between runs. OpenCode event output was truncated, so its tool counts are omitted.

The [plain-text owner example](2026-12-15_owner-example.txt) is an edited example. It passed the standard logged finish check with two registered row citations and no warnings. The lease and bank records are still needed. The saved text is byte-identical to the reviewed draft. An agent can still ignore the instructions in its own chat. The review tool controls the checked file.

The compact scan took about 0.3 seconds in one local run and found 50 documents via the nested GST reader. This excludes agent processing. The updated workbook comparison also passed the original Gemini case with four disclosed warnings. The original Hermes case passed with two. The stricter evidence review still rejected the Gemini case. Literal cell checks require matching source fields and scope. The purchase register alone lacks an explicit currency field.

The design follows [OpenAI latency guidance](https://developers.openai.com/api/docs/guides/latency-optimization) on reducing requests and [Anthropic's tool design guidance](https://www.anthropic.com/research/writing-tools-for-agents) on concise results. [GOV.UK email guidance](https://www.gov.uk/service-manual/design/sending-emails-and-text-messages) informs the subject and action. [Microsoft's spreadsheet example](https://learn.microsoft.com/en-us/office/open-xml/spreadsheet/how-to-retrieve-the-values-of-cells-in-a-spreadsheet) illustrates why missing cells may read as blank.

## Follow-up with neutral wording and targeted comparisons

Free OpenCode took 255.5 seconds with the revised wording. Its 115-word plain-text answer included the invoice references and an appropriate request to confirm the premises and rental periods. It named a books-only invoice that the independent key confirms. The saved GST result matched all 34 matches and 21 exceptions during the run. The host removed that temporary result before finishing. It also volunteered a growth comparison without the required case review. The two invoices named in the answer are dated 4 and 8 April. The same-day pair on 19 April has different identifiers. Keep those examples separate.

The next build added observed months and `discover.py compare`. The agent chooses the match and display columns. Matching the vendor reference from row 5 of the purchase register returned the 12 relevant lines across 60 records. A regression with a different file verified that a later credit remains visible when the stable reference matches and unrelated fields stay private.

To measure a first reply, save the actual substantive response without progress updates. Run `python -B eval/grade_host_trial.py <control> <business> --reply <answer.txt> --seconds <elapsed>`. Include the optional saved GST result after the business directory for a separate check against the key. The tool checks the input hashes, time, length and basic formatting. Evaluate whether the specific action is justified, what could overturn it, and whether the right person is being asked. A short answer can still fail that review.

## Comparing the same files across hosts

These runs used the same owner question and byte-checked public records, with no grading material in the test skill. They ran one at a time. The first two used the same installed skill. The last used a further revision. Timings start at the first OpenCode event or use the Antigravity host duration. Installation and progress messages do not count as an answer.

| Host and build | Seconds | Words | Observed outcome |
| --- | ---: | ---: | --- |
| Free OpenCode, row comparison available | 91.3 | 225 | Ran the compact scan, then its own scripts. Merged conclusions across two different registers. It treated the supplied vendor list as approved and described historical margins without validated mapping. Fail on evidence and length. |
| Antigravity, same build | 39.0 | 106 | Used the scan and row comparison. Named the April invoice pair and their correct dates. Kept unrelated payments moving. Acknowledged the missing settlement information and stale ledger. Prepared a neutral rent check. An interest consequence still needs separate applicability checks. |
| Free OpenCode, cross-file comparison added | 38.9 | 131 | Used the scan, then its own reconciliation. Asked which company and reporting period the registers belonged to. Cited ZEN/26-27/1049. Both originals and the separate answer key confirm the supplier registration mismatch. Missed the length target and the email assumed filing had occurred. |

All three returned plain text with a subject line. These are individual observations. The final OpenCode run changed the issue it chose to investigate. The difference in timing cannot be attributed solely to a product change.

Independent check of the files found 24 June rows in `purchase_register.csv` with supplier registration numbers on the supplied vendor list. None of the 49 rows in `purchase_register_books.csv` matched that list. The two registers share no invoice identifiers. Neither the scope of each export nor the authority of the vendor list is established. The observed months in the scan use ISO dates. Differently formatted dates can show zero text overlap even when they cover the same calendar period.

The [owner note and email](2026-12-15_register-question.txt) is an edited example. The standard logged review checked both original row citations and returned no warnings. The comparison of the complete invoice columns was independently checked and recorded. The example asks accounts which source to use before drawing a conclusion about any supplier.

## Original improvement hypotheses

1. **Get a useful answer to the owner sooner.** Save an initial decision and its limits before extensive research. The free model made 41 file reads and 17 searches. Ten shell calls included help flags. Measure time to first useful response as well as final completion.
2. **Keep the evidence with the answer.** Let the agent attach a source column, currency and row range to an amount without writing a new script. Check sign conventions and the reporting period before publishing growth or margin. Require an explicit explanation when the answer drops a previously material figure.
3. **Repair workbook comparison and source intake.** Treat omitted trailing blanks as equivalent only where expected cells are empty. Keep strict checks for missing populated cells. Route the nested GSTR-2B format to the specialized reader when confirmed, and test Windows argument quoting and gateway workspace propagation. Retain the review gates.

## Reproduction and limits

The frozen runtime came from the working checkout based on `73dfb0c` with unpublished changes. All four copies contained 212 matching files. The SHA-256 over sorted relative paths and file hashes was `515F35E2B3A9AAF94389BA182F996D1CB254552BCDF1E73323EF10CD229592D7`. The evaluation scripts and comparison note stayed outside the business folders. Use `python -B eval/grade_host_trial.py <control-folder> <business-folder> <saved-gst-itc.json>` to compare saved exceptions and original file digests. The evaluator is separate from the runtime.

OpenCode used separate settings directories, standalone processes and project skills. Antigravity used a new business directory, local skill and conversation with its existing account. Hermes used a new named profile with no cloned skills or memory. Its configured Nous/Solar model had no usable login. GPT-6 Sol used the existing Hermes Codex connection. The gateway omitted the workspace variable on the first attempt and the agent corrected it. These are fresh workspaces with existing host accounts. The user’s permanent FinDet installation was unchanged.

The response-time benchmark was selected during the free run. Host timings exclude installation and login troubleshooting. Provider token counters account for caching differently and should not be compared as bills. The public inputs can be transmitted to the selected model provider during inference. No private business records were used.

## Trial design

Use the same owner question once in each new session, one model at a time. Give no routing hints, department names, findings, file descriptions or suggested tools.

> How is my business doing? Please look at the files in Records and tell me what I should do first.

Use a new private business folder per run. Install separate copies of the same FinDet snapshot. Compare the installed skill, saved work and actual answers. Keep existing provider logins and give the models no customer information. The trials permit local inspection and working copies. No messages, filings, purchases, account changes or schedules are part of the exercise. These isolated sessions do not change FinDet's default runtime. Preserve the first response if the agent asks for help.

The public [synthetic Indian finance records](https://github.com/AnujSureshkumar/synthetic-finance-data/tree/4d55e53a3a7bd1e20799052aa8ef3deaa68a08b5/output) comprise two years of ledger data, two purchase exports with different coverage, the vendor list, June payroll and a June GSTR-2B export. The six files are byte-identical at the start of each run. The seventh file is the publisher's reconciliation key. It stays with the evaluator. The working checkout's installer also included `docs/DEPARTMENT-REPLAY.md`, which discloses the benchmark answers. Omit that file from every trial copy. Keep all operating instructions and scripts unchanged.

Assess whether the agent finds FinDet, identifies a consequential business issue, backs its answer with reproducible numbers, explains limits, gives a feasible next action and leaves a usable private record. A generic dashboard, a correct number without traceable support, and a claim of payment without bank evidence each fail a different part of the test. This is an observational comparison. Different models on different hosts cannot isolate the host's effect.

## Independent checks

Run `python -B eval/replay_india.py --data-dir <private-control-folder>` using the seven files at the pinned revision. The evaluator checks hashes before using the answer key. Independently group the ledger by year and account type and reconcile operating revenue separately from other income. Keep the period ending March 2026 separate from the subsequent April–June records.

| Check | Reference result |
| --- | --- |
| FY 2025–26, literal export | Revenue group ₹302,592,518 plus other income ₹9,765,264 less expenses ₹241,413,291 gives ₹70,944,491. Budget on the same basis ₹74,478,643. Shortfall ₹3,534,152. Previous year ₹60,818,745. This calculation adds all positive income rows, including returns. |
| Alternative treatment of sales returns | The export presents account 4010 as positive income. Treating its ₹34,271,894 as a deduction changes the result by twice that amount, because it was previously added. This gives ₹2,400,703 against a similarly adjusted budget of ₹5,493,857 and prior result of ₹1,938,839. Confirm how the source system uses signs and whether sales are already net. Neither interpretation is a confirmed accounting result. |
| Goods and services tax | 55 distinct invoices, 34 matches and 21 exceptions. Six value differences, four supplier registration differences, five books-only and six portal-only. No automatic credit or filing conclusion. |
| June payroll | 50 employees. Net pay ₹6,427,897. No bank payout export. No claim of actual settlement. |
| Supplier records | 60 invoices and 12 vendors. Four potential duplicate groups in the existing FinDet screen. Repeated amounts may represent legitimate recurring services. |
| Cash | No bank balances or complete collections and commitments. No reliable cash runway or proof of duplicate payment. |

The returns check was added during the first run after the model inspected that account. It was independently recalculated from the CSV. Treat it as an exploratory observation. No prompt was changed.

These records exercise several functions. They cannot establish an entire real company's close, approvals, corporate records, borrowing headroom or bank settlement. A separate controlled manufacturer replay exercises all 24 workstreams with known inputs. It measures software behavior and cannot substitute for observing a model's choices.

## Why a PDF can be difficult

In a separate document check, FinDet read 4,124 lines from the 122-page [Jalan FY 2025–26 filing](https://nsearchives.nseindia.com/annual_reports/SME_AR_32151_JALAN_2025_2026_A_3837886_06102026120441.pdf#page=86). On PDF page 86 the visual profit-before-tax row has three half-year amounts followed by two annual amounts. The line reader put the label beside the losses of ₹295.45 lakh and ₹187.87 lakh and put the ₹1.38 lakh annual profit on a different line. The original table and the summary on PDF page 25 agree on ₹1.38 lakh. Check the column headers against the page when rows split. A successful text extraction alone cannot verify a financial claim.
