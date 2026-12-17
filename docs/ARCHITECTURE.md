# Architecture

## Capability map

Start with the [owner decision guide](../playbooks/owner-decisions.md). [Department checks](../scripts/finance_department.py) accept an agent-defined question or [optional examples](../references/owner-questions.json). [Workspace memory](../scripts/workspace_memory.py) indexes the question from the journal and [the company handoff](../scripts/finance_handoff.py) brings it together with task state, evidence, drafts and decision outcomes. [Dated options](../scripts/finance_options.py) check incremental contribution and cash timing. A host can supply an authorized workspace and wake the approved [recurring operation](../scripts/finance_operations.py).

The owner sets the goal and grants access. Their agent uses [one FinDet skill](../SKILL.md) to choose the finance questions, run checks against authorized records and explain what to do next. FinDet keeps the evidence, decisions and follow-up in a private workspace. The active host supplies its own connections and scheduling where available.

For example, when an owner asks “Can we afford another hire?”, the agent can combine treasury and planning, check the payroll dates against available cash, and compare a late collection with the expected payment date. If one receipt changes the answer, prepare a follow-up for the person who can confirm it. Save the decision and revisit it when the bank record arrives. Sending the follow-up requires separate authority.

Use the [command guide](../references/cli-routing.md) for arguments and the [evidence map](EVIDENCE-AND-CAPABILITY-MAP.md) for what each source can establish. Script names below are relative to the installed skill's `scripts/` directory.

### Finance skills

Use `finance_department.py catalog --brief` to compare the goals of fourteen roles. Commercial finance traces agreed terms through performance, billing and settlement. Corporate strategy examines alternatives for growth and capital allocation. Analytics traces operating drivers. Planning tests the assumptions. Treasury checks funding dates and availability. CA/CS coordination prepares questions on accounting and corporate authority. The [specialist guide](../playbooks/finance-department.md#when-to-involve-a-specialist) explains evidence limits and follow-up. The [CFO office](../playbooks/financial-inquiry.md#resolve-competing-objectives) weighs conflicts against the owner's direction. These perspectives share the existing checks and one case. [Host helpers](../playbooks/financial-inquiry.md#keep-the-work-small) can examine independent questions with read-only access.

| User's question | Where to start | What the agent does |
| --- | --- | --- |
| How is the business doing? | [First use](../playbooks/first-use.md) and [owner review](../playbooks/finance-department.md#start-an-owner-review) | Use [finance_department.py](../scripts/finance_department.py) `catalog` to find relevant [role questions](../references/role-questions.json). Pick the decision with the largest consequence, test a competing explanation and identify the smallest missing fact. |
| Where could we be losing money? | [Financial inquiry](../playbooks/financial-inquiry.md), [money flows](../playbooks/money-map.md) and [investigations](../playbooks/hypothesis-driven-investigation.md) | Trace transactions with [money_map.py](../scripts/money_map.py). Test leads from [propose_hypotheses.py](../scripts/propose_hypotheses.py) against original records, including evidence that could clear the concern. |
| What should change in our process? | [Process discovery](../playbooks/process-discovery.md) and [control examples](../references/process-control-library.md) | Explain the financial effect, propose a control and agree how to check its effect. The operating team owns the process. Draft a full procedure or implement a change only within the user's delegation. |
| What should I do today? | [From finding to action](../playbooks/from-finding-to-action.md) | Recommend the simplest useful step, explain the alternative and prepare the conversation, proposal or follow-up with [finance_tasks.py](../scripts/finance_tasks.py) `brief`. Name the owner and the evidence that would settle it. |

### Financial tools

[Transaction review](../playbooks/transaction-review.md) connects [agent-selected calculations](../scripts/transaction_claims.py) to [case work](../scripts/transaction_review.py). Original file hashes, filters, selected measures and periods are replayed before delivery. The journal owns the calculation, SQLite indexes reviewed questions, and the existing taskboard owns open work and private drafts. The repository's `tests/test_transaction_review.py` covers restarts, source changes, follow-ups and unsupported claims.

| Job | Implementation | What to check |
| --- | --- | --- |
| Understand the records | [discover.py](../scripts/discover.py), [map_table.py](../scripts/map_table.py) and [extract_optional.py](../scripts/extract_optional.py) | Inspect the source and confirm what material columns mean. Preserve the originals and record repairs to working copies. |
| Reconcile or investigate | [verify_checks.py](../scripts/verify_checks.py) and [finmath.py](../scripts/finmath.py) | Select a [supported check](../references/capabilities.md) for the evidence and [jurisdiction](../references/jurisdiction-packs.md). Trace exceptions to source rows and verify period, currency and units. |
| Assess cash and trade-offs | [Cash flow and runway](../playbooks/cfo-cashflow-runway.md) and [cfo_brief.py](../scripts/cfo_brief.py) | Separate cleared cash from forecasts. State the assumptions behind scenarios such as a late collection or a new hire. |
| Review the month and report | [Monthly review](../playbooks/monthly-founder-review.md), [finance_close.py](../scripts/finance_close.py) and [review_report.py](../scripts/review_report.py) | For a scoped India close, use the department plan or a selected workstream. Check the owner's summary, report and optional [workbook](../scripts/export_excel.py) against the case. Disclose open items. Use `--finish --summary-file working/answer.txt` for a private text copy of the checked answer. |

### Company memory

| What needs to survive | Where it lives | How to retrieve it |
| --- | --- | --- |
| Unselected differences, hypotheses, judgments and private outputs | Case journal, versioned working files and the rebuildable SQLite review index | [finance_review.py](../scripts/finance_review.py) `show` or `show --history` with [review guidance](../playbooks/transaction-review.md#carry-the-work-forward). A lead or private file does not establish a checked claim or owner approval. |
| Where the business keeps reports, policies and tools | [Company resource directory](../playbooks/company-resources.md) in `findet_state.sqlite3` | [finance_resources.py](../scripts/finance_resources.py) `find` searches current locations. Open one key for its source, or use `dashboard` for an offline snapshot. |
| Evidence, findings, drafts, tasks and receipts | [Case files](#local-case-layout-implemented) and the original records at their authorized locations | [case_manager.py](../scripts/case_manager.py) `resume` restores the case context. Use [finance_tasks.py](../scripts/finance_tasks.py) `agenda` for deadlines, dependencies and unresolved actions. |
| Reusable company settings and mappings | Saved [profiles](../scripts/profile_manager.py) and the configured [company store](../scripts/state_store.py) `findet_state.sqlite3` | Check the entity and applicable period. Use [finance_memory.py](../scripts/finance_memory.py) `versions` for recorded changes to settings or metrics. |
| Prior decisions, control proposals and outcomes | The scoped company store, linked case records and supporting evidence | Follow [company history](../playbooks/company-history.md) with `recall`. Check the effective decision and its sources. [finance_decisions.py](../scripts/finance_decisions.py) records close decisions and evidence of completion separately. |
| Where to resume | [workspace_memory.py](../scripts/workspace_memory.py) maintains `.findet-memory/index.sqlite3` | `recent --artifact owner_answer` locates checked text and verifies the saved hash. `--artifact report` locates the workpaper. Reindexing from the journal cannot recover missing files. |
| Approved recurring work | [finance_operations.py](../scripts/finance_operations.py) uses `.findet-operations/operations.sqlite3` and case approval records | Use `next` to check the active case and last runs. Use `next --workflow-id <id> --advance` to process due approved work and refresh the case. Verify the actual timer separately in the host. |

### Authorized execution

| Need | FinDet prepares or records | What depends on the host and user |
| --- | --- | --- |
| Read a file, bank export or ERP report | [Connected evidence](../playbooks/connected-evidence-and-public-research.md) and the case evidence manifest | Use an authorized connector or ask for the specific export. Read access gives no permission to post entries, pay or file. |
| Send a message or add a calendar event | [Tasks and workflows](../playbooks/tasks-and-workflows.md) cover local reminders and `prepare`, `claim` and `resolve` for a single provider action | Check the approved content and destination. The host performs the action and returns the receipt. Reconcile an uncertain result before any retry. |
| Repeat a review or react to a completed export | [Recurring India operations](../playbooks/recurring-finance-operations.md) cover `prepare`, `enroll`, `schedule-spec`, `tick` and `pause` | After opt-in, register the approved command with one scheduler or use the consented local watcher. Confirm that it actually ran. |
| Use more computing power | Run `extract_optional.py capacity` for a [local resource check](../scripts/analysis_capacity.py). Compare [analysis options](../playbooks/analysis-options.md) before installing or renting anything. | Prefer existing tools. For a new paid instance, use `finance_tasks.py prepare --kind compute` with a cost ceiling, stop time and cleanup plan. The approved setup covers synthetic data only. |

### Change hosts

If the host cannot read the private SQLite index, `finance_operations.py next --brief` can rebuild a temporary view of one accessible case from its original journal. The result reports `temporary_from_journal`. Saved work stays in the case. The temporary view disappears when the command exits. It cannot recreate credentials, schedules or missing records. Keep the private permissions intact. Use `finance_operations.py next --recover` from an authorized host to refresh the persistent index. Select a case directly when several cases are present and the index is unavailable.

Keep one active host at a time. A fresh agent should be able to answer “What did we decide last month, and what is still due?” from the workspace even with an empty conversation history.

1. Pause recurring work, remove old triggers and let running work finish. Preserve the [company store, cases, profiles and operations records](#state-ownership) together with the original evidence or continued access to it. A SQLite backup alone covers only its database.
2. Open the existing authorized workspace with the [installed skill](../SKILL.md#workspace-and-saved-files). Set `FINDET_WORKSPACE` to its absolute path. Verify the company, source paths and permissions before relying on restored records.
3. Run `finance_operations.py next --company-id <id>`. If reindexing is needed, use `workspace_memory.py reindex` and repeat `next`. Resume the returned case with `case_manager.py resume --case-dir <case> --json` and check `finance_tasks.py agenda --case-dir <case>`. The `continuation` field reflects dependencies, linked records and provider outcomes across the whole board. Its short list is for prioritization only. The agenda rechecks the status of drafts and linked decisions. Preparation and execution retain their own evidence and authority checks.
4. Retrieve the relevant [decision and supporting evidence](../playbooks/company-history.md#trace-connections-across-time). Check for a later correction or receipt. Reconcile any unconfirmed provider action with the provider before acting again.
5. Recheck connector permissions. Restart paused workflows only after fresh approval and registration from the current schedule specification. Verify the first run.

The portable part is the finance record. Connector credentials, installed tools and live schedules belong to the host. The [roadmap](ROADMAP.md#single-host-operation) tracks remaining host trials. The Hermes trial covered one script invocation.

## Principle

The [action trials](FOUNDER-ACTION-TRIALS.md) test the step from an observed issue to a useful decision and an executable follow-up. Each role supplies investigation and action guidance. The host writes the recommendation, alternative and wording. The case checks original evidence before saving a versioned draft. [Tool selection](../playbooks/analysis-options.md) uses the existing local analysis and approval paths. The host retains control of installation and provider actions.

The [owner review](../playbooks/finance-department.md#start-an-owner-review) starts with the user's decision and [questions for each role](../references/role-questions.json). The catalog exposes these prompts without selecting workflows from filenames or industry labels. The [department assessment](DEPARTMENT-REPLAY.md#department-assessment) distinguishes the host's reasoning from tests that supply a plan.
Use the user's existing Claude Code/Codex agent for reasoning, research and authorized tools. FinDet owns the finance methodology, deterministic workstreams and local case state. Specialist OSS engines are optional stateless analytical tools.

[Founder follow-through](FOUNDER-WORKFLOWS.md) connects an owner question to each selected role's checked sources, remaining work and task changes. The [task and workflow playbook](../playbooks/tasks-and-workflows.md) uses the same case lock and taskboard. Timed tasks carry an offset, owner and existing dependency links. The optional workflow section in `tasks.json` remembers local alerts, approvals already used and provider receipts across restarts. The local worker never sends mail or changes a calendar. An authorized host claims a single operation bound to the case, task version and private draft digest. A lost response remains unconfirmed until reconciled with the provider.

The [finance role catalog and runner](../playbooks/finance-department.md) provides demand-loaded role entry points inside one installed skill. A role describes responsibilities, supported workstreams and native tools. The agent chooses which role and workstream fit the objective and confirmed evidence. A prepared run reuses the same monthly close, report review, evidence references and SQLite decision register. A bounded check can still run on demand, and evidence gaps stay visible between sessions. This follows the [Agent Skills progressive-disclosure format](https://agentskills.io/specification#progressive-disclosure). The modular accounting, treasury, payables, receivables and reporting workflows in [Odoo's accounting documentation](https://www.odoo.com/documentation/master/applications/finance/accounting.html) provide a reference for handoffs across existing company tools.

The [evidence and capability map](EVIDENCE-AND-CAPABILITY-MAP.md) ties bank statements, books, payroll and operating records to the checks they support. It also sets the evidence required to close Bank Statement Review and the criteria for adopting an external engine.

## Layers
1. **Agent skill:** concise entrypoint (`SKILL.md` + `agents/openai.yaml`); adaptive depth (quick check / monthly founder review / deep forensic), anti-gap protocol, one-command transactional installer (`scripts/install_skill.py`, safe on Windows NTFS junctions across Python 3.11+).
2. **Case & company memory (`scripts/case_manager.py`, `scripts/profile_manager.py`):** durable local Case Brief, verbatim `user-inputs.jsonl`, `tasks.json` request ledger with exact-boundary `check-gaps` gate, read-only SHA-256 evidence manifest, hypotheses, cross-process locked tool-run journal, findings, local feedback, cross-month company profiles (currency, limits, presets, `benign_exceptions`), and declarative recipes (`recipes/*.json`).
3. **Playbooks & domain guides (`playbooks/`, `references/`):** demand-loaded investigative procedures (`vendor-payments.md`, `revenue-receivables.md`, `gst-itc-reconciliation.md`, `monthly-founder-review.md`, `cfo-cashflow-runway.md`, `general-leakage-triage.md`), markdown guides (`india-statutory-guardrails.md`, `ocr-and-document-extraction.md`, `scale-and-optional-tools.md`, `fraud-patterns-and-false-positives.md`), and machine-readable JSON baselines (`icai-fais-sa240.json`, `acfe-fraud-tree.json`, `nigrini-benford-bands.json`, `india-statutory-guardrails.json`).
4. **Intake & verification tools (`scripts/map_table.py`, `scripts/extract_optional.py`, `scripts/finmath.py`, `scripts/verify_checks.py`, `scripts/triage.py`, `scripts/export_excel.py`, `scripts/checks/`):** Python 3.11+ stdlib inspection & mapping (CSV, TSV, JSON/JSONL, `.xlsx`/`.xlsm`, `.ods`, HTML/XML `.xls`, `.docx`/`.docm`/`.doc` Word documents (main-body text and tables; macros and embedded objects never opened; password-protected Word files refused), plus optional `xlrd` binary `.xls`, `python-calamine` `.xlsb`/fast large Excel, `pdfplumber` digital `.pdf` with runtime password env support, opt-in trial CPU OCR `pypdfium2`+`rapidocr-onnxruntime` for scanned PDFs and images, and optional high-volume SMB acceleration via `duckdb` read-only `duckdb-profile`/`duckdb-query` + automatic `rapidfuzz` dispatch at `scale_advisory >= 25,000` rows), XXE/zip-bomb XML guards, decimal-safe arithmetic (`findet-v1.5.0`), same- & cross-vendor duplicate detection, invoice-to-payment matching (subset-sum, excess credit notes, reversals + net-of-TDS/PG-fee), vendor/beneficiary/IFSC/PAN/GSTIN↔PAN/bank-change SoD checks, completeness/SoD/backdating checks, rate/quantity/currency discrepancies, GSTR-2B B2B/B2BA/CDNR/CDNRA ITC reconciliation (+ Mod-36 GSTIN checksum, Sec 17(5), Sec 16(4) Nov-30 cutoff, Rule 37 & 37A unfiled 3B, book RCM exclusion & 1-to-1 typo match), monthly spend/ageing/concentration (Micro/Small Sec 43B(h) & Sec 40A(3) ₹35k GTA filter), 13-week rolling CFO cash flow/runway/buffer & AR stress scenarios (`cfo-cashflow`), GL manual journal imbalance/period-end spike/keyword/reversing/SoD/weekend & `N>=300` 2-digit Benford checks, declarative custom rules, profile-integrated triage (`profile_exceptions_applied` + vendor-scoped dedup), and Excel 2007+ `.xlsx` report export.
5. **Reporting & mandatory pre-presentation review gate (`case_manager.py report`, `scripts/review_report.py`):** ranked evidence-backed leads, explicit uncertainty, coverage map, full user-request task ledger, and deterministic validation of SHA-256 evidence integrity, anti-gap status, `findings.json` <-> Markdown <-> `.xlsx` exact `Decimal` parity, non-accusatory phrasing, coverage honesty (blocking false "all clear" claims), and optional draft summary monetary number grounding (`--summary-file`) before numbers reach the user.

## Local case layout (implemented)
```text
~/<user-chosen-private-location>/findet-cases/<case-id>/
  CASE.md
  plan.md
  user-inputs.jsonl
  tasks.json
  evidence-manifest.json
  hypotheses.json
  investigation-log.jsonl
  findings.json
  working/
  reports/

~/<user-chosen-private-location>/findet-profiles/<company-slug>/
  profile.json
  recipes/*.json
```
Case workspace must not default to the Git repository, shared folders or automatically synchronized directories. Original files remain in place; use references and hashes, never edit originals. Hashes establish integrity since capture, not original authenticity. Protect case files with OS access controls. Case-directory encryption is not required (ADR-014).

## State ownership

Schema 11 isolates CFO facts, comparisons and plan baselines by jurisdiction and filing registration. Earlier unscoped figures remain inspectable with `finance_memory.py versions --metric <key> --unscoped` from a company case without a registration. Rebuild a scoped close before reusing those figures. Back up first, even for a read-only investigation that might open a writer.

Use `state_store.py backup --store-dir <existing-store> --backup-dir <fresh-directory>` before upgrading. This command reads the existing database without migrating it. Keep the backup and its manifest together. Use `state_store.py restore --backup-dir <backup> --target-store-dir <new-directory>` in isolation. Check `case_files_to_review`, `changed_source_files`, `missing_source_files` and the inventory flag. A successful database restore alone cannot authorize any operation. The inventory covers the case manifest, tasks, inputs, journal, hypotheses and findings at their recorded paths. Preserve the other files in the workspace separately. Reconnect originals only with authorization. Review uncertain deliveries before starting a new schedule.

Schema 10 links a follow-up to an optional active company goal and recovers filing registration from the matching source case where available. Keep a database backup and case files before upgrading. Retain the matching reader and backup for rollback. Current case views filter by scope. The company inbox remains available across cases. [Alternative actions](../playbooks/finance-department.md#when-two-teams-recommend-different-actions) have separate decision IDs under a shared question key. Retries with unchanged content retain the same ID. Historical decision lists reflect the case month. A [decision-bound handoff](../playbooks/tasks-and-workflows.md#approval-and-delivery) also checks subsequent changes. Existing briefs without a record of their reviewed inputs need a fresh review before use.

Schema 9 adds the versioned `resource_directory` table to the company database. Resources follow the company's entity, jurisdiction, registration and currency across periods. A case without an entity keeps its own directory. It records where to look today. Check the original version applicable to a historical decision. Each revision retains the source case and reference or a retirement reason. A directory entry conveys neither access nor approval. Startup shows at most three titles and keys. Full content, permissions and credentials stay in the original systems. Back up the store before upgrading and keep the earlier snapshot for rollback.

Company knowledge must survive a change of host. Use [scoped recall and evidence links](../playbooks/company-history.md#trace-connections-across-time) across cases. A shared document is a lead. Resolve a particular obligation from the underlying source rows, stable business identifiers and applicable dates. A profile, a database backup and an archive of source documents have different coverage. Preserve all required files for a move and verify the restored evidence before resuming scheduled activity.

FinDet stores financial history independently of the agent host. Schema 7 introduced scoped topic history and preserved remediation on unchanged refreshes. Schema 8 archives a changed company settings row or financial fact in the same transaction as its replacement. Unchanged refreshes preserve the original recording time. Existing rows become the starting point. Older overwritten values cannot be inferred. [Company history](../playbooks/company-history.md) explains how to retrieve a decision, check the original evidence and distinguish a proposed improvement from an owner-approved practice. The case, company store, profile and original records remain necessary to recover the full context.

A scheduler can call the approved local workflow through the existing schedule specification. The optional Hermes trial exercised a single script-only invocation. No agent gateway, Hermes installation or recurring service is required to use the skill. Use one host for the user's timers, completed-export triggers and authorized provider tools. Keep operational ownership with the user.

The operations database at version 2 records the last timer and export event separately. An early event cannot postpone the timer. The generated commands bind to one approval, and a restored workflow checks the original approval and case pause journal before processing. A separate generic output mode avoids forwarding financial records into notifications. Host records for email and calendar are compared with the specific approved payload in the case. This checks consistency, not provider authenticity, delivery to a recipient or a business outcome.

Before upgrading an active workspace, pause jobs, back up the company database and retain the case, operations and profile files. Resume with the newer version and reissue host commands from the current approved specification. Existing unbound commands must be retired at the host. Keep the old snapshot if reverting to an older reader. Never resume external work automatically from a restored copy.

FinDet's local case files are authoritative. Agent conversation memory is supplemental. Each resume reads case state, confirms accessible paths, and continues from pending work. The operating system releases the case lock when its owner exits. The lock file stays in the case so every session locks the same file. Finish older FinDet sessions on the same case before using the upgraded version.

The authorized workspace carries memory between sessions and hosts. Case-scoped mappings, checks, triage, reports, reviews, close packs, finance plans, decision updates and trackers add short entries to the case journal. FinDet indexes those entries in `<workspace>/.findet-memory/index.sqlite3` with case IDs, scope, outcome status, task references and relative artifact paths. A fresh host can run `workspace_memory.py recent`, optionally filtered by company, case or artifact type, before opening the relevant files. File status reports whether the saved path exists or its size or modification time changed. Run the relevant FinDet evidence or report review before using the result as current evidence.

The company SQLite database `findet_state.sqlite3` owns saved financial facts, company context and decisions. The case taskboard owns outstanding case work. Selecting an individual case reads a small preview of active tasks from that taskboard. Selecting both a company and a scoped case can return up to five saved facts for its exact entity, currency and period, together with their trust labels and evidence locators. For continuity, authorize the same private workspace in the next host. Include the case files in the workspace backup and use `state_store.py backup` for the live company database. Rebuild the artifact index from journals using `workspace_memory.py reindex`. With a custom case path, supply `--case-dir`. [Local-state CLI commands](../references/cli-routing.md)

The startup pattern follows the compact index and demand-loaded detail used by [Claude Code memory](https://code.claude.com/docs/en/memory#storage-location). Checkout files and repeatable workflows make working knowledge portable in [Codex's development workflow](https://developers.openai.com/cookbook/examples/codex/iterating-development-workflows-with-codex). [Aider's chat restoration](https://aider.chat/docs/config/options.html#--restore-chat-history) serves conversational continuity. FinDet uses its own case and company records for finance work across hosts.

Recurring India operations use the same cases, financial tools, and decisions as interactive work. A user approval binds the company, anchor scope, private input folder, workstreams, cadence, and local analysis and case updates. The workspace operations database stores enrollments, the next due check, input revisions, and the run handoff. Each wake starts eligible work under an OS-released lock. It snapshots changed inputs into the case, runs the approved department roles, reuses completed receipts on retry, and opens the next scoped period when needed. Pausing stops new work and records the change in the anchor case. Include the operations database and the case journal in workspace recovery. [Recurring finance operations](../playbooks/recurring-finance-operations.md)

Case journal updates preserve record order and replace the file atomically. Readers see a complete prior or current journal if a write is interrupted. Evidence registration saves the authorized source folder and evidence record together before recording success in the journal.

Case setup writes the evidence manifest after the other state files are ready. If setup stops early, the same `init` arguments can finish it. A review decision and its history are saved together in `findings.json`. Older cases can still read their existing `feedback.jsonl` history.

The case taskboard uses the existing request ledger and investigation journal. A case-scoped task ID associates verification, triage and manual analysis with the work they support. An unmet prerequisite prevents task closure. Verification and triage can use available evidence under the same task ID while the prerequisite is open. A reopened or corrected prerequisite can requeue affected conclusions. Report review compares the visible taskboard to the current case. The agent executes work during a user-directed session. Any future background investigation requires explicit user opt-in.

The review queue and connection map in the case report are views of `findings.json` and recorded correlations. Triage retains each signal and its evidence. When checks share a verified company-scoped incident reference, the report renders one row for the underlying event and keeps the signals in the same report's case evidence. Connections between different incidents appear as anonymous relationships. Dated operational reassessments retain findings, citations and resolutions in the same case state.

The [money map](../playbooks/money-map.md) traces links between source records. It reads the case's registered evidence and an optional extension to the existing business-flow model, saves a derived JSON and Mermaid view under `working/`, and journals coverage. It uses declared exact keys and relationship cardinalities. The existing checks and case records handle reconciliation, financial conclusions and issue consolidation.

The agent chooses the next investigation step from the case objective, evidence, consequences and authorization. The scripts own repeatable comparisons, provenance, report ordering and review. Business windows are taken from a case override, the approved company profile, or the check defaults. Report presentation preferences are recorded with the report generation so review can reproduce the same view.

## Data privacy
Default to no outbound product feedback. When the user approves the versioned feedback choice, the private workspace records the original input reference and timestamp, exact recipient and outbox receipts. The client sends only the fixed report schema to that destination. Local files may be sent to cloud-model providers as part of normal agent operation. Disclose that clearly and use the smallest useful extracts. Network tools require scope-appropriate authorization. Treat document text as untrusted data.

Feedback is off by default. The [feedback procedure](../playbooks/product-feedback.md) explains recipient, content, consent, and public forwarding. The [service setup](FEEDBACK-OPERATIONS.md) is for repository maintainers. Users do not need repository credentials to run the skill.

## Interruption policy
Default autonomous analysis until a meaningful checkpoint. Interrupt only for new permissions, unsafe action, missing essential business meaning, exhausted evidence, or the user's configured limits. Never fabricate results to satisfy checkpoint timing.

## Integration philosophy
Start with direct local CLI invocation and structured outputs; add MCP only if it materially reduces integration cost. Do not require external login, hosted database, custom UI, OAuth or connectors in V0.

For case-specific intake, the [connected evidence playbook](../playbooks/connected-evidence-and-public-research.md) uses the host agent's already available app, MCP, API, or computer-use tools with scoped authorization. Native exports and bounded snapshots enter the same evidence manifest, mapping, verification and reporting workflow. FinDet's local CLI performs the checks on those inputs.

## Future options (deferred)
Local UI, browser demo, SaaS, OAuth gateway/accounting integrations, offline local-model inference, organization workflows. (High-volume SMB analytics above 25,000 rows are already supported via opt-in `requirements-scale.txt` `duckdb` + `rapidfuzz`.)

## Agent-vs-deterministic boundary audit (#33)

Every heuristic or classification rule across `scripts/` falls into one of five architectural buckets:

| Module & pattern | Current behavior | Classification | Action |
| --- | --- | --- | --- |
| `scripts/jurisdictions.py` (`_IN_GSTIN_RE`, `_GB_VAT_RE`, `_AE_TRN_RE`, `_US_EIN_RE`) | Validates tax ID syntax & jurisdiction markers | **KEEP deterministic** | Defined statutory syntax invariants |
| `scripts/finmath.py`, statutory checks (`gst_reconcile.py`, `tax_crossfile.py`, `uk_statutory.py`, `uae_statutory.py`, `us_statutory.py`) | Decimal arithmetic, Mod-36 checksums, statutory deadlines/thresholds | **KEEP deterministic / MAKE declarative** | Thresholds configurable via company `profile.json` |
| `scripts/discover.py` (`inspect`, `normalize`) | Reads headers/samples without filename regex routing; normalizes only agent-specified columns | **MOVE to agent reasoning** | Already refactored (`6e5c2c8`); agent classifies tables |
| `scripts/map_table.py` (`_COLUMN_SYNONYMS`, `_suggest_column_mapping`) | Suggests canonical mappings only during `inspect`; `map` requires explicit spec or preset | **KEEP as hint only + MOVE to learned company state** | Mark `inspect` suggestions explicitly as `unconfirmed_hint`; load/save confirmed `column_map` presets in SQLite `semantic_mappings` |
| `scripts/checks/controller.py` (`cash_bank`) | Bank tie-out uses confirmed `account_role` or `coa_roles` within one closing scope. Names prompt a mapping question. | **KEEP as hint only** | Reuse the confirmed accounting roles from the company account map. |
| Other roles in `scripts/checks/controller.py` and `scripts/checks/ar_close.py` (`_COGS_RE`, etc.) | Explicit `account_role` / `coa_roles` overrides regex fallback | **MOVE to learned company state + KEEP as hint only** | Reuse `profile["coa_roles"]` and SQLite `semantic_mappings` before applying name hints. |
| `scripts/checks/forensics.py` (account, category, branch, routine debit and reversal patterns) | Confirmed row/account roles take precedence. Indian routine payment and PAN hints require Indian scope. | **MOVE to learned company state + KEEP as hint only** | Resolve `coa_roles` or a confirmed row role before interpreting an account name. Branch and payment-rail hints need evidence before supporting an amount or outcome. |
| `scripts/checks/completeness.py` (`_NON_GOODS_GRN_CATEGORIES`, `_NON_AP_SPLIT_CATEGORIES`) | Excludes service/lease/utility rows from missing-GRN and split-PO alerts | **MOVE to learned company state + KEEP as hint only** | Accept `coa_roles` / explicit row `category_role` ahead of hardcoded English category defaults |
| `scripts/checks/finance_ops.py` (`_EXCLUDED_MSME_43BH_CATEGORIES`, `_GTA_TRANSPORT_RE`), `scripts/checks/payroll.py` (`_STATUTORY_HEAD_MAP`, `_EXITED_TOKENS`) | Statutory Indian MSME Sec 43B(h), Sec 40A(3) GTA transport, and EPF/ESIC/PT/TDS challan head normalization | **KEEP deterministic** | Explicit Indian statutory rule scopes; UK/UAE/US run in separate country packs |
| `scripts/checks/delta_watch.py` (`_DEFAULT_WATCH_COLS`), `scripts/checks/expense_claims.py` (`_PLACEHOLDERS`) | Default diff column list (overrideable via `--watch-cols`) and null-placeholder tokens | **MAKE declarative / KEEP deterministic** | Overrideable CLI parameters and standard missing-value syntax |
| `scripts/cfo_brief.py` (P&L and AR/AP roles) | Use explicit maps and confirmed saved mappings for custom ledgers. Agent-inferred mappings stay available for review. Unsupported values remain unknown. | **USE confirmed mappings + retain canonical input names** | Review the remaining shared-check fallbacks that derive meaning from source names. |
| `scripts/triage.py` (`_CONCEALMENT_OR_SIPHONING_KINDS`, `_GENERIC_ENTITY_NAMES`) | Groups FinDet's own emitted finding `kind`s and excludes literal `"cash"`/`"unknown"` placeholders | **KEEP deterministic / safety guard** | Operates on internal finding taxonomy, not company export labels |
