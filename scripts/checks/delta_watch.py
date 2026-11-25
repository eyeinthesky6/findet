"""V1.6-D Month-over-Month Delta Watchlist (master & risk field change detector)."""

from __future__ import annotations

from typing import Any

from finmath import (
    FinDataError,
    detect_prompt_injection_markers,
    make_check_result,
    make_citation,
    normalize_name,
)

_DEFAULT_WATCH_COLS = ("bank_account", "ifsc", "msme_category", "status", "pan", "gstin", "salary", "credit_limit")


def check_delta_watchlist(
    current_rows: list[dict[str, Any]],
    prior_rows: list[dict[str, Any]],
    *,
    key_col: str = "",
    watch_cols: list[str] | None = None,
) -> dict[str, Any]:
    """Diff current vs prior month records to surface newly added entities and sensitive field changes."""
    if not current_rows and not prior_rows:
        raise FinDataError("Supply --current and --prior files for check-delta.")

    warnings = detect_prompt_injection_markers(current_rows + prior_rows)
    findings: list[dict[str, Any]] = []
    coverage: list[dict[str, Any]] = []
    cols = tuple(watch_cols) if watch_cols else _DEFAULT_WATCH_COLS

    def _row_key(r: dict[str, Any]) -> str:
        if key_col:
            return str(r.get(key_col) or "").strip().upper()
        for k in ("vendor_id", "employee_id", "customer_id", "account_code", "id"):
            if str(r.get(k) or "").strip():
                return str(r[k]).strip().upper()
        for k in ("vendor_name", "employee_name", "customer_name", "account_name", "name"):
            if str(r.get(k) or "").strip():
                return normalize_name(str(r[k]))
        return ""

    excluded_keys: set[str] = set()
    missing_key_count = 0
    prior_map: dict[str, dict[str, Any]] = {}
    cur_map: dict[str, dict[str, Any]] = {}
    for rows, index in ((prior_rows, prior_map), (current_rows, cur_map)):
        for row in rows:
            key = _row_key(row)
            if not key:
                missing_key_count += 1
            elif key in index:
                excluded_keys.add(key)
            else:
                index[key] = row
    if excluded_keys or missing_key_count:
        coverage.append({
            "kind": "delta_record_identity_incomplete",
            "detail": f"Excluded {len(excluded_keys)} duplicated key(s) and {missing_key_count} row(s) without a key.",
        })

    for k in sorted(cur_map.keys() - excluded_keys):
        crow = cur_map[k]
        if k not in prior_map:
            findings.append({
                "kind": "delta_new_master_record",
                "status": "unexplained_anomaly",
                "severity": "medium",
                "record_key": k,
                "calculation": f"New record '{k}' appeared in current period export (absent in prior period).",
                "innocent_alternatives": ["Approved new vendor, employee hire, or customer onboarding."],
                "citations": [make_citation(crow, f"new record {k}")],
            })
            continue
        prow = prior_map[k]
        changed: list[str] = []
        for col in cols:
            if col not in crow and col not in prow:
                continue
            old_v = str(prow.get(col) or "").strip()
            new_v = str(crow.get(col) or "").strip()
            if old_v != new_v:
                changed.append(f"{col}: '{old_v}' -> '{new_v}'")
        if changed:
            findings.append({
                "kind": "delta_sensitive_field_changed",
                "status": "corroborated_suspicion",
                "severity": "high" if any(c.startswith(("bank_account", "ifsc", "pan")) for c in changed) else "medium",
                "record_key": k,
                "changes": changed,
                "calculation": f"Record '{k}' changed sensitive field(s): {'; '.join(changed)}.",
                "innocent_alternatives": ["Approved vendor bank mandate update or annual MSME Udyam renewal."],
                "citations": [make_citation(prow, "prior"), make_citation(crow, "current")],
            })

    return make_check_result(
        check_name="check_delta",
        parameters={"key_col": key_col or "auto", "watch_cols": list(cols)},
        input_summary={"current_rows": len(current_rows), "prior_rows": len(prior_rows)},
        findings=findings,
        lookalikes_filtered=[],
        coverage_limitations=coverage,
        untrusted_text_warnings=warnings,
    )
