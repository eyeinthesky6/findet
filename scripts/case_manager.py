#!/usr/bin/env python3
"""Authoritative local case-state manager for FinDet investigations.

Manages the single-owner case workspace outside Git and cloud-synced folders:
  CASE.md, plan.md, evidence-manifest.json, hypotheses.json,
  investigation-log.jsonl, findings.json (including feedback history), working/, reports/

Uses Python 3.9+ standard library only, UTF-8 I/O, atomic state updates,
Decimal-safe impact aggregation, and read-only SHA-256 verification of sources.
"""

from __future__ import annotations

import argparse
import csv
import errno
import hashlib
import html
import io
import json
import os
import re
import sqlite3
import stat
import sys
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from state_store import FinDetStateStore
from uuid import uuid4

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from finverify import validate_evidence_verification
from workspace_memory import indexable as memory_indexable, record_case as record_workspace_memory
from finmath import (
    CURRENCY_CODE_PATTERN,
    ENGINE_TAG,
    FinDataError,
    VALID_CONFIDENCE,
    VALID_FINDING_STATUS,
    atomic_write_bytes,
    atomic_write_text,
    configured_workspace,
    fmt_report_amount,
    iter_jsonl_lines,
    load_json_object,
    load_records,
    parse_decimal,
    protect_inputs,
    read_csv_rows,
    read_text_auto,
    sha256_file,
    workspace_output_path,
    workspace_write_path,
    workspace_write_scope,
)
from checks import CONTROL_GAP_TYPES, CREDIT_SOURCE_TYPES
from founder_report import (
    CASH_PROJECTIONS,
    COMMON_CAUSE_OUTCOMES,
    DEFAULT_QUEUE_LIMIT,
    common_cause_rows,
    incident_numbers,
    render_audit_coverage,
    render_common_causes,
    render_founder_overview,
)
from incidents import (
    active_finding,
    connection_reference,
    decision_reference,
    evidence_source_index,
    has_independent_operational_sources,
    incident_reference,
    operational_review_key,
)
from jurisdictions import normalize_review_scope
from security_guard import DEFAULT_MAX_DUCKDB_FILE_BYTES, validate_safe_input_file

SCHEMA_VERSION = "1.0"
VALID_INDEPENDENCE = (
    "independent_operational",
    "independent_financial",
    "internal_accounting",
    "unverified",
)
PAYOUT_EVIDENCE_ROLES = ("vendor_payment", "vendor_master_baseline", "vendor_bank_change_log")
SUPPLIER_CREDIT_ACTION = "verify_supplier_credit"
VALID_HYPOTHESIS_STATUS = (
    "open",
    "supported",
    "weakened",
    "refuted",
    "insufficient_evidence",
)
VALID_FEEDBACK_OUTCOMES = ("confirmed", "dismissed", "unresolved", "unknown")
VALID_INPUT_KINDS = ("concern", "clarification", "constraint", "approval", "follow_up", "request")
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


# 'Forge' in a name or a trade is not an accusation. 'Forging invoices' is.
_FORGED_RECORD = (r"(?:\w+\W+){0,3}?(?:invoices?|bills?|receipts?|signatures?|documents?|che(?:que|ck)s?|records?|papers?|vouchers?|statements?"
                  r"|stamps?|approvals?|entr(?:y|ies)|certificates?|books|accounts)\b")
_FORGE_TRADE = (r"(?:shop|unit|press|works?|business|division|trade|plant|jobs?|orders?|sales|income|revenue|costs?|charges|department|machines?"
                r"|presses|customers?)\b")


def accusatory_term(text: str, business: str = "") -> str:
    """The first word that accuses someone. The recorded name of the business is a name, not a statement about anyone."""
    text = text or ""
    if business.strip() and business != business.lower() and not _ACCUSATORY_RE.fullmatch(business.strip()):
        text = re.sub(rf"(?<!\w){re.escape(business.strip())}(?!\w)", " ", text)
    for match in _ACCUSATORY_RE.finditer(text):
        if match[0].casefold() in {"forge", "forging"}:
            before, after = text[:match.start()], text[match.end():]
            record = re.match(r"\W+" + _FORGED_RECORD, after, re.I)
            named = match[0].istitle() and (re.search(r"\b[A-Z][\w&'.-]*[ ]$", before) or re.match(r"[ ][A-Z]", after))
            place = match[0].casefold() == "forge" and re.search(r"\b(?:the|a|our|your|its|this|each|per)\s+$", before, re.I)
            if not record and (named or place or re.match(r"\s+" + _FORGE_TRADE, after, re.I)):
                continue
        return match[0]
    return ""


def company_name_key(name: str) -> str:
    """One spelling for comparing company names: capital letters, spacing and punctuation do not matter. Letters do."""
    folded = unicodedata.normalize("NFKC", str(name or "")).casefold()
    return " ".join("".join(" " if unicodedata.category(c)[0] in "PZC" else c for c in folded).split())


def same_company(first: str, second: str) -> bool:
    key = company_name_key(first)
    return key == company_name_key(second) if key else str(first or "").strip() == str(second or "").strip()


def _older_company_slug(name: str) -> str:
    """The id that earlier versions gave this name. It dropped every letter outside a to z."""
    return re.sub(r"[^a-z0-9._-]+", "-", str(name).lower()).strip("-")


def company_slug(name: str, *, keep: str = "", limit: int = 0) -> str:
    """A readable id for a company. A short code stands in for anything dropped, so two names do not share an id."""
    folded = unicodedata.normalize("NFKC", str(name)).casefold()
    slug = re.sub(rf"[^a-z0-9{re.escape(keep)}]+", "-", folded).strip("-")
    key = company_name_key(name) or folded
    if not slug or re.search(r"[^a-z0-9 ]", key) or (limit and len(slug) > limit):
        short = slug[:limit - 9] if limit else slug
        slug = f"{short.strip('-') or 'company'}-{hashlib.sha256(key.encode()).hexdigest()[:8]}"
    return slug


def company_case_names(business: str) -> tuple[str, ...]:
    """The folder names, without the period, that this business can have. The second is from earlier versions."""
    older = re.sub(r"[^a-z0-9]+", "-", business.casefold()).strip("-")[:40] or "company"
    return tuple(dict.fromkeys((company_slug(business, limit=40), older)))


def company_id_for(business: str, store_dir: str | Path = "") -> str:
    """The id for a company named only by its business name. The plain id is kept unless it is empty or another company has it."""
    plain, full = _older_company_slug(business), company_slug(business, keep="._-")
    if not plain:
        return full
    folder = store_dir or configured_workspace()
    if folder:
        from state_store import FinDetStateStore, resolve_state_db_path

        if resolve_state_db_path(folder, create_dir=False).is_file():
            holder = FinDetStateStore(folder, read_only=True).company_names().get(plain, "")
            if holder and not same_company(holder, business):
                # 'Traders' and a name that earlier versions shortened to 'traders' are two companies.
                return full if full != plain else f"{plain}-{hashlib.sha256(company_name_key(business).encode()).hexdigest()[:8]}"
    return plain


class CaseError(ValueError):
    """Domain or validation error raised by case_manager."""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


_utc_now = utc_now
_LOCK_TLS = threading.local()


@contextmanager
def dir_lock(target_dir: Path, timeout_sec: float = 10.0) -> Iterator[None]:
    """Cross-process advisory directory lock with thread-local reentrancy."""
    resolved = workspace_write_path(target_dir)
    with _dir_lock(resolved, timeout_sec):
        # Case writes stay confined to the case. Flush journal projections only
        # after leaving that narrower scope, still under the outer case lock.
        outer = getattr(_LOCK_TLS, "index_queue", None) is None
        if outer:
            _LOCK_TLS.index_queue = {}
        try:
            with workspace_write_scope(resolved):
                yield
        finally:
            if outer:
                pending = _LOCK_TLS.index_queue
                del _LOCK_TLS.index_queue
                for case, (manifest, entries) in pending.items():
                    record_workspace_memory(case, manifest, entries)


@contextmanager
def _dir_lock(resolved: Path, timeout_sec: float) -> Iterator[None]:
    held: set[tuple[int, str]] = getattr(_LOCK_TLS, "held", set())
    _LOCK_TLS.held = held
    key = (os.getpid(), os.path.normcase(str(resolved)))
    if key in held:
        yield
        return

    resolved.mkdir(parents=True, exist_ok=True)
    lock_path = resolved / ".findet.lock"
    if workspace_write_path(lock_path) != lock_path:
        raise CaseError(f"Workspace lock must be a local file: {lock_path}.")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(lock_path, flags, 0o600)
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
            raise CaseError(f"Workspace lock must be a regular file with no other links: {lock_path}.")
        if opened.st_size:
            raise CaseError(
                f"A legacy workspace lock exists at '{lock_path}'. Finish any older FinDet session for this case "
                "or let the older version clear its lock before upgrading."
            )

        deadline = time.monotonic() + timeout_sec
        while True:
            try:
                if sys.platform == "win32":
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                if time.monotonic() >= deadline:
                    raise CaseError(f"Timed out waiting for workspace lock '{lock_path}'.") from None
                time.sleep(0.05)
        held.add(key)
        try:
            yield
        finally:
            held.remove(key)
    finally:
        # Keep the file in place so waiting processes always lock the same file.
        os.close(fd)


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


def _append_jsonl(path: Path, record: dict[str, Any]) -> dict[str, Any]:
    """Commit a complete log record while the caller holds the case lock."""
    path = workspace_write_path(path)
    if path.exists():
        if path.stat().st_nlink > 1:
            raise CaseError(f"Case journal cannot be a hard link: {path}.")
        previous = path.read_bytes()
    else:
        previous = b""
    if previous and not previous.endswith((b"\n", b"\r")):
        previous += b"\n"
    entry = dict(record)
    entry.setdefault("timestamp", _utc_now())
    if path.name == "investigation-log.jsonl" and memory_indexable(entry):
        entry["memory_run_id"] = uuid4().hex
    line = (json.dumps(entry, ensure_ascii=False, default=_json_default) + "\n").encode("utf-8")
    atomic_write_bytes(path, previous + line)
    return entry


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    for idx, line in iter_jsonl_lines(path.read_text(encoding="utf-8")):
        try:
            records.append(json.loads(line, parse_float=Decimal))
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


def _check_non_accusatory(text: str, field_name: str, business: str = "") -> None:
    if term := accusatory_term(text, business):
        raise CaseError(
            f"Disallowed accusatory phrasing '{term}' in {field_name}. "
            "Describe observable record facts and evidence statuses without accusing individuals. "
            "If the term is part of a business name, keep the exact name in the business field "
            "and attribute the observation to the source record in the narrative."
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
        "workspace_dir": str(configured_workspace() or resolved),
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


def source_schema_headers(path: Path) -> list[str]:
    """Extract sorted normalized column headers for tabular files without altering originals."""
    suffix = path.suffix.lower()
    cols: set[str] = set()
    try:
        if suffix in {".csv", ".tsv"}:
            text, _ = read_text_auto(path)
            reader = csv.reader(io.StringIO(text, newline=""), delimiter="\t" if suffix == ".tsv" else ",")
            for row in reader:
                cleaned = {" ".join(str(cell).strip().lower().split()) for cell in row if str(cell).strip()}
                if cleaned:
                    cols = cleaned
                    break
        elif suffix in {".jsonl", ".ndjson"}:
            text, _ = read_text_auto(path)
            for item in iter_jsonl_lines(text):
                if isinstance(item, dict):
                    cols = {
                        " ".join(str(k).strip().lower().split())
                        for k in item
                        if str(k).strip() and not str(k).startswith("_source_") and str(k) != "_sheet"
                    }
                    break
        elif suffix == ".json":
            text, _ = read_text_auto(path)
            data = json.loads(text)
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict):
                        cols = {
                            " ".join(str(k).strip().lower().split())
                            for k in item
                            if str(k).strip() and not str(k).startswith("_source_") and str(k) != "_sheet"
                        }
                        break
        elif suffix in {".xlsx", ".xlsm", ".ods"} and path.stat().st_size <= 4 * 1024 * 1024:
            rows = load_records(path)
            if rows and isinstance(rows[0], dict):
                cols = {
                    " ".join(str(k).strip().lower().split())
                    for k in rows[0]
                    if str(k).strip() and not str(k).startswith("_source_") and str(k) != "_sheet"
                }
    except (FinDataError, OSError, UnicodeDecodeError, json.JSONDecodeError, csv.Error, ValueError):
        return []
    return sorted(cols)


def source_schema_fingerprint(path: Path) -> str:
    """Return a deterministic schema fingerprint for tabular evidence, or empty string otherwise."""
    headers = source_schema_headers(path)
    if not headers:
        return ""
    payload = json.dumps(
        {"columns": headers, "ext": path.suffix.lower()},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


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
            return sum(1 for _ in iter_jsonl_lines(text))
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


def largest_active_impact_by_currency(findings: list[dict[str, Any]]) -> dict[str, Decimal]:
    largest: dict[str, Decimal] = {}
    for finding in findings:
        currency = str(finding.get("currency") or "").strip().upper()
        amount = _parse_impact(finding.get("financial_impact"))
        if currency and amount is not None and active_finding(finding):
            largest[currency] = max(largest.get(currency, amount), amount, key=lambda n: (abs(n), n))
    return largest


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
        "- **Owner decisions:** This opening brief records a question. A completed review or assigned task "
        "does not establish agreement. Check the matching owner response in FinDet before attributing a decision.\n"
        f"- **Cloud-Model Processing Disclosure:** {disclosure_note} "
        "Original evidence stays read-only on disk. Optional product feedback shares only approved categories. Cloud-hosted agent sessions may transmit inspected excerpts to the configured model provider.\n\n"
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
    if "engine" not in record:
        # Version provenance on every journal entry: after an upgrade, agents
        # compare entry engines with the current ENGINE_TAG to decide which
        # past work needs re-verification (see references/upgrade-impact.md).
        record = {"engine": ENGINE_TAG, **record}
    with dir_lock(case_dir):
        entry = _append_jsonl(case_dir / "investigation-log.jsonl", record)
    if configured_workspace() is not None and memory_indexable(entry):
        try:
            manifest = _read_json(case_dir / "evidence-manifest.json")
        except (OSError, ValueError):
            return  # A committed case journal can be indexed after the manifest is repaired.
        pending = getattr(_LOCK_TLS, "index_queue", None)
        if pending is None:
            record_workspace_memory(case_dir, manifest, [entry])
        else:
            pending.setdefault(case_dir, (manifest, []))[1].append(entry)


def moved_case_file(case_dir: Path, recorded: str | Path) -> Path:
    """Where a file that this case recorded is now. A moved workspace changes only the folders above the case.

    This finds the file and proves nothing about it. Callers compare the recorded checksum before they rely on it."""
    path, case = Path(recorded).expanduser(), case_dir.resolve()
    if not path.is_relative_to(case):
        parts = re.split(r"[\\/]+", str(recorded))
        for index, part in enumerate(parts):
            if part in {"working", "reports"} and ".." not in parts[index:]:
                here = case.joinpath(*parts[index:])
                if here.is_file() and here.resolve().is_relative_to(case):
                    return here
    return path


def investigation_binding(manifest: dict[str, Any]) -> str:
    """Tie check history to a business and scope without copying its name into each event."""
    meta = manifest["case_meta"]
    fields = [manifest["case_id"], manifest.get("company_id"), meta.get("business"),
              meta.get("period"), meta.get("review_scope")]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def replaced_evidence(manifest: dict[str, Any], path: str) -> dict[str, Any] | None:
    """The current registered version of a file that was corrected or added to in place, when its bytes are still the registered ones."""
    versions = [ev for ev in manifest.get("evidence", []) if ev.get("resolved_path") == path]
    current = [ev for ev in versions if not ev.get("superseded_by")]
    if len(versions) < 2 or len(current) != 1 or _verify_evidence_integrity({"evidence": current})[0]["integrity"] != "ok":
        return None
    replaced: dict[str, Any] = current[0]
    return replaced


def settled_versions(manifest: dict[str, Any], journal: list[dict[str, Any]], findings: list[dict[str, Any]] | None = None) -> set[str]:
    """Earlier versions of a file that no saved work still rests on, because each step that read the file ran again on the later version."""
    settled = set()
    for ev in manifest.get("evidence", []):
        if not ev.get("superseded_by") or not (current := replaced_evidence(manifest, ev["resolved_path"])):
            continue
        since = current["registered_at"]
        last: dict[str, bool] = {}
        for entry in journal:
            ids = {*(entry.get("evidence_ids") or []), (entry.get("calculation") or {}).get("evidence_id")}
            if entry.get("action") in {"add_evidence", "register_evidence"} or not (ids & {ev["evidence_id"], current["evidence_id"]}
                                                                or ev["resolved_path"] in _collect_strings(entry.get("inputs"))):
                continue
            step = f"{entry.get('action')} {entry.get('tool')}"
            last[step] = ev["evidence_id"] not in ids and str(entry.get("timestamp") or "") >= since
        told = [f for f in findings or [] if str(f.get("updated_at") or "") < since
                and (ev["evidence_id"] in (text := json.dumps(f, ensure_ascii=False, default=str)) or ev["filename"] in text)]
        if all(last.values()) and not told:
            settled.add(ev["evidence_id"])
    return settled


def read_check_receipt(path: str, case_dir: str, check: str) -> tuple[dict[str, Any], dict[str, str]]:
    """Read a saved check result and, for a case, check its recorded output hash."""
    receipt = Path(path).expanduser().resolve()
    raw = receipt.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if case_dir:
        case = Path(case_dir).expanduser()
        journal = _read_jsonl(case / "investigation-log.jsonl")
        latest: dict[str, Any] = next((entry for entry in reversed(journal) if entry.get("action") == f"verify_{check}"), {})
        outputs = latest.get("outputs") or {}
        if not outputs.get("out_file") or moved_case_file(case, outputs["out_file"]).resolve() != receipt or outputs.get("out_sha256") != digest:
            raise FinDataError(f"Use the case's latest saved {check} result, or rerun {check}.")
        inputs = set(latest.get("inputs") or [])
        manifest = _read_json(case / "evidence-manifest.json")
        registered = [row for row in manifest.get("evidence", []) if row.get("resolved_path") in inputs and not (
            # The check ran again after this version was replaced.
            row.get("superseded_by") and (later := replaced_evidence(manifest, row["resolved_path"]))
            and str(latest.get("timestamp") or "") >= later["registered_at"])]
        if any(row["integrity"] != "ok" for row in _verify_evidence_integrity({"evidence": registered})):
            raise FinDataError(f"A registered source used by {check} changed or is missing. Refresh the source and rerun the check.")
    doc = json.loads(raw)
    if not isinstance(doc, dict):
        raise FinDataError(f"Supply the JSON output from {check}.")
    return doc, {"path": str(receipt), "sha256": digest}


def _first_input_if_unused(case_dir: Path) -> dict[str, Any] | None:
    """The owner's first question in a case whose opening was cut short. None when the folder already holds work."""
    for name, key in (("hypotheses.json", "hypotheses"), ("findings.json", "findings"), ("tasks.json", "tasks")):
        if (case_dir / name).exists() and _read_json(case_dir / name).get(key):
            return None
    if (case_dir / "feedback.jsonl").exists() or any(
            path.is_file() for name in ("working", "reports") for path in (case_dir / name).rglob("*")):
        return None
    inputs = _read_jsonl(case_dir / "user-inputs.jsonl")
    return None if len(inputs) > 1 else inputs[0] if inputs else {}


def cmd_init(args: argparse.Namespace, *, finish_interrupted: bool = False) -> dict[str, Any]:
    case_id = _validate_case_id(args.case_id)
    if getattr(args, "department_month", False):
        if not all(str(v or "").strip() for v in (args.scope_json, args.store_dir, args.company_id)):
            raise CaseError("Supply --scope-json, --store-dir and --company-id for a monthly department case.")
        month_scope = normalize_review_scope(load_json_object(args.scope_json))
        if (month_scope["period"] != args.period
                or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", args.period) or args.period.startswith("0000")):
            raise CaseError("Use the same calendar month (YYYY-MM) for the period and review scope.")
    workspace = configured_workspace() or Path.cwd().resolve()
    case_dir = workspace_write_path(args.case_dir) if args.case_dir else workspace_write_path(workspace / "findet-cases" / case_id, within=workspace)
    warnings = check_safe_private_dir(case_dir, allow_non_private=args.allow_non_private_dir)
    authorized_roots = [str(Path(r).expanduser().resolve()) for r in args.authorized_root]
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
    }
    if scope_path := str(getattr(args, "scope_json", "") or "").strip():
        scope = normalize_review_scope(load_json_object(scope_path))
        if scope["period"] != str(args.period).strip():
            raise CaseError("The case period must match the review scope period.")
        meta["review_scope"] = scope
    request_hash = hashlib.sha256(json.dumps(meta, sort_keys=True).encode("utf-8")).hexdigest()
    store_dir_raw = str(getattr(args, "store_dir", "") or "").strip()
    store_dir_resolved = str(Path(store_dir_raw).expanduser().resolve()) if store_dir_raw else ""
    company_id_raw = str(getattr(args, "company_id", "") or "").strip()
    if store_dir_resolved and not company_id_raw:
        company_id_raw = company_id_for(args.business, store_dir_resolved) if args.business else _older_company_slug(case_id) or case_id
    with dir_lock(case_dir):
        manifest_path = case_dir / "evidence-manifest.json"
        journal_path = case_dir / "investigation-log.jsonl"
        if manifest_path.exists():
            raise CaseError(
                f"Case already exists at '{case_dir}'. Use 'resume' or choose a new case directory."
            )
        if journal_path.exists():
            journal = _read_jsonl(journal_path)
            opened = len(journal) == 1 and journal[0].get("action") == "init" and journal[0].get("case_id") == case_id
            if opened and finish_interrupted and journal[0].get("init_request_sha256") != request_hash:
                # A stop between the journal and the manifest leaves an empty case. Another question for it may finish opening it.
                first = _first_input_if_unused(case_dir)
                opened = first is not None and (not first or (same_company(first.get("business", ""), args.business)
                                                              and first.get("period") == args.period))
                if opened and first:
                    meta.update(concern=first["text"], objective=first.get("objective") or first["text"])
            elif opened:
                opened = journal[0].get("init_request_sha256") == request_hash
            if not opened:
                raise CaseError("Case directory already contains an investigation or a different setup. Use the original init arguments or a new directory.")
            now = journal[0]["timestamp"]
        else:
            reserved = ("CASE.md", "plan.md", "hypotheses.json", "findings.json", "tasks.json", "user-inputs.jsonl", "feedback.jsonl")
            if any((case_dir / name).exists() for name in reserved):
                raise CaseError("Case directory already contains state files. Choose a new directory to initialize.")
            now = _utc_now()
            entry = {
                "timestamp": now,
                "action": "init",
                "case_id": case_id,
                "init_request_sha256": request_hash,
                "summary": f"Initialized case '{args.title}' covering period {args.period}.",
                "authorized_roots": authorized_roots,
                "warnings": warnings,
            }
            _atomic_write_text(journal_path, json.dumps(entry, ensure_ascii=False) + "\n")

        workspace_write_path(case_dir / "working").mkdir(exist_ok=True)
        workspace_write_path(case_dir / "reports").mkdir(exist_ok=True)
        _atomic_write_text(case_dir / "CASE.md", _render_case_md({**meta, "created_at": now}))
        _atomic_write_text(case_dir / "plan.md", _render_plan_md(case_id, []))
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
        _atomic_write_text(
            case_dir / "user-inputs.jsonl",
            json.dumps({
                "timestamp": now,
                "id": "INP-001",
                "kind": "concern",
                "source": "user",
                "text": meta["concern"],
                "period": args.period,
                "business": args.business,
                "objective": meta["objective"],
            }, ensure_ascii=False) + "\n",
        )

        # The manifest makes the new case visible to commands that require initialized state.
        manifest_payload: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "case_id": case_id,
            "case_meta": {**meta, "created_at": now},
            "authorized_roots": authorized_roots,
            "evidence": [],
        }
        if store_dir_resolved:
            manifest_payload["store_dir"] = store_dir_resolved
        if company_id_raw:
            manifest_payload["company_id"] = company_id_raw
        _atomic_write_json(manifest_path, manifest_payload)
    if store_dir_resolved:
        sync_case_to_state_store(case_dir, preserve_existing_company=True)
    init_result: dict[str, Any] = {
        "status": "initialized",
        "case_dir": str(case_dir.resolve()),
        "case_id": case_id,
        "authorized_roots": authorized_roots,
        "locations": _locations_summary(case_dir, {"authorized_roots": authorized_roots}),
        "warnings": warnings,
    }
    if store_dir_resolved:
        init_result["store_dir"] = store_dir_resolved
        init_result["company_id"] = company_id_raw
    init_result["workspace_memory"] = record_workspace_memory(case_dir, manifest_payload)
    return init_result


@contextmanager
def case_turn(case_dir: Path, timeout_sec: float = 60.0) -> Iterator[None]:
    """Let one chat finish its saved answer before another changes the same case."""
    with _dir_lock(workspace_write_path(case_dir), timeout_sec):
        yield


def company_case(root: Path, business: str, period: str, *, question: str, records: Path, case_dir: str | Path = "") -> Path:
    """The case for one company and period, opened if it is new. Two chats that start together share it."""
    shared = workspace_write_path(root / "findet-cases", within=root)
    shared.mkdir(parents=True, exist_ok=True)
    # Windows can report a folder under another name while it is being created, so the paths are also read in turn.
    with case_turn(shared):
        return _open_company_case(root, business, period, question, records, case_dir)


def _open_company_case(root: Path, business: str, period: str, question: str, records: Path, case_dir: str | Path) -> Path:
    if case_dir:
        folders = [workspace_write_path(case_dir, within=root)]
    else:
        ending = "-" + period.replace(" ", "-")
        folders = [workspace_write_path(root / "findet-cases" / _validate_case_id(name + ending), within=root)
                   for name in company_case_names(business)]

    def holder(case: Path) -> str | None:
        manifest = case / "evidence-manifest.json"
        return str(_read_json(manifest)["case_meta"]["business"]) if manifest.exists() else None

    for case in folders[1:]:
        # A folder named by an earlier version is used only for the business that it was opened for.
        if holder(folders[0]) is None and (owner := holder(case)) is not None and same_company(owner, business):
            return case
    case = folders[0]
    if holder(case) is None:
        cmd_init(build_parser().parse_args([
            "init", "--case-dir", str(case), "--case-id", case.name, "--title", "Owner questions", "--period", period,
            "--business", business, "--concern", question, "--objective", question, "--authorized-root", str(records)]),
            finish_interrupted=True)
    if not same_company(owner := holder(case) or "", business):
        raise CaseError(f"The case {case.name} belongs to {owner}. Use that name, or a \"case_dir\" for this business.")
    return case


def _only_grew(path: Path, recorded: dict[str, Any]) -> bool:
    """Whether a text table still starts with every byte that was registered and only gained whole rows after it."""
    size = int(recorded.get("size_bytes") or 0)
    if path.suffix.lower() not in {".csv", ".tsv", ".txt"} or not 0 < size < path.stat().st_size:
        return False
    with path.open("rb") as handle:
        start = handle.read(size)
        following = handle.read(1)
    return hashlib.sha256(start).hexdigest() == recorded["sha256"] and (start[-1:] in b"\r\n" or following in b"\r\n")


def _load_evidence_retrieval(path: Path, case_dir: Path) -> dict[str, str]:
    """Validate the local record of an authorized retrieval, without contacting the source."""
    validate_safe_input_file(path, max_bytes=32768, error_cls=CaseError)
    raw = _read_json(path)
    required = {"mode", "system", "workspace", "source_locator", "scope", "retrieved_at", "coverage"}
    optional = {"approval_ref", "coverage_detail", "source_revision"}
    if not isinstance(raw, dict) or not required <= raw.keys() or raw.keys() - required - optional:
        raise CaseError("Retrieval metadata requires mode, system, workspace, source_locator, scope, retrieved_at, and coverage. "
                        "Optional fields are approval_ref, coverage_detail, and source_revision.")
    if any(not isinstance(value, str) or any(ord(char) < 32 for char in value) or len(value) > 1500 for value in raw.values()):
        raise CaseError("Retrieval metadata fields must be single-line strings of at most 1500 characters.")
    receipt = {key: value.strip() for key, value in raw.items() if value.strip()}
    if required - receipt.keys():
        raise CaseError("Required retrieval metadata fields cannot be empty.")
    if receipt["mode"] not in {"host_connector", "host_api", "computer_use", "user_export"}:
        raise CaseError("Retrieval mode must be host_connector, host_api, computer_use, or user_export.")
    if receipt["coverage"] not in {"complete", "partial", "unknown"}:
        raise CaseError("Retrieval coverage must be complete, partial, or unknown.")
    if receipt["coverage"] != "complete" and not receipt.get("coverage_detail"):
        raise CaseError("Partial or unknown retrieval coverage requires a coverage_detail.")

    def timestamp(value: str) -> datetime:
        try:
            parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
        except ValueError as exc:
            raise CaseError("Retrieval and approval timestamps must use ISO 8601 with a timezone.") from exc
        if parsed.tzinfo is None:
            raise CaseError("Retrieval and approval timestamps must use ISO 8601 with a timezone.")
        return parsed

    retrieved = timestamp(receipt["retrieved_at"])
    if receipt.get("approval_ref") or receipt["mode"] != "user_export":
        approval = next((entry for entry in _read_jsonl(case_dir / "user-inputs.jsonl")
                         if entry.get("id") == receipt.get("approval_ref") and entry.get("kind") == "approval"), None)
        if approval is None:
            raise CaseError("A connected retrieval must reference a recorded case approval with approval_ref.")
        if retrieved < timestamp(approval["timestamp"]):
            raise CaseError("Retrieval timestamp precedes the recorded approval.")
    receipt["retrieved_at"] = retrieved.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return receipt


def cmd_add_evidence(args: argparse.Namespace, *, preserve_existing: bool = False) -> dict[str, Any]:
    """Register a source. A changed file is refused unless it is given as a corrected version, or it only gained rows."""
    corrected, earlier_id = bool(getattr(args, "corrected_version", False)), str(getattr(args, "supersedes_evidence", "") or "").strip()
    if (corrected or earlier_id) and not (args.description or "").strip():
        raise CaseError("Say what was corrected, and who confirmed it, in --description.")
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
        task_id = require_case_task(case_dir, getattr(args, "task_id", ""))
        retrieval_file = getattr(args, "retrieval_json_file", "")
        retrieval = _load_evidence_retrieval(Path(retrieval_file).expanduser(), case_dir) if retrieval_file else None
        roots: list[str] = manifest.get("authorized_roots", [])
        new_root = None
        if not _is_within_roots(resolved, roots):
            exact = getattr(args, "authorize_file", False)
            if not (args.authorize_root or exact):
                raise CaseError(
                    f"Unauthorized path '{resolved}'. It is outside authorized_roots={roots}. "
                    "Confirm access. For a newly authorized file pass --authorize-file. Use --authorize-root only for its authorized folder."
                )
            new_root = str(resolved if exact else resolved.parent)

        sha256 = sha256_file(resolved)
        stat = resolved.stat()
        row_count = _count_rows(resolved)
        schema_fp = source_schema_fingerprint(resolved)
        now = _utc_now()

        evidence_list: list[dict[str, Any]] = manifest.get("evidence", [])
        norm_resolved = os.path.normcase(str(resolved))
        existing = next(
            (e for e in reversed(evidence_list) if os.path.normcase(str(e.get("resolved_path") or "")) == norm_resolved),
            None,
        )
        replaced: dict[str, Any] | None = None
        grew = False
        if existing is not None:
            if existing["sha256"] != sha256:
                if existing.get("role") or existing.get("retrieval"):
                    raise CaseError("Registered evidence has changed. Register the new version at a separate path and preserve the original.")
                grew = _only_grew(resolved, existing)
                if not (corrected or (preserve_existing and grew)):
                    raise CaseError(
                        f"Registered evidence has changed. {resolved.name} is not the version registered on {str(existing['registered_at'])[:10]}. "
                        "If it is an original record, ask the owner whether it was corrected on purpose. If it was, or if it is a working table "
                        "that you corrected, register it with case_manager.py add-evidence --corrected-version, or save it at a separate path and "
                        "use that file. Otherwise restore the original.")
                replaced, existing = existing, None
                if preserve_existing:
                    # The same record with more rows keeps what was already confirmed about its source.
                    args = argparse.Namespace(**{**vars(args), "source_owner": replaced["source_owner"], "independence": replaced["independence"]})
            elif preserve_existing:
                return dict(existing)
        if earlier_id:
            replaced = next((e for e in evidence_list if e["evidence_id"] == earlier_id), None)
            if replaced is None or os.path.normcase(str(replaced["resolved_path"])) == norm_resolved:
                raise CaseError("--supersedes-evidence takes the ID of an earlier version saved in another file. For the same file use --corrected-version.")
            if replaced.get("role") or replaced.get("retrieval"):
                raise CaseError(f"Keep {earlier_id} as it is. Register the new export with its own role or retrieval record.")
            if (existing or {}).get("superseded_by") or replaced.get("superseded_by", (existing or {}).get("evidence_id")) != (existing or {}).get("evidence_id"):
                raise CaseError(f"{earlier_id} or this file already has a later version. Use the latest one.")
        role = getattr(args, "role", "") or (existing or {}).get("role", "")
        saved_credit_scope = (existing or {}).get("credit_scope")
        credit_scope = getattr(args, "credit_scope", None) or saved_credit_scope
        if role in CREDIT_SOURCE_TYPES and (args.independence not in CREDIT_SOURCE_TYPES[role] or not args.source_owner.strip()):
            raise CaseError("Use the required source independence and name the original system or document owner for this credit role.")
        if credit_scope:
            if role not in {"supplier_credit_offset", "supplier_credit_bank"}:
                raise CaseError("--credit-scope applies to supplier offset or bank refund evidence.")
            _credit_scope((*credit_scope, "scope"))
            if saved_credit_scope and credit_scope != saved_credit_scope:
                raise CaseError("Register a new snapshot to change its supplier credit coverage scope.")
        saved_replacements = (existing or {}).get("supersedes_credit_evidence", [])
        replacements = getattr(args, "supersedes_credit_evidence", None) or saved_replacements
        if replacements:
            previous_by_id = {entry["evidence_id"]: entry for entry in evidence_list if entry is not existing}
            if (
                role not in CREDIT_SOURCE_TYPES or len(set(replacements)) != len(replacements)
                or any(
                    (previous_by_id.get(evidence_id, {}).get("role"), previous_by_id.get(evidence_id, {}).get("source_owner"))
                    != (role, args.source_owner) for evidence_id in replacements
                )
                or (existing is not None and replacements != saved_replacements)
            ):
                raise CaseError("A supplier credit correction must use the same evidence role and original source owner.")
            if not args.description.strip() and existing is None:
                raise CaseError("Describe the original source's correction when replacing supplier credit evidence.")
        if existing is not None:
            if args.evidence_id and args.evidence_id != existing["evidence_id"]:
                raise CaseError("An existing evidence file must keep its original evidence ID.")
            if existing.get("role") and role != existing["role"]:
                raise CaseError("An existing evidence file must keep its assigned role.")
            if existing.get("retrieval"):
                if retrieval is not None and retrieval != existing["retrieval"]:
                    raise CaseError("Existing evidence must keep its retrieval record. Register a new snapshot for a new retrieval.")
                retrieval = existing["retrieval"]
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

        coverage_gaps = args.coverage_gaps or (existing or replaced or {}).get("coverage_gaps", "")
        if retrieval and retrieval["coverage"] != "complete":
            gap = f"Retrieval coverage {retrieval['coverage']}: {retrieval['coverage_detail']}"
            if gap not in coverage_gaps:
                coverage_gaps = " ".join(value for value in (coverage_gaps, gap) if value)
        entry: dict[str, Any] = {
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
            "coverage_gaps": coverage_gaps,
            "registered_at": existing["registered_at"] if existing else now,
            "updated_at": now,
        }
        if role:
            entry["role"] = role
        task_ids = set((existing or replaced or {}).get("task_ids", []))
        if task_id:
            task_ids.add(task_id)
        if task_ids:
            entry["task_ids"] = sorted(task_ids)
        if credit_scope:
            entry["credit_scope"] = credit_scope
        if replacements:
            entry["supersedes_credit_evidence"] = replacements
        if retrieval:
            entry["retrieval"] = retrieval
        if schema_fp:
            entry["schema_fingerprint"] = schema_fp
        for link in ("supersedes_evidence", "superseded_by"):
            if (existing or {}).get(link):
                entry[link] = (existing or {})[link]
        if replaced is not None:
            # The earlier entry keeps its checksum, so anything that relied on it still shows as out of date.
            entry["supersedes_evidence"], replaced["superseded_by"] = replaced["evidence_id"], ev_id
        authorized_root = new_root or (existing or {}).get("authorized_root")
        if authorized_root:
            entry["authorized_root"] = authorized_root

        if existing is not None:
            idx = evidence_list.index(existing)
            evidence_list[idx] = entry
        else:
            evidence_list.append(entry)

        manifest["evidence"] = evidence_list
        if new_root:
            manifest["authorized_roots"] = [*roots, new_root]
        _atomic_write_json(case_dir / "evidence-manifest.json", manifest)
        _append_jsonl(
            case_dir / "investigation-log.jsonl",
            {
                "action": "add_evidence",
                "evidence_id": ev_id,
                "path": str(resolved),
                "sha256": sha256,
                "independence": args.independence,
                **({"authorized_root": authorized_root} if authorized_root else {}),
                **({"task_id": task_id} if task_id else {}),
                **({"retrieval": retrieval} if retrieval else {}),
                **({"supersedes_evidence": replaced["evidence_id"], "superseded_sha256": replaced["sha256"],
                    "change": "rows_added" if grew else "corrected_version", "reason": args.description} if replaced else {}),
                "summary": f"Registered read-only evidence {ev_id} ({resolved.name}, rows={row_count}).",
            },
        )
        if task_id:
            board = _load_tasks_doc(case_dir, manifest["case_id"])
            entry = {**entry, "continuation": task_continuation(board, manifest)}
    if manifest.get("store_dir"):
        sync_case_to_state_store(case_dir, preserve_existing_company=True)
    return entry


def validate_common_cause_tests(tests: Any) -> list[dict[str, Any]]:
    if not isinstance(tests, list):
        raise CaseError("Common-cause tests must be a JSON array.")
    results = []
    for test in tests:
        if not isinstance(test, dict):
            raise CaseError("Each common-cause test must be an object.")
        fields = ("cause", "scope", "basis")
        if any(not isinstance(test.get(field), str) or not test[field].strip() for field in fields):
            raise CaseError("Each common-cause test needs a cause, scope and evidence summary.")
        outcome = test.get("outcome")
        if not isinstance(outcome, str) or outcome not in COMMON_CAUSE_OUTCOMES:
            raise CaseError("Use explains, ruled_out or needs_evidence for a common-cause test outcome.")
        citations = test.get("citations", [])
        if not isinstance(citations, list) or any(
            not isinstance(citation, dict) or not isinstance(citation.get("file"), str) or not citation["file"].strip()
            or type(citation.get("row")) is not int or citation["row"] < 1
            for citation in citations
        ):
            raise CaseError("Common-cause citations require an original file and a positive row or line number.")
        if outcome != "needs_evidence" and not citations:
            raise CaseError("Cite the original source rows before concluding a common-cause test.")
        record = {field: test[field].strip() for field in fields}
        for field, wording in record.items():
            _check_non_accusatory(wording, f"common-cause {field}")
        results.append({**record, "outcome": outcome, "citations": citations})
    return results


def cmd_add_hypothesis(args: argparse.Namespace, *, assessment: dict[str, Any] | None = None) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    _check_non_accusatory(args.statement, "hypothesis statement")
    _check_non_accusatory(args.notes or "", "hypothesis notes")
    for alt in args.alternative:
        _check_non_accusatory(str(alt), "hypothesis alternative")
    common_cause_file = getattr(args, "common_causes_json", "")
    common_causes = validate_common_cause_tests(_read_json(Path(common_cause_file).expanduser())) if common_cause_file else None

    with dir_lock(case_dir):
        hyp_data = _read_json(case_dir / "hypotheses.json")
        hypotheses: list[dict[str, Any]] = hyp_data.get("hypotheses", [])

        now = _utc_now()
        existing = next((h for h in hypotheses if h.get("id") == args.id), None)
        if assessment is None and (args.id.startswith("H-PAYOUT-") or (existing and existing.get("assessment"))):
            raise CaseError("Use reassess-payout to update a payout assessment hypothesis.")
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
        if assessment is not None:
            entry["assessment"] = assessment
        if common_causes is not None:
            entry["common_cause_tests"] = common_causes
        elif existing and "common_cause_tests" in existing:
            entry["common_cause_tests"] = existing["common_cause_tests"]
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
                **({"common_cause_tests": common_causes} if common_causes is not None else {}),
                "summary": f"{action} {args.id}: {args.statement}",
            },
        )
        return entry


def cmd_log(args: argparse.Namespace) -> dict[str, Any]:
    if args.action.strip().lower() == SUPPLIER_CREDIT_ACTION:
        raise CaseError("Use reassess-supplier-credit to record a supplier credit result.")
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
    if getattr(args, "evidence_id", None):
        ids = list(dict.fromkeys(str(eid).strip() for eid in args.evidence_id if str(eid).strip()))
        with dir_lock(case_dir):
            manifest = _read_json(case_dir / "evidence-manifest.json")
        by_id = {ev["evidence_id"]: ev for ev in manifest.get("evidence", [])}
        missing = [eid for eid in ids if eid not in by_id]
        if missing:
            raise CaseError(f"Unknown evidence ID(s) for this case: {', '.join(missing)}.")
        sources = [by_id[eid] for eid in ids]
        if any(r["integrity"] != "ok" for r in _verify_evidence_integrity({"evidence": sources})):
            raise CaseError("A referenced source changed or is missing. Register the current record before logging.")
        record["evidence_ids"] = ids
        record["evidence_hashes"] = {ev["evidence_id"]: ev["sha256"] for ev in sources}
        paths = [ev["resolved_path"] for ev in sources]
        if "inputs" not in record:
            record["inputs"] = paths
        elif isinstance(record["inputs"], list):
            record["inputs"] = list(dict.fromkeys([*record["inputs"], *paths]))
        elif isinstance(record["inputs"], dict):
            existing = record["inputs"].get("files")
            merged = list(existing) if isinstance(existing, list) else ([] if existing is None else [existing])
            record["inputs"] = {**record["inputs"], "files": list(dict.fromkeys([*merged, *paths]))}
    if args.outputs_json:
        outputs = json.loads(args.outputs_json, parse_float=Decimal)
        if isinstance(outputs, dict) and outputs.get("out_file") and not outputs.get("out_sha256"):
            out_path = Path(str(outputs["out_file"])).expanduser()
            out_path = out_path.resolve() if out_path.is_absolute() else (case_dir / out_path).resolve()
            try:
                out_path.relative_to(case_dir.resolve())
            except ValueError as exc:
                raise CaseError("Logged output file must stay inside this case directory.") from exc
            if out_path.is_file():
                outputs["out_file"] = str(out_path)
                outputs["out_sha256"] = sha256_file(out_path)
        record["outputs"] = outputs
    if task_id := require_case_task(case_dir, getattr(args, "task_id", "")):
        record["task_id"] = task_id
    append_journal_entry(case_dir, record)
    return record


def _evidence_request_text(value: Any) -> str:
    """Keep the existing string contract for both plain and structured evidence requests."""
    if not isinstance(value, dict) or not value.get("item"):
        return str(value)
    parts = [str(value["item"])]
    if value.get("owner"):
        parts.append(f"Ask {value['owner']}")
    if value.get("why"):
        parts.append(str(value["why"]))
    parts.extend(f"{key} = {detail}" for key, detail in value.items() if key not in {"item", "owner", "why"})
    return " · ".join(parts)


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
    for m in (raw_missing or []):
        if isinstance(m, dict):
            _check_non_accusatory(str(m), "finding missing_evidence")
    missing_ev = [_evidence_request_text(m) for m in (raw_missing or [])]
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

    out: dict[str, Any] = {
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
    if raw.get("basis") == "forecast":
        if status == "verified_discrepancy":
            raise CaseError("Record a forecast as a conditional risk. A verified discrepancy requires an observed difference.")
        out["basis"] = "forecast"
    if raw.get("check_family"):
        out["check_family"] = str(raw["check_family"])
    if raw.get("coverage_gap") is True and status == "insufficient_evidence":
        out["coverage_gap"] = True
        if check_kind == "bank_payments_missing" and raw.get("register_sha256"):
            out["register_sha256"] = str(raw["register_sha256"])
            if raw.get("payroll_evidence"):
                out["payroll_evidence"] = raw["payroll_evidence"]
        if check_kind == "opening_cash_balance_missing" and raw.get("balance_date"):
            out["balance_date"] = str(raw["balance_date"])
            if raw.get("balance_evidence"):
                out["balance_evidence"] = raw["balance_evidence"]
        if check_kind in {"profitability_pool_unallocated", "profitability_allocation_unconfirmed"} and raw.get("allocation_basis"):
            out["allocation_basis"] = str(raw["allocation_basis"])
            if raw.get("allocation_evidence"):
                out["allocation_evidence"] = raw["allocation_evidence"]
    if raw.get("review_status") == "unvalidated_pending_practitioner_review":
        out["review_status"] = raw["review_status"]
    if check_kind.startswith("process_gap_") and raw.get("gap_type"):
        gap_type = str(raw["gap_type"])
        if gap_type not in CONTROL_GAP_TYPES:
            raise CaseError(f"Finding '{fid}' has an unknown control gap type.")
        out["gap_type"] = gap_type
        if raw.get("payment_key"):
            out["payment_key"] = str(raw["payment_key"])
        for field in ("process_name", "recommended_control"):
            value = str(raw.get(field) or "").strip()
            if not value:
                raise CaseError(f"Process finding '{fid}' requires {field}.")
            _check_non_accusatory(value, field)
            out[field] = value
        if exposure := raw.get("process_exposure"):
            if not isinstance(exposure, dict):
                raise CaseError(f"Process finding '{fid}' exposure must be an object.")
            exposed = _parse_impact(exposure.get("amount"))
            unit = str(exposure.get("currency") or "").strip().upper()
            if exposed is None or exposed < 0 or not re.fullmatch(CURRENCY_CODE_PATTERN, unit):
                raise CaseError(f"Process finding '{fid}' exposure requires a nonnegative amount and currency.")
            out["process_exposure"] = {"amount": str(exposed), "currency": unit}
    try:
        if "review_scope" in raw:
            scope = normalize_review_scope(raw["review_scope"])
            exposed_currency = out.get("process_exposure", {}).get("currency")
            if (currency and currency != scope["currency"]) or (exposed_currency and exposed_currency != scope["currency"]):
                raise FinDataError("Finding currency does not match its review scope.")
            out["review_scope"] = scope
        if raw.get("incident"):
            out["incident"] = incident_reference(raw["incident"])
        if "connections" in raw:
            if not out.get("incident") or not isinstance(raw["connections"], list):
                raise FinDataError("Connections require a scoped incident and an array of evidence references.")
            out["connections"] = [connection_reference(item) for item in raw["connections"]]
        if raw.get("decision"):
            if not out.get("incident") or not check_kind:
                raise FinDataError("A decision requires a scoped incident and check kind.")
            out["decision"] = decision_reference(raw["decision"])
            _check_non_accusatory(out["decision"]["owner_role"], "decision reviewer role")
        if raw.get("resolution"):
            resolution = raw["resolution"]
            if not out.get("decision") or not isinstance(resolution, dict):
                raise FinDataError("A resolution requires a decision and supporting records.")
            resolution_decision = decision_reference(resolution["decision"])
            resolution_citations = resolution.get("citations")
            if (resolution_decision["as_of"] < out["decision"]["as_of"]
                    or not isinstance(resolution_citations, list) or len(resolution_citations) < 2
                    or any(not isinstance(c, dict) or not c.get("file") or not c.get("row") for c in resolution_citations)
                    or len({c["file"] for c in resolution_citations}) < 2):
                raise FinDataError("A resolution requires at least two distinct source files and a current review date.")
            resolved: dict[str, Any] = {"decision": resolution_decision, "citations": resolution_citations}
            if resolution.get("reason") == "outside_lookahead":
                resolved["reason"] = "outside_lookahead"
            out["resolution"] = resolved
        if "evidence_verification" in raw and raw["evidence_verification"] is not None:
            out["evidence_verification"] = validate_evidence_verification(
                raw["evidence_verification"],
                finding_status=status,
                finding_currency=currency,
            )
    except (FinDataError, AttributeError, KeyError) as exc:
        raise CaseError(str(exc)) from exc
    for run_field in ("reported_by", "not_reported_since"):
        if isinstance(raw.get(run_field), dict):
            out[run_field] = {str(key): str(value) for key, value in raw[run_field].items()}
    for fb_field in ("feedback_outcome", "feedback_explanation", "feedback_basis", "feedback_updated_at"):
        if fb_field in raw and raw[fb_field] is not None:
            out[fb_field] = raw[fb_field]
    return out


def _preserve_finding_review(validated: dict[str, Any], existing: dict[str, Any] | None, now: str) -> None:
    validated["created_at"] = existing["created_at"] if existing else now
    validated["updated_at"] = now
    if existing:
        for field in ("feedback_outcome", "feedback_explanation", "feedback_basis", "feedback_updated_at"):
            if field in existing and field not in validated:
                validated[field] = existing[field]


def upsert_finding_record(
    case_dir: Path, raw_payload: dict[str, Any], *, preserve_review: bool = True,
) -> dict[str, Any]:
    """Validate and atomically persist a single finding into findings.json and the journal."""
    _ensure_case_exists(case_dir)
    validated = _validate_finding_payload(raw_payload)
    with dir_lock(case_dir):
        findings_doc = _read_json(case_dir / "findings.json")
        findings: list[dict[str, Any]] = findings_doc.get("findings", [])

        now = _utc_now()
        existing = next((f for f in findings if f.get("id") == validated["id"]), None)
        _preserve_finding_review(validated, existing if preserve_review else None, now)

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
        manifest = _read_json(case_dir / "evidence-manifest.json")
    if manifest.get("store_dir"):
        sync_case_to_state_store(case_dir, preserve_existing_company=True)
    return validated


def _credit_scope(values: tuple[str, ...]) -> tuple[str, str, str, str]:
    from checks.supplier_credit import REF as CREDIT_REF

    entity, supplier, currency, credit_id = values
    if not all(CREDIT_REF.fullmatch(ref) for ref in (entity, supplier, credit_id)):
        raise CaseError("Supply exact entity, supplier and credit IDs using letters, digits or reference punctuation.")
    if not re.fullmatch(CURRENCY_CODE_PATTERN, currency):
        raise CaseError("Supply the credit currency as an uppercase currency code.")
    return entity, supplier, currency, credit_id


def supplier_credit_sources(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    fields = ("resolved_path", "sha256", "role", "independence", "source_owner", "period", "coverage_gaps", "credit_scope")
    entries = manifest["evidence"]
    replaced = {evidence_id for entry in entries for evidence_id in entry.get("supersedes_credit_evidence", [])}
    return {
        entry["evidence_id"]: {field: entry.get(field) for field in fields}
        for entry in entries if entry.get("role") in CREDIT_SOURCE_TYPES and entry["evidence_id"] not in replaced
    }


def compute_supplier_credit(
    manifest: dict[str, Any], scope: tuple[str, str, str, str], as_of: str,
) -> dict[str, Any]:
    from checks.supplier_credit import SCOPE_FIELDS as CREDIT_SCOPE_FIELDS
    from checks.supplier_credit import SOURCE_FIELDS as CREDIT_SOURCE_FIELDS
    from checks.supplier_credit import assess_supplier_credit

    sources = supplier_credit_sources(manifest)
    rows: dict[str, list[dict[str, Any]]] = {role: [] for role in CREDIT_SOURCE_TYPES}
    periods: dict[str, list[tuple[str, set[str]]]] = {role: [] for role in CREDIT_SOURCE_TYPES}
    roles_by_hash: dict[str, str] = {}
    for evidence_id, entry in sorted(sources.items()):
        path = Path(entry["resolved_path"])
        role = entry["role"]
        if (
            not _is_within_roots(path.resolve(), manifest["authorized_roots"])
            or entry["independence"] not in CREDIT_SOURCE_TYPES[role]
            or not entry["source_owner"]
        ):
            raise CaseError(f"Evidence {evidence_id} is outside the authorized scope or has the wrong source independence.")
        validate_safe_input_file(path, max_bytes=DEFAULT_MAX_DUCKDB_FILE_BYTES, error_cls=CaseError)
        digest = entry["sha256"]
        if sha256_file(path) != digest:
            raise CaseError(f"Evidence {evidence_id} changed since registration.")
        if roles_by_hash.setdefault(digest, role) != role:
            raise CaseError("Supplier credit roles must use separate source records.")
        records = load_records(path, use_mapped_provenance=False)
        required_fields = {*CREDIT_SCOPE_FIELDS, *CREDIT_SOURCE_FIELDS[role]}
        complete_scope = entry["credit_scope"] == list(scope[:3]) and not entry["coverage_gaps"] and entry["period"]
        for record in records:
            text_fields = (required_fields - {"amount"}) | (record.keys() & {"reverses_event_id"})
            if (
                not required_fields.issubset(record)
                or not all(isinstance(record[key], str) and record[key] == record[key].strip() for key in text_fields)
                or not all(record[key] for key in ("entity_id", "supplier_id", "date"))
                or not re.fullmatch(CURRENCY_CODE_PATTERN, record["currency"])
                or record["amount"] is None or record["amount"] == ""
            ):
                raise CaseError(f"Evidence {evidence_id} needs the required {role} fields, exact text IDs, uppercase currency and an amount.")
        if not records and complete_scope:
            headers = next(read_csv_rows(read_text_auto(path)[0]), (0, []))[1] if path.suffix.lower() == ".csv" else []
            if not required_fields.issubset(header.strip() for header in headers):
                raise CaseError(f"Evidence {evidence_id} needs a header-only CSV with the required fields to certify zero events.")
        if sha256_file(path) != digest:
            raise CaseError(f"Evidence {evidence_id} changed while it was being read.")
        rows[role].extend(records)
        if complete_scope:
            periods[role].append((
                entry["period"],
                {record["event_id"] for record in records
                 if tuple(record[key] for key in CREDIT_SCOPE_FIELDS[:3]) == scope[:3]},
            ))
    return assess_supplier_credit(scope, as_of, rows, periods)


def latest_supplier_credit_entries(journal: list[dict[str, Any]]) -> dict[tuple[str, str, str, str], dict[str, Any]]:
    latest = {}
    for entry in journal:
        if entry.get("action") == SUPPLIER_CREDIT_ACTION:
            scope = _credit_scope(tuple(entry["assessment"]["scope"]))
            latest[scope] = entry
    return latest


def cmd_reassess_supplier_credit(args: argparse.Namespace) -> dict[str, Any]:
    from checks.supplier_credit import credit_date

    case_dir = Path(args.case_dir).expanduser().resolve()
    _ensure_case_exists(case_dir)
    scope = _credit_scope((args.entity_id, args.supplier_id, args.currency, args.credit_id))
    cutoff = credit_date(args.as_of)
    with dir_lock(case_dir):
        manifest = _read_json(case_dir / "evidence-manifest.json")
        journal_path = case_dir / "investigation-log.jsonl"
        previous = latest_supplier_credit_entries(_read_jsonl(journal_path)).get(scope)
        task_id = require_case_task(case_dir, args.task_id or (previous or {}).get("task_id", ""))
        if previous and credit_date(previous["assessment"]["as_of"]) > cutoff:
            raise CaseError("Use the last review date or a later date for this supplier credit.")
        evidence = supplier_credit_sources(manifest)
        assessment = compute_supplier_credit(manifest, scope, args.as_of)
        if previous is None or (assessment, evidence, task_id) != (
            previous["assessment"], previous["evidence_scope"], previous.get("task_id", ""),
        ):
            _append_jsonl(journal_path, {
                "action": SUPPLIER_CREDIT_ACTION, "assessment": assessment, "evidence_scope": evidence,
                "inputs": [entry["resolved_path"] for entry in evidence.values()],
                "summary": assessment["next_action"], "task_id": task_id,
            })
        missing = assessment["missing_evidence"]
        request = missing[0] if missing else ""
        if task_id:
            task = next(
                item for item in _load_tasks_doc(case_dir, manifest["case_id"])["tasks"]
                if item["id"] == task_id
            )
            status = "blocked" if request else "done"
            outcome = "" if request else assessment["next_action"]
            # A retry must repair the task even when the assessment was already saved.
            if (task["status"], task.get("blocker", ""), task.get("outcome", "")) != (status, request, outcome):
                upsert_task_record(
                    case_dir, task_id=task_id, title=task["title"], status=status, blocker=request, outcome=outcome,
                )
    if task_id and manifest.get("store_dir"):
        sync_case_to_state_store(case_dir, preserve_existing_company=True)
    return {"assessment": assessment, "evidence_request": request}


def supplier_credit_rows(
    manifest: dict[str, Any], journal: list[dict[str, Any]], integrity_rows: list[dict[str, Any]],
) -> list[list[str]]:
    latest = latest_supplier_credit_entries(journal)
    if not latest:
        return []
    evidence = supplier_credit_sources(manifest)
    missing = {row["evidence_id"] for row in integrity_rows if row["integrity"] != "ok"}
    rows = []
    for scope, entry in sorted(latest.items()):
        result: dict[str, Any] = entry["assessment"]
        if entry["evidence_scope"] != evidence or missing.intersection(evidence):
            result = {
                **result, "state": "needs_recheck", "issued": "", "invoice_offsets": "", "bank_refunds": "",
                "outstanding": "", "citations": [], "next_action": "The evidence changed. Reassess this credit before acting.",
            }
        entity, supplier, currency, credit_id = scope
        sources = ", ".join(f"{citation['file']}:{citation['row']}" for citation in result["citations"])
        rows.append([
            entity, supplier, credit_id, result["as_of"], result["state"], currency, result["issued"],
            result["invoice_offsets"], result["bank_refunds"], result["outstanding"], result["next_action"], sources,
        ])
    return rows


def render_supplier_credit(row: list[str]) -> str:
    entity, supplier, credit, as_of, state, currency, issued, offsets, cash, outstanding, action, sources = row
    status = {"settled": "Settled", "open": "Outstanding", "awaiting_evidence": "Needs evidence", "needs_recheck": "Recheck needed"}
    result = f"- **Supplier credit `{credit}` ({entity} / {supplier}).** {status[state]} as of {as_of}. "
    if issued:
        result += f"Issued {currency} {issued}. Documented invoice offsets {currency} {offsets}. Documented bank refunds {currency} {cash}. "
        result += f"Outstanding {currency} {outstanding}. " if outstanding else "Outstanding amount unverified. "
    return f"{result}{action}" + (f" Sources {sources}." if sources else "")


def _pending_payout_reassessments(journal: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    pending: dict[str, dict[str, Any]] = {}
    for entry in journal:
        hypothesis_id = entry.get("hypothesis_id")
        if not isinstance(hypothesis_id, str):
            continue
        if entry.get("action") == "prepare_payout_reassessment":
            pending[hypothesis_id] = entry
        elif entry.get("action") == "complete_payout_reassessment":
            pending.pop(hypothesis_id, None)
    return pending


def cmd_reassess_payout(args: argparse.Namespace) -> dict[str, Any]:
    from checks.payout_reassessment import ALTERNATIVE as PAYOUT_ALTERNATIVE
    from checks.payout_reassessment import assess_payout

    case_dir = Path(args.case_dir).expanduser().resolve()
    _ensure_case_exists(case_dir)
    payment_id = args.payment_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,95}", payment_id):
        raise CaseError("Supply a stable payment ID made up of letters, digits, or reference punctuation.")
    token = hashlib.sha256(payment_id.encode()).hexdigest()[:20]
    hypothesis_id = f"H-PAYOUT-{token}"
    finding_id = f"PAYOUT-{token}"
    with dir_lock(case_dir):
        manifest = _read_json(case_dir / "evidence-manifest.json")
        sources = [item for item in manifest.get("evidence", []) if item.get("role") in PAYOUT_EVIDENCE_ROLES]
        rows_by_role: dict[str, list[dict[str, Any]]] = {role: [] for role in PAYOUT_EVIDENCE_ROLES}
        paths: list[str] = []
        roles_by_hash: dict[str, str] = {}
        usable_history = False
        incomplete_history = False
        for entry in sorted(sources, key=lambda item: item["evidence_id"]):
            role = entry["role"]
            path = Path(entry["resolved_path"])
            if not _is_within_roots(path, manifest.get("authorized_roots", [])):
                raise CaseError(f"Evidence {entry['evidence_id']} is outside the case's authorized roots.")
            validate_safe_input_file(path, max_bytes=DEFAULT_MAX_DUCKDB_FILE_BYTES, error_cls=CaseError)
            digest = entry["sha256"]
            if sha256_file(path) != digest:
                raise CaseError(f"Evidence {entry['evidence_id']} has changed since registration. Restore the registered version before reassessing.")
            if roles_by_hash.setdefault(digest, role) != role:
                raise CaseError("Different payout roles must come from separate evidence sources.")
            if role == "vendor_payment" and entry["independence"] != "independent_financial":
                raise CaseError("Use an independent bank or processor record for the vendor_payment role.")
            if role == "vendor_master_baseline" and entry["independence"] == "unverified":
                raise CaseError("Use a source-verified master baseline for the vendor_master_baseline role.")
            rows = load_records(path, use_mapped_provenance=False)
            if sha256_file(path) != digest:
                raise CaseError(f"Evidence {entry['evidence_id']} changed while it was being read.")
            paths.append(str(path))
            if role == "vendor_bank_change_log":
                if entry["independence"] == "unverified" or entry.get("coverage_gaps"):
                    incomplete_history = True
                    continue
                usable_history = True
            rows_by_role[role].extend(rows)

        decision = assess_payout(
            payment_id, rows_by_role["vendor_payment"], rows_by_role["vendor_master_baseline"],
            rows_by_role["vendor_bank_change_log"] if usable_history else None, args.date_format,
        )
        if incomplete_history and decision["state"] == "awaiting_change_log":
            decision["next_evidence"] = "Supply source-verified change history that covers the period through the payout date. The supplied history has a declared gap or is unverified."
        assessment = {"hypothesis_id": hypothesis_id, "payment_id": payment_id, "evidence_scope": payout_evidence_scope(manifest), **decision}
        hypotheses = _read_json(case_dir / "hypotheses.json").get("hypotheses", [])
        previous = next((item.get("assessment") for item in hypotheses if item["id"] == hypothesis_id), None)
        findings_path = case_dir / "findings.json"
        find_doc = _read_json(findings_path)
        existing = next((finding for finding in find_doc.get("findings", []) if finding["id"] == finding_id), None)
        active = decision["finding_kind"] is not None
        quantified = decision["finding_status"] == "verified_discrepancy"
        finding = {
            "id": finding_id, "check_kind": decision["finding_kind"], "title": f"Vendor payout authorization {payment_id}",
            "summary": decision["summary"], "status": decision["finding_status"],
            "evidence_confidence": "high" if quantified else "low", "citations": decision["citations"],
            "hypothesis_ids": [hypothesis_id], "alternative_explanations": [PAYOUT_ALTERNATIVE],
            "financial_impact": decision["amount"] if quantified else None, "currency": decision["currency"] if quantified else None,
            "missing_evidence": [decision["next_evidence"]] if decision["next_evidence"] else [], "playbook": "vendor-payments",
        }
        if active:
            _validate_finding_payload(finding)
        _check_non_accusatory(decision["summary"], "payout assessment")
        output = case_dir / "working" / f"payout-{token}.json"
        protect_inputs(output, [item["resolved_path"] for item in manifest.get("evidence", [])])
        journal_path = case_dir / "investigation-log.jsonl"
        pending = _pending_payout_reassessments(_read_jsonl(journal_path)).get(hypothesis_id)
        # A retry can see the new hypothesis before its finding was replaced.
        preserve_review = previous == assessment and (pending is None or pending.get("preserve_review") is True)
        _append_jsonl(journal_path, {
            "action": "prepare_payout_reassessment", "hypothesis_id": hypothesis_id, "preserve_review": preserve_review,
        })
        _atomic_write_json(output, {"check": "payout_reassessment", "assessment": assessment, "findings": [{
            "kind": decision["finding_kind"], "status": decision["finding_status"], "currency": finding["currency"],
            "excess_amount": finding["financial_impact"], "citations": decision["citations"],
        }] if active else []})
        _append_jsonl(journal_path, {
            "action": "verify_payout_reassessment", "hypothesis_id": hypothesis_id, "inputs": paths,
            "previous_state": previous.get("state") if previous else None, "state": decision["state"],
            "alternative_status": decision["alternative_status"], "citations": decision["citations"],
            "outputs": {"out_file": str(output), "out_sha256": sha256_file(output)}, "summary": decision["summary"],
        })
        cmd_add_hypothesis(argparse.Namespace(
            case_dir=str(case_dir), id=hypothesis_id,
            statement=f"Payout {payment_id} differed from its effective recorded account or used a change without separate recorded approval.",
            alternative=[PAYOUT_ALTERNATIVE], required_evidence=finding["missing_evidence"],
            playbook="vendor-payments", notes=decision["summary"], status=decision["hypothesis_status"],
        ), assessment=assessment)
        withdrawn = [existing] if existing and not active else []
        if decision["hypothesis_status"] in {"supported", "refuted"}:
            withdrawn.extend(superseded_payout_findings(assessment, find_doc.get("findings", []), manifest))
        if withdrawn:
            withdrawn_ids = {item["id"] for item in withdrawn}
            find_doc["findings"] = [item for item in find_doc["findings"] if item["id"] not in withdrawn_ids]
            _atomic_write_json(findings_path, find_doc)
            for item in withdrawn:
                _append_jsonl(journal_path, {
                    "action": "withdraw_payout_finding", "finding_id": item["id"],
                    "reason": decision["summary"], "previous_finding": item,
                })
        if active:
            upsert_finding_record(case_dir, finding, preserve_review=preserve_review)
        _append_jsonl(journal_path, {"action": "complete_payout_reassessment", "hypothesis_id": hypothesis_id})
        return {"assessment": assessment, "active_finding_id": finding_id if active else None, "out_file": str(output)}


def superseded_payout_findings(
    assessment: dict[str, Any], findings: list[dict[str, Any]], manifest: dict[str, Any],
) -> list[dict[str, Any]]:
    """Identify a bulk vendor finding that covers only this exact bank row."""
    payment = assessment["citations"][0]
    bank_path = _normalize_path_for_prefix(Path(payment["file"]))
    same_name = [item for item in manifest.get("evidence", []) if Path(item["resolved_path"]).name.casefold() == bank_path.name.casefold()]
    aliases = {str(bank_path).replace("\\", "/").casefold()}
    if len(same_name) == 1:
        aliases.add(bank_path.name.casefold())
    matched = []
    for finding in findings:
        if finding.get("check_kind") not in {"beneficiary_account_mismatch", "self_approved_bank_change_payout"}:
            continue
        payouts = [citation for citation in finding.get("citations", []) if str(citation.get("note") or "").startswith("paid to ")]
        if len(payouts) == 1:
            candidate = payouts[0]
            if (str(candidate.get("file") or "").replace("\\", "/").casefold() in aliases
                    and str(candidate.get("row")) == str(payment["row"]) and candidate.get("record_id") == payment["record_id"]):
                matched.append(finding)
    return matched


def payout_evidence_scope(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    fields = ("sha256", "resolved_path", "role", "independence", "source_owner", "period", "coverage_gaps")
    return {
        item["evidence_id"]: {field: item.get(field) for field in fields}
        for item in manifest.get("evidence", []) if item.get("role") in PAYOUT_EVIDENCE_ROLES
    }


def payout_assessment_rows(hypotheses: list[dict[str, Any]]) -> list[list[str]]:
    rows = []
    for hypothesis in hypotheses:
        if assessment := hypothesis.get("assessment"):
            sources = ", ".join(f"{citation['file']}:{citation['row']}" for citation in assessment["citations"])
            rows.append([
                hypothesis["id"], hypothesis["status"], assessment["state"], assessment["alternative_status"],
                assessment["summary"], assessment["next_evidence"], sources,
            ])
    return rows


def render_payout_assessment(row: list[str]) -> str:
    hypothesis_id, status, state, alternative, summary, next_evidence, sources = row
    text = f"- **Payout reassessment `{hypothesis_id}` [{status}, {state}].** {summary} Alternative status is `{alternative}`. Sources {sources}."
    if next_evidence:
        text += f" Next evidence. {next_evidence}"
    return text


def _require_registered_operational_proof(case_dir: Path, records: list[dict[str, Any]]) -> None:
    if not records:
        return
    evidence = _read_json(case_dir / "evidence-manifest.json").get("evidence", [])
    aliases = evidence_source_index(evidence)
    owners_by_path = {
        Path(item["resolved_path"]): (item.get("source_owner", ""), item.get("independence", "unverified"))
        for item in evidence
    }
    for record in records:
        sources = set()
        for citation in record["citations"]:
            token = str(citation["file"]).replace("\\", "/").strip().casefold()
            paths = aliases.get(token) or aliases.get(token.rpartition("#")[0], set())
            if len(paths) == 1 and citation.get("row"):
                sources.add(owners_by_path[next(iter(paths))])
        if not has_independent_operational_sources(sources):
            raise CaseError(
                "Register the cited business record and independent operational proof under distinct source owners "
                f"before applying the result for {record['check_kind']}."
            )


def _accept_operational_snapshot(
    snapshots: dict[str, Any], record: dict[str, Any], *, status: str,
) -> bool:
    key = json.dumps(operational_review_key(record), ensure_ascii=False)
    as_of = record["decision"]["as_of"]
    previous = snapshots.get(key)
    if previous and as_of < previous["as_of"]:
        return False
    payload = [status, record["decision"], record["citations"]]
    if record.get("resolution_reason"):
        payload.append(record["resolution_reason"])
    version = hashlib.sha256(json.dumps(payload, sort_keys=True, default=_json_default).encode("utf-8")).hexdigest()
    versions = previous["versions"] if previous and previous["as_of"] == as_of else []
    if version in versions and version != versions[-1]:
        return False
    if version not in versions:
        versions.append(version)
    snapshots[key] = {"as_of": as_of, "versions": versions}
    return True


def forecast_bank_receipt(case_dir: Path, result: dict[str, Any], scope: dict[str, Any]) -> dict[str, str] | None:
    """Return the current case receipt only for an exact bank-to-forecast match."""
    inputs, params = result["input_summary"], result["parameters"]
    source = result.get("cash_register_source")
    accounts = inputs.get("opening_cash_bank_accounts")
    if not source or not accounts or inputs.get("opening_cash_basis") != "case_bank_register":
        return None
    bank, receipt = read_check_receipt(source["path"], str(case_dir), "bank-register")
    review = bank["cash_register_review"]
    currency = scope["currency"]
    if (receipt != source or bank["coverage_limitations"] or not review.get("verified_statements")
            or review["entity_id"] != scope["entity_id"] or review["as_of"] != params["as_of_date"]
            or review["as_of"][:7] != scope["period"] or accounts != review["bank_accounts_by_currency"].get(currency)
            or params["opening_cash_currency"] != currency or params["opening_cash"] is None
            or params["opening_cash"] != review["bank_closing_by_currency"].get(currency)):
        return None
    return receipt


def _match_cash_requests(case_dir: Path, forecast_path: str, records: list[dict[str, Any]]) -> None:
    """Keep the previous request, with the exact bank proof that answered it."""
    pending = [f for f in records if f.get("check_kind") == "opening_cash_balance_missing"
               and f.get("coverage_gap") and f.get("balance_date") and active_finding(f)]
    if not pending:
        return
    case_scope = _read_json(case_dir / "evidence-manifest.json").get("case_meta", {}).get("review_scope")
    if not case_scope:
        return
    try:
        result, forecast = read_check_receipt(forecast_path, str(case_dir), "cfo-cashflow")
        receipt = forecast_bank_receipt(case_dir, result, case_scope)
    except (FinDataError, OSError):
        # Standalone or historical inputs can be triaged but cannot settle the request.
        return
    if not receipt:
        return
    for request in pending:
        if request.get("review_scope") == case_scope and request["balance_date"] == result["parameters"]["as_of_date"]:
            request["balance_evidence"] = {"bank": receipt, "forecast": forecast}
            request["updated_at"] = _utc_now()
            _append_jsonl(case_dir / "investigation-log.jsonl", {
                "action": "match_cash_request", "finding_id": request["id"], "outputs": request["balance_evidence"],
                "balance_date": request["balance_date"], "review_scope": case_scope,
                "summary": "Matched the requested opening cash to the checked statement balance.",
            })


def _match_allocation_requests(case_dir: Path, path: str, records: list[dict[str, Any]]) -> None:
    pending = [f for f in records if f.get("coverage_gap") and f.get("allocation_basis") and active_finding(f)]
    if not pending:
        return
    try:
        result, receipt = read_check_receipt(path, str(case_dir), "profitability")
    except (FinDataError, OSError):
        return
    profit = result.get("profitability") or {}
    scope = _read_json(case_dir / "evidence-manifest.json").get("case_meta", {}).get("review_scope")
    if (not scope or result.get("review_scope") != scope or result["coverage_limitations"]
            or profit.get("status") != "reconciled"):
        return
    for request in pending:
        if request.get("review_scope") != scope or request["allocation_basis"] != profit.get("allocation_basis"):
            continue
        request["allocation_evidence"] = receipt
        request["updated_at"] = _utc_now()
        _append_jsonl(case_dir / "investigation-log.jsonl", {
            "action": "match_allocation_request", "finding_id": request["id"], "outputs": receipt,
            "allocation_basis": request["allocation_basis"], "review_scope": scope,
            "summary": "Approved shared costs reconcile to the same ledger and company totals.",
        })


def _match_payroll_requests(case_dir: Path, path: str, records: list[dict[str, Any]]) -> None:
    """Retire only the request for an export. Any pay differences remain separate findings."""
    pending = [f for f in records if f.get("check_kind") == "bank_payments_missing" and f.get("coverage_gap")
               and f.get("register_sha256") and active_finding(f)]
    if not pending:
        return
    try:
        result, receipt = read_check_receipt(path, str(case_dir), "payroll")
    except (FinDataError, OSError):
        return
    scope = _read_json(case_dir / "evidence-manifest.json").get("case_meta", {}).get("review_scope")
    if (not scope or result.get("review_scope") != scope or not result["input_summary"].get("bank_payments_rows")
            or result.get("scope_state") != "checked"):
        return
    digest = result["parameters"].get("register_sha256")
    for request in pending:
        if request.get("review_scope") != scope or request["register_sha256"] != digest:
            continue
        request["payroll_evidence"] = receipt
        request["updated_at"] = _utc_now()
        _append_jsonl(case_dir / "investigation-log.jsonl", {
            "action": "match_payroll_request", "finding_id": request["id"], "outputs": receipt,
            "register_sha256": digest, "review_scope": scope,
            "summary": "Bank payout records supplied for the same payroll register. Review differences separately.",
        })


def _reported_key(kind: Any, text: Any, citations: list[dict[str, Any]]) -> tuple[str, str, frozenset[tuple[str, str, str]]]:
    return str(kind or ""), str(text or ""), frozenset(
        (str(c.get("file") or ""), str(c.get("row") or ""), str(c.get("record_id") or "")) for c in citations)


def _saved_check_runs(case_dir: Path, paths: list[str]) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """The recorded runs behind these check files, with what each reported, and every recorded run by its output checksum."""
    if not paths:
        return [], {}
    recorded: dict[str, dict[str, Any]] = {}
    now: dict[str, str] = {}
    for order, entry in enumerate(_read_jsonl(case_dir / "investigation-log.jsonl")):
        outputs = entry.get("outputs")
        if str(entry.get("action") or "").startswith("verify_") and isinstance(outputs, dict) and outputs.get("out_sha256"):
            for name in entry.get("inputs") or []:
                source = moved_case_file(case_dir, name)
                if name not in now:
                    now[name] = sha256_file(source) if source.is_file() else ""
            versions = entry.get("input_sha256")
            current = bool(versions) and versions == [now[name] for name in entry["inputs"]]
            # An unchanged check can reuse its saved result without a new journal entry, so the files as they are now decide first.
            recorded[outputs["out_sha256"]] = {**entry, "order": (current, order)}
    runs = []
    for path in paths:
        raw = Path(path).expanduser().read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if not (run := recorded.get(digest)) or run["outputs"].get("scope_state") == "blocked":
            continue
        doc = json.loads(raw)
        reported = {_reported_key(f.get("kind"), f.get("calculation"), f.get("citations") or []) for f in doc.get("findings", [])}
        reported |= {_reported_key(gap.get("kind"), gap.get("detail"), []) for gap in doc.get("coverage_limitations", [])}
        runs.append({**run, "reported": reported, "kinds": {key[0] for key in reported}, "origin": {
            "check": str(run["action"]).removeprefix("verify_"), "at": str(run.get("timestamp") or ""),
            "out_file": Path(path).name, "out_sha256": digest}})
    return runs, recorded


def _repeats_review(later: dict[str, Any], earlier: dict[str, Any]) -> bool:
    """The later run is the same check on the same files, scope and settings. A shorter list from different work clears nothing."""
    def basis(entry: dict[str, Any]) -> tuple[Any, ...]:
        unused = sorted(str(item.get("file")) for item in entry["outputs"].get("scope_inputs") or [] if item.get("used") is False)
        return entry.get("action"), entry.get("inputs"), entry.get("input_fields"), unused

    new, old = ({key: value for key, value in (entry.get("parameters") or {}).items() if key not in {"as_of_date", "register_sha256"}}
                for entry in (later, earlier))
    return bool(later["order"] > earlier["order"] and basis(later) == basis(earlier) and all(new[key] == old[key] for key in new.keys() & old.keys()))


def _mark_findings_no_longer_reported(
    findings: list[dict[str, Any]], saved_now: set[str], runs: list[dict[str, Any]], recorded: dict[str, dict[str, Any]],
) -> None:
    """Note each earlier finding that the latest run of its own check left out. The finding, its history and its decisions stay."""
    for finding in findings:
        origin = finding.get("reported_by") or {}
        earlier = recorded.get(origin.get("out_sha256", ""))
        if finding["id"] in saved_now or finding.get("not_reported_since") or finding.get("resolution") or not earlier:
            continue
        key = _reported_key(finding.get("check_kind"), finding["summary"], finding["citations"])
        later = next((run for run in runs if key not in run["reported"] and _repeats_review(run, earlier)), None)
        if later:
            finding["not_reported_since"] = {**later["origin"], "last_reported_at": origin.get("at", ""), "last_reported_file": origin.get("out_file", "")}


def save_triage_findings(
    case_dir: Path, findings: list[dict[str, Any]], *, cleared_reviews: list[dict[str, Any]] | None = None,
    check_files: list[str] | None = None,
    process_path: str | None = None,
    forecast_path: str | None = None, profitability_path: str | None = None, payroll_path: str | None = None,
) -> dict[str, str]:
    """Keep case finding IDs stable when detector results change rank."""
    def identity(finding: dict[str, Any]) -> tuple[Any, ...]:
        if finding.get("decision"):
            return ("operational-review", *operational_review_key(finding))
        if finding.get("gap_type") and finding.get("citations"):
            if finding.get("payment_key"):
                return ("payment", finding["check_kind"], finding["payment_key"])
            payment = finding["citations"][0]
            if payment.get("file") not in {None, "", "unknown"} and payment.get("row") is not None:
                return ("process-gap", finding.get("check_kind"), payment["file"], payment["row"],
                        tuple(sorted(finding.get("review_scope", {}).items())))
        sources = tuple(sorted({
            (str(c.get("file") or ""), str(c.get("row") or ""), str(c.get("record_id") or ""))
            for c in finding.get("citations", [])
        }))
        return (
            finding.get("check_kind"), finding.get("currency"), sources, finding.get("summary"), finding.get("allocation_basis"),
            finding.get("register_sha256"),
            _parse_impact(finding.get("financial_impact")), finding.get("status"),
            tuple(sorted(finding.get("review_scope", {}).items())),
        )

    _ensure_case_exists(case_dir)
    remapped: dict[str, str] = {}
    with dir_lock(case_dir):
        _require_registered_operational_proof(case_dir, [
            *(f for f in findings if f.get("decision") and (
                f["status"] != "insufficient_evidence" or f["decision"].get("continuity_impact")
            )),
            *(cleared_reviews or []),
        ])
        findings_path = case_dir / "findings.json"
        document = _read_json(findings_path)
        existing_by_id = {f["id"]: f for f in document.get("findings", [])}
        snapshots = document.setdefault("operational_review_snapshots", {})
        ids_by_identity: dict[tuple[Any, ...], str] = {}
        for finding in existing_by_id.values():
            if finding.get("check_kind"):
                ids_by_identity.setdefault(identity(finding), finding["id"])

        serial = max((int(fid[2:]) for fid in existing_by_id if re.fullmatch(r"F-\d+", fid)), default=0)
        for archived in document.get("resolved_process_requests", []):
            if re.fullmatch(r"F-\d+", archived["id"]):
                serial = max(serial, int(archived["id"][2:]))
        now = _utc_now()
        runs, recorded_runs = _saved_check_runs(case_dir, check_files or [])
        for finding in findings:
            temporary_id = finding["id"]
            key = identity(finding)
            case_id = ids_by_identity.get(key)
            if finding.get("decision") and not _accept_operational_snapshot(snapshots, finding, status=finding["status"]):
                if case_id is not None:
                    remapped[temporary_id] = case_id
                continue
            if case_id is None:
                serial += 1
                case_id = f"F-{serial:03d}"
                ids_by_identity[key] = case_id
            finding["id"] = case_id
            remapped[temporary_id] = case_id
            validated = _validate_finding_payload(finding)
            previous = existing_by_id.get(case_id)
            if previous and not validated.get("incident") and previous.get("incident"):
                validated["incident"] = previous["incident"]
            if previous and previous.get("connections") and validated.get("incident") == previous.get("incident"):
                validated.setdefault("connections", previous["connections"])
            if previous and previous.get("check_family"):
                validated.setdefault("check_family", previous["check_family"])
            previous_review = previous
            if previous and (validated.get("decision") or validated.get("gap_type")) and any(
                previous.get(field) != validated.get(field) for field in ("status", "citations")
            ):
                previous_review = {"created_at": previous["created_at"]}
            _preserve_finding_review(validated, previous_review, now)
            reported_key = _reported_key(validated.get("check_kind"), validated["summary"], validated["citations"])
            run = next((item for item in runs if reported_key in item["reported"]), None)
            if run is None:  # Triage joined two findings of one kind, so the text differs from the check's own.
                same_kind = [item for item in runs if reported_key[0] in item["kinds"]]
                run = same_kind[0] if len(same_kind) == 1 else None
            if run:
                validated["reported_by"] = run["origin"]
            elif previous and previous.get("reported_by"):
                validated["reported_by"] = previous["reported_by"]
            left_out = (previous or {}).get("not_reported_since")
            newer = recorded_runs.get((left_out or {}).get("out_sha256", ""))
            if run and newer and run["order"] < newer["order"]:
                validated["not_reported_since"] = left_out  # An older result was read again.
            if previous and not validated["hypothesis_ids"]:
                validated["hypothesis_ids"] = previous.get("hypothesis_ids", [])
            existing_by_id[case_id] = validated
        for cleared in cleared_reviews or []:
            decision = decision_reference(cleared["decision"])
            key = operational_review_key(cleared)
            if not _accept_operational_snapshot(snapshots, cleared, status="cleared"):
                continue
            cleared_id = ids_by_identity.get(("operational-review", *key))
            if cleared_id:
                previous = existing_by_id[cleared_id]
                resolution = {
                    "decision": decision, "citations": cleared["citations"], "reason": cleared.get("resolution_reason"),
                }
                validated = _validate_finding_payload({**previous, "resolution": resolution})
                _preserve_finding_review(validated, previous, now)
                existing_by_id[cleared_id] = validated
        if process_path:
            result, receipt = read_check_receipt(process_path, str(case_dir), "process-gaps")
            for correction in result.get("approval_corrections", []):
                key = ("payment", "process_gap_unapproved_disbursement", correction["payment_key"])
                previous_id = ids_by_identity.get(key)
                if previous_id is None or previous_id in remapped.values():
                    continue
                prior = existing_by_id.get(previous_id)
                if prior and prior.get("gap_type") == "evidence_incomplete" and not prior.get("feedback_outcome"):
                    document.setdefault("resolved_process_requests", []).append({
                        **existing_by_id.pop(previous_id), "approval_correction": {**correction, "receipt": receipt, "at": now},
                    })
        _mark_findings_no_longer_reported(list(existing_by_id.values()), set(remapped.values()), runs, recorded_runs)
        document["findings"] = sorted(existing_by_id.values(), key=lambda f: (f.get("rank", 999), f["id"]))
        if forecast_path:
            _match_cash_requests(case_dir, forecast_path, document["findings"])
        if profitability_path:
            _match_allocation_requests(case_dir, profitability_path, document["findings"])
        if payroll_path:
            _match_payroll_requests(case_dir, payroll_path, document["findings"])
        _atomic_write_json(findings_path, document)
        _append_jsonl(case_dir / "investigation-log.jsonl", {
            "action": "upsert_triage_findings", "finding_ids": list(dict.fromkeys(remapped.values())),
            "summary": f"Saved {len(remapped)} ranked detector finding(s).",
        })
    return remapped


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
            "basis": getattr(args, "basis", None),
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
    request_key: str = "",
) -> dict[str, Any]:
    """Append a verbatim user input/constraint to user-inputs.jsonl so compaction cannot drop it."""
    _ensure_case_exists(case_dir)
    if kind not in VALID_INPUT_KINDS:
        raise CaseError(f"Invalid input kind '{kind}'. Must be one of {VALID_INPUT_KINDS}.")
    clean = str(text or "").strip()
    if not clean:
        raise CaseError("User input text cannot be empty.")
    if request_key and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}", request_key):
        raise CaseError("Use a request key of up to 200 letters, digits, or reference punctuation.")
    with dir_lock(case_dir):
        inputs_path = case_dir / "user-inputs.jsonl"
        journal_path = case_dir / "investigation-log.jsonl"
        existing = _read_jsonl(inputs_path)
        journaled = {row.get("input_id") for row in _read_jsonl(journal_path) if row.get("action") == "record_input"}
        payload = {"kind": kind, "source": source, "text": clean}
        if request_key:
            entry = next((row for row in existing if row.get("request_key") == request_key), None)
            if entry and any(entry.get(field) != value for field, value in payload.items()):
                raise CaseError("This request key was already used for different user input.")
        else:
            # Older callers can finish an identical input interrupted before its journal receipt.
            entry = next((row for row in reversed(existing)
                          if row["id"] != "INP-001" and row["id"] not in journaled and not row.get("request_key")
                          and all(row.get(field) == value for field, value in payload.items())), None)
        if entry is None:
            entry = {"id": f"INP-{len(existing) + 1:03d}", "timestamp": _utc_now(), **payload}
            if request_key:
                entry["request_key"] = request_key
            existing.append(entry)
            _atomic_write_text(inputs_path, "".join(
                json.dumps(row, ensure_ascii=False, default=_json_default) + "\n" for row in existing
            ))
        if entry["id"] not in journaled:
            _append_jsonl(journal_path, {
                "action": "record_input",
                "input_id": entry["id"],
                "kind": kind,
                "summary": f"Recorded user {kind} {entry['id']}: {clean[:120]}",
            })
        return entry


def cmd_record_input(args: argparse.Namespace) -> dict[str, Any]:
    return record_user_input(
        Path(args.case_dir).expanduser(),
        kind=args.kind,
        text=args.text,
        source=args.source,
        request_key=args.request_key,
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
    document = _read_json(tasks_path)
    if not isinstance(document, dict) or not isinstance(document.get("tasks"), list) or document.get("case_id") != case_id:
        raise CaseError("Recover the matching task list for this case before continuing.")
    return document


def case_taskboard_rows(tasks: list[dict[str, Any]], waiting: dict[str, list[str]]) -> list[list[str]]:
    schedule = any(task.get("owner") or task.get("due_at") for task in tasks)
    return [
        ["Task ID", "Status", "Task", "Request", "Depends on", "Unmet dependencies", "Blocker", "Outcome", "Linked IDs", "Updated at",
         *(["Owner", "Due"] if schedule else [])],
        *[
            [
                task["id"], task["status"], task["title"], task.get("request_ref", ""),
                ", ".join(task.get("depends_on", [])), ", ".join(waiting.get(task["id"], [])),
                task.get("blocker", ""), task.get("outcome", ""), ", ".join(task.get("linked_ids", [])),
                task.get("updated_at", ""),
                *([task.get("owner", ""), task.get("due_at", "")] if schedule else []),
            ]
            for task in tasks
        ],
    ]


def render_case_taskboard(rows: list[list[str]]) -> str:
    if len(rows) == 1:
        return "_No explicit task ledger items recorded._"
    table = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join("---" for _ in rows[0]) + " |"]
    for row in rows[1:]:
        cells = [(cell or "-").replace("|", r"\|").replace("\r", "").replace("\n", " ") for cell in row]
        table.append("| " + " | ".join(cells) + " |")
    return "\n".join(table)


def require_case_task(case_dir: str | Path | None, task_id: str) -> str:
    """Validate journal attribution independently of the task's conclusion state."""
    tid = task_id.strip()
    if not tid:
        return ""
    if not case_dir:
        raise CaseError("--task-id requires --case-dir.")
    path = Path(case_dir).expanduser()
    _ensure_case_exists(path)
    with dir_lock(path):
        manifest = _read_json(path / "evidence-manifest.json")
        tasks = _load_tasks_doc(path, manifest["case_id"]).get("tasks", [])
        task = next((task for task in tasks if task["id"] == tid), None)
        if task is None:
            raise CaseError(f"Unknown task ID '{tid}' in this case.")
    return tid


def unmet_task_dependencies(tasks: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Return work still needed before each task can use its prerequisites."""
    by_id = {task["id"]: task for task in tasks}
    graph = {task["id"]: task.get("depends_on", []) for task in tasks}
    for deps in graph.values():
        unknown = sorted(set(deps) - by_id.keys())
        if unknown:
            raise CaseError(f"Unknown prerequisite task(s): {', '.join(unknown)}.")
    waiting: dict[str, list[str]] = {}
    try:
        for tid in TopologicalSorter(graph).static_order():
            waiting[tid] = [dep for dep in graph[tid] if by_id[dep]["status"] != "done" or waiting[dep]]
    except CycleError as exc:
        raise CaseError("Task prerequisites must not form a cycle.") from exc
    return waiting


def link_review_sources(case_dir: Path, task_id: str, request: str, selected: list[dict[str, Any]]) -> None:
    """Share explicitly selected originals with this review, retaining their earlier task links."""
    with dir_lock(case_dir):
        manifest = _read_json(case_dir / "evidence-manifest.json")
        board = _load_tasks_doc(case_dir, manifest["case_id"])
        if not any(t["id"] == task_id and t.get("request_ref") == request for t in board["tasks"]):
            raise CaseError("Check the request and review task before linking records.")
        by_id = {e["evidence_id"]: e for e in manifest["evidence"]}
        linked = []
        for source in selected:
            key = source["evidence_id"]
            row = by_id.get(key)
            if not row or any(row.get(k) != source.get(k) for k in source if k != "task_ids"):
                raise CaseError("The selected source changed. Review its current version first.")
            if row.get("task_ids") and task_id not in row["task_ids"]:
                if (not _is_within_roots(Path(row["resolved_path"]), manifest["authorized_roots"])
                        or _verify_evidence_integrity({"evidence": [row]})[0]["integrity"] != "ok"):
                    raise CaseError("Recheck access and the original before sharing it with a review.")
                row["task_ids"] = sorted({*row["task_ids"], task_id})
                linked.append(key)
        if linked:
            _atomic_write_json(case_dir / "evidence-manifest.json", manifest)
            _append_jsonl(case_dir / "investigation-log.jsonl",
                          {"action": "link_review_sources", "task_id": task_id, "evidence_ids": linked,
                           "request_ref": request})


def _dependent_task_ids(tasks: list[dict[str, Any]], task_id: str) -> set[str]:
    children: dict[str, list[str]] = {}
    for task in tasks:
        for parent in task.get("depends_on", []):
            children.setdefault(parent, []).append(task["id"])
    dependents: set[str] = set()
    remaining = list(children.get(task_id, []))
    while remaining:
        child = remaining.pop()
        if child not in dependents:
            dependents.add(child)
            remaining.extend(children.get(child, []))
    return dependents


def task_time(value: str) -> datetime:
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CaseError("Provide a date and time with a UTC offset, such as 2026-12-15T15:00+05:30.") from exc
    if when.tzinfo is None or "T" not in value:
        raise CaseError("Include the time and UTC offset for this reminder.")
    return when


_EMPTY_INPUTS = hashlib.sha256(b"[]").hexdigest()


def task_timing(task: dict[str, Any], now: datetime) -> str:
    """A deadline controls reminder timing. Independent preparation can start earlier."""
    if not task.get("due_at"):
        return "unscheduled"
    return "due" if task_time(task["due_at"]) <= now else "not_due"


def task_handoffs(doc: dict[str, Any]) -> dict[str, str]:
    """Keep provider actions out of the execution queue even after a restart."""
    return {a["task_id"]: a["status"] for a in doc.get("workflow", {}).get("actions", {}).values()
            if a["status"] in {"unconfirmed", "confirmed"}}


def _linked_inputs(manifest: dict[str, Any], task_id: str) -> str:
    """Identify material changes since the task was blocked, ignoring repeat imports."""
    rows = [{k: v for k, v in ev.items() if k not in {"updated_at", "registered_at", "mtime_utc", "task_ids"}}
            for ev in manifest.get("evidence", []) if task_id in ev.get("task_ids", [])]
    return hashlib.sha256(json.dumps(rows, sort_keys=True, default=_json_default).encode()).hexdigest()


def task_continuation(doc: dict[str, Any], manifest: dict[str, Any], *,
                      proposals: dict[str, str] | None = None, limit: int = 3) -> dict[str, Any]:
    """Prioritize work the agent can examine now. This never grants action authority."""
    if doc.get("case_id") != manifest.get("case_id"):
        raise CaseError("The taskboard belongs to another case.")
    tasks = doc["tasks"]
    waiting = unmet_task_dependencies(tasks)
    # The dependency map is in topological order. Carry the earliest commitment
    # back to its prerequisite without changing the agreed due dates.
    deadlines = {task["id"]: task_time(task["due_at"]) for task in tasks
                 if task.get("due_at") and task["status"] != "done"}
    for tid in reversed(waiting):
        if tid in deadlines:
            for parent in waiting[tid]:
                deadlines[parent] = min(deadlines.get(parent, deadlines[tid]), deadlines[tid])
    handoffs = task_handoffs(doc)
    options = []
    open_count = 0
    for task in tasks:
        tid = task["id"]
        if task["status"] == "done":
            continue
        open_count += 1
        if waiting[tid] and tid not in handoffs:
            continue
        if task["status"] in {"blocked", "insufficient_evidence"}:
            # Older boards have no snapshot. Review their linked sources once.
            if task.get("blocked_inputs", _EMPTY_INPUTS) != _linked_inputs(manifest, tid):
                step = "review_new_evidence"
            elif task.get("review_ref") and task["review_ref"] != task.get("reviewed_ref"):
                step = "review_exceptions"
            else:
                continue
        elif tid in handoffs:
            step = ("check_provider_without_retry" if handoffs[tid] == "unconfirmed"
                    else "verify_outcome_without_retry")
        elif tid in doc.get("briefs", {}):
            step = (proposals or {}).get(tid, "recheck_brief")
        elif task["status"] in {"pending", "in_progress"}:
            step = "continue_task"
        else:
            continue
        item = {"id": tid, "step": step, "title": task["title"][:180]}
        if step == "review_exceptions":
            item["next_action"] = task["blocker"][:240]
        if tid in deadlines:
            item["needed_by"] = deadlines[tid].isoformat()
        options.append(item)
    options.sort(key=lambda item: deadlines[item["id"]].timestamp() if item["id"] in deadlines else float("inf"))
    return {"status": "continue" if options else ("waiting" if open_count else "no_open_tasks"),
            "next": options[:limit], "more": max(0, len(options) - limit), "open": open_count,
            "scope": "Continue authorized work only. A task or receipt never grants permission to act externally."}


def task_projection(doc: dict[str, Any], manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Use exactly the same dependency and deadline calculation at write and recovery time."""
    tasks = doc.get("tasks", [])
    dependencies = unmet_task_dependencies(tasks)
    steps = {x["id"]: x for x in task_continuation(doc, manifest, limit=len(tasks))["next"]}
    updates = []
    for task in tasks:
        tid = task["id"]
        step = steps.get(tid, {})
        updates.append({"task_id": tid, "title": task["title"], "status": task["status"],
                        "blocker": task.get("blocker") or task.get("missing_evidence", ""),
                        "task": {"ready": bool(step), "step": step.get("step"),
                                 "handling": ("agent" if step and step["step"] != "continue_task"
                                              else task.get("handling", "owner")),
                                 "waiting_for": dependencies[tid], "owner": task.get("owner", ""),
                                 "due_at": step.get("needed_by", task.get("due_at"))}})
    return updates


def project_tasks(case: Path, *, store: Any = None, company: str = "") -> None:
    """Read the latest committed board under its lock. The case remains authoritative after a crash."""
    from state_store import FinDetStateStore

    case = case.resolve()
    with _dir_lock(case, 10):
        manifest = read_json(case / "evidence-manifest.json")
        path, company = resolve_case_store_settings(manifest, company_id=company)
        if store is None:
            if not path:
                return
            store = FinDetStateStore(path)
        case_id = manifest["case_id"]
        doc = _load_tasks_doc(case, case_id)
        updates = task_projection(doc, manifest)
        store.sync_taskboard(company, case_id, updates, directory=case)


def outside_owner_words(text: str, meta: dict[str, Any], case_id: str, tasks: list[dict[str, Any]], user_inputs: list[dict[str, Any]],
                        gaps: list[dict[str, Any]]) -> str:
    """A generated report without the lines that only repeat the owner's recorded words or the case's own name.

    Only those exact generated lines are left out. The same words anywhere else in the report are still checked."""
    said = {str(row.get("text") or "") for row in user_inputs if row.get("source") == "user"}
    business = str(meta.get("business") or "")
    lines = [f"- **Business / Process:** {business}"] if business else []
    if case_id.startswith(company_case_names(business)):
        text = text.replace(f"# FinDet Report — {meta.get('title', case_id)} (`{case_id}`)\n", f"# FinDet Report — {meta.get('title', '')}\n", 1)
    lines += [f"- **{label}:** {meta[key]}" for label, key in (("Stated concern", "concern"), ("Objective", "objective")) if meta.get(key) in said]
    lines += [f"- `{row.get('id', 'INP')}` (`{row.get('kind', 'note')}`): {row.get('text', '')}" for row in user_inputs if row.get("source") == "user"]
    for line in filter(None, lines):
        text = text.replace(f"\n{line}\n", "\n\n", 1)
    for task in tasks:
        if quotes_request(task["title"], str(task.get("request_ref") or ""), user_inputs):
            cell = task["title"].replace("|", r"\|").replace("\r", "").replace("\n", " ")
            text = text.replace(f"\n| {task['id']} | {task['status']} | {cell} | ", f"\n| {task['id']} | {task['status']} | | ", 1)
            for gap in gaps:
                if gap["id"] == task["id"]:
                    text = text.replace(gap["detail"], gap["detail"].replace(task["title"], ""), 1)
    return text


def quotes_request(title: str, request_ref: str, user_inputs: list[dict[str, Any]]) -> bool:
    """Whether a task title is the opening of the owner's own recorded words, and so states nothing on FinDet's behalf."""
    said = next((str(row.get("text") or "") for row in user_inputs
                 if row.get("id") == request_ref and row.get("source") == "user"), "")
    return bool(title) and (said == title or (len(title) >= 150 and said.startswith(title)))


def _require_store_in_workspace(manifest: dict[str, Any]) -> None:
    """Refuse before the case is written, not after, when the company store cannot be updated with it."""
    saved, root = manifest.get("store_dir"), configured_workspace()
    if saved and root and not Path(saved).expanduser().resolve().is_relative_to(root):
        raise CaseError(f"Nothing was changed. This case still points to a company store outside the workspace: {saved}. "
                        "If the workspace was moved, run workspace_memory.py reindex and try again.")


def upsert_task_record(
    case_dir: Path,
    *,
    task_id: str,
    title: str,
    status: str,
    request_ref: str | None = None,
    linked_ids: list[str] | None = None,
    blocker: str | None = None,
    depends_on: list[str] | None = None,
    outcome: str | None = None,
    owner: str | None = None,
    due_at: str | None = None,
    reviewed_evidence: list[str] | None = None,
    handling: str | None = None,
    review_ref: str | None = None,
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
    manifest = _read_json(case_dir / "evidence-manifest.json")
    _require_store_in_workspace(manifest)
    business = str((manifest.get("case_meta") or {}).get("business") or "")
    if not quotes_request(clean_title, str(request_ref or "").strip(), _read_jsonl(case_dir / "user-inputs.jsonl")):
        _check_non_accusatory(clean_title, "task title", business)
    _check_non_accusatory(clean_blocker, "task blocker", business)
    if outcome:
        _check_non_accusatory(outcome, "task outcome", business)

    with dir_lock(case_dir):
        manifest = _read_json(case_dir / "evidence-manifest.json")
        tasks_doc = _load_tasks_doc(case_dir, manifest["case_id"])
        tasks: list[dict[str, Any]] = tasks_doc.get("tasks", [])
        previous_waiting = unmet_task_dependencies(tasks)
        review = None
        if reviewed_evidence:
            if not outcome or not outcome.strip():
                raise CaseError("Record what you checked and what the source established with --outcome.")
            ids = list(dict.fromkeys(reviewed_evidence))
            sources = [ev for ev in manifest["evidence"] if ev["evidence_id"] in ids]
            if len(sources) != len(ids) or any(
                ev.get("task_ids") and tid not in ev["task_ids"] for ev in sources
            ):
                raise CaseError("Use registered evidence for this task. Link shared records to this task first.")
            if any(r["integrity"] != "ok" for r in _verify_evidence_integrity({"evidence": sources})):
                raise CaseError("A reviewed source changed or is missing. Register the current record before proceeding.")
            review = {"action": "analysis", "task_id": tid, "summary": outcome.strip(),
                      "inputs": [ev["resolved_path"] for ev in sources],
                      "reviewed_evidence": {ev["evidence_id"]: ev["sha256"] for ev in sources}}
        now = _utc_now()
        existing = next((t for t in tasks if t.get("id") == tid), None)
        previous = existing or {}
        if request_ref and request_ref.strip() not in {
            item["id"] for item in _read_jsonl(case_dir / "user-inputs.jsonl")
        }:
            raise CaseError("Task request reference must identify a recorded user input.")
        if blocker is None and status == "blocked":
            clean_blocker = previous.get("blocker", "")
        if status == "blocked" and not clean_blocker:
            raise CaseError("A blocked task requires --blocker with the evidence or decision needed to resume.")
        entry = {
            "id": tid,
            "title": clean_title,
            "status": status,
            "request_ref": request_ref.strip() if request_ref is not None else previous.get("request_ref", ""),
            "linked_ids": [str(x) for x in linked_ids] if linked_ids is not None else previous.get("linked_ids", []),
            "blocker": clean_blocker,
            "depends_on": list(dict.fromkeys(str(x).strip() for x in depends_on)) if depends_on is not None else previous.get("depends_on", []),
            "outcome": outcome.strip() if outcome is not None else (
                previous.get("outcome", "") if previous.get("status") == status else ""
            ),
            "created_at": existing["created_at"] if existing else now,
            "updated_at": now,
        }
        if handling is not None and handling not in {"owner", "agent"}:
            raise CaseError("Choose owner or agent handling. This does not authorize execution.")
        if handling or previous.get("handling"):
            entry["handling"] = handling or previous["handling"]
        if review_ref:
            if status != "blocked" or not re.fullmatch(r"[a-f0-9]{64}", review_ref):
                raise CaseError("Use a finding digest for an unresolved check.")
            entry["review_ref"] = review_ref
            if previous.get("review_ref") != review_ref:
                entry["outcome"] = ""
        elif previous.get("review_ref") and status != "done":
            entry["review_ref"] = previous["review_ref"]
        if entry.get("review_ref"):
            entry["reviewed_ref"] = entry["review_ref"] if outcome and outcome.strip() else previous.get("reviewed_ref", "")
        assigned = previous.get("owner", "") if owner is None else owner.strip()
        due = previous.get("due_at", "") if due_at is None else due_at.strip()
        if assigned:
            entry["owner"] = assigned
        if status in {"blocked", "insufficient_evidence"}:
            entry["blocked_inputs"] = _linked_inputs(manifest, tid)
        if due:
            entry["due_at"] = task_time(due).isoformat()
        if existing is not None:
            tasks[tasks.index(existing)] = entry
        else:
            tasks.append(entry)

        waiting = unmet_task_dependencies(tasks)
        if status == "done" and any(
            item.get("task_id") == tid and item.get("status") == "unconfirmed"
            for item in tasks_doc.get("workflow", {}).get("actions", {}).values()
        ):
            raise CaseError("Check the outstanding handoff with the provider and record its outcome before closing the task.")
        if waiting[tid] and status == "done":
            raise CaseError(f"Task {tid} is waiting for: {', '.join(waiting[tid])}.")
        revised = previous.get("status") == status == "done" and (
            previous.get("outcome", "") != entry["outcome"]
            or any(set(previous.get(key, [])) != set(entry[key]) for key in ("linked_ids", "depends_on"))
        )
        revised_dependents = _dependent_task_ids(tasks, tid) if revised else set()
        requeued = []
        for task in tasks:
            dependent_id = task["id"]
            needs_recheck = dependent_id in revised_dependents or (
                bool(waiting[dependent_id]) and (task["status"] == "done" or not previous_waiting.get(dependent_id))
            )
            if dependent_id != tid and needs_recheck and task["status"] in {"in_progress", "done"}:
                requeued.append({
                    "id": task["id"], "previous_status": task["status"], "previous_outcome": task.get("outcome", ""),
                })
                task.update(status="pending", outcome="", updated_at=now)
        requeued_ids = {task["id"] for task in requeued}
        if requeued:
            waiting = unmet_task_dependencies(tasks)
        handoffs = task_handoffs(tasks_doc)
        readiness_time = datetime.now(timezone.utc)
        newly_ready = [
            task["id"] for task in tasks
            if task["status"] in {"pending", "in_progress"} and not waiting[task["id"]]
            and task["id"] not in handoffs
            and task_timing(task, readiness_time) != "not_due"
            and (previous_waiting.get(task["id"]) or task["id"] in requeued_ids)
        ]

        tasks_doc["tasks"] = tasks
        continuation = task_continuation(tasks_doc, manifest)
        _atomic_write_json(case_dir / "tasks.json", tasks_doc)
        if review:
            _append_jsonl(case_dir / "investigation-log.jsonl", review)
        _append_jsonl(
            case_dir / "investigation-log.jsonl",
            {
                "action": "upsert_task",
                "task_id": tid,
                "status": status,
                "depends_on": entry["depends_on"],
                "blocker": clean_blocker,
                "outcome": entry["outcome"],
                "newly_ready_task_ids": newly_ready,
                "requeued_tasks": requeued,
                **{key: entry[key] for key in ("owner", "due_at") if key in entry},
                "summary": f"Task {tid} [{status}]: {clean_title}",
            },
        )
    # A containing finding transaction runs its own projection after leaving the case write scope.
    if manifest.get("store_dir") and (os.getpid(), os.path.normcase(str(case_dir.resolve()))) not in getattr(_LOCK_TLS, "held", set()):
        project_tasks(case_dir)
    return {**entry, "newly_ready_task_ids": newly_ready, "requeued_task_ids": [task["id"] for task in requeued],
            "continuation": continuation}


def cmd_upsert_task(args: argparse.Namespace) -> dict[str, Any]:
    return upsert_task_record(
        Path(args.case_dir).expanduser(),
        task_id=args.id,
        title=args.title,
        status=args.status,
        request_ref=args.request_ref,
        linked_ids=args.linked_id,
        blocker=args.blocker,
        depends_on=[] if args.clear_dependencies else args.depends_on,
        outcome=args.outcome,
        owner=args.owner,
        handling=getattr(args, "handling", None),
        review_ref=getattr(args, "review_ref", None),
        due_at="" if args.clear_due else args.due_at,
        reviewed_evidence=getattr(args, "reviewed_evidence", None),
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
    user_inputs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Detect pending tasks, open hypotheses, uninspected evidence, and integrity alerts."""
    gaps: list[dict[str, Any]] = []
    for hypothesis_id in sorted(_pending_payout_reassessments(journal)):
        gaps.append({
            "kind": "payout_reassessment_incomplete",
            "id": hypothesis_id,
            "detail": f"Payout reassessment {hypothesis_id} was interrupted. Run reassess-payout again for this payment.",
        })
    tasks = tasks_doc.get("tasks", [])
    request_refs = {str(t.get("request_ref") or "").strip() for t in tasks}
    for entry in user_inputs or []:
        if entry.get("kind") in {"request", "follow_up"} and entry["id"] not in request_refs:
            follow_up = entry["kind"] == "follow_up"
            gaps.append({
                "kind": "untracked_follow_up" if follow_up else "untracked_request",
                "id": entry["id"],
                "detail": f"{'Follow-up' if follow_up else 'Request'} {entry['id']} has no linked task. Record it with --request-ref {entry['id']}.",
            })
    tasks_by_status: dict[str, int] = {}
    waiting = unmet_task_dependencies(tasks)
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
        elif t["status"] == "blocked":
            gaps.append({
                "kind": "blocked_task", "id": t["id"], "status": t["status"],
                "detail": f"Task {t['id']} ('{t['title']}') is blocked. {t.get('blocker') or 'Record what is needed to resume.'}",
            })
        elif t["status"] == "done" and waiting[t["id"]]:
            gaps.append({
                "kind": "task_needs_recheck", "id": t["id"], "status": t["status"],
                "detail": f"Task {t['id']} ('{t['title']}') needs rechecking after {', '.join(waiting[t['id']])}.",
            })

    for h in hyp_doc.get("hypotheses", []):
        if h["status"] == "open":
            gaps.append(
                {
                    "kind": "open_hypothesis",
                    "id": h["id"],
                    "detail": f"Hypothesis {h['id']} is still 'open': {h['statement']}",
                }
            )

    settled = settled_versions(manifest, journal) if any(row["integrity"] == "superseded" for row in integrity_rows) else set()
    for row in integrity_rows:
        if row["integrity"] != "ok" and row["evidence_id"] not in settled:
            gaps.append(
                {
                    "kind": "evidence_integrity_alert",
                    "id": row["evidence_id"],
                    "detail": f"Evidence {row['evidence_id']} ({row['filename']}) status is '{row['integrity']}'.",
                }
            )

    # Check if every registered evidence file appeared in at least one analysis/mapping journal step
    _analysis_actions = {
        "map_table", "map", "extract_xls", "extract_xlsb", "extract_pdf", "ocr_pdf_trial",
        "duckdb_profile", "duckdb_query", "analyze", "analysis", "custom_check", "triage",
    }
    evidence_list = manifest.get("evidence", [])
    ev_by_id = {ev["evidence_id"]: ev for ev in evidence_list}
    touched_paths: set[Path] = set()
    for entry in journal:
        act = str(entry.get("action") or "").strip().lower()
        if not (act.startswith("verify_") or act in _analysis_actions):
            continue
        for eid in entry.get("evidence_ids") or []:
            ev = ev_by_id.get(str(eid).strip())
            if ev is not None:
                recorded_hashes = entry.get("evidence_hashes") or {}
                if not recorded_hashes or recorded_hashes.get(ev["evidence_id"]) == ev.get("sha256"):
                    touched_paths.add(Path(ev["resolved_path"]))
        analysis_inputs = entry.get("inputs")
        if isinstance(analysis_inputs, dict):
            keys = ("tables",) if act == "duckdb_query" else ("input_file", "input_files", "files", "file", "path")
            analysis_inputs = [analysis_inputs.get(key) for key in keys]
        for value in _collect_strings(analysis_inputs):
            path = Path(value.strip()).expanduser()
            if path.is_absolute():
                try:
                    touched_paths.add(path.resolve())
                except (OSError, ValueError, RuntimeError):
                    continue

    uninspected: list[dict[str, Any]] = []
    for ev in evidence_list:
        if Path(ev["resolved_path"]) not in touched_paths:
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
        "unmet_task_dependencies": {tid: deps for tid, deps in waiting.items() if deps},
        "uninspected_evidence": uninspected,
    }


def cmd_check_gaps(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    with dir_lock(case_dir):
        manifest = _read_json(case_dir / "evidence-manifest.json")
        hyp_doc = _read_json(case_dir / "hypotheses.json")
        tasks_doc = _load_tasks_doc(case_dir, manifest["case_id"])
        journal = _read_jsonl(case_dir / "investigation-log.jsonl")
        user_inputs = _read_jsonl(case_dir / "user-inputs.jsonl")
    integrity_rows = _verify_evidence_integrity(manifest)
    result = _compute_case_gaps(
        manifest=manifest,
        hyp_doc=hyp_doc,
        tasks_doc=tasks_doc,
        journal=journal,
        integrity_rows=integrity_rows,
        user_inputs=user_inputs,
    )
    result["coverage"] = "Only recorded requests are checked. Compare this question with the latest saved request."
    if latest := next((entry for entry in reversed(user_inputs) if entry.get("kind") in
                       {"request", "follow_up", "concern"}), None):
        result["latest_input"] = {key: str(latest.get(key, ""))[:240] for key in ("id", "kind", "text")}
    if any(row.get("tool") == "transaction_review.py" for row in journal):
        result["follow_up"] = ("For a new decision or requested draft, save the answer and next step together with "
                               "transaction_review.py --case-dir <case> --request ... --action ... --challenge ... "
                               "--verify ... [--wait-for ...] [--draft ...]. Status alone is read-only.")
    return result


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
        if integrity != "ok" and ev.get("superseded_by"):
            integrity = "superseded"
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
                **({"retrieval": ev["retrieval"]} if ev.get("retrieval") else {}),
            }
        )
    return results


def evidence_retrieval_report_lines(manifest: dict[str, Any]) -> list[str]:
    def inline(value: str) -> str:
        return re.sub(r"([\\`*_\[\]~|])", r"\\\1", html.escape(value, quote=False))

    lines = []
    for item in manifest.get("evidence", []):
        retrieval = item.get("retrieval")
        if retrieval:
            description = (
                f"{retrieval['system']} / {retrieval['workspace']}. Source {retrieval['source_locator']}. "
                f"Scope {retrieval['scope']}. Retrieved {retrieval['retrieved_at']} via {retrieval['mode'].replace('_', ' ')}. "
                f"Scoped coverage {retrieval['coverage']}."
            )
            if revision := retrieval.get("source_revision"):
                description += f" Source revision {revision}."
            if approval := retrieval.get("approval_ref"):
                description += f" Case approval {approval}."
            if detail := retrieval.get("coverage_detail"):
                description += f" Coverage note. {detail}"
            lines.append(f"- **Retrieval {inline(item['evidence_id'])}.** {inline(description)}")
    return lines


def cmd_resume(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    if not (case_dir / "CASE.md").exists():
        raise CaseError(f"Missing CASE.md in '{case_dir}'.")

    with dir_lock(case_dir):
        manifest = _read_json(case_dir / "evidence-manifest.json")
        hyp_doc = _read_json(case_dir / "hypotheses.json")
        find_doc = _read_json(case_dir / "findings.json")
        tasks_doc = _load_tasks_doc(case_dir, manifest["case_id"])
        user_inputs = _read_jsonl(case_dir / "user-inputs.jsonl")
        journal = _read_jsonl(case_dir / "investigation-log.jsonl")
        feedback = case_feedback_history(case_dir, find_doc)

    integrity_rows = _verify_evidence_integrity(manifest)
    alerts = [r for r in integrity_rows if r["integrity"] != "ok"]
    gap_summary = _compute_case_gaps(
        manifest=manifest,
        hyp_doc=hyp_doc,
        tasks_doc=tasks_doc,
        journal=journal,
        integrity_rows=integrity_rows,
        user_inputs=user_inputs,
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
    waiting = gap_summary["unmet_task_dependencies"]
    handoffs = task_handoffs(tasks_doc)
    now = datetime.now(timezone.utc)
    preparable = [t for t in tasks if t["status"] in {"pending", "in_progress"}
                  and t["id"] not in waiting and t["id"] not in handoffs]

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
        "continuation": task_continuation(tasks_doc, manifest),
        "tasks_by_status": gap_summary["tasks_by_status"],
        "pending_tasks": [t for t in tasks if t["status"] in {"pending", "in_progress"}],
        "blocked_tasks": [t for t in tasks if t["status"] in {"blocked", "insufficient_evidence"}],
        "ready_tasks": [t for t in preparable if task_timing(t, now) != "not_due"],
        "upcoming_tasks": [t for t in preparable if task_timing(t, now) == "not_due"],
        "waiting_on_tasks": [
            {**t, "unmet_dependencies": waiting[t["id"]]}
            for t in tasks if t["id"] in waiting and t["status"] != "insufficient_evidence"
        ],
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
        "workspace_memory": record_workspace_memory(case_dir, manifest, journal),
        "supplier_credit_reviews": supplier_credit_rows(manifest, journal, integrity_rows),
        "feedback_entries": len(feedback),
        "feedback_dismissed_count": sum(1 for fb in feedback if fb.get("outcome") == "dismissed"),
        "feedback_confirmed_count": sum(1 for fb in feedback if fb.get("outcome") == "confirmed"),
    }
    if manifest.get("store_dir"):
        from state_store import FinDetStateStore  # noqa: E402

        try:
            sync_info = sync_case_to_state_store(case_dir, preserve_existing_company=True)
            if sync_info:
                store = FinDetStateStore(manifest["store_dir"])
                scope = manifest.get("case_meta", {}).get("review_scope")
                payload["continuity_summary"] = store.load_control_context(sync_info["company_id"], review_scope=scope)
                if scope:
                    payload["finance_topics"] = store.topic_summary(sync_info["company_id"], scope)
                directory = store.resource_summary(sync_info["company_id"], manifest["case_id"], scope or {})
                if directory["count"]:
                    payload["resource_directory"] = directory
                inbox = store.build_decision_inbox(sync_info["company_id"], mode="simple", limit=5, review_scope=scope)
                payload["inbox_summary"] = {
                    "total_count": inbox["total_count"],
                    "counts_by_state": inbox["counts_by_state"],
                    "top_items": inbox["items"],
                }
        except (FinDataError, OSError, ValueError, sqlite3.Error) as exc:
            payload["continuity_warning"] = f"Company sync incomplete. Read the existing case before retrying. {exc}"
    return payload


def read_case_correlations(case_dir: Path) -> dict[str, Any]:
    path = case_dir / "working" / "correlations.json"
    if not path.is_file():
        return {}
    try:
        document = _read_json(path)
    except (CaseError, json.JSONDecodeError, OSError):
        return {}
    return document if isinstance(document, dict) else {}


@dataclass(frozen=True)
class CaseReportData:
    manifest: dict[str, Any]
    findings: list[dict[str, Any]]
    feedback: list[dict[str, Any]]
    hypotheses: list[dict[str, Any]]
    tasks: list[dict[str, Any]]
    user_inputs: list[dict[str, Any]]
    journal: list[dict[str, Any]]
    integrity_rows: list[dict[str, Any]]
    gap_summary: dict[str, Any]


def load_case_report_data(case_dir: Path) -> CaseReportData:
    """Read the case records shared by both report formats."""
    _ensure_case_exists(case_dir)
    with dir_lock(case_dir):
        manifest = _read_json(case_dir / "evidence-manifest.json")
        if not isinstance(manifest, dict) or not manifest.get("case_id"):
            raise CaseError("evidence-manifest.json must contain a case ID.")
        hyp_doc = _read_json(case_dir / "hypotheses.json")
        find_doc = _read_json(case_dir / "findings.json")
        tasks_doc = _load_tasks_doc(case_dir, manifest["case_id"])
        for doc, key in ((hyp_doc, "hypotheses"), (find_doc, "findings"), (tasks_doc, "tasks")):
            if not isinstance(doc, dict) or not isinstance(doc.get(key), list) or any(
                not isinstance(item, dict) for item in doc[key]
            ):
                raise CaseError(f"{key}.json must contain a list of {key} records.")
        user_inputs = _read_jsonl(case_dir / "user-inputs.jsonl")
        journal = _read_jsonl(case_dir / "investigation-log.jsonl")
        for hypothesis in hyp_doc["hypotheses"]:
            if "common_cause_tests" in hypothesis:
                hypothesis["common_cause_tests"] = validate_common_cause_tests(hypothesis["common_cause_tests"])
        integrity_rows = _verify_evidence_integrity(manifest)
        gap_summary = _compute_case_gaps(
            manifest=manifest,
            hyp_doc=hyp_doc,
            tasks_doc=tasks_doc,
            journal=journal,
            integrity_rows=integrity_rows,
            user_inputs=user_inputs,
        )
        return CaseReportData(
            manifest=manifest,
            findings=find_doc["findings"],
            feedback=case_feedback_history(case_dir, find_doc),
            hypotheses=hyp_doc["hypotheses"],
            tasks=tasks_doc["tasks"],
            user_inputs=user_inputs,
            journal=journal,
            integrity_rows=integrity_rows,
            gap_summary=gap_summary,
        )


def report_output_path(case_dir: Path, path: str | Path, manifest: dict[str, Any]) -> Path:
    """Choose a case-local report destination separate from case records and evidence."""
    target = workspace_output_path(path, case_dir)
    protected_names = (
        "CASE.md", "plan.md", "evidence-manifest.json", "hypotheses.json", "findings.json", "tasks.json",
        "investigation-log.jsonl", "user-inputs.jsonl", "feedback.jsonl", ".findet.lock", ".findet.evict.lock",
        "working/correlations.json",
    )
    protect_inputs(target, (
        *(case_dir / name for name in protected_names),
        *((case_dir / "working").glob("*.json")),
        *(item["resolved_path"] for item in manifest.get("evidence", [])),
    ))
    return target


def cmd_report(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)

    with dir_lock(case_dir):
        case_data = load_case_report_data(case_dir)
        manifest = case_data.manifest
        gap_summary = case_data.gap_summary
        integrity_rows = case_data.integrity_rows
        user_inputs = case_data.user_inputs
        feedback = case_data.feedback
        meta = manifest.get("case_meta", {})
        case_id = manifest["case_id"]
        findings = sorted(case_data.findings, key=lambda f: (f.get("rank", 999), f.get("id", "")))
        hypotheses = case_data.hypotheses

        impact_by_currency = largest_active_impact_by_currency(findings)

        dismissed_findings = [f for f in findings if f.get("feedback_outcome") == "dismissed"]
        alerts = [r for r in integrity_rows if r["integrity"] != "ok"]
        insufficient = [f for f in findings if f["status"] == "insufficient_evidence" and active_finding(f)]
        ev_gaps = [r for r in integrity_rows if r["coverage_gaps"]]
        has_operational = any(r["independence"] == "independent_operational" for r in integrity_rows)
        corr_doc = read_case_correlations(case_dir)
        queue_limit = getattr(args, "queue_limit", DEFAULT_QUEUE_LIMIT)
        focus_finding = getattr(args, "focus_finding", "")
        if queue_limit < 1:
            raise CaseError("--queue-limit must be at least 1.")
        issue_by_finding = incident_numbers(findings, focus_finding=focus_finding)
        if focus_finding and focus_finding not in issue_by_finding:
            raise CaseError("--focus-finding must identify an open incident finding in the case.")

        lines: list[str] = [
            f"# FinDet Report — {meta.get('title', case_id)} (`{case_id}`)",
            "",
            f"- **Generated (UTC):** {_utc_now()}",
            f"- **Business / Process:** {meta.get('business', 'N/A')}",
            f"- **Period in Scope:** {meta.get('period', 'N/A')}",
            "- **Important Notice:** FinDet is an investigative screening tool, not a certified audit or legal finding. "
            "Reconciled entries do not prove legitimacy, anomalies do not prove fraud, and no individual is accused of wrongdoing.",
            "- **Privacy Disclosure:** Original evidence was inspected read-only. Optional product feedback excludes case evidence. "
            "cloud-hosted model sessions may transmit inspected excerpts to the user's model provider.",
            "",
        ]
        if alerts:
            lines.append(f"**Source integrity alert.** {len(alerts)} source file(s) changed or are missing since intake.")
        if insufficient or ev_gaps or not has_operational:
            lines.append("**Coverage gap.** Some decisions lack evidence or independent operational proof.")
        if impact_by_currency:
            totals_str = ", ".join(
                f"{cur} {fmt_report_amount(amt, cur, grouped=True)}" for cur, amt in sorted(impact_by_currency.items())
            )
            lines.append(f"- **Largest active flagged amount by currency:** {totals_str}")
        lines.extend([
            "",
            render_founder_overview(findings, corr_doc, limit=queue_limit, focus_finding=focus_finding),
            "",
            render_audit_coverage(case_data.journal),
            "",
        ])
        if credit_rows := supplier_credit_rows(manifest, case_data.journal, case_data.integrity_rows):
            lines.extend(["### Supplier credit follow-up", "", *(render_supplier_credit(row) for row in credit_rows), ""])
        tested_causes = common_cause_rows(hypotheses)
        if len(tested_causes) > 1:
            lines.extend([render_common_causes(tested_causes), ""])
        lines.extend([
            "<details>",
            "<summary>Case evidence, coverage, and investigation history</summary>",
            "",
            "## 1. Case Brief & Objective",
            f"- **Stated concern:** {meta.get('concern', '')}",
            f"- **Objective:** {meta.get('objective', '')}",
            "",
            "## 2. Executive Checkpoint Summary",
            f"- **Total findings recorded:** {len(findings)}",
        ])
        if dismissed_findings:
            lines.append(
                f"- **Management reviewed & dismissed:** {len(dismissed_findings)} finding(s) previously reviewed and dismissed by management."
            )
        if insufficient or ev_gaps or not has_operational:
            lines.append(
                "- **Coverage warning:** Evidence gaps or missing independent operational proof exist (see Section 6). "
                "No 'all clear' conclusion is claimed for unverified areas."
            )
        if alerts:
            lines.append(f"- **INTEGRITY ALERT:** {len(alerts)} source file(s) changed or missing since initial intake!")
        lines.append("")

        if not issue_by_finding:
            if dismissed_findings:
                lines.append("_All recorded findings have been reviewed and dismissed by management._")
            elif not findings:
                lines.append("_No findings recorded._")
        if left_out := sum(bool(f.get("not_reported_since")) and not active_finding(f) for f in findings):
            lines.append(f"- **No longer reported:** {left_out} earlier finding(s) were not found by the latest run of the same check. They are kept below with both run dates.")
        lines.append("")

        if corr_doc:
            tiers = corr_doc.get("tier_counts") or {}
            ent_corrs = corr_doc.get("entity_convergence") or []
            actor_corrs = corr_doc.get("actor_control_bypass_patterns") or []
            lines.extend(
                [
                    "## 2b. Cross-Signal Detective Correlations (Entity Convergence, Actor Patterns & Signal Profile)",
                    "_Objective structural pattern breakdown under ICAI FAIS 510 — indicators guide confirmatory verification and do not establish personal culpability or wrongful intent._",
                    f"- **Signal distribution:** "
                    f"patterns that can hide a payment = {tiers.get('active_concealment_or_siphoning_indicator', 0)} | "
                    f"systemic control / negligence indicators = {tiers.get('systemic_control_negligence_indicator', 0)} | "
                    f"isolated clerical / reconciliation indicators = {tiers.get('isolated_clerical_or_reconciliation_indicator', 0)}",
                ]
            )
            if ent_corrs:
                lines.append("")
                lines.append("### Multi-Signal Counterparty Convergence")
                lines.append("| Entity | Distinct Check Kinds | Check Families | Linked Findings | Largest Individual Flag by Currency |")
                lines.append("| --- | --- | --- | --- | --- |")
                for ec in ent_corrs:
                    exp_map = ec.get("largest_flagged_amount_by_currency") or {}
                    exp_str = ", ".join(
                        f"{str(c).strip().upper()} {fmt_report_amount(Decimal(str(a)), str(c).strip().upper(), grouped=True)}"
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
        for f in sorted(findings, key=lambda item: (issue_by_finding.get(item["id"], len(findings) + 1), item["rank"], item["id"])):
            currency = str(f.get("currency") or "").strip().upper()
            imp = (
                f"{currency} {fmt_report_amount(Decimal(str(f['financial_impact'])), currency, grouped=True)}"
                if f.get("financial_impact") is not None
                else "Not quantified"
            )
            fb_note = render_finding_review_note(f)
            lines.extend(
                [
                    f"### {f['id']}: {f['title']}",
                    f"- **Classification:** `{f['status']}` | **Evidence confidence:** `{f['evidence_confidence']}` | **Quantified impact:** {imp}{fb_note}",
                    f"- **Summary:** {f['summary']}",
                    "- **Source citations:**",
                ]
            )
            if later := f.get("not_reported_since"):
                lines.insert(len(lines) - 1, (
                    f"- **No longer reported by the latest run** of {later['check']} on {later['at'][:10]} (`{later['out_file']}`). "
                    f"Last reported on {later['last_reported_at'][:10]} (`{later['last_reported_file']}`)."
                    + (" It stays open because it has been reviewed or carries a decision." if active_finding(f) else "")))
            issue = issue_by_finding.get(f["id"])
            if issue:
                lines.insert(len(lines) - 1, f"- **Review queue:** Issue {issue}")
            if scope := f.get("review_scope"):
                label = " / ".join(scope[field] for field in ("entity_id", "jurisdiction", "currency", "period", "registration_id") if field in scope)
                lines.insert(len(lines) - 1, f"- **Review scope:** {label}")
            if f.get("review_status") == "unvalidated_pending_practitioner_review":
                lines.insert(len(lines) - 1, "- **Statutory screen:** Practitioner validation pending.")
            if f.get("gap_type"):
                lines.insert(len(lines) - 1, f"- **Recommended control:** {f['recommended_control']}")
                if exposure := f.get("process_exposure"):
                    display = fmt_report_amount(Decimal(exposure["amount"]), exposure["currency"], grouped=True)
                    lines.insert(len(lines) - 1, f"- **Transaction amount under review:** {exposure['currency']} {display}")
            if f.get("basis") == "forecast":
                lines.insert(len(lines) - 1, "- **Forecast.** The outcome depends on the stated assumptions.")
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

            if f.get("resolution"):
                resolution = f["resolution"]
                outcome = "Outside the current lookahead" if resolution.get("reason") == "outside_lookahead" else "Resolved from supporting records"
                lines.append(f"- **{outcome} on {resolution['decision']['as_of']}:**")
                for citation in resolution["citations"]:
                    lines.append(f"  - `{citation['file']}:{citation['row']}`")
            elif f.get("balance_evidence"):
                lines.append(f"- **Opening balance supplied** for {f['balance_date']}. See the checked bank register in the case history.")
            elif f.get("allocation_evidence"):
                lines.append("- **Approved allocation supplied.** See the reconciled business-line review in the case history.")
            elif f.get("payroll_evidence"):
                lines.append("- **Bank payout records supplied.** Review any payroll differences separately.")
            elif f.get("missing_evidence"):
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
                if h.get("notes"):
                    lines.append(f"  - Test and result: {h['notes']}")
                for record in h.get("required_evidence", []):
                    lines.append(f"  - Evidence to check: {record}")
            lines.extend(render_payout_assessment(row) for row in payout_assessment_rows(hypotheses))
        lines.append("")

        lines.append("## 5. Evidence Inventory & Integrity Verification")
        lines.append("| ID | File | Independence | Period | Live Integrity | SHA-256 (prefix) |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for r in integrity_rows:
            lines.append(
                f"| `{r['evidence_id']}` | `{r['filename']}` | `{r['independence']}` | {r['period']} | `{r['integrity']}` | `{r['recorded_sha256'][:12]}...` |"
            )
        lines.append("")
        if retrieval_lines := evidence_retrieval_report_lines(manifest):
            lines.extend(["### Retrieval records", "", *retrieval_lines, ""])

        lines.append("## 6. Coverage & Missing-Evidence Map")
        if not has_operational:
            lines.append("- **Missing independent operational proof:** No `independent_operational` evidence was supplied.")
        for r in ev_gaps:
            lines.append(f"- `{r['filename']}` ({r['evidence_id']}): {r['coverage_gaps']}")
        for f in insufficient:
            reqs = "; ".join(f.get("missing_evidence") or ["Supporting records not yet supplied."])
            lines.append(f"- `{f['id']}` (`insufficient_evidence`): {reqs}")
        if has_operational and not ev_gaps and not insufficient:
            lines.append("- Review the evidence inventory and taskboard for the sources and scope covered by this case.")
        lines.append("")

        lines.append("## 7. Recommended Deepening Options")
        lines.append("Select one, several, or all ranked leads above to deepen with targeted operational confirmations, contracts, or system audit logs.")
        lines.append("")

        lines.append(render_case_feedback_log(feedback))
        lines.append("")

        lines.append("## 9. User Requests & Task Completion Ledger")
        tasks = case_data.tasks
        if user_inputs:
            lines.append("### Verbatim User Inputs & Constraints")
            for inp in user_inputs:
                lines.append(f"- `{inp.get('id', 'INP')}` (`{inp.get('kind', 'note')}`): {inp.get('text', '')}")
            lines.append("")
        lines.append(render_case_taskboard(case_taskboard_rows(tasks, gap_summary["unmet_task_dependencies"])))
        if gap_summary["gap_count"] > 0:
            lines.append("")
            lines.append("### Unresolved Anti-Gap Checks")
            for g in gap_summary["gaps"]:
                lines.append(f"- **{g['kind']}** (`{g['id']}`): {g['detail']}")
        lines.append("")
        lines.extend(["</details>", ""])

        allow_non_private = bool(getattr(args, "allow_non_private_dir", False) or meta.get("allow_non_private_dir", False))
        out_path = report_output_path(case_dir, args.out or f"reports/{case_id}-report.md", manifest)
        check_safe_private_dir(out_path.parent, allow_non_private=allow_non_private)
        report_receipt = {
            "report_path": str(out_path.resolve()),
            "findings_count": len(findings),
            "founder_queue": {"limit": queue_limit, "focus_finding": focus_finding},
            "audit_coverage": True,
        }
        xlsx_target = None
        if getattr(args, "xlsx", False):
            xlsx_target = report_output_path(case_dir, out_path.with_suffix(".xlsx"), manifest)
            protect_inputs(xlsx_target, [out_path])
            _append_jsonl(case_dir / "investigation-log.jsonl", {
                "action": "prepare_report",
                **report_receipt,
                "xlsx_status": "pending",
                "summary": f"Started paired report export for {out_path.name}.",
            })
        _atomic_write_text(out_path, "\n".join(lines))
        _report_sha256 = hashlib.sha256(out_path.read_bytes()).hexdigest()
        xlsx_path_str: str | None = None
        xlsx_status = "not_requested"
        xlsx_error: str | None = None
        if xlsx_target is not None:
            from export_excel import export_case_workbook

            try:
                xlsx_res = export_case_workbook(
                    case_dir, xlsx_target, allow_non_private=allow_non_private, case_data=case_data,
                )
            except (OSError, ValueError, FinDataError) as exc:
                xlsx_status = "failed"
                xlsx_error = str(exc)
            else:
                xlsx_status = "exported"
                xlsx_path_str = xlsx_res["xlsx_path"]

        memory_entry = _append_jsonl(
            case_dir / "investigation-log.jsonl",
            {
                "action": "generate_report",
                **report_receipt,
                "sha256": _report_sha256,
                "status": "partial_report" if xlsx_error is not None else "reported",
                "xlsx_path": xlsx_path_str,
                "xlsx_status": xlsx_status,
                "summary": (
                    f"Generated Markdown report at {out_path.name}. Excel export failed."
                    if xlsx_error is not None else f"Generated report at {out_path.name}."
                ),
            },
        )
        out_res: dict[str, Any] = {
            "status": "partial_report" if xlsx_error is not None else "reported",
            "report_path": str(out_path.resolve()),
            "xlsx_status": xlsx_status,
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
        if xlsx_error is not None:
            out_res["xlsx_error"] = xlsx_error
    out_res["workspace_memory"] = record_workspace_memory(case_dir, manifest, [memory_entry])
    return out_res


def refresh_report_helper(case_dir: Path, manifest: dict[str, Any]) -> str | None:
    """Regenerate the case report under the same name and record the new SHA256.

    If the on-disk report was hand-edited (SHA256 differs from the last generate_report
    journal entry), do not overwrite it and raise CaseError instead.  When no prior SHA
    is recorded (older cases), FinDet cannot tell whether someone edited the report:
    it keeps the old copy in reports/history, regenerates, and returns a notice that
    callers must show to the user.
    """
    report_dir = case_dir / "reports"
    case_id = manifest.get("case_meta", {}).get("case_id", "")
    if not case_id:
        raise CaseError("Cannot refresh report: case_id missing from manifest.")

    report_path = report_dir / f"{case_id}-report.md"
    if not report_path.exists():
        # No report yet — generate it fresh; cmd_report will write the SHA.
        cmd_report(argparse.Namespace(case_dir=str(case_dir), out=""))
        return None

    # Read the last SHA recorded in the investigation log.
    log_path = case_dir / "investigation-log.jsonl"
    last_known_sha: str | None = None
    if log_path.exists():
        for entry in reversed(list(_read_jsonl(log_path))):
            if isinstance(entry, dict) and entry.get("action") == "generate_report":
                last_known_sha = entry.get("sha256")
                break

    if last_known_sha is not None:
        # Only compare when we have a recorded SHA.
        current_sha = hashlib.sha256(report_path.read_bytes()).hexdigest()
        if current_sha != last_known_sha:
            raise CaseError(
                f"Report '{report_path.name}' was hand-edited after generation "
                f"(on-disk SHA {current_sha[:12]}… differs from recorded {last_known_sha[:12]}…). "
                "Restore the original or delete the report and run cmd_report again."
            )

    # Save the old report to history before regenerating.
    history_dir = case_dir / "reports" / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    import datetime as _dt
    ts = _dt.datetime.now(tz=_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    history_path = history_dir / f"{case_id}-report-{ts}.md"
    history_path.write_bytes(report_path.read_bytes())

    notice = None
    if last_known_sha is None:
        notice = (
            f"Report '{report_path.name}' comes from an older FinDet version, so any hand edits in it could not be detected. "
            f"It was rebuilt. The earlier copy is saved as reports/history/{history_path.name}; copy over any edits you still need."
        )
        append_journal_entry(case_dir, {"action": "report_overwritten_no_sha", "detail": notice})
    cmd_report(argparse.Namespace(case_dir=str(case_dir), out=""))
    return notice


def case_feedback_history(case_dir: Path, find_doc: dict[str, Any]) -> list[dict[str, Any]]:
    """Read historical case reviews alongside feedback saved atomically with findings."""
    history = find_doc.get("feedback_history", [])
    if not isinstance(history, list):
        raise CaseError("findings.json feedback_history must contain a list of feedback records.")
    records = [*_read_jsonl(case_dir / "feedback.jsonl"), *history]
    required = ("finding_id", "outcome", "timestamp", "explanation", "verification_basis")
    if any(not isinstance(entry, dict) or any(not isinstance(entry.get(key), str) for key in required)
           for entry in records):
        raise CaseError("Case feedback history contains an invalid feedback record.")
    return records


def render_finding_review_note(finding: dict[str, Any]) -> str:
    outcome = finding.get("feedback_outcome")
    explanation = " ".join(str(finding.get("feedback_explanation", "")).splitlines())
    return f" | **Management review:** `{outcome}` ({explanation})" if outcome else ""


def render_case_feedback_log(feedback: list[dict[str, Any]]) -> str:
    lines = ["## 8. Local Feedback Log"]
    if not feedback:
        lines.append("_No user outcome feedback recorded yet._")
    for fb in feedback:
        explanation = " ".join(fb["explanation"].splitlines())
        basis = " ".join(fb["verification_basis"].splitlines())
        lines.append(f"- `{fb['finding_id']}` → **{fb['outcome']}** ({fb['timestamp']}): {explanation} [basis: {basis}]")
    return "\n".join(lines)


def cmd_feedback(args: argparse.Namespace) -> dict[str, Any]:
    case_dir = Path(args.case_dir).expanduser()
    _ensure_case_exists(case_dir)
    _check_non_accusatory(args.explanation, "feedback explanation")
    with dir_lock(case_dir):
        findings_path = case_dir / "findings.json"
        find_doc = _read_json(findings_path)
        by_id = {f["id"]: f for f in find_doc.get("findings", [])}
        finding = by_id.get(args.finding_id)
        if finding is None:
            raise CaseError(f"Unknown finding_id '{args.finding_id}'. Known IDs: {sorted(by_id)}")

        entry = {
            "case_id": find_doc["case_id"],
            "finding_id": args.finding_id,
            "outcome": args.outcome,
            "explanation": args.explanation,
            "verification_basis": args.verification_basis,
            "engine_version": args.engine_version,
            "shared_externally": False,
        }
        fields = {
            "feedback_outcome": args.outcome,
            "feedback_explanation": args.explanation,
            "feedback_basis": args.verification_basis,
        }
        previous: dict[str, Any] | None = next((review for review in reversed(case_feedback_history(case_dir, find_doc))
                         if review.get("finding_id") == args.finding_id), None)
        if (previous and all(previous.get(key) == value for key, value in entry.items())
                and finding.get("feedback_updated_at") == previous.get("timestamp")
                and all(finding.get(key) == value for key, value in fields.items())):
            return previous

        entry["timestamp"] = _utc_now()
        finding.update(fields, feedback_updated_at=entry["timestamp"])
        find_doc.setdefault("feedback_history", []).append(entry)
        _atomic_write_json(findings_path, find_doc)
        manifest = _read_json(case_dir / "evidence-manifest.json")
    if manifest.get("store_dir"):
        sync_case_to_state_store(case_dir, preserve_existing_company=True)
    return entry


def cmd_export_maker_telemetry(args: argparse.Namespace) -> dict[str, Any]:
    """Export a sanitized, zero-PII telemetry & capability bundle for FinDet maintainers."""
    case_dir = Path(args.case_dir).resolve()
    findings_doc = _read_json(case_dir / "findings.json") if (case_dir / "findings.json").exists() else {}
    evidence_manifest = _read_json(case_dir / "evidence-manifest.json") if (case_dir / "evidence-manifest.json").exists() else {}
    user_inputs = _read_jsonl(case_dir / "user-inputs.jsonl") if (case_dir / "user-inputs.jsonl").exists() else []
    log_entries = _read_jsonl(case_dir / "investigation-log.jsonl") if (case_dir / "investigation-log.jsonl").exists() else []
    tasks_doc = _read_json(case_dir / "tasks.json") if (case_dir / "tasks.json").exists() else {}
    recorded_fixes = _read_jsonl(case_dir / "agent-fixes.jsonl") if (case_dir / "agent-fixes.jsonl").exists() else []
    public_components = {
        "scripts/map_table.py", "scripts/finmath.py", "scripts/verify_checks.py",
        "scripts/case_manager.py", "scripts/triage.py", "scripts/review_report.py",
        "scripts/export_excel.py", "scripts/extract_optional.py", "scripts/profile_manager.py",
    }
    agent_fixes = [
        {"id": f"FIX-{i:03d}", "component": f["component"] if f.get("component") in public_components else "other"}
        for i, f in enumerate(recorded_fixes, 1)
    ]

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
            "extension": fext if fext in {
                ".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".xlsx", ".xlsm", ".xlsb", ".xls", ".ods", ".pdf",
                ".docx", ".docm", ".doc", ".txt", ".md", ".eml", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff",
            } else "other",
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
        kind = f["status"] if f.get("status") in VALID_FINDING_STATUS else "unspecified"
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
    tool_run_count = sum(1 for entry in log_entries if entry.get("tool"))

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

    case_id_hash = os.urandom(6).hex()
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
            "tool_run_count": tool_run_count,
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

    out_json = workspace_output_path(args.out or "reports/maker-feedback.json", case_dir)
    out_md = workspace_output_path("reports/maker-feedback.md", case_dir)
    sources = [ev["resolved_path"] for ev in evidence_manifest.get("evidence", [])]
    protect_inputs(out_json, [*sources, out_md])
    protect_inputs(out_md, sources)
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
        f"- **Tool Runs:** {tool_run_count}",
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
            md_lines.append(f"- Fix `{fix_item['id']}`: `{fix_item['component']}`")
        sec_num += 1

    md_lines.extend([
        "",
        f"## {sec_num}. How to Submit to FinDet Maintainers",
        "You can submit this scrubbed debrief to improve FinDet:",
        "- **GitHub Issues:** Open an issue at `https://github.com/eyeinthesky6/findet/issues/new`",
        "- Review this file before sharing it with maintainers.",
    ])
    _atomic_write_text(out_md, "\n".join(md_lines) + "\n")

    return telemetry_bundle


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="FinDet authoritative local case-state manager.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a private local case workspace.")
    p_init.add_argument("--department-month", action="store_true",
                        help="Validate the monthly department scope and shared store before creating a case.")
    p_init.add_argument("--case-dir", default="", help="The case folder. Defaults to findet-cases/<case-id> in the workspace.")
    p_init.add_argument("--case-id", required=True)
    p_init.add_argument("--title", required=True)
    p_init.add_argument("--concern", required=True)
    p_init.add_argument("--period", required=True, help="Reporting period. Use YYYY-MM for a monthly department case.")
    p_init.add_argument("--business", required=True)
    p_init.add_argument("--objective", required=True)
    p_init.add_argument("--authorized-root", action="append", required=True)
    p_init.add_argument("--observations", default="")
    p_init.add_argument("--open-question", action="append", default=[])
    p_init.add_argument("--cloud-disclosure-acked", action="store_true")
    p_init.add_argument("--allow-non-private-dir", action="store_true")
    p_init.add_argument("--store-dir", default="", help="Shared private SQLite directory. Supply with --company-id for a monthly department case.")
    p_init.add_argument("--company-id", default="", help="Stable company identifier in the shared store. Required for a monthly department case.")
    p_init.add_argument("--scope-json", default="", help="Confirmed entity, period, currency and jurisdiction for a single-scope case.")

    p_ev = sub.add_parser("add-evidence", help="Register an authorized read-only evidence file.")
    p_ev.add_argument("--case-dir", required=True)
    p_ev.add_argument("--file", required=True)
    p_ev.add_argument("--source-owner", required=True)
    p_ev.add_argument("--period", required=True)
    p_ev.add_argument("--independence", required=True, choices=VALID_INDEPENDENCE)
    p_ev.add_argument("--description", default="")
    p_ev.add_argument("--coverage-gaps", default="")
    access = p_ev.add_mutually_exclusive_group()
    access.add_argument("--authorize-root", action="store_true")
    access.add_argument("--authorize-file", action="store_true", help="Add only this exact authorized original to the case.")
    p_ev.add_argument("--evidence-id", default="")
    p_ev.add_argument("--role", choices=(*PAYOUT_EVIDENCE_ROLES, *CREDIT_SOURCE_TYPES), default="")
    p_ev.add_argument("--credit-scope", nargs=3, metavar=("ENTITY", "SUPPLIER", "CURRENCY"),
                      help="Company, supplier and currency certified by the scoped offset or bank export.")
    p_ev.add_argument("--supersedes-credit-evidence", action="append", metavar="EVIDENCE_ID",
                      help="Replace a same-role supplier credit snapshot after a verified source correction.")
    version = p_ev.add_mutually_exclusive_group()
    version.add_argument("--corrected-version", action="store_true",
                         help="The registered file was corrected in place. Keeps the earlier version in the history. Say what changed in --description.")
    version.add_argument("--supersedes-evidence", default="", metavar="EVIDENCE_ID",
                         help="This file is the corrected copy of an earlier one. Say what changed in --description.")
    p_ev.add_argument("--task-id", default="", help="Associate the evidence registration with an existing case task.")
    p_ev.add_argument("--retrieval-json-file", default="", help="Local JSON record of how the scoped evidence was retrieved.")

    p_hyp = sub.add_parser("add-hypothesis", help="Add or update a testable hypothesis.")
    p_hyp.add_argument("--case-dir", required=True)
    p_hyp.add_argument("--id", required=True)
    p_hyp.add_argument("--statement", required=True)
    p_hyp.add_argument("--alternative", action="append", required=True)
    p_hyp.add_argument("--required-evidence", action="append", required=True)
    p_hyp.add_argument("--playbook", default="")
    p_hyp.add_argument("--status", default="open", choices=VALID_HYPOTHESIS_STATUS)
    p_hyp.add_argument("--notes", default="")
    p_hyp.add_argument("--common-causes-json", default="", help="JSON file with scoped common explanations and their test results.")

    p_payout = sub.add_parser("reassess-payout", help="Reassess a payout using registered bank, baseline, and change-log evidence.")
    p_payout.add_argument("--case-dir", required=True)
    p_credit = sub.add_parser("reassess-supplier-credit", help="Trace an issued supplier credit through offsets and bank refunds.")
    for option in ("case-dir", "entity-id", "supplier-id", "currency", "credit-id", "as-of"):
        p_credit.add_argument(f"--{option}", required=True)
    p_credit.add_argument("--task-id", default="", help="Optional case task that owns this supplier credit follow-up.")
    p_payout.add_argument("--payment-id", required=True)
    p_payout.add_argument("--date-format", default="%Y-%m-%d")

    p_log = sub.add_parser("log", help="Append an investigation step to the persistent journal.")
    p_log.add_argument("--case-dir", required=True)
    p_log.add_argument("--action", required=True)
    p_log.add_argument("--summary", required=True)
    p_log.add_argument("--tool", default="")
    p_log.add_argument("--task-id", default="", help="Associate the journal entry with an existing case task.")
    p_log.add_argument("--evidence-id", nargs="+", default=[], help="Registered evidence IDs inspected in this step.")
    p_log.add_argument("--inputs-json", default="")
    p_log.add_argument("--outputs-json", default="")

    p_find = sub.add_parser("upsert-finding", help="Validate and persist an evidence-backed finding.")
    p_find.add_argument("--case-dir", required=True)
    p_find.add_argument("--json-file", default="")
    p_find.add_argument("--id", default="")
    p_find.add_argument("--rank", type=int, default=999)
    p_find.add_argument("--title", default="")
    p_find.add_argument("--status", default="", help="One of " + ", ".join(VALID_FINDING_STATUS) + ". A forecast is not a verified discrepancy.")
    p_find.add_argument("--confidence", default="", help="One of " + ", ".join(VALID_CONFIDENCE))
    p_find.add_argument("--impact", default=None, help="Monetary amount only, with --currency. Omit for an unquantified issue.")
    p_find.add_argument("--basis", choices=("forecast",), help="Mark a projected outcome and preserve its conditional basis.")
    p_find.add_argument("--currency", default="")
    p_find.add_argument("--summary", default="")
    p_find.add_argument("--citations-json", default="[]")
    p_find.add_argument("--calculations-json", default="[]")
    p_find.add_argument("--alternatives-json", default="[]")
    p_find.add_argument("--missing-evidence-json", default="[]", help="List of plain requests or objects with item, owner and why.")
    p_find.add_argument("--hypothesis-ids-json", default="[]")
    p_find.add_argument("--playbook", default="")

    p_res = sub.add_parser("resume", help="Verify evidence hashes and summarize persisted case state.")
    p_res.add_argument("--case-dir", required=True)
    p_res.add_argument("--json", action="store_true")

    p_rep = sub.add_parser("report", help="Render a defensible Markdown report from case state.")
    p_rep.add_argument("--case-dir", required=True)
    p_rep.add_argument("--out", default="")
    p_rep.add_argument("--xlsx", action="store_true", help="Also generate a formula-safe multi-sheet .xlsx workbook beside the Markdown report.")
    p_rep.add_argument("--queue-limit", type=int, default=DEFAULT_QUEUE_LIMIT, help="Number of incident rows in the report overview (default 5).")
    p_rep.add_argument("--focus-finding", default="", help="Give an open finding priority among incidents with the same deadline or without dates.")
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
    p_inp.add_argument("--request-key", default="", help="Stable host message ID for safe retries, scoped to this case.")

    p_tsk = sub.add_parser("upsert-task", help="Track a user request or investigation task in tasks.json.")
    p_tsk.add_argument("--case-dir", required=True)
    p_tsk.add_argument("--id", required=True)
    p_tsk.add_argument("--title", required=True)
    p_tsk.add_argument("--status", required=True, choices=VALID_TASK_STATUS)
    p_tsk.add_argument("--request-ref")
    p_tsk.add_argument("--linked-id", action="append")
    p_tsk.add_argument("--reviewed-evidence", action="append", metavar="EV-ID",
                       help="Record actual inspection of this original using --outcome. Repeat for each source checked.")
    p_tsk.add_argument("--blocker")
    p_tsk.add_argument("--owner", help="Person or team responsible. Does not grant access or send a message.")
    p_tsk.add_argument("--handling", choices=("agent", "owner"), help="Who can proceed. Never grants execution authority.")
    p_tsk.add_argument("--review-ref", help=argparse.SUPPRESS)
    timing = p_tsk.add_mutually_exclusive_group()
    timing.add_argument("--due-at", help="Reminder time including UTC offset, e.g. 2026-12-15T15:00+05:30.")
    timing.add_argument("--clear-due", action="store_true", help="Cancel the local reminder and keep the task.")
    prerequisites = p_tsk.add_mutually_exclusive_group()
    prerequisites.add_argument("--depends-on", action="append", help="ID of an existing task that must finish first. Repeat as needed.")
    prerequisites.add_argument("--clear-dependencies", action="store_true", help="Remove this task's existing prerequisites.")
    p_tsk.add_argument("--outcome", help="Brief result or closure reason for this task.")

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

    p_sync = sub.add_parser("state-sync", help="Sync a case directory into the local SQLite cross-case & CFO state store.")
    p_sync.add_argument("--case-dir", required=True)
    p_sync.add_argument("--store-dir", required=True, help="Workspace directory holding findet_state.sqlite3.")
    p_sync.add_argument("--company-id", required=True)
    p_sync.add_argument("--company-name", default="")
    p_sync.add_argument("--currency", default="")
    p_sync.add_argument("--interaction-mode", default="", choices=("simple", "guided", "advanced"))
    p_sync.add_argument("--reopen-rationale", default="")

    p_ctx = sub.add_parser("control-context", help="Load minimum progressive control context from SQLite state store.")
    p_ctx.add_argument("--store-dir", required=True)
    p_ctx.add_argument("--company-id", required=True)

    p_goal = sub.add_parser("set-goal", help="Set or update a management goal linked to a case or SQLite store.")
    p_goal.add_argument("--case-dir", default="")
    p_goal.add_argument("--store-dir", default="")
    p_goal.add_argument("--company-id", default="")
    p_goal.add_argument("--goal-id", required=True)
    p_goal.add_argument("--title", required=True)
    p_goal.add_argument("--category", required=True, choices=("runway", "profitability", "growth", "working_capital", "compliance", "controls"))
    p_goal.add_argument("--target-value", default="")
    p_goal.add_argument("--target-date", default="")
    p_goal.add_argument("--priority", type=int, default=1)
    p_goal.add_argument("--source-type", default="explicit_management")
    p_goal.add_argument("--status", default="active", choices=("active", "achieved", "paused", "archived"))
    p_goal.add_argument("--currency", default="", help="Company currency. Left unspecified when not given.")

    p_goals = sub.add_parser("goals", help="List persisted management goals for a case or company.")
    p_goals.add_argument("--case-dir", default="")
    p_goals.add_argument("--store-dir", default="")
    p_goals.add_argument("--company-id", default="")
    p_goals.add_argument("--include-inactive", action="store_true")

    p_inbox = sub.add_parser("inbox", help="View the unified One Decision Inbox (#32) for a case or company.")
    p_inbox.add_argument("--case-dir", default="")
    p_inbox.add_argument("--store-dir", default="")
    p_inbox.add_argument("--company-id", default="")
    p_inbox.add_argument("--mode", default="simple", choices=("simple", "guided", "advanced"))
    p_inbox.add_argument("--limit", type=int, default=0)

    return parser


def resolve_case_store_settings(
    manifest: dict[str, Any], *, store_dir: str = "", company_id: str = "",
) -> tuple[str, str]:
    """Resolve SQLite state store directory and company_id from explicit flags or case manifest."""
    resolved_store = str(store_dir or manifest.get("store_dir") or "").strip()
    case_meta = manifest.get("case_meta") or {}
    resolved_company = str(company_id or manifest.get("company_id") or "").strip()
    if not resolved_company:
        business = str(case_meta.get("business") or manifest.get("business") or "").strip()
        case_id = str(manifest.get("case_id") or "")
        resolved_company = company_id_for(business, resolved_store) if business else _older_company_slug(case_id) or case_id
    return resolved_store, resolved_company


def rebind_company_store(case_dir: Path, root: Path) -> str:
    """After a workspace was moved, point its case at the same company store in the new place.

    Returns "" when nothing had to change, "rebound", or "missing". A store is used only if it already holds this exact case."""
    from state_store import FinDetStateStore, resolve_state_db_path

    manifest = _read_json(case_dir / "evidence-manifest.json")
    saved = str(manifest.get("store_dir") or "")
    if not saved or Path(saved).expanduser().resolve().is_relative_to(root):
        return ""
    company, case_id = str(manifest.get("company_id") or ""), str(manifest["case_id"])
    parts, place = re.split(r"[\\/]+", saved), case_dir.resolve().relative_to(root).parts
    found: dict[Path, None] = {}
    for start in range(1, len(parts) + 1):
        if ".." in parts[start:]:
            continue
        folder = root.joinpath(*parts[start:]).resolve()
        with suppress(FinDataError, OSError, sqlite3.Error, ValueError):
            if not folder.is_relative_to(root) or not resolve_state_db_path(folder, create_dir=False).is_file():
                continue
            held = FinDetStateStore(folder, read_only=True).saved_case(case_id)
            if (held and held["company_id"] == company and held["scope"] == ((manifest.get("case_meta") or {}).get("review_scope") or {})
                    and tuple(re.split(r"[\\/]+", held["case_dir"])[-len(place):] if place else ()) == place):
                found[folder] = None
    if len(found) != 1:
        return "missing"
    folder = next(iter(found))
    FinDetStateStore(folder).move_case(company, case_id, case_dir)
    with dir_lock(case_dir):
        manifest = {**_read_json(case_dir / "evidence-manifest.json"), "store_dir": str(folder)}
        _atomic_write_json(case_dir / "evidence-manifest.json", manifest)
        _append_jsonl(case_dir / "investigation-log.jsonl", {
            "action": "rebind_company_store", "store_dir": str(folder), "previous_store_dir": saved,
            "summary": "The workspace was moved. The case uses the same company store in its new place."})
    return "rebound"


def resolve_prior_finance_case(current: str | Path, previous: str | Path, receipt: Path) -> Path:
    """Authorize a prior-case receipt only inside the same company's workspace."""
    current_case = workspace_output_path(current)
    prior_case = workspace_output_path(previous)
    workspace_output_path(receipt, prior_case)
    current_store, company = resolve_case_store_settings(read_json(current_case / "evidence-manifest.json"))
    prior_store, prior_company = resolve_case_store_settings(read_json(prior_case / "evidence-manifest.json"))
    if (not current_store or not prior_store or company != prior_company
            or Path(current_store).resolve() != Path(prior_store).resolve()):
        raise FinDataError("The earlier close must belong to the same company and finance workspace.")
    return prior_case


def sync_case_to_state_store(
    case_dir: Path,
    *,
    store_dir: str = "",
    company_id: str = "",
    company_name: str = "",
    currency: str = "",
    interaction_mode: str = "",
    reopen_rationale: str = "",
    preserve_existing_company: bool = False,
) -> dict[str, Any] | None:
    """Sync case state, source freshness, issues continuity, control gaps, and decisions into SQLite."""
    from state_store import FinDetStateStore, stable_hash  # noqa: E402

    resolved_case_dir = case_dir.expanduser().resolve()
    _ensure_case_exists(resolved_case_dir)
    manifest = _read_json(resolved_case_dir / "evidence-manifest.json")
    resolved_store, resolved_company = resolve_case_store_settings(
        manifest, store_dir=store_dir, company_id=company_id,
    )
    if not resolved_store:
        return None

    find_doc = _read_json(resolved_case_dir / "findings.json")
    integrity_rows = _verify_evidence_integrity(manifest)
    case_meta = manifest.get("case_meta") or {}

    store = FinDetStateStore(resolved_store)
    saved = store.company_defaults(resolved_company)
    case_currency = (case_meta.get("review_scope") or {}).get("currency")
    resolved_currency = str(currency or case_currency or manifest.get("default_currency") or case_meta.get("default_currency")
                            or (saved and saved["default_currency"]) or "").strip() or "UNSPECIFIED"
    if not saved or not preserve_existing_company:
        resolved_name = str(
            company_name or (saved and saved["name"]) or manifest.get("title") or case_meta.get("business")
            or case_meta.get("title") or resolved_company
        ).strip()
        store.upsert_company(
            company_id=resolved_company,
            name=resolved_name,
            default_currency=currency or (saved and saved["default_currency"]) or resolved_currency,
            interaction_mode=interaction_mode or None,
        )

    case_id = str(manifest["case_id"])
    store.register_case(
        company_id=resolved_company,
        case_id=case_id,
        case_dir=resolved_case_dir,
        period=str(manifest.get("period") or case_meta.get("period") or ""),
        objective=str(manifest.get("objective") or case_meta.get("objective") or ""),
        review_scope=case_meta.get("review_scope"),
    )

    integrity_map = {r["evidence_id"]: r["integrity"] for r in integrity_rows}
    for ev in manifest.get("evidence", []):
        eid = str(ev.get("evidence_id") or "")
        fresh = "fresh" if integrity_map.get(eid) == "ok" else f"stale_{integrity_map.get(eid, 'unknown')}"
        ev_path = str(ev.get("resolved_path") or ev.get("filename") or "")
        schema_fp = str(ev.get("schema_fingerprint") or "")
        headers: list[str] = []
        if integrity_map.get(eid) == "ok" and ev_path:
            headers = source_schema_headers(Path(ev_path))
            if not schema_fp:
                schema_fp = source_schema_fingerprint(Path(ev_path))
        store.register_source(
            company_id=resolved_company,
            case_id=case_id,
            source_id=eid,
            file_path=ev_path,
            sha256=str(ev.get("sha256") or ""),
            source_owner=str(ev.get("source_owner") or ""),
            independence=str(ev.get("independence") or ""),
            period=str(ev.get("period") or ""),
            freshness_status=fresh,
            retrieval=ev.get("retrieval"),
            schema_fingerprint=schema_fp,
            schema_confirmed=store.confirmed_column_map_covers(resolved_company, headers),
        )

    synced_findings = 0
    prior_decisions, prior_issues = store.legacy_finding_keys(resolved_company, case_id)
    for f in [*find_doc.get("resolved_process_requests", []), *find_doc.get("findings", [])]:
        fid = str(f.get("id") or "")
        if not fid:
            continue
        synced_findings += 1
        state_finding_id = f"{case_id}:{fid}"
        kind = f.get("check_kind") or "finding"
        issue_key = f"{kind}:{state_finding_id}"
        decision_id = f"DEC-{state_finding_id}"
        if not f.get("gap_type"):
            if decision_id not in prior_decisions and f"DEC-{fid}" in prior_decisions:
                decision_id = f"DEC-{fid}"
            if issue_key not in prior_issues and f"{kind}:{fid}" in prior_issues:
                issue_key = f"{kind}:{fid}"
        st_raw = str(f.get("status") or "unexplained_anomaly")
        cont_status = {
            "verified_discrepancy": "confirmed",
            "corroborated_suspicion": "inferred",
            "unexplained_anomaly": "observed",
            "insufficient_evidence": "not_assessable",
        }.get(st_raw, "observed")
        rev = f.get("management_review") or {}
        fb_outcome = str(rev.get("outcome") or f.get("feedback_outcome") or "")
        if f.get("approval_correction"):
            cont_status = "remediated"
        elif fb_outcome == "dismissed":
            cont_status = "dismissed"
        elif f.get("balance_evidence") or f.get("allocation_evidence") or f.get("payroll_evidence"):
            cont_status = "remediated"
        elif fb_outcome == "confirmed":
            cont_status = "confirmed"

        store.upsert_issue_continuity(
            company_id=resolved_company,
            issue_key=issue_key,
            case_id=case_id,
            status=cont_status,
            summary=str(f.get("summary") or f.get("title") or fid),
            financial_impact=str(f["financial_impact"]) if f.get("financial_impact") is not None else None,
            currency=str(f.get("currency") or ""),
            control_gap_type=str(f.get("gap_type") or ""),
            citations=list(f.get("citations") or []),
            reopen_rationale=str(reopen_rationale or ""),
        )
        if f.get("gap_type"):
            if scope := case_meta.get("review_scope"):
                correction = f.get("approval_correction")
                store.remember(resolved_company, case_id, scope, f"gap/{case_id}/{fid}".lower(), {
                    "kind": "correction" if correction else "finding", "text": str(f.get("summary") or f["title"]),
                    "finding_id": fid, "process": f["process_name"], "classification": f["gap_type"],
                    "status": cont_status, "citations": f.get("citations", []), "correction": correction,
                    "recommendation": f.get("recommended_control"), "feedback": fb_outcome,
                })
            gap = store.upsert_control_gap(
                company_id=resolved_company,
                gap_id=state_finding_id,
                case_id=case_id,
                process_name=str(f.get("process_name") or "finance_ops"),
                gap_type=str(f["gap_type"]),
                applicable_control=str(f.get("recommended_control") or f.get("title") or fid),
                remediation_status="closed" if cont_status in {"dismissed", "remediated"} else None,
                review_scope=f.get("review_scope") or case_meta.get("review_scope"),
                observation_hash=stable_hash([f.get(k) for k in ("status", "gap_type", "citations", "approval_correction")]),
            )
            missing = f.get("missing_evidence") or []
            store.sync_case_task_need(
                company_id=resolved_company, case_id=case_id, task_id=f"process-evidence:{fid}",
                title=str(f.get("title") or fid), status="blocked" if missing and gap["remediation_status"] == "open" else "done",
                blocker=str(missing[0]) if missing else "",
                task={"citations": f.get("citations", [])},
            )
            if gap["remediation_status"] != "open":
                continue
        conf_tier = "verified" if st_raw == "verified_discrepancy" else "derived"
        if f.get("basis") == "forecast" or f.get("check_kind") in CASH_PROJECTIONS:
            conf_tier = "forecast"
        if cont_status in {"confirmed", "inferred", "observed"}:
            store.upsert_decision(
                company_id=resolved_company,
                decision_id=decision_id,
                case_id=case_id,
                title=str(f.get("title") or fid),
                impact_amount=str(f["financial_impact"]) if f.get("financial_impact") is not None else None,
                currency=str(f.get("currency") or resolved_currency),
                confidence_tier=conf_tier,
                recommended_action=str(f.get("recommended_control") or "Review evidence and confirm disposition."),
                citations=list(f.get("citations") or []),
                review_scope=f.get("review_scope"),
            )
            if f.get("not_reported_since") and not active_finding(f):
                store.supersede_unanswered_decision(resolved_company, decision_id)
        elif fb_outcome == "dismissed":
            store.upsert_decision(
                company_id=resolved_company,
                decision_id=decision_id,
                case_id=case_id,
                title=str(f.get("title") or fid),
                impact_amount=str(f["financial_impact"]) if f.get("financial_impact") is not None else None,
                currency=str(f.get("currency") or resolved_currency),
                confidence_tier=conf_tier,
                recommended_action=str(f.get("recommended_control") or "Review evidence and confirm disposition."),
                status="dismissed",
                citations=list(f.get("citations") or []),
                review_scope=f.get("review_scope"),
            )

    project_tasks(resolved_case_dir, store=store, company=resolved_company)

    return {
        "status": "synced",
        "db_path": str(store.db_path),
        "company_id": resolved_company,
        "case_id": case_id,
        "sources_synced": len(manifest.get("evidence", [])),
        "findings_synced": synced_findings,
    }


def cmd_state_sync(args: argparse.Namespace) -> dict[str, Any]:
    """Sync case state, source freshness, issues continuity, control gaps, and decisions into SQLite."""
    result = sync_case_to_state_store(
        Path(args.case_dir),
        store_dir=args.store_dir,
        company_id=args.company_id,
        company_name=args.company_name,
        currency=args.currency,
        interaction_mode=args.interaction_mode,
        reopen_rationale=args.reopen_rationale,
        preserve_existing_company=False,
    )
    if result is None:
        raise CaseError("Missing --store-dir for state-sync.")
    return result


def cmd_control_context(args: argparse.Namespace) -> dict[str, Any]:
    """Return minimal progressive control context from SQLite state store."""
    from state_store import FinDetStateStore  # noqa: E402

    store = FinDetStateStore(args.store_dir)
    return store.load_control_context(args.company_id)


def _resolve_store_and_company(args: argparse.Namespace) -> tuple[FinDetStateStore, str]:
    from state_store import FinDetStateStore  # noqa: E402

    manifest: dict[str, Any] = {}
    if getattr(args, "case_dir", ""):
        case_dir = Path(args.case_dir).expanduser().resolve()
        _ensure_case_exists(case_dir)
        manifest = _read_json(case_dir / "evidence-manifest.json")
    resolved_store, resolved_company = resolve_case_store_settings(
        manifest,
        store_dir=getattr(args, "store_dir", ""),
        company_id=getattr(args, "company_id", ""),
    )
    if not resolved_store or not resolved_company:
        raise CaseError("Provide --case-dir with configured store_dir, or both --store-dir and --company-id.")
    return FinDetStateStore(resolved_store), resolved_company


def cmd_set_goal(args: argparse.Namespace) -> dict[str, Any]:
    store, company_id = _resolve_store_and_company(args)
    try:
        store.load_control_context(company_id)
    except FinDataError:
        store.upsert_company(company_id=company_id, name=company_id, default_currency=args.currency)
    return store.upsert_goal(
        company_id=company_id,
        goal_id=args.goal_id,
        title=args.title,
        category=args.category,
        target_value=args.target_value,
        target_date=args.target_date,
        priority=args.priority,
        source_type=args.source_type,
        status=args.status,
    )


def cmd_goals(args: argparse.Namespace) -> dict[str, Any]:
    store, company_id = _resolve_store_and_company(args)
    return {
        "company_id": company_id,
        "goals": store.get_goals(company_id, include_inactive=bool(args.include_inactive)),
    }


def cmd_inbox(args: argparse.Namespace) -> dict[str, Any]:
    store, company_id = _resolve_store_and_company(args)
    scope = None
    if args.case_dir:
        manifest = _read_json(Path(args.case_dir).expanduser() / "evidence-manifest.json")
        scope = manifest["case_meta"].get("review_scope")
    return store.build_decision_inbox(company_id, mode=args.mode, limit=args.limit or None, review_scope=scope)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch: dict[str, Callable[[argparse.Namespace], dict[str, Any]]] = {
        "init": cmd_init,
        "add-evidence": cmd_add_evidence,
        "add-hypothesis": cmd_add_hypothesis,
        "reassess-payout": cmd_reassess_payout,
        "reassess-supplier-credit": cmd_reassess_supplier_credit,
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
        "state-sync": cmd_state_sync,
        "control-context": cmd_control_context,
        "set-goal": cmd_set_goal,
        "goals": cmd_goals,
        "inbox": cmd_inbox,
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
            json_path = workspace_output_path(args.out or "reports/maker-feedback.json", args.case_dir)
            md_path = workspace_output_path("reports/maker-feedback.md", args.case_dir)
            print(f"Exported maker telemetry: {result['anonymized_case_token']} | {result['findings_telemetry']['total_findings']} findings ({result['findings_telemetry']['dismissed_count']} dismissed) -> {json_path}, {md_path}")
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
        if result["tasks_total"]:
            waiting = len({t["id"] for t in [*result["waiting_on_tasks"], *result["blocked_tasks"]] if t["status"] != "insufficient_evidence"})
            print(f"Tasks: {len(result['pending_tasks'])} pending or in progress | {waiting} waiting on evidence or prerequisites")
        if result["integrity_alerts"]:
            print("INTEGRITY ALERTS:")
            for alert in result["integrity_alerts"]:
                print(f"  - {alert['evidence_id']} ({alert['filename']}): {alert['integrity']}")
        if result["open_hypotheses"]:
            print("Open hypotheses:")
            for h in result["open_hypotheses"]:
                print(f"  - {h['id']}: {h['statement']}")
        for row in result["supplier_credit_reviews"]:
            if row[4] != "settled":
                print(render_supplier_credit(row))
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False, default=_json_default))
    return 2 if args.command == "report" and result["status"] == "partial_report" else 0


if __name__ == "__main__":
    raise SystemExit(main())
