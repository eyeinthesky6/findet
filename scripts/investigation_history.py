"""Read-only, case-local view of investigation receipts. Never grants department sign-off."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import finance_review
from case_manager import CaseError, _read_jsonl, investigation_binding, moved_case_file
from finance_close import TAX_COUNTRIES, WORKSTREAMS
from finance_handoff import _freshness, _read
from finmath import ENGINE_TAG, FinDataError, sha256_file
from incidents import active_finding

Row = dict[str, Any]
_ERRORS = (CaseError, FinDataError, OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError)


def _match(command: str, fields: set[str]) -> list[str]:
    """A shared executable can check different records, e.g. a budget or marketplace settlements."""
    return [name for name, spec in WORKSTREAMS.items() if spec.command == command
            and (set(spec.required) <= fields or (name == "payroll" and "payroll_register" in fields))
            and (spec.required or fields.intersection(spec.optional))]


def _output(case: Path, row: Row) -> bool:
    out = row["outputs"]
    path = moved_case_file(case, out["out_file"])
    return (path.is_relative_to(case) and path.resolve() == path and path.is_file()
            and path.stat().st_nlink == 1 and sha256_file(path) == out["out_sha256"])


def _native(row: Row, case: Path, binding: str, sources: dict[str, Row], stale: set[str]) -> Row:
    command = row["action"].removeprefix("verify_")
    names = _match(command, set(row.get("input_fields", [])))
    item: Row = {"check": command, "workstreams": names, "at": row["timestamp"], "state": "unverified"}
    inputs = row.get("inputs", [])
    if row.get("case_binding") != binding or row.get("tool") != "verify_checks.py " + command:
        item["workstreams"] = []
        return item
    if not inputs:
        return item
    versions = row.get("input_sha256", [])
    if len(versions) != len(inputs):
        return item
    changed = []
    ids = []
    for path, digest in zip(inputs, versions, strict=True):
        source = sources.get(path)
        if not source or not digest:
            return item
        eid = source["evidence_id"]
        ids.append(eid)
        if eid in stale or source["sha256"] != digest:
            changed.append(eid)
    item["evidence_ids"] = ids
    out = row["outputs"]
    if changed:
        item.update(state="recheck_sources", affected=changed)
    elif row.get("engine") != ENGINE_TAG:
        item["state"] = "recheck_version"
    elif not out.get("out_file") or not _output(case, row):
        item["state"] = "recheck_output"
    elif out.get("scope_state") == "blocked":
        item["state"] = "blocked"
    else:
        counts = [out[k] for k in ("findings_count", "coverage_limitations_count", "untrusted_text_warnings_count")]
        if all(type(n) is int and n >= 0 for n in counts):
            item.update(state="follow_up" if any(counts) else "checked", findings=counts[0], limitations=counts[1])
    if item["state"] in {"checked", "follow_up", "blocked"}:
        item["receipt"] = moved_case_file(case, out["out_file"]).relative_to(case).as_posix()
        item["sha256"] = out["out_sha256"]
    return item


def _calculation(row: Row, case: Path, evidence: dict[str, Row], stale: set[str]) -> Row:
    links = row.get("evidence_hashes", {})
    item: Row = {"at": row["timestamp"], "state": "unverified", "evidence_ids": list(links)}
    item["question"] = row.get("owner_question", {}).get("question", "")[:240]
    if not links or set(row["evidence_ids"]) != set(links):
        return item
    changed = [key for key, digest in links.items() if key in stale or evidence.get(key, {}).get("sha256") != digest]
    if changed:
        item.update(state="recheck_sources", affected=changed)
    elif row.get("engine") != ENGINE_TAG:
        item["state"] = "recheck_version"
    elif not _output(case, row):
        item["state"] = "recheck_output"
    else:
        item["state"] = "calculated"
    return item


def _history(case: Path, manifest: Row, cache: dict[Path, str], brief: bool) -> Row:
    meta = manifest["case_meta"]
    binding = investigation_binding(manifest)
    records = _read_jsonl(finance_review._local(case, case / "investigation-log.jsonl"))
    evidence = {e["evidence_id"]: e for e in manifest["evidence"] if not e.get("superseded_by")}
    sources = {e["resolved_path"]: e for e in evidence.values()}
    stale = set(_freshness(manifest, case, cache))
    for e in manifest["evidence"]:
        if e.get("superseded_by"):
            sources.setdefault(e["resolved_path"], e)
    superseded = {e["evidence_id"] for e in manifest["evidence"] if e.get("superseded_by")}
    updates: dict[str, str] = {}
    native: list[Row] = []
    calculations: list[Row] = []
    seen: set[tuple[Any, ...]] = set()
    errors = 0
    now = datetime.now(timezone.utc)
    for row in reversed(records):
        try:
            action = row.get("action", "")
            if action == "add_evidence" and not native and not calculations and row.get("evidence_id") in evidence:
                updates.setdefault(row["evidence_id"], row.get("change", "registered"))
            key: tuple[Any, ...]
            if action.startswith("verify_"):
                key = (action, tuple(row.get("input_fields", [])), tuple(row.get("inputs", [])))
            elif action == "analysis" and row.get("tool") == "quick_answer.py":
                key = (action, row["outputs"]["out_file"])
            else:
                continue
            if key in seen:
                continue
            seen.add(key)
            if datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")) > now:
                raise ValueError("Future investigation date.")
            if action == "analysis":
                calculations.append(_calculation(row, case, evidence, stale))
            else:
                native.append(_native(row, case, binding, sources, stale | superseded))
        except _ERRORS:
            errors += 1
    tried = {name for item in native for name in item["workstreams"]}
    country = (meta.get("review_scope") or {}).get("jurisdiction")
    absent = [name for name in WORKSTREAMS if name not in tried and TAX_COUNTRIES.get(name, country) == country]
    validated = [item for item in [*native, *calculations] if item["state"] in {"checked", "follow_up", "calculated"}]
    linked = {eid for item in validated for eid in item.get("evidence_ids", [])}
    unused = sorted(set(evidence) - linked)
    if not native and not calculations:
        updates.clear()
    if brief:
        for item in [*native, *calculations]:
            for field in ("evidence_ids", "affected"):
                if field in item and len(item[field]) > 5:
                    item[field + "_count"] = len(item[field])
                    item[field] = item[field][:5]
        for item in native:
            item.pop("receipt", None)
            item.pop("sha256", None)
        for item in calculations:
            item.pop("question", None)
    pending = [item for item in [*native, *calculations] if item["state"] not in {"checked", "calculated"}]
    pending.sort(key=lambda item: item["state"] == "follow_up")
    stream = [e for row in records if isinstance(row, dict) for e in row.get("review_events", [])]
    leads, _, _ = finance_review.project(stream, manifest)
    outstanding = {
        "leads": [key for key, lead in leads.items() if lead["status"] not in finance_review.CLOSED or stale.intersection(lead.get("evidence", []))],
        "hypotheses": [h["id"] for h in _read(case / "hypotheses.json", case)["hypotheses"] if h["status"] == "open"],
        "findings": [f["id"] for f in _read(case / "findings.json", case)["findings"] if active_finding(f)],
        "tasks": [t["id"] for t in _read(case / "tasks.json", case)["tasks"] if t["status"] != "done"],
    }
    return {"status": "partial" if errors else "available", "unreadable_entries": errors,
            "checks": native[:5] if brief else native, "check_count": len(native),
            "calculations": calculations[:3] if brief else calculations, "calculation_count": len(calculations),
            "changed_or_unavailable": sorted(stale)[:5] if brief else sorted(stale), "changed_count": len(stale),
            "without_verified_use": unused[:5] if brief else unused, "without_verified_use_count": len(unused),
            "updates_since_last_check": dict(list(updates.items())[:5]) if brief else updates,
            "update_count": len(updates),
            "no_recorded_check": absent, "needs_review": pending[:5] if brief else pending,
            "needs_review_count": len(pending),
            "open": {k: v[:5] for k, v in outstanding.items()} if brief else outstanding,
            "open_counts": {k: len(v) for k, v in outstanding.items()},
            "limit": "Individual checks and calculations only. Confirm scope, applicability and open leads before relying on results."}


def investigations(case: Path, *, brief: bool, cache: dict[Path, str] | None = None) -> Row:
    try:
        return _history(case, _read(case / "evidence-manifest.json", case), cache if cache is not None else {}, brief)
    except _ERRORS:
        return {"status": "unavailable", "next": "Check case records and the investigation journal before relying on history."}
