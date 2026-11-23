# Architecture — V0 implemented

## Principle
Use the user's existing Claude Code/Codex agent for reasoning and tools. FinDet owns **investigation methodology and case state**. Specialist OSS engines are optional stateless analytical tools, not alternate orchestrators.

## Layers
1. **Agent skill:** concise entrypoint (`SKILL.md` + `agents/openai.yaml`); adaptive depth (quick check / pre-audit / deep forensic), one-command installer (`scripts/install_skill.py`).
2. **Case workspace (`scripts/case_manager.py`):** durable local Case Brief, evidence inventory with read-only SHA-256 hashes, hypothesis register, tool-run journal, findings with non-accusation enforcement, and local feedback.
3. **Playbooks (`playbooks/`):** demand-loaded investigative procedures (`vendor-payments.md`, `revenue-receivables.md`, `general-leakage-triage.md`).
4. **Intake & verification tools (`scripts/map_table.py`, `scripts/finmath.py`, `scripts/verify_checks.py`, `scripts/triage.py`, `scripts/checks/`):** Python 3.9+ stdlib CSV/XLSX table inspection and deterministic mapping, decimal-safe arithmetic, duplicate/near-duplicate detection, invoice-to-payment matching with bounded subset-sum, vendor/beneficiary checks, completeness/control checks, rate/quantity discrepancies, and finding consolidation.
5. **Reporting (`case_manager.py report`):** ranked evidence-backed leads, explicit uncertainty, coverage and missing-evidence map.

## Local case layout (implemented)
```text
~/<user-chosen-private-location>/findet-cases/<case-id>/
  CASE.md
  plan.md
  evidence-manifest.json
  hypotheses.json
  investigation-log.jsonl
  findings.json
  feedback.jsonl
  working/
  reports/
```
Case workspace must not default to the Git repository, shared folders or automatically synchronized directories. Original files remain in place; use references and hashes, never edit originals. Hashes establish integrity since capture, not original authenticity. Protect case files with OS access controls; evaluate encryption before sensitive real-world pilots.

## State ownership
FinDet's local case files are authoritative. Agent conversation memory is supplemental. Each resume reads case state, confirms accessible paths, and continues from pending work. Single writer for state updates; atomic writes or append-only logs; avoid multiple competing engine databases.

## Data privacy
No automatic outbound telemetry or uploads. Local files may be sent to cloud-model providers as part of normal agent operation; disclose this clearly. Minimize/redact extracts where possible. No network tool use without appropriate authorization. Treat PDF/CSV/document text as prompt-injection capable.

## Interruption policy
Default autonomous analysis until a meaningful checkpoint. Interrupt only for new permissions, unsafe action, missing essential business meaning, exhausted evidence, or the user's configured limits. Never fabricate results to satisfy checkpoint timing.

## Integration philosophy
Start with direct local CLI invocation and structured outputs; add MCP only if it materially reduces integration cost. Do not require external login, hosted database, custom UI, OAuth or connectors in V0.

## Future options (deferred)
Local UI, browser demo, SaaS, OAuth gateway/accounting integrations, encrypted storage, offline local-model inference, organization workflows.
