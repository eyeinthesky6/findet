# Process Discovery, Control Intelligence & CFO Continuity

Load this playbook on broad reviews (*"Tell me how my business is doing and what I should do"*, *"Check my finances"*), unfamiliar operating models, recurring exceptions, missing controls, or requests to review/improve business processes. Keep Simple mode by default: lead with what happened, why it matters, financial impact, and one clear next action.

---

## 1. Progressive Startup & Agent-Led Discovery (Minimum Control Context First)

1. **Recall company continuity first:** If a workspace SQLite store (`findet_state.sqlite3`) exists, inspect `control-context`:
   ```powershell
   python -B "<SKILL_DIR>/scripts/case_manager.py" control-context --store-dir "<workspace>" --company-id "<company_id>"
   ```
   Review active company profile, goals, stale sources, open decisions, open Information Needs, and unresolved issues/control gaps before repeating work or asking the founder for a case ID.
2. **Inspect whatever files exist without guessing schemas via regexes:** Run `discover.py inspect`:
   ```powershell
   python -B "<SKILL_DIR>/scripts/discover.py" inspect --input "<folder_or_file>" --workspace-dir "<workspace>" --company-id "<company_id>"
   ```
   Read the returned headers and sample rows directly. **You (the agent)** determine:
   - legal entity, jurisdiction (`references/jurisdiction-packs.md`), business lines, and currency;
   - what economic role each file plays (bank statement, P&L/TB, AR/AP ageing, vendor bills, payroll, operational log);
   - which columns hold money amounts, dates, or summary footers, and whether `map_table.py map` (with a saved `profile_manager.py` preset) or `discover.py normalize` should clean a working copy in `working/`:
   ```powershell
   python -B "<SKILL_DIR>/scripts/discover.py" normalize --input "<src>" --workspace-dir "<workspace>" --company-id "<company_id>" --money-cols "<c1,c2>" --date-cols "<c3>" --drop-footer-labels "Grand Total,Total"
   ```
3. **Select and compose checks dynamically (or write a bounded read-only Python `Decimal` scan in `working/`):**
   - Route to whichever existing `verify_checks.py` commands (`bank-activity`, `duplicates`, `match`, `vendors`, `controller`, `cfo-cashflow`, `process-gaps`, `uk-audit`/`uae-audit`/`us-audit`) and `cfo_brief.py` fit the discovered files.
   - If a routine inspection or cross-file join isn't covered by an existing CLI command, write a small, disposable read-only Python script using `Decimal` inside `<workspace>/working/` (keeping originals read-only and citing exact `file:row` outputs).

---

## 2. Adaptive Process Discovery & Control Conformance Loop

For a confirmed single-entity close, give `case_manager.py init` the entity, period, currency and jurisdiction as `--scope-json`. Findings from scoped checks retain their own scope. The CFO brief uses matching control gaps and evidence requests from the same company workspace.

1. **Reconstruct observed chains:** Run `verify_checks.py process-gaps` on whatever subset of `--payments`, `--invoices`, `--purchase-orders`, `--receipts`, `--approvals`, and `--compensating-controls` is available:
   ```powershell
   python -B "<SKILL_DIR>/scripts/verify_checks.py" process-gaps --payments "<working/payments.csv>" [--invoices ...] [--purchase-orders ...] [--receipts ...] [--approvals ...] [--approval-evidence ...] [--compensating-controls ...] --case-dir "<dir>" --out "<dir>/working/process-gaps.json"
   ```
   Supply `--approval-evidence` only after confirming the policy and the log's coverage from authorized records. Map each assessment to the exact `payment_id` with original evidence locators. Use `policy_status=pre_payment_required` for a confirmed applicable rule, or `no_policy_confirmed` when an authoritative source confirms no policy applied. Set `approval_records_complete=true` only when the evidence covers the relevant source, transaction and dates.
2. **Classify gaps honestly (never treat a missing file as a policy violation):**
   - `control_never_existed`: an applicable source confirms the business had no such policy for the transaction.
   - `policy_not_followed`: a confirmed applicable rule and sufficient independent evidence establish a violation. An empty, unrelated or partial approval export leaves an evidence gap. A dated approval after payment is an observation until the applicable rule and full approval history support a breach.
   - `no_independent_evidence_of_operation`: same actor approved and released payment, or missing independent delivery/service acceptance when receipts exist.
   - `evidence_incomplete`: supporting file not provided (`not_assessable`).
   - `compensating_control_recorded`: e.g., 5-person team with founder weekly bank review — record and respect rather than demanding multi-department SoD.
3. **Ask only one high-information question at a time** when material ambiguity blocks a decision (e.g., *"Who confirms a vendor actually finished the work before payment is released?"*). Record the answer as a management representation (`record-input`), not independent proof.
4. **Follow impact & avoid double counting:** Pursue financial discrepancy checks (`duplicates`, `match`, `vendors`, `forensics`, `controller`, `cfo-cashflow`) and deduplicate exposure per transaction/invoice.

---

## Record a material process break

For services with an identified assigning role, map `assigned_by` on the payment and `accepted_by` on the supporting record. A dispatcher confirming their own assignment supplies no independent proof. For an existing authorized exception, map `exception_allowed` only after verifying the applicable rule, plus `exception_due`, `reviewed_on`, `reviewed_by` and `review_reference` from the exception log. Inspect the referenced evidence. Include a pending row when a review has not occurred. An overdue or incomplete review leaves the charge unsupported. Establish the population and log completeness before describing a breach. Consider the contract and payment authority separately.

Use existing findings, hypotheses and case tasks to keep distinct conclusions available for follow-up.

- **Money.** Record what is confirmed, what could be exposed, the sources and an alternative explanation. Reference the original finding once across linked processes. No measured loss and an unassessed loss mean different things.
- **Process.** Trace the actual steps and responsible roles. Compare them with the applicable policy or a clearly labelled proposed practice. Record where the process failed, what evidence was checked, confidence, why it matters and what remains unknown. A missing export alone cannot prove a bypass. Track a material weakness even when the payment reconciles.
- **Proposed fix.** Start with the simplest change that would improve the financial outcome. If an existing check already works, retain it. Use [company history](company-history.md) to record the recommendation and retrieve the owner's decision on a later review. If documentation would help, offer a short procedure. When requested, draft the steps, roles, proof, exceptions, review frequency, version and success measure. Leave unknown thresholds for the owner. Test what actually happened after adoption. Obtain separate authority before enabling automation.

## Draft and test a procedure

Start with the actual workflow. Trace a normal transaction and a failure or override from request to outcome. Record roles, elapsed time, systems, independent approvals and evidence locations. Distinguish what someone described from what records demonstrate. Where possible, measure the population, exception rate and value exposed. Never extrapolate a convenience sample.

Write the smallest useful proposed change. Keep the current rule, unknowns and owner decisions visible. Use roles and local references in place of personal details. A team member should be able to walk through the procedure and know when to stop. Include the accountable owner, who performs each step, who must be consulted on exceptions, and who needs the result.

For an evidence-backed draft, use the existing case and registered evidence IDs. Write one private JSON file directly in `working` with the following shape. Replace every example with this company's facts, explicit unknowns or clearly marked proposals.

```json
{
  "process": "Supplier payments",
  "version": "1",
  "owner": "Controller",
  "observed": "Register row 3 has different book and payment amounts.",
  "gap": "Possible partial settlement or missing credit.",
  "trigger": "Before approving a batch",
  "steps": [
    {
      "role": "Payables",
      "action": "Match invoice to acceptance and prior payments.",
      "proof": "the signed match and payment reference."
    },
    {
      "role": "Controller",
      "action": "Review exceptions before release.",
      "proof": "the dated decision."
    }
  ],
  "exception": "Pause unmatched lines and refer them to the Controller.",
  "approval": "Owner to confirm limits and alternate approver.",
  "normal_test": "Replay a matched line and inspect the retained proof.",
  "exception_test": "Replay a duplicate and verify the second release stops.",
  "measure": "Unmatched amount per batch. Baseline pending full export.",
  "review": "Controller to retest after the next two batches."
}
```

Run `finance_review.py draft-sop --case-dir <case> --file working/procedure.json --evidence <id> [<id> ...]`. Read the resulting text. Check every step against the evidence and confirm that the two tests describe distinct paths. A proposed test has no observed result until someone runs it. For a full review include the basename from `origin` in `review.deliverables`. Keep it private. Never send, activate or mark it approved on the strength of a draft.

Use `finance_review.py show --case-dir <case> --kind work` to recover versions. Record approval separately in company history. After adoption, inspect later transactions for bypass, rework, false stops and actual reduction in losses or delay. Reopen the design if the control costs more than the risk warrants.

## 3. Minimum Viable Truth & Simple/Guided/Advanced Rendering

- **Minimum Viable Truth:** Determine the smallest evidence needed for the active decision (e.g., bank + open AR/AP suffices for immediate liquidity even before full month-end close). Degrade claim precision automatically when inputs are stale or missing (`verified` / `derived` / `forecast` / `assumption` / `stale` / `unknown`).
- **Default Simple mode:** Present plain-English findings separated into (1) **Confirmed financial discrepancies**, (2) **Control & process weaknesses**, (3) **Evidence gaps / next smallest input**, and (4) **Prioritized decisions**. Expose formulas, SQLite lineage, and reconciliations in Guided/Advanced mode when requested.
- **Persist incrementally:** After each checkpoint, sync the case into SQLite continuity state:
  ```powershell
  python -B "<SKILL_DIR>/scripts/case_manager.py" state-sync --case-dir "<dir>" --store-dir "<workspace>" --company-id "<company_id>"
  ```
