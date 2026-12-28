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

import argparse
import hashlib
import json
import re
import sqlite3
import sys
import threading
import unicodedata
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from checks import CONTROL_GAP_TYPES
from finmath import (FinDataError, atomic_write_text, parse_decimal, parse_optional_decimal, quantize_money,
                     require_amount_currency, sha256_file, workspace_write_path)

DB_FILENAME = "findet_state.sqlite3"
CURRENT_SCHEMA_VERSION = 12

# Per-database-path threading lock to serialize schema initialization.
# Multiple threads opening the same fresh database concurrently must not
# race through the migration steps: one thread runs the full init while
# the rest wait, then find the schema already applied and exit quickly.
_DB_INIT_LOCKS: dict[str, threading.Lock] = {}
_DB_INIT_LOCKS_GUARD = threading.Lock()


def _db_init_lock(db_path: Path) -> threading.Lock:
    key = str(db_path.resolve())
    with _DB_INIT_LOCKS_GUARD:
        if key not in _DB_INIT_LOCKS:
            _DB_INIT_LOCKS[key] = threading.Lock()
        return _DB_INIT_LOCKS[key]

_VALID_TRUST_STATUS = frozenset({"verified", "derived", "forecast", "assumption", "stale", "unknown"})
_VALID_ACCESS_STATES = frozenset({"authorized", "needs_reauth", "revoked"})
_VALID_ISSUE_STATUS = frozenset({
    "observed", "reported", "inferred", "confirmed", "dismissed", "unresolved", "remediated", "not_assessable",
})
_VALID_AUTHORITY = frozenset({"observe", "recommend", "prepare", "execute_with_approval", "auto_policy"})
_VALID_INTERACTION_MODES = frozenset({"simple", "guided", "advanced"})
_VALID_GOAL_CATEGORIES = frozenset({"runway", "profitability", "growth", "working_capital", "compliance", "controls"})
_VALID_REPAIR_TIERS = frozenset({"safe_normalization", "proposed_mapping", "ambiguity_ask", "source_correction"})
_VALID_VALUE_CATEGORIES = frozenset({"actual_realized", "verified_prevented", "potential_opportunity", "unverified_estimate"})
_VALID_MAPPING_KINDS = frozenset({"column_map", "coa_role", "side_label", "driver_rule", "kpi_definition"})
_VALID_MAPPING_STATUS = frozenset({"agent_inferred", "user_confirmed"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def stable_hash(payload: Any) -> str:
    """Deterministic SHA-256 hex digest of a JSON-serializable payload."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _search_text(value: Any) -> str | None:
    """Text for a search that ignores capital letters in every alphabet. SQLite's lower() only knows A to Z."""
    if value is None:
        return None
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", str(value)).casefold())


def resolve_state_db_path(store_dir: Path | str, *, create_dir: bool = True) -> Path:
    """Resolve the SQLite state path inside the authorized workspace."""
    base = workspace_write_path(Path(store_dir).expanduser())
    if create_dir:
        base.mkdir(parents=True, exist_ok=True)
    return workspace_write_path(base / DB_FILENAME)


class FinDetStateStore:
    """Workspace-scoped SQLite store for FinDet company, case, control, and CFO state."""

    def __init__(self, store_dir: Path | str, *, read_only: bool = False) -> None:
        self.db_path = resolve_state_db_path(store_dir, create_dir=not read_only)
        self.read_only = read_only
        if not read_only:
            # Serialize schema init per db_path so concurrent first-opens from
            # multiple threads (or processes on the same host) do not race
            # through the migration steps and cause "database is locked" errors.
            with _db_init_lock(self.db_path):
                self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        location = f"{self.db_path.as_uri()}?mode=ro" if self.read_only else str(self.db_path)
        conn = sqlite3.connect(location, timeout=10.0, uri=self.read_only)
        conn.row_factory = sqlite3.Row
        conn.create_function("search_text", 1, _search_text, deterministic=True)
        try:
            conn.execute("PRAGMA foreign_keys = ON;")
            if not self.read_only:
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
                # _apply_v* uses executescript which commits; run in autocommit mode.
                # Use OR IGNORE so a concurrent first-open that beat us to this insert
                # doesn't raise a UNIQUE violation — the idempotent DDL already ran.
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?);",
                    (1, _utc_now()),
                )
            if current < 2:
                self._apply_v2(conn)
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?);",
                    (2, _utc_now()),
                )
            if current < 3:
                self._apply_v3(conn)
                conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?);",
                    (3, _utc_now()),
                )
            if current < CURRENT_SCHEMA_VERSION:
                # Serialize additive migrations for concurrent workspace opens.
                conn.commit()
                conn.execute("BEGIN IMMEDIATE;")
                current = conn.execute("SELECT MAX(version) FROM schema_migrations;").fetchone()[0]
                if current < 4:
                    conn.execute("ALTER TABLE cases ADD COLUMN review_scope_json TEXT NOT NULL DEFAULT '{}';")
                    conn.execute("ALTER TABLE decisions ADD COLUMN review_scope_json TEXT NOT NULL DEFAULT '{}';")
                    conn.execute("ALTER TABLE control_gaps ADD COLUMN review_scope_json TEXT NOT NULL DEFAULT '{}';")
                    conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?);", (4, _utc_now()))
                if current < 5:
                    conn.execute("""
                        CREATE TABLE cfo_snapshot_versions (
                            company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                            entity TEXT NOT NULL,
                            period TEXT NOT NULL,
                            currency TEXT NOT NULL,
                            version_id TEXT NOT NULL,
                            payload_json TEXT NOT NULL,
                            recorded_at TEXT NOT NULL,
                            PRIMARY KEY (company_id, entity, period, currency, version_id)
                        );
                    """)
                    conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?);", (5, _utc_now()))
                if current < 6:
                    conn.execute("ALTER TABLE decisions ADD COLUMN followup_key TEXT NOT NULL DEFAULT ''; ")
                    conn.execute("ALTER TABLE decisions ADD COLUMN followup_owner TEXT NOT NULL DEFAULT ''; ")
                    conn.execute("ALTER TABLE decisions ADD COLUMN followup_due TEXT NOT NULL DEFAULT ''; ")
                    conn.execute("ALTER TABLE decision_outcomes ADD COLUMN followup_review_json TEXT NOT NULL DEFAULT '{}'; ")
                    conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?);", (6, _utc_now()))
                if current < 7:
                    conn.execute("ALTER TABLE information_needs ADD COLUMN task_json TEXT NOT NULL DEFAULT '{}'")
                    conn.execute("ALTER TABLE control_gaps ADD COLUMN observation_hash TEXT NOT NULL DEFAULT ''")
                    conn.execute("""CREATE TABLE finance_history (
                        company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                        scope_key TEXT NOT NULL, topic TEXT NOT NULL, revision INTEGER NOT NULL,
                        case_id TEXT NOT NULL, period TEXT NOT NULL, event_json TEXT NOT NULL,
                        recorded_at TEXT NOT NULL, PRIMARY KEY(company_id, scope_key, topic, revision)
                    )""")
                    conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)", (7, _utc_now()))
                if current < 8:
                    conn.execute("""CREATE TABLE previous_values (
                        revision INTEGER PRIMARY KEY,
                        company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                        category TEXT NOT NULL CHECK(category IN ('company','fact')),
                        item_key TEXT NOT NULL, previous_json TEXT NOT NULL, replaced_at TEXT NOT NULL
                    )""")
                    conn.execute("""CREATE INDEX previous_values_lookup
                                    ON previous_values(company_id, category, item_key, revision)""")
                    conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)", (8, _utc_now()))
                if current < 9:
                    conn.execute("""CREATE TABLE resource_directory (
                        company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                        scope_key TEXT NOT NULL, resource_key TEXT NOT NULL, revision INTEGER NOT NULL,
                        case_id TEXT NOT NULL, recorded_at TEXT NOT NULL, retired INTEGER NOT NULL,
                        details TEXT NOT NULL,
                        PRIMARY KEY(company_id, scope_key, resource_key, revision)
                    )""")
                    conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)", (9, _utc_now()))
                if current < 10:
                    conn.execute("ALTER TABLE decisions ADD COLUMN followup_goal_id TEXT NOT NULL DEFAULT ''")
                    # Older close decisions dropped registration. Recover it only from the originating case.
                    conn.execute("""UPDATE decisions AS d SET review_scope_json=c.review_scope_json
                        FROM cases AS c WHERE d.company_id=c.company_id AND d.case_id=c.case_id
                        AND d.followup_owner!='' AND json_extract(d.review_scope_json,'$.registration_id') IS NULL
                        AND json_extract(c.review_scope_json,'$.registration_id') IS NOT NULL
                        AND json_extract(d.review_scope_json,'$.entity_id')=json_extract(c.review_scope_json,'$.entity_id')
                        AND json_extract(d.review_scope_json,'$.period')=json_extract(c.review_scope_json,'$.period')
                        AND json_extract(d.review_scope_json,'$.currency')=json_extract(c.review_scope_json,'$.currency')
                        AND json_extract(d.review_scope_json,'$.jurisdiction')=json_extract(c.review_scope_json,'$.jurisdiction')""")
                    conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)", (10, _utc_now()))
                if current < 11:
                    # Never guess the jurisdiction of older figures from the currency.
                    conn.execute("ALTER TABLE financial_facts ADD COLUMN jurisdiction TEXT NOT NULL DEFAULT ''")
                    conn.execute("ALTER TABLE financial_facts ADD COLUMN registration_id TEXT NOT NULL DEFAULT ''")
                    conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)", (11, _utc_now()))
                if current < 12:
                    existing_cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(sources);").fetchall()}
                    for col_name, col_ddl in (
                        ("retrieval_json", "TEXT NOT NULL DEFAULT '{}'"),
                        ("access_state", "TEXT NOT NULL DEFAULT 'authorized'"),
                        ("schema_fingerprint", "TEXT NOT NULL DEFAULT ''"),
                        ("last_error", "TEXT NOT NULL DEFAULT ''"),
                    ):
                        if col_name not in existing_cols:
                            conn.execute(f"ALTER TABLE sources ADD COLUMN {col_name} {col_ddl};")
                    conn.execute("INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?);", (12, _utc_now()))

    def _apply_v3(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS semantic_mappings (
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                mapping_kind TEXT NOT NULL,
                scope_key TEXT NOT NULL,
                mapping_json TEXT NOT NULL,
                source_status TEXT NOT NULL DEFAULT 'agent_inferred',
                provenance TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (company_id, mapping_kind, scope_key)
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_mappings_kind ON semantic_mappings(company_id, mapping_kind);
            """
        )

    def _apply_v2(self, conn: sqlite3.Connection) -> None:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS goals (
                goal_id TEXT NOT NULL,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                target_value TEXT NOT NULL DEFAULT '',
                target_date TEXT NOT NULL DEFAULT '',
                priority INTEGER NOT NULL DEFAULT 1,
                source_type TEXT NOT NULL DEFAULT 'inferred_hypothesis',
                status TEXT NOT NULL DEFAULT 'active',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (company_id, goal_id)
            );

            CREATE TABLE IF NOT EXISTS data_health_repairs (
                repair_id TEXT NOT NULL,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                source_path TEXT NOT NULL,
                working_path TEXT NOT NULL DEFAULT '',
                issue_kind TEXT NOT NULL,
                repair_tier TEXT NOT NULL,
                original_sample TEXT NOT NULL DEFAULT '',
                repaired_sample TEXT NOT NULL DEFAULT '',
                detail TEXT NOT NULL DEFAULT '',
                reversible INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'applied',
                created_at TEXT NOT NULL,
                PRIMARY KEY (company_id, repair_id)
            );

            CREATE TABLE IF NOT EXISTS decision_outcomes (
                outcome_id TEXT NOT NULL,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                decision_id TEXT NOT NULL DEFAULT '',
                user_decision TEXT NOT NULL,
                action_taken TEXT NOT NULL DEFAULT '',
                observed_outcome TEXT NOT NULL DEFAULT '',
                lesson TEXT NOT NULL DEFAULT '',
                recorded_at TEXT NOT NULL,
                PRIMARY KEY (company_id, outcome_id)
            );

            CREATE TABLE IF NOT EXISTS value_ledger (
                entry_id TEXT NOT NULL,
                company_id TEXT NOT NULL REFERENCES companies(company_id) ON DELETE CASCADE,
                case_id TEXT NOT NULL DEFAULT '',
                decision_id TEXT NOT NULL DEFAULT '',
                value_category TEXT NOT NULL,
                amount TEXT NOT NULL,
                currency TEXT NOT NULL,
                description TEXT NOT NULL,
                evidence_locator TEXT NOT NULL DEFAULT '',
                recorded_at TEXT NOT NULL,
                PRIMARY KEY (company_id, entry_id)
            );

            CREATE INDEX IF NOT EXISTS idx_goals_company ON goals(company_id, priority ASC);
            CREATE INDEX IF NOT EXISTS idx_repairs_company ON data_health_repairs(company_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_value_ledger ON value_ledger(company_id, currency, value_category);
            """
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
        interaction_mode: str | None = None,
    ) -> dict[str, Any]:
        cid = str(company_id or "").strip()
        if not cid:
            raise FinDataError("company_id cannot be empty.")
        stated_currency = str(default_currency or "").strip().upper() or "UNSPECIFIED"
        mode = str(interaction_mode or "simple").strip().lower()
        if mode not in _VALID_INTERACTION_MODES:
            raise FinDataError(f"Invalid interaction_mode '{mode}'.")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT * FROM companies WHERE company_id = ?;", (cid,)).fetchone()
            if existing:
                if stated_currency == "UNSPECIFIED":
                    stated_currency = str(existing["default_currency"])  # Silence never erases a known currency.
                if jurisdictions is None:
                    jurisdictions = json.loads(existing["jurisdictions_json"])
                if entities is None:
                    entities = json.loads(existing["entities_json"])
                if business_lines is None:
                    business_lines = json.loads(existing["business_lines_json"])
                if interaction_mode is None:
                    mode = existing["interaction_mode"]
                if (existing["name"] != str(name or cid).strip()
                        or existing["default_currency"] != stated_currency
                        or json.loads(existing["jurisdictions_json"]) != jurisdictions
                        or json.loads(existing["entities_json"]) != entities
                        or json.loads(existing["business_lines_json"]) != business_lines
                        or existing["interaction_mode"] != mode):
                    self._archive(conn, existing, "company", cid, now)
                else:
                    now = existing["updated_at"]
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
                    stated_currency,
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
        review_scope: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        resolved_dir = str(Path(case_dir).expanduser().resolve())
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT created_at, company_id, review_scope_json FROM cases WHERE case_id = ?;",
                                    (case_id,)).fetchone()
            if existing and existing["company_id"] != company_id:
                raise FinDataError("That case identifier belongs to another company. Keep their cases separate.")
            if existing and (previous_scope := json.loads(existing["review_scope_json"])):
                if review_scope and previous_scope != review_scope:
                    raise FinDataError("The saved case has a different review scope. Open the correct case.")
                review_scope = previous_scope
            created_at = str(existing["created_at"]) if existing else now
            conn.execute(
                """
                INSERT INTO cases (case_id, company_id, case_dir, period, objective, status, created_at, updated_at, review_scope_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(case_id) DO UPDATE SET
                    company_id = excluded.company_id,
                    case_dir = excluded.case_dir,
                    period = excluded.period,
                    objective = excluded.objective,
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    review_scope_json = excluded.review_scope_json;
                """,
                (case_id, company_id, resolved_dir, period, objective, status, created_at, now, json.dumps(review_scope or {})),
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
        retrieval: dict[str, Any] | None = None,
        access_state: str | None = None,
        schema_fingerprint: str = "",
        schema_confirmed: bool = False,
        last_error: str | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        if access_state is not None and access_state not in _VALID_ACCESS_STATES:
            raise FinDataError(f"Invalid access_state '{access_state}'.")
        retrieval_clean = {k: str(v).strip() for k, v in (retrieval or {}).items() if str(v or "").strip()}
        sys_name = retrieval_clean.get("system", "")
        ws_name = retrieval_clean.get("workspace", "")
        loc_name = retrieval_clean.get("source_locator", "")
        fp_norm = str(schema_fingerprint or "").strip()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT registered_at, sha256, retrieval_json, access_state, schema_fingerprint, last_error "
                "FROM sources WHERE company_id = ? AND case_id = ? AND source_id = ?;",
                (company_id, case_id, source_id),
            ).fetchone()
            locator_prior = None
            if sys_name and loc_name:
                locator_prior = conn.execute(
                    """
                    SELECT access_state, schema_fingerprint, last_error FROM sources
                    WHERE company_id = ?
                      AND json_extract(retrieval_json, '$.system') = ?
                      AND COALESCE(json_extract(retrieval_json, '$.workspace'), '') = ?
                      AND json_extract(retrieval_json, '$.source_locator') = ?
                    ORDER BY (access_state != 'authorized') DESC, last_verified_at DESC LIMIT 1;
                    """,
                    (company_id, sys_name, ws_name, loc_name),
                ).fetchone()
            registered_at = str(existing["registered_at"]) if existing else now
            hash_changed = bool(existing and str(existing["sha256"]) != sha256)
            prior_fp = (
                str(existing["schema_fingerprint"]) if existing and existing["schema_fingerprint"]
                else (str(locator_prior["schema_fingerprint"]) if locator_prior and locator_prior["schema_fingerprint"] else "")
            )
            schema_drifted = bool(fp_norm and prior_fp and fp_norm != prior_fp and not schema_confirmed)
            eff_fp = fp_norm or prior_fp
            eff_retrieval_json = (
                json.dumps(retrieval_clean, sort_keys=True, ensure_ascii=False)
                if retrieval_clean
                else (str(existing["retrieval_json"]) if existing else "{}")
            )
            if access_state is not None:
                eff_access = access_state
            elif existing and str(existing["access_state"]) != "authorized":
                eff_access = str(existing["access_state"])
            elif locator_prior and str(locator_prior["access_state"]) != "authorized":
                eff_access = str(locator_prior["access_state"])
            else:
                eff_access = "authorized"
            eff_freshness = freshness_status
            if eff_access == "revoked":
                eff_freshness = "access_revoked"
            elif eff_access == "needs_reauth":
                eff_freshness = "access_needs_reauth"
            elif schema_drifted and eff_freshness == "fresh":
                eff_freshness = "mapping_drift"
            if last_error is not None:
                eff_error = last_error.strip()
            elif eff_access != "authorized":
                eff_error = str(
                    (existing["last_error"] if existing and existing["last_error"] else "")
                    or (locator_prior["last_error"] if locator_prior and locator_prior["last_error"] else "")
                )
            elif schema_drifted:
                eff_error = "Column schema changed since the previous export; confirm mapping before relying on metrics."
            else:
                eff_error = ""
            conn.execute(
                """
                INSERT INTO sources (
                    source_id, company_id, case_id, file_path, sha256,
                    source_owner, independence, period, freshness_status,
                    retrieval_json, access_state, schema_fingerprint, last_error,
                    registered_at, last_verified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, case_id, source_id) DO UPDATE SET
                    file_path = excluded.file_path,
                    sha256 = excluded.sha256,
                    source_owner = excluded.source_owner,
                    independence = excluded.independence,
                    period = excluded.period,
                    freshness_status = excluded.freshness_status,
                    retrieval_json = excluded.retrieval_json,
                    access_state = excluded.access_state,
                    schema_fingerprint = excluded.schema_fingerprint,
                    last_error = excluded.last_error,
                    last_verified_at = excluded.last_verified_at;
                """,
                (
                    source_id, company_id, case_id, str(file_path), sha256,
                    source_owner, independence, period, eff_freshness,
                    eff_retrieval_json, eff_access, eff_fp, eff_error,
                    registered_at, now,
                ),
            )
            if hash_changed or schema_drifted:
                # Invalidate cached check runs in this case that depended on any changed source hash or schema
                conn.execute(
                    "UPDATE check_runs SET status = 'stale_source_changed' WHERE company_id = ? AND case_id = ?;",
                    (company_id, case_id),
                )
            if schema_confirmed and sys_name and loc_name:
                conn.execute(
                    """
                    UPDATE sources SET freshness_status = 'fresh', last_error = '', schema_fingerprint = ?
                    WHERE company_id = ? AND freshness_status = 'mapping_drift'
                      AND json_extract(retrieval_json, '$.system') = ?
                      AND COALESCE(json_extract(retrieval_json, '$.workspace'), '') = ?
                      AND json_extract(retrieval_json, '$.source_locator') = ?;
                    """,
                    (eff_fp, company_id, sys_name, ws_name, loc_name),
                )
        return {
            "source_id": source_id,
            "sha256": sha256,
            "hash_changed": hash_changed,
            "schema_drifted": schema_drifted,
            "access_state": eff_access,
            "freshness_status": eff_freshness,
        }

    def set_source_access(
        self,
        *,
        company_id: str,
        access_state: str,
        case_id: str = "",
        source_id: str = "",
        system: str = "",
        workspace: str = "",
        source_locator: str = "",
        reason: str = "",
    ) -> dict[str, Any]:
        """Update access_state for matching registered source(s), preserving existing snapshots."""
        state = str(access_state or "").strip().lower()
        if state not in _VALID_ACCESS_STATES:
            raise FinDataError(f"Invalid access_state '{access_state}'. Choose from: {', '.join(sorted(_VALID_ACCESS_STATES))}.")
        cid = company_id.strip()
        case_f = case_id.strip()
        src_f = source_id.strip()
        sys_f = system.strip()
        ws_f = workspace.strip()
        loc_f = source_locator.strip()
        if not ((case_f and src_f) or (sys_f and loc_f)):
            raise FinDataError("Specify either (--case-id and --source-id) or (--system and --source-locator).")
        now = _utc_now()
        reason_clean = reason.strip()
        with self._connect() as conn:
            if not conn.execute("SELECT 1 FROM companies WHERE company_id = ?;", (cid,)).fetchone():
                raise FinDataError(f"Unknown company_id '{cid}'.")
            if sys_f and loc_f:
                rows = conn.execute(
                    """
                    SELECT case_id, source_id, freshness_status FROM sources
                    WHERE company_id = ?
                      AND json_extract(retrieval_json, '$.system') = ?
                      AND (? = '' OR COALESCE(json_extract(retrieval_json, '$.workspace'), '') = ?)
                      AND json_extract(retrieval_json, '$.source_locator') = ?;
                    """,
                    (cid, sys_f, ws_f, ws_f, loc_f),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT case_id, source_id, freshness_status FROM sources WHERE company_id = ? AND case_id = ? AND source_id = ?;",
                    (cid, case_f, src_f),
                ).fetchall()
            if not rows:
                raise FinDataError("No registered sources matched that case/source or connected locator.")
            updated: list[dict[str, str]] = []
            for r in rows:
                cur_fresh = str(r["freshness_status"])
                if state == "revoked":
                    new_fresh = "access_revoked"
                elif state == "needs_reauth":
                    new_fresh = "access_needs_reauth"
                elif cur_fresh in {"access_revoked", "access_needs_reauth"}:
                    new_fresh = "fresh"
                else:
                    new_fresh = cur_fresh
                conn.execute(
                    """
                    UPDATE sources SET access_state = ?, freshness_status = ?, last_error = ?, last_verified_at = ?
                    WHERE company_id = ? AND case_id = ? AND source_id = ?;
                    """,
                    (state, new_fresh, reason_clean, now, cid, str(r["case_id"]), str(r["source_id"])),
                )
                updated.append({"case_id": str(r["case_id"]), "source_id": str(r["source_id"]), "freshness_status": new_fresh})
        return {"company_id": cid, "access_state": state, "updated": updated}

    def mark_source_drift(
        self,
        *,
        company_id: str,
        case_id: str,
        source_id: str,
        reason: str = "Export schema changed since the prior verified snapshot.",
    ) -> dict[str, Any]:
        """Flag an existing source row as mapping_drift while preserving its prior snapshot and hash."""
        now = _utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE sources SET freshness_status = 'mapping_drift', last_error = ?, last_verified_at = ?
                WHERE company_id = ? AND case_id = ? AND source_id = ? AND access_state = 'authorized';
                """,
                (reason.strip(), now, company_id, case_id, source_id),
            )
        return {"updated": int(cur.rowcount or 0), "freshness_status": "mapping_drift"}

    def confirmed_column_map_covers(self, company_id: str, headers: list[str]) -> bool:
        """Return True when a user-confirmed column_map in company memory covers the file's headers."""
        if not headers:
            return False
        header_set = set(headers)
        for row in self.get_semantic_mappings(company_id, mapping_kind="column_map", confirmed_only=True):
            cfg = row.get("mapping")
            if not isinstance(cfg, dict):
                continue
            raw_cols = cfg.get("columns")
            cols_cfg: dict[str, Any] = raw_cols if isinstance(raw_cols, dict) else cfg
            mapped = {
                " ".join(str(v).strip().lower().split())
                for v in cols_cfg.values()
                if isinstance(v, str) and v.strip()
            }
            if mapped and mapped <= header_set:
                return True
        return False

    def connected_source_state(
        self,
        *,
        company_id: str,
        system: str,
        workspace: str,
        source_locator: str,
        case_id: str = "",
        source_id: str = "",
    ) -> dict[str, Any] | None:
        """Look up latest registered state for a connected source across cases or within one case."""
        sys_f = system.strip()
        ws_f = workspace.strip()
        loc_f = source_locator.strip()
        with self._connect() as conn:
            row = None
            if sys_f and loc_f:
                row = conn.execute(
                    """
                    SELECT source_id, case_id, file_path, sha256, freshness_status, retrieval_json,
                           access_state, schema_fingerprint, last_error, last_verified_at
                    FROM sources
                    WHERE company_id = ?
                      AND json_extract(retrieval_json, '$.system') = ?
                      AND COALESCE(json_extract(retrieval_json, '$.workspace'), '') = ?
                      AND json_extract(retrieval_json, '$.source_locator') = ?
                    ORDER BY (access_state != 'authorized') DESC, last_verified_at DESC LIMIT 1;
                    """,
                    (company_id, sys_f, ws_f, loc_f),
                ).fetchone()
            if row is None and case_id and source_id:
                row = conn.execute(
                    """
                    SELECT source_id, case_id, file_path, sha256, freshness_status, retrieval_json,
                           access_state, schema_fingerprint, last_error, last_verified_at
                    FROM sources WHERE company_id = ? AND case_id = ? AND source_id = ?;
                    """,
                    (company_id, case_id, source_id),
                ).fetchone()
        if row is None:
            return None
        return {
            "source_id": str(row["source_id"]),
            "case_id": str(row["case_id"]),
            "file_path": str(row["file_path"]),
            "sha256": str(row["sha256"]),
            "freshness_status": str(row["freshness_status"]),
            "retrieval": json.loads(row["retrieval_json"] or "{}"),
            "access_state": str(row["access_state"]),
            "schema_fingerprint": str(row["schema_fingerprint"]),
            "last_error": str(row["last_error"]),
            "last_verified_at": str(row["last_verified_at"]),
        }

    def list_sources(self, company_id: str, *, case_id: str = "") -> list[dict[str, Any]]:
        """List registered sources with provenance, access state, and schema fingerprint."""
        with self._connect() as conn:
            if not conn.execute("SELECT 1 FROM companies WHERE company_id = ?;", (company_id,)).fetchone():
                raise FinDataError(f"Unknown company_id '{company_id}'.")
            rows = conn.execute(
                """
                SELECT source_id, case_id, file_path, sha256, source_owner, independence, period,
                       freshness_status, retrieval_json, access_state, schema_fingerprint, last_error,
                       registered_at, last_verified_at
                FROM sources
                WHERE company_id = ? AND (? = '' OR case_id = ?)
                ORDER BY last_verified_at DESC, source_id;
                """,
                (company_id, case_id, case_id),
            ).fetchall()
        return [
            {
                "source_id": str(r["source_id"]),
                "case_id": str(r["case_id"]),
                "file_path": str(r["file_path"]),
                "sha256": str(r["sha256"]),
                "source_owner": str(r["source_owner"]),
                "independence": str(r["independence"]),
                "period": str(r["period"]),
                "freshness_status": str(r["freshness_status"]),
                "retrieval": json.loads(r["retrieval_json"] or "{}"),
                "access_state": str(r["access_state"]),
                "schema_fingerprint": str(r["schema_fingerprint"]),
                "last_error": str(r["last_error"]),
                "registered_at": str(r["registered_at"]),
                "last_verified_at": str(r["last_verified_at"]),
            }
            for r in rows
        ]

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

    def company_defaults(self, company_id: str) -> dict[str, str]:
        with self._connect() as conn:
            row = conn.execute("SELECT name, default_currency FROM companies WHERE company_id=?", (company_id,)).fetchone()
        # A company saved before its currency was known has none to offer.
        return {**dict(row), "default_currency": "" if row["default_currency"] == "UNSPECIFIED" else row["default_currency"]} if row else {}

    def company_names(self) -> dict[str, str]:
        with self._connect() as conn:
            return {row["company_id"]: row["name"] for row in conn.execute("SELECT company_id, name FROM companies")}

    def saved_case(self, case_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT company_id, case_dir, review_scope_json FROM cases WHERE case_id=?", (case_id,)).fetchone()
        return {"company_id": row["company_id"], "case_dir": row["case_dir"], "scope": json.loads(row["review_scope_json"])} if row else None

    def move_case(self, company_id: str, case_id: str, case_dir: Path) -> None:
        """Record the new folder of a case after its workspace was moved. Nothing else about the case changes."""
        with self._connect() as conn:
            conn.execute("UPDATE cases SET case_dir=? WHERE company_id=? AND case_id=?", (str(case_dir.resolve()), company_id, case_id))

    def legacy_finding_keys(self, company_id: str, case_id: str) -> tuple[set[str], set[str]]:
        """Retain existing references only for their original case. New finding IDs are case-local."""
        with self._connect() as conn:
            decisions = {r[0] for r in conn.execute(
                "SELECT decision_id FROM decisions WHERE company_id=? AND case_id=? AND decision_id LIKE 'DEC-%'",
                (company_id, case_id))}
            issues = {r[0] for r in conn.execute(
                "SELECT issue_key FROM issues_continuity WHERE company_id=? AND last_case_id=?", (company_id, case_id))}
        return decisions, issues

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

    @staticmethod
    def _resource_scope(case_id: str, scope: dict[str, str]) -> str:
        # A standalone case must never inherit another entity's private directory.
        return stable_hash({k: v for k, v in scope.items() if k != "period"}
                           if scope.get("entity_id") else {"case_id": case_id})

    def save_resource(self, company: str, case_id: str, scope: dict[str, str], key: str,
                      details: dict[str, str], *, expected: int, retire: bool) -> int:
        identity = (company, self._resource_scope(case_id, scope), key)
        payload = json.dumps(details, sort_keys=True, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            saved = conn.execute("SELECT review_scope_json FROM cases WHERE company_id=? AND case_id=?",
                                 (company, case_id)).fetchone()
            if not saved or json.loads(saved[0]) != scope:
                raise FinDataError("Use the registered company and case scope for this directory.")
            prior = conn.execute("""SELECT revision, retired, details, case_id FROM resource_directory
                WHERE company_id=? AND scope_key=? AND resource_key=? ORDER BY revision DESC LIMIT 1""",
                                 identity).fetchone()
            revision = prior["revision"] if prior else 0
            if prior and prior["case_id"] == case_id and prior["details"] == payload and prior["retired"] == retire:
                return revision
            if expected != revision or (retire and (not prior or prior["retired"])):
                raise FinDataError("Check the current resource and supply its latest revision before changing it.")
            conn.execute("""INSERT INTO resource_directory
                (company_id, scope_key, resource_key, revision, case_id, recorded_at, retired, details)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                         (*identity, revision + 1, case_id, _utc_now(), retire, payload))
            return revision + 1

    def resources(self, company: str, case_id: str, scope: dict[str, str], *, key: str = "",
                  search: str = "", history: bool = False, limit: int = 5, offset: int = 0) -> list[dict[str, Any]]:
        if not 1 <= limit <= 100 or offset < 0 or (history and not key):
            raise FinDataError("Choose 1–100 resources, a nonnegative offset and a key for history.")
        # Rank before filtering so a retired or replaced location cannot return as a current match.
        with self._connect() as conn:
            saved = conn.execute("SELECT review_scope_json FROM cases WHERE company_id=? AND case_id=?",
                                 (company, case_id)).fetchone()
            if not saved or json.loads(saved[0]) != scope:
                raise FinDataError("The registered company or scope changed. Reopen the case.")
            rows = conn.execute("""
                WITH ranked AS (
                    SELECT *, ROW_NUMBER() OVER (PARTITION BY resource_key ORDER BY revision DESC) AS position
                    FROM resource_directory WHERE company_id=? AND scope_key=? AND (?='' OR resource_key=?)
                )
                SELECT resource_key AS key, revision, case_id, recorded_at, retired, details, position,
                       COUNT(*) OVER () AS total
                FROM ranked WHERE (? OR (position=1 AND retired=0))
                  AND (?='' OR instr(search_text(resource_key || ' ' || details), search_text(?))>0)
                ORDER BY CASE WHEN ? THEN revision END DESC, recorded_at DESC, resource_key LIMIT ? OFFSET ?
            """, (company, self._resource_scope(case_id, scope), key, key, history, search, search, history, limit, offset))
            return [{**dict(row), "retired": bool(row["retired"]), "details": json.loads(row["details"])}
                    for row in rows]

    def resource_summary(self, company: str, case_id: str, scope: dict[str, str]) -> dict[str, Any]:
        rows = self.resources(company, case_id, scope, limit=3)
        return {"count": rows[0]["total"] if rows else 0,
                "examples": [{"key": row["key"], "title": row["details"]["title"]} for row in rows],
                "lookup": "finance_resources.py find --case-dir <case> --search <term>"}

    def remember(self, company: str, case_id: str, scope: dict[str, str], topic: str,
                 event: dict[str, Any], *, expected: int | None = None) -> int:
        """Append one revision. Case refreshes and retried owner decisions must be idempotent."""
        scope_key = stable_hash({k: v for k, v in scope.items() if k != "period"})
        key = (company, scope_key, topic)
        payload = json.dumps(event, sort_keys=True, ensure_ascii=False)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            case = conn.execute("SELECT review_scope_json FROM cases WHERE company_id=? AND case_id=?",
                                (company, case_id)).fetchone()
            if not case or json.loads(case[0]) != scope:
                raise FinDataError("History must match the registered company and case scope.")
            prior = conn.execute("""SELECT revision, event_json, case_id FROM finance_history
                WHERE company_id=? AND scope_key=? AND topic=? ORDER BY revision DESC LIMIT 1""", key).fetchone()
            version = int(prior[0]) if prior else 0
            if prior and prior[1] == payload and prior[2] == case_id:
                return version
            if expected is not None and expected != version:
                raise FinDataError("The topic changed. Review the latest revision before recording this decision.")
            conn.execute("""INSERT INTO finance_history
                (company_id, scope_key, topic, revision, case_id, period, event_json, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (*key, version + 1, case_id, scope["period"], payload, _utc_now()))
            return version + 1

    def recall(self, company: str, scope: dict[str, str], *, topic: str = "", search: str = "",
               limit: int = 10, offset: int = 0) -> list[dict[str, Any]]:
        """Retrieve prior scoped revisions, including declined recommendations and closed items."""
        if not 1 <= limit <= 100 or offset < 0:
            raise FinDataError("Choose 1–100 records and a nonnegative offset.")
        scope_key = stable_hash({k: v for k, v in scope.items() if k != "period"})
        with self._connect() as conn:
            rows = conn.execute("""
                WITH matched AS (
                    SELECT topic, revision, period, case_id, recorded_at, event_json, rowid AS sequence,
                           ROW_NUMBER() OVER (PARTITION BY topic ORDER BY revision DESC) AS position
                    FROM finance_history
                    WHERE company_id=? AND scope_key=? AND period<=? AND (?='' OR topic=?)
                      AND (?='' OR instr(search_text(topic || ' ' || event_json), search_text(?)) > 0))
                SELECT matched.*, (SELECT c.case_dir FROM cases c WHERE c.company_id=? AND c.case_id=matched.case_id) AS origin
                FROM matched WHERE ?!='' OR ?!='' OR position=1
                ORDER BY sequence DESC LIMIT ? OFFSET ?
            """, (company, scope_key, scope["period"], topic, topic, search, search, company, topic, search, limit, offset)).fetchall()
        return [{"topic": r["topic"], "revision": r["revision"], "case_id": r["case_id"], "period": r["period"],
                 "recorded_at": r["recorded_at"], "event": event,
                 **({"document_case": r["origin"]} if event.get("document") else {})}
                for r in rows for event in [json.loads(r["event_json"])]]

    def latest_topics(self, company: str, scope: dict[str, str], topics: list[str]) -> dict[str, dict[str, Any]]:
        """One indexed lookup per requested topic in one read snapshot, including only visible revisions."""
        if not topics:
            return {}
        scope_key = stable_hash({k: v for k, v in scope.items() if k != "period"})
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT topic, period, revision, event_json FROM finance_history WHERE rowid IN (
                    SELECT (SELECT h.rowid FROM finance_history h
                            WHERE h.company_id=? AND h.scope_key=? AND h.topic=wanted.value AND h.period<=?
                            ORDER BY h.revision DESC LIMIT 1)
                    FROM json_each(?) wanted)
            """, (company, scope_key, scope["period"], json.dumps(topics))).fetchall()
        result = {}
        for row in rows:
            try:
                event = json.loads(row["event_json"])
            except (ValueError, TypeError):
                event = None  # Caller must distinguish a damaged revision from a missing topic.
            result[row["topic"]] = {"period": row["period"], "revision": row["revision"], "event": event}
        return result

    def related_history(self, company: str, scope: dict[str, str], topic: str, limit: int) -> list[dict[str, Any]]:
        """Find other topics referencing identical evidence bytes within this legal and time scope."""
        if not topic or not 1 <= limit <= 100:
            raise FinDataError("Specify one topic and a limit between 1 and 100.")
        scope_key = stable_hash({k: v for k, v in scope.items() if k != "period"})
        with self._connect() as conn:
            rows = conn.execute("""
                WITH original AS (
                    SELECT h.case_id, h.revision, e.value AS evidence,
                           ROW_NUMBER() OVER (PARTITION BY json_extract(e.value,'$.sha256')
                                              ORDER BY h.revision DESC) AS n
                    FROM finance_history h, json_each(h.event_json, '$.evidence') e
                    WHERE h.company_id=:company AND h.scope_key=:scope AND h.period<=:period AND h.topic=:topic
                          AND length(json_extract(e.value,'$.sha256'))=64
                ), candidates AS (
                    SELECT h.topic, h.revision, h.case_id, h.period, e.value AS evidence,
                           a.revision AS from_revision, a.case_id AS from_case, a.evidence AS from_evidence,
                           ROW_NUMBER() OVER (PARTITION BY h.topic ORDER BY h.revision DESC, a.revision DESC,
                                              e.key) AS position
                    FROM finance_history h, json_each(h.event_json,'$.evidence') e
                    JOIN original a ON a.n=1 AND json_extract(a.evidence,'$.sha256')=json_extract(e.value,'$.sha256')
                    WHERE h.company_id=:company AND h.scope_key=:scope AND h.period<=:period AND h.topic!=:topic
                )
                SELECT * FROM candidates WHERE position=1 ORDER BY period DESC, topic LIMIT :count
            """, {"company": company, "scope": scope_key, "period": scope["period"],
                  "topic": topic, "count": limit}).fetchall()
        return [{**dict(r), "evidence": json.loads(r["evidence"]), "from_evidence": json.loads(r["from_evidence"])}
                for r in rows]

    def historical_controls(self, company: str, scope: dict[str, str], search: str,
                            limit: int, offset: int) -> list[dict[str, Any]]:
        """Include scoped pre-migration notes without treating them as accepted rules."""
        with self._connect() as conn:
            rows = conn.execute("""
                WITH records AS (
                    SELECT g.*, COALESCE(NULLIF(g.review_scope_json, '{}'), c.review_scope_json) AS scope
                    FROM control_gaps g JOIN cases c ON g.case_id=c.case_id AND g.company_id=c.company_id
                    WHERE g.company_id=?)
                SELECT case_id, gap_id, process_name, gap_type, remediation_status, applicable_control,
                       compensating_control, sop_notes, json_extract(scope, '$.period') AS period
                FROM records WHERE json_extract(scope, '$.entity_id')=? AND json_extract(scope, '$.currency')=?
                  AND json_extract(scope, '$.jurisdiction')=? AND json_extract(scope, '$.registration_id') IS ?
                  AND json_extract(scope, '$.period')<=?
                  AND instr(search_text(process_name || ' ' || gap_id || ' ' || applicable_control || ' ' ||
                                        compensating_control || ' ' || sop_notes), search_text(?))>0
                ORDER BY period DESC, gap_id LIMIT ? OFFSET ?
            """, (company, scope["entity_id"], scope["currency"], scope["jurisdiction"],
                  scope.get("registration_id"), scope["period"], search, limit, offset))
            return [dict(r) for r in rows]

    def topic_summary(self, company: str, scope: dict[str, str]) -> list[dict[str, Any]]:
        return [{**{k: row[k] for k in ("topic", "revision", "period")},
                 "kind": row["event"]["kind"], "summary": row["event"]["text"][:180]}
                for row in self.recall(company, scope, limit=5)]

    def applicable_history(self, company: str, scope: dict[str, str], topic: str, as_of: str) -> dict[str, Any] | None:
        scope_key = stable_hash({k: v for k, v in scope.items() if k != "period"})
        with self._connect() as conn:
            row = conn.execute("""
                SELECT revision, event_json, case_id FROM finance_history
                WHERE company_id=? AND scope_key=? AND topic=? AND period<=?
                  AND json_extract(event_json, '$.kind') IN ('accepted', 'withdrawn')
                  AND json_extract(event_json, '$.approval_ref') IS NOT NULL
                  AND json_extract(event_json, '$.effective')<=?
                ORDER BY json_extract(event_json, '$.effective') DESC, revision DESC LIMIT 1
            """, (company, scope_key, topic, scope["period"], as_of)).fetchone()
        if row is None:
            return None
        return {"revision": row["revision"], "case_id": row["case_id"], "event": json.loads(row["event_json"])}

    def upsert_control_gap(
        self,
        *,
        company_id: str,
        gap_id: str,
        case_id: str,
        process_name: str,
        gap_type: str,
        applicable_control: str,
        compensating_control: str | None = None,
        remediation_status: str | None = None,
        sop_notes: str | None = None,
        observation_hash: str = "",
        review_scope: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        gt = str(gap_type or "").strip()
        if gt not in CONTROL_GAP_TYPES:
            raise FinDataError(f"Invalid gap_type '{gap_type}'.")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO control_gaps (
                    gap_id, company_id, case_id, process_name, gap_type,
                    applicable_control, compensating_control, remediation_status, sop_notes, updated_at, review_scope_json, observation_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, gap_id) DO UPDATE SET
                    case_id = excluded.case_id,
                    process_name = excluded.process_name,
                    gap_type = excluded.gap_type,
                    applicable_control = excluded.applicable_control,
                    compensating_control = COALESCE(?, control_gaps.compensating_control),
                    remediation_status = CASE WHEN ? IS NOT NULL THEN excluded.remediation_status
                        WHEN control_gaps.observation_hash != '' AND excluded.observation_hash != ''
                             AND control_gaps.observation_hash != excluded.observation_hash THEN 'open'
                        ELSE control_gaps.remediation_status END,
                    sop_notes = COALESCE(?, control_gaps.sop_notes),
                    observation_hash = COALESCE(NULLIF(excluded.observation_hash, ''), control_gaps.observation_hash),
                    updated_at = excluded.updated_at,
                    review_scope_json = COALESCE(?, control_gaps.review_scope_json);
                """,
                (
                    gap_id, company_id, case_id, process_name, gt,
                    applicable_control, compensating_control or "", remediation_status or "open", sop_notes or "",
                    now, json.dumps(review_scope or {}), observation_hash,
                    compensating_control, remediation_status, sop_notes, json.dumps(review_scope) if review_scope else None,
                ),
            )
            remediation_status = conn.execute("SELECT remediation_status FROM control_gaps WHERE company_id=? AND gap_id=?",
                                              (company_id, gap_id)).fetchone()[0]
            if remediation_status != "open" or gt == "evidence_incomplete":
                conn.execute("UPDATE decisions SET status='superseded' WHERE company_id=? AND case_id=? AND decision_id=? AND status='open'",
                             (company_id, case_id, f"DEC-{gap_id}"))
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
        task: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO information_needs (
                    need_id, company_id, case_id, question, why_it_matters,
                    smallest_input, priority, status, answer_text, updated_at, task_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, need_id) DO UPDATE SET
                    case_id = excluded.case_id,
                    question = excluded.question,
                    why_it_matters = excluded.why_it_matters,
                    smallest_input = excluded.smallest_input,
                    priority = excluded.priority,
                    status = excluded.status,
                    answer_text = excluded.answer_text,
                    task_json = excluded.task_json,
                    updated_at = excluded.updated_at;
                """,
                (need_id, company_id, case_id, question, why_it_matters, smallest_input, int(priority), status, answer_text, now,
                 json.dumps(task or {})),
            )
        return {"need_id": need_id, "priority": int(priority), "status": status}

    def sync_case_task_need(
        self, *, company_id: str, case_id: str, task_id: str, title: str, status: str, blocker: str = "",
        task: dict[str, Any] | None = None,
    ) -> None:
        """Keep the inbox request aligned with its durable case task."""
        with self._connect() as conn:
            self._project_need(conn, company_id, case_id, task_id, title, status, blocker, task or {})

    def projected_tasks(self, company: str) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        with self._connect() as conn:
            for row in conn.execute("""SELECT case_id, need_id, question, smallest_input, task_json
                FROM information_needs WHERE company_id=? AND status='open' AND why_it_matters=?""",
                                    (company, "Needed to complete open investigation task.")):
                task = json.loads(row["task_json"])
                if "ready" in task:
                    cid = row["case_id"]
                    key = row["need_id"].removeprefix(f"case-task:{cid}:")
                    result.setdefault(cid, {})[key] = (row["question"], row["smallest_input"], task)
        return result

    def sync_taskboard(self, company: str, case: str, board: list[dict[str, Any]], *, directory: Path) -> None:
        """Publish the prerequisite and all affected dependents in one SQLite transaction."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            saved = conn.execute("SELECT case_dir FROM cases WHERE company_id=? AND case_id=?", (company, case)).fetchone()
            if not saved or Path(saved["case_dir"]) != directory:
                raise FinDataError("Recover the registered company case before projecting its tasks.")
            for item in board:
                self._project_need(conn, company, case, **item)

    @staticmethod
    def _project_need(conn: sqlite3.Connection, company_id: str, case_id: str, task_id: str, title: str,
                      status: str, blocker: str, task: dict[str, Any]) -> None:
        reason = "Needed to complete open investigation task."
        if task_id:
            legacy = conn.execute(
                "SELECT need_id FROM information_needs "
                "WHERE company_id = ? AND case_id = ? AND need_id = ? AND why_it_matters = ?;",
                (company_id, case_id, task_id, reason),
            ).fetchone()
            need_id = legacy["need_id"] if legacy else f"case-task:{case_id}:{task_id}"
            if status == "done":
                conn.execute(
                    "UPDATE information_needs SET status = 'resolved', updated_at = ? "
                    "WHERE company_id = ? AND case_id = ? AND need_id = ? AND status = 'open';",
                    (_utc_now(), company_id, case_id, need_id),
                )
                return

        else:
            raise FinDataError("A case task needs an identifier.")
        conn.execute("""
            INSERT INTO information_needs (need_id, company_id, case_id, question, why_it_matters,
                smallest_input, priority, status, answer_text, updated_at, task_json)
            VALUES (?, ?, ?, ?, ?, ?, 1, 'open', '', ?, ?)
            ON CONFLICT(company_id,need_id) DO UPDATE SET question=excluded.question,
                smallest_input=excluded.smallest_input, status='open', answer_text='',
                updated_at=excluded.updated_at, task_json=excluded.task_json
            WHERE information_needs.case_id=excluded.case_id AND
                (information_needs.question!=excluded.question OR information_needs.status!='open'
                 OR information_needs.smallest_input!=excluded.smallest_input
                 OR information_needs.task_json!=excluded.task_json)
            """, (need_id, company_id, case_id, title, reason, blocker or title, _utc_now(), json.dumps(task)))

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
        review_scope: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        tier = str(confidence_tier or "").strip().lower()
        auth = str(authority_level or "recommend").strip().lower()
        if tier not in _VALID_TRUST_STATUS:
            raise FinDataError(f"Invalid confidence_tier '{confidence_tier}'.")
        if auth not in _VALID_AUTHORITY:
            raise FinDataError(f"Invalid authority_level '{authority_level}'.")
        now = _utc_now()
        with self._connect() as conn:
            if decision_id.startswith("FUP-"):
                raise FinDataError("Use the scoped finance decision workflow for follow-ups.")
            conn.execute(
                """
                INSERT INTO decisions (
                    decision_id, company_id, case_id, title, impact_amount, currency,
                    confidence_tier, recommended_action, authority_level, status, citations_json, updated_at, review_scope_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, decision_id) DO UPDATE SET
                    case_id = excluded.case_id,
                    title = excluded.title,
                    impact_amount = excluded.impact_amount,
                    currency = excluded.currency,
                    confidence_tier = excluded.confidence_tier,
                    recommended_action = excluded.recommended_action,
                    authority_level = excluded.authority_level,
                    status = CASE WHEN decisions.status='closed' AND excluded.status='open'
                        AND decisions.title=excluded.title AND decisions.impact_amount IS excluded.impact_amount
                        AND decisions.currency=excluded.currency AND decisions.confidence_tier=excluded.confidence_tier
                        AND decisions.recommended_action=excluded.recommended_action
                        AND decisions.citations_json=excluded.citations_json THEN 'closed' ELSE excluded.status END,
                    citations_json = excluded.citations_json,
                    updated_at = excluded.updated_at,
                    review_scope_json = excluded.review_scope_json;
                """,
                (
                    decision_id, company_id, case_id, title, impact_amount, currency,
                    tier, recommended_action, auth, status, json.dumps(citations or []), now, json.dumps(review_scope or {}),
                ),
            )
        return {"decision_id": decision_id, "title": title, "confidence_tier": tier, "authority_level": auth}

    def supersede_unanswered_decision(self, company_id: str, decision_id: str) -> None:
        """Take a finding's own review item off the open list when a later run left the finding out. An item the owner answered is not touched."""
        with self._connect() as conn:
            conn.execute("""UPDATE decisions SET status='superseded' WHERE company_id=? AND decision_id=? AND status='open' AND followup_owner=''
                            AND NOT EXISTS (SELECT 1 FROM decision_outcomes o WHERE o.company_id=decisions.company_id AND o.decision_id=decisions.decision_id)""",
                         (company_id, decision_id))

    def propose_finance_followup(
        self, *, company_id: str, case_id: str, scope: dict[str, str], key: str, title: str,
        action: str, owner: str, due: str, citations: list[dict[str, Any]], confidence: str, carry_open: bool,
        goal_id: str = "",
    ) -> str:
        decision_id = "FUP-" + stable_hash([company_id, scope, key])[:24]
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            if goal_id and not conn.execute(
                "SELECT 1 FROM goals WHERE company_id=? AND goal_id=? AND status='active'", (company_id, goal_id)
            ).fetchone():
                raise FinDataError("Choose an active goal for this company or omit the link.")
            if not carry_open:
                # A business question can have multiple answers. A retry must match the actual proposal.
                def proposal_id(source_case: str, label: str, step: str, responsible: str, deadline: str,
                                goal: str, sources: list[dict[str, Any]]) -> str:
                    return "FUP-" + stable_hash([company_id, scope, key, source_case, label, step, responsible,
                                                  deadline, goal, sorted(stable_hash(c) for c in sources)])[:24]

                decision_id = proposal_id(case_id, title, action, owner, due, goal_id, citations)
                for row in conn.execute("""SELECT * FROM decisions WHERE company_id=? AND case_id=?
                                            AND followup_key=?""", (company_id, case_id, key)):
                    if json.loads(row["review_scope_json"]) == scope and decision_id == proposal_id(
                        case_id, row["title"], row["recommended_action"], row["followup_owner"], row["followup_due"],
                        row["followup_goal_id"], json.loads(row["citations_json"])
                    ):
                        return str(row["decision_id"])
            if carry_open:
                carried = conn.execute(
                    """SELECT d.decision_id FROM decisions AS d
                       WHERE d.company_id = ? AND d.followup_key = ?
                         AND json_extract(d.review_scope_json, '$.entity_id') = ?
                         AND json_extract(d.review_scope_json, '$.currency') = ?
                         AND json_extract(d.review_scope_json, '$.jurisdiction') = ?
                         AND json_extract(d.review_scope_json, '$.registration_id') IS ?
                         AND json_extract(d.review_scope_json, '$.period') < ?
                         AND COALESCE((SELECT o.user_decision FROM decision_outcomes AS o
                                       WHERE o.company_id = d.company_id AND o.decision_id = d.decision_id
                                         AND json_extract(o.followup_review_json, '$.period') < ?
                                       ORDER BY o.rowid DESC LIMIT 1), 'proposed') IN ('proposed', 'accepted')
                       ORDER BY json_extract(d.review_scope_json, '$.period') DESC LIMIT 1;""",
                    (company_id, key, scope["entity_id"], scope["currency"], scope["jurisdiction"],
                     scope.get("registration_id"), scope["period"], scope["period"]),
                ).fetchone()
                if carried:
                    return str(carried["decision_id"])
            conn.execute(
                """INSERT INTO decisions (decision_id, company_id, case_id, title, currency, confidence_tier,
                     recommended_action, authority_level, status, citations_json, updated_at, review_scope_json,
                     followup_owner, followup_due, followup_key, followup_goal_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'recommend', 'open', ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (company_id, decision_id) DO NOTHING;""",
                (decision_id, company_id, case_id, title, scope["currency"], confidence, action,
                 json.dumps(citations), _utc_now(), json.dumps(scope), owner, due, key, goal_id),
            )
        return decision_id

    def record_finance_followup(
        self, *, company_id: str, case_id: str, scope: dict[str, str], decision_id: str,
        approval_ref: str, status: str, note: str, evidence: list[dict[str, Any]],
        benefit: dict[str, str] | None = None, approved_at: str = "",
    ) -> dict[str, str]:
        if status not in {"accepted", "rejected", "completed", "reversed"} or not approval_ref or not note:
            raise FinDataError("Supply a recorded user decision and a description of the update.")
        if status in {"completed", "reversed"} and not evidence:
            raise FinDataError("An observed outcome and registered evidence are required to complete or reverse a decision.")
        event_id = "FUE-" + stable_hash([company_id, case_id, approval_ref])[:24]
        result = {"event_id": event_id, "decision_id": decision_id, "status": status}
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            item = conn.execute(
                "SELECT review_scope_json, followup_key FROM decisions WHERE company_id = ? AND decision_id = ? AND followup_owner != '';",
                (company_id, decision_id),
            ).fetchone()
            if not item:
                raise FinDataError("No such finance decision in this company.")
            origin = json.loads(item["review_scope_json"])
            if (any(origin.get(key) != scope.get(key) for key in ("entity_id", "currency", "jurisdiction", "registration_id"))
                    or origin["period"] > scope["period"]):
                raise FinDataError("Match the decision's entity, currency, jurisdiction and registration on or after its month.")
            review: dict[str, Any] = {"case_id": case_id, "period": scope["period"], "approval_ref": approval_ref, "evidence": evidence}
            ledger_entry: tuple[str, str, str, str] | None = None
            if benefit is not None:
                if (status != "completed" or set(benefit) != {"event_ref", "category", "amount", "currency", "evidence_id"}
                        or not all(isinstance(v, str) and v.strip() and v.isprintable() and len(v) <= 200 for v in benefit.values())
                        or benefit["category"] not in {"actual_realized", "verified_prevented"}
                        or benefit["currency"] != scope["currency"]
                        or not any(e.get("evidence_id") == benefit["evidence_id"] and e.get("sha256") and e.get("source_file")
                                   for e in evidence)):
                    raise FinDataError("A realized or prevented benefit needs a completed decision, scoped currency and linked proof.")
                require_amount_currency(benefit["amount"], scope["currency"], "Benefit")
                amount = parse_decimal(benefit["amount"], "benefit amount")
                if (not amount.is_finite() or amount <= 0 or amount.adjusted() > 20
                        or amount != quantize_money(amount, scope["currency"])):
                    raise FinDataError("Use a positive benefit in the currency's exact minor units.")
                review["benefit"] = benefit
                # An economic event can recur in reports across months and departments.
                ref = " ".join(benefit["event_ref"].casefold().split())
                ledger_entry = ("FVL-" + stable_hash([scope["entity_id"], ref]), str(amount),
                                benefit["category"], benefit["event_ref"])
            existing = conn.execute(
                """SELECT decision_id, user_decision, observed_outcome, followup_review_json
                   FROM decision_outcomes WHERE company_id = ? AND outcome_id = ?;""",
                (company_id, event_id),
            ).fetchone()
            if existing:
                if tuple(existing) != (decision_id, status, note, json.dumps(review)):
                    raise FinDataError("This approval reference has already recorded a different update.")
                return result
            if ledger_entry is not None and conn.execute(
                "SELECT 1 FROM value_ledger WHERE company_id=? AND entry_id=?", (company_id, ledger_entry[0])
            ).fetchone():
                raise FinDataError("This benefit event is already recorded. Reconcile it before claiming further value.")
            if status not in {"rejected", "reversed"} and item["followup_key"].startswith("review/"):
                others = conn.execute("""SELECT review_scope_json FROM decisions WHERE company_id=?
                    AND followup_key=? AND decision_id!=? AND status='open'""",
                                      (company_id, item["followup_key"], decision_id))
                if any(all(other.get(k) == scope.get(k) for k in ("entity_id", "currency", "jurisdiction", "registration_id"))
                       and other["period"] <= scope["period"] for other in (json.loads(row[0]) for row in others)):
                    raise FinDataError("Compare the competing options and record the owner's disposition of the other open options first.")
            latest = conn.execute(
                """SELECT user_decision, recorded_at, followup_review_json FROM decision_outcomes
                   WHERE company_id = ? AND decision_id = ? AND followup_review_json != '{}' ORDER BY rowid DESC LIMIT 1;""",
                (company_id, decision_id),
            ).fetchone()
            if latest:
                previous = latest["user_decision"]
                if json.loads(latest["followup_review_json"])["period"] > scope["period"]:
                    raise FinDataError("Use a review case on or after the last recorded update.")
                if status == "reversed":
                    old = json.loads(latest["followup_review_json"])
                    if previous != "completed" or not old.get("benefit"):
                        raise FinDataError("Only a completed benefit can be reversed.")
                    previous_hashes = {e["sha256"] for e in old["evidence"]}
                    if not any(e.get("sha256") and e["sha256"] not in previous_hashes for e in evidence):
                        raise FinDataError("Register the new evidence showing the reversal.")
                elif previous == "rejected" and status == "accepted":
                    # An owner may say no and later yes. A yes given before the no must not undo it.
                    old = json.loads(latest["followup_review_json"])
                    numbers = [re.fullmatch(r"INP-(\d+)", ref) for ref in (old["approval_ref"], approval_ref)]
                    if old["case_id"] == case_id and numbers[0] and numbers[1]:
                        later = int(numbers[1][1]) > int(numbers[0][1])
                    else:
                        later = bool(approved_at) and approved_at >= latest["recorded_at"]
                    if not later:
                        raise FinDataError("The owner declined this after that approval. Record their later yes as a new approval.")
                elif previous != "accepted" or status == "accepted":
                    raise FinDataError(f"Cannot move a {previous} decision to {status}.")
            elif status in {"completed", "reversed"}:
                raise FinDataError("Record user acceptance before completing this decision.")
            now = _utc_now()
            conn.execute(
                """INSERT INTO decision_outcomes (outcome_id, company_id, decision_id, user_decision,
                     observed_outcome, recorded_at, followup_review_json) VALUES (?, ?, ?, ?, ?, ?, ?);""",
                (event_id, company_id, decision_id, status, note, now, json.dumps(review)),
            )
            conn.execute("UPDATE decisions SET status = ?, updated_at = ? WHERE company_id = ? AND decision_id = ?;",
                         ("open" if status == "accepted" else "closed", now, company_id, decision_id))
            if ledger_entry is not None:
                value_id, recorded_amount, category, event_ref = ledger_entry
                conn.execute("""INSERT INTO value_ledger(entry_id,company_id,case_id,decision_id,value_category,
                    amount,currency,description,evidence_locator,recorded_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (value_id, company_id, case_id, decision_id, category, recorded_amount, scope["currency"],
                     note, json.dumps({"event_ref": event_ref, "evidence": evidence, "scope": scope}), now))
        return result

    def latest_resolution(self, company_id: str, scope: dict[str, str]) -> dict[str, Any] | None:
        """Latest recorded disposition across the selected entity. Never infer recovery from task status."""
        with self._connect() as conn:
            row = conn.execute("""
                SELECT o.decision_id, o.user_decision, o.observed_outcome, o.followup_review_json, o.recorded_at
                FROM decision_outcomes o JOIN decisions d
                  ON d.company_id=o.company_id AND d.decision_id=o.decision_id
                WHERE o.company_id=? AND o.user_decision IN ('completed','reversed','rejected')
                  AND NOT EXISTS (SELECT 1 FROM decision_outcomes n WHERE n.company_id=o.company_id AND n.decision_id=o.decision_id
                                  AND n.rowid>o.rowid AND n.user_decision='accepted' AND json_extract(n.followup_review_json,'$.period') <= ?)
                  AND json_extract(o.followup_review_json,'$.period') <= ?
                  AND json_extract(d.review_scope_json,'$.entity_id')=?
                  AND json_extract(d.review_scope_json,'$.currency')=?
                  AND json_extract(d.review_scope_json,'$.jurisdiction')=?
                  AND json_extract(d.review_scope_json,'$.registration_id') IS ?
                ORDER BY o.rowid DESC LIMIT 1
                """, (company_id, scope["period"], scope["period"], scope["entity_id"], scope["currency"], scope["jurisdiction"],
                      scope.get("registration_id"))).fetchone()
        if not row:
            return None
        review = json.loads(row["followup_review_json"])
        return {"id": row["decision_id"], "case_id": review["case_id"], "status": row["user_decision"],
                "at": row["recorded_at"], "note": row["observed_outcome"][:240],
                "evidence": [item["evidence_id"] for item in review["evidence"][:3]]}

    def finance_followups(self, company_id: str, scope: dict[str, str], as_of: str, *,
                          live: bool = False, related_to: str = "") -> list[dict[str, Any]]:
        """Historical reports stop at the case month. Execution must see later changes and competing views."""
        with self._connect() as conn:
            if related_to:
                conn.execute("BEGIN")
            rows = conn.execute(
                """SELECT d.decision_id, d.case_id, d.title, d.recommended_action, d.followup_owner, d.followup_due, d.followup_key,
                          d.citations_json, d.review_scope_json, d.confidence_tier, d.followup_goal_id, o.user_decision, o.observed_outcome,
                          o.followup_review_json AS outcome_review
                   FROM decisions AS d LEFT JOIN decision_outcomes AS o ON o.rowid = (
                       SELECT e.rowid FROM decision_outcomes AS e
                       WHERE e.company_id = d.company_id AND e.decision_id = d.decision_id
                         AND (? OR json_extract(e.followup_review_json, '$.period') <= ?) ORDER BY e.rowid DESC LIMIT 1)
                   WHERE d.company_id = ? AND d.followup_owner != ''
                     AND json_extract(d.review_scope_json, '$.entity_id') = ?
                     AND json_extract(d.review_scope_json, '$.currency') = ?
                     AND json_extract(d.review_scope_json, '$.jurisdiction') = ?
                     AND json_extract(d.review_scope_json, '$.registration_id') IS ?
                     AND (?='' OR d.followup_key=(SELECT origin.followup_key FROM decisions origin
                          WHERE origin.company_id=d.company_id AND origin.decision_id=?))
                     AND ((? AND (d.status='open' OR ?!='')) OR (NOT ? AND json_extract(d.review_scope_json, '$.period') <= ?))
                   ORDER BY d.followup_due, d.decision_id;""",
                (live, scope["period"], company_id, scope["entity_id"], scope["currency"], scope["jurisdiction"],
                 scope.get("registration_id"), related_to, related_to, live, related_to, live, scope["period"]),
            ).fetchall()
            history = []
            if related_to:
                ids = [r["decision_id"] for r in rows]
                history = conn.execute("""SELECT decision_id, user_decision, observed_outcome, followup_review_json
                    FROM decision_outcomes WHERE company_id=? AND decision_id IN (SELECT value FROM json_each(?))
                    AND followup_review_json != '{}' AND (? OR json_extract(followup_review_json,'$.period') <= ?)
                    ORDER BY rowid""", (company_id, json.dumps(ids), live, scope["period"])).fetchall()
        items = []
        for row in rows:
            status = row["user_decision"] or "proposed"
            review = json.loads(row["outcome_review"] or "{}")
            open_item = status in {"proposed", "accepted"}
            if related_to or open_item or review["period"] == scope["period"]:
                items.append({"decision_id": row["decision_id"], "title": row["title"], "key": row["followup_key"],
                              "goal_id": row["followup_goal_id"],
                              "action": row["recommended_action"], "owner_role": row["followup_owner"],
                              "source_case": row["case_id"], "source_period": json.loads(row["review_scope_json"])["period"],
                              "confidence": row["confidence_tier"], "due_date": row["followup_due"], "status": status,
                              "overdue": open_item and bool(row["followup_due"]) and row["followup_due"] < as_of,
                              "citations": json.loads(row["citations_json"]), "outcome": row["observed_outcome"],
                              "outcome_review": review})
            if related_to:
                items[-1]["history"] = []
        if related_to:
            by_id = {item["decision_id"]: item for item in items}
            if related_to not in by_id:
                raise FinDataError("Select a decision belonging to this company and reporting scope.")
            for record in history:
                by_id[record["decision_id"]]["history"].append({
                    "status": record["user_decision"], "note": record["observed_outcome"],
                    **json.loads(record["followup_review_json"])})
        alternatives: dict[str, list[str]] = {}
        for item in items:
            if item["status"] in {"proposed", "accepted"} and item["key"].startswith("review/"):
                alternatives.setdefault(item["key"], []).append(item["decision_id"])
        for item in items:
            group = alternatives.get(item["key"], [])
            if item["decision_id"] in group and len(group) > 1:
                item["compare_with"] = [other for other in group if other != item["decision_id"]]
        return items

    @staticmethod
    def _archive(conn: sqlite3.Connection, prior: sqlite3.Row, category: str, key: str, now: str) -> None:
        """The previous value and its replacement commit together, including after an upgrade."""
        conn.execute("""INSERT INTO previous_values(company_id,category,item_key,previous_json,replaced_at)
                        VALUES(?,?,?,?,?)""", (prior["company_id"], category, key, json.dumps(dict(prior)), now))

    def versions(self, company_id: str, scope: dict[str, str], metric: str | None,
                 limit: int = 10, offset: int = 0) -> list[dict[str, Any]]:
        """Read saved versions, with company-wide settings requested separately from monthly facts."""
        if not 1 <= limit <= 100 or offset < 0:
            raise FinDataError("Choose 1–100 values and a nonnegative offset.")
        category = "company" if metric is None else "fact"
        with self._connect() as conn:
            conn.execute("BEGIN")
            if metric is None:
                current = conn.execute("SELECT * FROM companies WHERE company_id=?", (company_id,)).fetchall()
            else:
                if not metric.strip():
                    raise FinDataError("Choose a metric for this monthly case.")
                current = conn.execute("""SELECT * FROM financial_facts WHERE company_id=? AND entity=? AND period=?
                    AND unit_currency=? AND metric_key=? AND jurisdiction=? AND registration_id=?
                    ORDER BY recorded_at DESC, fact_id""",
                    (company_id, scope["entity_id"], scope["period"], scope["currency"], metric,
                     scope.get("jurisdiction", ""), scope.get("registration_id", ""))).fetchall()
            keys = [r["fact_id"] if metric is not None else company_id for r in current]
            items: list[dict[str, Any]] = [{**dict(r), "current": True} for r in current[offset:offset + limit]]
            if keys and len(items) < limit:
                prior = conn.execute("""SELECT * FROM previous_values WHERE company_id=? AND category=?
                    AND item_key IN (SELECT value FROM json_each(?)) ORDER BY revision DESC LIMIT ? OFFSET ?""",
                    (company_id, category, json.dumps(keys), limit-len(items), max(0, offset-len(current))))
                for row in prior:
                    items.append({**json.loads(row["previous_json"]), "current": False,
                                  "replaced_at": row["replaced_at"], "revision": row["revision"]})
        if metric is None:
            for item in items:
                for field in ("jurisdictions", "entities", "business_lines"):
                    item[field] = json.loads(item.pop(field + "_json"))
        return items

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
        jurisdiction: str = "",
        registration_id: str | None = None,
    ) -> dict[str, Any]:
        ts = str(trust_status or "").strip().lower()
        if ts not in _VALID_TRUST_STATUS:
            raise FinDataError(f"Invalid trust_status '{trust_status}'.")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            prior = conn.execute("SELECT * FROM financial_facts WHERE company_id=? AND fact_id=?",
                                 (company_id, fact_id)).fetchone()
            if prior:
                if (prior["jurisdiction"], prior["registration_id"]) != (jurisdiction, registration_id or ""):
                    raise FinDataError("Use a distinct fact ID for a different jurisdiction or filing registration.")
                if (prior["entity"], prior["period"], prior["unit_currency"], prior["metric_key"]) != (
                        entity, period, unit_currency, metric_key):
                    raise FinDataError("Use a distinct fact ID for a different entity, period, currency or metric.")
                if (prior["value_decimal"], prior["definition"], prior["trust_status"], prior["source_locator"]) != (
                        value_decimal, definition, ts, source_locator):
                    self._archive(conn, prior, "fact", fact_id, now)
                else:
                    now = prior["recorded_at"]
            conn.execute(
                """
                INSERT INTO financial_facts (
                    fact_id, company_id, entity, period, metric_key, value_decimal,
                    unit_currency, definition, trust_status, source_locator, recorded_at, jurisdiction, registration_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, fact_id) DO UPDATE SET
                    value_decimal = excluded.value_decimal,
                    unit_currency = excluded.unit_currency,
                    definition = excluded.definition,
                    trust_status = excluded.trust_status,
                    source_locator = excluded.source_locator,
                    recorded_at = excluded.recorded_at;
                """,
                (fact_id, company_id, entity, period, metric_key, value_decimal, unit_currency, definition, ts,
                 source_locator, now, jurisdiction, registration_id or ""),
            )
        return {"fact_id": fact_id, "metric_key": metric_key, "trust_status": ts}

    def record_cfo_snapshot(
        self, company_id: str, *, entity: str, period: str, currency: str, payload: dict[str, Any],
    ) -> str:
        """Keep existing close and forecast versions while avoiding duplicate records on replay."""
        version = stable_hash({"company_id": company_id, "entity": entity, "period": period, "currency": currency, "payload": payload})
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO cfo_snapshot_versions (company_id, entity, period, currency, version_id, payload_json, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, entity, period, currency, version_id) DO NOTHING;
            """, (company_id, entity, period, currency, version, json.dumps(payload, ensure_ascii=False), _utc_now()))
        return version

    def prior_cfo_snapshot(
        self, company_id: str, *, entity: str, period: str, currency: str, bank_forecast_before: str = "",
        jurisdiction: str = "", registration_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Load the latest earlier close or the last saved bank-backed forecast before a cutoff."""
        with self._connect() as conn:
            row = conn.execute("""
                SELECT period, version_id, recorded_at, payload_json FROM cfo_snapshot_versions
                WHERE company_id = ? AND entity = ? AND period < ? AND currency = ?
                AND COALESCE(json_extract(payload_json, '$.jurisdiction'), '') = ?
                AND json_extract(payload_json, '$.registration_id') IS ?
                AND (? = '' OR (
                    recorded_at < ?
                    AND json_extract(payload_json, '$.forecast.opening_cash_basis') = 'case_bank_register'
                    AND json_extract(payload_json, '$.forecast.forecast_receipt') IS NOT NULL
                ))
                ORDER BY period DESC, rowid DESC LIMIT 1;
            """, (company_id, entity, period, currency, jurisdiction, registration_id or None,
                  bank_forecast_before, bank_forecast_before)).fetchone()
        return {
            "period": row["period"], "version_id": row["version_id"],
            "recorded_at": row["recorded_at"], "payload": json.loads(row["payload_json"]),
        } if row else None

    def load_cfo_context(self, company_id: str, *, entity: str, period: str, currency: str,
                         jurisdiction: str = "", registration_id: str | None = None,
                         all_decisions: bool = False) -> dict[str, list[dict[str, Any]]]:
        """Read the support records for one CFO scope, including explicitly scoped findings in a group case."""
        context = {}
        with self._connect() as conn:
            if not conn.execute("SELECT 1 FROM companies WHERE company_id = ?;", (company_id,)).fetchone():
                raise FinDataError(f"Unknown company_id '{company_id}'.")
            for key, query in (
                ("stale_sources", """
                    SELECT r.* FROM sources AS r
                    JOIN cases AS c ON c.company_id = r.company_id AND c.case_id = r.case_id
                    WHERE r.company_id = :company_id AND r.freshness_status NOT IN ('fresh', 'stale_superseded') AND r.period IN ('', :period)
                    AND json_extract(c.review_scope_json, '$.entity_id') = :entity
                    AND json_extract(c.review_scope_json, '$.period') = :period
                    AND UPPER(json_extract(c.review_scope_json, '$.currency')) = :currency
                    AND (:jurisdiction='' OR json_extract(c.review_scope_json, '$.jurisdiction')=:jurisdiction)
                    AND json_extract(c.review_scope_json, '$.registration_id') IS :registration
                    ORDER BY r.last_verified_at DESC
                """),
                ("open_decisions", """
                    WITH records AS (
                        SELECT r.*, COALESCE(NULLIF(r.review_scope_json, '{}'), c.review_scope_json) AS scope,
                               o.user_decision, o.observed_outcome
                        FROM decisions AS r LEFT JOIN cases AS c ON c.company_id = r.company_id AND c.case_id = r.case_id
                        LEFT JOIN decision_outcomes o ON o.rowid=(
                            SELECT e.rowid FROM decision_outcomes e WHERE e.company_id=r.company_id
                            AND e.decision_id=r.decision_id AND json_extract(e.followup_review_json,'$.period')<=:period
                            ORDER BY e.rowid DESC LIMIT 1)
                        WHERE r.company_id = :company_id AND r.status = 'open' AND UPPER(r.currency) IN ('', :currency)
                    ) SELECT *, COUNT(*) OVER (PARTITION BY followup_key) AS option_count FROM records
                    WHERE json_extract(scope, '$.entity_id') = :entity
                    AND (json_extract(scope, '$.period') = :period OR
                         (followup_owner!='' AND json_extract(scope, '$.period') < :period))
                    AND UPPER(json_extract(scope, '$.currency')) = :currency
                    AND (:jurisdiction='' OR json_extract(scope, '$.jurisdiction')=:jurisdiction)
                    AND json_extract(scope, '$.registration_id') IS :registration
                    ORDER BY NULLIF(followup_due,'') IS NULL, followup_due, updated_at DESC, decision_id LIMIT :decision_limit
                """),
                ("open_information_needs", """
                    SELECT r.*,
                           json_extract(c.review_scope_json, '$.period') AS case_period
                    FROM information_needs AS r
                    JOIN cases AS c ON c.company_id = r.company_id AND c.case_id = r.case_id
                    WHERE r.company_id = :company_id AND r.status = 'open'
                    AND json_extract(c.review_scope_json, '$.entity_id') = :entity
                    AND json_extract(c.review_scope_json, '$.period') <= :period
                    AND UPPER(json_extract(c.review_scope_json, '$.currency')) = :currency
                    AND (:jurisdiction='' OR json_extract(c.review_scope_json, '$.jurisdiction')=:jurisdiction)
                    AND json_extract(c.review_scope_json, '$.registration_id') IS :registration
                    ORDER BY r.priority ASC, r.updated_at DESC, r.need_id LIMIT 5
                """),
                ("open_control_gaps", """
                    WITH records AS (
                        SELECT r.*, COALESCE(NULLIF(r.review_scope_json, '{}'), c.review_scope_json) AS scope
                        FROM control_gaps AS r LEFT JOIN cases AS c ON c.company_id = r.company_id AND c.case_id = r.case_id
                        WHERE r.company_id = :company_id AND r.remediation_status = 'open'
                    ) SELECT *, COUNT(*) OVER () AS total_open,
                             json_extract(scope, '$.period') AS case_period
                      FROM records
                    WHERE json_extract(scope, '$.entity_id') = :entity
                    AND json_extract(scope, '$.period') <= :period
                    AND UPPER(json_extract(scope, '$.currency')) = :currency
                    AND (:jurisdiction='' OR json_extract(scope, '$.jurisdiction')=:jurisdiction)
                    AND json_extract(scope, '$.registration_id') IS :registration
                    ORDER BY updated_at DESC, gap_id LIMIT 10
                """),
            ):
                rows = conn.execute(
                    query,
                    {"company_id": company_id, "entity": entity.strip(), "period": period.strip(), "currency": currency.strip().upper(),
                     "jurisdiction": jurisdiction, "registration": registration_id, "decision_limit": -1 if all_decisions else 5},
                )
                context[key] = [dict(row) for row in rows]
            for item in context["open_decisions"]:
                if item["followup_key"].startswith("review/") and item["option_count"] > 1:
                    item["recommended_action"] = "Compare the alternatives with the owner before proceeding."
                elif item["user_decision"] == "accepted":
                    item["recommended_action"] = "Verify the outcome under the owner's conditions. " + item["observed_outcome"]
        return context

    def load_control_context(self, company_id: str, *, include_source_details: bool = True,
                             review_scope: dict[str, str] | None = None) -> dict[str, Any]:
        """Progressive minimum control context (#32 / AGENTS.md) for fast session startup."""
        with self._connect() as conn:
            comp = conn.execute("SELECT * FROM companies WHERE company_id = ?;", (company_id,)).fetchone()
            if not comp:
                raise FinDataError(f"Unknown company_id '{company_id}'.")
            cases = [dict(r) for r in conn.execute(
                "SELECT case_id, case_dir, period, objective, status, updated_at FROM cases WHERE company_id = ? ORDER BY updated_at DESC LIMIT 5;",
                (company_id,),
            ).fetchall()]
            stale_sources = []
            # A replaced version stays on record. Its later version is the one to keep fresh.
            stale_query = "FROM sources WHERE company_id = ? AND freshness_status NOT IN ('fresh', 'stale_superseded')"
            if include_source_details:
                stale_sources = [dict(r) for r in conn.execute(
                    "SELECT source_id, case_id, file_path, freshness_status, last_verified_at " + stale_query, (company_id,),
                )]
            stale_count = len(stale_sources) if include_source_details else conn.execute(
                "SELECT COUNT(*) " + stale_query, (company_id,),
            ).fetchone()[0]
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
                """SELECT gap_id, process_name, gap_type, applicable_control, compensating_control,
                          remediation_status, sop_notes != '' AS has_sop_notes, COUNT(*) OVER () AS total_open
                   FROM control_gaps WHERE company_id = ? AND remediation_status = 'open'
                   ORDER BY updated_at DESC, gap_id LIMIT 10""",
                (company_id,),
            ).fetchall()]
            open_gap_count = open_gaps[0]["total_open"] if open_gaps else 0
            for gap in open_gaps:
                del gap["total_open"]
                gap["has_sop_notes"] = bool(gap["has_sop_notes"])
            active_goals = [dict(r) for r in conn.execute(
                "SELECT goal_id, title, category, target_value, target_date, priority, source_type FROM goals WHERE company_id = ? AND status = 'active' ORDER BY priority ASC LIMIT 5;",
                (company_id,),
            ).fetchall()]
            repairs_row = conn.execute(
                "SELECT COUNT(*) AS c FROM data_health_repairs WHERE company_id = ?;",
                (company_id,),
            ).fetchone()
            mappings_row = conn.execute(
                "SELECT COUNT(*) AS c FROM semantic_mappings WHERE company_id = ?;",
                (company_id,),
            ).fetchone()
            if review_scope:
                support = self.load_cfo_context(company_id, entity=review_scope["entity_id"],
                                                currency=review_scope["currency"], period=review_scope["period"],
                                                jurisdiction=review_scope["jurisdiction"],
                                                registration_id=review_scope.get("registration_id"))
                stale_count = len(support["stale_sources"])
                stale_sources = support["stale_sources"] if include_source_details else []
                open_needs = [{k: n[k] for k in ("need_id", "question", "why_it_matters", "smallest_input", "priority")}
                              for n in support["open_information_needs"]]
                open_decisions = [{k: d[k] for k in ("decision_id", "title", "impact_amount", "currency", "followup_due",
                                                      "followup_owner", "user_decision", "observed_outcome",
                                                      "confidence_tier", "authority_level", "recommended_action")}
                                  for d in support["open_decisions"]]
                open_gaps = [{**{k: gap[k] for k in ("gap_id", "process_name", "gap_type", "applicable_control",
                                                     "compensating_control", "remediation_status")},
                              "has_sop_notes": bool(gap["sop_notes"])}
                             for gap in support["open_control_gaps"]]
                open_gap_count = support["open_control_gaps"][0]["total_open"] if open_gaps else 0
                open_issues = [dict(r) for r in conn.execute(
                    """SELECT i.issue_key, i.first_case_id, i.last_case_id, i.status, i.financial_impact,
                              i.currency, i.summary, i.control_gap_type, i.reopen_count
                       FROM issues_continuity i JOIN cases c ON c.case_id=i.last_case_id AND c.company_id=i.company_id
                       WHERE i.company_id=? AND i.status IN ('observed','reported','inferred','confirmed','unresolved')
                         AND json_extract(c.review_scope_json, '$.entity_id')=?
                         AND json_extract(c.review_scope_json, '$.jurisdiction')=?
                         AND json_extract(c.review_scope_json, '$.currency')=?
                         AND json_extract(c.review_scope_json, '$.registration_id') IS ?
                         AND json_extract(c.review_scope_json, '$.period')<=?
                       ORDER BY i.last_assessed DESC LIMIT 10""",
                    (company_id, review_scope["entity_id"], review_scope["jurisdiction"], review_scope["currency"],
                     review_scope.get("registration_id"), review_scope["period"]))]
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
                "active_goals": active_goals,
                "recent_cases": cases,
                "stale_sources": stale_sources,
                "stale_source_count": stale_count,
                "open_decisions": open_decisions,
                "open_information_needs": open_needs,
                "open_issues_continuity": open_issues,
                "open_control_gaps": open_gaps,
                "open_control_gap_count": open_gap_count,
                "control_history": "finance_memory.py recall --case-dir <scoped-case> --controls --brief",
                "data_repairs_recorded": int(repairs_row["c"]) if repairs_row else 0,
                "semantic_mappings_count": int(mappings_row["c"]) if mappings_row else 0,
            }

    def load_recent_facts(self, company_id: str, *, entity: str, period: str, currency: str,
                          jurisdiction: str = "", registration_id: str | None = None) -> list[dict[str, Any]]:
        """Return the latest recorded value per metric for one review scope.

        When multiple different values exist for the same metric and scope (a conflict),
        the row includes ``other_recorded_values`` > 0 to signal that earlier distinct
        values were also recorded.  Callers must not hide this field.
        """
        with self._connect() as conn:
            # SQLite window functions do not support COUNT(DISTINCT …), so compute
            # the conflict summary in a separate GROUP-BY CTE.
            return [dict(row) for row in conn.execute(
                """
                WITH scope_facts AS (
                    SELECT metric_key, value_decimal, unit_currency, trust_status, source_locator,
                           ROW_NUMBER() OVER (
                               PARTITION BY metric_key
                               ORDER BY recorded_at DESC, fact_id DESC
                           ) AS rn
                    FROM financial_facts
                    WHERE company_id = ? AND entity = ? AND period = ? AND unit_currency = ?
                    AND jurisdiction = ? AND registration_id = ?
                ),
                conflict_counts AS (
                    SELECT metric_key,
                           COUNT(DISTINCT value_decimal) AS distinct_values,
                           COUNT(*) AS total_rows
                    FROM financial_facts
                    WHERE company_id = ? AND entity = ? AND period = ? AND unit_currency = ?
                    AND jurisdiction = ? AND registration_id = ?
                    GROUP BY metric_key
                )
                SELECT f.metric_key, f.value_decimal, f.unit_currency, f.trust_status,
                       f.source_locator,
                       CASE WHEN c.distinct_values > 1 THEN c.total_rows - 1 ELSE 0 END
                           AS other_recorded_values
                FROM scope_facts f
                JOIN conflict_counts c ON c.metric_key = f.metric_key
                WHERE f.rn = 1
                ORDER BY f.metric_key
                LIMIT 5
                """,
                (company_id, entity, period, currency, jurisdiction, registration_id or "",
                 company_id, entity, period, currency, jurisdiction, registration_id or ""),
            )]

    def upsert_semantic_mapping(
        self,
        *,
        company_id: str,
        mapping_kind: str,
        scope_key: str,
        mapping: Any,
        source_status: str = "agent_inferred",
        provenance: str = "",
    ) -> dict[str, Any]:
        """Persist a learned company semantic mapping (column preset, COA role, driver rule) in SQLite."""
        kind = str(mapping_kind or "").strip().lower()
        key = str(scope_key or "").strip()
        status = str(source_status or "agent_inferred").strip().lower()
        if kind not in _VALID_MAPPING_KINDS:
            raise FinDataError(f"Invalid mapping_kind '{mapping_kind}'.")
        if not key:
            raise FinDataError("scope_key cannot be empty.")
        if status not in _VALID_MAPPING_STATUS:
            raise FinDataError(f"Invalid source_status '{source_status}'.")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO semantic_mappings (
                    company_id, mapping_kind, scope_key, mapping_json, source_status, provenance, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, mapping_kind, scope_key) DO UPDATE SET
                    mapping_json = excluded.mapping_json,
                    source_status = excluded.source_status,
                    provenance = excluded.provenance,
                    updated_at = excluded.updated_at;
                """,
                (company_id, kind, key, json.dumps(mapping, sort_keys=True), status, str(provenance or ""), now),
            )
        return {"company_id": company_id, "mapping_kind": kind, "scope_key": key, "source_status": status, "updated_at": now}

    def get_semantic_mappings(
        self, company_id: str, *, mapping_kind: str = "", confirmed_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Retrieve learned company semantic mappings, optionally filtered by mapping_kind."""
        kind = str(mapping_kind or "").strip().lower()
        with self._connect() as conn:
            if kind:
                rows = conn.execute(
                    "SELECT company_id, mapping_kind, scope_key, mapping_json, source_status, provenance, updated_at "
                    "FROM semantic_mappings WHERE company_id = ? AND mapping_kind = ? ORDER BY scope_key ASC;",
                    (company_id, kind),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT company_id, mapping_kind, scope_key, mapping_json, source_status, provenance, updated_at "
                    "FROM semantic_mappings WHERE company_id = ? ORDER BY mapping_kind ASC, scope_key ASC;",
                    (company_id,),
                ).fetchall()
        return [
            {
                "company_id": str(r["company_id"]),
                "mapping_kind": str(r["mapping_kind"]),
                "scope_key": str(r["scope_key"]),
                "mapping": json.loads(str(r["mapping_json"])),
                "source_status": str(r["source_status"]),
                "provenance": str(r["provenance"]),
                "updated_at": str(r["updated_at"]),
            }
            for r in rows
            if not confirmed_only or r["source_status"] == "user_confirmed"
        ]

    def get_coa_roles(self, company_id: str, *, confirmed_only: bool = False) -> dict[str, str]:
        """Return normalized COA/category role map from company SQLite semantic_mappings."""
        roles: dict[str, str] = {}
        for row in self.get_semantic_mappings(company_id, mapping_kind="coa_role", confirmed_only=confirmed_only):
            val = row["mapping"]
            if isinstance(val, dict):
                for acct, role in val.items():
                    norm = " ".join(str(acct or "").strip().lower().split())
                    if norm and str(role or "").strip():
                        roles[norm] = str(role).strip().lower().replace(" ", "_").replace("-", "_")
            elif isinstance(val, str) and val.strip():
                norm = " ".join(row["scope_key"].strip().lower().split())
                roles[norm] = val.strip().lower().replace(" ", "_").replace("-", "_")
        return roles

    def upsert_goal(
        self,
        *,
        company_id: str,
        goal_id: str,
        title: str,
        category: str,
        target_value: str = "",
        target_date: str = "",
        priority: int = 1,
        source_type: str = "inferred_hypothesis",
        status: str = "active",
    ) -> dict[str, Any]:
        cat = str(category or "").strip().lower()
        if cat not in _VALID_GOAL_CATEGORIES:
            raise FinDataError(f"Invalid goal category '{category}'.")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO goals (goal_id, company_id, title, category, target_value, target_date, priority, source_type, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, goal_id) DO UPDATE SET
                    title = excluded.title,
                    category = excluded.category,
                    target_value = excluded.target_value,
                    target_date = excluded.target_date,
                    priority = excluded.priority,
                    source_type = excluded.source_type,
                    status = excluded.status,
                    updated_at = excluded.updated_at;
                """,
                (goal_id, company_id, title, cat, target_value, target_date, int(priority), source_type, status, now),
            )
        return {"goal_id": goal_id, "category": cat, "source_type": source_type, "status": status}

    def get_goals(self, company_id: str, *, include_inactive: bool = False) -> list[dict[str, Any]]:
        """List persisted management goals for a company ordered by priority."""
        with self._connect() as conn:
            comp = conn.execute("SELECT company_id FROM companies WHERE company_id = ?;", (company_id,)).fetchone()
            if not comp:
                raise FinDataError(f"Unknown company_id '{company_id}'.")
            if include_inactive:
                rows = conn.execute(
                    "SELECT goal_id, title, category, target_value, target_date, priority, source_type, status, updated_at "
                    "FROM goals WHERE company_id = ? ORDER BY priority ASC, updated_at DESC;",
                    (company_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT goal_id, title, category, target_value, target_date, priority, source_type, status, updated_at "
                    "FROM goals WHERE company_id = ? AND status = 'active' ORDER BY priority ASC, updated_at DESC;",
                    (company_id,),
                ).fetchall()
        return [dict(r) for r in rows]

    def build_decision_inbox(
        self,
        company_id: str,
        *,
        mode: str = "simple",
        limit: int | None = None,
        review_scope: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Build the unified ranked One Decision Inbox (#32 §54) across decisions, needs, gaps, and stale sources."""
        m = str(mode or "simple").strip().lower()
        if m not in _VALID_INTERACTION_MODES:
            raise FinDataError(f"Unsupported mode '{mode}'. Choose from: {', '.join(sorted(_VALID_INTERACTION_MODES))}.")

        with self._connect() as conn:
            comp = conn.execute("SELECT company_id, name, default_currency, interaction_mode FROM companies WHERE company_id = ?;", (company_id,)).fetchone()
            if not comp:
                raise FinDataError(f"Unknown company_id '{company_id}'.")
            comp = {**dict(comp), "default_currency": "" if comp["default_currency"] == "UNSPECIFIED" else comp["default_currency"]}
            goals = [dict(r) for r in conn.execute(
                "SELECT goal_id, title, category, target_value, target_date, priority, source_type FROM goals WHERE company_id = ? AND status = 'active' ORDER BY priority ASC;",
                (company_id,),
            ).fetchall()]
            cases = {row[0]: json.loads(row[1] or "{}") for row in conn.execute(
                "SELECT case_id, review_scope_json FROM cases WHERE company_id=?", (company_id,))}
            decisions = [dict(r) for r in conn.execute(
                """SELECT d.*, o.user_decision, o.observed_outcome FROM decisions d
                   LEFT JOIN decision_outcomes o ON o.rowid = (
                       SELECT e.rowid FROM decision_outcomes e WHERE e.company_id=d.company_id
                       AND e.decision_id=d.decision_id AND e.followup_review_json!='{}' ORDER BY e.rowid DESC LIMIT 1)
                   WHERE d.company_id = ? AND d.status = 'open'""",
                (company_id,),
            ).fetchall()]
            needs = [dict(r) for r in conn.execute(
                "SELECT need_id, case_id, question, why_it_matters, smallest_input, priority, updated_at, task_json "
                "FROM information_needs WHERE company_id = ? AND status = 'open';",
                (company_id,),
            ).fetchall()]
            gaps = [dict(r) for r in conn.execute(
                "SELECT gap_id, case_id, process_name, gap_type, applicable_control, compensating_control, updated_at, review_scope_json "
                "FROM control_gaps WHERE company_id = ? AND remediation_status = 'open';",
                (company_id,),
            ).fetchall()]
            stale_sources = [dict(r) for r in conn.execute(
                "SELECT source_id, case_id, file_path, freshness_status, retrieval_json, access_state, last_error, last_verified_at "
                "FROM sources WHERE company_id = ? AND freshness_status NOT IN ('fresh', 'stale_superseded');",
                (company_id,),
            ).fetchall()]
            issues = [dict(r) for r in conn.execute(
                "SELECT issue_key, last_case_id, status, financial_impact, currency, summary, control_gap_type, citations_json, last_assessed "
                "FROM issues_continuity WHERE company_id = ? AND status IN ('observed', 'reported', 'inferred');",
                (company_id,),
            ).fetchall()]

        def item_scope(row: dict[str, Any]) -> dict[str, str]:
            saved = json.loads(row.get("review_scope_json") or "{}")
            if not isinstance(saved, dict):
                raise FinDataError("Check the saved review scope before combining decisions.")
            if saved:
                return saved
            fallback = cases.get(row.get("case_id") or row.get("last_case_id"), {})
            if not isinstance(fallback, dict):
                raise FinDataError("Check the case scope before combining decisions.")
            return fallback

        if review_scope:
            def applies(row: dict[str, Any]) -> bool:
                candidate = item_scope(row)
                return (all(review_scope.get(k) == candidate.get(k) for k in
                            ("entity_id", "currency", "jurisdiction", "registration_id"))
                        and candidate.get("period", "") <= review_scope["period"])
            decisions, needs, gaps, stale_sources, issues = (
                [row for row in rows if applies(row)] for rows in (decisions, needs, gaps, stale_sources, issues))
        active_goal_cats = {str(g["category"]).lower() for g in goals}
        goal_titles_by_cat: dict[str, list[str]] = {}
        for g in goals:
            goal_titles_by_cat.setdefault(str(g["category"]).lower(), []).append(str(g["title"]))

        def _goal_alignment(source_kind: str, extra_cats: set[str]) -> list[str]:
            aligned: list[str] = []
            candidates = set(extra_cats)
            if source_kind in {"control_gap", "stale_source"}:
                candidates.update({"controls", "compliance"})
            for cat in sorted(candidates & active_goal_cats):
                aligned.extend(goal_titles_by_cat.get(cat, []))
            return aligned

        raw_items: list[dict[str, Any]] = []
        decision_ids = {str(d["decision_id"]) for d in decisions}
        gap_requests = {str(n["case_id"]) + ":" + n["need_id"].split(":process-evidence:", 1)[1]
                        for n in needs if ":process-evidence:" in n["need_id"]}

        choices: dict[tuple[str, str], list[str]] = {}
        for d in decisions:
            if d["followup_key"].startswith("review/"):
                choices.setdefault((d["followup_key"], self._resource_scope(d["case_id"], item_scope(d))), []).append(d["decision_id"])
        for d in decisions:
            auth = str(d.get("authority_level") or "recommend").lower()
            state = "findet_handling" if auth in {"prepare", "auto_policy"} else "needs_you"
            aligned = [g["title"] for g in goals if g["goal_id"] == d.get("followup_goal_id")]
            if not d["followup_key"] and auth == "execute_with_approval":
                aligned = _goal_alignment("decision", {"controls"})
            details = {}
            if d["followup_key"]:
                group = choices.get((d["followup_key"], self._resource_scope(d["case_id"], item_scope(d))), [])
                details = {"decision_status": d["user_decision"] or "proposed", "owner": d["followup_owner"],
                           "due_date": d["followup_due"], "owner_response": d["observed_outcome"] or "",
                           "compare_with": [other for other in group if other != d["decision_id"]]}
                if d["user_decision"] == "accepted" and not details["compare_with"]:
                    state = "waiting_for_info"
            raw_items.append({
                "inbox_id": str(d["decision_id"]),
                "source_kind": "decision",
                "review_scope": item_scope(d),
                **details,
                "source_id": str(d["decision_id"]),
                "case_id": str(d.get("case_id") or ""),
                "state": state,
                "title": str(d["title"]),
                "why_it_matters": str(d["recommended_action"]),
                "impact_amount": str(d["impact_amount"]) if d.get("impact_amount") is not None else None,
                "currency": str(d.get("currency") or comp["default_currency"]),
                "trust_status": str(d["confidence_tier"]),
                "authority_level": auth,
                "recommended_action": ("Compare the alternatives with the owner before proceeding."
                                       if details.get("compare_with") else
                                       "Verify the outcome against the owner's conditions before closing."
                                       if d["user_decision"] == "accepted" else str(d["recommended_action"])),
                "goal_aligned": aligned,
                "citations": json.loads(str(d.get("citations_json") or "[]")),
                "_rank_priority": 1,
            })

        for g in gaps:
            dec_id = f"DEC-{g['gap_id']}"
            if dec_id in decision_ids or g["gap_id"] in gap_requests:
                continue
            aligned = _goal_alignment("control_gap", {"controls", "compliance"})
            raw_items.append({
                "inbox_id": f"GAP-{g['gap_id']}",
                "source_kind": "control_gap",
                "source_id": str(g["gap_id"]),
                "case_id": str(g.get("case_id") or ""),
                "state": "waiting_for_info" if g["gap_type"] == "evidence_incomplete" else "needs_you",
                "title": f"Control gap ({g['process_name']}): {g['applicable_control']}",
                "why_it_matters": ("The available records do not establish whether the control operated."
                                   if g["gap_type"] == "evidence_incomplete" else f"Process weakness classified as {g['gap_type']}."),
                "impact_amount": None,
                "currency": str(comp["default_currency"]),
                "trust_status": "unknown" if g["gap_type"] == "evidence_incomplete" else "derived",
                "authority_level": "recommend",
                "recommended_action": str(g.get("compensating_control") or g["applicable_control"]),
                "goal_aligned": aligned,
                "citations": [],
                "_rank_priority": 2,
            })

        for n in needs:
            task = json.loads(n["task_json"])
            ready = task.get("ready", False)
            due_at = task.get("due_at")
            due = bool(due_at) and datetime.fromisoformat(due_at) <= datetime.now(timezone.utc)
            aligned = []
            raw_items.append({
                "inbox_id": f"NEED-{n['need_id']}",
                "source_kind": "information_need",
                "source_id": str(n["need_id"]),
                "case_id": str(n.get("case_id") or ""),
                "state": ("findet_handling" if task.get("handling") == "agent" else "needs_you")
                         if ready else "waiting_for_info",
                **({"owner": task.get("owner", ""), "due_at": due_at, "due": due, "step": task.get("step"),
                    "ready": ready, "waiting_for": task.get("waiting_for", []),
                    "source_kind": "case_task" if n["need_id"].startswith(f"case-task:{n['case_id']}:")
                    else "information_need"} if "ready" in task else {}),
                "title": str(n["question"]),
                "why_it_matters": str(n["why_it_matters"]),
                "impact_amount": None,
                "currency": str(comp["default_currency"]),
                "trust_status": "unknown",
                "authority_level": "observe",
                "recommended_action": (n["question"] if ready else
                                       "Waiting for " + ", ".join(task["waiting_for"]) if task.get("waiting_for") else
                                       f"Provide smallest input: {n['smallest_input']}"),
                "goal_aligned": aligned,
                "citations": task.get("citations", []),
                "_rank_priority": int(n.get("priority") or 1),
            })

        for s in stale_sources:
            aligned = _goal_alignment("stale_source", {"compliance", "controls"})
            fstatus = str(s["freshness_status"])
            retrieval_meta = json.loads(s.get("retrieval_json") or "{}")
            src_label = Path(str(s["file_path"])).name
            if fstatus in {"access_revoked", "access_needs_reauth"}:
                sys_desc = retrieval_meta.get("system") or src_label
                loc_desc = retrieval_meta.get("source_locator") or str(s["file_path"])
                rec_action = f"Re-authorize {sys_desc} ({loc_desc}) before refreshing; former snapshot remains preserved."
                why_msg = s.get("last_error") or f"Access status is '{s.get('access_state') or fstatus}'; refresh stopped."
            elif fstatus == "mapping_drift":
                rec_action = f"Inspect {src_label} headers and confirm updated column mapping before relying on metrics."
                why_msg = s.get("last_error") or "Export headers changed since the prior verified snapshot."
            else:
                rec_action = f"Verify or re-register updated file at {s['file_path']}."
                why_msg = f"Source status is '{fstatus}'; dependent metrics degrade until re-verified."
            raw_items.append({
                "inbox_id": f"STALE-{s['case_id']}-{s['source_id']}",
                "source_kind": "stale_source",
                "source_id": str(s["source_id"]),
                "case_id": str(s.get("case_id") or ""),
                "state": "waiting_for_info",
                "title": f"Refresh stale source {s['source_id']} ({src_label})",
                "why_it_matters": why_msg,
                "impact_amount": None,
                "currency": str(comp["default_currency"]),
                "trust_status": "stale",
                "authority_level": "prepare",
                "recommended_action": rec_action,
                "goal_aligned": aligned,
                "citations": [],
                "_rank_priority": 1,
            })

        covered_findings = {
            did.removeprefix("DEC-")
            for did in decision_ids
            if did.startswith("DEC-")
        }
        for iss in issues:
            key = str(iss["issue_key"])
            suffix = key.split(":", 1)[-1]
            if suffix in covered_findings or key in covered_findings:
                continue
            aligned = _goal_alignment("continuity_issue", {"controls"})
            raw_items.append({
                "inbox_id": f"MON-{key}",
                "source_kind": "continuity_issue",
                "source_id": key,
                "case_id": str(iss.get("last_case_id") or ""),
                "state": "monitoring",
                "title": str(iss["summary"]),
                "why_it_matters": f"Continuity item currently '{iss['status']}'.",
                "impact_amount": str(iss["financial_impact"]) if iss.get("financial_impact") is not None else None,
                "currency": str(iss.get("currency") or comp["default_currency"]),
                "trust_status": "derived",
                "authority_level": "observe",
                "recommended_action": "Monitor in subsequent period or collect additional corroborating evidence.",
                "goal_aligned": aligned,
                "citations": json.loads(str(iss.get("citations_json") or "[]")),
                "_rank_priority": 4,
            })

        state_order = {"needs_you": 0, "waiting_for_info": 1, "findet_handling": 2, "monitoring": 3}
        trust_order = {"verified": 0, "derived": 1, "forecast": 2, "assumption": 3, "stale": 4, "unknown": 5}

        def _sort_key(item: dict[str, Any]) -> tuple[int, float, int, int, Decimal, int, str]:
            imp = parse_optional_decimal(item.get("impact_amount"), "impact_amount", default=Decimal("0")) or Decimal("0")
            when = item.get("due_at") or item.get("due_date")
            return (
                state_order.get(str(item["state"]), 9),
                (datetime.fromisoformat(when).timestamp() if item.get("due_at") else
                 datetime.fromisoformat(when).replace(tzinfo=timezone.utc).timestamp()) if when else float("inf"),
                0 if item.get("goal_aligned") else 1,
                int(item.get("_rank_priority", 5)),
                -abs(imp) if comp["default_currency"] and item["currency"] == comp["default_currency"] else Decimal("0"),
                trust_order.get(str(item.get("trust_status")), 9),
                str(item["inbox_id"]),
            )

        raw_items.sort(key=_sort_key)
        counts_by_state = dict.fromkeys(state_order, 0)
        for it in raw_items:
            counts_by_state[it["state"]] = counts_by_state.get(it["state"], 0) + 1

        max_items = limit if (limit is not None and limit > 0) else (5 if m == "simple" else len(raw_items))
        visible: list[dict[str, Any]] = []
        for it in raw_items[:max_items]:
            clean_it = {k: v for k, v in it.items() if k != "_rank_priority"}
            if m == "simple":
                clean_it.pop("citations", None)
                clean_it.pop("authority_level", None)
            visible.append(clean_it)

        return {
            "company_id": company_id,
            "mode": m,
            "active_goals": goals,
            "total_count": len(raw_items),
            "shown_count": len(visible),
            "counts_by_state": counts_by_state,
            "items": visible,
        }

    def record_data_repair(
        self,
        *,
        company_id: str,
        repair_id: str,
        source_path: str,
        working_path: str,
        issue_kind: str,
        repair_tier: str,
        original_sample: str = "",
        repaired_sample: str = "",
        detail: str = "",
        status: str = "applied",
    ) -> dict[str, Any]:
        tier = str(repair_tier or "").strip().lower()
        if tier not in _VALID_REPAIR_TIERS:
            raise FinDataError(f"Invalid repair_tier '{repair_tier}'.")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO data_health_repairs (
                    repair_id, company_id, source_path, working_path, issue_kind,
                    repair_tier, original_sample, repaired_sample, detail, reversible, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(company_id, repair_id) DO UPDATE SET
                    working_path = excluded.working_path,
                    repaired_sample = excluded.repaired_sample,
                    detail = excluded.detail,
                    status = excluded.status;
                """,
                (repair_id, company_id, source_path, working_path, issue_kind, tier, original_sample, repaired_sample, detail, status, now),
            )
        return {"repair_id": repair_id, "issue_kind": issue_kind, "repair_tier": tier, "status": status}

    def record_decision_outcome(
        self,
        *,
        company_id: str,
        outcome_id: str,
        decision_id: str,
        user_decision: str,
        action_taken: str = "",
        observed_outcome: str = "",
        lesson: str = "",
        value_category: str = "",
        value_amount: str | None = None,
        currency: str = "",
        evidence_locator: str = "",
    ) -> dict[str, Any]:
        if decision_id.startswith("FUP-") or outcome_id.startswith("FUE-"):
            raise FinDataError("Use the scoped finance decision workflow for follow-ups.")
        now = _utc_now()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            prior = conn.execute("SELECT decision_id FROM decision_outcomes WHERE company_id=? AND outcome_id=?",
                                 (company_id, outcome_id)).fetchone()
            if prior and prior[0] != decision_id:
                raise FinDataError("This outcome already belongs to another decision.")
            if bool(value_category) != (value_amount is not None):
                raise FinDataError("Provide both value category and amount.")
            if value_category.strip().lower() in {"actual_realized", "verified_prevented"} and (
                    not evidence_locator.strip() or not observed_outcome.strip() or user_decision not in {"accepted", "completed"}):
                raise FinDataError("Record the observed result and its evidence before counting a realized or prevented benefit.")
            if not value_category and conn.execute("SELECT 1 FROM value_ledger WHERE company_id=? AND entry_id=?",
                                                   (company_id, f"VL-{outcome_id}")).fetchone():
                raise FinDataError("Reconcile the existing value entry when revising this outcome.")
            conn.execute(
                """
                INSERT INTO decision_outcomes (
                    outcome_id, company_id, decision_id, user_decision, action_taken, observed_outcome, lesson, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(company_id, outcome_id) DO UPDATE SET
                    user_decision = excluded.user_decision,
                    action_taken = excluded.action_taken,
                    observed_outcome = excluded.observed_outcome,
                    lesson = excluded.lesson,
                    recorded_at = excluded.recorded_at;
                """,
                (outcome_id, company_id, decision_id, user_decision, action_taken, observed_outcome, lesson, now),
            )
            if decision_id:
                new_status = "closed" if user_decision in {"accepted", "rejected", "completed"} else "open"
                conn.execute(
                    "UPDATE decisions SET status = ?, updated_at = ? WHERE company_id = ? AND decision_id = ?;",
                    (new_status, now, company_id, decision_id),
                )
            if value_category and value_amount is not None:
                vcat = str(value_category).strip().lower()
                if vcat not in _VALID_VALUE_CATEGORIES:
                    raise FinDataError(f"Invalid value_category '{value_category}'.")
                amt_dec = parse_optional_decimal(value_amount, "value_amount")
                if amt_dec is None or amt_dec < 0:
                    raise FinDataError("value_amount must be a non-negative Decimal.")
                company = conn.execute("SELECT default_currency FROM companies WHERE company_id=?", (company_id,)).fetchone()
                cur = str(currency or (company and company["default_currency"]) or "").strip().upper()
                if cur in {"", "UNSPECIFIED"}:
                    raise FinDataError("Give the currency of value_amount. The company has none recorded.")
                require_amount_currency(value_amount, cur, "Value ledger amount")
                linked = conn.execute("SELECT currency FROM decisions WHERE company_id=? AND decision_id=?",
                                      (company_id, decision_id)).fetchone()
                if linked and linked["currency"] and linked["currency"] != cur:
                    raise FinDataError("The value currency must match the decision currency.")
                conn.execute(
                    """
                    INSERT INTO value_ledger (
                        entry_id, company_id, case_id, decision_id, value_category,
                        amount, currency, description, evidence_locator, recorded_at
                    ) VALUES (?, ?, '', ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(company_id, entry_id) DO UPDATE SET
                        value_category = excluded.value_category,
                        amount = excluded.amount,
                        currency = excluded.currency,
                        description = excluded.description,
                        evidence_locator = excluded.evidence_locator,
                        recorded_at = excluded.recorded_at;
                    """,
                    (f"VL-{outcome_id}", company_id, decision_id, vcat, str(amt_dec), cur, observed_outcome or action_taken, evidence_locator, now),
                )
        return {"outcome_id": outcome_id, "decision_id": decision_id, "user_decision": user_decision}

    def value_ledger_summary(self, company_id: str, *, scope: dict[str, str] | None = None) -> dict[str, Any]:
        """Aggregate verified & potential FinDet impact by currency and category."""
        totals: dict[str, dict[str, Decimal]] = {}
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT v.entry_id, v.value_category, v.amount, v.currency, v.evidence_locator,
                          EXISTS (SELECT 1 FROM decision_outcomes o WHERE o.company_id=v.company_id
                              AND o.decision_id=v.decision_id AND o.user_decision='reversed'
                              AND o.followup_review_json!='{}') AS reversed
                   FROM value_ledger v WHERE v.company_id=? AND
                   CASE WHEN ? THEN 1 WHEN v.entry_id LIKE 'FVL-%' THEN
                       json_extract(v.evidence_locator,'$.scope.entity_id')=? AND v.currency=?
                       AND json_extract(v.evidence_locator,'$.scope.jurisdiction')=?
                       AND json_extract(v.evidence_locator,'$.scope.registration_id') IS ?
                       AND json_extract(v.evidence_locator,'$.scope.period')=?
                   ELSE 0 END ORDER BY v.recorded_at DESC""",
                (company_id, scope is None, *((scope or {}).get(k) for k in
                 ("entity_id", "currency", "jurisdiction", "registration_id", "period"))),
            ).fetchall()
        excluded = []
        for r in rows:
            cur = str(r["currency"])
            cat = str(r["value_category"])
            if cat in {"actual_realized", "verified_prevented"} and not r["evidence_locator"].strip():
                excluded.append({"entry_id": r["entry_id"], "reason": "missing_evidence"})
                continue
            if r["entry_id"].startswith("FVL-"):
                if r["reversed"]:
                    excluded.append({"entry_id": r["entry_id"], "reason": "reversed"})
                    continue
                try:
                    records = json.loads(r["evidence_locator"])["evidence"]
                    current = records and all(sha256_file(Path(item["source_file"])) == item["sha256"] for item in records)
                except (OSError, ValueError, KeyError, TypeError):
                    current = False
                if not current:
                    excluded.append({"entry_id": r["entry_id"], "reason": "recheck_outcome_evidence"})
                    continue
            totals.setdefault(cur, {})
            totals[cur][cat] = totals[cur].get(cat, Decimal("0")) + Decimal(str(r["amount"]))
        formatted = {cur: {cat: str(val) for cat, val in cats.items()} for cur, cats in sorted(totals.items())}
        return {"company_id": company_id, "totals_by_currency": formatted, "entry_count": len(rows),
                "excluded_from_totals": excluded}

    @staticmethod
    def _case_dependencies(conn: sqlite3.Connection) -> list[dict[str, Any]]:
        """Inventory core case records without copying originals, secrets or working directories."""
        records = []
        for company, case_id, folder in conn.execute("SELECT company_id,case_id,case_dir FROM cases ORDER BY company_id,case_id"):
            for name in ("evidence-manifest.json", "tasks.json", "user-inputs.jsonl", "investigation-log.jsonl",
                         "hypotheses.json", "findings.json"):
                digest = None
                status = "missing"
                try:
                    case = Path(folder)
                    if case.is_absolute():
                        path = workspace_write_path(case / name, within=case)
                        if path.is_file():
                            digest = sha256_file(path)
                            status = "recorded"
                    else:
                        status = "unresolved_case_path"
                except (FinDataError, OSError, RuntimeError):
                    status = "inaccessible"
                records.append({"company_id": company, "case_id": case_id, "file": name,
                                "sha256": digest, "status": status})
        return records

    @staticmethod
    def _empty_destination(directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        dest = workspace_write_path(directory / DB_FILENAME, within=directory)
        if any((directory / (DB_FILENAME + suffix)).exists() for suffix in ("", "-wal", "-shm", "-journal")):
            raise FinDataError("Choose a fresh destination. An existing database or journal must be preserved.")
        if dest != directory / DB_FILENAME:
            raise FinDataError("Use a direct destination without a database link.")
        # Exclusive creation also prevents an overlapping restore from replacing another copy.
        dest.touch(mode=0o600, exist_ok=False)
        return dest

    def backup_state(self, backup_dir: Path | str) -> dict[str, Any]:
        """Create an atomic online SQLite backup and checksum manifest inside workspace."""
        dest_dir = workspace_write_path(Path(backup_dir).expanduser())
        if not self.db_path.is_file():
            raise FinDataError("Locate the existing company database before making a backup.")
        manifest_path = workspace_write_path(dest_dir / "backup-manifest.json", within=dest_dir)
        if manifest_path.exists():
            raise FinDataError("Preserve the previous backup and choose a fresh destination.")
        backup_db = self._empty_destination(dest_dir)
        with (
            closing(sqlite3.connect(f"{self.db_path.as_uri()}?mode=ro", uri=True, timeout=10.0)) as src,
            closing(sqlite3.connect(str(backup_db), timeout=10.0)) as dst,
        ):
            src.backup(dst)
            version = dst.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            dependencies = self._case_dependencies(dst)
            if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise FinDataError("Backup integrity check failed. Preserve the live store.")
        digest = sha256_file(backup_db)
        manifest = {
            "schema_version": version,
            "case_dependencies": dependencies,
            "separate_backup_required": ["case directories", "profiles and recipes", "operations and schedules",
                                         "working files and mappings", "original evidence or continued authorized access"],
            "backup_db": str(backup_db),
            "sha256": digest,
            "created_at": _utc_now(),
            "note": "Raw source documents stay in their original authorized folders and are not duplicated in this state backup.",
        }
        atomic_write_text(manifest_path, json.dumps(manifest, indent=2))
        return manifest

    @classmethod
    def restore_state(cls, backup_dir: Path | str, target_store_dir: Path | str) -> dict[str, Any]:
        """Verify backup manifest checksum and restore into target workspace directory."""
        bdir = Path(backup_dir).expanduser().resolve()
        backup_db = bdir / DB_FILENAME
        manifest_path = bdir / "backup-manifest.json"
        if not backup_db.is_file():
            raise FinDataError(f"Backup database not found at '{backup_db}'.")
        if not manifest_path.is_file():
            raise FinDataError("Restore needs the original backup manifest and checksum.")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or sha256_file(backup_db) != manifest.get("sha256"):
            raise FinDataError("Backup SHA-256 checksum mismatch. Restore stopped.")
        saved = manifest.get("case_dependencies")
        if saved is not None and (not isinstance(saved, list) or any(
                not isinstance(r, dict) or not all(isinstance(r.get(key), str) for key in ("company_id", "case_id", "file"))
                for r in saved)):
            raise FinDataError("The case inventory is malformed. Recover the original manifest before restoring.")
        dest_dir = workspace_write_path(Path(target_store_dir).expanduser())
        # Read exactly the hashed backup, without applying a neighbouring SQLite journal.
        with closing(sqlite3.connect(f"{backup_db.as_uri()}?mode=ro&immutable=1", uri=True)) as src:
            version = src.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
            if version != manifest.get("schema_version") or not 1 <= version <= CURRENT_SCHEMA_VERSION:
                raise FinDataError("Backup version is inconsistent or unsupported by this reader.")
            if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise FinDataError("The backup failed its SQLite integrity check.")
            target_db = cls._empty_destination(dest_dir)
            with closing(sqlite3.connect(str(target_db), timeout=10.0)) as dst:
                src.backup(dst)
        restored = cls(dest_dir)
        health = restored.check_state_health()
        if not health["passed"]:
            raise FinDataError(f"Restored database failed integrity check: {health}")
        with restored._connect() as conn:
            current = restored._case_dependencies(conn)
        changes = []
        if isinstance(saved, list):
            before = {(r["company_id"], r["case_id"], r["file"]): r.get("sha256") for r in saved}
            for item in current:
                key = (item["company_id"], item["case_id"], item["file"])
                if not item["sha256"] or before.get(key) != item["sha256"]:
                    changes.append({**item, "reason": "missing_or_inaccessible" if not item["sha256"] else "changed"})
        return {"status": "restored", "target_db": str(restored.db_path), "schema_version": restored.schema_version(),
                "case_inventory_available": isinstance(saved, list), "case_files_to_review": changes,
                "missing_source_files": health["missing_source_files"], "changed_source_files": health["changed_source_files"],
                "execution_authorized": False,
                "next_step": "Check original source access, case paths, profiles and outstanding actions before resuming."}

    def check_state_health(self) -> dict[str, Any]:
        """Verify SQLite integrity and inspect registered sources for moved/missing files."""
        with self._connect() as conn:
            integ = conn.execute("PRAGMA integrity_check;").fetchone()
            integ_ok = bool(integ and str(integ[0]).lower() == "ok")
            sources = conn.execute("SELECT company_id, case_id, source_id, file_path, sha256 FROM sources;").fetchall()
        missing_files: list[dict[str, str]] = []
        changed_files: list[dict[str, str]] = []
        for s in sources:
            p = Path(str(s["file_path"]))
            if not p.is_file():
                missing_files.append({"company_id": s["company_id"], "source_id": s["source_id"], "file_path": str(p)})
            elif s["sha256"] and sha256_file(p) != s["sha256"]:
                changed_files.append({"company_id": s["company_id"], "source_id": s["source_id"], "file_path": str(p)})
        return {
            "passed": integ_ok,
            "integrity_check": str(integ[0]) if integ else "unknown",
            "schema_version": self.schema_version(),
            "missing_source_files": missing_files,
            "changed_source_files": changed_files,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage FinDet SQLite state backup, restore, health, and value ledger.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_bk = sub.add_parser("backup", help="Create an online SQLite backup with SHA-256 manifest.")
    p_bk.add_argument("--store-dir", required=True)
    p_bk.add_argument("--backup-dir", required=True)

    p_rs = sub.add_parser("restore", help="Verify checksum and restore SQLite backup into target directory.")
    p_rs.add_argument("--backup-dir", required=True)
    p_rs.add_argument("--target-store-dir", required=True)

    p_hl = sub.add_parser("health", help="Check SQLite integrity and registered source file availability.")
    p_hl.add_argument("--store-dir", required=True)

    p_vl = sub.add_parser("value-summary", help="Summarize recorded value ledger outcomes by currency.")
    p_vl.add_argument("--store-dir", required=True)
    p_vl.add_argument("--company-id", required=True)

    p_out = sub.add_parser("record-outcome", help="Record user decision outcome and optional value ledger entry.")
    p_out.add_argument("--store-dir", required=True)
    p_out.add_argument("--company-id", required=True)
    p_out.add_argument("--outcome-id", required=True)
    p_out.add_argument("--decision-id", default="")
    p_out.add_argument("--user-decision", required=True, choices=("accepted", "rejected", "modified", "completed"))
    p_out.add_argument("--action-taken", default="")
    p_out.add_argument("--observed-outcome", default="")
    p_out.add_argument("--lesson", default="")
    p_out.add_argument("--value-category", default="")
    p_out.add_argument("--value-amount", default="")
    p_out.add_argument("--currency", default="", help="Defaults to the company currency.")
    p_out.add_argument("--evidence-locator", default="")

    p_sm = sub.add_parser("save-mapping", help="Persist a company semantic mapping (column preset, COA role, etc.) in SQLite.")
    p_sm.add_argument("--store-dir", required=True)
    p_sm.add_argument("--company-id", required=True)
    p_sm.add_argument("--kind", required=True, choices=sorted(_VALID_MAPPING_KINDS))
    p_sm.add_argument("--scope-key", required=True)
    p_sm.add_argument("--mapping-json", required=True)
    p_sm.add_argument("--source-status", default="user_confirmed", choices=sorted(_VALID_MAPPING_STATUS))
    p_sm.add_argument("--provenance", default="")
    p_sm.add_argument("--currency", default="", help="Company currency, when it is known.")

    p_lm = sub.add_parser("list-mappings", help="List learned company semantic mappings from SQLite.")
    p_lm.add_argument("--store-dir", required=True)
    p_lm.add_argument("--company-id", required=True)
    p_lm.add_argument("--kind", default="")

    p_sg = sub.add_parser("set-goal", help="Create or update a management goal in SQLite.")
    p_sg.add_argument("--store-dir", required=True)
    p_sg.add_argument("--company-id", required=True)
    p_sg.add_argument("--goal-id", required=True)
    p_sg.add_argument("--title", required=True)
    p_sg.add_argument("--category", required=True, choices=sorted(_VALID_GOAL_CATEGORIES))
    p_sg.add_argument("--target-value", default="")
    p_sg.add_argument("--target-date", default="")
    p_sg.add_argument("--priority", type=int, default=1)
    p_sg.add_argument("--source-type", default="explicit_management")
    p_sg.add_argument("--status", default="active", choices=("active", "achieved", "paused", "archived"))
    p_sg.add_argument("--currency", default="", help="Company currency, when it is known.")

    p_gl = sub.add_parser("goals", help="List persisted company goals.")
    p_gl.add_argument("--store-dir", required=True)
    p_gl.add_argument("--company-id", required=True)
    p_gl.add_argument("--include-inactive", action="store_true")

    p_in = sub.add_parser("inbox", help="Render the unified One Decision Inbox from SQLite state.")
    p_in.add_argument("--store-dir", required=True)
    p_in.add_argument("--company-id", required=True)
    p_in.add_argument("--mode", default="simple", choices=sorted(_VALID_INTERACTION_MODES))
    p_in.add_argument("--limit", type=int, default=0)

    p_sa = sub.add_parser("source-access", help="Update access_state for connected or case-registered sources without deleting snapshots.")
    p_sa.add_argument("--store-dir", required=True)
    p_sa.add_argument("--company-id", required=True)
    p_sa.add_argument("--access-state", required=True, choices=sorted(_VALID_ACCESS_STATES))
    p_sa.add_argument("--case-id", default="")
    p_sa.add_argument("--source-id", default="")
    p_sa.add_argument("--system", default="")
    p_sa.add_argument("--workspace", default="")
    p_sa.add_argument("--source-locator", default="")
    p_sa.add_argument("--reason", default="")

    p_ls = sub.add_parser("sources", help="List company registered sources with provenance and access status.")
    p_ls.add_argument("--store-dir", required=True)
    p_ls.add_argument("--company-id", required=True)
    p_ls.add_argument("--case-id", default="")

    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            res: dict[str, Any] = FinDetStateStore(args.store_dir, read_only=True).backup_state(args.backup_dir)
        elif args.command == "restore":
            res = FinDetStateStore.restore_state(args.backup_dir, args.target_store_dir)
        elif args.command == "health":
            res = FinDetStateStore(args.store_dir).check_state_health()
        elif args.command == "value-summary":
            res = FinDetStateStore(args.store_dir).value_ledger_summary(args.company_id)
        elif args.command == "record-outcome":
            res = FinDetStateStore(args.store_dir).record_decision_outcome(
                company_id=args.company_id,
                outcome_id=args.outcome_id,
                decision_id=args.decision_id,
                user_decision=args.user_decision,
                action_taken=args.action_taken,
                observed_outcome=args.observed_outcome,
                lesson=args.lesson,
                value_category=args.value_category,
                value_amount=args.value_amount or None,
                currency=args.currency,
                evidence_locator=args.evidence_locator,
            )
        elif args.command == "save-mapping":
            store = FinDetStateStore(args.store_dir)
            try:
                store.load_control_context(args.company_id)
            except FinDataError:
                store.upsert_company(company_id=args.company_id, name=args.company_id, default_currency=args.currency)
            res = store.upsert_semantic_mapping(
                company_id=args.company_id,
                mapping_kind=args.kind,
                scope_key=args.scope_key,
                mapping=json.loads(args.mapping_json),
                source_status=args.source_status,
                provenance=args.provenance,
            )
        elif args.command == "list-mappings":
            res = {
                "company_id": args.company_id,
                "mappings": FinDetStateStore(args.store_dir).get_semantic_mappings(
                    args.company_id, mapping_kind=args.kind,
                ),
            }
        elif args.command == "set-goal":
            store = FinDetStateStore(args.store_dir)
            try:
                store.load_control_context(args.company_id)
            except FinDataError:
                store.upsert_company(company_id=args.company_id, name=args.company_id, default_currency=args.currency)
            res = store.upsert_goal(
                company_id=args.company_id,
                goal_id=args.goal_id,
                title=args.title,
                category=args.category,
                target_value=args.target_value,
                target_date=args.target_date,
                priority=args.priority,
                source_type=args.source_type,
                status=args.status,
            )
        elif args.command == "goals":
            res = {
                "company_id": args.company_id,
                "goals": FinDetStateStore(args.store_dir).get_goals(
                    args.company_id, include_inactive=bool(args.include_inactive),
                ),
            }
        elif args.command == "inbox":
            res = FinDetStateStore(args.store_dir).build_decision_inbox(
                args.company_id,
                mode=args.mode,
                limit=args.limit or None,
            )
        elif args.command == "source-access":
            res = FinDetStateStore(args.store_dir).set_source_access(
                company_id=args.company_id,
                access_state=args.access_state,
                case_id=args.case_id,
                source_id=args.source_id,
                system=args.system,
                workspace=args.workspace,
                source_locator=args.source_locator,
                reason=args.reason,
            )
        elif args.command == "sources":
            res = {
                "company_id": args.company_id,
                "sources": FinDetStateStore(args.store_dir).list_sources(
                    args.company_id, case_id=args.case_id,
                ),
            }
        else:
            raise FinDataError(f"Unsupported command: {args.command}")
    except (FinDataError, OSError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
