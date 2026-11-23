# FinDet — Financial Detective

**Follow the money. Find what doesn't add up.**

FinDet is an investigation-first, local-first AI skill for founders, finance professionals and auditors to investigate suspected financial leakage, suspicious transactions and control weaknesses using records they are authorized to access.

**Status:** V0 MVP implemented and validated on blinded synthetic benchmarks (complete P2P, incomplete evidence, revenue leakage). No external OSS engines bundled.

## Product promise
1. Begin with the user's concern, not an indiscriminate data scan.
2. Ask a small set of essential initial questions and obtain explicit scope and file authorization.
3. Work autonomously across relevant evidence, testing both suspicious and innocent explanations.
4. Stop at a meaningful checkpoint with ranked, traceable findings, or explain why evidence is insufficient.
5. Let the user select one, several or all findings for deeper investigation.
6. Preserve the case locally for resumption, including questions, hypotheses, evidence, calculations, limitations and feedback.

A reconciled payment is not proof of a legitimate transaction. An anomaly is not proof of fraud.

## Skill installation (Claude Code & Codex)
FinDet requires **Python 3.9+** only (standard library — zero `pip` installs, no accounts, no telemetry).

- **Claude Code:** Copy or symlink this repository directory as `~/.claude/skills/findet` (or `<workspace>/.claude/skills/findet`), keeping `SKILL.md`, `agents/`, `playbooks/`, and `scripts/` together.
- **OpenAI Codex:** Copy or symlink this repository directory as `~/.agents/skills/findet` (or `<workspace>/.agents/skills/findet`). `agents/openai.yaml` provides Codex skill metadata.

**Privacy & cloud-model disclosure:** Original evidence files remain untouched and read-only on disk, and FinDet stores case workspaces outside Git and cloud-synced folders with zero outbound telemetry. When used inside a cloud-hosted Claude or Codex session, excerpts you authorize the agent to inspect may still be transmitted to your configured model provider.

## CLI quickstart

```powershell
# 1. Initialize a private case workspace outside any Git or synced folder
python scripts/case_manager.py init --case-dir C:\private\findet-cases\case-01 `
  --case-id CASE-01 --title "AP Review" --concern "Suspected duplicate billing" `
  --period "2026-01..2026-06" --business "Wholesale" --objective "Verify AP leads" `
  --authorized-root C:\private\client-exports --cloud-disclosure-acked

# 2. Register read-only authorized files & run deterministic checks
python scripts/case_manager.py add-evidence --case-dir C:\private\findet-cases\case-01 `
  --file C:\private\client-exports\invoices.csv --source-owner AP --period 2026-01..06 --independence internal_accounting
python scripts/verify_checks.py duplicates --input C:\private\client-exports\invoices.csv --case-dir C:\private\findet-cases\case-01

# 3. Resume across sessions or generate report
python scripts/case_manager.py resume --case-dir C:\private\findet-cases\case-01 --json
python scripts/case_manager.py report --case-dir C:\private\findet-cases\case-01

# 4. Run smoke tests and blinded synthetic evaluation
python -m unittest discover -s tests -v
python eval/run_blind_eval.py --seed 20261123
```

## Documentation
- [Skill entrypoint](SKILL.md)
- [Product charter](docs/PRODUCT.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Build order & gates](docs/ROADMAP.md)
- [Decisions & ADR-010](docs/DECISIONS.md)
- [Self-contained skill ADR-009](docs/ADR-009-SELF-CONTAINED-SKILL.md)
- [Blind evaluation results](docs/EVALUATION-RESULTS.md)
- [OSS evaluation results](docs/OSS-EVALUATION-RESULTS.md)
- [OSS evaluation protocol](docs/OSS-EVALUATION.md)
- Playbooks: [vendor payments](playbooks/vendor-payments.md), [revenue & receivables](playbooks/revenue-receivables.md), [general triage](playbooks/general-leakage-triage.md)

No financial records, customer data, credentials or case files belong in this repository.
