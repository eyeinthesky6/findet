# Upgrade impact: re-verify past work after a FinDet upgrade

When the installed skill changes (bug fixes, new tools, new instructions), saved
case work produced by older logic may need re-verification. This file is the
agent-readable changelog for that: which past work is affected, what to do
about it, and in what order.

## How to detect affected work

1. Every case journal entry now carries `engine` (e.g. `findet-v1.6.0+r1`).
   Entries without it predate journal stamping — treat them as older.
   An entry whose `engine` field is present but has no `+rN` suffix was stamped
   before engine revisions were introduced — treat it as revision 0 (older than
   any entry with `engine_revision >= 1`).
   **Note on findet-v1.5.0 stamps:** a journal entry stamped `findet-v1.5.0`
   could have been written either before or after the 21–22 Dec 2026 changes
   (rc.6). Those stamps carry no revision number, so they cannot be reliably
   placed on either side of that boundary — treat all `findet-v1.5.0` entries
   as predating the current engine revision.
2. On the first run after an upgrade (install record version/source-revision
   changed, or journal engines differ from the current `ENGINE_TAG`), scan
   each open case's `investigation-log.jsonl` for the actions named below.
   An entry is **affected** by a changelog row when any of these is true:
   - The journal entry has no `engine` field (predates stamping).
   - The journal entry's `engine` has no `+rN` suffix (predates revisions).
   - The `N` from `+rN` is lower than the row's `engine_revision`.
3. Work through the entries in **order**: correctness first (injection
   re-checks, matching diffs, MRP redo), then finish-gate retries, then
   efficiency-only items. Log each re-verification with `case_manager.py log`
   so the next upgrade starts from a clean boundary.

## Machine-readable entries

```json
[
  {
    "date": "2026-12-21",
    "change": "OCR/digital-PDF extraction now emits [UNTRUSTED_INSTRUCTION_TEXT] warnings for instruction-like payloads (SYSTEM:, ignore-the-above, note-to-AI, needs_review:false patterns).",
    "affects": "Any case whose evidence was OCR'd or extracted before this date and whose conclusions relied on passages containing instruction-like text.",
    "action": "redo",
    "release": "1.6.0-rc.6",
    "order": 1,
    "engine_revision": 1,
    "detect": "Journal actions ocr_pdf_trial / extract_pdf_batch / extract_pdf before 2026-12-21, or working OCR outputs with no security_warnings field. Re-extract those sources; if warnings appear, re-check every conclusion drawn from the flagged passages."
  },
  {
    "date": "2026-12-22",
    "change": "Native invoice normalization (pdf-batch --mode invoices) and deterministic three-way matching (invoice_match.py) added.",
    "affects": "AP analyses performed with ad-hoc per-run parsers or manual matching.",
    "action": "verify",
    "release": "1.6.0-rc.6",
    "order": 2,
    "engine_revision": 1,
    "detect": "Working folders with hand-written parse/match scripts, or dispositions with no invoice_match journal entry. Re-run pdf-batch --mode invoices + invoice_match on the same PDFs/registers and diff the dispositions; redo any invoice whose status changes."
  },
  {
    "date": "2026-12-22",
    "change": "mrp_netting.py added: deterministic per-need-date-bucket MRP netting.",
    "affects": "MRP/planning runs that consolidated quantities across need dates or netted forecast-vs-firm demand implicitly.",
    "action": "redo",
    "release": "1.6.0-rc.6",
    "order": 3,
    "engine_revision": 1,
    "detect": "Planning analyses with no mrp_netting journal entry. Rebuild the demand file stating the additive-vs-max rule explicitly, rerun netting, and re-issue affected release/expedite decisions."
  },
  {
    "date": "2026-12-21",
    "change": "Review grounding collector recognizes ebitda/income/expense/returns/sales/payroll fields, percentages collect from all working JSONs, and sign-convention magnitudes ground.",
    "affects": "Cases whose --finish failed only on ungrounded_summary_amount for those field families, or unsupported_quantity for percentages already present in a working JSON.",
    "action": "verify",
    "release": "1.6.0-rc.6",
    "order": 4,
    "engine_revision": 1,
    "detect": "Journal review_report failures before 2026-12-21 with error_kinds containing ungrounded_summary_amount/unsupported_quantity. Rerun --finish; amounts still ungrounded must be written into a working JSON money field and journaled (see the hint text), not cited from memory."
  },
  {
    "date": "2026-12-20",
    "change": "pdf-batch defaults batches of 25+ PDFs to --index-only (explicit --full-text required for full payloads).",
    "affects": "No correctness impact where conclusions were verified against originals; efficiency/context only.",
    "action": "verify",
    "release": "1.6.0-rc.6",
    "order": 5,
    "engine_revision": 1,
    "detect": "Journal extract_pdf_batch entries before 2026-12-20 with index_only=false and files_total>=25. No redo required unless the old conclusions relied on dumped text without targeted per-file checks."
  },
  {
    "date": "2026-12-21",
    "change": "pdf-batch checkpoints each finished file (<out>.checkpoint.jsonl) and resumes after interruption.",
    "affects": "Batches interrupted before this date left no partial output and may have been restarted or abandoned.",
    "action": "redo",
    "release": "1.6.0-rc.6",
    "order": 6,
    "engine_revision": 1,
    "detect": "extract_pdf_batch journal entries with no completion, or cases noting an abandoned batch. Rerun the same command; it now resumes instead of repeating."
  },
  {
    "date": "2026-12-22",
    "change": "Checkpoint entries are versioned (checkpoint_version); stale entries are ignored and reprocessed.",
    "affects": "Batches checkpointed before this date with the pre-version format.",
    "action": "verify",
    "release": "1.6.0-rc.6",
    "order": 7,
    "engine_revision": 1,
    "detect": "Existing <out>.checkpoint.jsonl whose entries lack checkpoint_version. Automatic on rerun (stale entries ignored); no manual cleanup needed."
  },
  {
    "date": "2026-12-22",
    "change": "Open control gaps from prior periods now carry forward into the CFO context (load_cfo_context query changed from = to <= on period). Previously, a gap recorded for January would not appear in a February CFO brief.",
    "affects": "CFO briefs and control-context summaries where open control gaps from earlier periods were silently absent. Any cfo_brief.py run or case_manager.py control-context call that reported zero open gaps while prior-period gaps existed.",
    "action": "verify",
    "release": "1.6.0-rc.7",
    "order": 8,
    "engine_revision": 1,
    "detect": "Journal cfo_brief or control_context entries before 2026-12-22 that show open_control_gaps=[] for a period that had open gaps in a prior period. Re-run cfo_brief.py for the affected period and check whether open_control_gaps is now non-empty; if so, revise any recommendation that treated the gaps as resolved."
  },
  {
    "date": "2026-12-22",
    "change": "First-look repeat-amount detection now correctly flags a column where a single amount appears on two or more rows (the outer guard previously required two distinct values). Indian lakh-notation amounts (1,20,000) and day-first dates (DD-MM-YYYY) are now detected. Cases that ran inspect --brief and reported no repeat leads may have missed classic duplicate-payment patterns.",
    "affects": "discover.py inspect --brief runs whose repeat_leads was empty despite repeated equal amounts, lakh-formatted amounts, or DD-MM-YYYY date columns in the input.",
    "action": "verify",
    "release": "1.6.0-rc.7",
    "order": 9,
    "engine_revision": 1,
    "detect": "Journal discover_inspect_brief entries before 2026-12-22 that show repeat_leads=[] or no observed_months. Re-run discover.py inspect --brief on the same folder. If repeat_leads is now non-empty or observed_months appears for a DD-MM-YYYY date column, treat the new leads as open and investigate before closing the case."
  },
  {
    "date": "2026-12-23",
    "change": "The UK, UAE and US statutory checks were rewritten around dated rules with official sources, new inputs, and shared handling of credit notes, registration numbers, repeated rows, provision signs and very large numbers.",
    "affects": "Earlier uk-audit, uae-audit and us-audit results. Some false alarms go away: positive credit notes, correctly excluded VAT, files loaded twice (also in another format or with a few changed rows), a VAT registration that only the return or books show, tax numbers that a spreadsheet ends with .0 or shortens to scientific notation, provisions stored as negatives, IDs that lost leading zeros, and payroll that starts late in the year. Some real gaps now appear: small VAT rate errors, and returns whose registration number was written differently from the books. US contractor findings now show possible withholding instead of the whole payment, so totals are lower. US due dates move past federal holidays, and June year ends begun before 2026 have an earlier return date. New inputs: VAT registration (UK, UAE), Corporation Tax (UK), and Form 941 returns, federal income tax and mileage (US).",
    "action": "redo",
    "release": "1.6.0-rc.7",
    "order": 10,
    "detect": "Journal or case entries for uk-audit, uae-audit or us-audit before 2026-12-23. Rerun with the same files and compare findings, amounts and due dates. Read coverage_limitations for new questions, and correct any total or date already given to someone. Results still need review by a local practitioner.",
    "engine_revision": 2
  },
  {
    "date": "2026-12-23",
    "change": "The final review compares a stated rule day, such as the 7th of the following month, with the calendar date beside it and refuses a contradiction.",
    "affects": "Owner answers that passed review_report.py --finish and state a due date by rule and by calendar date.",
    "action": "verify",
    "release": "1.6.0-rc.7",
    "order": 11,
    "engine_revision": 3,
    "detect": "Saved owner answers in case reports folders that contain 'following month' or 'next month' next to a calendar date. Re-run review_report.py --finish --summary-file on the draft. If it reports due_date_conflict, tell the owner the corrected date before the payment falls due."
  },
  {
    "date": "2026-12-23",
    "change": "The final review refuses more wording that accuses someone, such as siphoning, fake invoice or shell company, and refuses amounts written in words, such as twenty five lakh rupees. Ordinary uses, such as a supplier called Shell or a warning to watch for fake invoices, are accepted.",
    "affects": "Owner answers that passed review_report.py with such wording. Amounts in words were not compared with any figure.",
    "action": "verify",
    "release": "1.6.0-rc.7",
    "order": 12,
    "engine_revision": 3,
    "detect": "Re-run review_report.py --finish --summary-file on saved owner drafts. If it reports accusatory_language or amount_in_words, check the amount against the records and correct the answer the owner received."
  },
  {
    "date": "2026-12-23",
    "change": "FinDet no longer assumes Indian rupees, an Indian due date or a fixed rupee size limit. Currency comes from the records or the company settings. Due-date rules need the country. Budget differences are marked by the owner's own limit, or by 1% of the largest line.",
    "affects": "Companies saved without a stated currency were recorded as INR. Due dates taken from the TDS rule for a business outside India. Budget comparisons run without a stated limit: small businesses now see differences that were hidden, and large ones see fewer small ones.",
    "action": "verify",
    "release": "1.6.0-rc.7",
    "order": 13,
    "engine_revision": 4,
    "detect": "Look for companies whose saved currency is INR but whose records use another currency, and correct it with an explicit --currency. For companies outside India, recheck any answer that used \"rule\": \"tds_deposit\". Rerun fpa-audit and cfo_brief budget comparisons that did not state min_variance_amount."
  },
  {
    "date": "2026-12-23",
    "change": "When a file disagrees with the ledger account named after it, FinDet looks for the postings that explain the gap, and an answer that uses either side must tell the owner. If the postings change the profit, the answer must also give the profit after correcting them. Ratios and assumed numbers are no longer shown as money.",
    "affects": "Quick answers that used a file or account listed in to_check without mentioning the gap, and answers where a count, ratio or factor was shown with a currency.",
    "action": "verify",
    "release": "1.6.0-rc.7",
    "order": 14,
    "engine_revision": 4,
    "detect": "Rerun discover.py profile on the same folder. If to_check now names the postings behind a gap, compare it with the answer the owner received and send a correction if a total or profit changes."
  },
  {
    "date": "2026-12-23",
    "change": "A question about GST, VAT or sales tax now gets the tax worked out from the company's tax register and compared with the ledger, bank, invoices, supplier tax statement and filing calendar, in any country. An answer about the amount or the date must give the net tax, the date, a quarterly period and any tax from an earlier period. The UAE and UK rate checks no longer question VAT that is off only because the books are kept in whole units.",
    "affects": "Quick answers about GST, VAT or sales tax, and uae_vat_rate_anomaly and uk_vat_rate_anomaly findings on books without decimals.",
    "action": "verify",
    "release": "1.6.0-rc.7",
    "order": 15,
    "engine_revision": 5,
    "detect": "Find saved owner answers about GST, VAT or sales tax and run the same question again. Compare the net tax, the date and any earlier unpaid tax with what the owner was told. Drop rate findings on whole-unit books that no longer appear."
  },
  {
    "date": "2026-12-24",
    "change": "Folder summaries and quick answers find the heading below title lines, show Excel dates as dates, cover every sheet and every inner folder, and use a unit such as 'Rs in lakhs' given in a title. A figure can name its sheet. Opened without a question, FinDet reviews the records and reports findings before asking anything.",
    "affects": "Quick answers and folder summaries for workbooks with several sheets, for files with a company name or period above the headings, and for records kept in folders inside folders. Earlier work read only the first sheet and may have missed those records.",
    "action": "verify",
    "release": "1.6.0-rc.7",
    "order": 16,
    "engine_revision": 6,
    "detect": "Run discover.py profile on the same folder. If it now lists sheets or files that the earlier answer did not use, ask the same question again and compare the figures."
  },
  {
    "date": "2026-12-24",
    "change": "FinDet can install its own new versions. You choose once: install them by itself, only tell you, or stay on this version. The earlier version is kept, so you can go back. FinDet is also packaged as a Claude plugin, which Claude updates. If you agree, FinDet can tell its maker whether a session worked and where in its own code something failed. It asks again even if you agreed to an earlier version.",
    "affects": "No earlier figures change because of this entry. Release 1.6.1 also contains every change listed above for 1.6.0-rc.6 and 1.6.0-rc.7. Saved check results from version 1.6.0 are worked out again when they are next needed.",
    "action": "verify",
    "release": "1.6.1",
    "order": 17,
    "engine_revision": 6,
    "detect": "Run self_update.py status to see the installed version and the update choice. A plugin does not have that command, so look in Claude's plugin list. Run maker_feedback.py status to see the sharing choice. Then work through the entries above for any case with an older engine revision."
  },
  {
    "date": "2026-12-25",
    "change": "FinDet reads raw accounting and bank files better: group lines in a trial balance, day books that write the date once for each voucher, statement footers, amounts with a comma for decimals, short and month-first dates, credit notes in a tax register, and tax calendars with one row for each month. Cash forecasts, invoice matching, material planning, payroll, planning, controller and CFO checks also handle more record layouts: negative costs, stock in several warehouses, one delivery billed twice, an employee listed twice, open credit notes and bank direction labels. A corrected file can now replace an earlier version without losing its history.",
    "affects": "Totals taken from a trial balance with group lines or a day book, tax worked out from a register that holds credit notes, working copies made by discover.py normalize, and earlier results of the checks named above.",
    "action": "verify",
    "release": "1.6.1",
    "order": 18,
    "engine_revision": 7,
    "detect": "Run discover.py profile on the same folder and compare its totals and to_check list with the earlier answer. Repeat a saved check when its journal entry has a lower engine revision, and tell the owner if a figure changes."
  },
  {
    "date": "2026-12-25",
    "change": "Budget comparisons now distinguish product mix from price changes when quantities and products match. Inconsistent units and incomplete product mappings leave the cause open.",
    "affects": "Budget and CFO explanations involving quantities, especially accounts containing multiple products.",
    "action": "verify",
    "release": "1.6.1",
    "order": 19,
    "engine_revision": 8,
    "detect": "Recheck earlier price and volume explanations with the original budget, actuals, product identifiers and units. Keep the total variance separate from its possible causes."
  },
  {
    "date": "2026-12-25",
    "change": "Folder reviews now track department evidence and flag suspicious payments. Monthly checks can use earlier supporting records. Payment matching, payroll and tax screens, and source checks for owner answers have changed. Cash forecasts can compare due dates with actual customer payment timing.",
    "affects": "Saved payment exceptions, payroll and tax estimates, cash forecasts and reviews based on earlier checks.",
    "action": "verify",
    "release": "1.6.1",
    "order": 20,
    "engine_revision": 9,
    "detect": "Repeat affected checks against the original records and dates. Compare matched parties, amounts, rule dates and cash timing with the prior handoff. Tell the owner which findings appeared or disappeared. A finding that disappears from the latest run stays open until evidence resolves it."
  },
  {
    "date": "2026-12-25",
    "change": "Reviews distinguish a single selected document from a period total, verify dates quoted from letters and flag totals that appear to omit the same costs across several columns.",
    "affects": "Earlier folder reviews, budget comparisons and answers covering several months.",
    "action": "verify",
    "release": "1.6.1",
    "order": 21,
    "engine_revision": 10,
    "detect": "Repeat the folder review. Check the rows behind a suspected omission before changing a budget. Check the period behind each total and confirm ambiguous dates against their source."
  },
  {
    "date": "2026-12-27",
    "change": "The supervised trial distinguishes disputed commitments, missing settlement evidence and incomplete profit measures in founder recommendations.",
    "affects": "Open decisions, payment follow-ups and routine review notes. No calculation engine change.",
    "action": "verify",
    "release": "1.6.2-rc.1",
    "order": 22,
    "engine_revision": 10,
    "detect": "Before acting on older advice, check acceptance and cancellation terms, reconcile the specific balance with bank evidence and verify the costs included. Keep the prior answer and record any changed decision separately."
  },
  {
    "date": "2026-12-27",
    "change": "Keep disputed acceptance open and return a copyable continuation if a requested save fails.",
    "affects": "Founder recommendations on disputed work and recovery after interrupted note saves.",
    "action": "verify",
    "release": "1.6.2-rc.2",
    "order": 23,
    "engine_revision": 10,
    "detect": "Verify the last saved revision before assuming continuity. Confirm the executed agreement and exit rights before relying on older cancellation advice."
  },
  {
    "date": "2026-12-27",
    "change": "Show unfinished tasks first and flag omissions in the five-item handoff. Preserve disputes and changed balances in short replies.",
    "affects": "Returning reviews, particularly older work histories and interrupted saves. Existing notes and calculations remain intact.",
    "action": "verify",
    "release": "1.6.2-rc.3",
    "order": 24,
    "engine_revision": 10,
    "detect": "Reopen the existing history. Check for previously overlooked unfinished work and reconcile affected balances against original records before acting."
  },
  {
    "date": "2026-12-27",
    "change": "Skip save attempts on explicitly read-only hosts. Distinguish dispute evidence from settlement.",
    "affects": "Read-only reviews and contested collections. No changes to stored notes or calculations.",
    "action": "verify",
    "release": "1.6.2-rc.4",
    "order": 25,
    "engine_revision": 10,
    "detect": "Check that a claimed save exists and reopen any amount closed on the strength of a dispute alone."
  },
  {
    "date": "2026-12-27",
    "change": "Bind PDF batch checkpoints to the original location, file digest and extraction options. Expose missing pages on resume and retry prior failures.",
    "affects": "Earlier PDF batches, especially switches from an index to full text, moved duplicates, table-only reads and unread documents.",
    "action": "verify",
    "release": "1.6.2-rc.5",
    "order": 26,
    "engine_revision": 11,
    "detect": "Compare prior extracts with their original files and pages. Re-extract affected inputs into a fresh output without changed-since, verify omitted evidence and revisit dependent decisions. Keep the old report."
  },
  {
    "date": "2026-12-27",
    "change": "Require page-aware PDF evidence when a preferred reader is unavailable.",
    "affects": "Reviews that relied on raw PDF streams or metadata after a reader failed.",
    "action": "verify",
    "release": "1.6.2-rc.6",
    "order": 27,
    "engine_revision": 11,
    "detect": "Recheck the affected pages with a page-aware reader or original view. Flag unsupported amounts until confirmed."
  },
  {
    "date": "2026-12-27",
    "change": "Hold any apparent remaining payment until the full payment history and supplier balance are reconciled.",
    "affects": "Repeat payment decisions on partial bank records.",
    "action": "verify",
    "release": "1.6.2-rc.7",
    "order": 28,
    "engine_revision": 11,
    "detect": "Reopen proposed residual payments based on a single debit. Check all payment routes, pending instructions, reversals, credits, payee and authority before acting."
  },
  {
    "date": "2026-12-28",
    "change": "Retain conditions on return and retrieve open actions from numbered review checklists.",
    "affects": "Private reviews with earlier recommendations, name variations or actions in prose.",
    "action": "verify",
    "release": "1.6.2-rc.8",
    "order": 29,
    "engine_revision": 11,
    "detect": "Match the original company ID and compare the last owner reply with its note. Preserve each prerequisite separately from calculated limits. Read older prose even with no tracked tasks. Keep the originals."
  },
  {
    "date": "2026-12-28",
    "change": "Recheck credit exposure and reversal status on return from a different folder.",
    "affects": "Advice relying on unverified customer identity or a provisional recovery.",
    "action": "verify",
    "release": "1.6.2-rc.9",
    "order": 30,
    "engine_revision": 11,
    "detect": "Resolve the approved workspace. Compare the last decision with payer identity, combined credit exposure and final settlement evidence. Explain new safeguards separately. Preserve earlier notes."
  },
  {
    "date": "2026-12-28",
    "change": "Require an explicit company location before attempting discovery outside a selected workspace.",
    "affects": "Handoffs where the agent inferred the company folder from a name.",
    "action": "verify",
    "release": "1.6.2-rc.10",
    "order": 31,
    "engine_revision": 11,
    "detect": "Confirm the approved root, identity, cutoff and latest review. Ask for a location when none was supplied or bound. Recheck any decision based on a different copy."
  },
  {
    "date": "2026-12-28",
    "change": "Surface the customer, residual credit and timing of holds in the short decision.",
    "affects": "Order recommendations that carried forward only the advance and cash test.",
    "action": "verify",
    "release": "1.6.2-rc.11",
    "order": 32,
    "engine_revision": 11,
    "detect": "Check the remaining exposure after an advance and the legal payer before acceptance. Distinguish when a stop applies from when follow-up evidence is due."
  },
  {
    "date": "2026-12-28",
    "change": "Use opt-in private company folder bookmarks and retain conditions in short replies.",
    "affects": "Named returns without a folder and holds summarized from older notes.",
    "action": "verify",
    "release": "1.6.2-rc.12",
    "order": 33,
    "engine_revision": 11,
    "detect": "Verify label, root identity and latest approved review. Check every release condition before recommending action. Never create bookmarks from historical notes without permission."
  },
  {
    "date": "2026-12-28",
    "change": "Keep pending work and full commitments visible in short owner replies.",
    "affects": "Billing decisions, recurring proposals and summaries of holds.",
    "action": "verify",
    "release": "1.6.2-rc.13",
    "order": 34,
    "engine_revision": 11,
    "detect": "Compare the reply with open approvals and the full-term calculation. Check assumptions, release conditions and timing against the evidence."
  },
  {
    "date": "2026-12-28",
    "change": "Compare action with waiting and revisit the original expectation on return.",
    "affects": "Routine owner decisions and dated handovers on file-only hosts.",
    "action": "verify",
    "release": "1.6.2-rc.14",
    "order": 35,
    "engine_revision": 11,
    "detect": "Check the original plan, dated evidence and unresolved terms before attributing an outcome. Include authorised loose notes in ordinary reviews."
  },
  {
    "date": "2026-12-28",
    "change": "Keep routine decisions in the entry skill and test recurring failures against actual follow-through.",
    "affects": "Owner answers, original decision rules, forecast revisions and repeat exceptions.",
    "action": "verify",
    "release": "1.6.2-rc.15",
    "order": 36,
    "engine_revision": 11,
    "detect": "Compare changed lines with the original decision and eligible events before claiming improvement. Preserve existing cases and dated notes."
  },
  {
    "date": "2026-12-28",
    "change": "Restore first-use and recurring review destinations in the shorter entry skill.",
    "affects": "First reviews, single questions and read-only status requests.",
    "action": "verify",
    "release": "1.6.2-rc.16",
    "order": 37,
    "engine_revision": 11,
    "detect": "Use the repaired entry links in place of the unshipped rc.15 draft. Verify scope before resuming work."
  },
  {
    "date": "2026-12-28",
    "change": "Locate current evidence from the selected project and distinguish the memory index from the working directory.",
    "affects": "Ordinary follow-ups with native project memory.",
    "action": "verify",
    "release": "1.6.2-rc.17",
    "order": 38,
    "engine_revision": 11,
    "detect": "If a prior review relied only on memory, verify the actual current records in the selected folder. Preserve the limitation in the earlier note."
  },
  {
    "date": "2026-12-28",
    "change": "Use a stable authorised project memory pointer and keep changing decisions in the private history.",
    "affects": "Ordinary file-only reviews with host memory.",
    "action": "verify",
    "release": "1.6.2-rc.18",
    "order": 39,
    "engine_revision": 11,
    "detect": "Read the latest verified dated note and changes. Check older open references before relying on a shorter continuation. Preserve prior work."
  },
  {
    "date": "2026-12-28",
    "change": "Separate owner rules from dated facts and unconfirmed interpretations.",
    "affects": "Returning decisions relying on earlier summaries.",
    "action": "verify",
    "release": "1.6.2-rc.19",
    "order": 40,
    "engine_revision": 11,
    "detect": "If an older summary treats past status as a permanent restriction, check the original wording and resolve ambiguity before applying it."
  },
  {
    "date": "2026-12-28",
    "change": "Retrieve decision evidence selectively and record completed supplier checks.",
    "affects": "Existing handovers missing open items, original references or check coverage.",
    "action": "verify",
    "release": "1.6.2-rc.20",
    "order": 41,
    "engine_revision": 11,
    "detect": "On return, recover unresolved items and verify original terms or payment coverage before relying on a summary."
  },
  {
    "date": "2026-12-28",
    "change": "Scope discovery to the supplied records and approved notes.",
    "affects": "Folder listings during a review.",
    "action": "verify",
    "release": "1.6.2-rc.21",
    "order": 42,
    "engine_revision": 11,
    "detect": "Where prior discovery mixed the installed skill with business records, check source scope before reusing coverage."
  },
  {
    "date": "2026-12-28",
    "change": "Reuse dated checks and distinguish estimated needs from the lowest cash actually reached.",
    "affects": "Repeated checks and return visits involving cash or a payment trace.",
    "action": "verify",
    "release": "1.6.2-rc.22",
    "order": 43,
    "engine_revision": 11,
    "detect": "Check coverage dates and versions, original cash timing and unresolved payment evidence when using old work."
  },
  {
    "date": "2026-12-28",
    "change": "Keep recovery separate from debt and check expired submission rights.",
    "affects": "Advice about misdirected payments and overdue submissions.",
    "action": "verify",
    "release": "1.6.2-rc.23",
    "order": 44,
    "engine_revision": 11,
    "detect": "Recheck both outstanding amounts, bank trace and required exceptions before repeating prior advice."
  },
  {
    "date": "2026-12-28",
    "change": "Prioritize full coverage, evidence and owner decisions on first business reviews.",
    "affects": "Broad business reviews and handovers with incomplete coverage.",
    "action": "verify",
    "release": "1.6.2-rc.24",
    "order": 45,
    "engine_revision": 11,
    "detect": "Check previous scope, open leads, actual methods, independent evidence and outstanding actions before carrying a recommendation forward."
  },
  {
    "date": "2026-12-28",
    "change": "Restore explicit original-reference checks and challenge alternative explanations in the installed guidance.",
    "affects": "Continuations and reviews relying on summaries or incomplete document extraction.",
    "action": "verify",
    "release": "1.6.2-rc.25",
    "order": 46,
    "engine_revision": 11,
    "detect": "Confirm each open item against its original reference and recheck omitted pages or rows and competing explanations."
  },
  {
    "date": "2026-12-28",
    "change": "Expose the existing beneficiary comparison in the installed payables catalogue.",
    "affects": "Supplier and payment reviews where a payee check may have been omitted.",
    "action": "verify",
    "release": "1.6.2-rc.26",
    "order": 47,
    "engine_revision": 11,
    "detect": "Check evidence of the supplier comparison for mapped debits and verify changed payment destinations independently."
  },
  {
    "date": "2026-12-28",
    "change": "Start a review from authorized records even when the owner supplies no question.",
    "affects": "First reviews that paused for a question despite having usable records.",
    "action": "verify",
    "release": "1.6.2-rc.27",
    "order": 48,
    "engine_revision": 11,
    "detect": "Check whether the review started from the available evidence and follow up on material gaps left unexamined."
  }
]
```

## Standing rules

- New entries are appended at release time with the same fields, including
  `"release": "<version>"` and `"engine_revision": <N>` for the archive being
  built. `tools/build_skill_release.py` refuses to build a release whose version
  has no entry here (emergency bypass: `FINDET_SKIP_CHANGELOG_GATE=1`, recorded
  afterwards). Never edit past entries; add corrections as new dated entries.
- When an entry changes algorithm behaviour that could alter a past conclusion,
  set `engine_revision` to the current `ENGINE_REVISION` from `scripts/finmath.py`.
  Bump `ENGINE_REVISION` in `scripts/finmath.py` when you add such an entry, so
  that `max(engine_revision) == ENGINE_REVISION` holds and the test enforces it.
- `action: redo` means the past conclusion is not trusted until re-derived.
  `action: verify` means compare and only redo where results differ.
- If in doubt, re-verify: a re-check that agrees is cheap; a stale wrong
  answer presented as current is the failure this file exists to prevent.
