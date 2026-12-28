#!/usr/bin/env python3
"""Prepare a small local tracker with a separate example and grow it from case evidence."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from html import escape
from pathlib import Path
from typing import Any

from case_manager import CaseError, _verify_evidence_integrity, append_journal_entry, check_safe_private_dir, dir_lock, read_json
from finmath import FinDataError, atomic_write_text, configured_workspace, workspace_output_path

_KEY = re.compile(r"[a-z][a-z0-9_-]{0,59}\Z")
_ROW_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,119}\Z")
_NUMBER = re.compile(r"-?[0-9]+(?:\.[0-9]+)?\Z")


def _text(value: Any, label: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(char) < 32 for char in value):
        raise FinDataError(f"Provide {label} on one line, up to {limit} characters.")
    return value.strip()


def _values(raw: Any, columns: list[str]) -> dict[str, str]:
    if not isinstance(raw, dict) or raw.keys() - set(columns):
        raise FinDataError("Use the tracker column keys for row values.")
    values = {key: _text(value, f"{key} value", 400) for key, value in raw.items() if value != ""}
    if not values:
        raise FinDataError("Provide at least one observed value for the tracker row.")
    return values


def _definition(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or raw.keys() - {"title", "purpose", "columns", "example"}:
        raise FinDataError("Use title, purpose, columns and optional illustrative examples for the tracker.")
    columns = raw.get("columns")
    if not isinstance(columns, dict) or not 1 <= len(columns) <= 12 or not all(_KEY.fullmatch(key) for key in columns):
        raise FinDataError("Use up to twelve named columns with short lowercase keys.")
    labels = {key: _text(label, "column label", 80) for key, label in columns.items()}
    normalized = {label.casefold() for label in labels.values()}
    if len(normalized) != len(labels) or normalized & {"evidence id", "source location", "example only"}:
        raise FinDataError("Use distinct column labels. Evidence ID, Source location and Example only are included automatically.")
    examples = raw.get("example", [])
    if not isinstance(examples, list) or len(examples) > 3:
        raise FinDataError("Use up to three clearly illustrative example rows.")
    return {"title": _text(raw.get("title"), "tracker title", 120), "purpose": _text(raw.get("purpose"), "tracker purpose", 280),
            "columns": labels, "example": [_values(row, list(labels)) for row in examples]}


def _csv(columns: list[str], rows: list[list[str]]) -> str:
    def cell(text: str) -> str:
        return "'" + text if text.lstrip().startswith(("=", "+", "-", "@")) and not _NUMBER.fullmatch(text) else text

    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow([cell(text) for text in columns])
    writer.writerows([cell(text) for text in row] for row in rows)
    return out.getvalue()


def _render(folder: Path, tracker: dict[str, Any]) -> None:
    definition, entries = tracker["definition"], tracker["entries"]
    fields = list(definition["columns"])
    headers = list(definition["columns"].values())
    rows = [[entry["values"].get(key, "") for key in fields] + [entry["evidence_id"], entry["locator"]] for entry in entries.values()]
    atomic_write_text(folder / "tracker.csv", _csv([*headers, "Evidence ID", "Source location"], rows))
    examples = [["Illustrative", *[row.get(key, "") for key in fields]] for row in definition["example"]]
    atomic_write_text(folder / "example.csv", _csv(["Example only", *headers], examples))
    atomic_write_text(folder / "tracker.md", f"# {escape(definition['title'])}\n\n{escape(definition['purpose'])}\n\n"
                      f"[Live tracker](tracker.csv) has {len(rows)} sourced entries. [Example](example.csv) shows how to fill it in.\n")


def _input(case: Path, raw: Path) -> Any:
    path = workspace_output_path(raw, case)
    if not path.is_relative_to(workspace_output_path("working", case)):
        raise FinDataError("Save the tracker input in the case working directory.")
    return read_json(path)


def track(case_dir: Path, tracker_key: str, *, definition: Path | None = None, entries: Path | None = None) -> dict[str, Any]:
    if configured_workspace() is None:
        raise FinDataError("Set FINDET_WORKSPACE to the approved private workspace before preparing a tracker.")
    if not _KEY.fullmatch(tracker_key):
        raise FinDataError("Use a short lowercase tracker key.")
    case = workspace_output_path(case_dir)
    manifest = read_json(case / "evidence-manifest.json")
    prepared = _definition(_input(case, definition)) if definition is not None else None
    pending = _input(case, entries) if entries is not None else []
    if entries is not None and (not isinstance(pending, list) or not 1 <= len(pending) <= 100):
        raise FinDataError("Supply one to one hundred sourced tracker entries per update.")
    folder = workspace_output_path(f"working/trackers/{tracker_key}", case)
    check_safe_private_dir(folder, allow_non_private=bool((manifest.get("case_meta") or {}).get("allow_non_private_dir")))
    canonical = folder / "tracker.json"
    changed = 0
    with dir_lock(folder):
        if prepared is not None:
            tracker = read_json(canonical) if canonical.is_file() else {"definition": prepared, "entries": {}}
            if tracker["definition"] != prepared:
                raise FinDataError("Use the existing tracker definition or prepare a separate tracker key for the changed layout.")
        else:
            tracker = read_json(canonical)
        if pending:
            registered = {row["evidence_id"]: row for row in manifest.get("evidence", [])}
            sources = {}
            for raw in pending:
                if not isinstance(raw, dict) or raw.keys() != {"entry_id", "evidence_id", "locator", "values"}:
                    raise FinDataError("Each entry needs its own ID, evidence ID, source location and observed values.")
                entry_id = _text(raw["entry_id"], "entry ID", 120)
                evidence_id = _text(raw["evidence_id"], "evidence ID", 80)
                if not _ROW_ID.fullmatch(entry_id) or evidence_id not in registered:
                    raise FinDataError("Confirm the tracker entry ID and register its original evidence in the case.")
                record = {"evidence_id": evidence_id, "locator": _text(raw["locator"], "source location", 200),
                          "values": _values(raw["values"], list(tracker["definition"]["columns"]))}
                previous = tracker["entries"].get(entry_id)
                if previous is not None and previous != record:
                    raise FinDataError("Record revised observations with a distinct dated entry ID to retain source history.")
                if previous is None:
                    sources[evidence_id] = registered[evidence_id]
                    tracker["entries"][entry_id] = record
                    changed += 1
            if any(item["integrity"] != "ok" for item in _verify_evidence_integrity({"evidence": list(sources.values())})):
                raise FinDataError("Refresh or confirm the registered evidence before adding tracker entries.")
        atomic_write_text(canonical, json.dumps(tracker, ensure_ascii=False, indent=2) + "\n")
        _render(folder, tracker)
    append_journal_entry(case, {"action": "analysis", "tool": "finance_tracker.py", "tracker": tracker_key,
                                "entries_added": changed,
                                "summary": f"Updated tracker {tracker_key}. Added {changed} observed entries.",
                                "outputs": {"out_file": str(canonical), "tracker": str(folder / "tracker.csv"),
                                            "markdown": str(folder / "tracker.md")}})
    return {"tracker": str(folder / "tracker.csv"), "example": str(folder / "example.csv"), "summary": str(folder / "tracker.md"),
            "entries": len(tracker["entries"]), "entries_added": changed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("prepare", help="Create a local tracker and separate illustrative sample.")
    append = sub.add_parser("append", help="Add new observed entries with original case evidence.")
    for command in (prepare, append):
        command.add_argument("--case-dir", required=True, type=Path)
        command.add_argument("--key", required=True)
    prepare.add_argument("--definition", required=True, type=Path)
    append.add_argument("--entries", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = track(args.case_dir, args.key, definition=getattr(args, "definition", None), entries=getattr(args, "entries", None))
    except (CaseError, FinDataError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
