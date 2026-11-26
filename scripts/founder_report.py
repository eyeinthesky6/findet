"""Render the case's incident overview and an anonymized map of related issues."""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal
from typing import Any

from checks.asset_continuity import ACTIONS, CRITICAL_PAYABLE
from checks.operational_review import RULES
from finmath import fmt_report_amount
from incidents import CONTINUITY_IMPACTS, LINK_LABELS, PROMOTED_KINDS, active_finding, incident_key

OVERVIEW_START = "<!-- findet:founder-overview -->"
OVERVIEW_END = "<!-- findet:end-founder-overview -->"
DEFAULT_QUEUE_LIMIT = 5
STATUS_LABELS = {
    "verified_discrepancy": "Verified discrepancy",
    "corroborated_suspicion": "Corroborated concern",
    "unexplained_anomaly": "Unexplained anomaly",
    "insufficient_evidence": "Needs evidence",
}
INFERRED_LABELS = {
    "entity_convergence": "Possible shared counterparty",
    "actor_control_bypass_patterns": "Possible recurring approval or control role",
}


def _workflow(finding: dict[str, Any]) -> tuple[str, str]:
    if finding.get("incident"):
        return finding["incident"]["function"], finding["incident"]["flow"]
    kind = str(finding.get("check_kind") or "")
    family = str(finding.get("check_family") or "")
    if family == "payroll" or any(word in kind for word in ("payroll", "employee", "fnf")):
        return "Payroll", "Payroll payouts"
    if family in {"register", "ar-close"} or kind.startswith(("register_", "customer_receipt_", "ar_")):
        return "Sales", "Receivables"
    if family == "procurement" or kind.startswith("procurement_"):
        return "Procurement", "Controls"
    if "inventory" in kind or "delivery_proof" in kind:
        return "Operations", "Controls"
    if family in {"vendors", "duplicates", "match", "invoice-forensics", "discrepancies"} or any(
        word in kind for word in ("vendor", "beneficiary", "overbilling", "overpayment")
    ):
        return "Procurement", "Payables"
    if family in {"controller", "gst-itc", "tax-crossfile", "statutory-audit", "treasury-audit", "cfo-cashflow"}:
        return "Finance", "Controls"
    return "Unassigned", "Controls"


def _priority(finding: dict[str, Any], focus_finding: str) -> tuple[str, bool, bool, int, str]:
    decision = finding.get("decision", {})
    return (
        decision.get("due_date") or "9999-12-31", finding["id"] != focus_finding,
        not bool(decision.get("continuity_impact")), finding.get("rank", 999), finding["id"],
    )


def _next_evidence(finding: dict[str, Any]) -> str:
    kind = finding.get("check_kind", "")
    if not finding.get("decision") and not finding.get("missing_evidence"):
        return ""
    if kind in RULES:
        return RULES[kind].evidence
    if kind in ACTIONS:
        return ACTIONS[kind][2]
    return ""


def _incident_groups(findings: list[dict[str, Any]], focus_finding: str = "") -> list[list[dict[str, Any]]]:
    buckets = defaultdict(list)
    for finding in sorted(findings, key=lambda item: _priority(item, focus_finding)):
        if not active_finding(finding) or finding.get("coverage_gap") or finding.get("check_kind") in PROMOTED_KINDS:
            continue
        incident = finding.get("incident")
        key = incident_key(incident) if incident else ("", "", finding["id"])
        buckets[key].append(finding)
    return list(buckets.values())


def _connection_lines(groups: list[list[dict[str, Any]]], correlations: dict[str, Any]) -> list[str]:
    issue_by_finding = {f["id"]: number for number, group in enumerate(groups, 1) for f in group}
    buckets: dict[tuple[str, str, str], set[int]] = defaultdict(set)
    for number, group in enumerate(groups, 1):
        for finding in group:
            for connection in finding.get("connections", []):
                scope = finding["incident"]["entity_id"]
                buckets[scope, connection["link_basis"], connection["link_ref"]].add(number)

    patterns: set[tuple[str, tuple[int, ...]]] = {
        (LINK_LABELS[basis], tuple(sorted(numbers)))
        for (_, basis, _), numbers in buckets.items() if len(numbers) > 1
    }
    for kind, signal_ids in recorded_connections(correlations):
        linked_by_scope: dict[str, set[int]] = defaultdict(set)
        for fid in signal_ids:
            issue_number = issue_by_finding.get(fid)
            if issue_number is not None:
                scope = groups[issue_number - 1][0].get("incident", {}).get("entity_id", "")
                linked_by_scope[scope].add(issue_number)
        if len(set(linked_by_scope) - {""}) <= 1:
            linked = set().union(*linked_by_scope.values())
            if len(linked) > 1:
                patterns.add((INFERRED_LABELS[kind], tuple(sorted(linked))))
        else:
            for scope, linked in linked_by_scope.items():
                if scope and len(linked) > 1:
                    patterns.add((INFERRED_LABELS[kind], tuple(sorted(linked))))
    if not patterns:
        return []

    def priority(pattern: tuple[str, tuple[int, ...]]) -> tuple[bool, int, tuple[int, ...], str]:
        label, numbers = pattern
        functions = {_workflow(groups[number - 1][0])[0] for number in numbers}
        return (len(functions) < 2, numbers[0], numbers, label)

    lines = [
        "### Connected issues",
        "",
        "Check who could approve each step, whether duties were shared or covered by policy, and whether independent records support coordinated action. Intent remains undetermined.",
        "",
        "```mermaid",
        "flowchart LR",
    ]
    nodes = []
    descriptions = []
    for pattern_id, (label, numbers) in enumerate(sorted(patterns, key=priority)[:4], 1):
        lines.append(f'    P{pattern_id}["{label}"]')
        for number in numbers[:5]:
            if number not in nodes:
                nodes.append(number)
                function, flow = _workflow(groups[number - 1][0])
                lines.append(f'    I{number}["Issue {number} · {function} · {flow}"]')
            lines.append(f"    P{pattern_id} --- I{number}")
        shown = ", ".join(str(number) for number in numbers[:5])
        descriptions.append(f"- {label} · Issues {shown}" + (f" and {len(numbers) - 5} more." if len(numbers) > 5 else "."))
    lines.extend(["```", "", *descriptions])
    if len(patterns) > 4:
        lines.append(f"- {len(patterns) - 4} more connection patterns are recorded in the case.")
    return lines


def recorded_connections(correlations: dict[str, Any]) -> set[tuple[str, tuple[str, ...]]]:
    connections = set()
    for kind in INFERRED_LABELS:
        groups = correlations.get(kind, [])
        groups = [*groups, *(group for group in correlations.get("previous_connections", []) if group.get("kind") == kind)]
        for group in groups:
            signal_ids = tuple(sorted(set(group.get("finding_ids", []))))
            if len(signal_ids) > 1:
                connections.add((kind, signal_ids))
    return connections


def render_founder_overview(
    findings: list[dict[str, Any]], correlations: dict[str, Any], *,
    limit: int = DEFAULT_QUEUE_LIMIT, focus_finding: str = "",
) -> str:
    groups = _incident_groups(findings, focus_finding)
    lines = [OVERVIEW_START, "## Founder queue", ""]
    if not groups:
        lines.append("There are no open incidents in the reviewed records. Coverage and source integrity are recorded below.")
    else:
        signals = sum(map(len, groups))
        noun = "incident" if len(groups) == 1 else "incidents"
        signal_noun = "finding" if signals == 1 else "findings"
        counts = f"**{len(groups)} open {noun} from {signals} {signal_noun}.**"
        if len(groups) > limit:
            visible_noun = "incident" if limit == 1 else "incidents"
            counts += f" Showing {limit} {visible_noun} here. Full evidence follows below."
        lines.extend([counts, ""])
        if len(groups) > limit:
            counts_by_workflow: dict[tuple[str, str], int] = defaultdict(int)
            for group in groups:
                counts_by_workflow[_workflow(group[0])] += 1
            lines.append("Open by workflow · " + " · ".join(
                f"{function} / {flow} ({count})" for (function, flow), count in sorted(counts_by_workflow.items())
            ))
            lines.append("")
        workflows: dict[tuple[str, str], list[tuple[int, list[dict[str, Any]]]]] = defaultdict(list)
        for number, group in enumerate(groups[:limit], 1):
            workflows[_workflow(group[0])].append((number, group))
        for (function, flow), items in workflows.items():
            lines.extend([f"### {function} · {flow}", ""])
            for number, group in items:
                lead = group[0]
                rule = RULES.get(lead.get("check_kind", ""))
                kind = str(lead.get("check_kind") or "")
                action = ACTIONS.get(kind)
                title = rule.title if rule else action[0] if action else (
                    kind.replace("_", " ").capitalize()
                    if re.fullmatch(r"[a-z][a-z0-9_]*", kind) else "Review issue"
                )
                status = next(
                    label for key, label in STATUS_LABELS.items() if any(f["status"] == key for f in group)
                )
                also = sorted({_workflow(f)[0] for f in group} - {function})
                decision = lead.get("decision", {})
                remaining = list(dict.fromkeys(evidence for f in group if (evidence := _next_evidence(f))))
                lead_status = STATUS_LABELS[lead["status"]]
                if kind == CRITICAL_PAYABLE and decision.get("continuity_impact"):
                    lead_status = "Settlement to confirm"
                text = f"- **Issue {number} · {title}.** {lead_status}."
                if STATUS_LABELS[lead["status"]] != status:
                    text += f" Related finding · {status.lower()}."
                if decision.get("due_date") and (rule or action):
                    text += f" Act by {decision['due_date']}. {rule.owner_role if rule else action[1] if action else ''}."
                if decision.get("continuity_impact") in CONTINUITY_IMPACTS:
                    text += f" {CONTINUITY_IMPACTS[decision['continuity_impact']]}."
                    if decision.get("open_balance"):
                        currency = decision["currency"]
                        balance = fmt_report_amount(Decimal(decision["open_balance"]), currency, grouped=True)
                        text += f" Open balance {currency} {balance} as of {decision['as_of']}."
                if also:
                    text += f" Also involves {', '.join(also)}."
                amounts: dict[str, Decimal] = {}
                for signal in group:
                    if signal.get("financial_impact") is not None and signal.get("currency"):
                        amount = Decimal(str(signal["financial_impact"]))
                        currency = signal["currency"]
                        amounts[currency] = max(amount, amounts.get(currency, amount), key=lambda n: (abs(n), n))
                if amounts:
                    text += " Largest flagged amount · " + ", ".join(
                        f"{currency} {fmt_report_amount(amount, currency, grouped=True)}"
                        for currency, amount in sorted(amounts.items())
                    ) + "."
                if remaining:
                    text += f" {remaining[0]}"
                    if len(remaining) > 1:
                        text += f" See the evidence record for {len(remaining) - 1} more follow-ups."
                elif any(f.get("missing_evidence") for f in group):
                    text += " See the evidence record for the next check."
                refs = ", ".join(finding["id"] for finding in group if re.fullmatch(r"F-\d+", finding["id"]))
                if refs:
                    text += f" ({refs})"
                lines.append(text)
            lines.append("")
    lines.extend(_connection_lines(groups, correlations))
    lines.extend(["", OVERVIEW_END])
    return "\n".join(lines)


def incident_numbers(findings: list[dict[str, Any]], *, focus_finding: str = "") -> dict[str, int]:
    return {f["id"]: number for number, group in enumerate(_incident_groups(findings, focus_finding), 1) for f in group}
