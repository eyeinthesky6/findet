# Architecture

## Principle
Use the user's existing Claude Code/Codex agent for reasoning, research and authorized tools. FinDet owns the finance methodology, deterministic workstreams and local case state. Specialist OSS engines are optional stateless analytical tools.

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

The default hosted intake is the isolated `findet-feedback` Cloudflare Worker with a private SQLite Durable Object. FinDet's repository workflow reads its protected queue and creates public grouped issues using a repository token. The deployment uses `tools/feedback_worker.mjs` and `tools/publish_hosted_feedback.py`. [Hosted setup and live test](../playbooks/product-feedback.md#maintainer-operation)

Maintainers can run `python tools/maker_feedback_inbox.py --database <private.sqlite3> serve` behind an HTTPS ingress with a request size limit and per-source rate limits. It binds loopback and accepts `POST /v1/reports`. Set `FINDET_FEEDBACK_ENDPOINT` in enrolled host runs to that HTTPS address. Identical retries return the same intake receipt. Operate the inbox separately from user installations.

For automatic issue delivery, give the maintainer service a repository-scoped GitHub credential with Issues write access in the `FINDET_FEEDBACK_GITHUB_TOKEN` secret. Run the receiver with `serve --publish-github` for periodic delivery, or schedule `python tools/maker_feedback_inbox.py --database <private.sqlite3> publish-github` for the preferred review cadence. Delivery targets `eyeinthesky6/findet`. The publisher groups by release, area, change and reason, and allows up to five new public issues per rolling day. A later report in the same group links to the same issue. Older private-only reports remain private. The public issue contains the grouped product categories and a delivery marker. Report IDs, role, consent and intake records stay private. [GitHub issue API](https://docs.github.com/en/rest/issues/issues#create-an-issue)

Use `python tools/maker_feedback_inbox.py --database <private.sqlite3> recent` to see receipt times, issue links, group counts and delivery states. For a transient rejection, the next scheduled delivery retries. When a create might already have reached GitHub, the worker checks for its saved marker before linking the issue. A missing confirmation stays visible in the inbox for review. Enable public forwarding only after the HTTPS deployment and the policy 2 consent flow are ready.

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
