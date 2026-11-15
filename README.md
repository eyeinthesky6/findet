# FinDet — Financial Detective

**Follow the money. Find what doesn't add up.**

FinDet is an investigation-first, local-first AI skill for founders, finance professionals and auditors to investigate suspected financial leakage, suspicious transactions and control weaknesses using records they are authorized to access.

**Status:** Phase 0 — design and OSS evaluation. No detection engine is yet approved or validated.

## Product promise
1. Begin with the user's concern, not an indiscriminate data scan.
2. Ask a small set of essential initial questions and obtain explicit scope and file authorization.
3. Work autonomously across relevant evidence, testing both suspicious and innocent explanations.
4. Stop at a meaningful checkpoint with ranked, traceable findings, or explain why evidence is insufficient.
5. Let the user select one, several or all findings for deeper investigation.
6. Preserve the case locally for resumption, including questions, hypotheses, evidence, calculations, limitations and feedback.

A reconciled payment is not proof of a legitimate transaction. An anomaly is not proof of fraud.

## Initial distribution
Portable skill for Claude Code / Codex and compatible local agent harnesses. The user's own model account is used. No FinDet account or cloud service is required. Cloud-model providers may still receive content; local storage is not offline inference.

## Start here
- [Product charter](docs/PRODUCT.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Build order](docs/ROADMAP.md)
- [Decisions and alternatives](docs/DECISIONS.md)
- [OSS evaluation protocol](docs/OSS-EVALUATION.md)

No financial records, customer data, credentials or case files belong in this repository.
