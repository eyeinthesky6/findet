# What code is still here, and why?

**One skill includes the existing tools.** Start with [the question](../SKILL.md), [role tests](../references/team-review.md) and [financial methods](../references/finance-procedures.md). For saved work use [continuity](../references/continuity.md) and [case operations](../references/checked-work.md#keep-continuity).

The previous entry point made setup, a structured request for any figure and feedback part of routine work. That put the cost of a managed report on simple questions. Those instructions now live under [checked work](../references/checked-work.md) with specific triggers. No financial engine was rewritten. Existing scripts and private case formats remain available. A rationale below means a concrete use or a compatibility obligation. It does **not** establish that the code beat a native tool, a written procedure or a general model.

## Inspect the code

[Workspace memory](../scripts/workspace_memory.py) checks earlier dated notes on request and locates the latest indexed attempt. [Department review](../scripts/finance_department.py) exposes the selected procedure, tools and evidence gaps. The skill chooses what to ask. [Installation tests](../tests/test_skill_procedures.py) compare packaged workpapers with the checkout.

See the [source-to-procedure map](PROCEDURE-MAP.md) for the 113 extracted financial tests and technical safeguards.

- **Can I hire?** Start with the cash dates and the extra unit margin in [fieldwork](../references/fieldwork.md). The optional [finance_options.py](../scripts/finance_options.py) separates incremental profit and dated cash. Reach for it when a comparable, repeatable calculation is needed.
- **Did money disappear?** Keep the [investigation procedures](../references/finance-procedures.md#investigation). For a mapped population, [matching.py](../scripts/checks/matching.py) compares bills and payments. [supplier_credit.py](../scripts/checks/supplier_credit.py) follows whether a credit was actually used. Suspicion requires investigation.
- **Can I trust an old saved answer?** [quick_answer.py](../scripts/quick_answer.py) coordinates the existing request, [answer_figures.py](../scripts/answer_figures.py) recalculates values and [review_report.py](../scripts/review_report.py) gates delivery. Keep this path for managed work.
- **Can it read my files?** [pdf_access.py](../scripts/pdf_access.py), [word_documents.py](../scripts/word_documents.py) and other readers contain parsing rules. A suggested date, party, heading or total may be wrong. Check actual pages, units and signs. Never infer complete extraction from a successful open.

## How to read this register

Each link opens the retained source. Counts are physical lines including comments and blanks at recovery, not complexity scores. The symbol is a navigation aid, not an instruction to invoke it. The 113 Python files under scripts include imported modules. Do not run them in sequence.

| Disposition | When it belongs |
| --- | --- |
| Check | Reproduce a scoped calculation or test on confirmed evidence. |
| Case | Preserve an existing managed format, audit trail, authority boundary or saved result. |
| Input | Use when native import or repeatable mapping needs help. Validate output against originals. |
| Review | Compatibility or advisory heuristics. Test against the written method before expanding. Never rely on these as proof. |
| Support | Installation, integrity or separately authorized maintenance. No automatic startup in the skill. |
| Dev | Development, simulation, evaluation or maintainer operations. Never include in the skill. |

**First simplification candidates.** Compare ordinary questions without the answer wrapper, host extraction against the current readers on mixed files, and written inquiry against lead generators. Compare exact evidence coverage, false allegations, missed risks, time, tokens and saved outcomes. Remove a helper only after checking callers, preserving existing case replay, showing no regression on held-out records and providing a rollback. Consent, filing limits and failed report checks are never optimization targets.

The list covers Python in scripts, eval and tools plus executable maintainer and tracker scripts. The [test suite](../tests) and [CI definitions](../.github/workflows) are verification infrastructure. The [tracker settings](../.todo-tracker.config.js) and sample fixtures supply developer inputs. Keep them outside the installation. The [inventory test](../tests/test_skill_procedures.py) flags omissions. This is a source inventory, not a certification of every calculation.

## Toolkit modules (67)

| Source | Lines | Example symbol | Use | Reason to retain |
| --- | ---: | --- | --- | --- |
| [analysis_capacity.py](../scripts/analysis_capacity.py) | 105 | `capacity` | Support | When a large analysis could exhaust memory, bound work to available host capacity. |
| [answer_figures.py](../scripts/answer_figures.py) | 2,648 | `months_in` | Check | Recompute reported figures from designated originals so an edited answer cannot supply its own evidence. |
| [answer_rows.py](../scripts/answer_rows.py) | 445 | `number` | Review | For a checked table, separate reported totals, units and ledger rows to avoid counting subtotals twice. Confirm inferred meaning. |
| [answer_wording.py](../scripts/answer_wording.py) | 708 | `sentences` | Review | Flag mismatched dates, amounts or payment claims in a checked draft. Heuristics cannot approve its meaning. |
| [case_manager.py](../scripts/case_manager.py) | 4,558 | `accusatory_term` | Case | Preserve identifiers, evidence and case transitions so interrupted work can resume without a second case. |
| [cfo_brief.py](../scripts/cfo_brief.py) | 1,582 | `build_cfo_brief` | Case | Rebuild a saved brief with fact lineage when a founder returns to an earlier decision. |
| [company_books.py](../scripts/company_books.py) | 333 | `literal` | Check | Build or recheck an owner-confirmed starter workbook when no books exist. Never replace a maintained ledger. |
| [department_analysis.py](../scripts/department_analysis.py) | 443 | `require` | Check | Execute explicitly mapped comparisons, schedules and scenario calculations at scale while preserving unmatched rows. |
| [department_report.py](../scripts/department_report.py) | 119 | `publish` | Case | Combine saved departmental journals into one readable snapshot so earlier dissent and blocked work survive handoffs. |
| [department_reviews.py](../scripts/department_reviews.py) | 257 | `records_by_department` | Case | Track which departments actually examined the current evidence, including missing or changed sources. |
| [discover.py](../scripts/discover.py) | 1,114 | `profile_folder` | Input | Profile unfamiliar folders and normalize a specified layout. Confirm all proposed field meanings with examples. |
| [document_evidence.py](../scripts/document_evidence.py) | 51 | `read_document_lines` | Input | Provide stable locators in text documents so a reviewer can find the exact supporting passage. |
| [due_dates.py](../scripts/due_dates.py) | 218 | `month_number` | Check | Look up dated obligations from a supplied rules file. Escalate missing applicability rather than guessing a deadline. |
| [export_excel.py](../scripts/export_excel.py) | 564 | `sanitize_excel_text` | Check | Write a shareable multi-sheet audit workbook with protections against spreadsheet formula injection. |
| [extract_optional.py](../scripts/extract_optional.py) | 1,415 | `cmd_check` | Input | Read uncommon file formats with optional libraries when native readers cannot expose usable rows. |
| [feedback_transport.py](../scripts/feedback_transport.py) | 95 | `validate_report` | Support | Isolate consented feedback delivery and its restricted payload from offline finance work. |
| [finance_close.py](../scripts/finance_close.py) | 1,232 | `Module` | Case | Replay a confirmed monthly scope with the same checks and inputs after corrections. |
| [finance_decisions.py](../scripts/finance_decisions.py) | 262 | `evidence_status` | Case | Keep alternative actions, evidence and eventual outcomes linked across decisions. |
| [finance_department.py](../scripts/finance_department.py) | 1,065 | `Role` | Case | Run a selected registered workstream and expose coverage receipts for managed cases. The agent selects the question. |
| [finance_handoff.py](../scripts/finance_handoff.py) | 392 | `identity` | Case | Reconstruct outstanding case and inbox work on restart to avoid dropping unresolved items. |
| [finance_memory.py](../scripts/finance_memory.py) | 421 | `run` | Case | Recall prior company decisions across monthly cases without relying on chat history. |
| [finance_operations.py](../scripts/finance_operations.py) | 1,371 | `FinanceOperations` | Case | Resume approved recurring work or use one explicitly selected journal if the index is unavailable. A scheduled wake gives no new permission. |
| [finance_options.py](../scripts/finance_options.py) | 188 | `compare` | Check | Separate incremental profit from binding payment dates before recommending a commitment. |
| [finance_plan.py](../scripts/finance_plan.py) | 199 | `draft_finance_plan` | Check | Draft a next-period budget with comparable owner-defined assumptions and cost changes. |
| [finance_resources.py](../scripts/finance_resources.py) | 195 | `run` | Case | Locate company systems from an authorized directory without granting access or connecting automatically. |
| [finance_review.py](../scripts/finance_review.py) | 397 | `scope` | Case | Preserve the judgments behind a managed investigation separately from generated outputs. |
| [finance_tasks.py](../scripts/finance_tasks.py) | 596 | `agenda` | Case | Keep scoped approvals, tasks and reminders distinct so preparation cannot trigger unauthorized delivery. |
| [finance_tracker.py](../scripts/finance_tracker.py) | 161 | `track` | Check | Create an approved local tracking sheet with example data separated from actual activity. |
| [finmath.py](../scripts/finmath.py) | 985 | `FinDataError` | Check | Share decimal parsing, normalization and source handling across repeatable money calculations. |
| [finverify.py](../scripts/finverify.py) | 332 | `compute_verdict` | Check | Recheck period, source, units, accounting and formula for formal claims before sign-off. |
| [founder_report.py](../scripts/founder_report.py) | 617 | `latest_bank_close_runs` | Case | Render linked incidents and an anonymized map for a saved case without exposing the raw table. |
| [host_request.py](../scripts/host_request.py) | 69 | `capture` | Case | Capture authorized single-case host requests to prevent accidental scope changes across turns. |
| [incidents.py](../scripts/incidents.py) | 154 | `incident_key` | Case | Provide stable incident references so one event seen by several checks can be reconciled. |
| [install_skill.py](../scripts/install_skill.py) | 701 | — | Support | Install, inspect and roll back managed copies while keeping case data outside the installation. |
| [investigation_history.py](../scripts/investigation_history.py) | 181 | `investigations` | Case | Inspect case receipts without rewriting earlier evidence or manufacturing a completed step. |
| [invoice_match.py](../scripts/invoice_match.py) | 538 | `match_invoices` | Check | Compare bills with orders and receipts or supplier records. Settlement matching alone misses overbilling. |
| [jurisdictions.py](../scripts/jurisdictions.py) | 829 | `normalize_jurisdiction` | Check | Enforce explicit jurisdiction boundaries instead of inferring applicable law from currency. |
| [local_ocr.py](../scripts/local_ocr.py) | 145 | `load_ocr_engine` | Input | Read scans locally on request where no text is embedded. Verify results visually before relying on them. |
| [maker_feedback.py](../scripts/maker_feedback.py) | 360 | `MakerFeedback` | Support | Maintain the owner's consent choice and prepare limited diagnostics only for opted-in feedback. |
| [map_table.py](../scripts/map_table.py) | 2,181 | `find_heading_row` | Input | Apply a confirmed mapping repeatedly to messy exports so transformations can be reproduced. |
| [money_map.py](../scripts/money_map.py) | 329 | `build_money_map` | Check | Trace amounts through declared systems while retaining evidence on both sides of each handoff. |
| [mrp_netting.py](../scripts/mrp_netting.py) | 336 | `read_on_hand` | Check | Net inventory requirements by need date to reveal shortages masked by period totals. |
| [pdf_access.py](../scripts/pdf_access.py) | 571 | `infer_path_date_hint` | Input | Handle access and extract page layout from digital PDFs when a stable page reference matters. |
| [process_packs.py](../scripts/process_packs.py) | 163 | `catalog` | Review | Retrieve trade-specific prompts against the company's declared operating model. Never infer industry from a label. |
| [profile_manager.py](../scripts/profile_manager.py) | 540 | `load_profile` | Case | Preserve existing company mappings and declarative checks across periods with controlled updates. |
| [propose_hypotheses.py](../scripts/propose_hypotheses.py) | 188 | `propose_hypotheses` | Review | Replay the existing neutral hypothesis list on forensic cases. Treat suggestions as prompts for contrary evidence. |
| [quick_answer.py](../scripts/quick_answer.py) | 456 | `run` | Case | Validate and save an explicitly checked answer or isolate a disposable review inside an approved private Windows workspace. Ordinary questions need no wrapper. |
| [record_leads.py](../scripts/record_leads.py) | 574 | `repeated_documents` | Review | Screen large collections for rows that warrant attention. A suggestion cannot substitute for a confirmed finding. |
| [review_cycle.py](../scripts/review_cycle.py) | 374 | `scope` | Case | Persist departmental challenges and CFO rulings so a saved decision can be reopened with the objections intact. |
| [review_report.py](../scripts/review_report.py) | 2,279 | `calculations_outside_scope` | Case | Block unsupported formal report text before delivery. A failed review stays blocked. |
| [scenario_plan.py](../scripts/scenario_plan.py) | 393 | `project` | Check | Roll a declared multi-period scenario forward through cash, debt and earnings to expose inconsistent assumptions. |
| [security_guard.py](../scripts/security_guard.py) | 576 | `SecurityGuardError` | Support | Enforce offline boundaries, safe paths and integrity checks consistently in executable workflows. |
| [self_update.py](../scripts/self_update.py) | 415 | `UpdateError` | Support | Apply owner-enabled release updates and rollback only to supported direct copies. |
| [skill_package.py](../scripts/skill_package.py) | 125 | `dependency_command` | Support | Keep install and release file inventories aligned and prevent trial material leaking into the toolkit. |
| [state_store.py](../scripts/state_store.py) | 3,080 | `stable_hash` | Case | Preserve existing SQLite records and migrations so case history survives host and version changes. |
| [statement_claims.py](../scripts/statement_claims.py) | 393 | `Comparison` | Check | Rebuild statement comparisons from dated evidence independently of a drafted explanation. |
| [statement_review.py](../scripts/statement_review.py) | 550 | `preview` | Case | Preview and save reproducible statement comparisons with their exact source scope. |
| [suspicious_leads.py](../scripts/suspicious_leads.py) | 839 | `Table` | Review | Scan raw transactions for specific payment red flags missed by general reconciliation. Investigate false positives. |
| [tax_position.py](../scripts/tax_position.py) | 993 | `Position` | Check | Reconstruct tax balances on supplied evidence for accountant review without signing or filing. |
| [transaction_claims.py](../scripts/transaction_claims.py) | 703 | `calculate` | Check | Recompute selected transaction facts from registered originals to detect stale or altered sources. |
| [transaction_review.py](../scripts/transaction_review.py) | 463 | `save` | Case | Persist scoped comparisons and checked answers that can be replayed after a restart. |
| [triage.py](../scripts/triage.py) | 1,533 | `classify_pattern_tier` | Case | Deduplicate saved verification results so overlapping alerts do not overstate exposure. |
| [update_transport.py](../scripts/update_transport.py) | 38 | `download` | Support | Restrict downloads for an authorized update to the published release channel. |
| [verify_checks.py](../scripts/verify_checks.py) | 2,149 | — | Check | Expose established deterministic checks through a common entry point for reproducible managed reviews. |
| [word_documents.py](../scripts/word_documents.py) | 661 | `read_ole_streams` | Input | Read Word body text in order and identify scope limits when native extraction is insufficient. |
| [workspace_memory.py](../scripts/workspace_memory.py) | 871 | `earlier_notes` | Case | Surface pending work and omissions on resume. Verify and publish private notes without overwriting earlier versions. |

## Financial checks (47)

| Source | Lines | Example symbol | Use | Reason to retain |
| --- | ---: | --- | --- | --- |
| [__init__.py](../scripts/checks/__init__.py) | 20 | — | Check | Keep the checks namespace importable by established callers. No finance judgment belongs in initialization. |
| [ar_close.py](../scripts/checks/ar_close.py) | 399 | `check_ar_close_controls` | Check | At close, flag receipts applied across accounts or periods before treating debt as settled. |
| [asset_continuity.py](../scripts/checks/asset_continuity.py) | 224 | `parse_continuity_window` | Check | When plant purchases disagree with use, reconcile asset records to operating evidence. |
| [bank_activity.py](../scripts/checks/bank_activity.py) | 132 | `check_bank_activity` | Check | Summarize a supplied account's movements without presenting them as company profit. |
| [bank_balance.py](../scripts/checks/bank_balance.py) | 183 | `StatementMovement` | Check | Recompute running balances and statement totals to expose dropped or sign-reversed rows. |
| [bank_close.py](../scripts/checks/bank_close.py) | 457 | `Posting` | Check | Compare one bank and cash book over fixed dates so timing differences remain visible. |
| [bank_patterns.py](../scripts/checks/bank_patterns.py) | 418 | `Movement` | Review | Screen repeated debits, returns and transfer patterns across long statements. Inspect originals before escalation. |
| [bank_register.py](../scripts/checks/bank_register.py) | 383 | `credit_line_text` | Check | Consolidate posted statements and isolate internal transfers that would inflate inflows. |
| [bank_review.py](../scripts/checks/bank_review.py) | 313 | `check_bank_review` | Check | Compare settlement dates with bill terms and surface obligations requiring further evidence. |
| [bill_statement.py](../scripts/checks/bill_statement.py) | 144 | `check_bill_statements` | Check | Check printed summary arithmetic separately from underlying ledger completeness. |
| [collections.py](../scripts/checks/collections.py) | 314 | `export_receipt_leads` | Check | Reconcile invoice allocations to actual bank credits so a paid flag alone cannot clear debt. |
| [completeness.py](../scripts/checks/completeness.py) | 657 | `check_completeness_and_controls` | Check | Test sequence and support gaps across a population before claiming coverage. |
| [controller.py](../scripts/checks/controller.py) | 915 | `check_controller_audit` | Check | Reconcile trial balance and financial statements for a mapped close. Balanced postings alone cannot prove accuracy. |
| [dashboard_review.py](../scripts/checks/dashboard_review.py) | 75 | `check_dashboard_review` | Check | Challenge a displayed metric with independent evidence to detect stale reports or scope differences. |
| [delta_watch.py](../scripts/checks/delta_watch.py) | 115 | `check_delta_watchlist` | Check | Diff comparable monthly master records to find sensitive changes hidden by stable totals. |
| [discrepancies.py](../scripts/checks/discrepancies.py) | 924 | `check_amount_qty_rate` | Check | Recalculate quantity, price and invoice totals across all mapped lines. |
| [duplicates.py](../scripts/checks/duplicates.py) | 643 | `compare_document_numbers` | Review | Screen exact and near repeats at volume. Keep candidates separate from confirmed duplicate cash loss. |
| [expense_claims.py](../scripts/checks/expense_claims.py) | 217 | `check_expense_claim_support` | Check | Trace reimbursement claims to supporting documents before accepting the payable or suspecting abuse. |
| [expense_heads.py](../scripts/checks/expense_heads.py) | 128 | `expense_entry_kind` | Check | Group spending on a declared basis so cash movements and accounting expenses stay distinct. |
| [finance_ops.py](../scripts/checks/finance_ops.py) | 1,962 | `check_finance_ops_summary` | Check | Replay ageing and spend outlier tests consistently across months. Confirm cutoff and local applicability. |
| [forensics.py](../scripts/checks/forensics.py) | 2,343 | `check_forensic_red_flags` | Review | Reproduce multi-row risk patterns with false-positive checks when investigating a specific exposure. |
| [fpa_marketplace.py](../scripts/checks/fpa_marketplace.py) | 442 | `costs_shown_negative` | Check | Reconcile marketplace economics and price, volume or mix effects against budget instead of relying on net payout. |
| [gst_reconcile.py](../scripts/checks/gst_reconcile.py) | 2,177 | `load_gstr2b_records` | Check | Compare input-credit evidence to the purchase register for adviser investigation. Never file. |
| [india_payroll.py](../scripts/checks/india_payroll.py) | 190 | `check_india_payroll` | Check | Screen local payroll contribution evidence and flag missing support for professional review. |
| [india_tds.py](../scripts/checks/india_tds.py) | 166 | `load_india_rules` | Check | Select dated withholding rules for an applicable period so current parameters are not used retroactively. |
| [invoice_forensics.py](../scripts/checks/invoice_forensics.py) | 457 | `check_invoice_forensics` | Review | Cross-check invoice metadata and record anomalies for corroboration. Metadata alone proves no misconduct. |
| [matching.py](../scripts/checks/matching.py) | 1,349 | `check_invoice_payment_matching` | Check | Pair settlements and net credits before reporting open invoices. Preserve uncertain matches. |
| [operational_intake.py](../scripts/checks/operational_intake.py) | 161 | `load_operational_packet` | Check | Validate agent-prepared observations against originating operational evidence to catch unsupported assertions. |
| [operational_review.py](../scripts/checks/operational_review.py) | 152 | `ReviewRule` | Check | Recompute a scoped procurement or payout question from operational records rather than a generic risk score. |
| [payout_reassessment.py](../scripts/checks/payout_reassessment.py) | 149 | `assess_payout` | Check | Reassess a disputed payout against authority valid on its date. Keep later approval separate. |
| [payroll.py](../scripts/checks/payroll.py) | 709 | `month_of_source` | Check | Reconcile payroll changes and bank movement before treating a register as payment. |
| [process_gaps.py](../scripts/checks/process_gaps.py) | 432 | `check_process_gaps` | Check | Test actual process events against declared controls to distinguish skipped steps from missing logs. |
| [procurement.py](../scripts/checks/procurement.py) | 168 | `check_procurement_bids` | Review | Compare bidding and award evidence across purchases for repeated patterns that deserve inquiry. |
| [profitability.py](../scripts/checks/profitability.py) | 153 | `check_profitability` | Check | Reconcile segment results to independent company totals before advising on product or customer economics. |
| [register.py](../scripts/checks/register.py) | 259 | `Movement` | Check | Tie point of sale movements to books and supporting evidence to locate missing takings. |
| [spend_channels.py](../scripts/checks/spend_channels.py) | 162 | `is_petty_cash_row` | Check | Trace cards and petty cash separately to expose missing settlements and unsupported items. |
| [statutory_caro.py](../scripts/checks/statutory_caro.py) | 472 | `MsmePaymentLimit` | Check | Screen supplied Indian governance evidence for adviser questions without making an audit certification. |
| [statutory_common.py](../scripts/checks/statutory_common.py) | 701 | `tax_review_scope` | Check | Share normalization and evidence handling across country checks to keep equivalent inputs comparable. |
| [statutory_repeats.py](../scripts/checks/statutory_repeats.py) | 701 | `Columns` | Check | Detect repeated statutory rows before counting obligations or exceptions twice. |
| [supplier_credit.py](../scripts/checks/supplier_credit.py) | 221 | `credit_date` | Check | Follow a supplier credit through offsets or reimbursement to distinguish issuance from realization. |
| [tax_crossfile.py](../scripts/checks/tax_crossfile.py) | 492 | `check_tax_crossfile_reconciliation` | Check | Compare sales and tax records across filings and books to isolate differences for adviser review. |
| [treasury_inventory.py](../scripts/checks/treasury_inventory.py) | 283 | `check_treasury_and_inventory` | Check | Run mapped valuation and stock ageing tests where book values can hide cash or inventory risk. |
| [uae_statutory.py](../scripts/checks/uae_statutory.py) | 971 | `load_uae_rules` | Check | Isolate UAE screening rules and evidence limits from other countries. Adviser review only. |
| [uk_statutory.py](../scripts/checks/uk_statutory.py) | 1,469 | `load_uk_rules` | Check | Isolate UK screening rules and evidence limits from other countries. Adviser review only. |
| [us_statutory.py](../scripts/checks/us_statutory.py) | 1,490 | `load_us_rules` | Check | Isolate US screening rules and evidence limits from other countries. Adviser review only. |
| [vendors.py](../scripts/checks/vendors.py) | 877 | `bank_change_approval_date` | Check | Check vendor identity and shared beneficiary details before escalating a possible diversion. |
| [working_capital.py](../scripts/checks/working_capital.py) | 217 | `Amount` | Check | Compare dated balances and terms so conflicting definitions cannot silently change a liquidity conclusion. |

## Simulators and graders (17)

| Source | Lines | Example symbol | Use | Reason to retain |
| --- | ---: | --- | --- | --- |
| [business_months.py](../eval/business_months.py) | 115 | `stage` | Dev | Stage one synthetic business period at a time to prevent future information leaking into decisions. |
| [close_receipt.py](../eval/close_receipt.py) | 73 | `review` | Dev | Verify the released synthetic months and run the supplier check independently of model choice. |
| [department_months.py](../eval/department_months.py) | 114 | `clinic` | Dev | Expose the same dated department records to each model so comparisons share a cutoff. |
| [founder_scenarios.py](../eval/founder_scenarios.py) | 134 | `prepare` | Dev | Supply repeatable founder questions where there is no single numeric answer. |
| [generate_synthetic_cases.py](../eval/generate_synthetic_cases.py) | 1,811 | `generate_all` | Dev | Generate cases with known planted discrepancies so detection and false positives can be measured. |
| [grade_business_months.py](../eval/grade_business_months.py) | 163 | `intact` | Dev | Inspect saved business outcomes separately from the agent under test. |
| [grade_department_months.py](../eval/grade_department_months.py) | 84 | `audit` | Dev | Verify departmental receipts without completing missing work for the agent. |
| [grade_host_trial.py](../eval/grade_host_trial.py) | 77 | `verify_inputs` | Dev | Check the host response and available saved evidence independently of its claims. |
| [hermes_schedule.py](../eval/hermes_schedule.py) | 80 | — | Dev | Verify Windows scheduler integration using only synthetic work. |
| [history_search.py](../eval/history_search.py) | 85 | `exercise` | Dev | Measure offline retrieval quality before changing how prior cases are located. |
| [owner_records.py](../eval/owner_records.py) | 134 | `prepare` | Dev | Create fictional records to test ordinary first use without exposing a company. |
| [paired_inquiry.py](../eval/paired_inquiry.py) | 120 | `prompts` | Dev | Compare decisions under controlled evidence changes to isolate the effect of one fact. |
| [replay_india.py](../eval/replay_india.py) | 152 | `require` | Dev | Repeat country-specific examples on fixed public or synthetic inputs. |
| [replay_money.py](../eval/replay_money.py) | 125 | `stage` | Dev | Release one invented report or prompt at a time and verify unchanged records before a follow-up. |
| [role_runs.py](../eval/role_runs.py) | 98 | `exercise` | Dev | Exercise one installed department at a time so a strong CFO answer cannot hide a weak specialist. |
| [run_blind_eval.py](../eval/run_blind_eval.py) | 1,157 | `run_evaluation` | Dev | Keep expected answers on the grader side of the blind evaluation boundary. |
| [season_harness.py](../eval/season_harness.py) | 429 | `Season` | Dev | Test continuity across simulated business episodes. |
| [watch_reminders.py](../eval/watch_reminders.py) | 51 | `exercise` | Dev | Exercise reminder delivery and restart behavior against a real local worker. |

## Maintainer and developer tools (27)

| Source | Lines | Example symbol | Use | Reason to retain |
| --- | ---: | --- | --- | --- |
| [build_plugin.py](../tools/build_plugin.py) | 77 | `plugin_files` | Dev | Package the Claude variant without a competing updater and retain shared safety instructions. |
| [build_skill_release.py](../tools/build_skill_release.py) | 206 | `changelog_releases` | Dev | Build the optional managed archive from a selected revision with an auditable inventory. |
| [check_capability_guard.py](../tools/check_capability_guard.py) | 421 | `DestructiveFinding` | Dev | Detect unreviewed changes to capability boundaries before release. |
| [check_circular_imports.py](../tools/check_circular_imports.py) | 168 | `find_import_cycles` | Dev | Catch import cycles that can break standalone command use. |
| [check_code_safety.py](../tools/check_code_safety.py) | 563 | `audit_script_ast` | Dev | Scan executable changes for unsafe constructs before they reach a package. |
| [feedback_sheet.gs](../tools/feedback_sheet.gs) | 105 | — | Dev | Handle the optional maintainer spreadsheet workflow separately from customer evidence. |
| [feedback_worker.mjs](../tools/feedback_worker.mjs) | 256 | — | Dev | Keep hosted, consented feedback intake and deduplication outside the finance skill. |
| [run_precommit_hook.py](../tools/git_hooks/run_precommit_hook.py) | 147 | — | Dev | Apply repository checks without silently hiding unstaged work. |
| [install_git_hooks.py](../tools/install_git_hooks.py) | 86 | — | Dev | Set up repository checks consistently for developers. |
| [maker_feedback_github.py](../tools/maker_feedback_github.py) | 115 | `DeliveryError` | Dev | Keep permissioned issue publication outside user installations. |
| [maker_feedback_inbox.py](../tools/maker_feedback_inbox.py) | 254 | `Inbox` | Dev | Review collected feedback and disposition without granting the runtime maintainer access. |
| [publish_hosted_feedback.py](../tools/publish_hosted_feedback.py) | 103 | `HostedInbox` | Dev | Run the hosted publication step under maintainer credentials only. |
| [report_code_hotspots.py](../tools/report_code_hotspots.py) | 145 | `Hotspot` | Dev | Locate concentrated maintenance risk before deciding which legacy helpers to simplify. |
| [run_bandit.py](../tools/run_bandit.py) | 54 | `run_bandit_check` | Dev | Run the established Python security scanner with the project settings. |
| [run_gitleaks.py](../tools/run_gitleaks.py) | 68 | `run_staged_secret_scan` | Dev | Prevent accidentally committing secrets alongside tooling or trial evidence. |
| [run_math_audit.py](../tools/run_math_audit.py) | 87 | `find_fixed_precision_calls` | Dev | Repeat numeric and accounting guard checks after a calculation change. |
| [run_osv_scan.py](../tools/run_osv_scan.py) | 142 | `run_osv_scan` | Dev | Check dependencies for published vulnerabilities before packaging. |
| [analyze-patterns.cjs](../tools/todo-tracker/analyze-patterns.cjs) | 92 | — | Dev | Inspect developer task-marker rules when a scan misses a known form. |
| [quick-validation-test.js](../tools/todo-tracker/quick-validation-test.js) | 141 | — | Dev | Smoke-test the task tracker before a full tracker verification. |
| [test-exclusion.js](../tools/todo-tracker/test-exclusion.js) | 37 | — | Dev | Ensure ignored paths do not become false maintenance tasks. |
| [test-suite.js](../tools/todo-tracker/test-suite.js) | 360 | — | Dev | Retain the JavaScript tracker regression suite for existing developer workflows. |
| [test-suite.sh](../tools/todo-tracker/test-suite.sh) | 131 | — | Dev | Support the shell entry point to the existing tracker suite. |
| [todo-tracker.cjs](../tools/todo-tracker/todo-tracker.cjs) | 7,223 | — | Dev | Maintain the existing repository task inventory. This is unrelated to company tasks. |
| [verify-pattern-coverage-advanced.cjs](../tools/todo-tracker/verify-pattern-coverage-advanced.cjs) | 431 | — | Dev | Check complex task-marker patterns before modifying the tracker. |
| [verify-pattern-coverage.cjs](../tools/todo-tracker/verify-pattern-coverage.cjs) | 225 | — | Dev | Retain the CommonJS coverage command used with legacy tracker rules. |
| [verify-patterns.cjs](../tools/todo-tracker/verify-patterns.cjs) | 113 | — | Dev | Preserve the CommonJS pattern validation entry point pending a caller audit. |
| [verify-patterns.js](../tools/todo-tracker/verify-patterns.js) | 117 | — | Dev | Preserve the JavaScript pattern verification entry point pending a duplicate check. |
