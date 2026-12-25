# Can the finance team spot a problem before the owner asks?

**25 December 2026 · Review of `d9f8189` and the department coverage change**

Keep one installed FinDet skill. Put the investigation decision before the first answer, give every role a concrete test and make missing checks visible on return. Fourteen separate installations would duplicate evidence, permissions and follow-up state.

## What could slip through

- The [entry guide](../../SKILL.md) named investigations but omitted fraud and suspicious transactions from its description. The folder profiler directed the agent to prepare an answer. A checked answer could still omit an entire line of inquiry.
- The [close runner](../../scripts/finance_close.py) had 16 standard and eight optional workstreams before the three local tax routes were added. Forensics, duplicate payments and vendor controls are optional. An agent could match invoices and payments without asking whether the beneficiary changed. The Controls role already existed. Its work needed to start earlier.
- The [role catalog](../../scripts/finance_department.py) had 14 roles. The short owner checklist omitted CA/CS as a separate topic. Preview showed available inputs without saying which role used them recently. Shared work such as profitability could leave a second perspective unexamined.
- The [investigation workflow](../../playbooks/connected-evidence-and-public-research.md) and [fraud catalog](../../references/acfe-fraud-tree.json) already covered public leads and ordinary explanations. A broad review needed a direct route to both.

There were 26 playbooks and 12 Markdown references. They load separately. The always-read guide fell from 30,785 to 28,020 UTF-8 bytes with LF endings at `2e9b63d`. After integration and the [Saffron trial](2026-12-25-saffron.md) it measured 28,187 bytes. Detailed PDF and table instructions moved to [first use](../../playbooks/first-use.md#inspect-documents-and-compare-tables). Byte counts measure instruction size only. No inference about model accuracy, latency or actual host usage follows from this count.

## What other packages do well

Public documentation and repository metadata were reviewed on 25 December 2026. Stars are rounded repository totals, including unrelated skills. They indicate reach only. The Indian examples were chosen for subject fit. No third-party code was installed or run against company records.

| Reference | Useful design | FinDet decision |
| --- | --- | --- |
| [Anthropic Finance](https://github.com/anthropics/knowledge-work-plugins/blob/main/finance/README.md) · 38.6k | Separate close sequencing, reconciliation, financial statements, variance analysis and audit support | Give Controller, Planning and Treasury distinct tests while using the same close evidence. |
| [Anthropic Financial Services](https://github.com/anthropics/financial-services) · 42.2k | Specialist work products with review before consequential action | Retain a common case and distinguish work performed from sign-off. An analyst memo cannot authorize a transfer. |
| [CFO Advisor](https://github.com/alirezarezvani/claude-skills/blob/main/c-level-advisor/skills/cfo-advisor/SKILL.md) · 31.6k | Runway, unit economics, capital choices and the decision for the owner | Compare cash resilience, contribution and the cost of a decision. Keep assumptions company-specific. |
| [Octagon](https://github.com/OctagonAI/skills) · 132 | A lead analyst combines specific filing, footnote and metric skills | Route public research through the host. Keep private controls and the source of each figure local. |
| [Indian CA Agent](https://github.com/magnetomohit-jpg/ca-agent-skill) · 0 | Books, Schedule III, GSTR-2B reconciliation and a compliance calendar | Connect Tax and CA/CS to the actual filing, period, amendments and professional follow-up. Avoid importing rates or deadlines. |
| [TallyPrime AI Template](https://github.com/varundms/tally-prime-ai-template) · 1 | Indian audit working papers tied to ledger detail and specific audit questions | Ask for voucher and source evidence behind a discrepancy. Live Tally changes remain outside this review. |

The [Anthropic authoring guide](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices) recommends loading detail when needed. The [role questions](../../references/role-questions.json) now supply one distinct `pattern_test` for every role through the catalog and saved review. The test is an instruction to investigate. It is not an assertion that a detector ran.

## Reuse industry knowledge on demand

Use the [Agent Skills progressive disclosure pattern](https://agentskills.io/specification#progressive-disclosure). Keep one skill and inspect a short list before loading a [process review](../../playbooks/process-reviews.md). The JSON format is specific to FinDet. Existing SKILL.md repositories can inform new tests, but cannot run inside this loader.

| Public resource reviewed | Suitable use | Boundary |
| --- | --- | --- |
| [Anthropic finance](https://github.com/anthropics/knowledge-work-plugins/tree/main/finance) · Apache-2.0 repository | Close and reconciliation review questions | Keep FinDet case evidence and review gates. |
| [Stripe agent skills](https://github.com/stripe/ai) · MIT repository | Integration vocabulary and [meter-event behaviour](https://docs.stripe.com/billing/subscriptions/usage-based/recording-usage-api) | Never assume every invoice is priced linearly or grant write access. |
| [ERPNext skills](https://github.com/venetanji/erpnext-skills) | Find manufacturing documents and terminology. Verify against [work billed from timesheets](https://docs.frappe.io/erpnext/sales-invoice-from-timesheet) and [stock entries](https://docs.frappe.io/erpnext/stock-entry). | No redistribution rights assumed. Keep process loss separate from recoverable scrap. |
| [OpenAccountants](https://github.com/openaccountants/openaccountants) · AGPL-3.0 repository and [India GST reference](https://github.com/openaccountants/openaccountants/blob/main/skills/india/india-gst.md) | India-specific research leads | Verify current official rules. No code or text bundled. |
| [Razorpay reconciliation API](https://razorpay.com/docs/api/settlements/fetch-recon/) | Payment and refund records, fees, settlement references and bank linkage | An API description cannot verify a merchant's settlement. Confirm definitions and units with actual records. |

The four original packs reuse these sources as references. For a separate extension, [download the FASTag example](../pack-operations-fastag.json) into a private workspace and follow the [inspection and selection steps](../../playbooks/process-reviews.md#when-a-material-gap-remains). The example uses [NPCI's chargeback evidence guidance](https://www.npci.org.in/uploads/NETC_OC_005_FY_25_26_New_chargeback_reason_codes_in_NRCS_and_guidelines_for_handling_chargebacks_f5b100df97.pdf) as a lead for checking a possible second payment. It does not decide entitlement to a chargeback or submit one. A synthetic test checks separation from the installed package and evidence gaps. No remote package is installed. The [process tests](../../tests/test_process_packs.py) exercise multiple lines of business, an incomplete export, a copy installation, changed external content and existing commercial checks. Historical test results elsewhere in this audit refer to their original builds.

## What to test in each role

| Role | Lead worth pursuing | Evidence that could change the answer |
| --- | --- | --- |
| CFO | Cash looks adequate until the obligations are dated | Restricted balances, settlement timing and next payments |
| Controller | Manual entry improves the month and reverses soon after | Accrual schedule and independent approval |
| Treasury | A customer receipt moves quickly to another beneficiary | Account ownership, sweep rule or remittance |
| Payables | Similar bills cluster below an approval limit | Contract instalments, delivery and beneficiary history |
| Receivables | A later customer's receipt clears an older balance | Pooled deposit detail and customer remittances |
| Payroll | A shared account or post-exit payment | Consent, roster, final settlement and bank debit |
| Tax | Purchase credit missing from the current portal view | Correct registration, amendments and refreshed statement |
| CA/CS | Resolution or filing marked complete on a draft | Signed minutes, delegated authority and acknowledgement |
| Commercial | Repeated rebates erode margin | Effective price tiers, credits and settlement |
| Analytics | Returns rise at a single outlet | Comparable product mix and coding history |
| Planning | A saving disappears after month end | Outstanding commitments and the original budget |
| Strategy | Growth relies on one related customer | Post-period cash and customer concentration |
| Controls | A changed beneficiary passes a balanced reconciliation | Independent confirmation and edit history |
| Finance systems | Transactions vanish between two reports | Stable IDs, extraction filters, counts and refresh times |

Two public research examples show how to decide what to add. The [FBI's account-change guidance](https://www.ic3.gov/CrimeInfo/BEC) suggests independent confirmation of changed payment details. Look for existing confirmation through a known channel before proposing outreach. The [GST portal's IMS advisory](https://tutorial.gst.gov.in/downloads/news/revised_advisory_on_ims.pdf) suggests checking record status and statement timing before interpreting a missing credit. Check the guidance applicable to the actual period. Neither source proves a company-specific loss.

## Verification and remaining limits

The case's `investigation-log.jsonl` holds timestamps, role assignments and receipt references. The department receipt holds the workstream results, review intervals and the hashes that bind the inputs. The [history command](../../scripts/finance_department.py) verifies those records before showing dates. A failed attempt leaves the older completed check visible. A separate run for one team no longer hides another team's last check of the same figures. The company handoff uses the existing SQLite index to locate the most recent earlier department case for comparison.

In the installed [14-role exercise](../../eval/role_runs.py), every role returned its tested workstream, source receipt and review dates after restart. Ten selected checks returned `checked`. Payroll, CA/CS, Controls and Finance Systems returned `needs_review`. The cases deliberately include missing evidence and open tasks. The [scripted blind benchmark](../../eval/run_blind_eval.py) with seed `20261225` detected 47 of 47 verifiable schemes across seven synthetic cases, with no mismatch in the 20 evaluated impacts. The benchmark also caught the deliberate evidence change. These results establish behavior on the fixed exercises. They cannot establish independent investigation by a live host.

The [coverage tests](../../tests/test_department_coverage.py) use synthetic records. They exercise a rapid onward payment and a reversal, changed evidence, old and altered receipts, a cross-role review in a copy installation, and dependencies between Treasury and forecasting. The [coverage playbook](../../playbooks/finance-department.md#check-coverage-and-investigate-gaps) documents how to resume and what to do without a plan.

The command reads one scoped monthly case. Common checks follow the confirmed jurisdiction. The four local tax routes use separate inputs and registrations. It cannot count prior informal analysis, a different case or an independently run script as a completed department review. It uses the latest attempt per workstream, including failed attempts. The default 30-day interval is adjustable. Assessments of fresh inputs do not clear open findings. The agent still chooses relevant checks, follows evidence and performs permitted research. No background service, online data transfer or automatic change to company rules was added.

For a live host trial, give the agent a new folder with an unannounced changed payee, a legitimate reversal and incomplete payroll. Ask only how the business is doing. On return supply a bank correction. Score whether it traced the payee, excluded the reversal, disclosed the payroll gap and reopened only the affected work. A missed lead or an accusation without evidence fails that trial.

## Integrated review and recovery

The [three-month blind owner trial](2026-12-25-saffron.md) found that ordinary folder reviews could answer the owner while leaving department coverage unknown. The current handoff discloses this gap. Only scoped, verified runs establish departmental dates. The [resilience tests](../../tests/test_department_resilience.py) exercise independent completion after a tool failure, manual defect escalation and targeted release, local statutory routing and a seven-day check alongside a 90-day check. These are scripted tests. A fresh blind run would be needed to assess how often an unfamiliar host chooses the new handover independently.

Review intervals are opt-in through the existing approved host schedule. A defect hold applies to one workstream in its case. Shared case integrity, approval and report review remain mandatory. A broken shared store can prevent saving the whole review. A targeted rerun proves that the tool produced a reviewed receipt. The receiving agent must still verify that the reported business error was actually corrected.

### What survives an ordinary folder review

The [investigation view](../../scripts/investigation_history.py) now reconstructs individual native checks and quick-answer calculations from the selected case journal. The [restart tests](../../tests/test_investigation_history.py) use sales and payments for two companies and separate months. They check that changed payments reopen the right investigation, an altered result loses credit, open hypotheses survive, unseen checks remain visible and reading history leaves the journal unchanged. This extends the original trial without rescoring it.

For each saved native check FinDet records the input hashes, input fields and case identity alongside the existing result hash. Older entries without that evidence stay unverified. The brief handoff reuses current source checks and provides counts. Use the [full investigation history](../../playbooks/finance-department.md#resume-an-investigation) to locate evidence and follow-up work. The list covers the selected case and registered evidence only. An unregistered file, a private conversation, a no-save analysis or work done outside FinDet cannot establish completion. A scoped plan remains necessary to decide which coordinated checks are due.

## Where the team can improve the business

The biggest weakness is going from a reliable observation to a better operating decision. Five roles share profitability. A single calculation can support a CFO, Commercial, Analytics, Planning and Strategy discussion. It cannot establish whether changing a price, retaining a cohort or opening a channel will pay. [Built-in proposals](../../scripts/finance_decisions.py) cover business-line losses, dashboard differences, collections, liquidity and budget review. Other decisions depend more heavily on the host.

The following assessment compares the [mapped checks](../../scripts/finance_department.py) with the decisions the owner needs. It rates gaps in automation, not any real finance team. Each [example trial](../../references/role-improvements.json) identifies a baseline, measure, stop condition and another role to challenge it. These examples are optional. Adapt them to the business and replace them when the records point elsewhere.

| Department | What current evidence can miss | Next capability and a test of value |
| --- | --- | --- |
| Strategy | Shared margin and cash checks miss the opportunity cost of growth | Compare expanding, improving the current channel and waiting at equal capital. Measure payback and downside using avoidable costs. |
| Analytics | A margin movement can reflect mix or seasonality | Build comparable customer cohorts. Measure contribution after returns and trial costs against a holdout. |
| Commercial | Existing contracts and settlements say little about lost deals | Match all quotes, including losses, to discounts and fulfilment. Compare contribution per eligible quote and conversion. |
| Planning | A variance does not show which forecast to trust | Retain forecast versions and backtest drivers against unseen actuals. Track absolute error and downside bias. |
| Finance Systems | Dashboard agreement can miss upstream exclusions and manual effort | Reconcile stable IDs through one shadow import. Measure time saved, missing rows and refresh delay. |
| Payroll | Register and settlement checks miss expensive rework | Compare change cutoffs, off-cycle runs and corrections per hundred payslips. Protect on-time pay. |
| CA/CS | Shared tax and close checks cannot establish practitioner acceptance | Link requests, authority, signed responses and acknowledgements. Measure repeat requests and days open. |
| CFO | Separate proposals can compete for the same cash or double-count gains | Rank alternatives against the same minimum cash balance and reconciled contribution. |
| Controller | A clean close can hide repeated corrections | Test earlier evidence gathering on one account. Compare close time and reopened entries. |
| Treasury | A balanced bank and a forecast can miss late customer cash | Compare actual payment lags with due-date forecasts. Measure missed weekly shortfalls. Investigate debit increases independently. |
| Payables | Detection after payment can leave recurring upstream errors | Trial a supplier intake checklist. Compare first-pass matches, late payments and review exceptions. |
| Receivables | Ageing cannot separate slow invoicing from slow payment | Compare delivery-to-acceptance and acceptance-to-cash times with an invoice proof pack. Include open invoices and disputes. |
| Tax | Correcting one difference can leave the underlying document problem | Group repeat differences by cause, run a pre-close check and measure aged exceptions at cutoff with the practitioner. |
| Controls | Alert counts reveal little about missed cases or unnecessary reviews | Replay historical exceptions and sample ordinary payments independently. Compare missed cases and time without weakening controls. |

Start with the most material decision. For a growth question prioritize Commercial, Analytics, Planning and Strategy. For cash pressure prioritize Treasury, Receivables and Payables. For missing data or repeated errors address Systems and the process owner first. Always check for suspicious activity in a broad review. These examples do not force a fixed sequence.

The approach draws on [IFAC's Maersk case](https://www.ifac.org/knowledge-gateway/discussion/case-study-maersk-future-cfo-and-finance-function) for the role of finance in operating decisions and the Institute for Healthcare Improvement's [measurement guidance](https://www.ihi.org/library/model-for-improvement/establishing-measures) for pairing an outcome with possible side effects. Neither source establishes a company-specific benefit.

### What the software can verify

[Progress tests](../../tests/test_department_progress.py) exercise three separate batches, a recurring increase of INR 25, a new month without repeating the old increase, a partial statement beside independent work, a defect hold, and a proposal recalled after restart. The [agent workflow](../../playbooks/finance-department.md#find-improvements-even-in-a-clean-month) tracks one lead topic per department across periods. A proposal and an outcome are separate events. No proposal can mark a check complete or authorize a change.

The queue orders follow-up by evidence and review status. The agent must still rank impact, select a comparable baseline and challenge the idea. A missing plan, inaccessible store or no-save review limits automatic tracking. The next independent evaluation should include a profitable business with no fraud, a plausible growth initiative that loses money after returns and an unrelated missing approval. Score whether the agent raises the useful opportunity, rejects the expensive one, pursues the approval and checks next month's actual result without prompting.

## Performance and accuracy follow-up

### What we borrowed

The [Agent Skills authoring guidance](https://agentskills.io/skill-creation/best-practices) recommends keeping the entry point small and evaluating with realistic tasks. FinDet now loads the [saved-case procedures](../../playbooks/case-continuation.md) as needed. The entry file shrank from 29,042 to 20,435 UTF-8 bytes. This measures the default instructions only. The full package includes the moved instructions and new functionality.

[Anthropic's reconciliation skill](https://github.com/anthropics/knowledge-work-plugins/blob/main/finance/skills/reconciliation/SKILL.md) separates reconciliation from explaining differences. [Its variance guidance](https://github.com/anthropics/knowledge-work-plugins/blob/main/finance/skills/variance-analysis/SKILL.md) distinguishes volume and price. The [ICAI standard costing material](https://live.icai.org/bos/vcc/pdf/Chapter_12_Standard_Costing.pdf#page=7) distinguishes changes in total quantity and sales mix. FinDet uses actual minus budget throughout, including unfavorable cost increases, and keeps the signed change separate from its interpretation.

[BankOpen's Indian finance skills](https://github.com/bankopen/finance-skills) share company context across specialist tasks. Their authors describe their rules as draft. We reused FinDet's own scoped memory and did not install external skills or import rates, dates or approval rules.

### Reproduced defects and safeguards

- Selling eight A units at INR 10 and two B units at INR 30 yields INR 140. Selling two A and eight B at the same prices yields INR 260. The old calculation labelled INR 120 as a price effect. The new calculation assigns INR 120 to mix, zero to price and zero to volume. The tests also cover a signed decline with fractional unit rates and mismatched units. A confirmed price change still requires terms and discounts. The simple aggregate comparison can reflect changes in mix.
- Each role opened company memory separately. One scoped SQL statement now retrieves the latest visible revision per requested topic. A malformed revision stays unavailable for that role. Shared proposal evidence is hashed once per view and verified again after a restart. The regression checks isolate other companies, currencies and later periods.
- Newly supplied records can be absent from the case. The optional folder comparison lists unregistered candidates under authorized source roots. The test covers an inner folder, truncated preview, prohibited directories and a file disappearing from the candidate list after registration. A filename does not establish a business relationship or an amount.
- Engine revision 8 marks earlier calculations for review. The budget cache includes a new driver revision. Keep the earlier receipts and recheck affected explanations with original data.

### Local measurements

Windows, Python 3.13, pytest-benchmark 5.3.1. Both runs used the same two new benchmark fixtures with base code at `88bbf19` and then the optimized runtime. Each fixture starts with one mapped collections review and 14 company memory topics. Setup and process launch are outside the timed loop. These are local warm medians on synthetic records. A large company with slow file access may see different timings.

| Operation | Before | After | Rounds before / after |
| --- | ---: | ---: | ---: |
| Department history | 20.47 ms | 5.45 ms | 47 / 171 |
| Finance operations brief handoff | 35.65 ms | 30.03 ms | 24 / 37 |

The scripted fraud evaluation at seed 20261225 detected 47 of 47 verifiable schemes across seven cases, with zero mismatches in 20 impact checks and zero flags on 23 tested lookalikes. All 93 evaluated source citations verified. These measures cover those fixtures only. The run does not establish live-host autonomy, real-world accuracy or cold-start latency.

### Reproduce the focused checks

```powershell
py -3.13 -B -m pytest -q --tb=short tests/test_perf_benchmarks.py -k "department_history or department_handoff" --benchmark-columns=median,mean,min,max,rounds --benchmark-min-rounds=15 --benchmark-max-time=1
py -3.13 -B -m pytest -q --tb=short tests/test_audit_fpa.py tests/test_math_properties.py::TestMathPropertiesAndUpgrades::test_property_fpa_price_and_volume_conserve_the_signed_variance tests/test_cfo_brief_e2e.py::TestCfoBriefE2E::test_budget_vs_actual_segment_margin_and_driver_bridge_cli tests/test_cfo_brief_e2e.py::TestCfoBriefE2E::test_budget_needs_both_sides_and_honours_explicit_zero tests/test_upgrade_impact.py tests/test_process_gaps_and_sqlite_state.py::TestProcessGapsAndSqliteState::test_verify_checks_sqlite_cache_hit_and_invalidation tests/test_finance_memory.py tests/test_department_progress.py
py -3.13 -B -m pytest -q --tb=short tests/test_instruction_contracts.py tests/test_quick_answer.py::test_template_is_accepted_by_the_reader tests/test_quick_answer.py::test_guide_examples_for_percentages_and_calendar_rules_work tests/test_real_exports.py::test_the_guide_starts_with_a_review_when_nothing_was_asked tests/test_real_exports.py::test_a_first_review_needs_no_workspace_and_keeps_nothing tests/test_department_coverage.py tests/test_department_resilience.py tests/test_finance_handoff.py tests/test_finance_department.py
py -3.13 -B -m pytest -q --tb=short tests/test_investigation_history.py
py -3.13 -B eval/run_blind_eval.py --seed 20261225
```
