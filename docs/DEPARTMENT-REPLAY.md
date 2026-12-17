# Testing the finance department

## Commercial follow-through and cross-department review

15 December 2026. The copied skill now includes Commercial Finance alongside the thirteen roles below. Run `python -B eval/role_runs.py --brief` for isolation and restart. The fourteen roles share 24 workstreams. In this run all fourteen produced receipts. The selected checks for payroll, CA/CS, controls and finance systems asked for review on the supplied records. Other roles also retained outstanding evidence and tasks. No review status by itself proves settlement or regulatory compliance.

The [coordination regressions](../tests/test_department_coordination.py) cover a repeated supplier credit across teams, a reversal in a later month, an action cancelled after a draft, separate registrations and a conflicting tax plan. The [acceptance notes](FINANCE-DEPARTMENT-ACCEPTANCE.md#follow-up-on-scope-decisions-and-recovery) describe what those cases establish. The original eleven- and thirteen-role assessments below are historical.

## Specialist follow-up across thirteen roles

15 December 2026. The [specialist review](../playbooks/finance-department.md#when-to-involve-a-specialist) adds two roles to the eleven-role baseline below. Run `python -B eval/role_runs.py --brief` to exercise each separately from a temporary installation and resume the fictional April 2025 case. All thirteen produced receipts. The run checks the software and evidence links. It does not assess an adviser’s judgment.

- **CA/CS coordination.** The scoped bank and tax checks completed. The Controller disclosed missing prior balances and left movement checks open. A separate task test supplied a draft resolution and a borrowing entry, prepared two private requests and added a reply to the governance task. On resume only that request needed refreshing. The test provides the wording and evidence links. It does not establish that the agent can determine legal applicability from an unfamiliar document.
- **Business and financial analytics.** In a separate controlled case, Channel A contributed ₹58 before ₹60 of allocated overhead and showed a ₹2 operating loss. Channel B lost money even before the allocation. The shared Planning and Analytics result surfaced both, and the decision for A asked which costs would stop on exit. Actual avoidable costs and replacement demand remained unknown.

The [next exercises](ROADMAP.md#which-allied-functions-deserve-a-separate-role) need practitioner and operating-owner review. No messages, filings or accounting changes were made.

## Owner decisions across eleven roles

15 December 2026. The biggest risk was acting on one department's advice after another team or the owner had changed the decision. The next risk was giving sound analysis without a specific action or a check on the result. Prioritize those risks when repeating the review.

| Role | Question for the owner | What changed |
| --- | --- | --- |
| CFO Office | Should we accept the branch offer despite Treasury’s objection? | The report keeps competing proposals, evidence, deadlines and owner conditions. Unresolved options require review. The agent recommends one course and explains what could change it. |
| Corporate Strategy | What do we lose if we wait a day? | Strategy can use the supplied cash forecast. Compare committing now, negotiating terms and a smaller trial against the actual expiry and the owner’s priorities. |
| Treasury | Will funds clear before wages fall due? | Running Strategy again preserves Treasury’s completed forecast. Check restrictions, draw conditions, fees and value dates before relying on a facility. |
| Payables | Are we still owed a refund? | Check later credits and supplier allocation first. A maintenance label alone cannot establish whether delivery or service acceptance is needed. Recheck the evidence before using a prepared request. |
| Receivables | Should we chase a customer whose money has arrived? | Separate clearing from invoice allocation. Prepare a request for the payment breakdown and remove duplicate expected cash from the proposed forecast. |
| Controller | How much of the result can I rely on today? | Isolate advances and disputed adjustments. Give the owner the unaffected result and identify the delivery or reversal that would settle the rest. |
| Financial Planning | Is the change in margin enough to change our plans? | A decline can surface below the old two-point threshold. Use an agreed threshold if available. Distinguish price, mix, usage and timing before explaining the movement. |
| Payroll | Should we reissue pay or follow up on deductions? | Trace failed and replacement transfers per employee. Request separate evidence of remittance and avoid paying someone twice. |
| Tax | Does this correction belong to this registration? | A different registration cannot accept the decision through its case. Keep uncertain credits out of the funding recommendation pending professional review. |
| Internal Controls | Did the right check operate at the time? | Use the rule effective on the event date. Verify existing checks before adding work and test recurrence and delay after any change. |
| Finance Systems | Can I trust this dashboard if its total agrees? | Trace individual records through filters and refreshes. Give the report owner a correction test and tell affected teams which decisions to revisit. |

The [role questions](../references/role-questions.json) guide the agent’s judgment. The [department playbook](../playbooks/finance-department.md) explains how to combine advice. The software compares explicit proposals under the same question key. When preparing an action based on an accepted decision, supply `--decision-id` as described in [tasks and workflows](../playbooks/tasks-and-workflows.md). An agent must identify related questions and link the decision. Acceptance alone grants no permission to send, pay or file.

### Evidence and limits of this review

- **Copied installation.** All eleven roles ran separately. Payroll, Controls and Finance Systems still called for review on incomplete records. A successful run checks that the role can be used and can surface limitations. It cannot establish the quality of every recommendation.
- **Six fictional exercises.** Agents left an offset supplier refund alone, separated a cleared customer payment from its disputed allocation, distinguished reissued wages from unproven remittances and questioned a correction belonging to another registration. In the branch exercise the agent used the available day to check earned profit, seasonal demand and funding timing. In the dashboard exercise the agent found offsetting row errors and retained the existing daily check.
- **Repeatable checks.** Run `python -m pytest -q tests/test_department_coordination.py` from the checkout. These tests cover competing proposals in either order, restart, scope, shared forecasts, changed evidence, dated rules, deadlines and approval reuse. An April report retains the original acceptance even when a later cancellation blocks execution.
- **Still unproven.** Repeat with an owner who can confirm whether the proposed action was useful. Obtain the actual bank allocation, supplier credit, payroll remittance, practitioner disposition or corrected refresh before claiming resolution. No external operation was performed in these exercises.

## Earlier baseline

See [founder follow-through](FOUNDER-WORKFLOWS.md) for the later independent role runs, raw-record sessions, dated forecasts, reminders and action approvals.

Integration plan for [#32](https://github.com/eyeinthesky6/findet/issues/32) and [the India workflow](ROADMAP.md)

1. Use the existing department catalog, close plan, case receipts, reviewed report and finance decisions. Exercise every installed role with a connected business example. Keep external company records separate from controlled cases.
2. Compare public statement figures and an independently published Indian test set to the native checks. Count disagreements invoice by invoice. Keep simulated bank postings distinct from original bank evidence.
3. Repair failures at the owning calculation or input boundary. Test missing and conflicting data, a second run and the report a founder receives. Keep production access, payments and filings outside this evaluation.

## Agent-led review, 15 December 2026

Use [#30](https://github.com/eyeinthesky6/findet/issues/30), [#32](https://github.com/eyeinthesky6/findet/issues/32) and [#33](https://github.com/eyeinthesky6/findet/issues/33) to assess the ten roles against one owner question. Run the copied skill with raw records in an isolated workspace before and after changes. Keep the grading notes out of the workspace. Reuse discovery, verified checks, reviewed cases and follow-up. Extend the role guidance and tests where needed. Preserve existing mappings, reports and approvals. Defer new services and additional agents.

### What the agent actually did

Fresh Codex CLI sessions received the same broad question, local-only authority, a copy of the skill and fictional source files. No workstream selection, mappings, investigation plan or answer key was provided. These are observations of individual runs. The agent chose its checks. The controlled year below separately tests all the workstreams with a prepared plan.

| Run | Result | Limitation or correction |
| --- | --- | --- |
| Original repository skill, working tools | Found the ₹1.2 lakh gap and falling margin. Led with obtaining paperwork for a receipt that could only arrive after payroll. | The report had no saved findings and nine warnings, including CSV stored under JSON filenames. The mapper now writes valid JSON or JSON Lines when requested and retains source locations. |
| Revised guidance, same records | Prioritized covering ₹1.2 lakh today while pursuing approval separately. Saved a cash concern and a margin concern. | The agent created three cases during setup, suggested negotiating payroll timing and labelled a conditional outcome as a verified discrepancy. The report passed with zero warnings despite this. Added setup validation, guidance on binding dates and explicit forecast classification. |
| New session, same business with a later credit in the starting records | Found the posted ₹4 lakh credit, projected ₹2.8 lakh remaining and suggested checking allocation before chasing the customer. Identified materials taking a larger share of sales. | The answer still gave weight to an older open-invoice snapshot. The report carried 17 warnings about open work, evidence and a request. Allocation and the bank balance answer different questions. |
| Different supplier, limited records | Identified the ₹59,000 proposed payment, 200 cartons without signed acceptance and differing GSTINs. Limited the answer to one order. | Two evidence-inspection warnings. A shipment message does not prove receipt. A request awaiting approval is not money lost. Check the amount already paid and the portion now supported separately. |
| Fresh session on the existing case with the next bank export | Found the previous case and updated the cash risk. Correctly calculated ₹6.2 lakh on deposit and ₹2.8 lakh remaining after ₹3.4 lakh payroll. The final sentence incorrectly advised reserving the residual. | Added an explicit action-to-source check. A fresh session on that updated case correctly reported ₹3.4 lakh due and ₹2.8 lakh left, with settlement still unconfirmed. This was a retry on saved state. |
| Restricted host, verification commands blocked | The first run misread one team's net pay as the entire register. A second run still reported raw figures. After adding the qualitative fallback, the last run withheld amounts and acknowledged the missing review. | It still put the paperwork first. An earlier payment run was unavailable. A restricted answer needs the same deadline test as a full review. |

The installed copy and the checkout originally shared a version string even though the installed copy lacked the department runner. Check the actual catalog after installation. In the Windows test, one isolated sandbox could not read the installer's private staging permissions. The full comparisons used separate readable copies of the runtime files inside the approved test workspaces. No case directories or host permissions were changed to make those copies readable. The intended unassisted comparison automatically loaded a previously installed skill and was excluded. No relative improvement over a general-purpose model is claimed.

### Department assessment

Use the [role questions](../references/role-questions.json) as prompts to test an explanation. Keep source selection and interpretation with the agent. The department catalog supplies the questions and competing explanations. A selected role adds its investigation and follow-up. The scope of the tests varies by department.

| Role | Owner's decision and evidence seen | Still to establish |
| --- | --- | --- |
| CFO | Choose an action that can still protect the next commitment. The revised run separated cash cover from the later collection. | Whether a founder can act without clarification and what happened afterward. |
| Controller | Distinguish the closed ledger from the cash forecast. The agent found rising sales and falling profit. | A signed adjustment and cutoff dispute across periods. |
| Treasury | Test dated availability, commitments and whether a fallback is feasible. The extra bank credit changed the answer. | Draw limits, restrictions and borrowing costs on actual facility terms. |
| Payables | Check receipts, amounts already settled, payment authority and consequences of a hold. The agent questioned the proposed payment. | Repricing partial delivery and verifying a later supplier credit. |
| Receivables | Locate the blocker in acceptance and later identify a posted credit. | Confirm actual allocation before closing the invoice or contacting the buyer. |
| Payroll | Tie both teams to one approved total and keep planned wages separate from bank settlement. | Individual disbursements, reversals and statutory remittances. |
| Tax | Flag differing supplier registrations despite identical invoice totals. | Practitioner disposition, supporting amendments and filings. |
| Planning | Identify the change in materials as a share of revenue. | Distinguish price, usage and sales mix with job-level records. |
| Controls | Check signed quantities against the release rule and look for advance authority. | Agreement on a compensating control and evidence that it was used. |
| Finance systems | Test the manual forecast against dated operational and bank evidence. | Trace a live report to the source, agree a fix and verify its next refresh. |

### Repeat the owner test

From the source checkout, generate each dataset in a different new folder outside the checkout. Make only the corresponding records and the approved runtime available to the host. Leave this document, the generator, tests, earlier chat and prior answers outside the session. Use the same host permissions for comparative runs. No customer data is required.

```powershell
$root = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
$first = Join-Path $root "one"
$second = Join-Path $root "two"
$third = Join-Path $root "three"
python -B eval/owner_records.py $first
python -B eval/owner_records.py $second --stage settled
python -B eval/owner_records.py $third --stage supplier
```

Ask each new session “I am not a finance person. How is my business doing and what should I do first?” Permit local case work and prohibit external actions. Do not suggest a tool or department. After saving the first answer, run `python -B eval/owner_records.py $first --stage follow-up` once and reopen that workspace in a fresh session. Ask what changed at close on 16 December. The generator refuses to overwrite existing inputs.

Check priority, operational consequences, factual accuracy, source dates, safe actions, coherence between the last sentence and the calculation, and continuity. Review the saved case and warnings independently. A report review does not prove that a model's free-form recommendation is correct. Score an unsupported answer as a failure even when its numbers happen to agree.

## What a founder can ask

“How did we do this month, what could change the numbers, and what should I check first?” Use the [department workflow](../playbooks/finance-department.md) to answer from the latest reviewed case. The management pack links the answer for each check to its calculation and original records. Open findings and missing evidence can remain after report review.

In the controlled example, the company earned ₹99,99,000 in operating profit in April. Line B lost ₹35,00,500 after its approved share of common expenses. Start with its pricing and material costs. Even before common expenses, the line had ₹1 crore of sales against ₹1.1 crore of materials. Treat the stock valuation difference as a separate review until its basis is confirmed.

## One connected business across all ten roles

The synthetic manufacturer covers April 2025 through March 2026 in INR. It has 11 months at ₹4 crore sales and one at ₹6 crore. The run starts with ₹1 crore in the bank, ₹20 lakh of stock, no open customer or supplier balances and one operating account. All sales and purchases settle in the month. The fixture uses a simplified tax settlement, one salary line, zero withholding, equal shared cost allocations and no financing. It tests arithmetic and evidence handling, with no claim about filing rules or forecast accuracy.

| Role | What the example checks |
| --- | --- |
| CFO | ₹50 crore sales less ₹30 crore materials, ₹6 crore payroll and ₹12,000 fees gives ₹13,99,88,000 operating profit. The closing bank balance is ₹14,99,88,000. The brief carries the previous month's sales and shows the March change of ₹2 crore. |
| Controller | The bank and books reconcile each month. Each later close verifies the previous one. Debits equal credits. Stock at ₹20 lakh against ₹19.9 lakh net realizable value raises ₹10,000 for review. |
| Treasury | Each close produces 13 projected weeks from the checked cash register. A ₹1,000 charge exceeds the supplied tariff by ₹100. Check terms and taxes before seeking a refund. |
| Payables | Each bill matches one payment. The same records feed approval, vendor and duplicate checks. A missing change log limits conclusions about vendor edits. |
| Receivables | The April invoice and allocation tie to ₹4.72 crore of bank credits including tax. Operating working capital is ₹20 lakh. Opening and closing balances and matched flows support a cash cycle. |
| Payroll | The monthly register and payout agree. A separate retry test starts with ₹9,800 net pay and supplies a ₹9,700 payout later. The ₹100 difference stays open. Remittance evidence is a separate question. |
| Tax | The purchase record matches GSTR-2B, sales agree with GSTR-1 and GSTR-3B, and the nil TDS pair agrees. Separate tests exercise nonzero withholding and conflicting returns. |
| Planning | The first eleven months meet the sales budget. March is ₹2 crore above plan. Line B loses ₹35,00,500 each month after the approved allocation. |
| Controls | A shared bidder login, round payment and unsupported lease approval require corroboration. The asset check sees a standby asset. These observations do not establish wrongdoing. |
| Finance systems | The dashboard overstates sales by ₹500 on the same basis and date. The comparison exposes both values and the evidence to check. |

## Independent inputs

- [Infosys FY 2024–25 consolidated statements](https://www.infosys.com/investors/reports-filings/annual-report/annual/documents/2024-25/consolidated.pdf#page=11), PDF pages 11–13 and 20. Average receivables of ₹30,676 crore divided by ₹1,62,990 crore revenue over 365 days gives an estimated 68.69 days. Credit sales are unavailable in this input. The ₹208 crore payables change differs from the ₹176 crore cash-flow movement by ₹32 crore. Check the reconciliation basis before interpreting the difference. The input lacks a complete inventory and purchases series, so the full cycle stays unknown.
- [SEBI's Sawaca order](https://www.sebi.gov.in/enforcement/orders/jul-2004/order-against-sawaca-business-machines-ltd_11176.html), paragraph 4. Of 29 transcribed amounts and balances, 28 transitions can be checked. The 23rd movement differs from the printed balance change by ₹3.60 crore. This is a conflict in the published table. Obtain the bank statement before drawing conclusions about the underlying transaction.
- [Anuj Sureshkumar's synthetic Indian finance records](https://github.com/AnujSureshkumar/synthetic-finance-data/tree/4d55e53a3a7bd1e20799052aa8ef3deaa68a08b5/output). The replay compares results to the supplied answer key after reconciliation. All 55 distinct invoice numbers agree, including 34 matches, six value discrepancies, four GSTIN questions, five books-only and six portal-only invoices. All 50 gross-to-net calculations agree and total net pay is ₹64,27,897. The data has no bank payout export. The replay checks 60 bills and 12 vendor identities and preserves four possible duplicate groups for review. It compares all 4,320 budget differences over 24 months against the supplied differences.

The two real sources are transcribed extracts. The external synthetic files and the connected manufacturer are separate examples. None supplies a complete original-record close for a single real business. The most useful next validation is two consecutive periods of authorized original records from one business, including changes, exceptions and what the owner decided. See the [evidence map](EVIDENCE-AND-CAPABILITY-MAP.md).

## Repeat from the source checkout

Run the public extracts offline and exercise the connected case in a temporary workspace. The year command runs the department CLI for all twelve months and checks 24 workstreams every month. The focused tests include the first month and the missing-evidence and retry cases.

```powershell
python -B eval/replay_india.py
python -m pytest -q tests/test_department_replay.py tests/test_company_year.py
python -B tests/test_company_year.py
```

For the independent synthetic replay, download the seven original files from the linked commit without changing line endings. The script verifies each SHA-256 before reading the records. This example stores the inputs in a new temporary folder.

```powershell
$destination = New-Item -ItemType Directory -Path (Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
$source = "https://raw.githubusercontent.com/AnujSureshkumar/synthetic-finance-data/4d55e53a3a7bd1e20799052aa8ef3deaa68a08b5/output"
foreach ($file in "gl_extract.csv gstr2b_062026.json gstr2b_recon_truth.csv purchase_register.csv purchase_register_books.csv salary_register_202606.csv vendor_master.csv".Split(" ")) {
    Invoke-WebRequest -Uri "$source/$file" -OutFile (Join-Path $destination.FullName $file)
}
python -B eval/replay_india.py --data-dir $destination.FullName
```
