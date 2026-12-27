# ADR-009 — Self-contained skill before specialist engines

Current packaging is defined by the [skill-first recovery](ROADMAP.md). One skill includes reusable verification, memory and recovery helpers. The portable subset for hosts without helpers excludes all scripts.

**Status:** Accepted, 2026-11-15

## Decision
Build and validate the FinDet investigative workflow first. V0 installs as a small portable skill with demand-loaded playbooks and lightweight verification scripts, without automatically installing or downloading external forensic tools. The host Claude/Codex agent handles reasoning and authorized file inspection. Local case files preserve state.

## Why
Avoid forcing users to approve opaque dependencies or additional logins. Avoid duplicated parsers, case managers, databases and adapters. Establish whether the investigation methodology adds value before introducing tools.

## External OSS
Study ForensiQ, Reconify, LedgerLens and PyOD for tested algorithms, patterns and interfaces. Reimplement simple generic techniques independently where appropriate; do not copy code or bundled assets without license review and attribution. Add an external dependency only when measured benefit exceeds complexity, with explicit user consent.

## Sequence
1. Skill + first vendor-payment playbook + durable case state.
2. Blind synthetic end-to-end case using existing agent file tools.
3. Minimal deterministic helpers for checks that fail reproducibility.
4. Compare specialist OSS only for demonstrated gaps.
5. Private pilot, feedback and measured expansion.

## Non-goals
No automatic downloads, MCP server, web app, hosted case store, universal parser, fraud classifier or unattended external communications in V0.
