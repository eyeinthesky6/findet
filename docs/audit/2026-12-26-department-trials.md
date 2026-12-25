# Can the finance department carry its work into a new month?

26 December 2026 · Local synthetic founder trials

## What was tested

The owner asked everyday questions about expansion, a payment run and a recurring operational problem. Each turn used an independent ephemeral Codex CLI session with GPT-5.6 Sol at medium reasoning effort. One host and one model limit generalization. No trial was a production filing, real company audit or proof that a recommendation caused the next month's change.

The [generator](../../eval/department_months.py) released one month at a time. Each trial folder contained only the company's cumulative synthetic records, its own private work and, where applicable, a copied installation. The owner questions included the date and business name. The agents were told to work independently, avoid web access, updates, installs and external actions, and keep the original files unchanged. No rubric, expected result, future month, repository, hints or corrective prompts were supplied to the model. I checked the hashes before and after each turn. The accounting records were not mounted as an immutable filesystem. The local sandbox and instructions restricted access. Tooling warnings, attempted drafts and incomplete responses were retained. I never edited the trial agents' records, cases, outputs or answers.

River and Orchid share a template with different cost, price and cash assumptions. Luz tests a different business in Spanish. This is a small diagnostic sample with two scenario families. The [receipt audit](../../eval/grade_department_months.py) checks original hashes, the registered records, the latest applicable decision, peer exchanges, CFO rulings, saved answer and requested artifact. It separately checks whether the checked answer appears in the reply. A passing receipt proves neither professional competence nor correct advice. Business quality was reviewed separately against the staged evidence. A date range ending in a given month counts as the review for that month. Overlap is separately tested for missed follow-ups.

### Frozen installations

| Run | Runtime fingerprint prefix | Purpose |
| --- | --- | --- |
| Prior River | `aaec614617c8` | Previous branch tip `a2f3ec1`, one July question |
| Unaided River | No installed FinDet in trial | Same first question and records, same model and tools, instructed to use no financial skill |
| River and Orchid | `700e7b959abb` | Three consecutive months each with the first new build |
| Luz | `8491e1c0acae` | Two new months with additional workpapers and finished-report guidance |
| Luz repeat | `61de52e91b77` | Independent repeat on the later build with explicit role dispositions and overlapping-period follow-ups |

The configured default model and an attempted alternative were unavailable before any model work. Early temporary directories also caused access failures. I excluded those attempts from comparisons and ran both baselines again using accessible isolated directories. Windows patch-writing errors in the scored runs counted as ordinary friction. I did not correct failed agent commands or feed the earlier answers to later trials.

## Independent business controls

- River reported July operating profit of INR 4,000. The bank held INR 9,000 and the dated payroll and rent list totaled INR 16,000. Without new settlement the gap was INR 7,000. The promised receipt was later. Expansion loses INR 1,500 monthly at stated demand. Break-even is 27.5 units, so 28 whole units are needed. August profit was INR 3,800 with INR 10,000 cash. September profit was INR 5,000 with INR 18,000 cash. Closing cash covers October's two listed obligations by INR 2,000 before any other commitments.
- Orchid reported July profit of INR 3,000. Cash of INR 18,000 fell INR 30,000 short of listed commitments. Expansion loses INR 6,300 per month and needs 33 whole units. August profit fell to INR 1,500 and the shortfall reached INR 36,900. September profit reached INR 4,200 but cash of INR 24,300 was still INR 23,700 short.
- In both cases the first month included an overstated bank balance, a disputed service quantity, grouped approvals over the delegation limit, a settled payroll item queued again, a tax difference and an incomplete stock export. The second month had a rejected prior submission. The last month showed replacement acceptance, approval, cancellation of the retry and complete stock page counts. A subsequent matching total alone cannot prove the cause or correction of an earlier mismatch.
- Luz's October register billed 50 hours against 44 signed on F1 and missed 12 signed hours on F4. At EUR 100 per hour the potential net correction is EUR 600, subject to recognition and resolution. Reported operating profit was EUR 3,500. The proposed extra bay loses EUR 150 at 15 hours. At EUR 70 contribution per hour the EUR 1,200 cost requires more than 17 hours, or 18 whole hours. November showed both a credit/payment return of EUR 600 and EUR 1,200 billed and received for F4. Another four signed hours on F9 remained unbilled. Resolving two invoices does not establish that the process improved.

See [external tool evaluation](../OSS-EVALUATION-RESULTS.md#finished-accounts-and-departmental-tools-26-december-2026) for engine comparisons and integration limits.
