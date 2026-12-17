# Keeping financial knowledge across years and agent changes

15 December 2026 · FinDet local checkout based on 73dfb0c, including uncommitted changes

**Decision.** Keep SQLite and the private workspace. The user can change agent, model or scheduler. A fresh authorized host should be able to explain an earlier decision, identify the records behind it and show what actually happened later. Give the host only the context it needs. If a connection, source or approval is missing, the agent must say which conclusion or action remains blocked.

## Scope

This review covers independent company memory, historical retrieval, evidence, links between departments, search cost and recovery. The test uses ten years of synthetic periods. It does not establish ten years of physical retention, business adoption or statutory compliance.

## Evidence Checked

- [Product blueprint, sections 31–44 and 68–75](https://github.com/eyeinthesky6/findet/issues/32), [continuity requirement](https://github.com/eyeinthesky6/findet/issues/30#issuecomment-7540738090), [roadmap](../ROADMAP.md) and [architecture](../ARCHITECTURE.md#state-ownership).
- [Company profiles](../../scripts/profile_manager.py#L133), [case sync](../../scripts/case_manager.py#L3441), [history](../../scripts/state_store.py#L710), [incident links](../../scripts/incidents.py#L112), [correlations](../../scripts/triage.py#L811) and [workspace lookup](../../scripts/workspace_memory.py#L211).
- [Long memory regression tests](../../tests/test_long_memory.py), [owner decisions and changed evidence](../../tests/test_finance_memory.py), [offline search trial](../../eval/history_search.py). Replays used disposable workspaces and no client records.

## Tool Baseline

| Responsibility | Recommendation | Evidence and cost |
| --- | --- | --- |
| Structured company history and links | Keep SQLite on the machine that owns the workspace. | [Public-domain SQLite](https://sqlite.org/copyright.html) is already available through Python. [Recursive queries](https://www.sqlite.org/lang_with.html) can follow explicitly stored relationships. No additional service is necessary for that work. |
| Finding relevant notes | Keep scoped topic lookup. Consider [FTS5](https://www.sqlite.org/fts5.html) as a rebuildable index when measured search delay matters. | The local trial below found faster word search and different matches. Never authorize a link, amount or payment from search rank. Discard the index and use the original records if it fails. |
| Large exports and historical analysis | Retain optional [DuckDB](https://duckdb.org/faq) for bounded, read-only analysis. | MIT licensed, additional local package. A result needs a source snapshot and reproducible query. Disable this option without changing company memory. No new DuckDB performance trial here. |
| Automatic extraction of relationships from narrative | Defer [Graphiti](https://github.com/getzep/graphiti). | Apache 2.0. It models time and relationships but adds an extraction model, graph storage and another set of data handling decisions. Compare only if curated links miss important cases. Admit candidate links only. No install or efficacy claim. |
| Simultaneous writes across computers | Reassess a managed database when requirements justify it. | [SQLite allows one writer at a time](https://www.sqlite.org/whentouse.html). [WAL clients must share a host](https://www.sqlite.org/wal.html). Avoid opening a live database on a shared network or sync drive. Several agents can call one local owner in sequence. |

## Agent-Led Review

**The portable memory belongs to the business.** The harness can discover authorized tools, acquire evidence, reason, schedule and deliver work. Use its conversation memory for convenience. Never depend on remembered company identity, balances, terms, approvals, progress or an inaccessible attachment. Keep credentials in the authorized provider. Keep only the source reference, scope, retrieval evidence and result locally. Recheck permissions when changing hosts.

| A returning agent needs | Current owner | What to recover |
| --- | --- | --- |
| Who the company is and how its reports work | Profile files plus the SQLite company record and confirmed mappings | Entity, registrations, periods, currencies, accounting basis, sources, roles, metric definitions and approved exceptions. Some of these still require evidence or user confirmation. |
| What happened | Original source systems, authorized files, case manifest and working copies | Original file version, hash, row or page, scope, extraction and repair history. A locator alone cannot replace a lost document. |
| What was concluded | Case findings, history, calculations, company facts and versioned snapshots | Amount, units, assumptions, method, version, contradictions, uncertainty and source links. |
| What was decided | Case input records and SQLite topics, approvals, decisions and outcomes | Recommendation, alternatives, actual choice, dates in force, affected work and next evidence. Approval of a practice cannot authorize a payment or deployment. |
| What happened next | Tasks, action receipts, operations state, later evidence and value ledger | Distinguish a draft, delivery, settlement and realized benefit. Reconcile uncertain actions before retry. |
| What to consider now | Rebuildable workspace index, current scope, goals, open issues, next due work and relevant prior topics | Load a compact summary first. Retrieve details when they can change the decision. Do not assume the latest five items represent the whole company. |

**Example.** A supplier negotiated a rate change in 2021. The 2025 margin decline may involve that supplier. Follow the version of the agreement covering each delivery, the rate and accepted quantity, the actual invoice line, any credit and the posted payment. Compare product mix and volume before attributing lost margin to the rate. An invoice, a forecast and an investigation may all refer to one economic event. Count its impact once.

## Findings

1. **Fixed in the checkout.** Two ordinary cases with the same finding number overwrote each other's decision and continuity entry. Reopening the older one changed the inbox. New finding references include case ID. The sync retains legacy references for the matching case. Replaying an unchanged closed decision preserves closure. No automatic reconstruction of previously overwritten entries was attempted.
2. **Fixed in the checkout.** Partial updates could clear entity, jurisdiction and business-line information. The sync command also defaulted to a new name, INR and Simple mode. Unspecified fields now survive and explicit edits still work.
3. **Added a bounded link.** [Related history](../../scripts/state_store.py#L755) retrieves topics with the same recorded file digest inside one company, entity, jurisdiction, registration and currency through the selected month. It shows both case IDs, revisions, evidence IDs and file freshness. A link proves only that the stored bytes matched. Different versions, row-level identity, causal relationships and beneficial ownership require other evidence.
4. **Updated after the review.** The original probe found only 80 in the current fact table after a correction from 90. Schema 8 now [retains superseded values](../../scripts/state_store.py#L1145) for SQLite company settings and financial facts. The [migration test](../../tests/test_long_memory.py) checks the earlier amount, the correction and a subsequent change of trust status. This cannot reconstruct previously overwritten values. Profile files and mappings still need separate preservation.
5. **Remaining time gap.** Topic recall uses the case month and the applicable rule uses its effective date. The available history does not by itself reproduce everything the team knew at a precise earlier instant. Store when an event applied and when it was first recorded or corrected. A late credit note can change the restated result without changing what was known when the owner approved the order.
6. **Remaining recovery gap.** The [backup command](../../scripts/state_store.py#L1813) preserves a database and checksum manifest. [SQLite backup](https://www.sqlite.org/backup.html) snapshots that database. It does not archive profiles, case journals, operations, approvals in files or originals. A successful database restore can coexist with missing sources.

## Recommended Fixes

1. **Prioritize recovery.** Create a manifest covering all required stores, cases, profile versions, schedules, mappings and source dependencies. Separate originals retained by an authorized source system from snapshots the business permits FinDet to keep. Use protected versioned backups under the business's control. Restore in an isolated location, verify hashes and permissions and keep actions paused until the owner reconciles uncertain work. A missing source must degrade the affected answer.
2. **Preserve old answers.** Keep a stable company identity and version profile changes, metric definitions and amended facts. Track business dates and recording dates separately. Preserve old versions and identify superseding evidence. Migrate incrementally with a verified backup. Do not fabricate earlier history from today's defaults.
3. **Extend evidence links only as needed.** Link stable supplier, contract, order, delivery, invoice, settlement and decision references with dates, scope, provenance and review status. Reuse the existing incident machinery. Keep inferred similarities separate from verified links. For statistical comparisons use aligned periods, units, sample coverage and plausible alternative explanations. Test matched and unmatched examples before relying on a new relationship.

## Verification

- Four targeted regressions and 59 related tests passed. The focused selection covered finance memory, workspace recovery, process gaps, state, tasks, CFO brief, operations and novice workflow. No full suite was run.
- `python -m pytest -q tests/test_long_memory.py` exercises two actual endpoint cases and 120 synthetic monthly history entries from January 2016 through December 2025. A new read-only store recovered January 2016 after backup and restore. Moving the first original left its reference stale. Wrong-company and different-scope lookups returned no links. Two matching files with different names and IDs were linked. A different document with a reused local evidence ID was excluded.
- `python -B eval/history_search.py` compared the current search with a temporary SQLite 3.50.4 FTS5 table over 24,000 synthetic entries across two companies. Both returned the intended rare reference and excluded the wrong company and a future period. Median of 12 alternating runs per method was 24.22 ms for current lookup and 3.30 ms for indexed candidate IDs. Building the index took 95.53 ms and added 3,309,568 bytes. These are local measurements. The current method also decodes full records. Neither method is an exact invoice matcher. Searching `INV-042` also found `INV-0420` by substring or `INV/042` by tokenization. FTS missed an incomplete reference that the substring search found. No search index was shipped.

## Follow-Up

A stronger acceptance test starts a different authorized agent with an empty chat and a restored workspace. Ask for the original and restated margin, the policy actually applicable on the decision date, the record that changed the answer, and what the owner did. Repeat after deleting access to one source and switching the entity. Reject a confident unsupported answer, cross-company evidence, duplicate exposure or replayed payment. Keep host memory optional throughout.
