"""Scoped incident references shared by checks, triage and the case report."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from finmath import FinDataError, fmt_report_amount, parse_decimal

FUNCTIONS = ("Procurement", "Payroll", "Sales", "Marketing", "Operations", "Finance", "Unassigned")
FLOWS = ("Payables", "Receivables", "Payroll payouts", "Controls")
PROMOTED_KINDS = {"multi_signal_entity_convergence", "repeat_actor_control_bypass"}
INCIDENT_FIELDS = ("entity_id", "incident_type", "incident_id")
LINK_LABELS = {
    "shared_approval": "Shared approval record",
    "shared_control": "Shared approval or control role",
    "shared_counterparty": "Shared counterparty",
    "shared_payout_destination": "Shared payout destination",
}
CONTINUITY_IMPACTS = {
    "service_suspension": "Service could be suspended",
    "asset_access": "Access to the asset could be interrupted",
    "supply_hold": "A supplier could hold deliveries",
    "coverage_lapse": "Coverage could lapse",
    "site_access": "Access to the premises could be interrupted",
}


def incident_key(record: dict[str, Any]) -> tuple[str, str, str]:
    return (
        str(record.get("entity_id") or "").strip(),
        str(record.get("incident_type") or "").strip(),
        str(record.get("incident_id") or "").strip(),
    )


def incident_reference(record: dict[str, Any]) -> dict[str, str]:
    key = incident_key(record)
    function = str(record.get("function") or "").strip()
    flow = str(record.get("flow") or "").strip()
    if not all(key) or function not in FUNCTIONS or flow not in FLOWS:
        raise FinDataError("Incident requires entity_id, incident_type, incident_id, and a supported function and flow.")
    return {**dict(zip(INCIDENT_FIELDS, key)), "function": function, "flow": flow}


def active_finding(finding: dict[str, Any]) -> bool:
    kind = finding.get("check_kind")
    answered = finding.get("coverage_gap") and finding.get("status") == "insufficient_evidence" and (
        (kind == "opening_cash_balance_missing" and finding.get("balance_evidence"))
        or (kind == "bank_payments_missing" and finding.get("payroll_evidence"))
        or (kind in {"profitability_pool_unallocated", "profitability_allocation_unconfirmed"} and finding.get("allocation_evidence"))
    )
    # A finding that the owner has reviewed, or that carries a decision, stays open even when a later run no longer reports it.
    superseded = finding.get("not_reported_since") and not finding.get("feedback_outcome") and not finding.get("decision")
    return finding.get("feedback_outcome") != "dismissed" and not finding.get("resolution") and not answered and not superseded


def decision_reference(record: dict[str, Any]) -> dict[str, str]:
    if not isinstance(record, dict):
        raise FinDataError("A decision must be an object.")
    owner = str(record.get("owner_role") or "").strip()
    if not owner or "\n" in owner or "\r" in owner:
        raise FinDataError("A decision requires a single reviewer role.")
    normalized = {"owner_role": owner}
    for field in ("as_of", "due_date"):
        if field == "due_date" and not record.get(field):
            continue
        try:
            normalized[field] = date.fromisoformat(str(record.get(field) or "")).isoformat()
        except ValueError as exc:
            raise FinDataError(f"Decision {field} must be an ISO date.") from exc
    impact = str(record.get("continuity_impact") or "")
    if impact:
        if impact not in CONTINUITY_IMPACTS:
            raise FinDataError("Unknown operating impact.")
        normalized["continuity_impact"] = impact
        if record.get("open_balance") is not None:
            balance = parse_decimal(record["open_balance"], "open_balance")
            currency = str(record.get("currency") or "").strip().upper()
            if balance <= 0 or len(currency) != 3 or not currency.isascii() or not currency.isalpha():
                raise FinDataError("Operating payment context needs a positive open balance and valid currency.")
            normalized["open_balance"] = fmt_report_amount(balance, currency)
            normalized["currency"] = currency
    return normalized


def operational_review_key(record: dict[str, Any]) -> tuple[str, str, str, str]:
    return (*incident_key(record["incident"]), record["check_kind"])


def evidence_source_index(evidence: list[dict[str, Any]]) -> dict[str, set[Path]]:
    index: dict[str, set[Path]] = {}
    for item in evidence:
        path = Path(item["resolved_path"])
        for alias in (path.as_posix(), path.name, f"{path.parent.name}/{path.name}"):
            index.setdefault(alias.casefold(), set()).add(path)
    return index


def has_independent_operational_sources(sources: set[tuple[str, str]]) -> bool:
    owners = {owner.strip().casefold() for owner, label in sources if owner.strip() and label != "unverified"}
    return len(owners) >= 2 and any(owner.strip() and label == "independent_operational" for owner, label in sources)


def connection_reference(record: dict[str, Any]) -> dict[str, str]:
    basis = str(record.get("link_basis") or "").strip()
    reference = str(record.get("link_ref") or "").strip()
    if basis not in LINK_LABELS or not reference:
        raise FinDataError("An incident connection requires a supported link_basis and a verified link_ref.")
    return {"link_basis": basis, "link_ref": reference}


def bind_incident_links(findings: list[dict[str, Any]], links: list[dict[str, Any]]) -> None:
    """Bind legacy detector signals through an independently reconciled source-row index."""
    by_locator: dict[tuple[str, str, int], dict[str, str]] = {}
    connections: dict[tuple[str, str, int], list[dict[str, str]]] = {}
    for link in links:
        kind = str(link.get("check_kind") or "").strip()
        file = str(link.get("citation_file") or "").strip()
        row = str(link.get("citation_row") or "").strip()
        if not kind or not file or not row.isascii() or not row.isdecimal() or int(row) < 1:
            raise FinDataError("Incident links require check_kind, citation_file and a positive citation_row.")
        locator = (kind, file, int(row))
        reference = incident_reference(link)
        if locator in by_locator and by_locator[locator] != reference:
            raise FinDataError("Conflicting incident links for the same check and source row.")
        by_locator[locator] = reference
        if link.get("link_basis") or link.get("link_ref"):
            connection = connection_reference(link)
            connections.setdefault(locator, []).append(connection)

    for finding in findings:
        matches = []
        finding_connections: list[dict[str, str]] = []
        for citation in finding.get("citations", []):
            row = str(citation.get("row") or "")
            if row.isascii() and row.isdecimal():
                locator = (finding.get("check_kind", ""), citation["file"], int(row))
                match = by_locator.get(locator)
                if match and match not in matches:
                    matches.append(match)
                for connection in connections.get(locator, []):
                    if connection not in finding_connections:
                        finding_connections.append(connection)
        if finding.get("incident"):
            if any(reference != finding["incident"] for reference in matches):
                raise FinDataError("Source-row incident link conflicts with the detector's incident reference.")
        elif len(matches) == 1:
            finding["incident"] = matches[0]
        elif len(matches) > 1:
            raise FinDataError("A finding points to conflicting incident references.")
        if matches:
            finding["connections"] = finding_connections
