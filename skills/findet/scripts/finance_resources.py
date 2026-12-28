"""Locate company resources without connecting to them or granting access."""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import date
from html import escape
from pathlib import Path
from typing import Any

from case_manager import (CaseError, _read_jsonl, _verify_evidence_integrity, check_safe_private_dir,
                          dir_lock, read_json, resolve_case_store_settings)
from finmath import FinDataError, atomic_write_text, configured_workspace, workspace_output_path
from state_store import FinDetStateStore


def _text(value: str, limit: int = 180) -> str:
    text = value.strip()
    if (not text or len(text) > limit or not text.isprintable()
            or re.search(r"(?i)(?:password|secret|token|api[_ -]?key|signature)\s*[:=]|\bbearer\s+|[?#@]", text)):
        raise FinDataError("Use a short plain label or permanent location without credentials or sharing parameters.")
    return text


def _location(value: str) -> str:
    text = _text(value, 400)
    if (":" in text or "\\" in text or text.startswith("/")) and not re.fullmatch(
        r"https://[A-Za-z0-9][A-Za-z0-9.-]*(?:/[A-Za-z0-9._~/-]*)?", text
    ):
        raise FinDataError("Use a clean HTTPS address or a breadcrumb such as Finance / Purchasing / Receipts.")
    return text


def _details(args: argparse.Namespace, case: Path, manifest: dict[str, Any]) -> dict[str, str]:
    data = {"title": _text(args.title, 100), "purpose": _text(args.purpose, 300)}
    if args.owner:
        data["owner"] = _text(args.owner, 100)
    if args.review_on:
        data["review_on"] = date.fromisoformat(args.review_on).isoformat()
    if args.topic:
        if not re.fullmatch(r"[a-z0-9][a-z0-9./_-]{0,119}", args.topic):
            raise FinDataError("Use the same lowercase topic as the finance history.")
        data["topic"] = args.topic
    if args.input_ref:
        location = _location(args.location)
        source = next((row for row in _read_jsonl(workspace_output_path("user-inputs.jsonl", case))
                       if row["id"] == args.input_ref and row.get("source") == "user"), None)
        if not source or location not in source["text"]:
            raise FinDataError("Cite the user input containing this exact location. Treat it only as a lead.")
        return {**data, "location": location, "input_ref": args.input_ref}
    if args.location:
        raise FinDataError("The location comes from the registered retrieval. Omit --location.")
    evidence = next((row for row in manifest["evidence"] if row["evidence_id"] == args.evidence_id), None)
    if not evidence or not evidence.get("retrieval"):
        raise FinDataError("Choose registered evidence with a saved retrieval record.")
    if _verify_evidence_integrity({"evidence": [evidence]})[0]["integrity"] != "ok":
        raise FinDataError("Refresh the missing or changed original before saving its location.")
    source = evidence["retrieval"]
    return {**data, "location": _location(source["source_locator"]),
            "system": _text(source["system"]), "workspace": _text(source["workspace"]),
            "evidence_id": args.evidence_id, "sha256": evidence["sha256"]}


def _entry(row: dict[str, Any], *, full: bool) -> dict[str, Any]:
    info = row["details"]
    review = info.get("review_on")
    status = ("retired" if row["retired"] else "superseded" if row["position"] > 1 else
              "review_due" if review and review <= date.today().isoformat()
              else "check_before_use")
    item = {field: row[field] for field in ("key", "revision", "case_id", "recorded_at")}
    fields = ("title", "purpose", "owner", "topic", "review_on")
    return {**item, "status": status, **(info if full else {k: info[k] for k in fields if k in info})}


def _dashboard(case: Path, company: str, entity: str, items: list[dict[str, Any]]) -> Path:
    """Render inert text only. A saved location is never a navigation or execution instruction."""
    cards = []
    for item in items:
        owner = item.get("owner", "Owner unknown")
        review = "Review " + item["review_on"] if "review_on" in item else "No review date"
        source = item.get("input_ref") or item["evidence_id"]
        location = " / ".join(item[k] for k in ("system", "workspace", "location") if k in item)
        due = '<strong>Review due</strong>' if item["status"] == "review_due" else ""
        cards.append(f'<article>{due}<small>{escape(owner)} · {escape(review)}</small>'
                     f'<h2>{escape(item["title"])}</h2><p>{escape(item["purpose"])}</p>'
                     f'<div>{escape(location)}</div>'
                     f'<small>{escape(item["key"])} · v{item["revision"]} · '
                     f'{escape(item["case_id"])} / {escape(source)}</small></article>')
    page = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Company resources · FinDet</title><style>
body{background:#f4f6f3;color:#183b37;font:16px/1.5 system-ui;margin:5% auto;padding:0 5%;max-width:1120px}
h1,h2{line-height:1.2;margin:.55em 0}h1{font-size:2.2rem}h2{font-size:1.25rem}
main{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));margin-top:2em}
article{border:1px solid #d9e3dd;border-radius:14px;background:white;padding:1.35em;overflow-wrap:anywhere}
small{color:#516661}strong{display:block;color:#8c3d10}div{background:#edf5f2;padding:.65em;margin:1em 0}
</style></head><body>"""
    label = company if company == entity else f"{company} · {entity}"
    page += (f'<small>FINDET &nbsp; / &nbsp; PRIVATE SNAPSHOT &nbsp; / &nbsp; {date.today().isoformat()}</small>'
             f'<h1>Company resources</h1><p><b>{escape(label)}</b> · {len(items)} saved. '
             'Confirm access and check the original before relying on a record. '
             'Regenerate this page after changes.</p><main>' + "".join(cards) + '</main></body></html>')
    target = workspace_output_path("reports/resource-directory.html", case)
    atomic_write_text(target, page)
    return target


def run(args: argparse.Namespace) -> dict[str, Any]:
    if configured_workspace() is None:
        raise FinDataError("Set FINDET_WORKSPACE to the authorized private workspace.")
    case = workspace_output_path(args.case_dir)
    manifest = read_json(workspace_output_path("evidence-manifest.json", case))
    folder, company = resolve_case_store_settings(manifest)
    if not folder or not manifest.get("company_id"):
        raise FinDataError("This case has no company store. Use the authorized records directly.")
    case_id = manifest["case_id"]
    scope = manifest["case_meta"].get("review_scope") or {}
    identity = (company, case_id, scope)
    if args.key and not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,79}", args.key):
        raise FinDataError("Choose a stable lowercase resource key.")
    result = {"company_id": company, "scope": scope, "access_authorized": False,
              "execution_authorized": False, "usage": "Location leads only. Verify current access and original records."}
    if args.command in {"save", "retire"}:
        if not args.key:
            raise FinDataError("Choose a resource key.")
        check_safe_private_dir(case)
        check_safe_private_dir(workspace_output_path(folder))
        # The shared store is inside FINDET_WORKSPACE but outside the case-only write scope.
        store = FinDetStateStore(folder)
        with dir_lock(case):
            retiring = args.command == "retire"
            details = {"reason": _text(args.reason)} if retiring else _details(args, case, manifest)
            revision = store.save_resource(*identity, args.key, details, expected=args.revision, retire=retiring)
            return {**result, "key": args.key, "revision": revision, "retired": retiring}
    store = FinDetStateStore(folder, read_only=True)
    if store.schema_version() < 9:
        raise FinDataError("Back up the store and resume the case with write access to enable the directory.")
    if args.command == "dashboard":
        check_safe_private_dir(case)
        with dir_lock(case):
            rows = store.resources(*identity, limit=100)
            if rows and rows[0]["total"] > len(rows):
                raise FinDataError("Use paged search for this large directory. No partial snapshot was written.")
            items = [_entry(row, full=True) for row in rows]
            target = _dashboard(case, company, scope.get("entity_id", case_id), items)
            return {**result, "file": str(target), "count": len(items)}
    if args.search and args.key:
        raise FinDataError("Search current resources or open a specific key separately.")
    rows = store.resources(*identity, key=args.key, search=args.search.strip(), history=args.history,
                           limit=args.limit, offset=args.offset)
    result["items"] = [_entry(row, full=bool(args.key)) for row in rows]
    if rows and args.offset + len(rows) < rows[0]["total"]:
        result["next_offset"] = args.offset + len(rows)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("find", "save", "retire", "dashboard"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--case-dir", type=Path, required=True)
        if name == "dashboard":
            cmd.set_defaults(key="")
            continue
        cmd.add_argument("--key", required=name != "find", default="")
        if name == "find":
            cmd.add_argument("--history", action="store_true")
            cmd.add_argument("--search", default="")
            cmd.add_argument("--limit", type=int, default=5)
            cmd.add_argument("--offset", type=int, default=0)
            continue
        cmd.add_argument("--revision", type=int, required=name == "retire", default=0)
        if name == "retire":
            cmd.add_argument("--reason", required=True)
            continue
        for field in ("title", "purpose", "location", "owner", "review-on", "topic"):
            cmd.add_argument("--" + field, required=field in {"title", "purpose"}, default="")
        source = cmd.add_mutually_exclusive_group(required=True)
        source.add_argument("--input-ref")
        source.add_argument("--evidence-id")
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False))
        return 0
    except (CaseError, FinDataError, ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
