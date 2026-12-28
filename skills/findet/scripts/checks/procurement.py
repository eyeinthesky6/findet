"""Bid and award checks for evidence of possible procurement collusion."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from finmath import FinDataError, detect_prompt_injection_markers, make_check_result, make_citation, parse_date

_BID_STATUSES = {"qualified", "submitted", "withdrawn", "disqualified"}


def _field(row: dict[str, Any], key: str) -> str:
    return str(row.get(key) or "").strip()


def _lot(row: dict[str, Any]) -> tuple[str, str, str]:
    scope = (_field(row, "buyer_id"), _field(row, "tender_id"), _field(row, "lot_id"))
    if not all(scope[:2]):
        raise FinDataError("Procurement rows require buyer_id and tender_id.")
    return scope


def check_procurement_bids(
    bids: list[dict[str, Any]],
    *,
    awards: list[dict[str, Any]] | None = None,
    date_format: str = "%Y-%m-%d",
) -> dict[str, Any]:
    bids_by_lot: dict[tuple[str, str, str], dict[str, dict[str, Any]]] = defaultdict(dict)
    duplicate_lots: set[tuple[str, str, str]] = set()
    for row in bids:
        scope = _lot(row)
        bidder = _field(row, "bidder_id")
        if not bidder or _field(row, "bid_status").lower() not in _BID_STATUSES:
            raise FinDataError("Bid rows require bidder_id and a supported bid_status.")
        if bidder in bids_by_lot[scope]:
            duplicate_lots.add(scope)
        bids_by_lot[scope][bidder] = row

    findings: list[dict[str, Any]] = []
    lookalikes: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    sparse_lots = 0
    for scope, by_bidder in sorted(bids_by_lot.items()):
        if scope in duplicate_lots:
            continue
        if len(by_bidder) < 2:
            sparse_lots += 1
            continue
        for field, label in (("submission_account", "portal submission account"), ("submission_ip", "submission IP")):
            by_identity: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for bidder in sorted(by_bidder):
                row = by_bidder[bidder]
                identity = _field(row, field)
                if identity:
                    by_identity[identity].append(row)
            for rows in by_identity.values():
                if len(rows) < 2:
                    continue
                cited = [make_citation(row, f"Bid from {_field(row, 'bidder_id')} with the same {label}") for row in rows]
                agents = {_field(row, "approved_submission_agent_id") for row in rows}
                if len(agents) == 1 and "" not in agents and all(_field(row, "agent_approval_ref") for row in rows):
                    lookalikes.append({
                        "kind": "documented_common_bid_submission_agent", "tender_id": scope[1], "lot_id": scope[2],
                        "reason": "Each bidder records authorization for the same submitting agent.", "citations": cited,
                    })
                    continue
                findings.append({
                    "kind": "procurement_shared_submission_account" if field == "submission_account" else "procurement_shared_submission_ip",
                    "status": "unexplained_anomaly", "evidence_confidence": "medium" if field == "submission_account" else "low",
                    "buyer_id": scope[0], "tender_id": scope[1], "lot_id": scope[2],
                    "bidder_ids": [_field(row, "bidder_id") for row in rows],
                    "calculation": f"{len(rows)} distinct bidders on tender {scope[1]} used the same {label}.",
                    "citations": cited,
                    "alternative_explanations": ["Documented submission assistance, a shared network, or a common portal operator."],
                })

    award_by_lot: dict[tuple[str, str, str], dict[str, Any]] = {}
    duplicate_awards: set[tuple[str, str, str]] = set()
    for row in awards or []:
        scope = _lot(row)
        if scope in award_by_lot:
            duplicate_awards.add(scope)
        award_by_lot[scope] = row

    # Break at partial or noncompetitive awards instead of inferring a cycle across them.
    history: dict[tuple[str, str, str], list[tuple[date, tuple[str, str, str], dict[str, Any]]]] = defaultdict(list)
    for scope, row in award_by_lot.items():
        category = _field(row, "category_id")
        if not category or not _field(row, "winner_id"):
            raise FinDataError("Award rows require category_id and winner_id.")
        ordered = parse_date(row.get("award_date"), field_name="award_date", fmt=date_format)
        history[(scope[0], category, scope[2])].append((ordered, scope, row))

    incomplete_awards = 0
    for (buyer, category, lot_id), series in sorted(history.items()):
        series.sort(key=lambda item: (item[0], item[1]))
        date_counts: dict[date, int] = defaultdict(int)
        for ordered, _, _ in series:
            date_counts[ordered] += 1
        window: list[tuple[str, dict[str, Any], dict[str, dict[str, Any]]]] = []
        pool: frozenset[str] = frozenset()
        for ordered, scope, award in series:
            qualified = {
                bidder: bid for bidder, bid in bids_by_lot.get(scope, {}).items()
                if _field(bid, "bid_status").lower() == "qualified"
            }
            winner = _field(award, "winner_id")
            basis = _field(award, "award_basis").lower()
            if (scope in duplicate_lots or scope in duplicate_awards or winner not in qualified
                    or len(qualified) < 2 or date_counts[ordered] > 1 or not basis):
                incomplete_awards += 1
                window.clear()
                continue
            if basis != "competitive":
                if basis in {"framework_rotation", "scheduled_rotation"} and _field(award, "approval_ref"):
                    lookalikes.append({
                        "kind": "approved_procurement_rotation", "tender_id": scope[1],
                        "reason": "The award records a pre-authorized rotation basis.", "citations": [make_citation(award)],
                    })
                else:
                    incomplete_awards += 1
                window.clear()
                continue
            if pool != frozenset(qualified):
                pool = frozenset(qualified)
                window.clear()
            window.append((winner, award, qualified))
            cycle_length = len(pool)
            if len(window) < 2 * cycle_length:
                continue
            winners = [entry[0] for entry in window]
            if len(set(winners[:cycle_length])) == cycle_length and winners[:cycle_length] == winners[cycle_length:]:
                findings.append({
                    "kind": "procurement_repeated_award_rotation", "status": "unexplained_anomaly", "evidence_confidence": "medium",
                    "buyer_id": buyer, "category_id": category, "lot_id": lot_id, "bidder_ids": sorted(pool),
                    "tender_ids": [_field(award_row, "tender_id") for _, award_row, _ in window],
                    "calculation": f"The same {cycle_length} qualified bidders won in the same order over two consecutive cycles.",
                    "citations": [
                        citation for _, award_row, bidder_rows in window
                        for citation in [make_citation(award_row, "awarded bidder")]
                        + [make_citation(bidder_rows[bidder], "qualified bidder") for bidder in sorted(bidder_rows)]
                    ],
                    "alternative_explanations": ["Capacity constraints, seasonal costs, or a separately authorized procurement arrangement."],
                })
                window.clear()
            else:
                window.pop(0)

    for kind, count, detail in (
        ("procurement_duplicate_bid_scope", len(duplicate_lots), "Supply the final bid version per buyer, tender, lot and bidder."),
        ("procurement_missing_competitor_bids", sparse_lots, "Supply complete bid history including losing and withdrawn bids."),
        ("procurement_award_history_unresolved", incomplete_awards, "Supply unique award records, their order, award basis, and qualified competing bids."),
    ):
        if count:
            coverage.append({"kind": kind, "count": count, "detail": detail})
    if not awards:
        coverage.append({"kind": "procurement_awards_missing", "detail": "Supply award history to test for winner rotation."})
    if not any(_field(row, "submission_account") or _field(row, "submission_ip") for row in bids):
        coverage.append({"kind": "procurement_submission_logs_missing", "detail": "Supply portal submission accounts or IP logs, including losing bidders."})
    return make_check_result(
        check_name="procurement", parameters={"date_format": date_format},
        input_summary={"bids": len(bids), "awards": None if awards is None else len(awards)},
        findings=findings, lookalikes_filtered=lookalikes, coverage_limitations=coverage,
        untrusted_text_warnings=detect_prompt_injection_markers(bids + (awards or [])),
    )
