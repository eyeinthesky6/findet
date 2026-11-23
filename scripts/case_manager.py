#!/usr/bin/env python3
"""Authoritative local case-state manager for FinDet investigations.

Manages the single-owner case workspace outside Git and cloud-synced folders:
  CASE.md, plan.md, evidence-manifest.json, hypotheses.json,
  investigation-log.jsonl, findings.json, feedback.jsonl, working/, reports/

Uses Python 3.9+ standard library only, UTF-8 I/O, atomic state updates,
Decimal-safe impact aggregation, and read-only SHA-256 verification of sources.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from finmath import (
    ENGINE_TAG,
    VALID_CONFIDENCE,
    VALID_FINDING_STATUS,
    parse_decimal,
    sha256_file,
)

SCHEMA_VERSION = "1.0"
VALID_INDEPENDENCE = (
    "independent_operational",
    "independent_financial",
    "internal_accounting",
    "unverified",
)
VALID_HYPOTHESIS_STATUS = (
    "open",
    "supported",
    "weakened",
    "refuted",
    "insufficient_evidence",
)
VALID_FEEDBACK_OUTCOMES = ("confirmed", "dismissed", "unresolved", "unknown")

_SYNCED_DIR_NAMES = {
    "onedrive",
    "dropbox",
    "google drive",
    "googledrive",
    "iclouddrive",
    "icloud drive",
    "box",
    "box sync",
}

_ACCUSATORY_RE = re.compile(
    r"\b("
    r"fraudsters?|"
    r"criminal\s+intent|"
    r"guilty\s+of\s+fraud|"
    r"embezzl(?:e|ed|ing|ement)|"
    r"stole(?:\s+funds)?|"
    r"committed\s+fraud|"
    r"thief|thieves|"
    r"perpetrators?"
    r")\b",
    re.IGNORECASE,
)


class CaseError(ValueError):
    """Domain or validation error raised by case_manager."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_json(path: Path, payload: Any) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False, default=_json_default) + "\n"
    _atomic_write_text(path, text)


def _read_json(path: Path) -> Any:
    if not path.exists():
        raise CaseError(f"Missing required case state file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise CaseError(f"Corrupted JSON in {path}: {exc}") from exc


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = dict(record)
    entry.setdefault("timestamp", _utc_now())
    line = json.dumps(entry, ensure_ascii=False, default=_json_default) + "\n"
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for idx, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        try:
            records.append(json.loads(stripped, parse_float=Decimal))
        except json.JSONDecodeError as exc:
            raise CaseError(f"Corrupted JSONL line {idx} in {path}: {exc}") from exc
    return records


def _check_safe_case_dir(case_dir: Path, allow_non_private: bool = False) -> list[str]:
    """Ensure case_dir is not inside a Git repo or cloud-synced folder unless overridden."""
    resolved = case_dir.resolve()
    warnings: list[str] = []
    for ancestor in (resolved, *resolved.parents):
        if (ancestor / ".git").exists():
            msg = f"Case directory '{resolved}' is inside a Git repository ('{ancestor}')."
            if not allow_non_private:
                raise CaseError(
                    msg + " Choose a private location outside Git or pass --allow-non-private-dir."
                )
            warnings.append(msg + " Overridden via --allow-non-private-dir.")
            break

    for part in resolved.parts:
        low = part.strip().lower()
        if low in _SYNCED_DIR_NAMES or low.startswith("onedrive - "):
            msg = f"Case directory '{resolved}' appears to be inside a cloud-synced folder ('{part}')."
            if not allow_non_private:
                raise CaseError(
                    msg + " Choose an unsynced local directory or pass --allow-non-private-dir."
                )
            warnings.append(msg + " Overridden via --allow-non-private-dir.")
            break
    return warnings


def _check_non_accusatory(text: str, field_name: str) -> None:
    match = _ACCUSATORY_RE.search(text or "")
    if match:
        raise CaseError(
            f"Disallowed accusatory phrasing '{match.group(0)}' in {field_name}. "
            "Describe observable record facts and evidence statuses without accusing individuals."
        )


def _normalize_path_for_prefix(path: Path) -> Path:
    resolved = path.resolve()
    if os.name == "nt":
        return Path(os.path.normcase(str(resolved)))
    return resolved


def _is_within_roots(file_path: Path, authorized_roots: list[str]) -> bool:
    norm_file = _normalize_path_for_prefix(file_path)
    for root in authorized_roots:
        norm_root = _normalize_path_for_prefix(Path(root))
        if norm_file.is_relative_to(norm_root):
            return True
    return False


def _count_rows(path: Path) -> int | None:
    suffix = path.suffix.lower()
    try:
        if suffix == ".csv":
            with open(path, "r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.reader(handle)
                count = sum(1 for _ in reader)
            return max(0, count - 1)
        if suffix in {".jsonl", ".ndjson"}:
            with open(path, "r", encoding="utf-8-sig") as handle:
                return sum(1 for line in handle if line.strip())
        if suffix == ".json":
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, list):
                return len(data)
    except Exception:
        return None
    return None


def _parse_impact(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return parse_decimal(value, field_name="financial_impact")
    except (TypeError, ValueError) as exc:
        raise CaseError(str(exc)) from exc


def _render_case_md(meta: dict[str, Any]) -> str:
    roots_md = "\n".join(f"- `{r}`" for r in meta["authorized_roots"])
    questions = meta.get("open_questions") or ["Confirm additional operational records if initial leads require deepening."]
    questions_md = "\n".join(f"- {q}" for q in questions)
    disclosure_note = (
        "Acknowledged by user at initialization."
        if meta.get("cloud_disclosure_acked")
        else "Disclosed in Case Brief (explicit acknowledgment pending)."
    )
    return (
        f"# Case Brief — {meta['title']} (`{meta['case_id']}`)\n\n"
        f"- **Created (UTC):** {meta['created_at']}\n"
        f"- **Business / Process:** {meta['business']}\n"
        f"- **Period in Scope:** {meta['period']}\n"
        f"- **Cloud-Model Processing Disclosure:** {disclosure_note} "
        "Local evidence stays read-only on disk with zero FinDet telemetry, though cloud-hosted LLM sessions may transmit inspected excerpts to the user's configured model provider.\n\n"
        "## Stated Concern (Unverified Hypothesis Until Tested)\n"
        f"{meta['concern']}\n\n"
        "## Investigation Objective\n"
        f"{meta['objective']}\n\n"
        "## Initial User Observations\n"
        f"{meta.get('observations') or 'None recorded beyond stated concern.'}\n\n"
        "## Authorized Local Source Roots (Read-Only)\n"
        f"{roots_md}\n\n"
        "## Initial Open Questions\n"
        f"{questions_md}\n"
    )


def _render_plan_md(case_id: str, hypotheses: list[dict[str, Any]]) -> str:
    lines = [
        f"# Investigation Plan — `{case_id}`",
        "",
        "FinDet prioritizes independent operational proof over self-consistent accounting entries.",
        "",
        "## Hypotheses & Innocent Alternatives",
    ]
    if not hypotheses:
        lines.append("_No hypotheses recorded yet._")
    else:
        for hyp in hypotheses:
            alts = "; ".join(hyp.get("alternative_explanations", []))
            reqs = "; ".join(hyp.get("required_evidence", []))
            playbook = hyp.get("playbook") or "unspecified"
            lines.extend(
                [
                    f"### {hyp['id']} [{hyp['status']}] (playbook: `{playbook}`)",
                    f"- **Hypothesis:** {hyp['statement']}",
                    f"- **Legitimate alternatives:** {alts}",
                    f"- **Required evidence:** {reqs}",
                ]
            )
            if hyp.get("notes"):
                lines.append(f"- **Notes:** {hyp['notes']}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _ensure_case_exists(case_dir: Path) -> None:
    required = ("evidence-manifest.json", "hypotheses.json", "findings.json")
    for fname in required:
        if not (case_dir / fname).exists():
            raise CaseError(f"Case directory '{case_dir}' is not initialized (missing {fname}).")


def append_journal_entry(case_dir: Path, record: dict[str, Any]) -> None:
    """Validate case directory and append a structured entry to investigation-log.jsonl."""
    _ensure_case_exists(case_dir)
    _append_jsonl(case_dir / "investigation-log.jsonl", record)


def cmd_init(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    warnings = _check_safe_case_dir(case_dir, allow_non_private=args.allow_non_private_dir)
    if (case_dir / "evidence-manifest.json").exists():
        raise CaseError(
            f"Case already exists at '{case_dir}'. Use 'resume' or choose a new case directory."
        )

    authorized_roots = [str(Path(r).expanduser().resolve()) for r in args.authorized_root]
    now = _utc_now()
    case_dir.mkdir(parents=True, exist_ok=True)
    (case_dir / "working").mkdir(exist_ok=True)
    (case_dir / "reports").mkdir(exist_ok=True)

    meta = {
        "schema_version": SCHEMA_VERSION,
        "case_id": args.case_id,
        "title": args.title,
        "concern": args.concern,
        "period": args.period,
        "business": args.business,
        "objective": args.objective,
        "observations": args.observations or "",
        "open_questions": args.open_question or [],
        "authorized_roots": authorized_roots,
        "cloud_disclosure_acked": bool(args.cloud_disclosure_acked),
        "allow_non_private_dir": bool(args.allow_non_private_dir),
        "created_at": now,
    }

    _atomic_write_text(case_dir / "CASE.md", _render_case_md(meta))
    _atomic_write_text(case_dir / "plan.md", _render_plan_md(args.case_id, []))
    _atomic_write_json(
        case_dir / "evidence-manifest.json",
        {
            "schema_version": SCHEMA_VERSION,
            "case_id": args.case_id,
            "case_meta": meta,
            "authorized_roots": authorized_roots,
            "evidence": [],
        },
    )
    _atomic_write_json(
        case_dir / "hypotheses.json",
        {"schema_version": SCHEMA_VERSION, "case_id": args.case_id, "hypotheses": []},
    )
    _atomic_write_json(
        case_dir / "findings.json",
        {"schema_version": SCHEMA_VERSION, "case_id": args.case_id, "findings": []},
    )
    if not (case_dir / "feedback.jsonl").exists():
        _atomic_write_text(case_dir / "feedback.jsonl", "")

    _append_jsonl(
        case_dir / "investigation-log.jsonl",
        {
            "action": "init",
            "case_id": args.case_id,
            "summary": f"Initialized case '{args.title}' covering period {args.period}.",
            "authorized_roots": authorized_roots,
            "warnings": warnings,
        },
    )
    return {
        "status": "initialized",
        "case_dir": str(case_dir.resolve()),
        "case_id": args.case_id,
        "authorized_roots": authorized_roots,
        "warnings": warnings,
    }


def cmd_add_evidence(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    manifest = _read_json(case_dir / "evidence-manifest.json")

    target = Path(args.file).expanduser()
    if not target.exists() or not target.is_file():
        raise CaseError(f"Evidence file does not exist or is not a file: {target}")
    resolved = target.resolve()

    roots: list[str] = manifest.get("authorized_roots", [])
    if not _is_within_roots(resolved, roots):
        if not args.authorize_root:
            raise CaseError(
                f"Unauthorized path '{resolved}'. It is outside authorized_roots={roots}. "
                "Obtain user permission and pass --authorize-root."
            )
        new_root = str(resolved.parent)
        roots.append(new_root)
        manifest["authorized_roots"] = roots
        _append_jsonl(
            case_dir / "investigation-log.jsonl",
            {
                "action": "authorize_root",
                "root": new_root,
                "summary": f"Authorized additional root '{new_root}' for {resolved.name}.",
            },
        )

    sha256 = sha256_file(resolved)
    stat = resolved.stat()
    row_count = _count_rows(resolved)
    now = _utc_now()

    evidence_list: list[dict[str, Any]] = manifest.get("evidence", [])
    existing = next((e for e in evidence_list if e.get("resolved_path") == str(resolved)), None)
    ev_id = args.evidence_id or (existing["evidence_id"] if existing else f"EV-{len(evidence_list) + 1:03d}")

    entry = {
        "evidence_id": ev_id,
        "filename": resolved.name,
        "resolved_path": str(resolved),
        "sha256": sha256,
        "size_bytes": stat.st_size,
        "mtime_utc": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "row_count": row_count,
        "source_owner": args.source_owner,
        "period": args.period,
        "independence": args.independence,
        "description": args.description or "",
        "coverage_gaps": args.coverage_gaps or "",
        "registered_at": existing["registered_at"] if existing else now,
        "updated_at": now,
    }

    if existing is not None:
        idx = evidence_list.index(existing)
        evidence_list[idx] = entry
    else:
        evidence_list.append(entry)

    manifest["evidence"] = evidence_list
    _atomic_write_json(case_dir / "evidence-manifest.json", manifest)
    _append_jsonl(
        case_dir / "investigation-log.jsonl",
        {
            "action": "add_evidence",
            "evidence_id": ev_id,
            "path": str(resolved),
            "sha256": sha256,
            "independence": args.independence,
            "summary": f"Registered read-only evidence {ev_id} ({resolved.name}, rows={row_count}).",
        },
    )
    return entry


def cmd_add_hypothesis(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    hyp_data = _read_json(case_dir / "hypotheses.json")
    hypotheses: list[dict[str, Any]] = hyp_data.get("hypotheses", [])

    now = _utc_now()
    existing = next((h for h in hypotheses if h.get("id") == args.id), None)
    entry = {
        "id": args.id,
        "statement": args.statement,
        "alternative_explanations": list(args.alternative),
        "required_evidence": list(args.required_evidence),
        "playbook": args.playbook or "",
        "status": args.status,
        "notes": args.notes or "",
        "created_at": existing["created_at"] if existing else now,
        "updated_at": now,
    }
    if existing is not None:
        hypotheses[hypotheses.index(existing)] = entry
        action = "update_hypothesis"
    else:
        hypotheses.append(entry)
        action = "add_hypothesis"

    hyp_data["hypotheses"] = hypotheses
    _atomic_write_json(case_dir / "hypotheses.json", hyp_data)
    _atomic_write_text(case_dir / "plan.md", _render_plan_md(hyp_data["case_id"], hypotheses))
    _append_jsonl(
        case_dir / "investigation-log.jsonl",
        {
            "action": action,
            "hypothesis_id": args.id,
            "status": args.status,
            "summary": f"{action} {args.id}: {args.statement}",
        },
    )
    return entry


def cmd_log(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    record: dict[str, Any] = {
        "action": args.action,
        "summary": args.summary,
    }
    if args.tool:
        record["tool"] = args.tool
    if args.inputs_json:
        record["inputs"] = json.loads(args.inputs_json, parse_float=Decimal)
    if args.outputs_json:
        record["outputs"] = json.loads(args.outputs_json, parse_float=Decimal)
    _append_jsonl(case_dir / "investigation-log.jsonl", record)
    return record


def _validate_finding_payload(raw: dict[str, Any]) -> dict[str, Any]:
    fid = str(raw.get("id") or "").strip()
    title = str(raw.get("title") or "").strip()
    status = str(raw.get("status") or "").strip()
    confidence = str(raw.get("evidence_confidence") or raw.get("confidence") or "").strip()
    summary = str(raw.get("summary") or "").strip()
    if not fid or not title or not summary:
        raise CaseError("Finding requires non-empty id, title, and summary.")
    if status not in VALID_FINDING_STATUS:
        raise CaseError(f"Invalid finding status '{status}'. Must be one of {VALID_FINDING_STATUS}.")
    if confidence not in VALID_CONFIDENCE:
        raise CaseError(f"Invalid evidence_confidence '{confidence}'. Must be one of {VALID_CONFIDENCE}.")

    _check_non_accusatory(title, "finding title")
    _check_non_accusatory(summary, "finding summary")

    citations = raw.get("citations") or []
    if not isinstance(citations, list):
        raise CaseError("citations must be a JSON array.")
    if status != "insufficient_evidence" and len(citations) == 0:
        raise CaseError(f"Finding '{fid}' ({status}) requires at least one source citation.")
    for idx, cit in enumerate(citations):
        if not isinstance(cit, dict) or not str(cit.get("file") or "").strip():
            raise CaseError(f"Finding '{fid}' citation[{idx}] must be an object with non-empty 'file'.")

    alternatives = raw.get("alternative_explanations") or []
    if not isinstance(alternatives, list) or len(alternatives) == 0:
        raise CaseError(f"Finding '{fid}' requires at least one legitimate alternative_explanation.")
    for alt in alternatives:
        _check_non_accusatory(str(alt), "alternative_explanations")

    impact_dec = _parse_impact(raw.get("financial_impact"))
    currency = str(raw.get("currency") or "").strip()
    if impact_dec is not None and not currency:
        raise CaseError(f"Finding '{fid}' specifies financial_impact without currency.")

    rank_raw = raw.get("rank", 999)
    try:
        rank = int(rank_raw)
    except (TypeError, ValueError) as exc:
        raise CaseError(f"Invalid rank: {rank_raw!r}") from exc

    return {
        "id": fid,
        "rank": rank,
        "title": title,
        "status": status,
        "evidence_confidence": confidence,
        "financial_impact": str(impact_dec) if impact_dec is not None else None,
        "currency": currency or None,
        "summary": summary,
        "citations": citations,
        "calculations": raw.get("calculations") or [],
        "alternative_explanations": [str(a) for a in alternatives],
        "missing_evidence": [str(m) for m in (raw.get("missing_evidence") or [])],
        "hypothesis_ids": [str(h) for h in (raw.get("hypothesis_ids") or [])],
        "playbook": str(raw.get("playbook") or ""),
    }


def upsert_finding_record(case_dir: Path, raw_payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and atomically persist a single finding into findings.json and the journal."""
    _ensure_case_exists(case_dir)
    validated = _validate_finding_payload(raw_payload)
    findings_doc = _read_json(case_dir / "findings.json")
    findings: list[dict[str, Any]] = findings_doc.get("findings", [])

    now = _utc_now()
    existing = next((f for f in findings if f.get("id") == validated["id"]), None)
    validated["created_at"] = existing["created_at"] if existing else now
    validated["updated_at"] = now

    if existing is not None:
        findings[findings.index(existing)] = validated
    else:
        findings.append(validated)

    findings.sort(key=lambda f: (f.get("rank", 999), f.get("id", "")))
    findings_doc["findings"] = findings
    _atomic_write_json(case_dir / "findings.json", findings_doc)
    _append_jsonl(
        case_dir / "investigation-log.jsonl",
        {
            "action": "upsert_finding",
            "finding_id": validated["id"],
            "status": validated["status"],
            "evidence_confidence": validated["evidence_confidence"],
            "summary": f"Recorded finding {validated['id']} ({validated['status']}): {validated['title']}",
        },
    )
    return validated


def cmd_upsert_finding(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)

    if args.json_file:
        raw = json.loads(Path(args.json_file).read_text(encoding="utf-8"), parse_float=Decimal)
        if not isinstance(raw, dict):
            raise CaseError("--json-file must contain a single finding JSON object.")
    else:
        raw = {
            "id": args.id,
            "rank": args.rank,
            "title": args.title,
            "status": args.status,
            "evidence_confidence": args.confidence,
            "financial_impact": args.impact,
            "currency": args.currency,
            "summary": args.summary,
            "citations": json.loads(args.citations_json or "[]", parse_float=Decimal),
            "calculations": json.loads(args.calculations_json or "[]", parse_float=Decimal),
            "alternative_explanations": json.loads(args.alternatives_json or "[]", parse_float=Decimal),
            "missing_evidence": json.loads(args.missing_evidence_json or "[]", parse_float=Decimal),
            "hypothesis_ids": json.loads(args.hypothesis_ids_json or "[]", parse_float=Decimal),
            "playbook": args.playbook or "",
        }

    return upsert_finding_record(case_dir, raw)


def _verify_evidence_integrity(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for ev in manifest.get("evidence", []):
        path = Path(ev["resolved_path"])
        if not path.exists():
            integrity = "missing"
            live_hash = None
        else:
            live_hash = sha256_file(path)
            integrity = "ok" if live_hash == ev["sha256"] else "modified_since_intake"
        results.append(
            {
                "evidence_id": ev["evidence_id"],
                "filename": ev["filename"],
                "resolved_path": ev["resolved_path"],
                "independence": ev["independence"],
                "period": ev["period"],
                "recorded_sha256": ev["sha256"],
                "live_sha256": live_hash,
                "integrity": integrity,
                "coverage_gaps": ev.get("coverage_gaps", ""),
            }
        )
    return results


def cmd_resume(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    if not (case_dir / "CASE.md").exists():
        raise CaseError(f"Missing CASE.md in '{case_dir}'.")

    manifest = _read_json(case_dir / "evidence-manifest.json")
    hyp_doc = _read_json(case_dir / "hypotheses.json")
    find_doc = _read_json(case_dir / "findings.json")
    journal = _read_jsonl(case_dir / "investigation-log.jsonl")
    feedback = _read_jsonl(case_dir / "feedback.jsonl")

    integrity_rows = _verify_evidence_integrity(manifest)
    alerts = [r for r in integrity_rows if r["integrity"] != "ok"]

    hypotheses = hyp_doc.get("hypotheses", [])
    findings = find_doc.get("findings", [])
    hyp_counts: dict[str, int] = {}
    for h in hypotheses:
        hyp_counts[h["status"]] = hyp_counts.get(h["status"], 0) + 1

    finding_counts: dict[str, int] = {}
    for f in findings:
        finding_counts[f["status"]] = finding_counts.get(f["status"], 0) + 1

    payload = {
        "case_id": manifest["case_id"],
        "case_dir": str(case_dir.resolve()),
        "title": manifest.get("case_meta", {}).get("title", ""),
        "period": manifest.get("case_meta", {}).get("period", ""),
        "authorized_roots": manifest.get("authorized_roots", []),
        "evidence_count": len(integrity_rows),
        "integrity_ok_count": sum(1 for r in integrity_rows if r["integrity"] == "ok"),
        "integrity_alerts": alerts,
        "evidence_integrity": integrity_rows,
        "hypotheses_total": len(hypotheses),
        "hypotheses_by_status": hyp_counts,
        "open_hypotheses": [
            {"id": h["id"], "statement": h["statement"], "playbook": h.get("playbook", "")}
            for h in hypotheses
            if h["status"] == "open"
        ],
        "findings_total": len(findings),
        "findings_by_status": finding_counts,
        "journal_entries": len(journal),
        "recent_journal": journal[-5:],
        "feedback_entries": len(feedback),
    }
    return payload


def cmd_report(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)

    manifest = _read_json(case_dir / "evidence-manifest.json")
    hyp_doc = _read_json(case_dir / "hypotheses.json")
    find_doc = _read_json(case_dir / "findings.json")
    feedback = _read_jsonl(case_dir / "feedback.jsonl")
    integrity_rows = _verify_evidence_integrity(manifest)

    meta = manifest.get("case_meta", {})
    case_id = manifest["case_id"]
    findings = sorted(find_doc.get("findings", []), key=lambda f: (f.get("rank", 999), f.get("id", "")))
    hypotheses = hyp_doc.get("hypotheses", [])

    impact_by_currency: dict[str, Decimal] = {}
    for f in findings:
        if f.get("financial_impact") is not None and f.get("currency"):
            cur = f["currency"]
            impact_by_currency[cur] = impact_by_currency.get(cur, Decimal("0")) + Decimal(
                str(f["financial_impact"])
            )

    alerts = [r for r in integrity_rows if r["integrity"] != "ok"]
    insufficient = [f for f in findings if f["status"] == "insufficient_evidence"]
    ev_gaps = [r for r in integrity_rows if r["coverage_gaps"]]
    has_operational = any(r["independence"] == "independent_operational" for r in integrity_rows)

    lines: list[str] = [
        f"# FinDet Investigation Report — {meta.get('title', case_id)} (`{case_id}`)",
        "",
        f"- **Generated (UTC):** {_utc_now()}",
        f"- **Business / Process:** {meta.get('business', 'N/A')}",
        f"- **Period in Scope:** {meta.get('period', 'N/A')}",
        "- **Important Notice:** FinDet is an investigative screening tool, not a certified audit or legal finding. "
        "Reconciled entries do not prove legitimacy, anomalies do not prove fraud, and no individual is accused of wrongdoing.",
        "- **Privacy Disclosure:** Local evidence was inspected read-only with zero FinDet telemetry; "
        "cloud-hosted model sessions may transmit inspected excerpts to the user's model provider.",
        "",
        "## 1. Case Brief & Objective",
        f"- **Stated concern:** {meta.get('concern', '')}",
        f"- **Objective:** {meta.get('objective', '')}",
        "",
        "## 2. Executive Checkpoint Summary",
        f"- **Total findings recorded:** {len(findings)}",
    ]
    if impact_by_currency:
        totals_str = ", ".join(f"{cur} {amt:,.2f}" for cur, amt in sorted(impact_by_currency.items()))
        lines.append(f"- **Quantified discrepancy/exposure across leads (non-additive across overlapping schemes):** {totals_str}")
    if insufficient or ev_gaps or not has_operational:
        lines.append(
            "- **Coverage warning:** Evidence gaps or missing independent operational proof exist (see Section 6). "
            "No 'all clear' conclusion is claimed for unverified areas."
        )
    if alerts:
        lines.append(f"- **INTEGRITY ALERT:** {len(alerts)} source file(s) changed or missing since initial intake!")
    lines.append("")

    top_five = findings[:5]
    lines.append("### Top Ranked Leads (Checkpoint Selection)")
    if not top_five:
        lines.append("_No findings recorded._")
    else:
        lines.append("| Rank | ID | Status | Evidence Confidence | Quantified Impact | Title |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for f in top_five:
            imp = f"{f['currency']} {Decimal(str(f['financial_impact'])):,.2f}" if f.get("financial_impact") is not None else "N/A"
            lines.append(
                f"| {f.get('rank')} | `{f['id']}` | `{f['status']}` | `{f['evidence_confidence']}` | {imp} | {f['title']} |"
            )
    lines.append("")

    lines.append("## 3. Detailed Evidence-Backed Findings")
    if not findings:
        lines.append("_No findings recorded._")
    for f in findings:
        imp = f"{f['currency']} {Decimal(str(f['financial_impact'])):,.2f}" if f.get("financial_impact") is not None else "Not quantified"
        lines.extend(
            [
                f"### {f['id']}: {f['title']}",
                f"- **Classification:** `{f['status']}` | **Evidence confidence:** `{f['evidence_confidence']}` | **Quantified impact:** {imp}",
                f"- **Summary:** {f['summary']}",
                "- **Source citations:**",
            ]
        )
        if f["citations"]:
            for cit in f["citations"]:
                loc = f"{cit['file']}:{cit['row']}" if cit.get("row") is not None else str(cit["file"])
                rec_part = f" (record `{cit['record_id']}`)" if cit.get("record_id") else ""
                note_part = f" — {cit['note']}" if cit.get("note") else ""
                lines.append(f"  - `{loc}`{rec_part}{note_part}")
        else:
            lines.append("  - None (insufficient evidence)")

        if f.get("calculations"):
            lines.append("- **Reproducible calculations:**")
            for calc in f["calculations"]:
                lines.append(f"  - {calc if isinstance(calc, str) else json.dumps(calc, default=_json_default)}")

        lines.append("- **Legitimate alternative explanations:**")
        for alt in f["alternative_explanations"]:
            lines.append(f"  - {alt}")

        if f.get("missing_evidence"):
            lines.append("- **Next evidence required:**")
            for miss in f["missing_evidence"]:
                lines.append(f"  - {miss}")
        lines.append("")

    lines.append("## 4. Hypothesis Register")
    if not hypotheses:
        lines.append("_No hypotheses recorded._")
    else:
        for h in hypotheses:
            lines.append(f"- **`{h['id']}` [{h['status']}]:** {h['statement']}")
    lines.append("")

    lines.append("## 5. Evidence Inventory & Integrity Verification")
    lines.append("| ID | File | Independence | Period | Live Integrity | SHA-256 (prefix) |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for r in integrity_rows:
        lines.append(
            f"| `{r['evidence_id']}` | `{r['filename']}` | `{r['independence']}` | {r['period']} | `{r['integrity']}` | `{r['recorded_sha256'][:12]}...` |"
        )
    lines.append("")

    lines.append("## 6. Coverage & Missing-Evidence Map")
    if not has_operational:
        lines.append("- **Missing independent operational proof:** No `independent_operational` evidence was supplied.")
    for r in ev_gaps:
        lines.append(f"- `{r['filename']}` ({r['evidence_id']}): {r['coverage_gaps']}")
    for f in insufficient:
        reqs = "; ".join(f.get("missing_evidence") or ["Supporting records not yet supplied."])
        lines.append(f"- `{f['id']}` (`insufficient_evidence`): {reqs}")
    if has_operational and not ev_gaps and not insufficient:
        lines.append("- Authorized files matched requested scope without documented period gaps; hidden off-book collusion remains outside single-source detection.")
    lines.append("")

    lines.append("## 7. Recommended Deepening Options")
    lines.append("Select one, several, or all ranked leads above to deepen with targeted operational confirmations, contracts, or system audit logs.")
    lines.append("")

    lines.append("## 8. Local Feedback Log")
    if not feedback:
        lines.append("_No user outcome feedback recorded yet._")
    else:
        for fb in feedback:
            lines.append(
                f"- `{fb['finding_id']}` → **{fb['outcome']}** ({fb['timestamp']}): {fb['explanation']} [basis: {fb['verification_basis']}]"
            )
    lines.append("")

    out_path = Path(args.out).expanduser() if args.out else (case_dir / "reports" / f"{case_id}-report.md")
    _atomic_write_text(out_path, "\n".join(lines))
    _append_jsonl(
        case_dir / "investigation-log.jsonl",
        {
            "action": "generate_report",
            "report_path": str(out_path.resolve()),
            "findings_count": len(findings),
            "summary": f"Generated defensible report at {out_path.name}.",
        },
    )
    return {
        "status": "reported",
        "report_path": str(out_path.resolve()),
        "findings_count": len(findings),
        "integrity_alerts": len(alerts),
    }


def cmd_feedback(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    find_doc = _read_json(case_dir / "findings.json")
    known_ids = {f["id"] for f in find_doc.get("findings", [])}
    if args.finding_id not in known_ids:
        raise CaseError(f"Unknown finding_id '{args.finding_id}'. Known IDs: {sorted(known_ids)}")

    entry = {
        "timestamp": _utc_now(),
        "case_id": find_doc["case_id"],
        "finding_id": args.finding_id,
        "outcome": args.outcome,
        "explanation": args.explanation,
        "verification_basis": args.verification_basis,
        "engine_version": args.engine_version,
        "shared_externally": False,
    }
    _append_jsonl(case_dir / "feedback.jsonl", entry)
    _append_jsonl(
        case_dir / "investigation-log.jsonl",
        {
            "action": "record_feedback",
            "finding_id": args.finding_id,
            "outcome": args.outcome,
            "summary": f"Recorded local feedback for {args.finding_id}: {args.outcome}",
        },
    )
    return entry


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="FinDet authoritative local case-state manager.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a private local case workspace.")
    p_init.add_argument("--case-dir", required=True)
    p_init.add_argument("--case-id", required=True)
    p_init.add_argument("--title", required=True)
    p_init.add_argument("--concern", required=True)
    p_init.add_argument("--period", required=True)
    p_init.add_argument("--business", required=True)
    p_init.add_argument("--objective", required=True)
    p_init.add_argument("--authorized-root", action="append", required=True)
    p_init.add_argument("--observations", default="")
    p_init.add_argument("--open-question", action="append", default=[])
    p_init.add_argument("--cloud-disclosure-acked", action="store_true")
    p_init.add_argument("--allow-non-private-dir", action="store_true")

    p_ev = sub.add_parser("add-evidence", help="Register an authorized read-only evidence file.")
    p_ev.add_argument("--case-dir", required=True)
    p_ev.add_argument("--file", required=True)
    p_ev.add_argument("--source-owner", required=True)
    p_ev.add_argument("--period", required=True)
    p_ev.add_argument("--independence", required=True, choices=VALID_INDEPENDENCE)
    p_ev.add_argument("--description", default="")
    p_ev.add_argument("--coverage-gaps", default="")
    p_ev.add_argument("--authorize-root", action="store_true")
    p_ev.add_argument("--evidence-id", default="")

    p_hyp = sub.add_parser("add-hypothesis", help="Add or update a testable hypothesis.")
    p_hyp.add_argument("--case-dir", required=True)
    p_hyp.add_argument("--id", required=True)
    p_hyp.add_argument("--statement", required=True)
    p_hyp.add_argument("--alternative", action="append", required=True)
    p_hyp.add_argument("--required-evidence", action="append", required=True)
    p_hyp.add_argument("--playbook", default="")
    p_hyp.add_argument("--status", default="open", choices=VALID_HYPOTHESIS_STATUS)
    p_hyp.add_argument("--notes", default="")

    p_log = sub.add_parser("log", help="Append an investigation step to the persistent journal.")
    p_log.add_argument("--case-dir", required=True)
    p_log.add_argument("--action", required=True)
    p_log.add_argument("--summary", required=True)
    p_log.add_argument("--tool", default="")
    p_log.add_argument("--inputs-json", default="")
    p_log.add_argument("--outputs-json", default="")

    p_find = sub.add_parser("upsert-finding", help="Validate and persist an evidence-backed finding.")
    p_find.add_argument("--case-dir", required=True)
    p_find.add_argument("--json-file", default="")
    p_find.add_argument("--id", default="")
    p_find.add_argument("--rank", type=int, default=999)
    p_find.add_argument("--title", default="")
    p_find.add_argument("--status", default="")
    p_find.add_argument("--confidence", default="")
    p_find.add_argument("--impact", default=None)
    p_find.add_argument("--currency", default="")
    p_find.add_argument("--summary", default="")
    p_find.add_argument("--citations-json", default="[]")
    p_find.add_argument("--calculations-json", default="[]")
    p_find.add_argument("--alternatives-json", default="[]")
    p_find.add_argument("--missing-evidence-json", default="[]")
    p_find.add_argument("--hypothesis-ids-json", default="[]")
    p_find.add_argument("--playbook", default="")

    p_res = sub.add_parser("resume", help="Verify evidence hashes and summarize persisted case state.")
    p_res.add_argument("--case-dir", required=True)
    p_res.add_argument("--json", action="store_true")

    p_rep = sub.add_parser("report", help="Render a defensible Markdown report from case state.")
    p_rep.add_argument("--case-dir", required=True)
    p_rep.add_argument("--out", default="")

    p_fb = sub.add_parser("feedback", help="Record local outcome feedback on a finding.")
    p_fb.add_argument("--case-dir", required=True)
    p_fb.add_argument("--finding-id", required=True)
    p_fb.add_argument("--outcome", required=True, choices=VALID_FEEDBACK_OUTCOMES)
    p_fb.add_argument("--explanation", required=True)
    p_fb.add_argument("--verification-basis", required=True)
    p_fb.add_argument("--engine-version", default=ENGINE_TAG)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "init": cmd_init,
        "add-evidence": cmd_add_evidence,
        "add-hypothesis": cmd_add_hypothesis,
        "log": cmd_log,
        "upsert-finding": cmd_upsert_finding,
        "resume": cmd_resume,
        "report": cmd_report,
        "feedback": cmd_feedback,
    }
    try:
        result = dispatch[args.command](args)
    except CaseError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    if args.command == "resume" and not args.json:
        print(f"Case {result['case_id']} ({result['title']}) — Period: {result['period']}")
        print(
            f"Evidence: {result['integrity_ok_count']}/{result['evidence_count']} intact | "
            f"Hypotheses: {result['hypotheses_total']} | Findings: {result['findings_total']} | "
            f"Journal steps: {result['journal_entries']}"
        )
        if result["integrity_alerts"]:
            print("INTEGRITY ALERTS:")
            for alert in result["integrity_alerts"]:
                print(f"  - {alert['evidence_id']} ({alert['filename']}): {alert['integrity']}")
        if result["open_hypotheses"]:
            print("Open hypotheses:")
            for h in result["open_hypotheses"]:
                print(f"  - {h['id']}: {h['statement']}")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False, default=_json_default))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
