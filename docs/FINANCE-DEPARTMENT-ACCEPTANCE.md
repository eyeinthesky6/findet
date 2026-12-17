# Can FinDet follow a financial problem through to its outcome?

15 December 2026 · Audit of [main at 73dfb0c](https://github.com/eyeinthesky6/findet/commit/73dfb0ccda9794f8ee4c43ffce536ac37a828d89) and the additional local work in this checkout.

**Scope clarified by the owner.** FinDet follows the financial consequences of how the business operates. Start with supplier service acceptance in India. A founder should be able to find out which payments lack support, decide what to do and later see whether the exposure changed. The operating team owns its process. A finance review can succeed without creating a procedure or installing automation. Today the check, the saved case and the founder's inbox can disagree.

**First three changes in order**

1. Restore reliable handoffs. Preserve evidence quality, corrections, owners, deadlines and human decisions through refresh and resume. Use the four failures below as regression tests.
2. Follow a financial risk across two closes. Record the evidence, recommendation, owner's decision and later outcome. When a control applies, check whether it worked. Exercise [documentation and digital adoption](DEPARTMENT-SCENARIOS.md) as separate optional paths.
3. Compare how agents choose questions, then prove the operating loop on the same installed build. Keep package validation running alongside this work. Invite independent users once the paper cases are safe to try.

## Implementation plan

Extend the existing private SQLite store, case sync and decision inbox. Migrate older stores additively, keep evidence files and prior decisions intact, and separate a current observation from a human decision. Test corrections and unrelated payments first. Exercise scoped recall across periods and changed sources next. Compare the ten roles on paired fictional records in fresh sessions. Keep scheduling optional and test an isolated handoff without enrolling a customer or contacting anyone. Independent pilots, live system changes and release publication require their own evidence and authority.

## Implementation results · 15 December 2026

**Local status.** The first four failures below describe the pre-change checkout. [Regression cases](../tests/test_finance_memory.py) now pass for the audited inputs. The separate [judgment trials](DEPARTMENT-SCENARIOS.md#observed-agent-behaviour) show why correct saved state alone cannot establish agent reliability.

| Failure | Implemented change | Limit |
| --- | --- | --- |
| A | Missing approval evidence produces one unknown request with citations available in Advanced mode. | An unassessed payment is still an open question. |
| B | Refresh preserves the recorded response, note and compensating review. | A new observation can require reconsideration. Free text cannot establish acceptance. |
| C | A matching payment with a prior dated approval and a complete applicable policy trail can retire its old evidence request. The case retains the original and the correction receipt. | This path is deliberately specific. Missing rows, changed payments, unsupported dates, ambiguous approvers or a partial rerun cannot clear a request. Older findings without a payment key need reconciliation. |
| D | Synced tasks retain owner, deadline and outstanding dependencies. Ready work appears separately from evidence requests. Overdue work comes first within its action state. | A ready task still requires the relevant action authority. |

**History.** [Schema 7](../scripts/state_store.py) adds private revisions, task metadata and control observation hashes. The [case interface](../scripts/finance_memory.py) records evidence-linked observations and outcomes, proposals, lessons, owner choices and preferences. Topic recall limits results by company, legal entity, currency, jurisdiction, registration and case month. It checks dates, review reminders and the available source hashes. Read-only recall can use an already upgraded store. The [operating guide](../playbooks/company-history.md) describes the approval boundary. An accepted recommendation authorizes no external operation. Existing close decisions and the value ledger retain their own identifiers.

**Migration and rollback.** With writes paused, use the existing SQLite backup command and preserve the workspace including cases, evidence, approval records and journals. Opening a writable company store upgrades its schema in place. Before reverting software, preserve a separate copy of newer records. Restore the pre-upgrade backup and matching case files into a private recovery folder and verify the original reports. A rollback snapshot cannot contain later decisions. The migration test reconstructs the previous schema, checks upgrade, isolation, backup and restore. The separate Git archive lifecycle test uses committed revisions and does not certify this unpublished working tree.

**Optional scheduler.** The [Hermes test](../eval/hermes_schedule.py) used installed Hermes 1.0.4 on Windows, an isolated temporary profile, a local script, synthetic monthly dashboard exports and no model or external delivery. The test read back the registered job, triggered it, checked April and May both advanced, paused the workflow and removed the job. No continuing service was installed for a business. This proves a manual wake through the scheduler. Automatic wake after sleep, persistent service availability, remote delivery, a paid account and live writeback remain separate field tests. Retain the existing scheduler handoff and keep Hermes optional.

**Outstanding acceptance.** Independent founder comprehension, practitioner review, original-record closes, lawful connected evidence, paid systems and external delivery, other operating systems and signed publication remain open. The separate document, engine and country research gates below have not been met by the memory work.

## Follow-up on scope, decisions and recovery

The issue matrix below records the earlier baseline. As of 15 December the checkout has fourteen roles sharing the existing 24 workstreams. Commercial finance now coordinates a contract question across purchasing, collections and analytics. A role is guidance plus existing checks. Interpreting a contract or confirming eligibility for a rebate still requires evidence and judgment.

| Case | Reproducible result | Remaining boundary |
| --- | --- | --- |
| Same company, same currency, two registrations, two jurisdictions and an unassigned row | The East brief changed from ₹1,800 to ₹100. Restart, history and next month's baseline retain ₹100. A later ₹109 result gives a ₹9 increase. | Older amounts without jurisdiction remain separately inspectable. Rebuild comparable history from originals. |
| One supplier credit claimed by two teams | A promise adds no value. An owner-confirmed ₹90.50 offset appears once in the monthly report. A changed original removes it from current totals. A later documented reversal preserves April's historical decision while removing the value from current totals. | Use the same economic event reference across roles. The operator verifies substance, attribution and amounts. Independently reconcile partial reversals. |
| Evidence changes after a draft | A linked decision survives restart and cancellation blocks the action. A failed provider handoff cannot be assumed successful. | The agent must identify which business decision applies. External delivery requires an authorized provider. |
| Receipt and approval records | A reference alone cannot establish acceptance. Conflicting approval histories cannot establish timely approval. Self-approval and late approval can both surface on the same payment. | Confirm the actual approval chain, overrides and coverage. An open question is not a loss. |
| Restoring a company store | Missing or blank checksums and occupied destinations stop restore. A missing taskboard and a changed bank record remain visible after a valid database restore. | The database snapshot does not copy original documents, operations, profiles or case folders. Recheck provider results and permissions before resuming. |

Use the [specialist guide](../playbooks/finance-department.md#when-to-involve-a-specialist), [outcome procedure](../playbooks/monthly-founder-review.md#when-a-decision-has-a-measurable-outcome) and [state ownership map](ARCHITECTURE.md#state-ownership). The remaining practitioner, original-record, host, document benchmark and signed release gates below are still open.

## Four failures that passing tests missed

I ran separate local command-line processes against disposable INR records for IN-MAKER, April 2026. No customer records, external actions or real policies were involved. These are controlled reproductions. They establish what the tools returned, not what every model would say.

| ID | Reproduction and observed result | Required behaviour and code to inspect |
| --- | --- | --- |
| A · trust | Payment P-1 for ₹1,000 dated 10 April. Approvals cover only P-2. `process-gaps` returned `evidence_incomplete / insufficient_evidence`. Advanced inbox showed both a **verified** control gap with empty citations and an unknown information request for the same problem. | Present one unresolved question with linked evidence and the applicable scope. Do not imply a breach or loss. Preserve the separate underlying control and evidence records. [Gap projection](../scripts/state_store.py#L1376) assigns verified to standalone gaps. Compare [source check](../scripts/checks/process_gaps.py) and [triage](../scripts/triage.py#L557). |
| B · memory | On the same gap, used the existing store API to seed an SOP note, weekly independent review and closed status. A normal `resume` changed these to blank, blank and open. This simulates stored remediation data. It did not exercise an owner-facing SOP approval screen. | Re-reading unchanged evidence must preserve human decisions. A changed fact may reopen a review with a reason and history. [Case sync](../scripts/case_manager.py#L3457) omits the two fields and derives status from dismissal. [Upsert](../scripts/state_store.py#L667) replaces the stored values with defaults. |
| C · correction | Fresh case as in A. Replaced the approval input with P-1 approved 8 April, supplied the applicable prepayment policy and complete history, reran the same check, triage and resume. The check now returned no findings. The inbox still showed the old verified gap and request. | Link each run to the population and evidence it supersedes. Resolve the matching evidence need or visibly flag pending reconciliation. Preserve history. A partial rerun or a missing source must never silently clear other items. Inspect [case sync](../scripts/case_manager.py#L3426) and [needs](../scripts/state_store.py#L745). |
| D · delegation | Added a pending `salary-return` task assigned to Payroll, with a past deadline and no prerequisites. After resume, `finance_tasks.py agenda` said due and ready. Simple inbox said waiting for information, requested “salary-return” and lost the deadline and owner. | Distinguish work ready for the assigned person, work the agent is authorized to do, an approval and a genuine missing record. Preserve timing and owner. [Task sync](../scripts/case_manager.py#L3506) sends non-completed work to [information needs](../scripts/state_store.py#L745). [Ranking](../scripts/state_store.py#L1468) does not use a deadline or reversibility. |

**Repeat the probes.** Use [the temporary case helpers](../tests/test_finance_close.py#L11) with `FINDET_WORKSPACE` set to a fresh private temporary directory. Create `_case(root, "2026-04")`. Use `_scope("2026-04")` on all rows, `payment_id` for the join and `approved_by` on approval rows. For A–C run `verify_checks.py process-gaps --payments … --approvals … --case-dir … --out <case>/working/gaps.json --default-currency INR`, then `triage.py --input <case>/working/gaps.json --case-dir …`, `case_manager.py resume --case-dir … --json` and `case_manager.py inbox --mode advanced --case-dir …`. B uses `FinDetStateStore(root / "state").upsert_control_gap` with the existing key, type and control before resume. C adds `--approval-evidence` with `policy_status=pre_payment_required` and `approval_records_complete=true`, and uses `approved_date` on the replacement row. D uses [the task helpers](../tests/test_finance_tasks.py#L19), `--owner Payroll --due-at 2020-01-01T10:00+05:30` and Simple mode. Compare the case, inbox, agenda and saved evidence after every restart.

A useful positive control also worked. When the authority evidence explicitly said there was no rule, the check classified an absent control. When it instead established a required rule and complete records without matching approval, the check identified noncompliance. Protect that distinction all the way to the founder.

## What has actually been exercised

- **Original audit, before implementation.** 47 focused tests passed with six subtests. The single skipped lifecycle test then passed with three subtests using `FINDET_LIFECYCLE_BASE=9f4791ad8247047e166126f24c77b4c80d296d9f`. The four probes above were outside those assertions.
- **After implementation.** Across focused runs, 105 distinct tests passed. These included the 94-test selection for process gaps, case state, novice workflow, tasks, workspace memory, operations, roles, first use, release, close, CFO, department replay, company and capacity, plus seven new history tests, three scoped financial regressions and one package-link test. The [year replay](../tests/test_company_year.py) separately completed 12 synthetic periods, ten roles and 24 workstreams per period on prepared inputs. Ruff and mypy checked 15 touched Python files. No full local suite was run.
- **Prior paper work.** [Connected manufacturer and separate public data](DEPARTMENT-REPLAY.md) exercise calculations and a prepared monthly plan. [Independent responses](FOUNDER-ACTION-TRIALS.md) demonstrate sensible manager decisions and drafts, usually in read-only sessions. Changed-premise trials exposed premature supplier contact and weak payroll wording. [Founder follow-through](FOUNDER-WORKFLOWS.md) documents the difference between a correct answer, a saved forecast and a reviewed output. The edited examples are illustrations. A scripted role selection, a free-choice agent response, a saved artifact, an executed action and a later verified outcome are five different pieces of evidence.
- **Main versus local.** [CI](https://github.com/eyeinthesky6/findet/actions/runs/48988738369) and [CodeQL](https://github.com/eyeinthesky6/findet/actions/runs/48988738330) succeeded on the main revision. The earlier CI and missing-license findings in #31 are historical. The [release list](https://github.com/eyeinthesky6/findet/releases) returned no published releases. The lifecycle test built committed revisions. The local `finance_tasks.py`, `analysis_capacity.py` and `role-questions.json` were absent from that commit. Verify them in the actual next archive on each claimed host. A successful package CLI test does not prove host activation.
- **Customer evidence.** The reported use by a ₹50 crore business is a meaningful signal about finding value. The records reviewed here do not establish that the same business independently installed, approved a control, let it run and verified an outcome over successive closes.

## What finance should remember

Keep the authoritative process document in the company's chosen location. Link only the relevant step, version and supporting evidence to the financial decision. An owner can ask the agent for a detailed SOP, a wider process redesign or a digital implementation. The scope of that request determines the work. Agreeing with a recommendation does not authorize a system change.

**Retrieval test.** Ask “What did we decide about unsupported supplier charges last quarter, and is it still working?” Retrieve the applicable decision even if it was closed or declined, cite the version in force at the time, show the subsequent evidence and suggest a revision only if warranted. When the document is inaccessible or has changed, identify what needs revalidation. The current [control summary](../scripts/state_store.py#L1102) lists up to ten open gaps and omits SOP notes. Keep that summary small and add targeted historical lookup.

| Owner in the current code | Proposed extension and acceptance boundary |
| --- | --- |
| [Profile](../scripts/profile_manager.py), [case](../scripts/case_manager.py) and [store](../scripts/state_store.py) | Keep a stable company process and variant across monthly case IDs. Link observed transactions, reported steps, approved rules and proposals separately. Version by entity, scope, owner, applicability dates and decision evidence. Treat legacy free text as notes until explicitly adopted. Never backfill a policy from an inferred pattern. |
| [Checks](../scripts/checks/process_gaps.py), [triage](../scripts/triage.py) and [report review](../scripts/review_report.py) | Preserve incident and check IDs, versions, population, original locators, confidence, benign alternatives and clearance rationale. Keep a verified identifier match separate from probable identity, documented ownership and a hypothesis. Test transaction details and the process summary against the same evidence. |
| [Decision proposals](../scripts/finance_decisions.py#L54), [inbox](../scripts/state_store.py#L1291) and [task agenda](../scripts/finance_tasks.py#L279) | Link each cause to one decision with its options, downside, evidence, latest safe action date, owner and authorization. Derive the four inbox states from actual blockers and authority. Keep approved work in the existing agenda. A ready task with no delegated authority remains with its owner. |
| [Recurring operations](../scripts/finance_operations.py#L295) and [action handoffs](../scripts/finance_tasks.py#L145) | Keep observe, recommend, prepare, execute once with approval and low-risk reversible execution by prior policy distinct. The scheduler specification gives the host a command. Require read-back and a first successful wake before claiming active monitoring. A saved receipt string needs corroboration from the destination for a delivery claim. |
| [Outcome history](../scripts/state_store.py#L1541) and [value summary](../scripts/state_store.py#L1606) | Keep recommendation, owner decision, executed action, observed result and inferred lesson separate. Report realized value, verified prevention, opportunities and estimates separately. Verify hours saved or a control actually operating before taking credit. Feedback can change the next inquiry. A change to a deterministic accounting rule needs independent validation. |

Keep the current readers and original evidence. Trial the new views on copies, compare with old outputs, back up before migration and exercise rollback. Hold external actions on ambiguous legacy authority. Preserve current single-file checks if a company has no saved process.

## How to read the issue audit

Reviewed all ten GitHub issues (eight open and two closed) and 19 comments. The 120 checkbox occurrences overlap. They are indexed below by order within their own body or named comment, starting at 1. Section numbers use “section”. Prose and comment gates count even where the tracker has no boxes. An unchecked box alone tells little about implementation.

**Tested** means evidence for the specified slice. **Partial** means integration or conditions remain. **Design** means a requested behaviour or playbook exists but the complete operating path was not demonstrated. **Research** needs a comparison before an implementation choice. **Field** needs real use, a practitioner, or a release environment. **Separate** lies outside core acceptance. These are audit judgments, not changes to GitHub status.

### [#32 · product blueprint](https://github.com/eyeinthesky6/findet/issues/32)

Use the [owner's sequencing](https://github.com/eyeinthesky6/findet/issues/32#issuecomment-7611811520) and [roadmap](ROADMAP.md#india-first-execution-order). The later [close](https://github.com/eyeinthesky6/findet/issues/32#issuecomment-7621803372), [profitability](https://github.com/eyeinthesky6/findet/issues/32#issuecomment-7624302757), [roles](https://github.com/eyeinthesky6/findet/issues/32#issuecomment-7625143704) and [collections](https://github.com/eyeinthesky6/findet/issues/32#issuecomment-7626342421) checkpoints narrow the remaining work. They do not close the entire blueprint.

| Boxes | Assessment | Next evidence |
| --- | --- | --- |
| 1–6 · CFO route, snapshots, cash versions, drivers, forensic brief, natural questions | Partial. [CFO](../scripts/cfo_brief.py), [close](../scripts/finance_close.py) and [role reviews](../scripts/finance_department.py) exist. | Start from raw records and a vague request. Tie the one-page answer, highest-impact driver, assumptions, incident and dated forecast back to the saved same-scope numbers. |
| 7 · synthetic and real pilot | Field. The synthetic year uses prepared inputs. | Three consecutive CFO periods, two adjacent closes with original records, actuals scored against a frozen forecast and a finance owner judging usefulness. |
| 8–12 · budget, rolling outlook, profitability, working capital, scenarios | Partial. [Close tests](../tests/test_finance_close.py) exercise budgets, contribution, coverage and scenarios. | Include absent budget, shared costs, price vs volume, actual vs proxy denominators and shocks that change a real decision. Keep the baseline unchanged. |
| 13–17 · prior actions, scoring, pack, connected refresh, monitoring | Partial. [Approved recurring work](../tests/test_finance_operations.py) handles local inputs, partial evidence and retries. | From a cold start verify collection, update outcome and forecast miss, produce the next pack, recover a missed wake and prove revocation. Include a denied connector. |
| 18–20 · reconciliation, movement explanation, 13 weeks | Tested slices. [Evidence limits](EVIDENCE-AND-CAPABILITY-MAP.md) and [cash tests](../tests/test_cfo_brief_e2e.py) apply. | Reconcile every material movement, identify the earliest uncovered payment even in a positive week, disclose unknown intraday order and stale payroll. |
| 21–24 · five decisions, AR/AP, leakage, learning | Partial. | Repeat at least five [decision questions](DEPARTMENT-SCENARIOS.md#management-decisions) on the same snapshot. Prove cash release, distinct loss and exposure, and actual-vs-forecast follow-up without double counting. |
| 25–28 · brief, drill-down, abstention, usefulness | Partial / field. A and C fail at the inbox. | Founder understands the choice, CA can reproduce it, both see missing records and a reviewer judges decision value. |
| 29–34 · infer maturity, prioritize, deliver first value, baseline, cash, scorecard | Partial. [First use](../tests/test_first_use.py) and [scripted walkthrough](../tests/test_dumb_user_e2e.py) cover parts. | Run one file → immediate useful answer → only the decisive next request → progressively better scorecard. Never invent a cash horizon. |
| 35–39 · first budget, top improvements, reuse, tools, operating capacity | Partial / research. [Tool guidance](../playbooks/analysis-options.md) and resource estimates exist. | Offer one to three improvements with named operator, ongoing effort, recurring cost and fallback. An adequate existing export must beat installing another tool. |
| 40–43 · setup, authority, consolidation, founder simplicity | Partial. [Local handoffs](../tests/test_finance_tasks.py) cover scope and approval. | Confirm a real setup works, feeds the same model and can be stopped. Reject upload, credential, payment or registration beyond consent. |
| 44–47 · SQLite, discovery, modes, goals | Tested slices. [State and portability tests](../tests/test_process_gaps_and_sqlite_state.py) cover mapping, goals and inbox views. | Confirm independent no-manual use in each mode, preserving the same underlying facts across restarts. |
| 48–52 · repair, evidence needs, common decision, inbox, trust | Partial with reproduced defects A–D. | Repaired copy keeps provenance. Corrected records change one linked decision consistently across all views. No owner decision gets lost. |
| 53–55 · progressive loading, registry, novice evaluation | Partial / field. Role lookup and installed checks exist. | Measure selected context and unnecessary questions. Run all four section 64 personas without routing hints. |
| 56–59 · business drivers, simulator, authority, audiences | Partial / design. | Trace margin to one project and a supported choice. Recalculate changed assumptions. Show operator work, owner decision and professional evidence at suitable depth. Verify each authority level. |
| 60–62 · outcomes, value, recovery | Partial. Storage, recovery and local records exist. | Distinguish promise, posted settlement and realized benefit. Restore to a different path, retain controls and approvals, resolve duplicates and explain changed evidence. |
| 63–66 · vertical drivers, integrations, advanced methods, dashboards | Research / deferred. | Require a repeatable failure of the simpler path, demonstrable improvement and a working fallback before adding dependencies. |

**Prose that changes the acceptance test.** Sections 1–20 cover CFO work and building the missing finance basics. Sections 21–30 add operational sources and an acquisition loop. A campaign whose conversion falls while acquisition costs rise needs a channel-level contribution test before anyone proposes a spending cut. Sections 31–44 require private, bounded operations, source permissions, migration and recovery. Sections 45–62 require a single decision to survive discovery, repair, calculation, preparation, authorization, outcome and refresh. Sections 63–67 require research and the no-manual evaluation. Sections 68–75 require agreed metric definitions, adapters, lineage, minimum evidence, reduced precision when inputs degrade, learned attention and follow-through. Remembering preferred reports must never hide a new urgent risk. Section 76 is a possible future interface for other agents. Sections 77–83 prescribe reuse, privacy, rollback and validation for major changes. They do not authorize a new platform.

### [#30 · investigation and controls](https://github.com/eyeinthesky6/findet/issues/30)

| Boxes | Assessment | What would finish the requirement |
| --- | --- | --- |
| Body 1–2 | Partial. [Case library](../references/process-control-library.md) has cases and grouped OCP coverage. | Record each of the 73 indicator IDs as covered, partial, unsupported or inapplicable with a reason and source. Check provenance, reuse rights and Indian examples. Group headings do not establish all 73 decisions. |
| Body 3–4 | Research. [Package assessment](OSS-EVALUATION-RESULTS.md) supports deferral. | Distinguish dependency inspection from a scored experiment. Test Cardinal only on eligible traceable inputs. Compare PyOD and Splink with current anomaly and entity checks on held-out errors, benign matches, runtime and installation burden. Keep optional. |
| Body 5–6 | Partial. [Process checker](../scripts/checks/process_gaps.py) starts from payments or invoices. The [monthly supplier route](../scripts/finance_close.py#L50) expects a richer set. | One file must still return value. Trace actual service or delivery, explain coverage and show financial finding, weakness and missing proof separately in the report and inbox. |
| Body 7–8 | Partial. Focused tests include sparse payment, policy evidence, compensation and deduplication. | Run the full set of paired controls below with hidden routes. Count false positives, missed seeded issues, coverage and runtime. Keep originals, row locators, exact amounts, review and parity gates intact. |
| [Process addendum](https://github.com/eyeinthesky6/findet/issues/30#issuecomment-7540706061) 1–3 | Partial. [Discovery guidance](../playbooks/process-discovery.md) and [hypothesis planning](../scripts/propose_hypotheses.py) support the agent. | From unfamiliar records, identify the actual sequence, actors, terms, alternate paths and evidence quality. Run a relevant check against a discovered weakness without naming the module to the agent. |
| Addendum 4–6 | Design with partial storage and preparation. A–C block reliable continuity. | Keep a material gap visible even when amounts reconcile. Offer a proportionate control. Exercise SOP preparation where useful or requested, retain the decision and assess subsequent exposure against applicable accepted rules. |
| Addendum 7–8 | Tested slices / preserve. | Keep the single-file path, optional dependencies, exact arithmetic and review. Do not require event logs, a process platform or a long interview. |

**[Six mandatory continuity tests](https://github.com/eyeinthesky6/findet/issues/30#issuecomment-7540738090).** [Workspace recovery](../tests/test_workspace_memory.py), [case state](../tests/test_process_gaps_and_sqlite_state.py) and [operations](../tests/test_finance_operations.py) provide foundations. The [supplier checkpoint](https://github.com/eyeinthesky6/findet/issues/30#issuecomment-7613819088) proves a narrow follow-up.

1. Kill the host between a finding and the next question. Resume both in a new conversation from private state.
2. Open next month. Carry unresolved leads and the accepted control forward, skip unchanged testing, and avoid repeating settled questions. B is a blocker.
3. Vary one source hash, check version, mapping or policy at a time. Invalidate only affected conclusions. Correct or reopen with a recorded reason. C is a blocker.
4. Retry unchanged work, then include the same original item in adjacent exports. Count it once. Distinguish current, historical and cumulative exposure.
5. Use identical vendor IDs across two companies, interrupt a write, restore, and force a recheck. Confirm isolation and reproducible results.
6. Revoke workspace access or simulate a failed save. State what was unsaved. Preserve the option to inspect, correct, archive or remove company memory. Never imply persistence succeeded.

**Required negative controls.** Compare confirmed missing receipt with an absent export, sole actor with approved independent review, part and batch payments with duplicates, documented related supplier with unresolved ownership, service acceptance with physical receipt, conflicting primary and secondary sources, benign outlier with genuine discrepancy, and multiple flags with one exposure. Repeat bank-only and enriched. Keep an unmeasured loss unknown. Neither an unusual pattern nor an incomplete export establishes wrongdoing.

### [#33 · who chooses the investigation](https://github.com/eyeinthesky6/findet/issues/33)

| Boxes | Assessment | Next evidence |
| --- | --- | --- |
| 1–2, 9 | Partial. [Mapping changes](https://github.com/eyeinthesky6/findet/issues/33#issuecomment-7613958944) and [mapper](../scripts/map_table.py) preserve useful checks. | Inventory remaining routing, header and keyword assumptions by owner. Keep arithmetic, scope, date parsing and safety invariants. Show that semantic hints cannot decide a material mapping by themselves. |
| 3–5, 7 | Tested slices. [Portability cases](../tests/test_process_gaps_and_sqlite_state.py#L435) cover custom names, account roles, misleading fields and tab layouts. | Reorder tabs, rename turnover and invoice IDs, abbreviate parties and mix streams. Repeat with deceptively similar “Net Value” fields of different meaning. Remember confirmed definitions only for the correct company and version. |
| 6, 8, 10 | Partial / research. | Supply opaque files and a business question only. Score what the agent selects, how little context it loads and whether it stops at material ambiguity. Compare inference alone, validated guidance and optional schema matching before adding global aliases. |

### [#28 · professional and multi-business use](https://github.com/eyeinthesky6/findet/issues/28)

| Boxes | Assessment | Next evidence |
| --- | --- | --- |
| 1–2 | Partial / field. [Jurisdiction references](../references/jurisdiction-packs.md) and [tests](../tests/test_jurisdiction_packs.py) exist. | Audit remaining Indian and mobility defaults. Test each UK, UAE and US pack with the correct entity, registration, period, basis and local practitioner. Currency and head office cannot decide applicability. Verify professional listings and sources at use. |
| 3 | Tested slice / field. | Start with a free single bank file. Prove deeper steps with authorized evidence and no forced onboarding or paywall. |
| 4 | Design / field. | Run the combined mobility and non-mobility variants in the [scenario bank](DEPARTMENT-SCENARIOS.md#business-models). Validate allocations, intercompany balances, FX, settlements and eliminations before a group claim. |
| 5–6 | Field / partial. | Compare the same anonymized inputs, model, permissions, time and practitioner review. Measure incremental true findings, false alarms, citations, effort and repeat use. Keep the installed instructions short. |

The [professional discussion](https://github.com/eyeinthesky6/findet/issues/28#issuecomment-7489088128) supports local learning from reviewer corrections. Pricing, a hosted Easier version and automatic sharing are outside this milestone. A client file or trace must never become a public regression fixture by default.

### [#31 · release and independent use](https://github.com/eyeinthesky6/findet/issues/31)

This issue has no checklist boxes. It contains hard gates. Use the [update requirement](https://github.com/eyeinthesky6/findet/issues/31#issuecomment-7540841013), [earlier Windows evidence](https://github.com/eyeinthesky6/findet/issues/31#issuecomment-7613816985) and [package procedure](INSTALL-SKILL-PACKAGE.md).

- **Tested slices.** Main checks, MIT license, revision-specific packaging, linked documentation, checksum checks, offline/prerelease behaviour, local install, update, rollback and retained sample case. Recheck public claims on the exact release. Old dependency PR numbers are stale. The open PRs seen here were dependency updates #53–55.
- **Release proof.** One immutable stable release with compatibility, changelog, checksums and verifiable publisher provenance. Exercise native or invocation-time stable update, notify-only, pin and rollback. Test wrong signature/hash, offline, incompatible host, concurrent work, insufficient permission, failed self-check, interrupted migration and major-version approval. Keep the old working install intact on failure. Reopen cases, tasks, evidence, settings and controls and invalidate affected results only.
- **Host proof.** Clean Windows and macOS installation, first invocation, bundled example, update and reactivation inside the actual supported Codex and Claude Code hosts. Record unsupported combinations and a practical assisted path. Verify document support, source-specific export instructions, authorized mail/Drive/ERP access and denied-access fallback. No default daemon.
- **Field proof.** Two or three authorized Indian pilot organizations after paper testing, two consecutive periods for recurring work and the additional #32 CFO gate. No prepared schema or developer rescue. Measure prompts, time to value, manual corrections, unresolved questions, repeat use, disputes, reviewer effort and evidenced benefit. Verify private drill-down and a redacted accountant handoff.

Check that exactly one updater owns each install, the user understands update consent, and versions, prerequisites, third-party notices and links agree across the shipped files. Exercise a bundled sample with a copyable prompt and visible report location. Test document and image intake with a locally entered password. File metadata can prompt a question about provenance but cannot establish intent.

### [#52 · latest issue, 14 December](https://github.com/eyeinthesky6/findet/issues/52)

**Research only.** Keep the incumbent [extraction path](../scripts/extract_optional.py) as control. Freeze 20 non-sensitive documents covering digital, scanned, mixed, rotated, table-heavy, multi-column, locked, malformed and oversized examples. Compare existing extraction, LiteParse without OCR and LiteParse with Tesseract. Record page and amount accuracy, table cells, bounding boxes, false completeness, runtime, peak RAM, install size and added dependencies.

| Boxes | Pass conditions |
| --- | --- |
| 1–3 | Originals unchanged, no post-install document egress, stable file and page locators. |
| 4–5 | No silent missing pages. Password, malformed input, resource limits and timeouts produce recoverable errors. |
| 6–7 | Match digital baseline and materially improve a difficult class while preserving manifests and human review. |
| 8–9 | Pin versions and artifact hashes, exercise package and CI gates. If a hard gate fails, retain existing routing. |

### Other issues and suggestions

- [#29](https://github.com/eyeinthesky6/findet/issues/29) **Separate.** Boxes 1–5 cover Paperclip setup, roles, interface and harness comparison. 6–8 concern a real engineering task and independent review. 9–11 cover operation, backup, upgrades and incidents. 12–13 cover comparison and owner acceptance. [Freehand](https://github.com/eyeinthesky6/findet/issues/29#issuecomment-7516600045) is an optional experiment. None proves customer finance automation.
- [#47](https://github.com/eyeinthesky6/findet/issues/47) **Separate.** Explicit synthetic feedback delivery receipt. Exclude from customer demand and pilot counts.
- [#1](https://github.com/eyeinthesky6/findet/issues/1) **Closed, retain.** Preserve period, source, units, accounting and formula review. A shows a separate presentation failure. The [feedback proposal](https://github.com/eyeinthesky6/findet/issues/1#issuecomment-7489089066) needs private reviewer-selected examples and a baseline comparison before a learning claim.
- [#22](https://github.com/eyeinthesky6/findet/issues/22) **Closed.** The [owner decision](https://github.com/eyeinthesky6/findet/issues/22#issuecomment-7580519034) leaves local inference to the harness. A model download is not a product prerequisite.

## What needs research before expanding

The seven tracks in #32 section 63 have different costs. Run small comparisons before adopting new infrastructure. These findings do not need to delay the four repairs.

| Track | Decision and cheapest useful evidence |
| --- | --- |
| A · small teams | Which person can actually do the check, at what frequency and with which available records? Start with a one-person office and an owner plus operator. Have a practitioner challenge the control and a founder repeat it unaided. |
| B · existing tools | Can the customer's existing system carry an approval and recurring activity? Compare existing configuration against a local reminder and review. [ERPNext workflows](https://docs.frappe.io/erpnext/workflows) illustrate conditional transitions and roles. [Auto Repeat](https://docs.frappe.io/erpnext/auto-repeat) illustrates separate scheduling and deactivation. Check the actual customer's tools and permissions before changes. |
| C · data repair | Blind unfamiliar-schema test from #33 and the separate #52 document benchmark. Penalize confidently wrong mappings and dropped rows before speed. |
| D · operating drivers | Compare service, agency, commerce, marketplace and asset-heavy economics. Use a causal explanation only where the operational records support it. Test whether a competing explanation changes the recommendation. |
| E · autonomy | Ask users to explain what they approved, who receives data, limits, expiry and how to stop it. A procedure, a scheduled read, an external send and a payment are separate authorities. |
| F · local operations | Test sleep, restart, overlapping triggers, resource pressure, revoked rights, updates and recovery on actual target machines. Check the next run, receipt and automatic stop. |
| G · explanation | Use the four personas and outcomes in the scenario bank. Test the action each person takes unaided, including the correct choice to wait. |

For control design, separate the intended control, evidence it was put in place, and evidence it operated. The [GAO Green Book](https://www.gao.gov/greenbook) provides a useful example of this distinction in US federal administration. It is not an Indian SME requirement.

**Architecture choice.** Keeping today's prompts alone costs least and leaves A–D. A larger static bank improves recall but can teach the agent to ask irrelevant questions. A company-specific, evidence-led inquiry using existing questions and durable decisions directly addresses the missing follow-through. Test that approach first. Delegate complex approval routing to an existing system when multiple independent signers, enforced permissions, statutory records or an authoritative transaction ledger are required. Adding a separate workflow platform would bring licensing or hosting, migration, support and privacy costs. Reconsider only if measured failures persist after the existing paths have been tested.
