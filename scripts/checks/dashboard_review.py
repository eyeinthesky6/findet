"""Review reported metrics against independently sourced figures for the same scope."""

from collections import defaultdict
from typing import Any

from finmath import FinDataError, amount_currency, make_check_result, make_citation, parse_date, parse_decimal
from jurisdictions import independent_record_sources


def check_dashboard_review(reported: list[dict[str, Any]], controls: list[dict[str, Any]]) -> dict[str, Any]:
    gaps: list[dict[str, Any]] = []
    metrics: list[dict[str, Any]] = []

    def gap(kind: str, detail: str, rows: list[dict[str, Any]]) -> None:
        gaps.append({"kind": kind, "detail": detail, "citations": [make_citation(row) for row in rows[:3]]})

    def index(rows: list[dict[str, Any]], label: str) -> dict[str, dict[str, Any]]:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            grouped[str(row.get("metric_key") or "").strip()].append(row)
        unique = {}
        for key, group in grouped.items():
            if key and len(group) == 1:
                unique[key] = group[0]
            else:
                gap("dashboard_metric_identity", f"Confirm one {label} row per metric key.", group)
        return unique

    report_index, control_index = index(reported, "report"), index(controls, "control")
    for key in sorted(report_index.keys() | control_index.keys()):
        report, control = report_index.get(key), control_index.get(key)
        if report is None or control is None:
            gap("dashboard_metric_missing", f"Supply the displayed metric and independent control for {key}.",
                [row for row in (report, control) if row is not None])
            continue
        sources = [report, control]
        if not independent_record_sources(report, control):
            gap("dashboard_independent_control_missing", f"Trace {key} to an independent system of record.", sources)
            continue
        basis, unit = (str(report.get(field) or "").strip() for field in ("basis", "unit"))
        if not basis or not unit or (basis, unit) != tuple(str(control.get(field) or "").strip() for field in ("basis", "unit")):
            gap("dashboard_metric_definition", f"Confirm the same calculation basis and unit for {key}.", sources)
            continue
        try:
            reported_through = parse_date(report.get("data_through"), "dashboard data through")
            control_through = parse_date(control.get("data_through"), "control data through")
            required_through = parse_date(control.get("required_through"), "confirmed coverage date")
            if any(tag != unit for row in sources if (tag := amount_currency(row.get("value")))):
                raise FinDataError("Metric value currency disagrees with its confirmed unit.")
            displayed = parse_decimal(report.get("value"), "dashboard value")
            expected = parse_decimal(control.get("value"), "control value")
        except FinDataError:
            gap("dashboard_metric_value_or_date", f"Confirm the value and data-through date for {key}.", sources)
            continue
        if reported_through < required_through or reported_through < control_through:
            cutoff = max(required_through, control_through).isoformat()
            gap("dashboard_metric_stale", f"Refresh {key} through {cutoff} before comparing values.", sources)
            status = "stale"
        elif reported_through > control_through or control_through < required_through:
            gap("dashboard_control_stale", f"Get the control for {key} through {reported_through.isoformat()}.", sources)
            status = "control_stale"
        elif displayed != expected:
            gap("dashboard_metric_mismatch", f"Trace the definition, filters and source rows for {key} before correcting the report.", sources)
            status = "differs"
        else:
            status = "agrees"
        metrics.append({"metric_key": key, "status": status, "basis": basis, "unit": unit,
                        "reported_through": reported_through.isoformat(), "control_through": control_through.isoformat(),
                        "required_through": required_through.isoformat(),
                        "reported_value": str(displayed), "control_value": str(expected),
                        "citations": [make_citation(row) for row in sources]})
    return make_check_result(
        check_name="dashboard-review", parameters={}, input_summary={"report_rows": len(reported), "control_rows": len(controls)},
        findings=[], lookalikes_filtered=[], coverage_limitations=gaps, untrusted_text_warnings=[], extra={"dashboard_metrics": metrics},
    )
