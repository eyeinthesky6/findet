#!/usr/bin/env python3
"""Resume company work and run approved monthly close workstreams from a local inbox."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from case_manager import (
    CaseError,
    _dir_lock,
    _load_evidence_retrieval,
    _read_jsonl,
    append_journal_entry,
    check_safe_private_dir,
    company_case_names,
    company_name_key,
    read_json,
    source_schema_fingerprint,
    source_schema_headers,
    task_continuation,
)
import department_reviews
from checks import CASH_TIMING_REVISION
from finance_close import EXPLICIT_MODULES, TAX_COUNTRIES, WORKSTREAMS, FinanceClose, _object, _only_keys, _period_bounds, _run
from finance_decisions import FinanceDecisions
from investigation_history import investigations
from finance_department import OBJECTIVES, ROLES, department, department_history, inquiry_fields, question_arguments, review_intervals, selected_checks
from finmath import FinDataError, atomic_write_text, configured_workspace, sha256_file, workspace_write_path
from jurisdictions import normalize_review_scope
from security_guard import DEFAULT_MAX_DUCKDB_FILE_BYTES, validate_safe_input_file
from state_store import FinDetStateStore, stable_hash
from workspace_memory import case_directory, case_paths_for_period, changed_journals, default_cases, department_cases, recent, recover_index, review_topics
from workspace_memory import earlier_notes, index_directory_readable, journal_view, latest_checked_answer, single_unindexed_case
from finance_handoff import handoff, identity
from transaction_claims import fact_scope

PURPOSE = "indian-finance-operations"
MAX_PLAN = 1024 * 1024
MAX_ATTEMPTS = 3
SCHEMA_VERSION = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY, policy TEXT NOT NULL, approval TEXT NOT NULL, decision_at TEXT NOT NULL,
    enabled INTEGER NOT NULL, next_check REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    workflow TEXT NOT NULL, period TEXT NOT NULL, fingerprint TEXT NOT NULL,
    status TEXT NOT NULL, attempts INTEGER NOT NULL, checked_at REAL NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY (workflow, period, fingerprint)
);
CREATE INDEX IF NOT EXISTS recent_operations ON runs(workflow, checked_at DESC);
CREATE TABLE IF NOT EXISTS inbox_cache (
    workflow TEXT NOT NULL, period TEXT NOT NULL, files TEXT NOT NULL,
    PRIMARY KEY (workflow, period)
);
CREATE TABLE IF NOT EXISTS approval_actions (
    workflow TEXT NOT NULL, case_path TEXT NOT NULL, approval TEXT NOT NULL,
    PRIMARY KEY (workflow, case_path, approval)
);
CREATE TABLE IF NOT EXISTS host_checks (
    workflow TEXT PRIMARY KEY, approval TEXT NOT NULL,
    last_timer REAL, last_change REAL, last_status TEXT, last_notice TEXT
);
PRAGMA user_version = 2;
"""


def _local(path: Path, root: Path) -> Path:
    target = workspace_write_path(path, within=root)
    if target != path or (target.exists() and target.is_file() and target.stat().st_nlink != 1):
        raise FinDataError("Use a regular path inside the authorized workspace without redirected links.")
    return target


def _owner_key(row: dict[str, Any]) -> tuple[Any, ...]:
    """One business per group. The months that quick answers opened for one named business belong together, although they have no company record."""
    business, folder = str(row.get("business") or ""), PurePosixPath(row["path"])
    monthly = any(re.fullmatch(re.escape(name) + r"-\d{4}-\d{2}(?:-to-\d{4}-\d{2})?", folder.name) for name in company_case_names(business))
    if row.get("company_id") or row.get("store") or row.get("scope") or not company_name_key(business) or not monthly:
        return identity(row)
    return ("business", company_name_key(business), folder.parent.as_posix())


def _duplicate_workspace_prefix(root: Path, directory: list[dict[str, Any]]) -> list[Path]:
    """Rebuild only an exact missing alias of an ordinary case after a workspace move."""
    if len({r["case_id"] for r in directory}) == len(directory):
        return []
    paths = {r["path"]: r for r in directory}
    canonical = []
    for row in directory:
        if row["company_id"] or row["store"] or row["scope"]:
            return []
        name = row["path"]
        relative = PurePosixPath(name)
        if relative.parent.as_posix() in ("findet-cases", ".findet-cases"):
            canonical.append(_local(root / name, root))
            continue
        original = name.removeprefix(root.name + "/")
        if (name == original or original not in paths or paths[original] != {**row, "path": original}
                or PurePosixPath(original).parent.as_posix() not in ("findet-cases", ".findet-cases")):
            return []
        alias = _local(root / name, root)
        try:
            alias.lstat()
        except FileNotFoundError:
            continue
        return []  # A second real directory must remain ambiguous.
    if len(canonical) == len(directory) or set(canonical) != set(default_cases(root)):
        return []
    if len({_owner_key(paths[p.relative_to(root).as_posix()]) for p in canonical}) != 1:
        return []
    return canonical


def _open_work(root: Path, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """How much is still open for one business, so that an overdue task is seen before the choice is made."""
    tasks = []
    for row in rows:
        try:
            tasks += [t for t in read_json(_local(root / row["path"] / "tasks.json", root))["tasks"] if t["status"] != "done"]
        except (CaseError, FinDataError, OSError, ValueError, KeyError, TypeError):
            return {"open_tasks": "not readable"}
    due = sorted((t["due_at"] for t in tasks if t.get("due_at")), key=lambda at: datetime.fromisoformat(at).timestamp())
    return {"open_tasks": len(tasks), **({"next_deadline": due[0]} if due else {})}


def _case_manifest(case: Path) -> tuple[dict[str, Any], dict[str, str]]:
    manifest = read_json(_local(case / "evidence-manifest.json", case))
    scope = normalize_review_scope(manifest.get("case_meta", {}).get("review_scope"))
    if scope["period"] != manifest["case_meta"].get("period"):
        raise FinDataError("Recurring close requires an exact monthly review scope and case period.")
    _period_bounds(scope["period"])
    return manifest, scope


def _owned_id(policy: dict[str, Any]) -> str:
    scope = {key: value for key, value in policy["scope"].items() if key != "period"}
    return stable_hash({"company": policy["company_id"], "scope": scope})[:20]


def _selected(roles: list[str], modules: list[str]) -> set[str]:
    workstreams = {module for role in roles for module in ROLES[role].workstreams}
    if roles and set(modules) - workstreams:
        raise FinDataError("Choose workstreams belonging to the approved roles.")
    return set(modules) or (workstreams or set(WORKSTREAMS)) - EXPLICIT_MODULES.keys()


def _review_days(intervals: dict[str, int], roles: list[str], modules: list[str], country: str) -> dict[str, int]:
    approved = {name for name in _selected(roles, modules) if TAX_COUNTRIES.get(name, country) == country}
    days: dict[str, int] = {}
    for key, interval in _object(intervals, "Review intervals").items():
        names = approved.intersection(ROLES[key].workstreams if key in roles else [key])
        if not names or type(interval) is not int or not 1 <= interval <= 3650:
            raise FinDataError("Choose an approved role or workstream and a review interval from 1 to 3650 days.")
        for name in names:
            days[name] = min(interval, days.get(name, interval))
    return days


def _review_cycle(conn: sqlite3.Connection, workflow: str, period: str, source: str,
                  intervals: dict[str, int], plan: dict[str, Any], now: float
                  ) -> tuple[str, list[str], dict[str, float]]:
    """Derive retry-stable run IDs from the last committed receipt, never from a clock bucket."""
    previous = conn.execute("""SELECT fingerprint, result FROM runs WHERE workflow=? AND period=?
                             AND status IN ('advanced','needs_review') ORDER BY checked_at DESC, rowid DESC LIMIT 1""",
                            (workflow, period)).fetchone()
    last = json.loads(previous["result"]) if previous else {}
    mapped = {k: days for k, days in intervals.items() if k in plan.get("modules", {})}
    if last.get("review_source") != source:
        key = stable_hash([source, previous["fingerprint"]]) if previous else source
        return key, [], dict.fromkeys(mapped, now)
    attempts = last["review_attempts"]
    due = {k for k, days in mapped.items() if now >= attempts[k] + days * 86400}
    if not due:
        return previous["fingerprint"], [], attempts
    if ("cash" in plan["modules"] and due.intersection({"controller", "forecast"})
            and ("controller" in due or "input" not in plan["modules"]["forecast"].get("inputs", {}))):
        due.add("cash")
    key = stable_hash([source, previous["fingerprint"], sorted(due)])
    attempts.update(dict.fromkeys(due.intersection(mapped), now))
    return key, sorted(due), attempts


def _get_policy(root: Path, case: Path, inbox: Path, roles: list[str], modules: list[str], minutes: int,
                on_change: bool = False, reuse_plan: bool = False, objectives: list[str] | None = None,
                inquiry: dict[str, str] | None = None, review_every: dict[str, int] | None = None) -> dict[str, Any]:
    case = workspace_write_path(case, within=root)
    inbox = workspace_write_path(inbox, within=root)
    if inbox == root or not inbox.is_dir() or inbox.is_relative_to(case) or case.is_relative_to(inbox):
        raise FinDataError("Choose an existing, separate private inbox directory inside the FinDet workspace.")
    if inbox.relative_to(root).parts[0] in {".findet-operations", ".findet-memory", "findet-cases", ".findet-cases"}:
        raise FinDataError("Choose a dedicated inbox outside FinDet state and generated cases.")
    manifest, scope = _case_manifest(case)
    metadata = manifest["case_meta"]
    check_safe_private_dir(inbox, allow_non_private=bool(metadata.get("allow_non_private_dir")))
    if not manifest.get("company_id") or not manifest.get("store_dir"):
        raise FinDataError("Initialize the case with the company ID and shared local SQLite store.")
    store = workspace_write_path(manifest["store_dir"], within=root)
    # Company history kept in the workspace itself is one file beside the inbox, so only a store inside
    # a folder of its own can overlap with it.
    if not store.is_dir() or (store != root and inbox.is_relative_to(store)) or store.is_relative_to(inbox):
        raise FinDataError("Keep the company store and approved inbox in separate folders.")
    if type(minutes) is not int or not 1 <= minutes <= 1440:
        raise FinDataError("Choose a refresh interval from 1 to 1440 minutes.")
    if (not isinstance(roles, list) or not isinstance(modules, list)
            or any(not isinstance(role, str) or role not in ROLES for role in roles)
            or any(not isinstance(module, str) or module not in WORKSTREAMS for module in modules)):
        raise FinDataError("Choose roles and workstreams from the FinDet catalog.")
    original_modules = modules
    if objectives:
        if not isinstance(objectives, list) or any(not isinstance(k, str) or k not in OBJECTIVES for k in objectives):
            raise FinDataError("Use recognized finance objectives.")
        modules = selected_checks(objectives, modules)
    if set(modules).intersection(EXPLICIT_MODULES) - set(original_modules):
        raise FinDataError("Explicitly approve each additional check.")
    _selected(roles, modules)
    if any(TAX_COUNTRIES.get(m, scope["jurisdiction"]) != scope["jurisdiction"] for m in modules):
        raise FinDataError("Choose tax checks belonging to the approved jurisdiction.")
    if review_every:
        review_days = _review_days(review_every, roles, modules, scope["jurisdiction"])
    if inquiry is not None:
        inquiry = inquiry_fields(_object(inquiry, "Approved question"))
        if not roles and not modules:
            raise FinDataError("Choose which checks or roles may run for this recurring question.")
    policy: dict[str, Any] = {
        "purpose": PURPOSE if scope["jurisdiction"] == "IN" else "finance-operations", "version": 1, "action": "enable",
        "authority": "local_input_analysis_and_case_updates",
        "case": case.relative_to(root).as_posix(), "case_id": manifest["case_id"], "scope": scope,
        "company_id": manifest["company_id"], "inbox": inbox.relative_to(root).as_posix(),
        "store": store.relative_to(root).as_posix(), "roles": sorted(set(roles)), "modules": sorted(set(modules)),
        "interval_minutes": minutes,
        **({"review_days": review_days, "review_every": review_every} if review_every else {}),
        **({"on_change": True} if on_change else {}),
        **({"objectives": sorted(set(objectives))} if objectives else {}),
        **({"inquiry": inquiry} if inquiry else {}),
    }
    if reuse_plan:
        template, files, _ = _input_plan(_local(inbox / scope["period"], inbox), policy, {})
        if not files or "retrieval_receipts" in template:
            raise FinDataError("Reuse only a confirmed local file mapping. Retrieval receipts are case-specific.")
        for configs in template.get("modules", {}).values():
            for config in configs if isinstance(configs, list) else [configs]:
                _only_keys(config, ("inputs", "options"), "reusable file mapping")
                _only_keys(_object(config.get("options", {}), "Column meanings"), ("positive_means",),
                           "reusable column meaning")
        policy["template"] = template
    return policy


def _user_approval(case: Path, approval_ref: str) -> dict[str, Any]:
    for entry in _read_jsonl(_local(case / "user-inputs.jsonl", case)):
        if entry.get("id") == approval_ref and entry.get("kind") == "approval" and entry.get("source") == "user":
            return entry
    raise FinDataError("Use a recorded user approval for this case and recurring workflow.")


def _later_workflow_input(journal: list[dict[str, Any]], case: str, previous: str, current: str) -> bool:
    """Resolve tied timestamps only when the same case recorded both inputs in order."""
    prefix = case + ":"
    if not previous.startswith(prefix):
        return False
    prior = previous[len(prefix):]
    order = [r.get("input_id") for r in journal if r.get("action") == "record_input"
             and r.get("kind") == "approval" and r.get("input_id") in (prior, current)]
    return order == [prior, current]


def _plain_relative(value: Any) -> str:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise FinDataError("Use a relative file path inside the approved period folder.")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != value or value == ".":
        raise FinDataError("Use a relative file path inside the approved period folder.")
    return value


def _input_plan(folder: Path, policy: dict[str, Any], cached: dict[str, Any],
                ) -> tuple[dict[str, Any], dict[str, str | None], dict[str, Any]]:
    """Read a bounded declarative manifest. File roles come from the approved intake mapping."""
    path = _local(folder / "plan.json", folder)
    if "template" in policy and not path.exists():
        pack = deepcopy(_object(policy["template"], "Approved file mapping"))
    else:
        plan_path = validate_safe_input_file(path, max_bytes=MAX_PLAN, error_cls=FinDataError)
        pack = _object(json.loads(plan_path.read_text(encoding="utf-8-sig")), "Inbox plan")
        if "template" in policy and stable_hash(pack) != stable_hash(policy["template"]):
            raise FinDataError("The supplied mapping differs from the approved file mapping. Review the change first.")
    _only_keys(pack, ("modules", "brief", "draft_outlook", "retrieval_receipts"), "inbox plan")
    fingerprints: dict[str, str | None] = {}
    observations = {}

    def files(raw: Any) -> None:
        inputs = _object(raw, "Inbox inputs")
        for value in inputs.values():
            for item in value if isinstance(value, list) else [value]:
                relative = _plain_relative(item)
                if relative == "plan.json":
                    raise FinDataError("The plan cannot be used as an evidence file.")
                if relative not in fingerprints:
                    path = _local(folder / relative, folder)
                    if path.exists():
                        validate_safe_input_file(path, max_bytes=DEFAULT_MAX_DUCKDB_FILE_BYTES, error_cls=FinDataError)
                        stat = path.stat()
                        stamp = [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino]
                        old = cached.get(relative, {})
                        digest = old["sha256"] if old.get("stamp") == stamp else sha256_file(path)
                        observations[relative] = {"stamp": stamp, "sha256": digest}
                        fingerprints[relative] = digest
                    else:
                        fingerprints[relative] = None

    modules = _object(pack.get("modules", {}), "Inbox modules")
    roles, selected = policy["roles"], policy["modules"]
    country = policy["scope"]["jurisdiction"]
    approved = {m for m in _selected(roles, selected) if TAX_COUNTRIES.get(m, country) == country}
    _only_keys(modules, tuple(approved), "approved inbox workstream")
    for name, configs in modules.items():
        for raw in configs if isinstance(configs, list) else [configs]:
            config = _object(raw, name)
            metadata = ("budget_series",) if name == "budget" else ()
            _only_keys(config, ("inputs", "options", "prior_period", "history_periods", "registration_id", *metadata), name)
            if "registration_id" in config and config["registration_id"] != policy["scope"].get("registration_id"):
                raise FinDataError("Filing registration requires the exact scope already approved for this workflow.")
            spec = WORKSTREAMS[name]
            _only_keys(_object(config.get("inputs", {}), f"{name} inputs"), spec.required + spec.optional, "inbox input")
            files(config.get("inputs", {}))
    brief = _object(pack.get("brief", {}), "Inbox CFO inputs")
    _only_keys(brief, ("pnl", "ar_ap"), "inbox CFO input")
    if "draft_outlook" in pack:
        if "budget" not in approved:
            raise FinDataError("Preparing a draft outlook requires an approved budget workstream.")
        outlook = _object(pack["draft_outlook"], "Inbox draft outlook")
        _only_keys(outlook, ("assumptions",), "inbox draft outlook")
        if "assumptions" in outlook:
            _plain_relative(outlook["assumptions"])
        files(outlook)
    outlook_pnl = "draft_outlook" in pack and set(brief) == {"pnl"}
    if brief and "cfo" not in roles and (roles or selected) and not outlook_pnl:
        raise FinDataError("CFO inputs require the CFO role or the full department workflow.")
    files(brief)
    retrievals = _object(pack.get("retrieval_receipts", {}), "Inbox retrieval receipts")
    for source, path in retrievals.items():
        if source not in fingerprints:
            raise FinDataError("An inbox retrieval receipt must belong to a declared evidence input.")
        if _plain_relative(path) == "plan.json" or path in fingerprints:
            raise FinDataError("Use a separate retrieval receipt file for the inbox input.")
        _local(folder / path, folder)
    return pack, fingerprints, observations


def _store_if_present(root: Path, policy: dict[str, Any]) -> FinDetStateStore | None:
    store_dir = _local(root / policy["store"], root)
    if (store_dir / "findet_state.sqlite3").is_file():
        return FinDetStateStore(store_dir)
    return None


def _assess_source_controls(
    *,
    store: FinDetStateStore | None,
    company_id: str,
    folder: Path,
    files: dict[str, str | None],
    receipts: dict[str, dict[str, str]],
    gaps: dict[str, str],
) -> set[str]:
    """Check access revocation and schema drift in company memory, preserving former snapshots."""
    blocked: set[str] = set()
    if store is None:
        return blocked
    try:
        all_sources = store.list_sources(company_id)
    except FinDataError:
        return blocked
    for relative, digest in files.items():
        if digest is None:
            continue
        receipt = receipts.get(relative)
        prior: dict[str, Any] | None = None
        if receipt:
            prior = store.connected_source_state(
                company_id=company_id,
                system=receipt["system"],
                workspace=receipt["workspace"],
                source_locator=receipt["source_locator"],
            )
            if prior and prior["access_state"] in {"revoked", "needs_reauth"}:
                blocked.add(relative)
                gaps[relative] = (
                    prior["last_error"]
                    or f"Access to {receipt['system']} ({receipt['source_locator']}) is {prior['access_state']}; refresh stopped and former snapshot preserved."
                )
                continue
        if prior is None:
            fname = Path(relative).name
            prior = next(
                (
                    row for row in all_sources
                    if Path(row["file_path"]).name == fname and row["schema_fingerprint"]
                ),
                None,
            )
        if not prior:
            continue
        if prior["access_state"] in {"revoked", "needs_reauth"} and not receipt:
            blocked.add(relative)
            gaps[relative] = prior["last_error"] or f"Access to {relative} is {prior['access_state']}; refresh stopped and former snapshot preserved."
            continue
        prior_fp = str(prior.get("schema_fingerprint") or "")
        if not prior_fp or prior.get("sha256") == digest:
            continue
        source_path = _local(folder / relative, folder)
        new_fp = source_schema_fingerprint(source_path)
        if not new_fp or new_fp == prior_fp:
            continue
        headers = source_schema_headers(source_path)
        if store.confirmed_column_map_covers(company_id, headers):
            continue
        blocked.add(relative)
        msg = f"Column schema changed for {relative} since the prior verified snapshot; inspect and confirm column mapping before continuing."
        gaps[relative] = msg
        store.mark_source_drift(
            company_id=company_id,
            case_id=str(prior["case_id"]),
            source_id=str(prior["source_id"]),
            reason=msg,
        )
    return blocked


def _intake_retrievals(case: Path, folder: Path, declared: dict[str, str],
                       ) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    """Validate retrieval receipts in the exact case before handing off their evidence."""
    receipts, gaps = {}, {}
    for source, relative in declared.items():
        try:
            receipt = _load_evidence_retrieval(_local(folder / relative, folder), case)
            if approval_ref := receipt.get("approval_ref"):
                entry = _user_approval(case, approval_ref)
                try:
                    approval = json.loads(entry["text"])
                except ValueError:
                    approval = None
                if isinstance(approval, dict) and approval.get("purpose") in {PURPOSE, "finance-operations", "findet-product-feedback"}:
                    raise FinDataError("Use the case approval for the connected source. This approval is for a different operation.")
        except (CaseError, FinDataError, OSError, ValueError) as exc:
            gaps[source] = str(exc)[:300]
        else:
            receipts[source] = receipt
            if receipt["coverage"] != "complete":
                gaps[source] = (f"Retrieval coverage is {receipt['coverage']}. "
                                "Confirm coverage for the monthly check before it uses this export.")
    return receipts, gaps


def _snapshot(source: Path, destination: Path, digest: str) -> None:
    destination = workspace_write_path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file():
        if sha256_file(destination) != digest:
            raise FinDataError("A saved finance intake snapshot has changed. Keep the original for review.")
        return
    fd, temporary = tempfile.mkstemp(prefix=".intake-", suffix=".tmp", dir=destination.parent)
    scratch = Path(temporary)
    try:
        with os.fdopen(fd, "wb") as writer, source.open("rb") as reader:
            shutil.copyfileobj(reader, writer, 1024 * 1024)
            writer.flush()
            os.fsync(writer.fileno())
        if sha256_file(scratch) != digest:
            raise FinDataError("An inbox export changed while FinDet was receiving it. The next check will retry.")
        os.replace(scratch, destination)
    finally:
        scratch.unlink(missing_ok=True)


def _call(script: str, *args: str | Path) -> dict[str, Any]:
    result, code = _run(script, *args)
    if code:
        raise FinDataError(str(result.get("error") or f"{script} failed with status {code}."))
    return result


def _followups(result: dict[str, Any], decisions: list[dict[str, Any]]) -> None:
    open_items = [item for item in decisions if item.get("status") in {"proposed", "accepted"}]
    result["open_followups"] = len(open_items)
    result["options_to_compare"] = sum(bool(item.get("compare_with")) for item in open_items)
    result["decisions_due"] = [
        {key: item[key] for key in ("decision_id", "title", "action", "owner_role", "due_date", "status",
                                    "outcome", "compare_with", "goal_id") if key in item}
        for item in open_items[:3]
    ]


def _binding(policy: dict[str, Any], approval: str, decision_at: str) -> str:
    return stable_hash([policy, approval, decision_at])


def _health(item: dict[str, Any], checks: sqlite3.Row | None) -> dict[str, Any]:
    """Observed invocations are evidence of past work, never proof of future delivery."""
    timer = checks["last_timer"] if checks else None
    if not item["enabled"]:
        state = "paused"
    elif not timer:
        state = "awaiting_first_check"
    elif time.time() > timer + 2 * item["policy"]["interval_minutes"] * 60:
        state = "timer_overdue"
    else:
        state = "timer_seen"
    return {"state": state, "last_timer_unix": timer,
            "last_change_unix": checks["last_change"] if checks else None,
            "last_status": checks["last_status"] if checks else None,
            "on_change": bool(item["policy"].get("on_change"))}


class FinanceOperations:
    def __init__(self, root: Path, *, read_only: bool = False) -> None:
        self.read_only = read_only
        self.root = root
        self.directory = _local(root / ".findet-operations", root)
        self.database = _local(self.directory / "operations.sqlite3", root)

    def connect(self, *, create: bool = False) -> sqlite3.Connection:
        if create and self.read_only:
            raise FinDataError("Cannot initialize operations during a read-only lookup.")
        if create:
            self.directory.mkdir(mode=0o700, exist_ok=True)
        path = _local(self.database, self.root)
        mode = "ro" if self.read_only else "rw"
        location = str(path) if create else f"{path.as_uri()}?mode={mode}"
        conn = sqlite3.connect(location, uri=not create, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise FinDataError("Use a FinDet installation that supports this operations database version.")
            if version < SCHEMA_VERSION:
                if self.read_only:
                    raise FinDataError("An older operations database needs an authorized upgrade before reading.")
                conn.executescript(SCHEMA)
        except (FinDataError, sqlite3.Error):
            conn.close()
            raise
        return conn

    def enroll(self, anchor: Path, approval_ref: str) -> dict[str, Any]:
        anchor = workspace_write_path(anchor, within=self.root)
        entry = _user_approval(anchor, approval_ref)
        raw = _object(json.loads(entry["text"]), "User approval")
        try:
            policy = _get_policy(self.root, anchor, self.root / _plain_relative(raw["inbox"]),
                                 raw["roles"], raw["modules"], raw["interval_minutes"], raw.get("on_change") is True,
                                 "template" in raw, raw.get("objectives"), raw.get("inquiry"), raw.get("review_every"))
        except KeyError as exc:
            raise FinDataError("Record the exact proposed recurring workflow in the user approval.") from exc
        if stable_hash(raw) != stable_hash(policy):
            raise FinDataError("The approval must match the exact proposed company, scope, inbox, roles and cadence.")
        workflow = _owned_id(policy)
        journal = _read_jsonl(_local(anchor / "investigation-log.jsonl", anchor))
        revoke_at = max((row.get("decision_at", "") for row in journal
                         if row.get("action") == "pause_finance_operations" and row.get("workflow_id") == workflow), default="")
        if entry["timestamp"] <= revoke_at:
            raise FinDataError("Record a new user approval after pausing this workflow.")
        with closing(self.connect(create=True)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            old = conn.execute("SELECT * FROM workflows WHERE id=?", (workflow,)).fetchone()
            approval = f"{policy['case']}:{approval_ref}"
            if old and old["enabled"] and old["approval"] == approval:
                return {"status": "enabled", "workflow_id": workflow}
            # Timestamps have second precision. Journal order can never override a pause.
            if old and (entry["timestamp"] < old["decision_at"] or (
                entry["timestamp"] == old["decision_at"] and (
                    not old["enabled"] or not _later_workflow_input(journal, policy["case"], old["approval"], approval_ref)
                )
            )):
                raise FinDataError("Record a new user approval after the previous workflow decision.")
            conn.execute("DELETE FROM host_checks WHERE workflow=?", (workflow,))
            conn.execute("""INSERT INTO workflows VALUES (?, ?, ?, ?, 1, 0)
                ON CONFLICT(id) DO UPDATE SET policy=excluded.policy, approval=excluded.approval,
                decision_at=excluded.decision_at, enabled=1, next_check=0""",
                         (workflow, json.dumps(policy), approval, entry["timestamp"]))
        return {"status": "enabled", "workflow_id": workflow}

    def pause(self, workflow: str) -> dict[str, Any]:
        if self.database.is_file():
            now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
            with closing(self.connect()) as conn, conn:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute("SELECT policy FROM workflows WHERE id=? AND enabled=1", (workflow,)).fetchone()
                if row is None:
                    return {"status": "paused", "workflow_id": workflow}
                conn.execute("UPDATE workflows SET enabled=0, decision_at=? WHERE id=?", (now, workflow))
            anchor = _local(self.root / json.loads(row["policy"])["case"], self.root)
            try:
                append_journal_entry(anchor, {"action": "pause_finance_operations", "workflow_id": workflow,
                                              "decision_at": now, "summary": "Paused future runs of the approved finance workflow."})
            except (CaseError, FinDataError, OSError):
                return {"status": "paused", "workflow_id": workflow, "audit": "case_journal_unavailable"}
        return {"status": "paused", "workflow_id": workflow}

    def _policies(self, company_id: str | None = None) -> list[dict[str, Any]]:
        if not self.database.is_file():
            return []
        with closing(self.connect()) as conn:
            rows = conn.execute("""SELECT * FROM workflows
                WHERE ? IS NULL OR json_extract(policy, '$.company_id') = ? ORDER BY id""", (company_id, company_id))
            return [{**row, "policy": json.loads(row["policy"])} for row in rows]

    def schedule_spec(self, workflow: str) -> dict[str, Any]:
        item = next((item for item in self._policies() if item["id"] == workflow and item["enabled"]), None)
        if item is None:
            raise FinDataError("Enable the exact workflow with recorded user approval before scheduling it.")
        argv = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--workspace", str(self.root),
                "tick", "--workflow-id", workflow, "--binding",
                _binding(item["policy"], item["approval"], item["decision_at"])]
        signal = [*argv, "--signal-only"]
        return {
            "workflow_id": workflow, "interval_minutes": item["policy"]["interval_minutes"], "overlap": "skip",
            "working_directory": str(self.root),
            "argv": argv, "signal_argv": signal,
            **({"change_argv": [*signal, "--on-change"]} if item["policy"].get("on_change") else {}),
        }

    def context(self, company_id: str | None = None, workflow: str | None = None, *,
                case_id: str | None = None, offset: int = 0, brief: bool = False,
                recover: bool = False, focus: str | None = None, topic_offset: int = 0) -> dict[str, Any]:
        owners = [item for item in self._policies(company_id) if workflow is None or item["id"] == workflow]
        if workflow and not owners:
            raise FinDataError("The requested workflow does not belong to the selected company or workspace.")
        if workflow:
            company_id = owners[0]["policy"]["company_id"]
        if offset < 0 or (workflow and case_id):
            raise FinDataError("Use a nonnegative offset and either a case or a workflow.")
        directory = case_directory(self.root, company_id)
        if not (recover or workflow or company_id) and (originals := _duplicate_workspace_prefix(self.root, directory)):
            with journal_view(self.root, originals):
                restored = self.context(case_id=case_id, offset=offset, brief=brief, focus=focus, topic_offset=topic_offset)
            return {**restored, "index_status": "temporary_from_journal"}
        if not (workflow or company_id or case_id):
            indexed = {self.root / row["path"] for row in directory}
            if any(case not in indexed for case in default_cases(self.root)):
                return {"status": "pending_reindex", "workflows": [], "workspace_memory": {"cases": [], "runs": []},
                        "next_step": "Use finance_operations.py next --recover or workspace_memory.py reindex to recover saved work."}
        if case_id:
            selected = [r for r in directory if r["case_id"] == case_id]
            if len(selected) != 1:
                raise FinDataError("Select one indexed case in the correct company.")
            company_id = selected[0]["company_id"]
            directory = [r for r in directory if _owner_key(r) == _owner_key(selected[0])]
            owners = [item for item in owners if identity(item["policy"]) == identity(selected[0])]
        if workflow:
            directory = [r for r in directory if identity(r) == identity(owners[0]["policy"])]
            if not directory:
                return {"status": "pending_reindex", "workflows": [], "workspace_memory": {"cases": [], "runs": []},
                        "next_step": "Recover the approved case index before resuming."}
        choices = {_owner_key(r) for r in directory} | {identity(item["policy"]) for item in owners}
        if len(choices) > 1:
            # The directory is newest first, so each business is offered with its latest period.
            grouped: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
            for r in directory:
                grouped.setdefault(_owner_key(r), []).append(r)
            options = list(grouped.values())
            return {"status": "select_case", "workflows": [],
                    "workspace_memory": {"status": "select_case", "cases": [
                        {**{k: rows[0][k] for k in ("case_id", "company_id", "business", "period", "scope")}, **_open_work(self.root, rows)}
                        for rows in options[offset:offset + 5]], "runs": []},
                    "next_offset": offset + 5 if offset + 5 < len(options) else None,
                    "next_step": "Confirm the business and scope. Use --case-id or --workflow-id."}
        if topic_offset < 0 or (focus and (workflow or case_id or topic_offset)):
            raise FinDataError("Choose a question within a company or select a specific case or workflow.")
        if recover and directory:
            # Recover missed journal writes only for the already resolved identity.
            for row in changed_journals(self.root, directory):
                case = _local(self.root / row["path"], self.root)
                path = _local(case / "evidence-manifest.json", case)
                if not path.is_file():
                    continue
                manifest = read_json(path)
                if (manifest.get("case_id") != row["case_id"] or manifest.get("company_id") != row["company_id"]
                        or (manifest["case_meta"].get("review_scope") or {}) != row["scope"]
                        or (row.get("store") and str(self.root / row["store"]) != manifest.get("store_dir"))):
                    raise FinDataError("Recheck the case identity before restoring its index.")
                if recover_index(self.root, [case])["status"] != "indexed":
                    raise FinDataError("The saved journal could not be indexed. Inspect the case before continuing.")
        topics = review_topics(self.root, directory, focus, topic_offset)
        if focus:
            if not topics:
                raise FinDataError("No matching question in this scope. Review recent questions before continuing.")
            case_id = topics[0]["case_id"]
            company_id = directory[0]["company_id"]
        explicit_case = bool(case_id)
        if not case_id and directory:
            case_id = directory[0]["case_id"]
            company_id = directory[0]["company_id"]
        memory = recent(self.root, company_id=company_id, case_id=case_id, limit=3, compact=brief)
        workflows = []
        anchor = None
        for item in owners:
            with closing(self.connect()) as conn:
                checks = conn.execute("SELECT * FROM host_checks WHERE workflow=? AND approval=?",
                                      (item["id"], item["approval"])).fetchone()
                latest = conn.execute("""SELECT period, result FROM runs WHERE workflow=?
                    ORDER BY period DESC, checked_at DESC LIMIT 1""", (item["id"],)).fetchone()
                last_case = conn.execute("""SELECT json_extract(result, '$.case_dir') FROM runs
                    WHERE workflow=? AND json_extract(result, '$.case_dir') IS NOT NULL
                    ORDER BY period DESC, checked_at DESC LIMIT 1""", (item["id"],)).fetchone()
            policy = item["policy"]
            work = {"period": latest["period"], **json.loads(latest["result"])} if latest else None
            workflows.append({
                "workflow_id": item["id"], "enabled": bool(item["enabled"]), "company_id": policy["company_id"],
                "roles": policy["roles"], "modules": policy["modules"], "interval_minutes": policy["interval_minutes"],
                "review_days": policy.get("review_days", {}),
                "inbox": str(self.root / policy["inbox"]), "next_due_unix": item["next_check"] or None,
                "last_work": work, "host": _health(item, checks),
            })
            if len(owners) == 1 and not explicit_case:
                anchor = self.root / (last_case[0] if last_case else policy["case"])
        selected_case = None
        if anchor is not None and (anchor / "evidence-manifest.json").is_file():
            selected_case = next((case for case in memory["cases"] if Path(case["case_dir"]) == anchor), None)
            if selected_case is None:
                saved, _ = _case_manifest(_local(anchor, self.root))
                just_case = recent(self.root, company_id=saved["company_id"], case_id=saved["case_id"], limit=1, compact=brief)
                if just_case["cases"] and Path(just_case["cases"][0]["case_dir"]) == anchor:
                    selected_case = just_case["cases"][0]
        elif (not owners or explicit_case or len(owners) > 1) and memory["cases"] and len({
            (case["company_id"], case["scope"].get("entity_id"), case["scope"].get("currency"),
             case["scope"].get("jurisdiction"), case["scope"].get("registration_id"))
            for case in memory["cases"]
        }) == 1:
            selected_case = memory["cases"][0]
        if selected_case:
            if selected_case["case_id"] != case_id:
                memory = recent(self.root, company_id=selected_case["company_id"], case_id=selected_case["case_id"], limit=3, compact=brief)
            memory["active_case"] = selected_case
            case = _local(Path(selected_case["case_dir"]), self.root)
            board = _local(case / "tasks.json", case)
            overview = memory.get("task_overview", {})
            if not brief and overview.get("status") == "available" and board.is_file():
                manifest = read_json(_local(case / "evidence-manifest.json", case))
                if (manifest.get("case_id") != selected_case["case_id"]
                        or manifest.get("company_id") != selected_case["company_id"]
                        or (manifest.get("case_meta", {}).get("review_scope") or {}) != selected_case["scope"]):
                    raise FinDataError("The case scope has changed. Reindex this workspace before resuming.")
                overview["continuation"] = task_continuation(read_json(board), manifest)
                overview["case_only"] = selected_case["case_id"]
        result: dict[str, Any] = {"status": "ready" if workflows or memory["cases"] else "waiting_for_first_source",
                                  "workflows": workflows, "workspace_memory": memory}
        if selected_case and directory:
            active = next((r for r in directory if self.root / r["path"] == Path(selected_case["case_dir"])), None)
            if active is None:
                raise FinDataError("The approved case is missing from this scope. Recover its index before continuing.")
            source_hashes: dict[Path, str] = {}
            result["handoff"] = handoff(self.root, directory, active, offset, recover=recover, source_hashes=source_hashes)
            view = result["handoff"]
            latest = latest_checked_answer(self.root, active["path"])
            answer_scope = latest.pop("answer_scope", None) if latest else None
            if not brief and recover and result["handoff"]["projection"]["repaired"]:
                memory = recent(self.root, company_id=selected_case["company_id"], case_id=selected_case["case_id"], limit=3)
                memory["active_case"] = selected_case
                result["workspace_memory"] = memory
            fields = {"id", "case_id", "question", "decision_id", "task_id", "status", "recommendation",
                      "impact", "answer_status", "supporting_check", "request_ref"}
            questions = []
            if answer_scope or any(t.get("source_version") for t in topics[:3]):
                active_dir = _local(self.root / active["path"], self.root)
                current = read_json(_local(active_dir / "evidence-manifest.json", active_dir))
                version = stable_hash([(e["evidence_id"], e["sha256"]) for e in current["evidence"]])
                if answer_scope and answer_scope != fact_scope(current, [e["evidence_id"] for e in current["evidence"]]):
                    view["active_sources_changed"] = True
            else:
                version = ""
            if latest and view["active_sources_changed"]:
                latest = {k: v for k, v in latest.items() if k in {"file", "at"}}
                latest["status"] = "recheck_sources" if "file" in latest else "review_required"
            view["latest_checked_answer"] = latest
            for topic in topics[:3]:
                item = {k: v[:240] if not focus and isinstance(v, str) and len(v) > 240 else v
                        for k, v in topic.items() if k in fields or (focus and k not in {
                            "facts", "fact_ids", "source_version", "owner_file", "unverified_patterns", "verify_pattern"})}
                if topic.get("source_version"):
                    if (topic["case_id"] == active["case_id"] and not view["active_sources_changed"]
                            and version == topic["source_version"] and not topic.get("answer_status")):
                        facts = topic.get("facts", [])
                        if topic.get("fact_ids"):
                            item["fact_ids"] = topic["fact_ids"]
                        item["facts"] = facts if focus else [line for line in facts[:3] if len(line) <= 240]
                        if len(facts) > len(item["facts"]):
                            item["fact_count"] = len(facts)
                        if topic.get("owner_file"):
                            item["owner_file"] = topic["owner_file"]
                        if topic.get("unverified_patterns"):
                            item["unverified_patterns"] = topic["unverified_patterns"]
                            item["verify_pattern"] = topic["verify_pattern"]
                    else:
                        item["recheck_sources"] = True
                        item.pop("recommendation", None)
                        item.pop("impact", None)
                questions.append(item)
            result["handoff"]["questions"] = questions
            result["handoff"]["next_topic_offset"] = topic_offset + 3 if len(topics) > 3 else None
            if focus:
                result["handoff"]["original_objective"] = result["handoff"]["objective"]
                result["handoff"]["objective"] = topics[0]["question"][:240]
            scope = active["scope"]
            if (active["store"] and scope.get("jurisdiction") and scope.get("period")
                    and scope["period"] == active["period"]):
                active_path = _local(self.root / active["path"], self.root)
                if (active_path / "evidence-manifest.json").is_file() and (active_path / "tasks.json").is_file():
                    progress = department_history(active_path, active["company_id"], scope, brief=True)
                    if len(directory) > 1:
                        indexed = department_cases(self.root, active["company_id"])
                        previous = next((r for r in directory if r["path"] in indexed and identity(r) == identity(active)
                                         and r["period"] and r["period"] < active["period"]), None)
                        if previous:
                            prior = _local(self.root / previous["path"], self.root)
                            if (prior / "evidence-manifest.json").is_file() and (prior / "tasks.json").is_file():
                                old = department_history(prior, previous["company_id"], previous["scope"], brief=True)
                                progress["previous_case"] = {
                                    "case_id": previous["case_id"], "period": previous["period"],
                                    "last_checked_at": {role: r["last_checked_at"] for role, r in old["roles"].items()
                                                        if r["last_checked_at"]}}
                    view["department_history"] = progress
            else:
                # A checked answer from an ordinary folder carries no department sign-off.
                view["department_history"] = {
                    "status": "not_tracked", "period": active["period"], "roles": {},
                    "next": "This case has no monthly department history. For a broad review, compare the role "
                            "catalog with the available records and run supported checks. Do not infer coverage "
                            "or dates from a checked answer. Check for a measurable improvement even in a clean month.",
                }
            if "department_history" in view:
                import review_cycle
                stale = active["period"] if view.get("active_sources_changed") else ""
                if cycle := review_cycle.handoff(self.root, str(active.get("business") or ""), stale_period=stale):
                    view["department_history"]["owner_review"] = cycle
                view["department_history"]["investigations"] = investigations(
                    _local(self.root / active["path"], self.root), brief=True, cache=source_hashes)
            result["handoff"]["revision"] = stable_hash([
                result["handoff"]["revision"], active["case_id"], topics, latest, view.get("department_history"),
                [(w["workflow_id"], w["host"]["state"], w["last_work"]) for w in workflows]])
            result["handoff"]["wake"] = [w["host"]["state"] for w in workflows] or ["no_workflow"]
            if brief:
                result["workspace_memory"] = {"active_case": selected_case, "active_goals": result["handoff"].pop("active_goals"),
                                              "stale_source_count": result["handoff"].pop("stale_source_count"),
                                              "last_run": next((r["action"] for r in memory["runs"]), None),
                                              "last_attempt": next(iter(memory["runs"]), None)}
                result["departments"] = department_reviews.state(self.root, str((selected_case or {}).get("business") or ""))
                result["workflows"] = [{k: w[k] for k in ("workflow_id", "enabled", "next_due_unix", "host")}
                                       for w in workflows]
        elif workflows:
            result.update(status="pending_reindex", next_step="Recover the approved case index before resuming.")
        return result

    def _case_for_period(self, workflow: str, policy: dict[str, Any], period: str) -> Path:
        anchor = _local(self.root / policy["case"], self.root)
        manifest, scope = _case_manifest(anchor)
        if (scope != policy["scope"] or manifest.get("company_id") != policy["company_id"]
                or manifest["case_id"] != policy["case_id"]
                or workspace_write_path(manifest["store_dir"], within=self.root) != self.root / policy["store"]):
            raise FinDataError("The seed case has changed since this recurring workflow was approved.")
        if period == scope["period"]:
            return anchor
        target_scope = {**scope, "period": period}
        candidates = []
        for path in case_paths_for_period(self.root, policy["company_id"], period):
            if not (path / "evidence-manifest.json").is_file():
                continue
            saved = read_json(_local(path / "evidence-manifest.json", path))
            if (not saved.get("statement_proposal") and saved.get("company_id") == policy["company_id"]
                    and saved.get("case_meta", {}).get("review_scope") == target_scope
                    and saved.get("store_dir") == manifest["store_dir"]):
                candidates.append(path)
        if len(candidates) > 1:
            raise FinDataError("Use one existing company case for this exact period and entity before continuing.")
        if candidates:
            return candidates[0]

        case_id = f"ops-{workflow}-{period}"
        case = workspace_write_path(self.root / "findet-cases" / case_id, within=self.root)
        if (case / "evidence-manifest.json").exists():
            saved, saved_scope = _case_manifest(case)
            if (saved_scope != target_scope or saved.get("company_id") != policy["company_id"]
                    or saved.get("store_dir") != manifest["store_dir"]):
                raise FinDataError("The expected period case conflicts with the approved workflow.")
            return case
        meta = manifest["case_meta"]
        _call("case_manager.py", "init", "--case-dir", case, "--case-id", case_id, "--title", f"{meta['business']} monthly finance review",
              "--concern", meta["concern"], "--objective", meta["objective"], "--business", meta["business"], "--period", period,
              "--authorized-root", case / "working", "--company-id", policy["company_id"], "--store-dir", self.root / policy["store"],
              "--scope-json", json.dumps(target_scope), *(["--allow-non-private-dir"] if meta.get("allow_non_private_dir") else []))
        return case

    def _finish_approvals(self, conn: sqlite3.Connection, workflow: str, case: Path,
                          result: dict[str, Any]) -> list[dict[str, Any]]:
        """Apply explicit case approvals through the existing decision/evidence gate."""
        case_path = case.relative_to(self.root).as_posix()
        done = {row[0] for row in conn.execute("SELECT approval FROM approval_actions WHERE workflow=? AND case_path=?",
                                              (workflow, case_path))}
        decisions = None
        changes = []
        for entry in _read_jsonl(_local(case / "user-inputs.jsonl", case)):
            ref = entry["id"]
            if entry.get("kind") != "approval" or entry.get("source") != "user" or ref in done:
                continue
            try:
                approved = json.loads(entry["text"])
            except ValueError:
                continue
            if (not isinstance(approved, dict) or not isinstance(approved.get("decision_id"), str)
                    or not approved["decision_id"].startswith("FUP-") or "status" not in approved or "note" not in approved):
                continue
            if decisions is None:
                decisions = FinanceDecisions(case)
            try:
                changes.append({"approval_ref": ref, **decisions.record(ref)})
                with conn:
                    conn.execute("INSERT OR IGNORE INTO approval_actions VALUES (?, ?, ?)", (workflow, case_path, ref))
            except (CaseError, FinDataError, OSError, ValueError, sqlite3.Error) as exc:
                changes.append({"approval_ref": ref, "status": "blocked", "reason": str(exc)[:240]})
        if changes and decisions is not None:
            _followups(result, decisions.snapshot())
            result["approval_updates"] = changes[-5:]
            applied = sum(item["status"] != "blocked" for item in changes)
            if applied:
                append_journal_entry(case, {"action": "analysis", "tool": "finance_operations.py",
                                           "summary": f"Applied {applied} recorded user decision approvals to the company register."})
        return changes

    def _execute(self, case: Path, folder: Path, plan: dict[str, Any], files: dict[str, str | None], key: str,
                 policy: dict[str, Any], *, receipts: dict[str, dict[str, str]], intake_gaps: dict[str, str],
                 blocked_sources: set[str] | None = None) -> dict[str, Any]:
        revision = workspace_write_path(case / "working" / "operations-intake" / key, within=case)
        blocked = blocked_sources or set()
        paths = {}
        for relative, digest in files.items():
            source = _local(folder / relative, folder)
            receipt = receipts.get(relative)
            destination = _local(revision / "missing" / relative, case)
            if digest is not None and relative not in blocked and (relative not in intake_gaps or receipt is not None):
                version = stable_hash({"content": digest, "retrieval": receipt}) if receipt else digest
                snapshot = case / "working" / "operations-intake" / "evidence" / version / relative
                registered = _local(snapshot, case)
                _snapshot(source, registered, digest)
                retrieval_args: list[str | Path] = []
                if receipt:
                    sidecar = _local(revision / "retrievals" / f"{stable_hash(relative)}.json", case)
                    atomic_write_text(sidecar, json.dumps(receipt, ensure_ascii=False, indent=2))
                    retrieval_args = ["--retrieval-json-file", sidecar]
                owner = receipt["system"] if receipt else "Approved local export inbox"
                _call("case_manager.py", "add-evidence", "--case-dir", case, "--file", registered,
                      "--description", f"Snapshot of the approved monthly inbox export {relative}. SHA-256: {digest}.",
                      f"--source-owner={owner}", "--period", folder.name, "--independence", "unverified",
                      "--authorize-root", *retrieval_args)
                if relative not in intake_gaps:
                    destination = registered
            paths[relative] = str(destination)

        def bind(inputs: dict[str, Any]) -> None:
            for name, value in inputs.items():
                inputs[name] = [paths[part] for part in value] if isinstance(value, list) else paths[value]

        for config in plan.get("modules", {}).values():
            for item in config if isinstance(config, list) else [config]:
                bind(item.get("inputs", {}))
        bind(plan.get("brief", {}))
        bind(plan.get("draft_outlook", {}))
        scoped_plan = revision / "bound-plan.json"
        atomic_write_text(scoped_plan, json.dumps(plan, ensure_ascii=False, indent=2))
        for key_name in policy.get("objectives", []):
            if key_name not in OBJECTIVES:
                raise FinDataError("Restore the approved preset question before retrying.")
            if not set(OBJECTIVES[key_name].checks) <= set(policy["modules"]):
                raise FinDataError("This objective now requires additional checks. Review the workflow before expanding it.")
        expected_receipt = _local(case / "working" / "finance-close" / key / "department.json", case)
        if expected_receipt.is_file():
            run = read_json(expected_receipt)
            if (run["scope"] != {**policy["scope"], "period": folder.name} or run["company_id"] != policy["company_id"]
                    or Path(run["receipt"]) != expected_receipt):
                raise FinDataError("The saved completion receipt conflicts with the approved run scope.")
            if not _local(Path(run["management_pack"]), case).is_file():
                raise FinDataError("The completed run's management pack is unavailable. Restore it before resuming.")
        else:
            close = FinanceClose(case, scoped_plan, run_key=key)
            run = department(close, policy["roles"], policy["modules"], preview=False,
                             objectives=policy.get("objectives"), inquiry=policy.get("inquiry"),
                             review_days=policy.get("review_days"))
        report = run.get("report") or {}
        attention = run["attention"]
        failed = run["task_errors"] or report.get("status") == "failed" or any(item["status"] == "error" for item in attention)
        result = {"status": "needs_review" if failed else "advanced", "case_dir": str(case),
                  "receipt": run["receipt"], "report": report.get("file"), "report_status": report.get("status"),
                  "management_pack": run["management_pack"], "next_work": attention[:3],
                  "workstreams_needing_attention": len(attention)}
        result["repair_first"] = run.get("repair_first", [])
        if result["repair_first"]:
            result["status"] = "needs_review"
        result["owner_questions"] = {
            key: review["question"] for key, role in run.get("roles", {}).items()
            if (review := role.get("owner_review")) and review["needs_attention"]
        }
        if outlook := run.get("draft_outlook"):
            result["draft_outlook"] = {field: outlook[field] for field in
                                       ("status", "markdown", "next_evidence", "reason") if field in outlook}
        if intake_gaps:
            result["intake_gaps"] = [{"input": name, "reason": reason} for name, reason in sorted(intake_gaps.items())[:5]]
        _followups(result, run.get("decision_followthrough", {}).get("items", []))
        if not any(item.get("operations_revision") == key for item in _read_jsonl(case / "investigation-log.jsonl")):
            append_journal_entry(case, {"action": "analysis", "tool": "finance_operations.py", "status": result["status"],
                                       "operations_revision": key,
                                       "summary": f"Ran the approved finance workflow. {result['open_followups']} follow-ups and "
                                                  f"{len(attention)} workstream gaps need attention.",
                                       "outputs": {"out_file": run["receipt"], "management_pack": run["management_pack"],
                                                   "report_path": report.get("file")}})
        return result

    def _scan(self, conn: sqlite3.Connection, row: sqlite3.Row, now: float, *, check_now: bool,
              on_change: bool = False) -> list[dict[str, Any]]:
        policy = json.loads(row["policy"])
        inbox = _local(self.root / policy["inbox"], self.root)
        if not inbox.is_dir():
            return [{"status": "waiting_for_inbox", "workflow_id": row["id"]}]
        results = []
        executions = 0
        for folder in sorted(inbox.iterdir()):
            period = folder.name
            if executions >= 4:
                break
            if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period) or period < policy["scope"]["period"]:
                continue
            if not conn.execute("SELECT 1 FROM workflows WHERE id=? AND enabled=1 AND approval=?",
                                (row["id"], row["approval"])).fetchone():
                break
            fingerprint = "inbox-error"
            try:
                folder = _local(folder, inbox)
                if not folder.is_dir() or ("template" not in policy and not (folder / "plan.json").is_file()):
                    continue
                observation = conn.execute("SELECT files FROM inbox_cache WHERE workflow=? AND period=?",
                                           (row["id"], period)).fetchone()
                cached = json.loads(observation["files"]) if observation and not (check_now or on_change) else {}
                plan, files, states = _input_plan(folder, policy, cached)
                if "template" in policy and not any(files.values()):
                    continue
                if states != cached:
                    with conn:
                        conn.execute("""INSERT INTO inbox_cache VALUES (?, ?, ?)
                            ON CONFLICT(workflow, period) DO UPDATE SET files=excluded.files""",
                                     (row["id"], period, json.dumps(states)))
                declared = plan.pop("retrieval_receipts", {})
                receipt_case = self._case_for_period(row["id"], policy, period) if declared else None
                receipts, intake_gaps = _intake_retrievals(receipt_case, folder, declared) if receipt_case else ({}, {})
                store = _store_if_present(self.root, policy)
                blocked_sources = _assess_source_controls(
                    store=store,
                    company_id=policy["company_id"],
                    folder=folder,
                    files=files,
                    receipts=receipts,
                    gaps=intake_gaps,
                )
                lineage: dict[str, Any] = {}
                if declared:
                    lineage.update({"retrievals": receipts, "intake_gaps": intake_gaps})
                elif intake_gaps:
                    lineage["intake_gaps"] = intake_gaps
                if blocked_sources:
                    lineage["blocked_sources"] = sorted(blocked_sources)
                timing = ({"cash_timing_revision": CASH_TIMING_REVISION}
                          if "forecast" in _selected(policy["roles"], policy["modules"]) else {})
                if policy.get("objectives"):
                    lineage["objectives"] = policy["objectives"]
                if policy.get("inquiry"):
                    lineage["inquiry"] = policy["inquiry"]
                fingerprint = stable_hash({"period": period, "plan": plan, "files": files, **timing,
                                           "roles": policy["roles"], "modules": policy["modules"], **lineage})
                execution = policy
                intervals = policy.get("review_days")
                if intervals:
                    source = stable_hash([fingerprint, intervals])
                    fingerprint, due, attempts_by_module = _review_cycle(
                        conn, row["id"], period, source, intervals, plan, now)
                    if due:
                        # A partial refresh cannot answer an entire multi-check objective.
                        owners = [r for r in policy["roles"] if set(ROLES[r].workstreams).intersection(due)]
                        execution = {**policy, "roles": owners, "modules": due, "objectives": [], "inquiry": None}
                previous = conn.execute("SELECT status, attempts, result FROM runs WHERE workflow=? AND period=? AND fingerprint=?",
                                        (row["id"], period, fingerprint)).fetchone()
                completed = previous and previous["status"] in {"advanced", "needs_review"}
                if previous and not completed and previous["attempts"] >= MAX_ATTEMPTS and not check_now:
                    continue
                if not conn.execute("SELECT 1 FROM workflows WHERE id=? AND enabled=1 AND approval=?",
                                    (row["id"], row["approval"])).fetchone():
                    break
                if completed:
                    result = json.loads(previous["result"])
                    case = receipt_case or self._case_for_period(row["id"], policy, period)
                    if Path(result["case_dir"]) != case:
                        raise FinDataError("The saved receipt belongs to a different case for this finance period.")
                    before = result.get("approval_updates", [])
                    changes = self._finish_approvals(conn, row["id"], case, result)
                    if changes and before != result["approval_updates"]:
                        with conn:
                            conn.execute("""UPDATE runs SET result=? WHERE workflow=? AND period=? AND fingerprint=?""",
                                         (json.dumps(result, ensure_ascii=False), row["id"], period, fingerprint))
                        results.append({"workflow_id": row["id"], "period": period, **result, "status": "approvals_checked"})
                    continue
                executions += 1
                case = receipt_case or self._case_for_period(row["id"], policy, period)
                result = self._execute(
                    case, folder, plan, files, fingerprint, execution,
                    receipts=receipts, intake_gaps=intake_gaps, blocked_sources=blocked_sources,
                )
                if intervals:
                    result.update(review_source=source, review_attempts=attempts_by_module, due_modules=due)
                self._finish_approvals(conn, row["id"], case, result)
            except (FinDataError, OSError, ValueError, KeyError, sqlite3.Error) as exc:
                last_error = conn.execute("SELECT attempts, result FROM runs WHERE workflow=? AND period=? AND fingerprint=?",
                                          (row["id"], period, fingerprint)).fetchone()
                reason = str(exc)[:300]
                attempts = last_error["attempts"] if last_error else 0
                if (fingerprint == "inbox-error" and attempts >= MAX_ATTEMPTS and not check_now
                        and json.loads(last_error["result"]).get("reason") == reason):
                    continue
                result = {"status": "operator_attention" if attempts + 1 >= MAX_ATTEMPTS else "retry_pending", "reason": reason}
            with conn:
                conn.execute("""INSERT INTO runs VALUES (?, ?, ?, ?, 1, ?, ?)
                    ON CONFLICT(workflow, period, fingerprint) DO UPDATE SET
                    status=excluded.status, checked_at=excluded.checked_at, result=excluded.result, attempts=runs.attempts+1""",
                             (row["id"], period, fingerprint, result["status"], now, json.dumps(result, ensure_ascii=False)))
            results.append({"workflow_id": row["id"], "period": period, **result})
        return results

    def _check_authority(self, row: sqlite3.Row, policy: dict[str, Any]) -> None:
        anchor = self._case_for_period(row["id"], policy, policy["scope"]["period"])
        ref = row["approval"].removeprefix(policy["case"] + ":")
        entry = _user_approval(anchor, ref)
        if (stable_hash(json.loads(entry["text"])) != stable_hash(policy) or entry["timestamp"] != row["decision_at"]
                or _owned_id(policy) != row["id"]):
            raise FinDataError("The saved workflow and approval disagree. Review the policy before continuing.")
        journal = _read_jsonl(_local(anchor / "investigation-log.jsonl", anchor))
        if any(r.get("action") == "pause_finance_operations" and r.get("workflow_id") == row["id"]
               and r.get("decision_at", "") >= row["decision_at"] for r in journal):
            raise FinDataError("The case records a pause. Reconcile the workflow before continuing.")

    def tick(self, workflow: str | None = None, *, check_now: bool = False, binding: str | None = None,
             on_change: bool = False) -> dict[str, Any]:
        if (on_change or binding is not None) and (not workflow or not binding or check_now):
            raise FinDataError("Use the exact scheduled command from schedule-spec.")
        results = []
        signal = False
        policies = self._policies()
        if binding and not any(item["id"] == workflow for item in policies):
            raise FinDataError("The scheduled workflow is missing from the private workspace.")
        for item in policies:
            key = item["id"]
            if not item["enabled"] or (workflow and workflow != key):
                continue
            try:
                with _dir_lock(_local(self.directory / key, self.root), timeout_sec=0), closing(self.connect()) as conn:
                    row = conn.execute("SELECT * FROM workflows WHERE id=? AND enabled=1", (key,)).fetchone()
                    now = time.time()
                    if row is None:
                        continue
                    policy = json.loads(row["policy"])
                    if binding and (binding != _binding(policy, row["approval"], row["decision_at"])
                                    or (on_change and not policy.get("on_change"))):
                        raise FinDataError("This trigger is no longer approved. Check the active schedule.")
                    if not (check_now or on_change) and row["next_check"] > now:
                        continue
                    self._check_authority(row, policy)
                    changes = self._scan(conn, row, now, check_now=check_now, on_change=on_change)
                    results.extend(changes)
                    with conn:
                        conn.execute("BEGIN IMMEDIATE")
                        if not conn.execute("SELECT 1 FROM workflows WHERE id=? AND enabled=1 AND approval=?",
                                            (key, row["approval"])).fetchone():
                            continue
                        if not on_change:
                            conn.execute("UPDATE workflows SET next_check=? WHERE id=?",
                                         (now + policy["interval_minutes"] * 60, key))
                        if binding:
                            signal = self._record_check(conn, row, changes, now, on_change)
            except (CaseError, FinDataError, OSError, sqlite3.Error) as exc:
                if binding:
                    raise
                results.append({"workflow_id": key, "status": "deferred", "reason": str(exc)[:300]})
        return {"status": "checked", "work": results, **({"signal": signal} if binding else {})}

    @staticmethod
    def _record_check(conn: sqlite3.Connection, row: sqlite3.Row, changes: list[dict[str, Any]],
                      now: float, on_change: bool) -> bool:
        previous = conn.execute("SELECT * FROM host_checks WHERE workflow=? AND approval=?",
                                (row["id"], row["approval"])).fetchone()
        urgent = [r for r in changes if r["status"] in {"operator_attention", "waiting_for_inbox", "needs_review"}
                  or r.get("intake_gaps") or r.get("workstreams_needing_attention") or r.get("open_followups")]
        notice = stable_hash(urgent) if urgent else None
        status = "needs_attention" if urgent else ("updated" if changes else "unchanged")
        if not urgent and any(r["status"] == "retry_pending" for r in changes):
            status = "retry_pending"
        conn.execute("""INSERT INTO host_checks VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(workflow) DO UPDATE SET
            last_timer=COALESCE(excluded.last_timer, host_checks.last_timer),
            last_change=COALESCE(excluded.last_change, host_checks.last_change),
            last_status=excluded.last_status, last_notice=excluded.last_notice""",
            (row["id"], row["approval"], None if on_change else now, now if on_change else None, status, notice))
        return bool(notice and (not previous or previous["last_notice"] != notice))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, help="Authorized private workspace for a native scheduler action.")
    sub = parser.add_subparsers(dest="command", required=True)
    proposal = sub.add_parser("prepare", help="Prepare the exact policy for a user's opt-in.")
    proposal.add_argument("--case-dir", type=Path, required=True)
    proposal.add_argument("--inbox", type=Path, required=True)
    proposal.add_argument("--role", choices=tuple(ROLES), action="append", default=[])
    proposal.add_argument("--module", choices=tuple(WORKSTREAMS), action="append", default=[])
    proposal.add_argument("--objective", choices=tuple(OBJECTIVES), action="append", default=[])
    question_arguments(proposal)
    proposal.add_argument("--reuse-plan", action="store_true", help="Include the anchor month's relative input mapping in the approval.")
    proposal.add_argument("--review-every", action="append", default=[], metavar="ROLE_OR_MODULE=DAYS",
                          help="Propose intervals based on company risk, fresh data and owner priorities. Requires approval.")
    proposal.add_argument("--interval-minutes", type=int, required=True)
    proposal.add_argument("--on-change", action="store_true", help="Also check after approved local exports arrive.")
    enroll = sub.add_parser("enroll", help="Enable a workflow using its case's matching user approval.")
    enroll.add_argument("--case-dir", type=Path, required=True)
    enroll.add_argument("--approval-ref", required=True)
    pause = sub.add_parser("pause", help="Prevent future background work for this workflow.")
    pause.add_argument("--workflow-id", required=True)
    next_work = sub.add_parser("next", help="Resume from company memory and the latest saved workflow handoff.")
    next_work.add_argument("--company-id")
    next_work.add_argument("--with-notes", action="store_true",
                           help="Also inspect dated notes for this exact authorized company ID. Read-only.")
    next_work.add_argument("--workflow-id")
    next_work.add_argument("--case-id")
    next_work.add_argument("--focus", help="Resume a saved question by ID inside the chosen company.")
    next_work.add_argument("--topic-offset", type=int, default=0)
    next_work.add_argument("--brief", action="store_true")
    next_work.add_argument("--since", help="Compare with a previous handoff revision for a quiet authorized wake.")
    next_work.add_argument("--offset", type=int, default=0)
    next_work.add_argument("--recover", action="store_true", help="Rebuild local indexes from saved cases.")
    next_work.add_argument("--resume", action="store_true", help="Reconcile stale task records within the resolved company scope.")
    next_work.add_argument("--advance", action="store_true",
                           help="Run due work for one approved workflow before returning the refreshed handoff.")
    schedule = sub.add_parser("schedule-spec", help="Show exact local scheduler arguments for an approved workflow.")
    schedule.add_argument("--workflow-id", required=True)
    tick = sub.add_parser("tick", help="Check all due workflows, or wake one approved workflow on demand.")
    tick.add_argument("--workflow-id")
    tick.add_argument("--check-now", action="store_true")
    tick.add_argument("--binding")
    tick.add_argument("--on-change", action="store_true")
    tick.add_argument("--signal-only", action="store_true")
    watch = sub.add_parser("watch", help="Run due work continuously while a local or host supervisor is active.")
    watch.add_argument("--poll-seconds", type=int, choices=range(5, 61), default=30, metavar="5..60")
    args = parser.parse_args(argv)
    try:
        root = configured_workspace()
        if args.workspace is not None:
            if not args.workspace.is_absolute() or (root is not None and args.workspace.resolve() != root):
                raise FinDataError("Use the same absolute authorized workspace for the local scheduler action.")
            root = args.workspace.resolve()
            os.environ["FINDET_WORKSPACE"] = str(root)
        if args.command == "next" and args.with_notes and (
            not root or not args.company_id or args.workflow_id or args.case_id or args.focus or args.since
            or args.advance or args.resume or args.recover
        ):
            raise FinDataError("Use --with-notes only for a read-only lookup with --company-id and a private workspace.")
        if root is None and args.command == "next" and not (args.advance or args.resume or args.workflow_id or args.focus):
            print(json.dumps({"saved_work": "none", "why": "No private workspace is set, so there is no earlier work to continue. That does not stop a review.",
                              "next": "If the user opened or named a folder of records, start the first review now with discover.py profile --input \"<folder>\". "
                                      "See 'Opened without a question' in SKILL.md. Do not ask for a workspace first."}, ensure_ascii=False))
            return 0
        if root is None:
            raise FinDataError("Set FINDET_WORKSPACE to the authorized private workspace.")
        operations = FinanceOperations(root, read_only=args.command == "next" and args.with_notes)
        if args.command == "prepare":
            result = _get_policy(root, args.case_dir, args.inbox, args.role, args.module, args.interval_minutes,
                                 args.on_change, args.reuse_plan, args.objective, inquiry_fields(vars(args)),
                                 review_intervals(args.review_every))
        elif args.command == "enroll":
            result = operations.enroll(args.case_dir, args.approval_ref)
        elif args.command == "pause":
            result = operations.pause(args.workflow_id)
        elif args.command == "next":
            if args.advance and not args.workflow_id:
                raise FinDataError("Select one approved workflow with --workflow-id to advance due work.")
            if args.recover:
                restored = recover_index(root, default_cases(root))
                if restored["status"] != "indexed":
                    raise FinDataError("Unable to recover all case indexes. Check the workspace before proceeding.")
            if not (args.recover or args.advance or args.workflow_id) and (
                    not index_directory_readable(root) or (args.brief and single_unindexed_case(root, args.case_id))):
                candidates = default_cases(root)
                if args.case_id:
                    candidates = [case for case in candidates
                                  if read_json(case / "evidence-manifest.json")["case_id"] == args.case_id]
                if len(candidates) != 1:
                    raise FinDataError("Private index unavailable. Inspect the intended case with case_manager.py resume "
                                       "or recover the index from an authorized host before combining cases.")
                with journal_view(root, candidates):
                    result = operations.context(args.company_id, case_id=args.case_id, offset=args.offset,
                                                brief=args.brief, focus=args.focus, topic_offset=args.topic_offset)
                result["index_status"] = "temporary_from_journal"
                result["coverage"] = ("Private index unavailable. Read the single accessible case from its journal. "
                                      "Restore the persistent index on an authorized host with next --recover.")
            else:
                result = operations.context(args.company_id, args.workflow_id, case_id=args.case_id,
                                            offset=args.offset, brief=args.brief, recover=args.recover or args.resume,
                                            focus=args.focus, topic_offset=args.topic_offset)
            if args.with_notes and result["status"] in {"ready", "waiting_for_first_source"}:
                notes = earlier_notes(root, args.company_id)
                if notes["revision"] or notes["work_revision"]:
                    result["workspace_memory"]["earlier_notes"] = notes
                    if result["status"] == "waiting_for_first_source":
                        result["status"] = "notes_only"
            if args.advance:
                progress = operations.tick(args.workflow_id)
                result = operations.context(args.company_id, args.workflow_id, offset=args.offset, brief=args.brief,
                                            topic_offset=args.topic_offset)
                if args.brief:
                    progress["work"] = [{k: row[k] for k in ("workflow_id", "period", "status", "reason", "receipt",
                                        "workstreams_needing_attention", "open_followups") if k in row}
                                        for row in progress["work"]]
                result["progress"] = progress
            if args.since and "handoff" in result:
                result["changed"] = args.since != result["handoff"]["revision"]
        elif args.command == "schedule-spec":
            result = operations.schedule_spec(args.workflow_id)
        elif args.command == "watch":
            while True:
                changes = operations.tick()
                if changes["work"]:
                    print(json.dumps(changes, ensure_ascii=True), flush=True)
                time.sleep(args.poll_seconds)
        else:
            if args.signal_only and not args.binding:
                raise FinDataError("Use schedule-spec to get the host command.")
            result = operations.tick(args.workflow_id, check_now=args.check_now,
                                     binding=args.binding, on_change=args.on_change)
            if args.signal_only:
                if result["signal"]:
                    print("A FinDet review needs attention. Open your private workspace.")
                return 0
        print(json.dumps(result, ensure_ascii=True))
    except KeyboardInterrupt:
        return 0
    except (CaseError, FinDataError, OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        if getattr(args, "signal_only", False):
            print("FinDet could not complete a scheduled check. Review the private workflow.", file=sys.stderr)
            return 2
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
