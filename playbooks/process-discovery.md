# Process Discovery, Control Intelligence & CFO Continuity

Load this playbook on broad reviews (*"Tell me how my business is doing and what I should do"*, *"Check my finances"*), unfamiliar operating models, recurring exceptions, missing controls, or requests to review/improve business processes. Keep Simple mode by default: lead with what happened, why it matters, financial impact, and one clear next action.

---

## 1. Progressive Startup (Minimum Control Context First)

1. **Recall company continuity first:** If a workspace SQLite store (`findet_state.sqlite3`) exists, run:
   ```powershell
   python -B "<SKILL_DIR>/scripts/case_manager.py" control-context --store-dir "<workspace>" --company-id "<company_id>"
   ```
   Review active company profile, stale sources, open decisions, open Information Needs, and unresolved issues/control gaps before repeating work or asking the founder for a case ID.
2. **Start with whatever files exist:** Never demand a formal ERP event log or complete 100-question onboarding checklist. Infer legal entities, jurisdiction (`references/jurisdiction-packs.md`), business lines, revenue/cost drivers, and money flows from the first bank/ledger/invoice export.

---

## 2. Adaptive Process Discovery & Control Conformance Loop

1. **Reconstruct observed chains:** Run `verify_checks.py process-gaps` on whatever subset of `--payments`, `--invoices`, `--purchase-orders`, `--receipts`, `--approvals`, and `--compensating-controls` is available:
   ```powershell
   python -B "<SKILL_DIR>/scripts/verify_checks.py" process-gaps --payments "<working/payments.csv>" [--invoices ...] [--purchase-orders ...] [--receipts ...] [--approvals ...] [--compensating-controls ...] --case-dir "<dir>" --out "<dir>/working/process-gaps.json"
   ```
2. **Classify gaps honestly (never treat a missing file as a policy violation):**
   - `control_never_existed`: no approval/receipt policy configured and no compensating control.
   - `policy_not_followed`: recorded limit/date/approval rule violated (e.g., post-payment approval).
   - `no_independent_evidence_of_operation`: same actor approved and released payment, or missing independent delivery/service acceptance when receipts exist.
   - `evidence_incomplete`: supporting file not provided (`not_assessable`).
   - `compensating_control_recorded`: e.g., 5-person team with founder weekly bank review — record and respect rather than demanding multi-department SoD.
3. **Ask only one high-information question at a time** when material ambiguity blocks a decision (e.g., *"Who confirms a vendor actually finished the work before payment is released?"*). Record the answer as a management representation (`record-input`), not independent proof.
4. **Follow impact & avoid double counting:** Pursue financial discrepancy checks (`duplicates`, `match`, `vendors`, `forensics`, `controller`, `cfo-cashflow`) and deduplicate exposure per transaction/invoice.

---

## 3. Minimum Viable Truth & Simple/Guided/Advanced Rendering

- **Minimum Viable Truth:** Determine the smallest evidence needed for the active decision (e.g., bank + open AR/AP suffices for immediate liquidity even before full month-end close). Degrade claim precision automatically when inputs are stale or missing (`verified` / `derived` / `forecast` / `assumption` / `stale` / `unknown`).
- **Default Simple mode:** Present plain-English findings separated into (1) **Confirmed financial discrepancies**, (2) **Control & process weaknesses**, (3) **Evidence gaps / next smallest input**, and (4) **Prioritized decisions**. Expose formulas, SQLite lineage, and reconciliations in Guided/Advanced mode when requested.
- **Persist incrementally:** After each checkpoint, sync the case into SQLite continuity state:
  ```powershell
  python -B "<SKILL_DIR>/scripts/case_manager.py" state-sync --case-dir "<dir>" --store-dir "<workspace>" --company-id "<company_id>"
  ```
