# Execution plan and gates

## Phase 0 — Foundation (now)
Create charter, architecture, ADRs, evaluation plan and repository hygiene. No feature implementation. **Gate:** decisions and scope are documented.

## Phase 1 — OSS technical due diligence
Inspect candidate repositories' actual code, releases, dependencies, licenses, installation, maintenance, security, data handling and tests. Run comparable synthetic cases. **Gate:** explicit adopt/wrap/reject decision per tool with evidence; no premature fork.

## Phase 2 — Investigation skill and state
Implement minimal SKILL.md, intent interview, Case Brief, hypothesis plan, authorized evidence inventory, persistent journal, autonomous checkpoint and resume. **Gate:** one complete synthetic case can resume across agent sessions.

## Phase 3 — Narrow verification
Implement or wrap only necessary deterministic checks for vendor/payment and revenue cases. Preserve source provenance and legitimate alternatives. **Gate:** reproducible financial outputs and no invented source references.

## Phase 4 — Evaluation
Blind ground-truth testing on synthetic fraud, innocent lookalikes, incomplete/contradictory records, prompt injection and malformed files. Compare baseline LLM-only versus skill versus each engine. **Gate:** published results, false-positive analysis and failure review.

## Phase 5 — Private pilots
2–3 finance/CA/founder users; explicit authorization and data-processing disclosure; collect local outcome feedback. **Gate:** independent confirmation of meaningful discoveries, usability and privacy acceptability.

## Phase 6 — Expansion
Broader playbooks, optional local UI, additional formats, integrations, commercial packaging. Only evidence-backed priorities.

## Engineering rules
One owner per responsibility; no speculative adapters; minimal dependencies; small reversible changes; no source data in Git; lint/typecheck/build gates as applicable; smoke tests for MVP plus mandatory benchmark/evidence correctness checks for financial claims.
