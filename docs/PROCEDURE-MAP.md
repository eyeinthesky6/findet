# Procedures recovered from the complete skill

This index connects each baseline module to a specific financial test or safeguard. Start with the owner's question. Use only the relevant section. The symbol is a source landmark, not an instruction to execute it. The financial reasoning is available to an agent without Python. Exact parsers, dated rule tables, approval checks, state formats and evidence verification remain in the complete package. Maintenance entries protect the installation and authorize no financial work.

For a business review, start with [business discovery](../references/business-discovery.md). The [worked examples](../references/business-models.md) supply optional depth. The individual procedures link to the relevant department and supporting checks. See [source notes](../references/third-party-finance.md#business-model-procedures).

Source baseline `f34d4fb` plus the shared private record helper extracted during recovery. Recheck the linked behavior and existing tests before changing an implementation. Keep evidence of equivalent behavior and a rollback path before removal.

## Scope and sources

| Baseline module | Source landmark | Procedure in the skill |
| --- | --- | --- |
| [analysis_capacity.py](../scripts/analysis_capacity.py) | `capacity` | [Large or slow sources](../references/tests-scope.md#large-or-slow-sources) |
| [discover.py](../scripts/discover.py) | `profile_folder` | [Conflicting interpretations](../references/tests-scope.md#conflicting-interpretations) |
| [document_evidence.py](../scripts/document_evidence.py) | `read_document_lines` | [Quotations](../references/tests-scope.md#quotations) |
| [extract_optional.py](../scripts/extract_optional.py) | `cmd_pdf_batch` | [Conversions](../references/tests-scope.md#conversions) |
| [local_ocr.py](../scripts/local_ocr.py) | `ocr_rows` | [Scans](../references/tests-scope.md#scans) |
| [pdf_access.py](../scripts/pdf_access.py) | `extract_digital_pdf_content` | [Invoices and letters](../references/tests-scope.md#invoices-and-letters) |
| [word_documents.py](../scripts/word_documents.py) | `read_word_blocks` | [Word tables](../references/tests-scope.md#word-tables) |
| [map_table.py](../scripts/map_table.py) | `cmd_map` | [Mixed formats](../references/tests-scope.md#mixed-formats) |
| [profile_manager.py](../scripts/profile_manager.py) | `cmd_save_recipe` | [Reusing a map](../references/tests-scope.md#reusing-a-map) |
| [jurisdictions.py](../scripts/jurisdictions.py) | `build_country_discovery_plan` | [Country and registration](../references/tests-scope.md#country-and-registration) |
| [answer_rows.py](../scripts/answer_rows.py) | `trace_difference` | [Totals in the detail](../references/tests-scope.md#totals-in-the-detail) |
| [answer_figures.py](../scripts/answer_figures.py) | `calculate` | [Period boundaries](../references/tests-scope.md#period-boundaries) |
| [finmath.py](../scripts/finmath.py) | `require_single_currency` | [Money arithmetic](../references/tests-scope.md#money-arithmetic) |
| [verify_checks.py](../scripts/verify_checks.py) | `_run_check` | [Review perimeter](../references/tests-scope.md#review-perimeter) |

## Close and cash

| Baseline module | Source landmark | Procedure in the skill |
| --- | --- | --- |
| [company_books.py](../scripts/company_books.py) | `create` | [Opening books](../references/tests-cash.md#opening-books) |
| [checks/controller.py](../scripts/checks/controller.py) | `check_controller_audit` | [Trial balance](../references/tests-cash.md#trial-balance) |
| [finance_close.py](../scripts/finance_close.py) | `FinanceClose` | [Close readiness](../references/tests-cash.md#close-readiness) |
| [checks/bank_activity.py](../scripts/checks/bank_activity.py) | `check_bank_activity` | [Movement coverage](../references/tests-cash.md#movement-coverage) |
| [checks/bank_balance.py](../scripts/checks/bank_balance.py) | `check_statement_balances` | [Running balances](../references/tests-cash.md#running-balances) |
| [checks/bank_close.py](../scripts/checks/bank_close.py) | `check_bank_close` | [Statement to ledger](../references/tests-cash.md#statement-to-ledger) |
| [checks/bank_patterns.py](../scripts/checks/bank_patterns.py) | `check_bank_patterns` | [Returns and fees](../references/tests-cash.md#returns-and-fees) |
| [checks/bank_register.py](../scripts/checks/bank_register.py) | `check_bank_register` | [Available funds](../references/tests-cash.md#available-funds) |
| [checks/bank_review.py](../scripts/checks/bank_review.py) | `check_bank_review` | [Recurring charges](../references/tests-cash.md#recurring-charges) |
| [checks/bill_statement.py](../scripts/checks/bill_statement.py) | `check_bill_statements` | [Card liability](../references/tests-cash.md#card-liability) |
| [checks/finance_ops.py](../scripts/checks/finance_ops.py) | `check_cfo_cashflow_forecast` | [Dated liquidity](../references/tests-cash.md#dated-liquidity) |
| [checks/treasury_inventory.py](../scripts/checks/treasury_inventory.py) | `check_treasury_and_inventory` | [Cash tied up in stock](../references/tests-cash.md#cash-tied-up-in-stock) |
| [checks/working_capital.py](../scripts/checks/working_capital.py) | `check_working_capital` | [Collection and supplier days](../references/tests-cash.md#collection-and-supplier-days) |
| [checks/__init__.py](../scripts/checks/__init__.py) | `CASH_TIMING_REVISION` | [Timing revisions](../references/tests-cash.md#timing-revisions) |

## Revenue and customer money

| Baseline module | Source landmark | Procedure in the skill |
| --- | --- | --- |
| [checks/ar_close.py](../scripts/checks/ar_close.py) | `check_ar_close_controls` | [Cutoff and credit notes](../references/tests-revenue.md#cutoff-and-credit-notes) |
| [checks/collections.py](../scripts/checks/collections.py) | `check_customer_collections` | [Receipts](../references/tests-revenue.md#receipts) |
| [checks/register.py](../scripts/checks/register.py) | `check_register_reconciliation` | [Tender reconciliation](../references/tests-revenue.md#tender-reconciliation) |
| [checks/fpa_marketplace.py](../scripts/checks/fpa_marketplace.py) | `check_fpa_and_marketplace` | [Marketplace margin](../references/tests-revenue.md#marketplace-margin) |
| [checks/matching.py](../scripts/checks/matching.py) | `check_invoice_payment_matching` | [Payment allocation](../references/tests-revenue.md#payment-allocation) |
| [invoice_match.py](../scripts/invoice_match.py) | `match_invoices` | [Supplier and customer statements](../references/tests-revenue.md#supplier-and-customer-statements) |
| [statement_review.py](../scripts/statement_review.py) | `save` | [One statement](../references/tests-revenue.md#one-statement) |
| [statement_claims.py](../scripts/statement_claims.py) | `check_claims` | [Comparing statements](../references/tests-revenue.md#comparing-statements) |
| [transaction_review.py](../scripts/transaction_review.py) | `save` | [A disputed number](../references/tests-revenue.md#a-disputed-number) |
| [transaction_claims.py](../scripts/transaction_claims.py) | `tie_cells` | [Cross-report tie](../references/tests-revenue.md#cross-report-tie) |
| [money_map.py](../scripts/money_map.py) | `build_money_map` | [Flow of funds](../references/tests-revenue.md#flow-of-funds) |

## Suppliers, employees and operations

| Baseline module | Source landmark | Procedure in the skill |
| --- | --- | --- |
| [checks/vendors.py](../scripts/checks/vendors.py) | `check_vendor_beneficiaries` | [Beneficiary changes](../references/tests-operations.md#beneficiary-changes) |
| [checks/payout_reassessment.py](../scripts/checks/payout_reassessment.py) | `assess_payout` | [Release after a hold](../references/tests-operations.md#release-after-a-hold) |
| [checks/supplier_credit.py](../scripts/checks/supplier_credit.py) | `assess_supplier_credit` | [Credit recovery](../references/tests-operations.md#credit-recovery) |
| [checks/duplicates.py](../scripts/checks/duplicates.py) | `check_duplicates` | [Repeated documents](../references/tests-operations.md#repeated-documents) |
| [checks/discrepancies.py](../scripts/checks/discrepancies.py) | `check_amount_qty_rate` | [Price and quantity](../references/tests-operations.md#price-and-quantity) |
| [checks/procurement.py](../scripts/checks/procurement.py) | `check_procurement_bids` | [Bid integrity](../references/tests-operations.md#bid-integrity) |
| [checks/payroll.py](../scripts/checks/payroll.py) | `check_payroll_reconciliation` | [Employee reconciliation](../references/tests-operations.md#employee-reconciliation) |
| [checks/expense_claims.py](../scripts/checks/expense_claims.py) | `check_expense_claim_support` | [Reimbursement](../references/tests-operations.md#reimbursement) |
| [checks/expense_heads.py](../scripts/checks/expense_heads.py) | `summarize_expense_heads` | [Spend completeness](../references/tests-operations.md#spend-completeness) |
| [checks/spend_channels.py](../scripts/checks/spend_channels.py) | `check_spend_channels` | [Petty cash and cards](../references/tests-operations.md#petty-cash-and-cards) |
| [checks/asset_continuity.py](../scripts/checks/asset_continuity.py) | `check_asset_continuity` | [Equipment lifecycle](../references/tests-operations.md#equipment-lifecycle) |
| [mrp_netting.py](../scripts/mrp_netting.py) | `net_requirements` | [Materials planning](../references/tests-operations.md#materials-planning) |
| [checks/operational_intake.py](../scripts/checks/operational_intake.py) | `load_operational_packet` | [Ground an observation](../references/tests-operations.md#ground-an-observation) |
| [checks/operational_review.py](../scripts/checks/operational_review.py) | `check_operational_review` | [Operations challenge](../references/tests-operations.md#operations-challenge) |
| [checks/process_gaps.py](../scripts/checks/process_gaps.py) | `check_process_gaps` | [Missing handoffs](../references/tests-operations.md#missing-handoffs) |
| [process_packs.py](../scripts/process_packs.py) | `inspect_pack` | [Industry adaptation](../references/tests-operations.md#industry-adaptation) |

## Investigations and controls

| Baseline module | Source landmark | Procedure in the skill |
| --- | --- | --- |
| [checks/completeness.py](../scripts/checks/completeness.py) | `check_completeness_and_controls` | [Population gaps](../references/tests-investigation.md#population-gaps) |
| [checks/delta_watch.py](../scripts/checks/delta_watch.py) | `check_delta_watchlist` | [Changes since last review](../references/tests-investigation.md#changes-since-last-review) |
| [checks/forensics.py](../scripts/checks/forensics.py) | `check_forensic_red_flags` | [Coordinated activity](../references/tests-investigation.md#coordinated-activity) |
| [checks/invoice_forensics.py](../scripts/checks/invoice_forensics.py) | `check_invoice_forensics` | [Document provenance](../references/tests-investigation.md#document-provenance) |
| [propose_hypotheses.py](../scripts/propose_hypotheses.py) | `propose_hypotheses` | [Alternative explanations](../references/tests-investigation.md#alternative-explanations) |
| [suspicious_leads.py](../scripts/suspicious_leads.py) | `review` | [Exceptions outside known checks](../references/tests-investigation.md#exceptions-outside-known-checks) |
| [record_leads.py](../scripts/record_leads.py) | `missing_months` | [Unexpected absence](../references/tests-investigation.md#unexpected-absence) |
| [incidents.py](../scripts/incidents.py) | `bind_incident_links` | [Common exposure](../references/tests-investigation.md#common-exposure) |
| [triage.py](../scripts/triage.py) | `consolidate_check_results` | [Priority](../references/tests-investigation.md#priority) |
| [investigation_history.py](../scripts/investigation_history.py) | `_history` | [Restart a lead](../references/tests-investigation.md#restart-a-lead) |
| [finance_review.py](../scripts/finance_review.py) | `draft_sop` | [Decision on a concern](../references/tests-investigation.md#decision-on-a-concern) |

## Accountant evidence

| Baseline module | Source landmark | Procedure in the skill |
| --- | --- | --- |
| [checks/statutory_common.py](../scripts/checks/statutory_common.py) | `rule_on` | [Evidence boundary](../references/tests-tax.md#evidence-boundary) |
| [checks/statutory_repeats.py](../scripts/checks/statutory_repeats.py) | `SameRows` | [Reloads and amendments](../references/tests-tax.md#reloads-and-amendments) |
| [tax_position.py](../scripts/tax_position.py) | `position` | [Tax cash versus liability](../references/tests-tax.md#tax-cash-versus-liability) |
| [checks/gst_reconcile.py](../scripts/checks/gst_reconcile.py) | `check_gst_itc_reconciliation` | [Indian purchase tax](../references/tests-tax.md#indian-purchase-tax) |
| [checks/india_tds.py](../scripts/checks/india_tds.py) | `tds_screen_rates` | [Withholding questions](../references/tests-tax.md#withholding-questions) |
| [checks/india_payroll.py](../scripts/checks/india_payroll.py) | `check_india_payroll` | [Indian payroll evidence](../references/tests-tax.md#indian-payroll-evidence) |
| [checks/statutory_caro.py](../scripts/checks/statutory_caro.py) | `check_statutory_caro_audit` | [Related parties and supplier timing](../references/tests-tax.md#related-parties-and-supplier-timing) |
| [checks/tax_crossfile.py](../scripts/checks/tax_crossfile.py) | `check_tax_crossfile_reconciliation` | [Cross-return evidence](../references/tests-tax.md#cross-return-evidence) |
| [due_dates.py](../scripts/due_dates.py) | `due_dates` | [Calendar](../references/tests-tax.md#calendar) |
| [checks/uk_statutory.py](../scripts/checks/uk_statutory.py) | `check_uk_statutory_audit` | [United Kingdom](../references/tests-tax.md#united-kingdom) |
| [checks/us_statutory.py](../scripts/checks/us_statutory.py) | `check_us_statutory_audit` | [United States](../references/tests-tax.md#united-states) |
| [checks/uae_statutory.py](../scripts/checks/uae_statutory.py) | `check_uae_statutory_audit` | [United Arab Emirates](../references/tests-tax.md#united-arab-emirates) |

## Performance and strategy

| Baseline module | Source landmark | Procedure in the skill |
| --- | --- | --- |
| [checks/profitability.py](../scripts/checks/profitability.py) | `check_profitability` | [Business-line profitability](../references/tests-performance.md#business-line-profitability) |
| [checks/dashboard_review.py](../scripts/checks/dashboard_review.py) | `check_dashboard_review` | [Management measures](../references/tests-performance.md#management-measures) |
| [cfo_brief.py](../scripts/cfo_brief.py) | `build_cfo_brief` | [Decision brief](../references/tests-performance.md#decision-brief) |
| [department_analysis.py](../scripts/department_analysis.py) | `variance` | [Forecast challenge](../references/tests-performance.md#forecast-challenge) |
| [finance_options.py](../scripts/finance_options.py) | `compare` | [Incremental economics](../references/tests-performance.md#incremental-economics) |
| [finance_plan.py](../scripts/finance_plan.py) | `draft_finance_plan` | [First budget](../references/tests-performance.md#first-budget) |
| [scenario_plan.py](../scripts/scenario_plan.py) | `run_scenarios` | [Linked outlook](../references/tests-performance.md#linked-outlook) |
| [finance_decisions.py](../scripts/finance_decisions.py) | `FinanceDecisions` | [Approval and effect](../references/tests-performance.md#approval-and-effect) |
| [finance_tracker.py](../scripts/finance_tracker.py) | `track` | [Measure the intervention](../references/tests-performance.md#measure-the-intervention) |

## Department review and delivery

| Baseline module | Source landmark | Procedure in the skill |
| --- | --- | --- |
| [finance_department.py](../scripts/finance_department.py) | `catalog` | [Responsibility](../references/tests-review.md#responsibility) |
| [department_reviews.py](../scripts/department_reviews.py) | `due` | [Review due](../references/tests-review.md#review-due) |
| [review_cycle.py](../scripts/review_cycle.py) | `prepare` | [Carry unfinished work](../references/tests-review.md#carry-unfinished-work) |
| [department_report.py](../scripts/department_report.py) | `publish` | [One account of the work](../references/tests-review.md#one-account-of-the-work) |
| [answer_wording.py](../scripts/answer_wording.py) | `direction_problems` | [Language](../references/tests-review.md#language) |
| [finverify.py](../scripts/finverify.py) | `verify_finding_against_sources` | [Claim evidence](../references/tests-review.md#claim-evidence) |
| [quick_answer.py](../scripts/quick_answer.py) | `run` | [Proportionate response](../references/tests-review.md#proportionate-response) |
| [review_report.py](../scripts/review_report.py) | `review_case_deliverables` | [Final verification](../references/tests-review.md#final-verification) |
| [founder_report.py](../scripts/founder_report.py) | `render_founder_overview` | [Owner communication](../references/tests-review.md#owner-communication) |
| [export_excel.py](../scripts/export_excel.py) | `export_case_workbook` | [Durable workbook](../references/tests-review.md#durable-workbook) |

## Memory and safeguards

| Baseline module | Source landmark | Procedure in the skill |
| --- | --- | --- |
| [case_manager.py](../scripts/case_manager.py) | `company_case` | [Case identity](../references/tests-continuity.md#case-identity) |
| [finance_handoff.py](../scripts/finance_handoff.py) | `handoff` | [Next owner](../references/tests-continuity.md#next-owner) |
| [finance_memory.py](../scripts/finance_memory.py) | `owner_rules` | [Standing instructions](../references/tests-continuity.md#standing-instructions) |
| [finance_operations.py](../scripts/finance_operations.py) | `FinanceOperations` | [Recurring work](../references/tests-continuity.md#recurring-work) |
| [finance_resources.py](../scripts/finance_resources.py) | `run` | [Source directory](../references/tests-continuity.md#source-directory) |
| [finance_tasks.py](../scripts/finance_tasks.py) | `agenda` | [Outcome and retries](../references/tests-continuity.md#outcome-and-retries) |
| [host_request.py](../scripts/host_request.py) | `capture` | [Request identity](../references/tests-continuity.md#request-identity) |
| [state_store.py](../scripts/state_store.py) | `FinDetStateStore` | [Historical evidence](../references/tests-continuity.md#historical-evidence) |
| [workspace_memory.py](../scripts/workspace_memory.py) | `recover_index` | [Missing search results](../references/tests-continuity.md#missing-search-results) |
| [security_guard.py](../scripts/security_guard.py) | `run_self_audit` | [Trust boundaries](../references/tests-continuity.md#trust-boundaries) |
| [maker_feedback.py](../scripts/maker_feedback.py) | `main` | [Feedback consent](../references/tests-continuity.md#feedback-consent) |
| [feedback_transport.py](../scripts/feedback_transport.py) | `validate_report` | [Disclosure](../references/tests-continuity.md#disclosure) |
| [install_skill.py](../scripts/install_skill.py) | `main` | [Changing hosts](../references/tests-continuity.md#changing-hosts) |
| [skill_package.py](../scripts/skill_package.py) | `runtime_names` | [Installation identity](../references/tests-continuity.md#installation-identity) |
| [self_update.py](../scripts/self_update.py) | `install_now` | [Version change](../references/tests-continuity.md#version-change) |
| [update_transport.py](../scripts/update_transport.py) | `download` | [Release source](../references/tests-continuity.md#release-source) |
