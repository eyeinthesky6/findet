# General leakage triage (broad or unspecified concern)

## Trigger
The user reports unexplained margin erosion, cash shortfall, or broad concern ("something feels off") without yet pointing to vendor payments, revenue, or a single process.

## Strategy (`ADR-002` — bound before deep scanning)
Do **not** dump or blindly scan every file in a shared drive. Spend one short pass bounding where leakage is plausible:
1. **Confirm period & scope:** Establish the review window, reporting currency, and which high-level summaries exist (bank statement summary, P&L / expense summary by vendor or account, AR/revenue summary).
2. **Identify material concentrations:** Check top cost categories, newly added high-spend vendors, unusual credit-note/refund ratios, and unmatched cash movements.
3. **Select a focused playbook:** Pivot as soon as evidence points to procurement/AP (`playbooks/vendor-payments.md`) or billing/AR (`playbooks/revenue-receivables.md`).

## Incomplete-evidence discipline
- Never issue an "all clear" when major sources (bank statements, vendor masters, delivery logs, or specific months) are absent.
- Use `scripts/verify_checks.py completeness --expected-start ... --expected-end ...` to surface missing calendar periods and missing operational proof explicitly.
- Record unverifiable areas as `insufficient_evidence` findings paired with the exact minimum document needed to test the hypothesis.

## Stopping rule
Stop at the first meaningful checkpoint once either:
- 1–5 concrete, evidence-backed leads emerge to deepen with the user, **or**
- Initial triage identifies which single domain playbook and additional records are required to proceed.
