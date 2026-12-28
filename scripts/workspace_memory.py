#!/usr/bin/env python3
"""Find recent FinDet work in the authorized workspace from any agent host."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
from collections import Counter
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from finmath import FinDataError, configured_workspace, sha256_file, workspace_write_path

INDEX = ".findet-memory/index.sqlite3"
_SESSION_INDEX: ContextVar[tuple[Path, sqlite3.Connection] | None] = ContextVar("session_index", default=None)
ARTIFACTS = {
    "out_file": "receipt", "report_path": "report", "xlsx_path": "workbook",
    "summary_file": "review_summary", "management_pack": "management_pack",
    "owner_file": "owner_answer",
    "private_file": "private_work", "message_file": "message",
    "close_receipt": "close_receipt", "markdown": "summary", "tracker": "tracker",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    path TEXT PRIMARY KEY, case_id TEXT NOT NULL, company_id TEXT,
    business TEXT, period TEXT, store TEXT, scope TEXT NOT NULL, created_at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, case_path TEXT NOT NULL REFERENCES cases(path),
    at TEXT NOT NULL, action TEXT NOT NULL, tool TEXT, status TEXT,
    summary TEXT NOT NULL, task_id TEXT, artifacts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_recent ON runs(at DESC);
CREATE INDEX IF NOT EXISTS runs_by_case ON runs(case_path, at DESC);
CREATE INDEX IF NOT EXISTS cases_company ON cases(company_id, case_id);
CREATE TABLE IF NOT EXISTS review_events (
    run_id TEXT PRIMARY KEY, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_topics (
    run_id TEXT NOT NULL, topic_id TEXT NOT NULL, details TEXT NOT NULL,
    PRIMARY KEY(run_id,topic_id)
);
CREATE INDEX IF NOT EXISTS reviews_by_topic ON review_topics(topic_id);
CREATE TABLE IF NOT EXISTS replayed_journals (
    path TEXT PRIMARY KEY, stamp TEXT NOT NULL
);
"""


def _index_path(root: Path) -> Path:
    expected = root / INDEX
    path = workspace_write_path(expected, within=root)
    if path != expected or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise FinDataError("FinDet memory needs a regular, private workspace database.")
    return path


def _temporary_db(root: Path) -> sqlite3.Connection | None:
    state = _SESSION_INDEX.get()
    return state[1] if state and state[0] == root else None


@contextmanager
def _index_db(root: Path, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    temporary = _temporary_db(root)
    if temporary is not None:
        temporary.row_factory = None
        yield temporary
        return
    path = _index_path(root)
    if write:
        path.parent.mkdir(mode=0o700, exist_ok=True)
    with closing(sqlite3.connect(str(path) if write else f"{path.as_uri()}?mode=ro",
                                 uri=not write, timeout=2 if write else 5)) as conn:
        yield conn


def single_unindexed_case(root: Path, case_id: str | None = None) -> bool:
    return not _index_path(root).exists() and (bool(case_id) or len(default_cases(root)) == 1)


def index_directory_readable(root: Path) -> bool:
    """A sandbox may see the private directory without permission to list its contents."""
    try:
        parent = _index_path(root).parent
        if parent.is_dir():
            next(parent.iterdir(), None)
    except PermissionError:
        return False
    return True


@contextmanager
def journal_view(root: Path, cases: list[Path]) -> Iterator[None]:
    """Recover a scoped handoff from accessible originals without a second on-disk index."""
    if configured_workspace() != root or not cases or _SESSION_INDEX.get():
        raise FinDataError("Select the original workspace and case before reading its journal.")
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("PRAGMA temp_store=MEMORY")
        token = _SESSION_INDEX.set((root, conn))
        try:
            if recover_index(root, cases)["status"] != "indexed":
                raise FinDataError("Unable to reconstruct the handoff. Check the selected case journal.")
            yield
        finally:
            _SESSION_INDEX.reset(token)


def _relative(value: Any, base: Path) -> str | None:
    if not isinstance(value, (str, Path)) or not value:
        return None
    try:
        path = (base / value).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    return path.relative_to(base).as_posix() if path.is_relative_to(base) else None


def _one_line(value: Any) -> str | None:
    if isinstance(value, str):
        return " ".join(value.split())[:240] or None
    return None


def indexable(record: dict[str, Any]) -> bool:
    action = record.get("action")
    return isinstance(action, str) and (
        action.startswith("verify_") or action in {
            "analysis", "map_table", "triage", "generate_report", "review_report", "prepare_brief",
            "department_review", "department_review_cycle",
        }
    )


def _file_stamp(path: Path) -> list[int] | None:
    try:
        if path.is_file():
            stat = path.stat()
            return [stat.st_size, stat.st_mtime_ns]
    except OSError:
        pass
    return None


def owner_answer_path(case: Path, record: dict[str, Any]) -> Path:
    """Resolve reviewed answers in this case only, including legacy absolute journal entries."""
    digest = record.get("owner_sha256")
    saved = record.get("owner_file")
    if (not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest)
            or not isinstance(saved, str)):
        raise FinDataError("Check the original reviewed answer and its checksum.")
    relative = Path("reports") / f"owner-{digest[:16]}.txt"
    # Never open a historical absolute path. Only the hash-derived local name
    # can be reused and callers must verify its full digest before relying on it.
    old = Path(saved.replace("\\", "/"))
    if old.parts[-2:] != relative.parts or _relative(relative, case) != relative.as_posix():
        raise FinDataError("Recover the original answer inside this case's reports folder.")
    return case / relative


def _artifacts(case: Path, record: dict[str, Any]) -> list[dict[str, Any]]:
    outputs = record.get("outputs")
    if not isinstance(outputs, dict):
        outputs = {}
    values = {key: outputs.get(key) or record.get(key) for key in ARTIFACTS}
    if (record.get("tool") == "finance_department.py" and not values["management_pack"]
            and (rel := _relative(values["out_file"], case)) and rel.startswith("working/finance-close/")):
        # Earlier department runs link their management pack only from the receipt.
        receipt = case / rel
        stamp = _file_stamp(receipt)
        if stamp and stamp[0] <= 1024 * 1024:
            try:
                run = json.loads(receipt.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                run = None
            if isinstance(run, dict):
                values.update({key: run.get(key) for key in ("management_pack", "close_receipt")})
    found = []
    for key, kind in ARTIFACTS.items():
        if kind == "owner_answer":
            if record.get("action") != "review_report" or record.get("passed") is not True:
                continue
            try:
                values[key] = owner_answer_path(case, record)
            except FinDataError:
                continue
        if rel := _relative(values[key], case):
            # Only generated files belong here. Original evidence has its own manifest.
            if rel == "." or Path(rel).parts[0] in {"evidence", ".findet-memory"}:
                continue
            artifact = {"kind": kind, "relative": rel, "stamp": _file_stamp(case / rel)}
            if kind in {"message", "private_work"}:
                artifact["sha256"] = record.get("message_sha256" if kind == "message" else "private_sha256")
            if kind == "owner_answer":
                artifact["sha256"] = record["owner_sha256"]
                if record.get("answer_scope"):
                    artifact["answer_scope"] = record["answer_scope"]
            found.append(artifact)
    return found


def record_case(case: Path, manifest: dict[str, Any], journal: Iterable[dict[str, Any]] = ()) -> str:
    """Index after the case commits. Its own journal can recover a missed write."""
    try:
        root = configured_workspace()
        if root is None or not (case_path := _relative(case, root)):
            return "workspace_required"
        case = root / case_path
        meta = manifest.get("case_meta", {})
        scope = meta.get("review_scope", {})
        with _index_db(root, write=True) as conn, conn:
            conn.executescript(SCHEMA)
            conn.execute(
                """INSERT INTO cases VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET case_id=excluded.case_id,
                company_id=excluded.company_id, business=excluded.business,
                period=excluded.period, store=excluded.store, scope=excluded.scope,
                created_at=excluded.created_at""",
                (case_path, manifest["case_id"], manifest.get("company_id"), _one_line(meta.get("business")),
                 _one_line(meta.get("period")), _relative(manifest.get("store_dir"), root),
                 json.dumps({key: scope[key] for key in ("entity_id", "currency", "jurisdiction", "registration_id", "period") if key in scope}),
                 meta.get("created_at")),
            )
            for record in journal:
                if not indexable(record):
                    continue
                action = record["action"]
                at = record.get("timestamp") or record.get("ts") or ""
                tool = _one_line(record.get("tool"))
                summary = _one_line(record.get("summary")) or f"Ran {tool or action}."
                status = _one_line(record.get("status"))
                if action == "review_report":
                    passed = record.get("passed")
                    status = ("passed" if passed else "failed") if isinstance(passed, bool) else None
                elif action == "generate_report" and status is None:
                    status = "partial_report" if record.get("xlsx_status") == "failed" else "reported"
                parts = json.dumps(list(record.items()), default=str, ensure_ascii=False)
                run_key = record.get("memory_run_id") or hashlib.sha256(parts.encode("utf-8")).hexdigest()
                run_id = f"{case_path}:{run_key}"
                if record.get("review_events"):
                    # A missed lead may be indexed after its assessment. On full
                    # replay restore event order from the journal, not run insertion time.
                    conn.execute("INSERT OR REPLACE INTO review_events VALUES (?,?)",
                                 (run_id, json.dumps(record["review_events"])))
                for review in (record.get("objectives") or {}).values() if isinstance(record.get("objectives"), dict) else ():
                    if not isinstance(review, dict) or not isinstance(review.get("question"), str):
                        continue
                    question = " ".join(review["question"].split()).casefold()
                    if review.get("supporting_check"):
                        question += "\0" + review["task_id"]
                    topic = hashlib.sha256(question.encode()).hexdigest()[:24]
                    details = {key: review[key] for key in ("question", "verify", "challenge", "task_id", "next_input",
                                                            "next_check", "decision_id", "request_ref", "recommendation",
                                                            "facts", "fact_ids", "impact", "status", "source_version", "supporting_check",
                                                            "unverified_patterns", "verify_pattern") if key in review}
                    conn.execute("INSERT OR IGNORE INTO review_topics VALUES (?,?,?)",
                                 (run_id, topic, json.dumps(details)))
                previous = conn.execute("SELECT artifacts FROM runs WHERE id=?", (run_id,)).fetchone()
                if previous:
                    if record.get("owner_file") and record.get("passed") is True:
                        saved = json.loads(previous[0])
                        if not any(item["kind"] == "owner_answer" for item in saved):
                            saved.extend(item for item in _artifacts(case, record) if item["kind"] == "owner_answer")
                            conn.execute("UPDATE runs SET artifacts=? WHERE id=?", (json.dumps(saved), run_id))
                    continue
                artifacts = _artifacts(case, record)
                conn.execute(
                    "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (run_id, case_path, at, action, tool, status, summary, _one_line(record.get("task_id")),
                     json.dumps(artifacts)),
                )
    except (FinDataError, OSError, sqlite3.Error, RuntimeError):
        return "pending_reindex"
    return "indexed"


def review_events(root: Path, case_path: str) -> list[dict[str, Any]]:
    """Read only this case's projected review stream, including temporary recovery indexes."""
    with _index_db(root) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='review_events'").fetchone():
            return []
        rows = conn.execute("""SELECT e.payload FROM runs r JOIN review_events e ON e.run_id=r.id
                               WHERE r.case_path=? ORDER BY e.rowid""", (case_path,))
        return [item for row in rows for item in json.loads(row[0])]


def _locate(case: Path, artifact: dict[str, Any]) -> dict[str, Any]:
    relative = _relative(artifact["relative"], case)
    path = case / artifact["relative"]
    stamp = _file_stamp(path) if relative == artifact["relative"] else None
    status = "missing"
    if stamp:
        status = "located" if artifact["stamp"] in (None, stamp) else "changed"
        if artifact["kind"] in {"owner_answer", "message", "private_work"}:
            try:
                valid = (artifact["kind"] != "owner_answer" or stamp[0] <= 32768) and path.stat().st_nlink == 1
                status = "located" if valid and sha256_file(path) == artifact.get("sha256") else "changed"
            except OSError:
                status = "missing"
    return {"kind": artifact["kind"], "path": str(path), "status": status}


def _task_overview(root: Path, case: Path) -> dict[str, Any]:
    path = case / "tasks.json"
    if not _relative(path, case) or not _relative(path, root):
        return {"status": "unavailable"}
    stamp = _file_stamp(path)
    if not stamp:
        return {"status": "unavailable"}
    if stamp[0] > 512 * 1024:
        return {"status": "open_taskboard_for_details"}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        tasks = doc["tasks"]
        counts = Counter(row["status"] for row in tasks)
        active = [row for row in tasks if row["status"] in {"pending", "in_progress", "blocked", "insufficient_evidence"}]
        active.sort(key=lambda row: datetime.fromisoformat(row["due_at"]).timestamp() if row.get("due_at") else float("inf"))
        preview = []
        for row in active:
            preview.append({key: _one_line(row.get(key)) for key in ("id", "status", "title", "blocker", "owner", "due_at")})
            if len(preview) == 3:
                break
        workflow = doc.get("workflow", {})
        pending = [ref for ref, item in workflow.get("actions", {}).items() if item.get("status") == "unconfirmed"]
        return {"status": "available", "counts": dict(counts), "active": preview,
                "reminders_enabled": bool(workflow.get("enabled")), "unconfirmed_handoffs": pending[:3]}
    except (OSError, TypeError, KeyError, ValueError):
        return {"status": "unavailable"}


def case_paths_for_period(root: Path, company_id: str, period: str) -> list[Path]:
    """Find candidate cases. Callers verify the case manifest before accessing evidence."""
    path = _index_path(root)
    if not path.is_file():
        return []
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
        rows = conn.execute("SELECT path FROM cases WHERE company_id = ? AND period = ? ORDER BY path", (company_id, period))
        return [root / row[0] for row in rows if _relative(root / row[0], root) == row[0]]


def case_directory(root: Path, company_id: str | None = None) -> list[dict[str, Any]]:
    """Resolve identity before paging history. A provisional case never implies shared ownership."""
    if _temporary_db(root) is None and not _index_path(root).is_file():
        return []
    with _index_db(root) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("""SELECT path,case_id,company_id,period,business,scope,store FROM cases
            WHERE ? IS NULL OR company_id=? ORDER BY period DESC, created_at DESC, rowid DESC""",
                            (company_id, company_id))
        return [{**dict(row), "scope": json.loads(row["scope"])} for row in rows]


def review_directory(root: Path, business: str) -> list[dict[str, Any]]:
    """A missed index write must not hide a prior decision in the configured workspace."""
    from case_manager import read_json, same_company

    rows = case_directory(root)
    if not business.strip() or _temporary_db(root) is not None or configured_workspace() != root:
        return rows
    indexed = {root / row["path"] for row in rows}
    missing = []
    for case in default_cases(root):
        if case in indexed or not (case / "investigation-log.jsonl").is_file():
            continue
        manifest = read_json(workspace_write_path(case / "evidence-manifest.json", within=case))
        if same_company(str(manifest.get("case_meta", {}).get("business") or ""), business):
            missing.append(case)
    if missing:
        with journal_view(root, missing):
            rows.extend(case_directory(root))
    return rows


def department_cases(root: Path, company_id: str) -> set[str]:
    """Locate prior department runs in the rebuildable index. The caller selects the exact scope."""
    with _index_db(root) as conn:
        return {row[0] for row in conn.execute(
            """SELECT DISTINCT r.case_path FROM runs r JOIN cases c ON c.path=r.case_path
               WHERE c.company_id=? AND r.tool='finance_department.py' AND r.action='analysis'""", (company_id,))}


def latest_checked_answer(root: Path, relative_case: str) -> dict[str, Any] | None:
    """Read one verified local artifact, even for reviews without a transaction topic."""
    with _index_db(root) as conn:
        row = conn.execute("""SELECT r.artifacts, r.at, r.id FROM runs r
            WHERE r.case_path=? AND r.action='review_report' AND EXISTS (
                SELECT 1 FROM json_each(r.artifacts) WHERE json_extract(value,'$.kind')='owner_answer')
            ORDER BY r.at DESC, r.rowid DESC LIMIT 1""", (relative_case,)).fetchone()
        question = None
        if row and conn.execute("SELECT 1 FROM sqlite_master WHERE name='review_topics'").fetchone():
            question = conn.execute("SELECT json_extract(details, '$.question') FROM review_topics WHERE run_id=? LIMIT 1",
                                    (row[2],)).fetchone()
    if not row:
        return None
    artifact = next(a for a in json.loads(row[0]) if a["kind"] == "owner_answer")
    case = root / relative_case
    unavailable = {"status": "review_required", "at": row[1]}
    try:
        path = owner_answer_path(case, {"owner_file": artifact["relative"], "owner_sha256": artifact["sha256"]})
        if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > 32768:
            return unavailable
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != artifact["sha256"]:
            return unavailable
        lines = raw.decode("utf-8-sig").splitlines()
    except (FinDataError, OSError, UnicodeError):
        return unavailable
    excerpt: list[str] = []
    remaining = 640
    for line in lines:
        if len(line) > remaining:
            break
        excerpt.append(line)
        remaining -= len(line) + 1
    return {"status": "located", "at": row[1], "file": str(path), "excerpt": "\n".join(excerpt),
            **({"question": question[0][:240]} if question and question[0] else {}),
            "answer_scope": artifact.get("answer_scope"),
            "truncated": len(lines) > len(excerpt)}


def review_topics(root: Path, directory: list[dict[str, Any]], focus: str | None = None,
                  offset: int = 0) -> list[dict[str, Any]]:
    """Only match exact handles within an already resolved company scope. Keep historical runs on disk."""
    if not directory:
        return []
    with _index_db(root) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='review_topics'").fetchone():
            return []
        rows = conn.execute("""
            WITH ranked AS (
                SELECT t.topic_id, c.case_id, t.details, r.at, r.id AS run_id,
                       ROW_NUMBER() OVER (PARTITION BY t.topic_id ORDER BY r.at DESC, r.rowid DESC) AS n
                FROM review_topics t JOIN runs r ON t.run_id=r.id JOIN cases c ON c.path=r.case_path
                WHERE c.path IN (SELECT value FROM json_each(?)) AND (? IS NULL OR t.topic_id=?)
            ) SELECT topic_id, case_id, details, r.case_path, r.artifacts FROM ranked
              JOIN runs r ON r.id=ranked.run_id WHERE n=1 ORDER BY ranked.at DESC, topic_id LIMIT 4 OFFSET ?
            """, (json.dumps([r["path"] for r in directory]), focus, focus, offset))
        results = []
        for key, case, details, path, artifacts in rows:
            item = {"id": key, "case_id": case, **json.loads(details)}
            answer = next((a for a in json.loads(artifacts) if a["kind"] == "owner_answer"), None)
            if answer:
                located = _locate(root / path, answer)
                if located["status"] == "located":
                    item["owner_file"] = located["path"]
                else:
                    item["answer_status"] = located["status"]
            results.append(item)
        return results


def default_cases(root: Path) -> list[Path]:
    candidates: list[Path] = []
    for name in ("findet-cases", ".findet-cases"):
        folder = workspace_write_path(root / name, within=root)
        if folder != root / name:
            raise FinDataError("Use a regular case folder in the authorized workspace.")
        candidates.extend(sorted(path.parent for path in folder.glob("*/evidence-manifest.json")
                                 if path.resolve() == path and path.stat().st_nlink == 1))
    if (root / "evidence-manifest.json").is_file():
        candidates.insert(0, root)
    return candidates


def _journal_stamp(case: Path) -> str:
    path = workspace_write_path(case / "investigation-log.jsonl", within=case)
    if path != case / "investigation-log.jsonl" or not path.is_file() or path.stat().st_nlink != 1:
        raise FinDataError("Recover the original local journal before rebuilding history.")
    stat = path.stat()
    return json.dumps([stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns])


def changed_journals(root: Path, directory: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """This cache skips redundant index replay only. Originals and task state are checked separately."""
    if not directory:
        return []
    with _index_db(root) as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='replayed_journals'").fetchone():
            return directory
        stamps = dict(conn.execute("SELECT path, stamp FROM replayed_journals WHERE path IN (SELECT value FROM json_each(?))",
                                   (json.dumps([r["path"] for r in directory]),)))
    return [r for r in directory if (root / r["path"] / "investigation-log.jsonl").is_file()
            and stamps.get(r["path"]) != _journal_stamp(root / r["path"])]


def recover_index(root: Path, candidates: list[Path]) -> dict[str, Any]:
    from case_manager import _read_jsonl, read_json, rebind_company_store
    results = []
    for candidate in candidates:
        try:
            case = workspace_write_path(candidate, within=root)
            workspace_write_path(case / "evidence-manifest.json", within=case)
            moved = rebind_company_store(case, root) if _temporary_db(root) is None else ""
            manifest = read_json(workspace_write_path(case / "evidence-manifest.json", within=case))
            stamp = _journal_stamp(case)
            journal = _read_jsonl(case / "investigation-log.jsonl")
            status = record_case(case, manifest, journal)
            if status == "indexed" and _journal_stamp(case) == stamp:
                with _index_db(root, write=True) as conn, conn:
                    conn.execute("INSERT OR REPLACE INTO replayed_journals VALUES (?, ?)",
                                 (case.relative_to(root).as_posix(), stamp))
            results.append({"status": status, "case_dir": str(case), **({"company_store": moved} if moved else {}), **({"warning":
                            f"This case points to a company store that is not in this workspace: {manifest['store_dir']}. Its goals, decisions and "
                            "tasks are not shown. Copy that store into the workspace and reindex."} if moved == "missing" else {})})
        except (FinDataError, OSError, ValueError, sqlite3.Error) as exc:
            results.append({"status": "pending_reindex", "case_dir": str(candidate), "error": str(exc)})
    status = "pending_reindex" if any(item["status"] != "indexed" for item in results) else "indexed"
    return {"status": status, "cases": results}


# Keep the established numbered Markdown format. Agent notes are never checked facts.
_NOTE_LIMIT = 256 * 1024


def _notes_directory(root: Path, company: str) -> Path:
    if not root.is_absolute() or not root.is_dir() or root.resolve() != root or ".." in root.parts:
        raise ValueError("Use an existing absolute private folder without redirection.")
    configured = os.environ.get("FINDET_WORKSPACE", "").strip()
    if configured and (not Path(configured).is_absolute() or not root.is_relative_to(Path(configured).resolve())):
        raise ValueError("Outside FINDET_WORKSPACE.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", company) or re.fullmatch(
        r"con|prn|aux|nul|com[0-9]|lpt[0-9]", company
    ):
        raise ValueError("Reuse a stable lowercase company ID with letters, digits, hyphens or underscores.")
    folder = root / "Finance history" / company
    for path in (folder.parent, folder):
        if path.is_symlink() or path.resolve() != path or (path.exists() and not path.is_dir()):
            raise ValueError("Invalid or redirected history folder.")
    for path in (folder, *folder.parents):
        if (path / "evidence-manifest.json").exists() or path.name.casefold() == "findet-cases":
            raise ValueError("Use the original managed case.")
    from case_manager import check_safe_private_dir
    check_safe_private_dir(folder)
    return folder


def _read_note(path: Path, title: str) -> tuple[str, str]:
    if path.is_symlink() or path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(f"Missing or redirected note {path.name}.")
    with path.open("rb") as source:
        data = source.read(_NOTE_LIMIT + 1024)
    content, _, footer = data.rpartition(b"\n<!-- sha256 ")
    digest = hashlib.sha256(content).hexdigest()
    if (len(data) >= _NOTE_LIMIT + 1024 or footer != f"{digest} -->\n".encode()
            or not content.startswith(title.encode())):
        raise ValueError(f"Damaged or misplaced note {path.name}. Check the original private copy.")
    return content.decode("utf-8"), digest


def _task_entries(note: str) -> list[tuple[str, str, str]]:
    rows = []
    seen = set()
    for line in note.splitlines():
        if not line.strip():
            continue
        parts = [part.strip() for part in line.split("|", 2)]
        if len(parts) != 3 or not all(parts) or parts[0] not in {"started", "done", "blocked", "failed", "deferred"}:
            raise ValueError("Use one line per task: started/done/blocked/failed/deferred | task | result or next step.")
        status, task, result = parts
        if len(task) > 120 or task.casefold() in seen:
            raise ValueError("Give each task a distinct short name in this update.")
        seen.add(task.casefold())
        rows.append((status, task, result))
    return rows


def _note_history(folder: Path, company: str, work: bool) -> list[str]:
    if work:
        folder = folder / "work"
        if folder.is_symlink() or folder.resolve() != folder:
            raise ValueError("Redirected work history.")
    previous = "none"
    records: list[str] = []
    paths = sorted(p for p in folder.iterdir() if p.suffix.casefold() == ".md") if folder.exists() else []
    for number, path in enumerate(paths, 1):
        if path.name != f"{number:08d}.md":
            raise ValueError(f"Unexpected file or missing revision {number}. Inspect {folder}.")
        text, previous = _read_note(path, _note_title(company, number, previous, work))
        records.append(text)
    return records


def _note_title(company: str, number: int, previous: str, work: bool) -> str:
    label = "work / " if work else ""
    return f"# {company} / {label}{number}\n\nPrevious: {previous}\n"


def _work_rows(records: list[str]) -> Iterator[tuple[int, str, str, str, str, str, str]]:
    for number, text in enumerate(records, 1):
        _, header, body = text.split("\n\n", 2)
        meta = dict(line.split(": ", 1) for line in header.splitlines())
        for status, task, result in _task_entries(body):
            yield number, meta["Saved UTC"], meta["Period"], meta["Review"], task, status, result


def _follow_up(body: str) -> Iterator[tuple[str, str, str]]:
    """Only explicit review checklists carry state. Never infer tasks from prose."""
    active = False
    seen: set[str] = set()
    for line in body.splitlines():
        if line.startswith("#"):
            active = line.strip() == "## Follow-up"
        if not active or not line.startswith("- ["):
            continue
        match = re.fullmatch(r"- \[([ xX])\] (.+?)\|(.+)", line)
        if not match:
            raise ValueError("Use - [ ] reference | next step or - [x] reference | proof under ## Follow-up.")
        mark, task, detail = (value.strip() for value in match.groups())
        if not task or not detail or len(task) > 120 or task.casefold() in seen:
            raise ValueError("Give each follow-up a distinct short reference and a next step or proof.")
        seen.add(task.casefold())
        yield "done" if mark else "started", task, detail


def _save_note(root: Path, company: str, period: str, after: int, *, new_company: bool = False) -> None:
    """Publish one verified revision without overwriting concurrent or earlier work."""
    folder = _notes_directory(root, company)
    history = _note_history(folder, company, False)
    if len(history) != after:
        raise ValueError("History changed. Read the latest revision before writing.")
    if (not history and not (folder / "work").exists() and not new_company and folder.parent.exists()
            and any(other != folder and other.is_dir() for other in folder.parent.iterdir())):
        raise ValueError("Check the authorized Finance history for an existing company ID first. "
                         "Use --new-company only for a confirmed distinct company.")
    if not period.strip() or not period.isprintable() or len(period) > 100:
        raise ValueError("Specify the reporting period on one line.")
    raw = sys.stdin.buffer.read(_NOTE_LIMIT + 1)
    body = raw.decode("utf-8-sig").strip()
    if not body or len(raw) > _NOTE_LIMIT or "\x00" in body:
        raise ValueError("Supply a nonempty UTF-8 note up to 256 KiB on standard input.")
    checklist = "Checklist: 1\n" if list(_follow_up(body)) else ""
    previous = hashlib.sha256(history[-1].encode()).hexdigest() if history else "none"
    title = _note_title(company, after + 1, previous, False)
    timestamp = datetime.now(timezone.utc).isoformat()
    content = f"{title}Period: {period}\nSaved UTC: {timestamp}\n{checklist}\n{body}\n".encode()
    digest = hashlib.sha256(content).hexdigest()
    target = folder / f"{after + 1:08d}.md"
    workspace_write_path(target, within=root)
    folder.mkdir(parents=True, exist_ok=True)
    _notes_directory(root, company)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content + f"\n<!-- sha256 {digest} -->\n".encode())
            stream.flush()
            os.fsync(stream.fileno())
        # Windows rename and POSIX link refuse an existing destination.
        if os.name == "nt":
            temporary.rename(target)
        else:
            os.link(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    if _read_note(target, title)[1] != digest:
        raise ValueError("Readback failed. Check the private history before retrying.")


def earlier_notes(root: Path, company: str, *, open_only: bool = False) -> dict[str, object]:
    """Read a bounded handoff from the original notes. Never promote text to case evidence."""
    folder = _notes_directory(root, company)
    notes = _note_history(folder, company, False)
    work = _note_history(folder, company, True)
    result: dict[str, object] = {
        "company": company, "folder": str(folder), "revision": len(notes), "work_revision": len(work),
        "source": "agent_notes", "verified_case_evidence": False,
    }
    if notes:
        _, header, body = notes[-1].split("\n\n", 2)
        meta = dict(line.split(": ", 1) for line in header.splitlines())
        result.update(summary_file=str(folder / f"{len(notes):08d}.md"), period=meta["Period"],
                      saved_utc=meta["Saved UTC"], preview=body[:480], truncated=len(body) > 480)
    else:
        result["identity_check"] = "No summary for this exact ID. Check authorized history and cases before starting."
    current: dict[tuple[str, ...], dict[str, object]] = {}
    for n, saved, period, review, task, state, detail in _work_rows(work):
        key = (review, task.casefold())
        current.pop(key, None)
        current[key] = {
            "revision": n, "saved_utc": saved, "period": period, "review": review, "task": task,
            "state": state, "result": detail, "truncated": False,
        }
    for n, text in enumerate(notes, 1):
        _, header, body = text.split("\n\n", 2)
        if "Checklist: 1" not in header.splitlines():
            continue  # Older free-form notes never declared task state.
        meta = dict(line.split(": ", 1) for line in header.splitlines())
        for state, task, detail in _follow_up(body):
            note_key = (task.casefold(),)  # Distinct from legacy (review, task) keys.
            current.pop(note_key, None)
            current[note_key] = {
                "revision": n, "saved_utc": meta["Saved UTC"], "period": meta["Period"],
                "review": "note", "task": task, "state": state, "result": detail,
                "truncated": False, "file": str(folder / f"{n:08d}.md"),
            }
    # Retain recency within each group. A later success on an unrelated task
    # must not bury a blocker or make an incomplete handoff appear complete.
    recent = list(reversed(current.values()))
    unfinished = [task for task in recent if task["state"] != "done"]
    preview = unfinished if open_only else unfinished[:5]
    if not open_only and len(preview) < 5:
        preview.extend([task for task in recent if task["state"] == "done"][:5 - len(preview)])
    if not open_only:
        for item in preview:
            if len(str(item["result"])) > 240:
                item.update(result=str(item["result"])[:240], truncated=True)
    if notes and not current:
        result["check_summary"] = "No tracked tasks. Read the notes for decisions and outstanding work."
    result["tasks"] = preview
    result["unfinished_count"] = len(unfinished)
    result["unfinished_omitted"] = max(0, len(unfinished) - len(preview))
    result["task_count"] = len(current)
    return result


def recent(root: Path, *, company_id: str | None, case_id: str | None, limit: int,
           artifact_kind: str | None = None, compact: bool = False) -> dict[str, Any]:
    result: dict[str, Any] = {"workspace": str(root), "cases": [], "runs": []}
    if _temporary_db(root) is None and not _index_path(root).is_file():
        return {**result, "status": "empty"}
    scope = {"company_id": company_id, "case_id": case_id}
    with _index_db(root) as conn:
        conn.row_factory = sqlite3.Row
        runs = conn.execute(
            """SELECT r.*, c.case_id, c.company_id, c.period, c.scope
            FROM runs r JOIN cases c ON c.path=r.case_path
            WHERE (:company_id IS NULL OR c.company_id = :company_id)
                AND (:case_id IS NULL OR c.case_id = :case_id)
                AND (:artifact_kind IS NULL OR EXISTS (
                    SELECT 1 FROM json_each(r.artifacts) WHERE json_extract(value, '$.kind') = :artifact_kind
                ))
            ORDER BY r.at DESC, r.rowid DESC LIMIT :limit""",
            {**scope, "artifact_kind": artifact_kind, "limit": limit},
        ).fetchall()
        cases = conn.execute(
            """SELECT c.* FROM cases c
            WHERE (:company_id IS NULL OR c.company_id = :company_id)
                AND (:case_id IS NULL OR c.case_id = :case_id)
            ORDER BY COALESCE((SELECT MAX(at) FROM runs WHERE case_path=c.path), c.created_at) DESC, c.path
            LIMIT :limit""",
            {**scope, "limit": limit},
        ).fetchall()
        stores = [row["store"] for row in conn.execute(
            """SELECT DISTINCT c.store FROM cases c
            WHERE c.company_id = :company_id AND (:case_id IS NULL OR c.case_id = :case_id)
                AND c.store IS NOT NULL
            ORDER BY c.store LIMIT 2""", scope,
        )] if company_id else []
    for row in runs:
        if compact:
            attempt = {key: row[key] for key in ("action", "tool", "at", "status", "case_id", "period", "task_id", "summary")}
            if not result["runs"]:
                artifacts = json.loads(row["artifacts"])
                attempt["artifacts"] = [_locate(root / row["case_path"], item) for item in artifacts[:3]]
                attempt["artifact_count"] = len(artifacts)
            result["runs"].append(attempt)
            continue
        run = {key: row[key] for key in ("case_id", "company_id", "period", "at", "action", "tool", "status", "summary", "task_id")}
        run["scope"] = json.loads(row["scope"])
        run["artifacts"] = [_locate(root / row["case_path"], item) for item in json.loads(row["artifacts"])]
        result["runs"].append(run)
    for row in cases:
        case = root / row["path"]
        item = {key: row[key] for key in ("case_id", "company_id", "business", "period")}
        item.update(case_dir=str(case), scope=json.loads(row["scope"]), taskboard=str(case / "tasks.json"))
        if row["store"]:
            item["store_dir"] = str(root / row["store"])
        result["cases"].append(item)
    status = "found" if cases else "empty"
    if cases and artifact_kind and not runs:
        status = "artifact_not_found"
    if compact:
        return {**result, "status": status}
    if case_id and len(cases) == 1:
        result["task_overview"] = _task_overview(root, root / cases[0]["path"])
    if company_id:
        from state_store import DB_FILENAME, FinDetStateStore

        if len(stores) == 1:
            store = root / stores[0]
            db = store / DB_FILENAME
            if db.is_file() and _relative(db, root) == (Path(stores[0]) / DB_FILENAME).as_posix():
                try:
                    owner = FinDetStateStore(store, read_only=True)
                    case_scope = json.loads(cases[0]["scope"]) if case_id and len(cases) == 1 else None
                    context = owner.load_control_context(company_id, include_source_details=False, review_scope=case_scope)
                    result["company_context"] = {
                        key: context[key] for key in ("company", "active_goals", "open_decisions", "open_information_needs",
                                                      "stale_source_count", "open_control_gap_count", "control_history")
                    }
                    if case_id and len(cases) == 1:
                        case_scope = json.loads(cases[0]["scope"])
                        if case_scope.get("period") and owner.schema_version() >= 7:
                            result["finance_topics"] = owner.topic_summary(company_id, case_scope)
                        if owner.schema_version() >= 9:
                            directory = owner.resource_summary(company_id, case_id, case_scope)
                            if directory["count"]:
                                result["resource_directory"] = directory
                        if case_scope.get("entity_id") and case_scope.get("currency") and cases[0]["period"] and owner.schema_version() >= 11:
                            result["saved_facts"] = owner.load_recent_facts(
                                company_id, entity=case_scope["entity_id"], period=cases[0]["period"],
                                currency=case_scope["currency"], jurisdiction=case_scope.get("jurisdiction", ""),
                                registration_id=case_scope.get("registration_id"),
                            )
                except (FinDataError, OSError, sqlite3.Error):
                    result["company_context_status"] = "company_state_unavailable"
        elif stores:
            result["company_context_status"] = "select_a_case_for_company_state"
    return {**result, "status": status}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    note = commands.add_parser("note", help="Read a routine summary, or save UTF-8 stdin with --after and --period.")
    note.add_argument("--company-id", required=True)
    note.add_argument("--after", type=int)
    note.add_argument("--period")
    note.add_argument("--new-company", action="store_true", help="Confirm a separate company on first save.")
    note.add_argument("--open", action="store_true", help="Read all unfinished tasks for this company.")
    lookup = commands.add_parser("recent", help="List recent case work and artifact locations.")
    lookup.add_argument("--company-id")
    lookup.add_argument("--case-id")
    lookup.add_argument("--limit", type=int, choices=range(1, 21), default=5)
    lookup.add_argument("--artifact", choices=sorted(set(ARTIFACTS.values())))
    rebuild = commands.add_parser("reindex", help="Recover saved work from an existing case journal.")
    rebuild.add_argument("--case-dir", type=Path, help="Case folder. Default: findet-cases directly under the workspace.")
    args = parser.parse_args()
    try:
        root = configured_workspace()
        if root is None:
            raise FinDataError("Set FINDET_WORKSPACE to the authorized FinDet workspace.")
        if args.command == "note":
            if args.new_company and args.after != 0:
                raise ValueError("--new-company is only for a confirmed first save with --after 0.")
            if args.open and args.after is not None:
                raise ValueError("--open is read-only.")
            if (args.after is None) != (args.period is None):
                raise ValueError("Supply both --after and --period to save, or neither to read.")
            if args.after is not None:
                earlier_notes(root, args.company_id)
                _save_note(root, args.company_id, args.period, args.after, new_company=args.new_company)
            print(json.dumps(earlier_notes(root, args.company_id, open_only=args.open)))
            return 0
        if args.command == "recent":
            data = recent(root, company_id=args.company_id, case_id=args.case_id, limit=args.limit, artifact_kind=args.artifact)
        else:
            recovered = recover_index(root, [args.case_dir] if args.case_dir else default_cases(root))
            data = recovered["cases"][0] if args.case_dir else recovered
            if not recovered["cases"]:
                data["status"] = "empty"
        print(json.dumps(data, ensure_ascii=False))
        return 0 if data["status"] != "pending_reindex" else 2
    except (FinDataError, OSError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
