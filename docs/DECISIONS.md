# Architecture decisions and rejected alternatives

## ADR-001 — Skill-first, not SaaS-first
**Chosen:** Portable local agent skill. **Why:** Immediate access for users already on Claude/Codex; low infrastructure and onboarding friction.
**Deferred:** Polished hosted SaaS, desktop installer, hosted MCP. Revisit after demonstrated investigation quality and user demand.

## ADR-002 — Investigation-first, not scan-everything-first
**Chosen:** User concern → Case Brief → hypotheses → targeted evidence → autonomous analysis → findings checkpoint. **Why:** Lower noise, clearer value and limited sensitive data exposure.
**Alternative:** Universal blind financial scan. Retain as explicit general-review mode, not default.

## ADR-003 — Deterministic verification, LLM investigation
**Chosen:** LLM chooses investigative steps, interprets context and challenges hypotheses. Deterministic tools perform financial arithmetic and matching. Statistical classifiers are lead generators only.
**Rejected:** LLM-only arithmetic or universal fraud probability model.

## ADR-004 — Local-first case persistence
**Chosen:** Simple structured files and append-only journal before adding SQLite. **Why:** Inspectable, portable, resumable, minimal dependencies.
**Deferred:** Database server, cloud sync, shared multi-tenant state.

## ADR-005 — Reuse before build, but prove value
**Candidates:** ForensiQ, Reconify, LedgerLens, PyOD, existing financial statement skills. No tool is approved yet. Avoid duplicated parsers, owners, reconciliation logic and state managers.
**Rule:** Adopt only after license, security, accuracy, portability and benchmark review.

## ADR-006 — Privacy and consent
No automatic data uploads or telemetry; original evidence read-only. Model-provider data processing must be disclosed. Feedback export requires preview and affirmative approval.

## ADR-007 — Evaluation before feature expansion
Use synthetic accounting cases with known ground truth, benign lookalikes and incomplete evidence. Report precision, recall, top-five finding usefulness, false positives, source traceability, autonomy and state recovery.

## ADR-008 — Narrow validated claims, broad investigative literacy
The agent may reason about many leakage categories but only claim verified detection procedures for benchmarked domains. No fraud accusation or certification claim.

## Open decisions
License compatibility and quality of each candidate; exact skill distribution conventions; offline encryption; minimum supported file types; how to handle unreadable scanned documents; performance and context budgets; commercial distribution terms.
