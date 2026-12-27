"""Project saved department work into a private, readable company report."""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from finmath import FinDataError, atomic_write_text, configured_workspace, workspace_write_path

Row = dict[str, Any]


def _block(lines: list[str], label: str, value: Any) -> None:
    if not value:
        return
    # Indent all record text as literal data. Never render an embedded image or link.
    content = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
    lines.extend([label, "", *("    " + s for s in content.splitlines()), ""])


def entries(root: Path | None, business: str, case: Path | None = None) -> Iterator[tuple[Path, Row]]:
    """One verified journal reader for resumption, due work and the company report."""
    from case_manager import _read_jsonl, read_json, same_company
    from workspace_memory import review_directory

    paths = {case} if case else set()
    if root and business.strip() and (case is None or case.is_relative_to(root)):
        for item in review_directory(root, business):
            if not same_company(str(item.get("business") or ""), business):
                continue
            candidate = root / item["path"]
            if candidate.resolve() != candidate or not candidate.is_relative_to(root):
                continue
            manifest = candidate / "evidence-manifest.json"
            if manifest.is_file() and manifest.resolve() == manifest and manifest.stat().st_nlink == 1:
                owner = read_json(manifest).get("case_meta", {}).get("business")
                if owner and same_company(str(owner), business):
                    paths.add(candidate)
    for folder in sorted(paths):
        log = folder / "investigation-log.jsonl"
        if not log.is_file():
            continue
        if log.resolve() != log or log.stat().st_nlink != 1:
            raise FinDataError("Recover the original case journal before consolidating.")
        for event in _read_jsonl(log):
            if isinstance(event, dict) and event.get("action") in ("department_review_cycle", "department_review", "analysis"):
                yield folder, event


def _display(value: Any, figures: dict[str, str]) -> Any:
    """Render narrative values for this review only. Keep raw keys, references and journal facts intact."""
    if isinstance(value, dict):
        return {k: v if k in {"file", "files", "reply_file", "locator", "owner_recommendation", "definition"}
                else _display(v, figures) for k, v in value.items()}
    if isinstance(value, list):
        return [_display(v, figures) for v in value]
    if isinstance(value, str):
        return re.sub(r"\{([^{}\n]+)\}", lambda m: figures.get(
            m[1].strip().casefold(), f"[unresolved figure: {m[1]}]"), value)
    return value


def publish(case: Path) -> Row:
    """Always derive from journals. A report never grants approval or replaces evidence."""
    from case_manager import read_json

    case = workspace_write_path(case)
    meta = read_json(case / "evidence-manifest.json").get("case_meta", {})
    business = str(meta.get("business") or "")
    latest: dict[str, Row] = {}
    notes: list[Row] = []
    for folder, event in entries(configured_workspace(), business, case):
        action = event.get("action")
        if action == "department_review_cycle":
            latest[event["key"]] = {**event, "case": folder.name}
        elif action == "department_review" or (action == "analysis" and event.get("tool") == "finance_department.py"):
            notes.append({"case": folder.name, **{k: event[k] for k in (
                "timestamp", "department", "found", "records", "roles_run", "check_status", "summary",
                "defects", "review_events", "outputs") if k in event}})
    rows = sorted(latest.values(), key=lambda r: r["timestamp"], reverse=True)
    pending = [{"question": r["question"], "period": r["period"], "key": r["key"], "status": r["status"],
                "blocked": r["blocked"], "remaining": r["remaining"]} for r in rows
               if r["scope"] == "full" and r["status"] != "complete"]
    lines = ["# Finance team review", "", "Private snapshot of recorded work. Check the original evidence before relying on it.",
             "A decision leaves unfinished full reviews open. Drafts and historical checks give no authority to act.", ""]
    _block(lines, "Company", business)
    _block(lines, "Full reviews still open", pending)
    for row in rows:
        work = row["work"]
        if row["status"] == "complete" and row.get("display_figures"):
            work = _display(work, row["display_figures"])
        lines.extend(["## " + ("Full review" if row["scope"] == "full" else "Decision only"), ""])
        _block(lines, "Question and recorded status", {k: row.get(k) for k in
                ("question", "case", "period", "currency", "timestamp", "key", "status", "answer_hash")})
        _block(lines, "Missing evidence and unfinished tests", [row["blocked"], row["remaining"]] if row["blocked"] or row["remaining"] else [])
        for role, data in work["roles"].items():
            _block(lines, "Department evidence", {"role": role, **data})
        for field, label in (("leads", "Investigations"), ("challenges", "Questions and replies"),
                             ("assurance", "Coverage and dissent"), ("strategy", "Options and next test"),
                             ("outcomes", "Measured outcomes or missing evidence")):
            _block(lines, label, work.get(field))
        _block(lines, "CFO decision" if row["status"] == "complete" else "CFO draft only", work.get("cfo"))
        _block(lines, "Preserved work", row.get("preserved"))
        _block(lines, "Source fingerprints at review", row.get("hashes"))
    if notes:
        lines.extend(["## Separate department runs", "", "A tool run alone does not establish departmental sign-off.", ""])
        for note in notes:
            _block(lines, "Recorded work", note)
    target = case / "working" / "department-report.md"
    if workspace_write_path(target, within=case) != target or (target.exists() and target.stat().st_nlink != 1):
        raise FinDataError("Use the original private report location.")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not target.read_text(encoding="utf-8").startswith("# Finance team review\n\nPrivate snapshot"):
        raise FinDataError("An unrelated file occupies the generated report location. Preserve it before retrying.")
    atomic_write_text(target, "\n".join(lines))
    return {"report": str(target), "open_full_reviews": [r["key"] for r in pending],
            "review_count": len(rows), "separate_runs": len(notes)}
