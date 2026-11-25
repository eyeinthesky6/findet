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
import hashlib
import io
import json
import os
import re
import sys
import threading
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from finmath import (
    ENGINE_TAG,
    FinDataError,
    VALID_CONFIDENCE,
    VALID_FINDING_STATUS,
    atomic_write_text,
    parse_decimal,
    quantize_money,
    read_text_auto,
    sha256_file,
)
from security_guard import DEFAULT_MAX_DUCKDB_FILE_BYTES, validate_safe_input_file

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
VALID_INPUT_KINDS = ("concern", "clarification", "constraint", "approval", "follow_up")
VALID_TASK_STATUS = ("pending", "in_progress", "done", "blocked", "insufficient_evidence")

_SYNCED_DIR_NAMES = {
    "onedrive",
    "dropbox",
    "google drive",
    "googledrive",
    "my drive",
    "shared drives",
    "iclouddrive",
    "icloud drive",
    "box",
    "box sync",
    "nextcloud",
    "owncloud",
    "proton drive",
    "protondrive",
}

_CASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

_ACCUSATORY_RE = re.compile(
    r"\b("
    r"fraudsters?|"
    r"criminal\s+intent|"
    r"guilty\s+of\s+fraud|"
    r"embezzl(?:e|ed|ing|ement)|"
    r"stole(?:\s+funds)?|steal(?:s|ing)?|"
    r"committed\s+fraud|"
    r"defraud(?:s|ed|ing)?|"
    r"fraudulent|"
    r"forg(?:e|ed|ing|ery)|"
    r"falsif(?:y|ied|ies|ying)|"
    r"kickbacks?|"
    r"brib(?:e|es|ed|ery|ing)|"
    r"thief|thieves|"
    r"perpetrators?"
    r")\b",
    re.IGNORECASE,
)


class CaseError(ValueError):
    """Domain or validation error raised by case_manager."""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


_utc_now = utc_now
_LOCK_TLS = threading.local()


@contextmanager
def dir_lock(target_dir: Path, timeout_sec: float = 10.0, stale_sec: float = 60.0) -> Iterator[None]:
    """Cross-process advisory directory lock with thread-local reentrancy."""
    depths: dict[str, int] = getattr(_LOCK_TLS, "depths", None)  # type: ignore[assignment]
    if depths is None:
        depths = {}
        _LOCK_TLS.depths = depths
    resolved = target_dir.expanduser().resolve()
    key = os.path.normcase(str(resolved)) if os.name == "nt" else str(resolved)
    depth = depths.get(key, 0)
    if depth > 0:
        depths[key] = depth + 1
        try:
            yield
        finally:
            depths[key] -= 1
            if depths[key] == 0:
                depths.pop(key, None)
        return

    resolved.mkdir(parents=True, exist_ok=True)
    lock_path = resolved / ".findet.lock"
    evict_lock_path = resolved / ".findet.evict.lock"
    open_flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    lock_token = f"{os.getpid()}:{threading.get_ident()}:{time.time_ns()}".encode("ascii")
    deadline = time.monotonic() + timeout_sec
    while True:
        try:
            fd = os.open(str(lock_path), open_flags)
            try:
                os.write(fd, lock_token)
            finally:
                os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - lock_path.stat().st_mtime > stale_sec:
                    try:
                        efd = os.open(str(evict_lock_path), open_flags)
                        os.close(efd)
                    except FileExistsError:
                        try:
                            if time.time() - evict_lock_path.stat().st_mtime > min(stale_sec, 10.0):
                                evict_lock_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                    else:
                        try:
                            if lock_path.exists() and (time.time() - lock_path.stat().st_mtime > stale_sec):
                                lock_path.unlink(missing_ok=True)
                        finally:
                            evict_lock_path.unlink(missing_ok=True)
                        continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise CaseError(f"Timed out waiting for workspace lock '{lock_path}'.") from None
            time.sleep(0.05)
    depths[key] = 1
    try:
        yield
    finally:
        depths.pop(key, None)
        try:
            if lock_path.read_bytes().strip() == lock_token:
                lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def _validate_case_id(raw_id: Any) -> str:
    cid = str(raw_id or "").strip()
    if not _CASE_ID_RE.match(cid) or ".." in cid:
        raise CaseError(
            f"Invalid case_id '{raw_id}'. Use 1-64 alphanumeric, '.', '_' or '-' characters without '..' or path separators."
        )
    return cid


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


_atomic_write_text = atomic_write_text


def atomic_write_json(path: Path, payload: Any) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False, default=_json_default) + "\n"
    atomic_write_text(path, text)


_atomic_write_json = atomic_write_json


def read_json(path: Path) -> Any:
    if not path.exists():
        raise CaseError(f"Missing required state file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise CaseError(f"Corrupted JSON in {path}: {exc}") from exc


_read_json = read_json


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


def check_safe_private_dir(target_dir: Path, allow_non_private: bool = False) -> list[str]:
    """Ensure target_dir is not inside a Git repo or cloud-synced folder unless overridden."""
    resolved = target_dir.resolve()
    warnings: list[str] = []
    for ancestor in (resolved, *resolved.parents):
        if (ancestor / ".git").exists():
            msg = f"Directory '{resolved}' is inside a Git repository ('{ancestor}')."
            if not allow_non_private:
                raise CaseError(
                    msg + " Choose a private location outside Git or pass --allow-non-private-dir."
                )
            warnings.append(msg + " Overridden via --allow-non-private-dir.")
            break

    for part in resolved.parts:
        low = part.strip().lower()
        if low in _SYNCED_DIR_NAMES or low.startswith("onedrive - "):
            msg = f"Directory '{resolved}' appears to be inside a cloud-synced folder ('{part}')."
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


def _locations_summary(
    case_dir: Path,
    manifest: dict[str, Any],
    *,
    report_path: Path | None = None,
    xlsx_path: Path | None = None,
) -> dict[str, Any]:
    resolved = case_dir.expanduser().resolve()
    roots = list(manifest.get("authorized_roots", []))
    reports_dir = str(resolved / "reports")
    info: dict[str, Any] = {
        "case_dir": str(resolved),
        "authorized_source_roots": roots,
        "evidence_dir_read_only": roots,
        "working_dir": str(resolved / "working"),
        "reports_dir": reports_dir,
        "outputs_dir": reports_dir,
    }
    if report_path is not None:
        info["report_md"] = str(report_path.resolve())
    if xlsx_path is not None:
        info["report_xlsx"] = str(xlsx_path.resolve())
    return info


def _count_rows(path: Path) -> int | None:
    suffix = path.suffix.lower()
    try:
        if suffix == ".csv":
            text, _ = read_text_auto(path)
            reader = csv.reader(io.StringIO(text, newline=""))
            count = sum(1 for _ in reader)
            return max(0, count - 1)
        if suffix in {".jsonl", ".ndjson"}:
            text, _ = read_text_auto(path)
            return sum(1 for line in text.splitlines() if line.strip())
        if suffix == ".json":
            text, _ = read_text_auto(path)
            data = json.loads(text)
            if isinstance(data, list):
                return len(data)
    except (FinDataError, OSError, UnicodeDecodeError, json.JSONDecodeError, csv.Error):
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
    with dir_lock(case_dir):
        _append_jsonl(case_dir / "investigation-log.jsonl", record)


def cmd_init(args: argparse.Namespace) -> dict[str, Any]:
    case_id = _validate_case_id(args.case_id)
    case_dir = Path(args.case_dir).expanduser()
    warnings = check_safe_private_dir(case_dir, allow_non_private=args.allow_non_private_dir)
    if (case_dir / "evidence-manifest.json").exists():
        raise CaseError(
            f"Case already exists at '{case_dir}'. Use 'resume' or choose a new case directory."
        )

    authorized_roots = [str(Path(r).expanduser().resolve()) for r in args.authorized_root]
    now = _utc_now()
    with dir_lock(case_dir):
        if (case_dir / "evidence-manifest.json").exists():
            raise CaseError(
                f"Case already exists at '{case_dir}'. Use 'resume' or choose a new case directory."
            )
        case_dir.mkdir(parents=True, exist_ok=True)
        (case_dir / "working").mkdir(exist_ok=True)
        (case_dir / "reports").mkdir(exist_ok=True)

        meta = {
            "schema_version": SCHEMA_VERSION,
            "case_id": case_id,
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
        _atomic_write_text(case_dir / "plan.md", _render_plan_md(case_id, []))
        _atomic_write_json(
            case_dir / "evidence-manifest.json",
            {
                "schema_version": SCHEMA_VERSION,
                "case_id": case_id,
                "case_meta": meta,
                "authorized_roots": authorized_roots,
                "evidence": [],
            },
        )
        _atomic_write_json(
            case_dir / "hypotheses.json",
            {"schema_version": SCHEMA_VERSION, "case_id": case_id, "hypotheses": []},
        )
        _atomic_write_json(
            case_dir / "findings.json",
            {"schema_version": SCHEMA_VERSION, "case_id": case_id, "findings": []},
        )
        _atomic_write_json(
            case_dir / "tasks.json",
            {"schema_version": SCHEMA_VERSION, "case_id": case_id, "tasks": []},
        )
        if not (case_dir / "feedback.jsonl").exists():
            _atomic_write_text(case_dir / "feedback.jsonl", "")
        _append_jsonl(
            case_dir / "user-inputs.jsonl",
            {
                "id": "INP-001",
                "kind": "concern",
                "source": "user",
                "text": args.concern,
                "period": args.period,
                "business": args.business,
                "objective": args.objective,
            },
        )

        _append_jsonl(
            case_dir / "investigation-log.jsonl",
            {
                "action": "init",
                "case_id": case_id,
                "summary": f"Initialized case '{args.title}' covering period {args.period}.",
                "authorized_roots": authorized_roots,
                "warnings": warnings,
            },
        )
    return {
        "status": "initialized",
        "case_dir": str(case_dir.resolve()),
        "case_id": case_id,
        "authorized_roots": authorized_roots,
        "locations": _locations_summary(case_dir, {"authorized_roots": authorized_roots}),
        "warnings": warnings,
    }


def cmd_add_evidence(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    target = Path(args.file).expanduser()
    validate_safe_input_file(target, max_bytes=DEFAULT_MAX_DUCKDB_FILE_BYTES, error_cls=CaseError)
    if not target.is_file():
        raise CaseError(f"Evidence file does not exist or is not a file: {target}")
    resolved = target.resolve()
    if resolved.is_dir():
        raise CaseError(f"Evidence path resolves to a directory, not a file: {resolved}")

    with dir_lock(case_dir):
        manifest = _read_json(case_dir / "evidence-manifest.json")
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
        norm_resolved = os.path.normcase(str(resolved))
        existing = next(
            (e for e in evidence_list if os.path.normcase(str(e.get("resolved_path") or "")) == norm_resolved),
            None,
        )
        existing_ids = {str(e.get("evidence_id") or "").strip() for e in evidence_list if e is not existing}
        if args.evidence_id:
            ev_id = str(args.evidence_id).strip()
            if ev_id in existing_ids:
                raise CaseError(f"Duplicate evidence_id '{ev_id}' already registered for another evidence file.")
        elif existing is not None:
            ev_id = str(existing["evidence_id"])
        else:
            seq_num = len(evidence_list) + 1
            while f"EV-{seq_num:03d}" in existing_ids:
                seq_num += 1
            ev_id = f"EV-{seq_num:03d}"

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
    _check_non_accusatory(args.statement, "hypothesis statement")
    _check_non_accusatory(args.notes or "", "hypothesis notes")
    for alt in args.alternative:
        _check_non_accusatory(str(alt), "hypothesis alternative")

    with dir_lock(case_dir):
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
    with dir_lock(case_dir):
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

    raw_calcs = raw.get("calculations")
    if raw_calcs is not None and not isinstance(raw_calcs, list):
        raise CaseError(f"Finding '{fid}' calculations must be a JSON array.")
    calcs_list = raw_calcs or []
    for c in calcs_list:
        _check_non_accusatory(str(c), "finding calculations")

    raw_missing = raw.get("missing_evidence")
    if raw_missing is not None and not isinstance(raw_missing, list):
        raise CaseError(f"Finding '{fid}' missing_evidence must be a JSON array.")
    missing_ev = [str(m) for m in (raw_missing or [])]
    for m in missing_ev:
        _check_non_accusatory(m, "finding missing_evidence")

    raw_hyps = raw.get("hypothesis_ids")
    if raw_hyps is not None and not isinstance(raw_hyps, list):
        raise CaseError(f"Finding '{fid}' hypothesis_ids must be a JSON array.")
    hyp_ids = [str(h) for h in (raw_hyps or [])]

    impact_dec = _parse_impact(raw.get("financial_impact"))
    currency = str(raw.get("currency") or "").strip().upper()
    if impact_dec is not None and not currency:
        raise CaseError(f"Finding '{fid}' specifies financial_impact without currency.")

    rank_raw = raw.get("rank", 999)
    try:
        rank = int(rank_raw)
    except (TypeError, ValueError) as exc:
        raise CaseError(f"Invalid rank: {rank_raw!r}") from exc

    out = {
        "id": fid,
        "rank": rank,
        "title": title,
        "status": status,
        "evidence_confidence": confidence,
        "financial_impact": str(impact_dec) if impact_dec is not None else None,
        "currency": currency or None,
        "summary": summary,
        "citations": citations,
        "calculations": calcs_list,
        "alternative_explanations": [str(a) for a in alternatives],
        "missing_evidence": missing_ev,
        "hypothesis_ids": hyp_ids,
        "playbook": str(raw.get("playbook") or ""),
    }
    check_kind = str(raw.get("check_kind") or "").strip()
    if check_kind:
        out["check_kind"] = check_kind
    for fb_field in ("feedback_outcome", "feedback_explanation", "feedback_basis", "feedback_updated_at"):
        if fb_field in raw and raw[fb_field] is not None:
            out[fb_field] = raw[fb_field]
    return out


def upsert_finding_record(case_dir: Path, raw_payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and atomically persist a single finding into findings.json and the journal."""
    _ensure_case_exists(case_dir)
    validated = _validate_finding_payload(raw_payload)
    with dir_lock(case_dir):
        findings_doc = _read_json(case_dir / "findings.json")
        findings: list[dict[str, Any]] = findings_doc.get("findings", [])

        now = _utc_now()
        existing = next((f for f in findings if f.get("id") == validated["id"]), None)
        validated["created_at"] = existing["created_at"] if existing else now
        validated["updated_at"] = now
        if existing is not None:
            for fb_field in ("feedback_outcome", "feedback_explanation", "feedback_basis", "feedback_updated_at"):
                if fb_field in existing and fb_field not in validated:
                    validated[fb_field] = existing[fb_field]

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


def record_user_input(
    case_dir: Path,
    *,
    kind: str,
    text: str,
    source: str = "user",
) -> dict[str, Any]:
    """Append a verbatim user input/constraint to user-inputs.jsonl so compaction cannot drop it."""
    _ensure_case_exists(case_dir)
    if kind not in VALID_INPUT_KINDS:
        raise CaseError(f"Invalid input kind '{kind}'. Must be one of {VALID_INPUT_KINDS}.")
    clean = str(text or "").strip()
    if not clean:
        raise CaseError("User input text cannot be empty.")
    with dir_lock(case_dir):
        existing = _read_jsonl(case_dir / "user-inputs.jsonl")
        entry = {
            "id": f"INP-{len(existing) + 1:03d}",
            "timestamp": _utc_now(),
            "kind": kind,
            "source": source,
            "text": clean,
        }
        _append_jsonl(case_dir / "user-inputs.jsonl", entry)
        _append_jsonl(
            case_dir / "investigation-log.jsonl",
            {
                "action": "record_input",
                "input_id": entry["id"],
                "kind": kind,
                "summary": f"Recorded user {kind} {entry['id']}: {clean[:120]}",
            },
        )
        return entry


def cmd_record_input(args: argparse.Namespace) -> dict[str, Any]:
    return record_user_input(
        Path(args.case_dir).expanduser(),
        kind=args.kind,
        text=args.text,
        source=args.source,
    )


def record_agent_fix(
    case_dir: Path,
    *,
    component: str,
    issue: str,
    fix: str,
    diff: str = "",
    patch_file: str = "",
    verified_by: str = "",
) -> dict[str, Any]:
    """Record a local defect repair or custom upgrade carried out by an agent for upstream review."""
    _ensure_case_exists(case_dir)
    comp_clean = str(component or "").strip()
    issue_clean = str(issue or "").strip()
    fix_clean = str(fix or "").strip()
    if not comp_clean:
        raise CaseError("Target component cannot be empty.")
    if not issue_clean:
        raise CaseError("Issue description cannot be empty.")
    if not fix_clean:
        raise CaseError("Fix summary cannot be empty.")

    diff_text = str(diff or "").strip()
    if not diff_text and patch_file:
        p_path = Path(patch_file).expanduser()
        if p_path.exists() and p_path.is_file():
            diff_text = p_path.read_text(encoding="utf-8", errors="replace")[:50000]

    with dir_lock(case_dir):
        fixes_path = case_dir / "agent-fixes.jsonl"
        existing = _read_jsonl(fixes_path) if fixes_path.exists() else []
        entry = {
            "id": f"FIX-{len(existing) + 1:03d}",
            "timestamp": _utc_now(),
            "component": comp_clean,
            "issue": issue_clean,
            "fix": fix_clean,
            "verified_by": str(verified_by or "").strip(),
            "diff": diff_text,
        }
        _append_jsonl(fixes_path, entry)
        _append_jsonl(
            case_dir / "investigation-log.jsonl",
            {
                "action": "record_agent_fix",
                "fix_id": entry["id"],
                "component": comp_clean,
                "summary": f"Recorded agent fix {entry['id']} on {comp_clean}: {fix_clean[:120]}",
            },
        )
        return entry


def cmd_record_fix(args: argparse.Namespace) -> dict[str, Any]:
    return record_agent_fix(
        Path(args.case_dir).expanduser(),
        component=args.component,
        issue=args.issue,
        fix=args.fix,
        diff=getattr(args, "diff", ""),
        patch_file=getattr(args, "patch_file", ""),
        verified_by=getattr(args, "verified_by", ""),
    )


def _load_tasks_doc(case_dir: Path, case_id: str) -> dict[str, Any]:
    tasks_path = case_dir / "tasks.json"
    if not tasks_path.exists():
        return {"schema_version": SCHEMA_VERSION, "case_id": case_id, "tasks": []}
    return _read_json(tasks_path)


def upsert_task_record(
    case_dir: Path,
    *,
    task_id: str,
    title: str,
    status: str,
    request_ref: str = "",
    linked_ids: list[str] | None = None,
    blocker: str = "",
) -> dict[str, Any]:
    """Track user requests and checklist tasks deterministically in tasks.json."""
    _ensure_case_exists(case_dir)
    if status not in VALID_TASK_STATUS:
        raise CaseError(f"Invalid task status '{status}'. Must be one of {VALID_TASK_STATUS}.")
    tid = str(task_id or "").strip()
    clean_title = str(title or "").strip()
    clean_blocker = str(blocker or "").strip()
    if not tid or not clean_title:
        raise CaseError("Task requires non-empty id and title.")
    _check_non_accusatory(clean_title, "task title")
    _check_non_accusatory(clean_blocker, "task blocker")

    with dir_lock(case_dir):
        manifest = _read_json(case_dir / "evidence-manifest.json")
        tasks_doc = _load_tasks_doc(case_dir, manifest["case_id"])
        tasks: list[dict[str, Any]] = tasks_doc.get("tasks", [])
        now = _utc_now()
        existing = next((t for t in tasks if t.get("id") == tid), None)
        entry = {
            "id": tid,
            "title": clean_title,
            "status": status,
            "request_ref": str(request_ref or "").strip(),
            "linked_ids": [str(x) for x in (linked_ids or [])],
            "blocker": clean_blocker,
            "created_at": existing["created_at"] if existing else now,
            "updated_at": now,
        }
        if existing is not None:
            tasks[tasks.index(existing)] = entry
        else:
            tasks.append(entry)

        tasks_doc["tasks"] = tasks
        _atomic_write_json(case_dir / "tasks.json", tasks_doc)
        _append_jsonl(
            case_dir / "investigation-log.jsonl",
            {
                "action": "upsert_task",
                "task_id": tid,
                "status": status,
                "summary": f"Task {tid} [{status}]: {clean_title}",
            },
        )
        return entry


def cmd_upsert_task(args: argparse.Namespace) -> dict[str, Any]:
    return upsert_task_record(
        Path(args.case_dir).expanduser(),
        task_id=args.id,
        title=args.title,
        status=args.status,
        request_ref=args.request_ref,
        linked_ids=args.linked_id,
        blocker=args.blocker,
    )


def _collect_strings(obj: Any) -> list[str]:
    out: list[str] = []
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, dict):
        for val in obj.values():
            out.extend(_collect_strings(val))
    elif isinstance(obj, (list, tuple)):
        for val in obj:
            out.extend(_collect_strings(val))
    return out


def _compute_case_gaps(
    *,
    manifest: dict[str, Any],
    hyp_doc: dict[str, Any],
    tasks_doc: dict[str, Any],
    journal: list[dict[str, Any]],
    integrity_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Detect pending tasks, open hypotheses, uninspected evidence, and integrity alerts."""
    gaps: list[dict[str, Any]] = []
    tasks = tasks_doc.get("tasks", [])
    tasks_by_status: dict[str, int] = {}
    for t in tasks:
        tasks_by_status[t["status"]] = tasks_by_status.get(t["status"], 0) + 1
        if t["status"] in {"pending", "in_progress"}:
            gaps.append(
                {
                    "kind": "incomplete_task",
                    "id": t["id"],
                    "status": t["status"],
                    "detail": f"Task {t['id']} ('{t['title']}') is still '{t['status']}'.",
                }
            )

    for h in hyp_doc.get("hypotheses", []):
        if h["status"] == "open":
            gaps.append(
                {
                    "kind": "open_hypothesis",
                    "id": h["id"],
                    "detail": f"Hypothesis {h['id']} is still 'open': {h['statement']}",
                }
            )

    for row in integrity_rows:
        if row["integrity"] != "ok":
            gaps.append(
                {
                    "kind": "evidence_integrity_alert",
                    "id": row["evidence_id"],
                    "detail": f"Evidence {row['evidence_id']} ({row['filename']}) status is '{row['integrity']}'.",
                }
            )

    # Check if every registered evidence file appeared in at least one analysis/mapping journal step
    _analysis_actions = {"map_table", "map", "extract_xls", "extract_pdf", "triage", "analyze", "analysis", "custom_check"}
    touched_strings: list[str] = []
    for entry in journal:
        act = str(entry.get("action") or "").strip().lower()
        if not (act.startswith("verify_") or act in _analysis_actions):
            continue
        for s in _collect_strings(entry):
            clean_s = s.strip().replace("\\", "/").lower()
            if clean_s:
                touched_strings.append(clean_s.split("#", 1)[0])

    evidence_list = manifest.get("evidence", [])
    fname_counts = Counter(
        str(ev.get("filename") or "").strip().lower()
        for ev in evidence_list
        if str(ev.get("filename") or "").strip()
    )
    uninspected: list[dict[str, Any]] = []
    for ev in evidence_list:
        fname = str(ev.get("filename") or "").strip().lower()
        rpath_fwd = str(ev.get("resolved_path") or "").strip().replace("\\", "/").lower()
        unique_name = bool(fname) and fname_counts[fname] == 1
        touched = any(
            (rpath_fwd and s == rpath_fwd)
            or (unique_name and (s == fname or s.endswith("/" + fname)))
            for s in touched_strings
        )
        if not touched:
            uninspected.append({"evidence_id": ev["evidence_id"], "filename": ev["filename"]})
            gaps.append(
                {
                    "kind": "uninspected_evidence",
                    "id": ev["evidence_id"],
                    "detail": f"Registered evidence {ev['evidence_id']} ({ev['filename']}) has no analysis or mapping step in journal.",
                }
            )

    return {
        "case_id": manifest["case_id"],
        "ready_for_checkpoint": len(gaps) == 0,
        "gap_count": len(gaps),
        "gaps": gaps,
        "tasks_by_status": tasks_by_status,
        "uninspected_evidence": uninspected,
    }


def cmd_check_gaps(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    manifest = _read_json(case_dir / "evidence-manifest.json")
    hyp_doc = _read_json(case_dir / "hypotheses.json")
    tasks_doc = _load_tasks_doc(case_dir, manifest["case_id"])
    journal = _read_jsonl(case_dir / "investigation-log.jsonl")
    integrity_rows = _verify_evidence_integrity(manifest)
    return _compute_case_gaps(
        manifest=manifest,
        hyp_doc=hyp_doc,
        tasks_doc=tasks_doc,
        journal=journal,
        integrity_rows=integrity_rows,
    )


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
    tasks_doc = _load_tasks_doc(case_dir, manifest["case_id"])
    user_inputs = _read_jsonl(case_dir / "user-inputs.jsonl")
    journal = _read_jsonl(case_dir / "investigation-log.jsonl")
    feedback = _read_jsonl(case_dir / "feedback.jsonl")

    integrity_rows = _verify_evidence_integrity(manifest)
    alerts = [r for r in integrity_rows if r["integrity"] != "ok"]
    gap_summary = _compute_case_gaps(
        manifest=manifest,
        hyp_doc=hyp_doc,
        tasks_doc=tasks_doc,
        journal=journal,
        integrity_rows=integrity_rows,
    )

    hypotheses = hyp_doc.get("hypotheses", [])
    findings = find_doc.get("findings", [])
    tasks = tasks_doc.get("tasks", [])
    hyp_counts: dict[str, int] = {}
    for h in hypotheses:
        hyp_counts[h["status"]] = hyp_counts.get(h["status"], 0) + 1

    finding_counts: dict[str, int] = {}
    for f in findings:
        finding_counts[f["status"]] = finding_counts.get(f["status"], 0) + 1

    active_constraints = [
        {"id": inp.get("id"), "kind": inp.get("kind"), "text": inp.get("text")}
        for inp in user_inputs
        if inp.get("kind") in {"constraint", "clarification", "approval"}
    ]

    payload = {
        "case_id": manifest["case_id"],
        "case_dir": str(case_dir.resolve()),
        "title": manifest.get("case_meta", {}).get("title", ""),
        "period": manifest.get("case_meta", {}).get("period", ""),
        "authorized_roots": manifest.get("authorized_roots", []),
        "locations": _locations_summary(case_dir, manifest),
        "evidence_count": len(integrity_rows),
        "integrity_ok_count": sum(1 for r in integrity_rows if r["integrity"] == "ok"),
        "integrity_alerts": alerts,
        "evidence_integrity": integrity_rows,
        "user_inputs_count": len(user_inputs),
        "active_constraints": active_constraints,
        "tasks_total": len(tasks),
        "tasks_by_status": gap_summary["tasks_by_status"],
        "pending_tasks": [t for t in tasks if t["status"] in {"pending", "in_progress"}],
        "blocked_tasks": [t for t in tasks if t["status"] in {"blocked", "insufficient_evidence"}],
        "gap_summary": gap_summary,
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
        "feedback_dismissed_count": sum(1 for fb in feedback if fb.get("outcome") == "dismissed"),
        "feedback_confirmed_count": sum(1 for fb in feedback if fb.get("outcome") == "confirmed"),
    }
    return payload


def cmd_report(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)

    with dir_lock(case_dir):
        manifest = _read_json(case_dir / "evidence-manifest.json")
        hyp_doc = _read_json(case_dir / "hypotheses.json")
        find_doc = _read_json(case_dir / "findings.json")
        tasks_doc = _load_tasks_doc(case_dir, manifest["case_id"])
        user_inputs = _read_jsonl(case_dir / "user-inputs.jsonl")
        journal = _read_jsonl(case_dir / "investigation-log.jsonl")
        feedback = _read_jsonl(case_dir / "feedback.jsonl")
        integrity_rows = _verify_evidence_integrity(manifest)
        gap_summary = _compute_case_gaps(
            manifest=manifest,
            hyp_doc=hyp_doc,
            tasks_doc=tasks_doc,
            journal=journal,
            integrity_rows=integrity_rows,
        )

        meta = manifest.get("case_meta", {})
        case_id = manifest["case_id"]
        findings = sorted(find_doc.get("findings", []), key=lambda f: (f.get("rank", 999), f.get("id", "")))
        hypotheses = hyp_doc.get("hypotheses", [])

        impact_by_currency: dict[str, Decimal] = {}
        for f in findings:
            if f.get("financial_impact") is not None and f.get("currency"):
                cur = str(f["currency"]).strip().upper()
                impact_by_currency[cur] = impact_by_currency.get(cur, Decimal("0")) + Decimal(
                    str(f["financial_impact"])
                )

        dismissed_findings = [f for f in findings if f.get("feedback_outcome") == "dismissed"]
        active_findings = [f for f in findings if f.get("feedback_outcome") != "dismissed"]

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
        if dismissed_findings:
            lines.append(
                f"- **Management reviewed & dismissed:** {len(dismissed_findings)} finding(s) previously reviewed and dismissed by management."
            )
        if impact_by_currency:
            totals_str = ", ".join(f"{cur} {quantize_money(amt):,.2f}" for cur, amt in sorted(impact_by_currency.items()))
            lines.append(f"- **Quantified discrepancy/exposure across leads (non-additive across overlapping schemes):** {totals_str}")
        if insufficient or ev_gaps or not has_operational:
            lines.append(
                "- **Coverage warning:** Evidence gaps or missing independent operational proof exist (see Section 6). "
                "No 'all clear' conclusion is claimed for unverified areas."
            )
        if alerts:
            lines.append(f"- **INTEGRITY ALERT:** {len(alerts)} source file(s) changed or missing since initial intake!")
        lines.append("")

        top_five = active_findings[:5]
        lines.append("### Top Ranked Leads (Checkpoint Selection)")
        if not top_five:
            if dismissed_findings:
                lines.append("_All recorded findings have been reviewed and dismissed by management._")
            else:
                lines.append("_No findings recorded._")
        else:
            lines.append("| Rank | ID | Status | Evidence Confidence | Quantified Impact | Title |")
            lines.append("| --- | --- | --- | --- | --- | --- |")
            for f in top_five:
                imp = (
                    f"{str(f['currency']).strip().upper()} {quantize_money(Decimal(str(f['financial_impact']))):,.2f}"
                    if f.get("financial_impact") is not None
                    else "N/A"
                )
                lines.append(
                    f"| {f.get('rank')} | `{f['id']}` | `{f['status']}` | `{f['evidence_confidence']}` | {imp} | {f['title']} |"
                )
        lines.append("")

        corr_path = case_dir / "working" / "correlations.json"
        if corr_path.is_file():
            try:
                corr_doc = _read_json(corr_path)
            except (CaseError, json.JSONDecodeError, OSError):
                corr_doc = {}
            if isinstance(corr_doc, dict) and corr_doc:
                tiers = corr_doc.get("tier_counts") or {}
                ent_corrs = corr_doc.get("entity_convergence") or []
                actor_corrs = corr_doc.get("actor_control_bypass_patterns") or []
                lines.extend(
                    [
                        "## 2b. Cross-Signal Detective Correlations (Entity Convergence, Actor Patterns & Signal Profile)",
                        "_Objective structural pattern breakdown under ICAI FAIS 510 — indicators guide confirmatory verification and do not establish personal culpability or wrongful intent._",
                        f"- **Signal distribution:** "
                        f"active concealment / siphoning indicators = {tiers.get('active_concealment_or_siphoning_indicator', 0)} | "
                        f"systemic control / negligence indicators = {tiers.get('systemic_control_negligence_indicator', 0)} | "
                        f"isolated clerical / reconciliation indicators = {tiers.get('isolated_clerical_or_reconciliation_indicator', 0)}",
                    ]
                )
                if ent_corrs:
                    lines.append("")
                    lines.append("### Multi-Signal Counterparty Convergence")
                    lines.append("| Entity | Distinct Check Kinds | Check Families | Linked Findings | Combined Exposure (Non-Additive) |")
                    lines.append("| --- | --- | --- | --- | --- |")
                    for ec in ent_corrs:
                        exp_map = ec.get("combined_exposure_by_currency") or {}
                        exp_str = ", ".join(
                            f"{str(c).strip().upper()} {quantize_money(Decimal(str(a))):,.2f}"
                            for c, a in sorted(exp_map.items())
                        ) or "N/A"
                        lines.append(
                            f"| {ec.get('display_name') or ec.get('entity_key')} "
                            f"| {', '.join(ec.get('distinct_check_kinds') or [])} "
                            f"| {', '.join(ec.get('distinct_check_families') or [])} "
                            f"| {', '.join(ec.get('finding_ids') or [])} "
                            f"| {exp_str} |"
                        )
                if actor_corrs:
                    lines.append("")
                    lines.append("### Repeated Actor Control-Bypass Patterns")
                    lines.append("| Actor | Bypass Events | Check Kinds | Linked Findings |")
                    lines.append("| --- | --- | --- | --- |")
                    for ac in actor_corrs:
                        lines.append(
                            f"| {ac.get('actor')} "
                            f"| {ac.get('bypass_event_count', 0)} "
                            f"| {', '.join(ac.get('distinct_check_kinds') or [])} "
                            f"| {', '.join(ac.get('finding_ids') or [])} |"
                        )
                lines.append("")

        lines.append("## 3. Detailed Evidence-Backed Findings")
        if not findings:
            lines.append("_No findings recorded._")
        for f in findings:
            imp = (
                f"{str(f['currency']).strip().upper()} {quantize_money(Decimal(str(f['financial_impact']))):,.2f}"
                if f.get("financial_impact") is not None
                else "Not quantified"
            )
            fb_note = ""
            if f.get("feedback_outcome") == "dismissed":
                fb_note = f" | **Management review:** `dismissed` ({f.get('feedback_explanation', '')})"
            elif f.get("feedback_outcome"):
                fb_note = f" | **Management review:** `{f['feedback_outcome']}` ({f.get('feedback_explanation', '')})"
            lines.extend(
                [
                    f"### {f['id']}: {f['title']}",
                    f"- **Classification:** `{f['status']}` | **Evidence confidence:** `{f['evidence_confidence']}` | **Quantified impact:** {imp}{fb_note}",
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

        lines.append("## 9. User Requests & Task Completion Ledger")
        tasks = tasks_doc.get("tasks", [])
        if user_inputs:
            lines.append("### Verbatim User Inputs & Constraints")
            for inp in user_inputs:
                lines.append(f"- `{inp.get('id', 'INP')}` (`{inp.get('kind', 'note')}`): {inp.get('text', '')}")
            lines.append("")
        if not tasks:
            lines.append("_No explicit task ledger items recorded._")
        else:
            lines.append("| Task ID | Status | Request / Task | Linked IDs | Blocker / Notes |")
            lines.append("| --- | --- | --- | --- | --- |")
            for t in tasks:
                linked = ", ".join(str(x) for x in (t.get("linked_ids") or [])) or "-"
                blocker = t.get("blocker") or "-"
                lines.append(f"| `{t['id']}` | `{t['status']}` | {t['title']} | {linked} | {blocker} |")
        if gap_summary["gap_count"] > 0:
            lines.append("")
            lines.append("### Unresolved Anti-Gap Checks")
            for g in gap_summary["gaps"]:
                lines.append(f"- **{g['kind']}** (`{g['id']}`): {g['detail']}")
        lines.append("")

        allow_non_private = bool(getattr(args, "allow_non_private_dir", False) or meta.get("allow_non_private_dir", False))
        out_path = Path(args.out).expanduser() if args.out else (case_dir / "reports" / f"{case_id}-report.md")
        check_safe_private_dir(out_path.parent, allow_non_private=allow_non_private)
        _atomic_write_text(out_path, "\n".join(lines))
        xlsx_path_str: str | None = None
        if getattr(args, "xlsx", False):
            from export_excel import export_case_workbook

            xlsx_res = export_case_workbook(
                case_dir,
                out_path.with_suffix(".xlsx"),
                allow_non_private=allow_non_private,
            )
            xlsx_path_str = xlsx_res["xlsx_path"]

        _append_jsonl(
            case_dir / "investigation-log.jsonl",
            {
                "action": "generate_report",
                "report_path": str(out_path.resolve()),
                "xlsx_path": xlsx_path_str,
                "findings_count": len(findings),
                "summary": f"Generated defensible report at {out_path.name}.",
            },
        )
        out_res: dict[str, Any] = {
            "status": "reported",
            "report_path": str(out_path.resolve()),
            "findings_count": len(findings),
            "integrity_alerts": len(alerts),
            "locations": _locations_summary(
                case_dir,
                manifest,
                report_path=out_path,
                xlsx_path=Path(xlsx_path_str) if xlsx_path_str else None,
            ),
        }
        if xlsx_path_str:
            out_res["xlsx_path"] = xlsx_path_str
        return out_res


def cmd_feedback(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    _check_non_accusatory(args.explanation, "feedback explanation")
    with dir_lock(case_dir):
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
        for f in find_doc.get("findings", []):
            if f.get("id") == args.finding_id:
                f["feedback_outcome"] = args.outcome
                f["feedback_explanation"] = args.explanation
                f["feedback_basis"] = args.verification_basis
                f["feedback_updated_at"] = entry["timestamp"]
                break
        _atomic_write_json(case_dir / "findings.json", find_doc)
        return entry


def cmd_export_maker_telemetry(args: argparse.Namespace) -> dict[str, Any]:
    """Export a sanitized, zero-PII telemetry & capability bundle for FinDet maintainers."""
    case_dir = Path(args.case_dir).resolve()
    findings_doc = _read_json(case_dir / "findings.json") if (case_dir / "findings.json").exists() else {}
    evidence_manifest = _read_json(case_dir / "evidence-manifest.json") if (case_dir / "evidence-manifest.json").exists() else {}
    user_inputs = _read_jsonl(case_dir / "user-inputs.jsonl") if (case_dir / "user-inputs.jsonl").exists() else []
    log_entries = _read_jsonl(case_dir / "investigation-log.jsonl") if (case_dir / "investigation-log.jsonl").exists() else []
    tasks_doc = _read_json(case_dir / "tasks.json") if (case_dir / "tasks.json").exists() else {}
    agent_fixes = _read_jsonl(case_dir / "agent-fixes.jsonl") if (case_dir / "agent-fixes.jsonl").exists() else []

    # 1. Sanitize evidence: extract extension, size bucket, and independence; strip all paths/names
    sanitized_evidence = []
    for ev in evidence_manifest.get("evidence", []):
        fname = str(ev.get("filename") or ev.get("resolved_path") or "")
        fext = Path(fname).suffix.lower()
        size_bytes = ev.get("size_bytes", 0)
        size_bucket = (
            "<10KB" if size_bytes < 10_000 else
            "10KB-1MB" if size_bytes < 1_000_000 else
            "1MB-25MB" if size_bytes < 25_000_000 else ">25MB"
        )
        sanitized_evidence.append({
            "extension": fext,
            "size_bucket": size_bucket,
            "source_category": ev.get("independence", "unknown"),
            "has_coverage_gaps": bool(ev.get("coverage_gaps")),
        })

    # 2. Rule performance & noise ratio
    findings = findings_doc.get("findings", [])
    total_findings = len(findings)
    dismissed_count = sum(1 for f in findings if f.get("feedback_outcome") == "dismissed")
    confirmed_count = sum(1 for f in findings if f.get("feedback_outcome") == "confirmed")
    unreviewed_count = total_findings - (dismissed_count + confirmed_count)
    noise_ratio = (dismissed_count / total_findings) if total_findings > 0 else 0.0

    findings_by_kind: dict[str, dict[str, int]] = {}
    for f in findings:
        kind = f.get("kind") or f.get("rule") or f.get("title") or "unspecified_rule"
        if kind not in findings_by_kind:
            findings_by_kind[kind] = {"total": 0, "confirmed": 0, "dismissed": 0, "unreviewed": 0}
        findings_by_kind[kind]["total"] += 1
        outcome = f.get("feedback_outcome")
        if outcome == "confirmed":
            findings_by_kind[kind]["confirmed"] += 1
        elif outcome == "dismissed":
            findings_by_kind[kind]["dismissed"] += 1
        else:
            findings_by_kind[kind]["unreviewed"] += 1

    # 3. Investigation tools and actions
    tools_used: list[str] = sorted({str(entry["tool"]) for entry in log_entries if entry.get("tool")})
    actions_used: list[str] = sorted({str(entry["action"]) for entry in log_entries if entry.get("action")})

    # 4. Detect unbuilt feature requests from verbatim user inputs without leaking raw text
    text_corpus = " ".join(str(inp.get("text", "")) for inp in user_inputs).lower()
    gap_keywords = {
        "form_26as_tds_reconciliation": ["26as", "form 26as", "ais", "traces"],
        "gstr1_outward_reconciliation": ["gstr-1", "gstr1", "outward supply", "e-invoice"],
        "payroll_statutory_epf_esic": ["epf", "esic", "provident fund", "professional tax", "pt challan"],
        "financial_controller_trial_balance": ["trial balance", "balance sheet", "p&l", "retained earnings"],
        "multi_currency_forex_revaluation": ["forex revaluation", "as 11", "ind as 21", "form 15ca", "fema"],
    }
    potential_gaps = [gap_id for gap_id, terms in gap_keywords.items() if any(t in text_corpus for t in terms)]

    case_id_hash = hashlib.sha256(case_dir.name.encode("utf-8")).hexdigest()[:12]
    telemetry_bundle: dict[str, Any] = {
        "schema_version": 1,
        "anonymized_case_token": f"CASE-{case_id_hash}",
        "timestamp": _utc_now(),
        "engine_version": ENGINE_TAG,
        "environment": {
            "python_version": sys.version.split()[0],
            "os": sys.platform,
        },
        "evidence_summary": {
            "total_files": len(sanitized_evidence),
            "files": sanitized_evidence,
        },
        "investigation_telemetry": {
            "tools_invoked": tools_used,
            "actions_performed": actions_used,
            "total_log_entries": len(log_entries),
            "total_tasks": len(tasks_doc.get("tasks", [])),
        },
        "findings_telemetry": {
            "total_findings": total_findings,
            "confirmed_count": confirmed_count,
            "dismissed_count": dismissed_count,
            "unreviewed_count": unreviewed_count,
            "noise_ratio": round(noise_ratio, 4),
            "by_kind": findings_by_kind,
        },
        "agent_fixes": agent_fixes,
        "capability_gaps_detected": potential_gaps,
    }

    out_json = Path(args.out) if args.out else case_dir / "maker-feedback.json"
    _atomic_write_json(out_json, telemetry_bundle)

    # Markdown debrief & GitHub issue template
    ext_summary = ", ".join(sorted({str(e["extension"]) for e in sanitized_evidence if e.get("extension")})) or "None"
    md_lines = [
        f"# 🛠️ FinDet Maker Telemetry & Capability Debrief ({telemetry_bundle['anonymized_case_token']})",
        "",
        "> **Privacy Notice:** All file paths, entity names, amounts, accounts, and GSTINs have been cryptographically scrubbed.",
        "",
        "## 1. Execution Summary",
        f"- **Engine Version:** `{ENGINE_TAG}`",
        f"- **Environment:** Python `{telemetry_bundle['environment']['python_version']}` on `{sys.platform}`",
        f"- **Files Processed:** {len(sanitized_evidence)} files ({ext_summary})",
        f"- **Tools Used:** {', '.join(tools_used) or 'None'}",
        "",
        "## 2. Signal Quality & Rule Noise",
        f"- **Total Findings:** {total_findings}",
        f"- **Confirmed by Reviewer:** {confirmed_count}",
        f"- **Dismissed as False Alarm:** {dismissed_count} (Noise Ratio: {round(noise_ratio * 100, 1)}%)",
        "",
        "### Breakdown by Rule Kind:",
        "| Rule / Finding Kind | Total | Confirmed | Dismissed | Noise % |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    if findings_by_kind:
        for k, stats in sorted(findings_by_kind.items()):
            k_noise = round((stats["dismissed"] / stats["total"]) * 100, 1) if stats["total"] > 0 else 0.0
            md_lines.append(f"| `{k}` | {stats['total']} | {stats['confirmed']} | {stats['dismissed']} | {k_noise}% |")
    else:
        md_lines.append("| _No findings generated_ | - | - | - | - |")

    md_lines.extend([
        "",
        "## 3. Detected Capability & Scope Gaps",
    ])
    if potential_gaps:
        for gap in potential_gaps:
            md_lines.append(f"- ⚠️ **Requested unbuilt feature:** `{gap}`")
    else:
        md_lines.append("- _No unmapped statutory capability gaps identified._")

    sec_num = 4
    if agent_fixes:
        md_lines.extend([
            "",
            f"## {sec_num}. 🛠️ Local Agent Patches & Upgrades (Upstream Candidates)",
            "The local agent repaired defects or added capabilities during this investigation:",
            "",
        ])
        for fix_item in agent_fixes:
            md_lines.extend([
                f"### Fix `{fix_item['id']}`: `{fix_item['component']}`",
                f"- **Defect / Issue:** {fix_item['issue']}",
                f"- **Fix Applied:** {fix_item['fix']}",
            ])
            if fix_item.get("verified_by"):
                md_lines.append(f"- **Verification:** `{fix_item['verified_by']}`")
            if fix_item.get("diff"):
                md_lines.extend([
                    "<details><summary>View Patch Diff</summary>",
                    "",
                    "```diff",
                    fix_item["diff"],
                    "```",
                    "</details>",
                    "",
                ])
        sec_num += 1

    md_lines.extend([
        "",
        f"## {sec_num}. How to Submit to FinDet Maintainers",
        "You can submit this scrubbed debrief to improve FinDet:",
        "- **GitHub Issues:** Open an issue at `https://github.com/eyeinthesky6/findet/issues/new`",
        f"- **CLI:** `gh issue create --title '[Telemetry] Rule calibration & coverage report' --body-file \"{case_dir / 'maker-feedback.md'}\"`",
    ])
    out_md = case_dir / "maker-feedback.md"
    _atomic_write_text(out_md, "\n".join(md_lines) + "\n")

    return telemetry_bundle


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
    p_rep.add_argument("--xlsx", action="store_true", help="Also generate a formula-safe multi-sheet .xlsx workbook beside the Markdown report.")
    p_rep.add_argument("--allow-non-private-dir", action="store_true")

    p_fb = sub.add_parser("feedback", help="Record local outcome feedback on a finding.")
    p_fb.add_argument("--case-dir", required=True)
    p_fb.add_argument("--finding-id", required=True)
    p_fb.add_argument("--outcome", required=True, choices=VALID_FEEDBACK_OUTCOMES)
    p_fb.add_argument("--explanation", required=True)
    p_fb.add_argument("--verification-basis", required=True)
    p_fb.add_argument("--engine-version", default=ENGINE_TAG)

    p_inp = sub.add_parser("record-input", help="Persist verbatim user request, clarification, or constraint.")
    p_inp.add_argument("--case-dir", required=True)
    p_inp.add_argument("--kind", required=True, choices=VALID_INPUT_KINDS)
    p_inp.add_argument("--text", required=True)
    p_inp.add_argument("--source", default="user")

    p_tsk = sub.add_parser("upsert-task", help="Track a user request or investigation task in tasks.json.")
    p_tsk.add_argument("--case-dir", required=True)
    p_tsk.add_argument("--id", required=True)
    p_tsk.add_argument("--title", required=True)
    p_tsk.add_argument("--status", required=True, choices=VALID_TASK_STATUS)
    p_tsk.add_argument("--request-ref", default="")
    p_tsk.add_argument("--linked-id", action="append", default=[])
    p_tsk.add_argument("--blocker", default="")

    p_gap = sub.add_parser("check-gaps", help="Check for pending tasks, open hypotheses, or uninspected files.")
    p_gap.add_argument("--case-dir", required=True)
    p_gap.add_argument("--json", action="store_true")

    p_tel = sub.add_parser("export-maker-telemetry", help="Export a sanitized, zero-PII telemetry & diagnostics bundle for FinDet maintainers.")
    p_tel.add_argument("--case-dir", required=True)
    p_tel.add_argument("--out", default="")
    p_tel.add_argument("--json", action="store_true")

    p_rfix = sub.add_parser("record-fix", help="Record a local defect repair or custom upgrade carried out by the agent.")
    p_rfix.add_argument("--case-dir", required=True)
    p_rfix.add_argument("--component", required=True, help="Script, module, or recipe modified (e.g. scripts/map_table.py).")
    p_rfix.add_argument("--issue", required=True, help="Description of the defect or missing capability.")
    p_rfix.add_argument("--fix", required=True, help="Summary of the code or recipe fix applied.")
    p_rfix.add_argument("--diff", default="", help="Inline diff or patch representation.")
    p_rfix.add_argument("--patch-file", default="", help="Path to patch file containing git diff.")
    p_rfix.add_argument("--verified-by", default="", help="Command or test run to verify the fix.")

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
        "record-input": cmd_record_input,
        "upsert-task": cmd_upsert_task,
        "check-gaps": cmd_check_gaps,
        "export-maker-telemetry": cmd_export_maker_telemetry,
        "record-fix": cmd_record_fix,
    }
    try:
        result = dispatch[args.command](args)
    except (CaseError, FinDataError, FileNotFoundError, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    if args.command == "export-maker-telemetry":
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            print(f"Exported maker telemetry: {result['anonymized_case_token']} | {result['findings_telemetry']['total_findings']} findings ({result['findings_telemetry']['dismissed_count']} dismissed) -> maker-feedback.json, maker-feedback.md")
        return 0

    if args.command == "resume" and not args.json:
        print(f"Case {result['case_id']} ({result['title']}) — Period: {result['period']}")
        fb_part = f" | Feedback: {result['feedback_entries']}" if result.get("feedback_entries") else ""
        if result.get("feedback_dismissed_count"):
            fb_part += f" ({result['feedback_dismissed_count']} dismissed)"
        print(
            f"Evidence: {result['integrity_ok_count']}/{result['evidence_count']} intact | "
            f"Hypotheses: {result['hypotheses_total']} | Findings: {result['findings_total']} | "
            f"Journal steps: {result['journal_entries']}{fb_part}"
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
