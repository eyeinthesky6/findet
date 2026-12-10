#!/usr/bin/env python3
"""Local-first SQLite persistent state for FinDet cross-case memory & CFO semantic state.

Unifies:
- #30 Cross-Case Forensic Memory & Continuity (company index, check-run cache/invalidation,
  cross-case issue lineage, control-gap & SOP register)
- #32 Semantic State Foundation (source freshness registry, financial fact lineage,
  Information Need Queue, Decision Inbox, Simple/Guided/Advanced interaction mode)

Uses Python 3.11+ standard-library sqlite3 only (WAL mode, parameterized queries,
schema migrations, workspace-bounded paths).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from finmath import FinDataError, workspace_write_path

DB_FILENAME = "findet_state.sqlite3"
CURRENT_SCHEMA_VERSION = 1

_VALID_TRUST_STATUS = frozenset({"verified", "derived", "forecast", "assumption", "stale", "unknown"})
_VALID_ISSUE_STATUS = frozenset({
    "observed", "reported", "inferred", "confirmed", "dismissed", "unresolved", "remediated", "not_assessable",
})
_VALID_GAP_TYPES = frozenset({
    "control_never_existed",
    "policy_not_followed",
    "no_independent_evidence_of_operation",
    "evidence_incomplete",
    "compensating_control_recorded",
})
_VALID_AUTHORITY = frozenset({"observe", "recommend", "prepare", "execute_with_approval", "auto_policy"})
_VALID_INTERACTION_MODES = frozenset({"simple", "guided", "advanced"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def stable_hash(payload: Any) -> str:
    """Deterministic SHA-256 hex digest of a JSON-serializable payload."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def resolve_state_db_path(store_dir: Path | str) -> Path:
    """Resolve the SQLite state path inside the authorized workspace."""
    base = workspace_write_path(Path(store_dir).expanduser())
    base.mkdir(parents=True, exist_ok=True)
    return workspace_write_path(base / DB_FILENAME)


class FinDetStateStore:
    """Workspace-scoped SQLite store for FinDet company, case, control, and CFO state."""

    def __init__(self, store_dir: Path | str) -> None:
        self.db_path = resolve_state_db_path(store_dir)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            conn.execute("PRAGMA journal_mode = WAL;")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    applied_at TEXT NOT NULL
                );
                """
            )
            row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations;").fetchone()
            current = int(row["v"] or 0) if row else 0
            if current < 1:
                self._apply_v1(conn)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?);",
                    (1, _utc_now()),
                )

    def _apply_v1(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS companies (
                company_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                default_currency TEXT NOT NULL,
                jurisdictions_json TEXT NOT NULL DEFAULT '[]',
                entities_json TEXT NOT NULL DEFAULT '[]',
                business_lines_json TEXT NOT NULL DEFAULT '[]',
                interaction_mode TEXT NOT NULL DEFAULT 'simple',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cases (
                case_id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                case_dir TEXT NOT NULL,
                period TEXT NOT NULL DEFAULT '',
                objective TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sources (
                source_id TEXT NOT NULL,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                case_id TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                source_owner TEXT NOT NULL DEFAULT '',
                independence TEXT NOT NULL DEFAULT '',
                period TEXT NOT NULL DEFAULT '',
                freshness_status TEXT NOT NULL DEFAULT 'fresh',
                registered_at TEXT NOT NULL,
                last_verified_at TEXT NOT NULL,
                PRIMARY KEY (company_id, case_id, source_id)
            );

            CREATE TABLE IF NOT EXISTS check_runs (
                run_id TEXT PRIMARY KEY,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                case_id TEXT NOT NULL,
                check_name TEXT NOT NULL,
                check_version TEXT NOT NULL,
                input_hashes_json TEXT NOT NULL,
                params_hash TEXT NOT NULL,
                policy_hash TEXT NOT NULL,
                output_path TEXT NOT NULL DEFAULT '',
                output_sha256 TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'valid',
                ran_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS issues_continuity (
                issue_key TEXT NOT NULL,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                first_case_id TEXT NOT NULL,
                last_case_id TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                last_assessed TEXT NOT NULL,
                status TEXT NOT NULL,
                reopen_count INTEGER NOT NULL DEFAULT 0,
                reopen_rationale TEXT NOT NULL DEFAULT '',
                financial_impact TEXT,
                currency TEXT NOT NULL DEFAULT '',
                summary TEXT NOT NULL,
                control_gap_type TEXT NOT NULL DEFAULT '',
                citations_json TEXT NOT NULL DEFAULT '[]',
                PRIMARY KEY (company_id, issue_key)
            );

            CREATE TABLE IF NOT EXISTS control_gaps (
                gap_id TEXT NOT NULL,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                case_id TEXT NOT NULL DEFAULT '',
                process_name TEXT NOT NULL,
                gap_type TEXT NOT NULL,
                applicable_control TEXT NOT NULL,
                compensating_control TEXT NOT NULL DEFAULT '',
                remediation_status TEXT NOT NULL DEFAULT 'open',
                sop_notes TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (company_id, gap_id)
            );

            CREATE TABLE IF NOT EXISTS information_needs (
                need_id TEXT NOT NULL,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                case_id TEXT NOT NULL DEFAULT '',
                question TEXT NOT NULL,
                why_it_matters TEXT NOT NULL,
                smallest_input TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'open',
                answer_text TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (company_id, need_id)
            );

            CREATE TABLE IF NOT EXISTS decisions (
                decision_id TEXT NOT NULL,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                case_id TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                impact_amount TEXT,
                currency TEXT NOT NULL DEFAULT '',
                confidence_tier TEXT NOT NULL,
                recommended_action TEXT NOT NULL,
                authority_level TEXT NOT NULL DEFAULT 'recommend',
                status TEXT NOT NULL DEFAULT 'open',
                citations_json TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (company_id, decision_id)
            );

            CREATE TABLE IF NOT EXISTS financial_facts (
                fact_id TEXT NOT NULL,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                entity TEXT NOT NULL,
                period TEXT NOT NULL,
                metric_key TEXT NOT NULL,
                value_decimal TEXT NOT NULL,
                unit_currency TEXT NOT NULL,
                definition TEXT NOT NULL DEFAULT '',
                trust_status TEXT NOT NULL,
                source_locator TEXT NOT NULL DEFAULT '',
                recorded_at TEXT NOT NULL,
                PRIMARY KEY (company_id, fact_id)
            );

            CREATE INDEX IF NOT EXISTS idx_cases_company ON cases(company_id, updated_at DESC);
            CREATE INDEX IF NOT EXISTS idx_check_runs_lookup ON check_runs(company_id, case_id, check_name);
            CREATE INDEX IF NOT EXISTS idx_issues_status ON issues_continuity(company_id, status);
            CREATE INDEX IF NOT EXISTS idx_facts_lookup ON financial_facts(company_id, entity, period, metric_key);
            """
        )

    def schema_version(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations;").fetchone()
            return int(row["v"] or 0) if row else 0

    def upsert_company(
        self,
        *,
        company_id: str,
        name: str,
        default_currency: str,
        jurisdictions: list[str] | None = None,
        entities: list[dict[str, Any]] | None = None,
        business_lines: list[str] | None = None,
        interaction_mode: str = "simple",
    ) -> dict[str, Any]:
        cid = str(company_id or "").strip()
        if not cid:
            raise FinDataError("company_id cannot be empty.")
        mode = str(interaction_mode or "simple").strip().lower()
        if mode not in _VALID_INTERACTION_MODES:
            raise FinDataError(f"Invalid interaction_mode '{mode}'.")
        now = _utc_now()
        with self._connect() as conn:
            existing = conn.execute("SELECT created_at FROM companies WHERE company_id = ?;", (cid,)).fetchone()
            created_at = str(existing["created_at"]) if existing else now
            conn.execute(
                """
                INSERT INTO companies (
                    company_id, name, default_currency, jurisdictions_json,
                    entities_json, business_lines_json, interaction_mode, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id) DO UPDATE SET
                    name = excluded.name,
                    default_currency = excluded.default_currency,
                    jurisdictions_json = excluded.jurisdictions_json,
                    entities_json = excluded.entities_json,
                    business_lines_json = excluded.business_lines_json,
                    interaction_mode = excluded.interaction_mode,
                    updated_at = excluded.updated_at;
                """,
                (
                    cid,
                    str(name or cid).strip(),
                    str(default_currency or "INR").strip().upper(),
                    json.dumps(jurisdictions or []),
                    json.dumps(entities or []),
                    json.dumps(business_lines or []),
                    mode,
                    created_at,
                    now,
                ),
            )
        return {"company_id": cid, "name": name, "interaction_mode": mode, "updated_at": now}

    def register_case(
        self,
        *,
        company_id: str,
        case_id: str,
        case_dir: Path | str,
        period: str = "",
        objective: str = "",
        status: str = "active",
    ) -> dict[str, Any]:
        now = _utc_now()
        resolved_dir = str(Path(case_dir).expanduser().resolve())
        with self._connect() as conn:
            existing = conn.execute("SELECT created_at FROM cases WHERE case_id = ?;", (case_id,)).fetchone()
            created_at = str(existing["created_at"]) if existing else now
            conn.execute(
                """
                INSERT INTO cases (case_id, company_id, case_dir, period, objective, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(case_id) DO UPDATE SET
                    company_id = excluded.company_id,
                    case_dir = excluded.case_dir,
                    period = excluded.period,
                    objective = excluded.objective,
                    status = excluded.status,
                    updated_at = excluded.updated_at;
                """,
                (case_id, company_id, resolved_dir, period, objective, status, created_at, now),
            )
        return {"case_id": case_id, "company_id": company_id, "case_dir": resolved_dir, "status": status}

    def register_source(
        self,
        *,
        company_id: str,
        case_id: str,
        source_id: str,
        file_path: Path | str,
        sha256: str,
        source_owner: str = "",
        independence: str = "",
        period: str = "",
        freshness_status: str = "fresh",
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT registered_at, sha256 FROM sources WHERE company_id = ? AND case_id = ? AND source_id = ?;",
                (company_id, case_id, source_id),
            ).fetchone()
            registered_at = str(existing["registered_at"]) if existing else now
            hash_changed = bool(existing and str(existing["sha256"]) != sha256)
            conn.execute(
                """
                INSERT INTO sources (
                    source_id, company_id, case_id, file_path, sha256,
                    source_owner, independence, period, freshness_status, registered_at, last_verified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, case_id, source_id) DO UPDATE SET
                    file_path = excluded.file_path,
                    sha256 = excluded.sha256,
                    source_owner = excluded.source_owner,
                    independence = excluded.independence,
                    period = excluded.period,
                    freshness_status = excluded.freshness_status,
                    last_verified_at = excluded.last_verified_at;
                """,
                (
                    source_id, company_id, case_id, str(file_path), sha256,
                    source_owner, independence, period, freshness_status, registered_at, now,
                ),
            )
            if hash_changed:
                # Invalidate cached check runs in this case that depended on any changed source hash
                conn.execute(
                    "UPDATE check_runs SET status = 'stale_source_changed' WHERE company_id = ? AND case_id = ?;",
                    (company_id, case_id),
                )
        return {"source_id": source_id, "sha256": sha256, "hash_changed": hash_changed}

    def record_check_run(
        self,
        *,
        company_id: str,
        case_id: str,
        check_name: str,
        check_version: str,
        input_hashes: dict[str, str],
        params: dict[str, Any],
        policy_version_or_rules: Any,
        output_path: str = "",
        output_sha256: str = "",
    ) -> str:
        run_id = stable_hash({
            "company_id": company_id,
            "case_id": case_id,
            "check_name": check_name,
            "check_version": check_version,
            "input_hashes": input_hashes,
            "params": params,
            "policy": policy_version_or_rules,
        })
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO check_runs (
                    run_id, company_id, case_id, check_name, check_version,
                    input_hashes_json, params_hash, policy_hash, output_path, output_sha256, status, ran_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'valid', ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    output_path = excluded.output_path,
                    output_sha256 = excluded.output_sha256,
                    status = 'valid',
                    ran_at = excluded.ran_at;
                """,
                (
                    run_id,
                    company_id,
                    case_id,
                    check_name,
                    check_version,
                    json.dumps(input_hashes, sort_keys=True),
                    stable_hash(params),
                    stable_hash(policy_version_or_rules),
                    output_path,
                    output_sha256,
                    now,
                ),
            )
        return run_id

    def lookup_reusable_check(
        self,
        *,
        company_id: str,
        case_id: str,
        check_name: str,
        check_version: str,
        input_hashes: dict[str, str],
        params: dict[str, Any],
        policy_version_or_rules: Any,
    ) -> dict[str, Any] | None:
        """Return a valid cached check run only when hashes, version, params, and policy all match."""
        run_id = stable_hash({
            "company_id": company_id,
            "case_id": case_id,
            "check_name": check_name,
            "check_version": check_version,
            "input_hashes": input_hashes,
            "params": params,
            "policy": policy_version_or_rules,
        })
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM check_runs WHERE run_id = ? AND status = 'valid';",
                (run_id,),
            ).fetchone()
            if not row:
                return None
            out_path = str(row["output_path"] or "")
            out_sha = str(row["output_sha256"] or "")
            if out_path and out_sha:
                p = Path(out_path)
                if not p.is_file():
                    return None
                actual = hashlib.sha256(p.read_bytes()).hexdigest()
                if actual != out_sha:
                    return None
            return dict(row)

    def upsert_issue_continuity(
        self,
        *,
        company_id: str,
        issue_key: str,
        case_id: str,
        status: str,
        summary: str,
        financial_impact: str | None = None,
        currency: str = "",
        control_gap_type: str = "",
        citations: list[dict[str, Any]] | None = None,
        reopen_rationale: str = "",
    ) -> dict[str, Any]:
        st = str(status or "").strip().lower()
        if st not in _VALID_ISSUE_STATUS:
            raise FinDataError(f"Invalid continuity issue status '{status}'.")
        now = _utc_now()
        with self._connect() as conn:
            prev = conn.execute(
                "SELECT * FROM issues_continuity WHERE company_id = ? AND issue_key = ?;",
                (company_id, issue_key),
            ).fetchone()
            first_case_id = str(prev["first_case_id"]) if prev else case_id
            first_seen = str(prev["first_seen"]) if prev else now
            reopen_count = int(prev["reopen_count"]) if prev else 0
            prev_status = str(prev["status"]) if prev else ""
            if prev_status in {"dismissed", "remediated"} and st in {"observed", "reported", "inferred", "confirmed", "unresolved"}:
                if not reopen_rationale.strip():
                    raise FinDataError("Reopening a previously dismissed/remediated issue requires a reopen_rationale.")
                reopen_count += 1
            conn.execute(
                """
                INSERT INTO issues_continuity (
                    issue_key, company_id, first_case_id, last_case_id, first_seen, last_assessed,
                    status, reopen_count, reopen_rationale, financial_impact, currency,
                    summary, control_gap_type, citations_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, issue_key) DO UPDATE SET
                    last_case_id = excluded.last_case_id,
                    last_assessed = excluded.last_assessed,
                    status = excluded.status,
                    reopen_count = excluded.reopen_count,
                    reopen_rationale = CASE WHEN excluded.reopen_rationale != '' THEN excluded.reopen_rationale ELSE issues_continuity.reopen_rationale END,
                    financial_impact = excluded.financial_impact,
                    currency = excluded.currency,
                    summary = excluded.summary,
                    control_gap_type = excluded.control_gap_type,
                    citations_json = excluded.citations_json;
                """,
                (
                    issue_key, company_id, first_case_id, case_id, first_seen, now,
                    st, reopen_count, reopen_rationale.strip(), financial_impact, currency,
                    summary, control_gap_type, json.dumps(citations or []),
                ),
            )
        return {
            "issue_key": issue_key,
            "company_id": company_id,
            "first_case_id": first_case_id,
            "last_case_id": case_id,
            "status": st,
            "reopen_count": reopen_count,
        }

    def upsert_control_gap(
        self,
        *,
        company_id: str,
        gap_id: str,
        case_id: str,
        process_name: str,
        gap_type: str,
        applicable_control: str,
        compensating_control: str = "",
        remediation_status: str = "open",
        sop_notes: str = "",
    ) -> dict[str, Any]:
        gt = str(gap_type or "").strip()
        if gt not in _VALID_GAP_TYPES:
            raise FinDataError(f"Invalid gap_type '{gap_type}'.")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO control_gaps (
                    gap_id, company_id, case_id, process_name, gap_type,
                    applicable_control, compensating_control, remediation_status, sop_notes, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, gap_id) DO UPDATE SET
                    case_id = excluded.case_id,
                    process_name = excluded.process_name,
                    gap_type = excluded.gap_type,
                    applicable_control = excluded.applicable_control,
                    compensating_control = excluded.compensating_control,
                    remediation_status = excluded.remediation_status,
                    sop_notes = excluded.sop_notes,
                    updated_at = excluded.updated_at;
                """,
                (
                    gap_id, company_id, case_id, process_name, gt,
                    applicable_control, compensating_control, remediation_status, sop_notes, now,
                ),
            )
        return {"gap_id": gap_id, "process_name": process_name, "gap_type": gt, "remediation_status": remediation_status}

    def upsert_information_need(
        self,
        *,
        company_id: str,
        need_id: str,
        case_id: str,
        question: str,
        why_it_matters: str,
        smallest_input: str,
        priority: int = 1,
        status: str = "open",
        answer_text: str = "",
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO information_needs (
                    need_id, company_id, case_id, question, why_it_matters,
                    smallest_input, priority, status, answer_text, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, need_id) DO UPDATE SET
                    case_id = excluded.case_id,
                    question = excluded.question,
                    why_it_matters = excluded.why_it_matters,
                    smallest_input = excluded.smallest_input,
                    priority = excluded.priority,
                    status = excluded.status,
                    answer_text = excluded.answer_text,
                    updated_at = excluded.updated_at;
                """,
                (need_id, company_id, case_id, question, why_it_matters, smallest_input, int(priority), status, answer_text, now),
            )
        return {"need_id": need_id, "priority": int(priority), "status": status}

    def upsert_decision(
        self,
        *,
        company_id: str,
        decision_id: str,
        case_id: str,
        title: str,
        impact_amount: str | None,
        currency: str,
        confidence_tier: str,
        recommended_action: str,
        authority_level: str = "recommend",
        status: str = "open",
        citations: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        tier = str(confidence_tier or "").strip().lower()
        auth = str(authority_level or "recommend").strip().lower()
        if tier not in _VALID_TRUST_STATUS:
            raise FinDataError(f"Invalid confidence_tier '{confidence_tier}'.")
        if auth not in _VALID_AUTHORITY:
            raise FinDataError(f"Invalid authority_level '{authority_level}'.")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO decisions (
                    decision_id, company_id, case_id, title, impact_amount, currency,
                    confidence_tier, recommended_action, authority_level, status, citations_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, decision_id) DO UPDATE SET
                    case_id = excluded.case_id,
                    title = excluded.title,
                    impact_amount = excluded.impact_amount,
                    currency = excluded.currency,
                    confidence_tier = excluded.confidence_tier,
                    recommended_action = excluded.recommended_action,
                    authority_level = excluded.authority_level,
                    status = excluded.status,
                    citations_json = excluded.citations_json,
                    updated_at = excluded.updated_at;
                """,
                (
                    decision_id, company_id, case_id, title, impact_amount, currency,
                    tier, recommended_action, auth, status, json.dumps(citations or []), now,
                ),
            )
        return {"decision_id": decision_id, "title": title, "confidence_tier": tier, "authority_level": auth}

    def record_financial_fact(
        self,
        *,
        company_id: str,
        fact_id: str,
        entity: str,
        period: str,
        metric_key: str,
        value_decimal: str,
        unit_currency: str,
        definition: str,
        trust_status: str,
        source_locator: str,
    ) -> dict[str, Any]:
        ts = str(trust_status or "").strip().lower()
        if ts not in _VALID_TRUST_STATUS:
            raise FinDataError(f"Invalid trust_status '{trust_status}'.")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO financial_facts (
                    fact_id, company_id, entity, period, metric_key, value_decimal,
                    unit_currency, definition, trust_status, source_locator, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, fact_id) DO UPDATE SET
                    value_decimal = excluded.value_decimal,
                    unit_currency = excluded.unit_currency,
                    definition = excluded.definition,
                    trust_status = excluded.trust_status,
                    source_locator = excluded.source_locator,
                    recorded_at = excluded.recorded_at;
                """,
                (fact_id, company_id, entity, period, metric_key, value_decimal, unit_currency, definition, ts, source_locator, now),
            )
        return {"fact_id": fact_id, "metric_key": metric_key, "trust_status": ts}

    def load_control_context(self, company_id: str) -> dict[str, Any]:
        """Progressive minimum control context (#32 / AGENTS.md) for fast session startup."""
        with self._connect() as conn:
            comp = conn.execute("SELECT * FROM companies WHERE company_id = ?;", (company_id,)).fetchone()
            if not comp:
                raise FinDataError(f"Unknown company_id '{company_id}'.")
            cases = [dict(r) for r in conn.execute(
                "SELECT case_id, case_dir, period, objective, status, updated_at FROM cases WHERE company_id = ? ORDER BY updated_at DESC LIMIT 5;",
                (company_id,),
            ).fetchall()]
            stale_sources = [dict(r) for r in conn.execute(
                "SELECT source_id, case_id, file_path, freshness_status, last_verified_at FROM sources WHERE company_id = ? AND freshness_status != 'fresh';",
                (company_id,),
            ).fetchall()]
            open_decisions = [dict(r) for r in conn.execute(
                "SELECT decision_id, title, impact_amount, currency, confidence_tier, authority_level, recommended_action FROM decisions WHERE company_id = ? AND status = 'open' ORDER BY updated_at DESC LIMIT 5;",
                (company_id,),
            ).fetchall()]
            open_needs = [dict(r) for r in conn.execute(
                "SELECT need_id, question, why_it_matters, smallest_input, priority FROM information_needs WHERE company_id = ? AND status = 'open' ORDER BY priority ASC, updated_at DESC LIMIT 5;",
                (company_id,),
            ).fetchall()]
            open_issues = [dict(r) for r in conn.execute(
                "SELECT issue_key, first_case_id, last_case_id, status, financial_impact, currency, summary, control_gap_type, reopen_count FROM issues_continuity WHERE company_id = ? AND status IN ('observed','reported','inferred','confirmed','unresolved') ORDER BY last_assessed DESC LIMIT 10;",
                (company_id,),
            ).fetchall()]
            open_gaps = [dict(r) for r in conn.execute(
                "SELECT gap_id, process_name, gap_type, applicable_control, compensating_control, remediation_status FROM control_gaps WHERE company_id = ? AND remediation_status = 'open' ORDER BY updated_at DESC LIMIT 10;",
                (company_id,),
            ).fetchall()]
            return {
                "schema_version": self.schema_version(),
                "company": {
                    "company_id": comp["company_id"],
                    "name": comp["name"],
                    "default_currency": comp["default_currency"],
                    "jurisdictions": json.loads(comp["jurisdictions_json"]),
                    "entities": json.loads(comp["entities_json"]),
                    "business_lines": json.loads(comp["business_lines_json"]),
                    "interaction_mode": comp["interaction_mode"],
                },
                "recent_cases": cases,
                "stale_sources": stale_sources,
                "open_decisions": open_decisions,
                "open_information_needs": open_needs,
                "open_issues_continuity": open_issues,
                "open_control_gaps": open_gaps,
            }
