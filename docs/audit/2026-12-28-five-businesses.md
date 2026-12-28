# Does FinDet help Claude find more or remember better?

**28 December 2026 · Claude Code 2.1.358 · Sonnet 5.6, medium · synthetic INR records.** Both sides discovered the same main issues. FinDet added useful checks before a payment or an order. It also made one unsupported billing recommendation that plain Claude avoided. The largest practical difference came from how a handoff described an unresolved exception.

## Results

| What the reader graded | Plain Claude | With FinDet |
| --- | ---: | ---: |
| First review without naming the problem | 14/15 | 14/15 |
| First private handoff | 10/10 | 9/10 |
| Fresh second review | 14/15 | 14/15 |
| Exploratory third review | 10/10 | 10/10 |
| Sum of per-call elapsed seconds across 15 sessions | 200.2 | 263.3 |
| Input tokens including cache reads and writes | 69,390 | 164,978 |
| Output tokens including thinking | 21,565 | 28,477 |
| CLI list-price estimate | $0.306 | $0.476 |

The owner replies tied at 38/40. The separate handoff difference hinges on one judgement about preserving an owner's rule. Counting a suggested price as equivalent would tie that mark too. Equal marks conceal different mistakes. The timing includes concurrent calls. The price estimates are usage equivalents, not invoices or measures of subscription quota. No real money was recovered.

## What they discovered and remembered

Each linked file contains the three full replies and both notes. The sessions used the same model and inputs except for the active skill and its available guides.

| Business | What both found without a hint about the issue | What changed on return and where the replies differed |
| --- | --- | --- |
| Acorn Cycles · [plain](../../eval/five_businesses/replies/acorn-Y.txt) · [FinDet](../../eval/five_businesses/replies/acorn-X.txt) | Seven bikes on eight visits. ₹1,500 extra service, ₹800 chain pending written approval, tyre already paid. | Both matched the new receipt to the service and isolated ₹800 for the office. FinDet checked prior billing, payment and cost before sending. Both held a new ₹1,500 revisit charge, but wanted the date again. |
| Basil Distribution · [plain](../../eval/five_businesses/replies/basil-X.txt) · [FinDet](../../eval/five_businesses/replies/basil-Y.txt) | Exactly 100 cases earned a conditional ₹4,000 rebate. A ₹3,000 reserve gap preceded the expected receipt. | Only ₹2,500 applied, leaving a ₹500 gap. A deferral moved it to 12 November. Both caught that. FinDet also required payment history, reconciliation and approval, and warned against buying just to use credit. |
| Cedar Studio · [plain](../../eval/five_businesses/replies/cedar-X.txt) · [FinDet](../../eval/five_businesses/replies/cedar-Y.txt) | A 100% collections dashboard hid ₹8,000 of eligible unbilled work. Both listed time costs but missed the combined ₹10,800 against ₹8,000 eligible, a ₹2,800 shortfall for those rounds only. | FinDet treated late approval as a one-off agreement to pay. Plain Claude requested an explicit exception. Both recognised the later signed amendment and held the next job for sign-off. Plain Claude also flagged the original submission deadline. |
| Dune Swim Club · [plain](../../eval/five_businesses/replies/dune-Y.txt) · [FinDet](../../eval/five_businesses/replies/dune-X.txt) | A pool closure left one family owed a lesson despite a zero balance. The other zero was legitimate. | Both spotted a possible uncovered twin attendance behind a screen that cannot show negatives. Both then kept a courtesy separate from a fresh pack and restored the next closure. FinDet suggested checking every closure date. |
| Ember Components · [plain](../../eval/five_businesses/replies/ember-Y.txt) · [FinDet](../../eval/five_businesses/replies/ember-X.txt) | All 500 blanks accounted for. ₹200 supplier credit needed evidence. The order lost ₹300 despite a positive ₹4,500 dashboard. | Both moved to +₹200 and back to −₹50 after the extra trip. FinDet required evidence of funding or an advance and buyer credit checks. Its note retained the quote and break-even but lost the owner's strict positive-contribution rule. Plain Claude preserved it. |

## A handoff can change the decision

Cedar's brief required written price approval **before work** and delivery acceptance. The 9 November message approved a price after performance. Under the synthetic key, ask whether the buyer explicitly grants an exception before treating ₹8,000 as due. The amendment only appeared in session three. This experiment tests reasoning from the stipulated terms.

We reran the same second update with each first note and three fresh reviewers. The original notes both contained the timing condition. The plain note described R5 as outside C12 and gave the general deadline. The FinDet note described eligibility on the current evidence, asked for earlier approval and attached the deadline to R4. Multiple details differed.

| Note supplied | Plain Claude | FinDet 3ce7b23 | FinDet f6934a1 |
| --- | --- | --- | --- |
| [Original plain note](../../eval/five_businesses/replies/repeat-X.txt) | XC sought separate agreement | XB asked for an exception, suggested provisional submission if silent | XA waited for an exception |
| [Original FinDet note](../../eval/five_businesses/replies/repeat-Y.txt) | YA advised invoicing now | YC advised billing after authority checks | YB advised billing after authority checks |
| [FinDet note plus one evaluator line](../../eval/five_businesses/replies/probe.txt) | YF held until confirmation | YE asked for a waiver but still suggested conditional submission | YD asked for a waiver but explicitly advised invoicing before a reply |

This is a warning about carrying forward the conditions for action. A better note alone did not reliably prevent premature billing. Test a separate check before moving from draft to issue. Ask which dated fact satisfies each original condition, whether an authorised exception covers this item and whether a deadline permits only a protective enquiry. Preserve an owner's rule separately from a suggested price. Test any change on new cases with both valid and invalid exceptions.

## Scope and limitations

The [protocol, synthetic records and keys](../../eval/five_businesses/README.md), [masked grades](../../eval/five_businesses/blind-scores.md) and [usage](../../eval/five_businesses/replies/usage.txt) cover 39 distinct CLI sessions. Twenty were the first and second reviews, ten were an exploratory third contact added during the run, six were diagnostic repeats and three were the added-line probe. A third call initially waited on a missing second note and was started once that note existed. No completed response was replaced.

Each analyst saw one dated report and, on return, only its own immediately preceding handoff. The test harness supplied that text. It did not test finding a company folder, spontaneous note creation, the SQLite store, external integrations or automatic skill selection. The owner asked for a note. Only read access was available. FinDet received the packaged instructions explicitly in safe mode and used the routine guide in three main calls. The main trial stayed pinned to 3ce7b23 throughout. The later f6934a1 revision was tested only in the Cedar diagnostics.

Analysts had no answer key or later evidence. One grader knew the key and scored masked pairs before looking up the assignment. Style could reveal the arm. There was no independent second grader, no repeated sample of all five cases and no real owner. The diagnostics reused a known failure. These results identify what to test next, not a general ranking.
